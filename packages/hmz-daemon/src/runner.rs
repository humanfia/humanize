//! A runner: the process that holds one host, and dials the daemon for as long as it does.
//!
//! What the two say over that link is said in [`runner_link`](crate::runner_link).

mod heir;

use std::fs::OpenOptions;
use std::io::Read;
use std::os::fd::AsRawFd;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::{Duration, Instant, SystemTime};

use crate::wire::harness::Owner;
use anyhow::{Context, bail};
use async_trait::async_trait;
use serde_json::{Value, json};
use tokio::signal::unix::{SignalKind, signal};

use crate::backup::Backups;
use crate::catalogue::PriceList;
use crate::chat::Chat;
use crate::coganchor::{CogAnchorClient, Kind};
use crate::envs::Environments;
use crate::epic::{HOST_LOG, Making};
use crate::flow::{After, Workers};
use crate::harness::{Harnesses, Means};
use crate::host::Host;
use crate::hosts::{holding, recorded};
use crate::lifecycle::{adds, logs, telemetry};
use crate::places::{Places, atomic_write};
use crate::plugins::drivers::{Drivers, IDLE};
use crate::rpc::PROTOCOL_VERSION;
use crate::run::epic::Epics;
use crate::run::parts::{Shelf, epics};
use crate::runner_link::{Carrier, Link};
use crate::seam::Failure;
use crate::seam::reach::{Controller, Parts, SystemClock};
use crate::seam::run::{
    ChatSpec, Chatting, EpicSpec, Outcome, Outworlder, Person, Running, Runs, Told,
};
use crate::store::secrets::stamp;
use crate::trace::noted;

use heir::Heir;

/// How often this looks at whether it is still wanted.
const TICK: Duration = Duration::from_millis(500);
/// How long one nobody has reached yet waits for somebody to.
const GRACE: Duration = Duration::from_secs(60);
/// How often the record is marked as used, which no cleaner of old files then takes.
const RETOUCH: Duration = Duration::from_secs(3600);
/// How long what is over as it goes is waited for.
const LEAVING: Duration = Duration::from_secs(5);
/// How long the driver processes are given to end once the link has closed: more than one of a
/// harness has before it is killed.
const CLOSING: Duration = Duration::from_secs(22);
/// How long the workers that are still there after that are waited for: each is being killed by then,
/// which it is stopped for first, and nobody would end one that this left stopped. More than that
/// takes, and with the time before it less than the daemon waits before it kills this process.
const KILLING: Duration = Duration::from_secs(8);
/// How long a backup still going is let finish, which nothing else waits on, before it is given up.
const BACKING: Duration = Duration::from_secs(15);
/// How long one whose link closed may still hold its record, which the start of the next one waits
/// for: its drivers and then its workers end meanwhile, and beside them its backups.
pub(crate) const HOLDING: Duration = Duration::from_secs(CLOSING.as_secs() + KILLING.as_secs());
const _: () = assert!(BACKING.as_secs() <= HOLDING.as_secs());
const _: () = assert!(LEAVING.as_secs() <= HOLDING.as_secs());

/// Makes the runs of this process.
struct Runner {
    places: Places,
    parts: Parts,
    prices: Arc<PriceList>,
    backups: Arc<Backups>,
    controller: Arc<dyn Controller>,
    epics: Epics,
}

#[async_trait]
impl Runs for Runner {
    fn parts(&self) -> Option<Parts> {
        Some(self.parts.clone())
    }

    fn chat(&self, spec: ChatSpec, person: Arc<dyn Person>) -> Result<Arc<dyn Chatting>, Failure> {
        // Held to no cost, so nothing waits for it: what is kept prices its turns meanwhile.
        self.prices.refresh();
        Ok(Chat::new(
            self.places.clone(),
            self.parts.clone(),
            self.backups.clone(),
            Some(self.controller.clone()),
            spec,
            person,
        )?)
    }

    async fn flows(&self, workspace: &Path) -> Vec<(String, String)> {
        self.epics.grounds.flows.offered(workspace).await
    }

    async fn epic(
        &self,
        spec: EpicSpec,
        outworlder: Arc<dyn Outworlder>,
    ) -> Result<Arc<dyn Running>, Failure> {
        self.epics.epic(spec, outworlder).await
    }

    async fn drives(&self, run: Arc<dyn Running>, told: Arc<dyn Told>) -> Result<Outcome, Failure> {
        // A chat backs itself up.
        if run.kind() == "chat" {
            return run.run(told).await;
        }
        // Those its record says too.
        let names = run.about().shift_remove("backup").unwrap_or_default();
        let names = serde_json::from_value(names).unwrap_or_default();
        let backups = &self.backups;
        backups.follows(run, names, &self.parts.clock, told).await
    }
}

/// Holds the host of a workspace and slot until it is done, `ready` being called once it does.
pub async fn holds(workspace: &Path, slot: &str, ready: impl FnOnce()) -> anyhow::Result<()> {
    // Taken and let be, rather than ignored: what this starts would be left ignoring them too.
    let _hangups = signal(SignalKind::hangup())?;
    let _interrupts = signal(SignalKind::interrupt())?;
    let mut terminated = signal(SignalKind::terminate())?;

    let places = Places::resolve()?;
    let named = workspace.to_string_lossy().into_owned();
    let record = places.host_record(&named, slot);
    places.ensure_dirs()?;
    let Some(held) = holding(&record)? else {
        let pid = &recorded(&record)["pid"];
        let pid = if pid.is_null() {
            "?".to_owned()
        } else {
            pid.to_string()
        };
        bail!("{} is held by pid {pid}", record.display());
    };
    // Held for as long as this process lasts, a panic that ends it and the report of that included:
    // a daemon ends what is left of a runner whose record nobody holds, and waits for what is noted
    // there.
    if let Err(why) = noted::goes_in(held) {
        logs(format_args!(
            "what an earlier runner had started stays noted beside this one's record: {why}"
        ));
    }
    // Read once: what it starts is given it as its record says it.
    let since = SystemTime::now();
    let started = since.duration_since(SystemTime::UNIX_EPOCH);
    let writes = Recorded {
        at: record.clone(),
        said: json!({
            "pid": std::process::id(),
            "started": started.map_or(0.0, |one| one.as_secs_f64()),
            "workspace": named,
            "slot": slot,
            "data": places.data,
            "state": "running",
            "status": null,
        }),
    };
    writes.says("running", None)?;
    let done = carries(
        &places,
        workspace,
        slot,
        ready,
        (&record, since),
        &mut terminated,
    )
    .await;
    let status = i32::from(done.is_err());
    if let Err(why) = writes.says("ended", Some(status)) {
        logs(format_args!(
            "the record of this runner cannot be written: {why:#}"
        ));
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

async fn carries(
    places: &Places,
    workspace: &Path,
    slot: &str,
    ready: impl FnOnce(),
    (record, since): (&Path, SystemTime),
    terminated: &mut tokio::signal::unix::Signal,
) -> anyhow::Result<()> {
    std::env::set_current_dir(workspace)
        .with_context(|| format!("{} cannot be worked in", workspace.display()))?;
    let started = stamp(since.into());
    let owner = Owner {
        pid: std::process::id().into(),
        started: started.clone(),
        run: None,
    };
    telemetry::start(places);
    // The first epic waits for both, and they are looked for but once.
    let ahead = places.clone();
    drop(tokio::task::spawn_blocking(move || {
        crate::plugins::own::stay(&ahead);
        crate::plugins::python(&ahead)
    }));
    // One process of each driver, whether for a turn or to say what it is: a session keeps it, and
    // between two epics it is let go of once nobody has used it for a while. One that said what it
    // is stays as long, as the first session of the epic it was asked for comes only after.
    let drives = CogAnchorClient::of(places.clone(), Kind::Worker);
    let drivers = Drivers::of(places, owner, Some(IDLE)).reaching(Arc::new(drives));
    // A slot of these has one epic, or none.
    let has_more = !["exec:", "chat:", "ai:"]
        .iter()
        .any(|one| slot.starts_with(one));
    let after = if has_more {
        After::Epics
    } else {
        After::Nothing
    };
    let controller: Arc<dyn Controller> =
        Arc::new(CogAnchorClient::of(places.clone(), Kind::Worker));
    let workers = Arc::new(Workers::through(controller.clone()).ahead_after(after));
    let shelf = Shelf::new(places, drivers.clone(), workers.clone());
    let means = Means {
        controller: Some(controller.clone()),
        ..shelf.means()
    };
    let harnesses = Harnesses::new(places.clone(), drivers.clone(), means);
    let env_owner = crate::wire::env::Owner {
        pid: std::process::id().into(),
        started: started.clone(),
        run: None,
    };
    let envs = Environments::new(places.clone(), env_owner, Some(controller.clone()));
    let parts = Parts {
        agents: Arc::new(harnesses.clone()),
        envs: Arc::new(envs.clone()),
        records: Arc::new(Making(places.clone())),
        clock: Arc::new(SystemClock),
    };
    let backups = Backups::of(places, drivers.clone());
    let runs = Runner {
        places: places.clone(),
        epics: telemetry::watched(epics(
            &shelf,
            workspace,
            &harnesses,
            parts.clone(),
            controller.clone(),
        )),
        parts,
        prices: shelf.prices,
        backups: backups.clone(),
        controller,
    };
    let named = workspace.to_string_lossy().into_owned();
    let host = Host::new(places.clone(), &named, slot, Arc::new(runs));
    ready();
    keeps(places, &host)?;

    let own = json!({
        "pid": std::process::id(), "workspace": named, "slot": slot, "started": started,
        "kind": "host", "protocol": PROTOCOL_VERSION,
    });
    let carrier = Carrier::new(host.clone(), own);
    let mut link = Link::new(places.daemon_sock());
    let (began, mut touched) = (Instant::now(), Instant::now());
    // One dial goes on however many ticks it takes.
    let mut linked = Box::pin(async {
        loop {
            link.moves(&carrier).await;
        }
    });
    while !host.is_closed() {
        tokio::select! {
            _ = terminated.recv() => host.close().await,
            () = &mut linked => {}
            () = tokio::time::sleep(TICK) => {}
        }
        if touched.elapsed() > RETOUCH {
            touched = Instant::now();
            touches(record);
        }
        let wanted = carrier.was_reached() || began.elapsed() > GRACE;
        if wanted {
            host.closes_idle(|| workers.gone().is_some()).await;
        }
    }
    drop(linked);
    // Closed by whoever asked it to, and here once more, which waits for the runs to let go.
    let closes = async {
        lets_go(&host, &workers, harnesses.close()).await;
        envs.close().await;
    };
    // How it stood as it goes, which nobody can ask of it after: once its runs have ended, and
    // before their drivers have. Until its link closes the daemon answers for the slot with this
    // host, which refuses everything; whoever is started on it next waits for its record.
    let says = async {
        host.close().await;
        host.settles().await;
        if let Some(peer) = link.taken() {
            carrier.leaves(&peer).await;
        }
    };
    tokio::pin!(closes, says);
    let closed = tokio::select! {
        () = &mut says => false,
        () = &mut closes => true,
    };
    let ends = async {
        if closed {
            says.await;
        } else {
            // No run is left that a harness driver has any more to say of: each has its whole time
            // to end from here on, and is killed after, however long a worker takes.
            let all = futures_util::future::join(closes, harnesses.close());
            tokio::pin!(all);
            if tokio::time::timeout(CLOSING, &mut all).await.is_err() {
                let killed = async {
                    tokio::select! {
                        _ = all => {}
                        () = workers.end() => {}
                    }
                };
                let _ = tokio::time::timeout(KILLING, killed).await;
            }
        }
    };
    let backs = tokio::task::spawn_blocking(move || backups.leaves(BACKING));
    let _ = tokio::join!(ends, backs, telemetry::flushed(LEAVING));
    Ok(())
}

/// Closes a host, and waits for what its runs leave to be gone. `harnesses` closes their drivers.
pub(crate) async fn lets_go(
    host: &Arc<Host>,
    workers: &Workers,
    harnesses: impl Future<Output = ()>,
) {
    host.close().await;
    // One that is left has nobody to end it.
    workers.end().await;
    // Side by side: a chat may be waiting for a driver that hangs, and is let go of with it. An
    // epic ends its worker only once its turns are over, and what a driver has yet to say of
    // those is counted: no driver is closed before.
    tokio::join!(host.settles(), harnesses);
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
/// the record of the run held here as it is read, and into the daemon's while there is none. What
/// is written once this process is gone goes into the last of them.
fn keeps(places: &Places, host: &Arc<Host>) -> anyhow::Result<()> {
    let (reading, writing) = std::io::pipe()?;
    let heir = Heir::of(&reading);
    for fd in [1, 2] {
        // SAFETY: a plain system call on two descriptors this process has open.
        if unsafe { libc::dup2(writing.as_raw_fd(), fd) } < 0 {
            return Err(std::io::Error::last_os_error().into());
        }
    }
    drop(writing);
    let heir = heir
        .inspect_err(|why| logs(format_args!("nobody reads this log on from here: {why}")))
        .ok();
    let log = places.machine.join("daemon.log");
    let mut changes = host.changes();
    let host = Arc::downgrade(host);
    let record = {
        let log = log.clone();
        Arc::new(move || {
            let mut run = None;
            let mut now = || {
                run = host.upgrade().and_then(|host| host.record());
                beside(run.as_deref(), &log)
            };
            match &heir {
                Some(heir) => heir.tells(now),
                None => now(),
            };
            run
        })
    };
    let tells = record.clone();
    tokio::spawn(async move {
        loop {
            tells();
            if changes.changed().await.is_err() {
                return;
            }
        }
    });
    std::thread::Builder::new()
        .name("kept".to_owned())
        .spawn(move || {
            kept(reading, &log, || record());
        })?;
    Ok(())
}

/// The log beside the record of a run, or `log` where there is none.
fn beside(record: Option<&Path>, log: &Path) -> PathBuf {
    record.map_or_else(|| log.to_owned(), |run| run.join(HOST_LOG))
}

/// Puts what is read into the log beside `record`, or into `log` while there is none, to the end
/// of it. What cannot be written is lost, and the reading goes on: a pipe nobody reads would
/// stop the run once it was full.
fn kept(mut reading: impl Read, log: &Path, record: impl Fn() -> Option<PathBuf>) {
    let mut some = [0; 1 << 16];
    while let Ok(read @ 1..) = reading.read(&mut some) {
        adds(&beside(record().as_deref(), log), &some[..read]);
    }
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;

    use super::*;

    /// A read answers one piece, however much there is room for.
    struct Pieces<'a>(std::vec::IntoIter<&'a [u8]>);

    impl Read for Pieces<'_> {
        fn read(&mut self, into: &mut [u8]) -> std::io::Result<usize> {
            self.0.next().map_or(Ok(0), |mut one| one.read(into))
        }
    }

    #[test]
    fn what_is_written_goes_beside_the_run_there_is() {
        let at = tempfile::tempdir().unwrap();
        let (log, run) = (at.path().join("daemon.log"), at.path().join("run"));
        std::fs::create_dir(&run).unwrap();
        let said: Vec<&[u8]> = vec![b"early\n", b"lost\n", b"in the run\n", b"late\n"];
        let records = [None, Some(at.path().join("gone")), Some(run.clone()), None];
        let asked = Cell::new(0);
        kept(Pieces(said.into_iter()), &log, || {
            records[asked.replace(asked.get() + 1)].clone()
        });
        assert_eq!(std::fs::read(&log).unwrap(), b"early\nlate\n");
        assert_eq!(std::fs::read(run.join(HOST_LOG)).unwrap(), b"in the run\n");
        assert!(!at.path().join("gone").exists());
    }
}
