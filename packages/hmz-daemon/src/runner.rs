//! A runner: the process that holds one host, and dials the daemon for as long as it does.
//!
//! The link it dials carries JSON-RPC calls of the daemon's own, which no client sees: `attach`,
//! `ask`, `chat`, `env`, `detach`, `status`, `detach_all` and the notification `close`. What a
//! frontend is told goes back as `told`, and how the host stood as it went is said last, in
//! `went`. A link that closes lets go of the frontends attached through it, and leaves what runs
//! here going for the next.

use std::fs::OpenOptions;
use std::io::{Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Weak};
use std::time::{Duration, Instant, SystemTime};

use anyhow::{Context, bail};
use async_trait::async_trait;
use hmz_wire::harness::Owner;
use hmz_wire::peer::CallError;
use hmz_wire::{Call, Fault, Peer, PeerConfig, Serve};
use serde_json::{Map, Value, json};
use tokio::net::UnixStream;
use tokio::signal::unix::{SignalKind, signal};

use crate::catalogue::PriceList;
use crate::chat::Chat;
use crate::envs::LocalEnvs;
use crate::epic::Making;
use crate::harness::Harnesses;
use crate::host::{Host, answered};
use crate::hosts::{holding, recorded};
use crate::lifecycle::telemetry;
use crate::places::{Places, atomic_write, ensure_private_dir};
use crate::rpc::PROTOCOL_VERSION;
use crate::seam::Failure;
use crate::seam::reach::{Parts, SystemClock};
use crate::seam::run::{ChatSpec, Chatting, EpicSpec, Outworlder, Person, Running, Runs};
use crate::store::secrets::utc_stamp;

/// How often this looks at whether it is still wanted.
const TICK: Duration = Duration::from_millis(500);
/// How long one nobody has reached yet waits for somebody to.
const GRACE: Duration = Duration::from_secs(60);
/// How often the record is marked as used, which no cleaner of old files then takes.
const RETOUCH: Duration = Duration::from_secs(3600);
/// How long the daemon is given to take this runner on.
const DIALING: Duration = Duration::from_secs(10);
/// How long it first waits to dial again a daemon that is not there, and at most.
const REDIALING: Duration = Duration::from_millis(100);
const REDIAL: Duration = Duration::from_secs(1);
/// How long it waits to dial again one that refused it.
const REFUSED: Duration = Duration::from_secs(10);
/// How long what it says last may take to go out.
const LEAVING: Duration = Duration::from_secs(5);

/// What a process holding a run wrote while it did, kept beside the run's record.
const HOST_LOG: &str = "host.log";

/// Makes the runs of this process.
struct Runner {
    places: Places,
    parts: Parts,
    prices: Arc<PriceList>,
}

#[async_trait]
impl Runs for Runner {
    fn chat(&self, spec: ChatSpec, person: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure> {
        // Held to no cost, so nothing waits for it: what is kept prices its turns meanwhile.
        self.prices.refresh();
        Ok(Chat::new(
            self.places.clone(),
            self.parts.clone(),
            spec,
            person,
        )?)
    }

    async fn epic(
        &self,
        _spec: EpicSpec,
        _outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        Err(crate::rpc::RpcError::unfinished("epic.start").into())
    }
}

/// Holds the host of a workspace and slot until it is done, `ready` being called once it does.
pub async fn holds(workspace: &Path, slot: &str, ready: impl FnOnce()) -> anyhow::Result<()> {
    // Taken and let be, rather than ignored: what this starts would be left ignoring them too.
    let _hangups = signal(SignalKind::hangup())?;
    let _interrupts = signal(SignalKind::interrupt())?;
    let mut terminated = signal(SignalKind::terminate())?;

    let places = Places::resolve();
    let named = workspace.to_string_lossy().into_owned();
    let record = places.host_record(&named, slot);
    ensure_private_dir(&places.machine.join("hosts"))?;
    let Some(held) = holding(&record)? else {
        let pid = &recorded(&record)["pid"];
        let pid = if pid.is_null() {
            "?".to_owned()
        } else {
            pid.to_string()
        };
        bail!("{} is held by pid {pid}", record.display());
    };
    // For as long as this process lasts, a panic that ends it and the report of that included: a
    // daemon ends what is left of a runner whose record nobody holds.
    std::mem::forget(held);
    let writes = Recorded {
        at: record.clone(),
        said: json!({
            "pid": std::process::id(),
            "started": wall(),
            "workspace": named,
            "slot": slot,
            "data": places.data,
            "state": "running",
            "status": null,
        }),
    };
    writes.says("running", None)?;
    let done = carries(&places, workspace, slot, ready, &record, &mut terminated).await;
    let status = i32::from(done.is_err());
    if let Err(why) = writes.says("ended", Some(status)) {
        eprintln!("hmz-daemon: the record of this runner cannot be written: {why:#}");
    }
    done
}

/// A runner's own record.
struct Recorded {
    at: PathBuf,
    said: Value,
}

impl Recorded {
    fn says(&self, state: &str, status: Option<i32>) -> anyhow::Result<()> {
        let mut said = self.said.clone();
        said["state"] = json!(state);
        said["status"] = json!(status);
        atomic_write(&self.at, format!("{said}\n").as_bytes(), 0o600)
    }
}

fn wall() -> f64 {
    let since = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH);
    since.map_or(0.0, |one| one.as_secs_f64())
}

async fn carries(
    places: &Places,
    workspace: &Path,
    slot: &str,
    ready: impl FnOnce(),
    record: &Path,
    terminated: &mut tokio::signal::unix::Signal,
) -> anyhow::Result<()> {
    std::env::set_current_dir(workspace)
        .with_context(|| format!("{} cannot be worked in", workspace.display()))?;
    let started = utc_stamp();
    let owner = Owner {
        pid: std::process::id().into(),
        started: started.clone(),
        run: None,
    };
    telemetry::start(places);
    let prices = PriceList::new(places.clone(), Arc::new(SystemClock));
    let harnesses = Harnesses::new(places.clone(), owner, Some(prices.clone()));
    let runs = Runner {
        places: places.clone(),
        parts: Parts {
            agents: Arc::new(harnesses.clone()),
            envs: Arc::new(LocalEnvs),
            records: Arc::new(Making(places.clone())),
            clock: Arc::new(SystemClock),
        },
        prices,
    };
    let named = workspace.to_string_lossy().into_owned();
    let host = Host::new(places.clone(), &named, slot, Arc::new(runs));
    ready();
    keeps(places, Arc::downgrade(&host))?;

    let own = json!({
        "pid": std::process::id(), "workspace": named, "slot": slot, "started": started,
        "kind": "host", "protocol": PROTOCOL_VERSION,
    });
    let carrier = Arc::new(Carrier {
        host: host.clone(),
        own,
        ever: AtomicBool::new(false),
    });
    let mut link = Link::new(places.daemon_sock());
    let (began, mut touched) = (Instant::now(), Instant::now());
    while !host.is_closed() {
        tokio::select! {
            _ = terminated.recv() => host.close().await,
            () = link.moves(&carrier) => {}
            () = tokio::time::sleep(TICK) => {}
        }
        if touched.elapsed() > RETOUCH {
            touched = Instant::now();
            touches(record);
        }
        let wanted = carrier.ever.load(Ordering::Relaxed) || began.elapsed() > GRACE;
        if wanted && host.is_idle() {
            host.close().await;
        }
    }
    // Closed by whoever asked it to, and here once more, which waits for the runs to let go.
    host.close().await;
    harnesses.close().await;
    telemetry::flushed(LEAVING).await;
    // How it stood as it goes, which nobody can ask of it after.
    if let Some(peer) = link.peer.take() {
        let _ = peer.notify("went", carrier.status());
        peer.flush_then_close();
        let _ = tokio::time::timeout(LEAVING, peer.closed()).await;
    }
    Ok(())
}

/// Marks a runner's record and its lock as used.
fn touches(record: &Path) {
    let mut lock = record.as_os_str().to_owned();
    lock.push(".lock");
    let now = std::fs::FileTimes::new().set_modified(SystemTime::now());
    for one in [record, Path::new(&lock)] {
        let held = OpenOptions::new().write(true).open(one);
        let _ = held.and_then(|one| one.set_times(now.set_accessed(SystemTime::now())));
    }
}

/// Has everything this process and what it starts write to a terminal go into the log beside
/// the record of the run held here, and into the daemon's while there is none.
fn keeps(places: &Places, host: Weak<Host>) -> anyhow::Result<()> {
    let (mut reading, writing) = std::io::pipe()?;
    for fd in [1, 2] {
        // SAFETY: a plain system call on two descriptors this process has open.
        if unsafe { libc::dup2(writing.as_raw_fd(), fd) } < 0 {
            return Err(std::io::Error::last_os_error().into());
        }
    }
    drop(writing);
    let log = places.machine.join("daemon.log");
    std::thread::Builder::new()
        .name("kept".to_owned())
        .spawn(move || {
            let mut some = [0; 1 << 16];
            while let Ok(read @ 1..) = reading.read(&mut some) {
                let run = host.upgrade().and_then(|host| host.record());
                let into = run.map_or_else(|| log.clone(), |run| run.join(HOST_LOG));
                let mut open = OpenOptions::new();
                let open = open.append(true).create(true).mode(0o600).open(into);
                let _ = open.and_then(|mut into| into.write_all(&some[..read]));
            }
        })?;
    Ok(())
}

/// This end of the link: what the daemon asks of the host, carried out.
struct Carrier {
    host: Arc<Host>,
    /// What the runner says of itself.
    own: Value,
    /// Whether a frontend has ever attached.
    ever: AtomicBool,
}

impl Carrier {
    fn status(&self) -> Value {
        let mut said = self.own.clone();
        if let Value::Object(said) = &mut said {
            said.extend(self.host.status());
        }
        said
    }

    fn attach(&self, link: &Peer, said: &Map<String, Value>) -> Result<Value, Fault> {
        let text = |name: &str| said.get(name).and_then(Value::as_str).unwrap_or("");
        let since = said.get("since").filter(|one| one.is_object()).map(|one| {
            let epoch = one["epoch"].as_str().unwrap_or("");
            (epoch.to_owned(), one["seq"].as_u64().unwrap_or(0))
        });
        let (tag, link) = (text("tag").to_owned(), link.clone());
        let heard = Arc::new(move |message: Value| {
            let _ = link.notify("told", json!({"tag": tag, "message": message}));
        });
        let kind = Some(text("kind"))
            .filter(|one| !one.is_empty())
            .unwrap_or("sdk");
        let replay = said.get("replay") != Some(&json!(false));
        let client = self.host.attach(text("name"), kind, heard, replay, since);
        let client = client.ok_or_else(|| Fault::new(409, crate::hosts::CLOSED))?;
        self.ever.store(true, Ordering::Relaxed);
        Ok(json!({ "client": client }))
    }

    async fn answers(&self, call: &mut Call) -> Result<Value, Fault> {
        let mut said = std::mem::take(&mut call.params);
        let client = said
            .get("client")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_owned();
        let asked = match said.shift_remove("said") {
            Some(Value::Object(asked)) => asked,
            _ => Map::new(),
        };
        Ok(match call.method.as_str() {
            "attach" => self.attach(&call.peer, &said)?,
            "ask" => answered(self.host.asked(&client, asked).await),
            "chat" => answered(self.host.chatted(asked).await),
            "env" => answered(self.host.env(asked).await),
            "detach" => {
                self.host.detach(&client);
                json!({})
            }
            "status" => self.status(),
            "detach_all" => json!({"let_go": self.host.detach_all()}),
            does => {
                let why = format!("There is no method {does}.");
                return Err(Fault::new(hmz_wire::fault::code::METHOD_NOT_FOUND, why));
            }
        })
    }
}

/// A [`Carrier`] on one link.
struct Carried(Arc<Carrier>);

impl Serve for Carried {
    fn serve(&self, mut call: Call) {
        let carrier = self.0.clone();
        tokio::spawn(async move {
            if call.method == "close" {
                return carrier.host.close().await;
            }
            let answer = carrier.answers(&mut call).await;
            call.settled(answer);
        });
    }
}

/// The runner's dialling of the daemon, again and again, a while apart.
struct Link {
    sock: PathBuf,
    peer: Option<Peer>,
    next: Instant,
    pause: Duration,
    /// Whether the last dial was refused, which is written down once.
    refused: bool,
}

/// Closed however the runner ends: one that a panic is ending answers nobody.
impl Drop for Link {
    fn drop(&mut self) {
        if let Some(peer) = &self.peer {
            peer.close();
        }
    }
}

impl Link {
    fn new(sock: PathBuf) -> Self {
        Self {
            sock,
            peer: None,
            next: Instant::now(),
            pause: REDIALING,
            refused: false,
        }
    }

    /// Dials where there is no link, and waits for the one there is to close. May be dropped at
    /// any await but while dialling, which [`Link::dials`] bounds.
    async fn moves(&mut self, carrier: &Arc<Carrier>) {
        if let Some(peer) = &self.peer {
            peer.closed().await;
            // That daemon has gone: what it attached goes with it.
            self.peer = None;
            carrier.host.detach_all();
        }
        tokio::time::sleep_until(self.next.into()).await;
        let dialled = tokio::time::timeout(DIALING, self.dials(carrier)).await;
        match dialled.unwrap_or(Err(None)) {
            Ok(peer) => {
                self.peer = Some(peer);
                self.pause = REDIALING;
                self.refused = false;
            }
            // Nobody is there, or none that answers: the runs wait for the next daemon.
            Err(None) => {
                self.next = Instant::now() + self.pause;
                self.pause = (self.pause * 2).min(REDIAL);
            }
            Err(Some(why)) => {
                if !std::mem::replace(&mut self.refused, true) {
                    eprintln!("hmz-daemon: {why}");
                }
                self.next = Instant::now() + REFUSED;
            }
        }
    }

    /// Dials once: refused with what to write down, or None where no daemon answered.
    async fn dials(&self, carrier: &Arc<Carrier>) -> Result<Peer, Option<String>> {
        let stream = UnixStream::connect(&self.sock).await.map_err(|_| None)?;
        let own = nix::unistd::getuid().as_raw();
        if !stream.peer_cred().is_ok_and(|one| one.uid() == own) {
            return Err(Some(
                "the daemon's socket is refused: it is another user's".into(),
            ));
        }
        let (from, to) = stream.into_split();
        let carried = Arc::new(Carried(carrier.clone()));
        let dialled = Dialled(
            Peer::new(from, to, PeerConfig::SESSION, carried),
            carrier,
            false,
        );
        let hello = json!({
            "protocol": PROTOCOL_VERSION,
            "client": {"name": format!("runner {}", std::process::id()), "kind": "runner"},
        });
        let mut said = Map::new();
        for key in ["workspace", "slot", "pid", "started", "protocol"] {
            said.insert(key.to_owned(), carrier.own[key].clone());
        }
        said.insert("version".to_owned(), json!(env!("CARGO_PKG_VERSION")));
        for (method, params) in [("session.hello", hello), ("runners.hello", json!(said))] {
            dialled
                .0
                .call(method, params)
                .await
                .map_err(|why| match why {
                    CallError::Refused(why) => Some(refusal(&why)),
                    CallError::Unsent | CallError::Closed => None,
                })?;
        }
        Ok(dialled.takes())
    }
}

/// A link not taken on yet, closed where it is not, with whatever was attached by it.
struct Dialled<'a>(Peer, &'a Carrier, bool);

impl Dialled<'_> {
    fn takes(mut self) -> Peer {
        self.2 = true;
        self.0.clone()
    }
}

impl Drop for Dialled<'_> {
    fn drop(&mut self) {
        if !self.2 {
            self.0.close();
            self.1.host.detach_all();
        }
    }
}

fn refusal(why: &Fault) -> String {
    let theirs = why.member("protocol");
    let older = |theirs: &str| {
        let theirs = semver::Version::parse(theirs).ok()?;
        Some(theirs < semver::Version::parse(PROTOCOL_VERSION).ok()?)
    };
    if why.code == hmz_wire::fault::code::PROTOCOL_MISMATCH && older(theirs) == Some(true) {
        return format!(
            "The daemon runs an earlier release of hmz (protocol {theirs}) and must be restarted \
             to accept this runner."
        );
    }
    format!("the daemon refused this runner: {why}")
}
