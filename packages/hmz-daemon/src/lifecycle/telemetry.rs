//! Reports of what broke in Humanize: a crash, and a run that stopped moving.
//!
//! Sent only where the user said yes, which `enable_sentry` in the settings says, and only by a
//! process that called [`start`]. A report is the failure, where in Humanize it was, and what the
//! run was made of by name: never a task, an answer, a file or a credential.

mod crashes;
mod runs;
mod scrub;

use std::collections::HashSet;
use std::panic::{AssertUnwindSafe, catch_unwind, resume_unwind};
use std::sync::atomic::{AtomicUsize, Ordering};
use std::sync::{Arc, Mutex, OnceLock};
use std::time::{Duration, Instant};

use futures_util::future::join_all;
use serde_json::{Map, Value, json};
use time::OffsetDateTime;
use time::format_description::well_known::Rfc3339;
use tokio::runtime::{Handle, Runtime};
use tokio::sync::OnceCell;
use tokio::task::JoinHandle;
use tokio_util::sync::CancellationToken;

use crate::places::Places;
use crate::seam::reach::{Clock, SystemClock};
use crate::session::lock;
use crate::store::settings::read_settings_json;

pub use crashes::Crash;
pub use runs::watched;
pub use scrub::scrubbed;
use scrub::{plainer, plainly};

/// Humanize's own project, which no setting changes.
const PROJECT: &str =
    "https://o4511914126344192.ingest.us.sentry.io/api/4511914131324928/envelope/";
const KEY: &str = "cd097c311af7e8db070f593f62697d62";

/// How long a run may go without a word before it is reported as standing still.
const HALT: Duration = Duration::from_secs(300);
/// How long sending one may take.
const SENDING: Duration = Duration::from_secs(30);
/// How long what a run was made of may take to say.
const DESCRIBING: Duration = Duration::from_millis(500);
/// How long a process that a panic ends waits for its report to go out.
const ENDING: Duration = Duration::from_secs(2);

/// What this process reports with, once it does.
static REPORTS: OnceLock<Arc<Reports>> = OnceLock::new();

/// Starts reporting the failures of this process, where the user said yes; says whether it does.
/// Called on the runtime reports are sent from.
pub fn start(places: &Places) -> bool {
    starts(places, PROJECT)
}

fn starts(places: &Places, endpoint: &str) -> bool {
    let settings = read_settings_json(&places.settings_toml()).unwrap_or_default();
    if REPORTS.get().is_none() && settings.get("enable_sentry") == Some(&Value::Bool(true)) {
        let reports = Arc::new(Reports::new(endpoint, Arc::new(SystemClock)));
        if REPORTS.set(reports.clone()).is_ok() {
            let told = std::panic::take_hook();
            std::panic::set_hook(Box::new(move |why| {
                told(why);
                reports.crash(&Crash::panicked(why), &[]);
            }));
        }
    }
    REPORTS.get().is_some()
}

/// Says what to attach to a report as `<name>.yaml`: asked only as one is made, and answering
/// names and counts, or None to be left out. It is asked on a thread of its own, after whatever
/// broke has unwound, and is left out too where it panics or takes too long.
pub fn about(name: &str, said: impl Fn() -> Option<Value> + Send + Sync + 'static) {
    if let Some(reports) = REPORTS.get() {
        reports.about(name, said);
    }
}

/// Reports a failure, once for its kind and the place it was raised at. `tags` say what was being
/// done.
pub fn crash(why: &Crash, tags: &[(&str, &str)]) {
    if let Some(reports) = REPORTS.get() {
        reports.crash(why, tags);
    }
}

/// Watches that a run keeps moving, for as long as what it gives is held: `doing` is what the run
/// is, as `a flow`.
pub fn still(doing: &str) -> Still {
    match REPORTS.get() {
        Some(reports) => reports.still(doing),
        None => Still::new(Arc::new(SystemClock)),
    }
}

/// Waits for what is being sent, for no longer than `within`.
pub async fn flushed(within: Duration) {
    if let Some(reports) = REPORTS.get() {
        reports.flushed(within).await;
    }
}

/// Carries out what a process is for. A panic that ends it goes on once its report is sent.
pub fn carried<T>(runtime: Runtime, does: impl Future<Output = T>) -> T {
    let said = catch_unwind(AssertUnwindSafe(|| runtime.block_on(does)));
    if said.is_err() {
        runtime.block_on(flushed(ENDING));
    }
    runtime.shutdown_background();
    said.unwrap_or_else(|why| resume_unwind(why))
}

type About = Arc<dyn Fn() -> Option<Value> + Send + Sync>;

/// Makes what reports are sent with.
type Makes = Arc<dyn Fn() -> reqwest::Result<reqwest::Client> + Send + Sync>;

/// What reports are sent with, made once for them all: that reads every certificate the system
/// trusts, which may take longer than a process that a panic ends waits for its report.
#[derive(Clone)]
struct Sender {
    made: Arc<OnceCell<reqwest::Client>>,
    makes: Makes,
}

impl Sender {
    /// Waits for it to be made, on a thread that may be held up. Made anew where that failed.
    async fn ready(&self) -> Option<&reqwest::Client> {
        let makes = || async {
            let makes = self.makes.clone();
            let made = tokio::task::spawn_blocking(move || makes()).await;
            made.ok().and_then(Result::ok).ok_or(())
        };
        self.made.get_or_try_init(makes).await.ok()
    }
}

/// What reports, and what it has reported.
struct Reports {
    endpoint: String,
    sender: Sender,
    clock: Arc<dyn Clock>,
    runtime: Handle,
    about: Mutex<Vec<(String, About)>>,
    crashed: Mutex<HashSet<(String, String, u64)>>,
    sending: Mutex<Vec<JoinHandle<()>>>,
}

impl Reports {
    fn new(endpoint: &str, clock: Arc<dyn Clock>) -> Self {
        Self::with(endpoint, clock, Arc::new(client))
    }

    fn with(endpoint: &str, clock: Arc<dyn Clock>, makes: Makes) -> Self {
        let (runtime, made) = (Handle::current(), Arc::default());
        let sender = Sender { made, makes };
        // Ahead of any report: the one of a panic that ends this process has no time for it.
        let readied = sender.clone();
        runtime.spawn(async move {
            readied.ready().await;
        });
        Self {
            endpoint: endpoint.to_owned(),
            sender,
            clock,
            runtime,
            about: Mutex::default(),
            crashed: Mutex::default(),
            sending: Mutex::default(),
        }
    }

    fn about(&self, name: &str, said: impl Fn() -> Option<Value> + Send + Sync + 'static) {
        let mut about = lock(&self.about);
        about.retain(|one| one.0 != name);
        about.push((name.to_owned(), Arc::new(said)));
    }

    fn crash(&self, why: &Crash, tags: &[(&str, &str)]) {
        self.crash_of(why, tags, None);
    }

    /// The same, `of` being said in the place of what is asked for by its name.
    fn crash_of(&self, why: &Crash, tags: &[(&str, &str)], of: Option<(&str, Value)>) {
        if !lock(&self.crashed).insert(why.place()) {
            return;
        }
        let crash = json!({"level": "error", "exception": {"values": [why.to_json()]}});
        self.sends(crash, tags, of);
    }

    fn halted(&self, doing: &str, still: Duration) {
        let still = format!("{:.0}", still.as_secs_f64());
        let said = json!({"level": "error", "message": "halt: no progress"});
        self.sends(said, &[("doing", doing), ("still", &still)], None);
    }

    fn still(self: &Arc<Self>, doing: &str) -> Still {
        let still = Still::new(self.clock.clone());
        let (standing, done) = (still.standing.clone(), still.done.clone());
        let (reports, doing) = (self.clone(), doing.to_owned());
        self.runtime.spawn(async move {
            tokio::select! {
                // First: one that is over stands still no more.
                biased;
                () = done.cancelled() => {}
                still = standing.halts() => reports.halted(&doing, still),
            }
        });
        still
    }

    /// Sends one report, whole and scrubbed, in the background. A panic says so from its hook,
    /// where another would abort the process and what it held is held still: nothing of a run is
    /// asked here.
    fn sends(&self, event: Value, tags: &[(&str, &str)], of: Option<(&str, Value)>) {
        let event = self.event(event, tags);
        let mut about = lock(&self.about).clone();
        if let Some((name, said)) = of {
            about.retain(|one| one.0 != name);
            about.push((name.to_owned(), Arc::new(move || Some(said.clone()))));
        }
        let (endpoint, sender) = (self.endpoint.clone(), self.sender.clone());
        let sent = self.runtime.spawn(async move {
            let envelope = envelope(&event, &described(about).await);
            // One that cannot be sent is one nobody reads, and nothing to stop for.
            if let Some(client) = sender.ready().await {
                let _ = posted(client, &endpoint, envelope).await;
            }
        });
        let mut sending = lock(&self.sending);
        sending.retain(|one| !one.is_finished());
        sending.push(sent);
    }

    /// What happened, with what every report says beside it.
    fn event(&self, event: Value, tags: &[(&str, &str)]) -> Value {
        let id = uuid::Uuid::new_v4().simple().to_string();
        let now = OffsetDateTime::from(self.clock.wall());
        let now = now.format(&Rfc3339).unwrap_or_default();
        let tags: Map<_, _> = tags
            .iter()
            .map(|(name, said)| ((*name).to_owned(), Value::from(plainer(said))))
            .collect();
        let mut said = json!({
            "event_id": id, "timestamp": now, "platform": "native", "environment": "production",
            "release": concat!("hmz@", env!("CARGO_PKG_VERSION")),
            "sdk": {"name": "hmz-daemon", "version": env!("CARGO_PKG_VERSION")},
            "tags": tags,
        });
        if let (Value::Object(said), Value::Object(event)) = (&mut said, event) {
            said.extend(event);
        }
        said
    }

    /// Waits for every report, those that sending one gives rise to as well.
    async fn flushed(&self, within: Duration) {
        let sent = async {
            loop {
                let sending = std::mem::take(&mut *lock(&self.sending));
                if sending.is_empty() {
                    return;
                }
                join_all(sending).await;
            }
        };
        let _ = tokio::time::timeout(within, sent).await;
    }
}

/// What a run was made of, each part under its name.
async fn described(about: Vec<(String, About)>) -> Vec<(String, String)> {
    let each = about.into_iter().map(|(name, said)| async {
        let said = move || serde_yaml_ng::to_string(&plainly(said()?)).ok();
        let said = tokio::task::spawn_blocking(said);
        let said = tokio::time::timeout(DESCRIBING, said).await;
        Some((name, said.ok()?.ok()??))
    });
    join_all(each).await.into_iter().flatten().collect()
}

/// An event and what is attached to it, as Sentry's envelopes hold them.
fn envelope(event: &Value, about: &[(String, String)]) -> Vec<u8> {
    let header = json!({"event_id": event["event_id"], "sent_at": event["timestamp"]});
    let mut envelope = format!("{header}\n").into_bytes();
    let mut item = |mut header: Value, holds: &str| {
        header["length"] = json!(holds.len());
        envelope.extend(format!("{header}\n{holds}\n").into_bytes());
    };
    item(
        json!({"type": "event", "content_type": "application/json"}),
        &event.to_string(),
    );
    for (name, said) in about {
        let header = json!({
            "type": "attachment", "content_type": "application/yaml",
            "filename": format!("{name}.yaml"),
        });
        item(header, said);
    }
    envelope
}

/// The name reports are sent under.
const SENDER: &str = concat!("hmz-daemon/", env!("CARGO_PKG_VERSION"));

fn client() -> reqwest::Result<reqwest::Client> {
    // A test's own server speaks no TLS.
    let plain = cfg!(test);
    reqwest::Client::builder()
        .https_only(!plain)
        .no_proxy()
        // A report is rare: a connection kept since the last one may be long dead.
        .pool_max_idle_per_host(0)
        .timeout(SENDING)
        .build()
}

async fn posted(
    client: &reqwest::Client,
    endpoint: &str,
    envelope: Vec<u8>,
) -> reqwest::Result<()> {
    let auth = format!("Sentry sentry_key={KEY}, sentry_version=7, sentry_client={SENDER}");
    client
        .post(endpoint)
        .header("Content-Type", "application/x-sentry-envelope")
        .header("User-Agent", SENDER)
        .header("X-Sentry-Auth", auth)
        .body(envelope)
        .send()
        .await?;
    Ok(())
}

/// How long a run has gone without a word from its agents, watched while this is held.
pub struct Still {
    standing: Arc<Standing>,
    done: CancellationToken,
}

struct Standing {
    clock: Arc<dyn Clock>,
    heard: Mutex<Instant>,
    /// How many waits on somebody outside the run hold its clock.
    away: AtomicUsize,
}

impl Still {
    fn new(clock: Arc<dyn Clock>) -> Self {
        let standing = Standing {
            heard: Mutex::new(clock.now()),
            away: AtomicUsize::new(0),
            clock,
        };
        Self {
            standing: Arc::new(standing),
            done: CancellationToken::new(),
        }
    }

    /// Something in the run moved.
    pub fn stirred(&self) {
        self.standing.stirred();
    }

    /// Holds the clock while the run waits on somebody outside it, who may take their time.
    pub fn away(&self) -> Away {
        self.standing.away.fetch_add(1, Ordering::SeqCst);
        Away(self.standing.clone())
    }
}

impl Drop for Still {
    fn drop(&mut self) {
        self.done.cancel();
    }
}

/// One wait on somebody outside a run, over once this is dropped.
pub struct Away(Arc<Standing>);

impl Drop for Away {
    fn drop(&mut self) {
        self.0.stirred();
        self.0.away.fetch_sub(1, Ordering::SeqCst);
    }
}

impl Standing {
    fn stirred(&self) {
        *lock(&self.heard) = self.clock.now();
    }

    /// Waits until the run has stood still for too long, and says for how long.
    async fn halts(&self) -> Duration {
        loop {
            let is_away = || self.away.load(Ordering::SeqCst) > 0;
            let stood = || self.clock.now().duration_since(*lock(&self.heard));
            let left = if is_away() {
                HALT
            } else {
                HALT.saturating_sub(stood())
            };
            self.clock.sleep(left).await;
            if !is_away() && stood() >= HALT {
                return stood();
            }
        }
    }
}

#[cfg(test)]
mod tests;
