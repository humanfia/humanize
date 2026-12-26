//! When a detached daemon goes (REQ-DAEMON-027).

use std::time::Duration;

use tokio::time::Instant;

use crate::api::DaemonApp;
use crate::backup::Kept;
use crate::flow::Workers;
use crate::going::Going;
use crate::plugins::drivers::Drivers;
use crate::run::asked;
use crate::server::STOPPING;

/// How long it stays with nobody left, and with nobody ever come.
const LINGERING: Duration = Duration::from_secs(2);
const GRACE: Duration = Duration::from_secs(60);
const TICK: Duration = Duration::from_millis(100);

/// How often it is asked, of a daemon with runners and nobody else, which release is installed.
const ASKING: Duration = Duration::from_secs(30);

/// Whether a daemon is still wanted.
#[derive(Default)]
pub struct Idle {
    /// When it was last asked whether a later release is installed, and whether one was.
    asked: Option<Instant>,
    later: bool,
    /// Since when the drivers it asked are to end, as nobody is left who asks them.
    resting: Option<Instant>,
}

impl Idle {
    /// Waits until the daemon has nothing to stay for. `later` says whether a later release than
    /// its own is installed.
    pub async fn comes(&mut self, app: &DaemonApp, later: impl AsyncFn() -> bool) {
        loop {
            tokio::time::sleep(TICK).await;
            let left = alone(app) || left_with_runners(app) && self.superseded(&later).await;
            // Asking takes a while, in which somebody may have come.
            if !left || !(alone(app) || left_with_runners(app)) {
                self.resting = None;
                continue;
            }
            // The drivers are waited for here, where whoever comes meanwhile is served.
            let since = *self.resting.get_or_insert_with(|| {
                app.part::<Drivers>().rests();
                asked::rests(app);
                Instant::now()
            });
            let ended = app.part::<Drivers>().have_ended() && asked::have_ended(app);
            if ended || since.elapsed() >= STOPPING {
                return;
            }
        }
    }

    async fn superseded(&mut self, later: &impl AsyncFn() -> bool) -> bool {
        if !self.later && self.asked.is_none_or(|at| at.elapsed() >= ASKING) {
            self.asked = Some(Instant::now());
            self.later = later().await;
        }
        self.later
    }
}

/// For how long nobody has been served, and no call of one that went has been going on, or None
/// while one is, and while the worker of a flow is there; and whether anybody ever was served.
fn served(app: &DaemonApp) -> (Option<Duration>, bool) {
    let (alone, ever) = app.sessions.alone();
    let (calls, workers) = (app.part::<Going>().over(), app.part::<Workers>().gone());
    let least = || Some(alone?.min(calls?));
    (workers.and_then(|_| least()), ever)
}

/// Whether nobody is served and no host is held, and have not been for long enough.
fn alone(app: &DaemonApp) -> bool {
    if backs_up(app) {
        return false;
    }
    let (Some(sessions), served) = served(app) else {
        return false;
    };
    let (Some(hosts), held) = app.hosts.alone() else {
        return false;
    };
    let long = if served || held { LINGERING } else { GRACE };
    sessions.min(hosts) > long
}

/// Whether an epic is being backed up, which is seen through though nobody waits for it.
fn backs_up(app: &DaemonApp) -> bool {
    !app.part::<Kept>().0.idle()
}

/// Whether nobody is served, and every host can be left to the next daemon: Ai-chan's tools reach
/// her through this one.
fn left_with_runners(app: &DaemonApp) -> bool {
    let quiet = served(app).0.is_some_and(|one| one > LINGERING);
    quiet && !backs_up(app) && {
        let hosts = app.hosts.listed();
        !hosts.is_empty() && !hosts.iter().any(|one| one.slot.starts_with("ai:"))
    }
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;
    use std::sync::Arc;

    use serde_json::{Value, json};
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader, DuplexStream};

    use super::*;
    use crate::places::Places;
    use crate::session::{Carried, Sessions};

    /// A client of a daemon that has said hello, over a pipe of its own.
    struct Client(BufReader<DuplexStream>);

    impl Client {
        async fn new(app: &Arc<DaemonApp>, kind: &str) -> Self {
            let (ours, theirs) = tokio::io::duplex(1 << 16);
            let theirs = tokio::io::split(theirs);
            Sessions::admit(app, theirs, Carried::local(), || true).unwrap();
            let mut client = Self(BufReader::new(ours));
            let hello = json!({"protocol": "4.16.0", "client": {"name": "x", "kind": kind}});
            client.call("session.hello", hello).await;
            client
        }

        async fn call(&mut self, method: &str, params: Value) {
            let call = json!({"jsonrpc": "2.0", "id": 1, "method": method, "params": params});
            let line = format!("{call}\n");
            self.0.write_all(line.as_bytes()).await.unwrap();
            let mut said = String::new();
            self.0.read_line(&mut said).await.unwrap();
            assert!(said.contains("\"result\""), "{said}");
        }

        /// A runner, as it dials in.
        async fn runner(app: &Arc<DaemonApp>, slot: &str) -> Self {
            let mut runner = Self::new(app, "runner").await;
            let said = json!({
                "workspace": "/w", "slot": slot, "pid": 1, "started": "now",
                "protocol": "4.16.0", "version": "0.0.0",
            });
            runner.call("runners.hello", said).await;
            runner
        }
    }

    struct Home {
        app: Arc<DaemonApp>,
        _root: tempfile::TempDir,
        /// Whether a later release is installed, and how often that was asked.
        later: Cell<bool>,
        asked: Cell<u32>,
        idle: Idle,
    }

    impl Home {
        fn new() -> Self {
            let root = tempfile::tempdir().unwrap();
            Self {
                app: DaemonApp::new(Places::under(root.path())),
                _root: root,
                later: Cell::new(false),
                asked: Cell::new(0),
                idle: Idle::default(),
            }
        }

        /// In how many seconds from now it goes, or None where it does not within ten minutes.
        async fn goes(&mut self) -> Option<f64> {
            let (now, later, asked) = (Instant::now(), &self.later, &self.asked);
            let later = async || {
                asked.set(asked.get() + 1);
                later.get()
            };
            let comes = self.idle.comes(&self.app, later);
            let gone = tokio::time::timeout(Duration::from_secs(600), comes).await;
            gone.ok().map(|()| now.elapsed().as_secs_f64())
        }

        async fn goes_after(&mut self, seconds: f64) {
            let gone = self.goes().await.expect("it stayed");
            assert!((seconds..seconds + 0.3).contains(&gone), "after {gone}");
        }
    }

    /// REQ-DAEMON-027: nobody ever came, for 60 seconds.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_027_nobody_ever_came() {
        Home::new().goes_after(60.0).await;
    }

    /// REQ-DAEMON-027: its last client left 2 seconds ago, whenever the first one did.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_027_the_last_client_left() {
        let mut home = Home::new();
        let first = Client::new(&home.app, "cli").await;
        let second = Client::new(&home.app, "cli").await;
        assert_eq!(home.goes().await, None);
        drop(first);
        assert_eq!(home.goes().await, None);
        drop(second);
        home.goes_after(2.0).await;
    }

    /// REQ-DAEMON-027: what a client that left had asked for is still being given up.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_027_a_call_is_still_going() {
        let mut home = Home::new();
        let going = home.app.part::<Going>().hold();
        drop(Client::new(&home.app, "cli").await);
        assert_eq!(home.goes().await, None);
        drop(going);
        home.goes_after(2.0).await;
    }

    /// REQ-DAEMON-027: the worker of a flow a client that left had asked is slow to go, which is
    /// waited for while others are served, and the 2 seconds go by meanwhile; so it is with runners,
    /// and a later release installed.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_027_a_worker_is_still_there() {
        let mut home = Home::new();
        let workers = home.app.part::<Workers>();
        let worker = workers.hold().unwrap();
        drop(Client::new(&home.app, "cli").await);
        assert_eq!(home.goes().await, None);
        drop(worker);
        home.goes_after(0.0).await;

        let _runner = Client::runner(&home.app, "").await;
        home.later.set(true);
        let worker = workers.hold().unwrap();
        assert_eq!(home.goes().await, None);
        drop(worker);
        home.goes_after(0.0).await;
    }

    /// REQ-DAEMON-027: a client that came and went within the 2 seconds starts them again.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_027_somebody_came_back() {
        let mut home = Home::new();
        drop(Client::new(&home.app, "cli").await);
        tokio::time::sleep(Duration::from_millis(1900)).await;
        drop(Client::new(&home.app, "cli").await);
        home.goes_after(2.0).await;
    }

    /// REQ-DAEMON-027: a runner keeps it, and it goes 2 seconds after the last one did.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_027_the_last_runner_went() {
        let mut home = Home::new();
        let runner = Client::runner(&home.app, "").await;
        assert_eq!(home.goes().await, None);
        drop(runner);
        home.goes_after(2.0).await;
    }

    /// REQ-DAEMON-027: with a later release installed it leaves its runners, but for Ai-chan's,
    /// and not while anybody is served; and it asks now and then alone.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_027_a_later_release_was_installed() {
        let mut home = Home::new();
        let _runner = Client::runner(&home.app, "").await;
        assert_eq!(home.goes().await, None);
        assert!(
            (18..=21).contains(&home.asked.get()),
            "{}",
            home.asked.get()
        );
        home.later.set(true);
        let client = Client::new(&home.app, "cli").await;
        let asked = home.asked.get();
        assert_eq!(home.goes().await, None);
        assert_eq!(home.asked.get(), asked);
        drop(client);
        home.goes_after(2.0).await;

        let ai = Client::runner(&home.app, "ai:0f").await;
        assert_eq!(home.goes().await, None);
        drop(ai);
        home.goes_after(2.0).await;
    }

    /// REQ-DAEMON-027: somebody who came while it was asked which release is installed is
    /// served.
    #[tokio::test(start_paused = true)]
    async fn req_daemon_027_somebody_came_as_it_was_asked() {
        let home = Home::new();
        let _runner = Client::runner(&home.app, "").await;
        let came = tokio::sync::Mutex::new(None);
        let later = async || {
            *came.lock().await = Some(Client::new(&home.app, "cli").await);
            true
        };
        let mut idle = Idle::default();
        let comes = idle.comes(&home.app, later);
        let gone = tokio::time::timeout(Duration::from_secs(600), comes).await;
        assert!(gone.is_err());
    }
}
