//! The runner of a host: started apart from this daemon, found again, and settled once ended.

use std::collections::BTreeSet;
use std::collections::hash_map::Entry;
use std::fs::{self, File, OpenOptions};
use std::io::ErrorKind;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::os::unix::fs::OpenOptionsExt;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Arc;
use std::time::{Duration, SystemTime};

use anyhow::{Context, bail};
use futures_util::future::BoxFuture;
use serde_json::{Value, json};
use tokio::io::{AsyncBufReadExt, BufReader};
use tokio::net::unix::pipe::Receiver;
use tokio::sync::oneshot;
use tokio::time::{Instant, timeout_at};

use super::{Hosted, Hosts, Left, REDIALLING};
use crate::epic::{self, under};
use crate::lifecycle::{apart, logs};
use crate::places::{atomic_write, temporary};
use crate::plugins;
use crate::rpc::RpcError;
use crate::runner::HOLDING;
use crate::session::lock;

/// How long a host is given to come up, once the one before it has let its record go.
const PATIENCE: Duration = Duration::from_secs(10);
/// How long after it failed to settle what a runner left it is tried again, first and at most.
const RETRYING: Duration = Duration::from_secs(1);
const RETRIED: Duration = Duration::from_secs(60);
/// How many times what lasts is tried again, for about a quarter of an hour: the next daemon
/// tries it anew where it is of the runner's own.
const RETRIES: u32 = 20;
/// How long a runner that let its record go is given to be gone itself.
const EXITING: Duration = Duration::from_secs(1);
/// How long what a dead runner left is killed again, until nothing of it is there.
const KILLING: Duration = Duration::from_secs(5);
/// How long a runner whose link closed is given to end, after which it is let be.
const ENDING: Duration = Duration::from_secs(60);

/// What a dead runner left that is still to be settled.
pub(super) struct Owed {
    left: Left,
    /// Its record, where that could be kept apart from its slot.
    aside: Option<PathBuf>,
    due: Instant,
    pause: Duration,
    /// How often it failed for what lasts.
    lasted: u32,
}

impl Owed {
    fn new(left: Left, aside: Option<PathBuf>) -> Self {
        Self {
            left,
            aside,
            due: Instant::now(),
            pause: RETRYING,
            lasted: 0,
        }
    }
}

/// What the record of a runner says it left. None where it says nothing of a runner.
fn left_by(said: &Value) -> Option<Left> {
    let pid = said["pid"].as_u64().and_then(|pid| u32::try_from(pid).ok());
    Some(Left {
        workspace: said["workspace"].as_str()?.to_owned(),
        slot: said["slot"].as_str()?.to_owned(),
        pid: pid.filter(|pid| *pid > 1),
        started: said["started"].as_f64().unwrap_or(0.0),
        status: said["status"]
            .as_i64()
            .and_then(|one| i32::try_from(one).ok()),
    })
}

/// Removes a record, or empties it where it cannot be, so that nobody reads a number off it that
/// may be another's by then.
fn forgets(record: &Path) -> std::io::Result<()> {
    match fs::remove_file(record) {
        Err(why) if why.kind() != ErrorKind::NotFound => fs::write(record, ""),
        _ => Ok(()),
    }
}

/// What a runner's record says, or nothing where it cannot be read.
pub fn recorded(record: &Path) -> Value {
    fs::read(record)
        .ok()
        .and_then(|said| serde_json::from_slice(&said).ok())
        .unwrap_or(Value::Null)
}

/// Every record there is, by what was listed of their directory. A runner may have replaced its own
/// meanwhile, which is then listed under no name; the lock beside it is never replaced.
pub(super) fn records(listed: impl Iterator<Item = PathBuf>) -> BTreeSet<PathBuf> {
    let is = |one: &Path, kind: &str| one.extension().is_some_and(|its| its == kind);
    let of = |one: PathBuf| match is(&one, "lock") {
        true => one.with_extension(""),
        false => one,
    };
    let records = listed.map(of).filter(|one| is(one, "json"));
    records.filter(|one| one.exists()).collect()
}

fn beside(record: &Path) -> PathBuf {
    let mut lock = record.as_os_str().to_owned();
    lock.push(".lock");
    lock.into()
}

/// Takes a lock without waiting: whether it was to be had.
fn locks(file: &File, how: i32) -> std::io::Result<bool> {
    // SAFETY: the descriptor is this file's, open for as long as the call.
    if unsafe { libc::flock(file.as_raw_fd(), how | libc::LOCK_NB) } == 0 {
        return Ok(true);
    }
    match std::io::Error::last_os_error() {
        why if why.kind() == ErrorKind::WouldBlock => Ok(false),
        why => Err(why),
    }
}

/// A lock let go as this is dropped. Said, rather than left to the file's closing: a program being
/// started this moment has the file open too until it runs, and would keep it locked till then.
struct Unlocks(File);

impl Drop for Unlocks {
    fn drop(&mut self) {
        let _ = locks(&self.0, libc::LOCK_UN);
    }
}

/// Whether the runner a record is of still runs: whether it holds that record's lock.
pub fn running(record: &Path) -> bool {
    let Ok(held) = File::open(beside(record)).map(Unlocks) else {
        return false;
    };
    matches!(locks(&held.0, libc::LOCK_SH), Ok(false))
}

/// Takes the lock of a runner's record for as long as the file is held, or None where another
/// runner holds it. One only being looked at, for a moment, is tried for again.
pub fn holding(record: &Path) -> std::io::Result<Option<File>> {
    let at = beside(record);
    let held = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .open(&at)
        .map_err(|why| std::io::Error::new(why.kind(), epic::whole(&why, &at)))?;
    let until = Instant::now() + Duration::from_millis(500);
    loop {
        if locks(&held, libc::LOCK_EX)? {
            return Ok(Some(held));
        }
        if Instant::now() > until {
            return Ok(None);
        }
        std::thread::sleep(Duration::from_millis(5));
    }
}

/// Signals a runner's process group, which it leads: it, and every program it started.
pub fn signal(pid: i32, how: i32) {
    if pid <= 1 {
        return;
    }
    // SAFETY: plain system calls on numbers.
    unsafe {
        let group = libc::getpgid(pid);
        if group < 0 {
            return;
        }
        if group == libc::getpgid(0) {
            libc::kill(pid, how);
        } else {
            libc::killpg(group, how);
        }
    }
}

impl Hosts {
    /// Starts the runner of a host apart from this daemon, and waits for it to dial in.
    ///
    /// One already running there dials by itself: it is waited for as it is, or is the answer where
    /// it has. One still on its way out is waited out, and another started after it, with `env`
    /// beside this one's own.
    pub(super) async fn starts(
        self: &Arc<Self>,
        workspace: &str,
        slot: &str,
        env: Vec<(String, String)>,
    ) -> anyhow::Result<Arc<Hosted>> {
        let record = self.places.host_record(workspace, slot);
        let (sends, mut waiting) = oneshot::channel();
        {
            let mut state = lock(&self.state);
            // One that dialled since this was asked for was handed to nobody, and dials no more.
            let held = state.find(workspace, slot);
            if let Some(held) = held.filter(|one| !one.peer.is_closed()) {
                return Ok(held.clone());
            }
            state.waiting.insert(record.clone(), sends);
        }
        let until = Instant::now() + HOLDING + PATIENCE;
        let mut started = false;
        let said = loop {
            let tried = tokio::time::timeout(Duration::from_millis(100), &mut waiting).await;
            match tried {
                Ok(Ok(hosted)) => break Ok(hosted),
                Ok(Err(_)) => break Err(anyhow::anyhow!("another start took its place")),
                Err(_) => {}
            }
            if let Err(why) = foreign(&record) {
                break Err(why.into());
            }
            if !running(&record) {
                if started {
                    break Err(anyhow::anyhow!(
                        "the runner ended before it came up; daemon.log says why"
                    ));
                }
                // What the last one left, which the next writes its own record over.
                let settled = self.settles(&record).await;
                if let Err(why) = &settled {
                    unsettled(&record, why);
                }
                // Not where another is at it, or a runner has just taken it.
                if settled.unwrap_or(true) {
                    match self.detaches(workspace, slot, &env).await {
                        Ok(took) => started = took,
                        Err(why) => break Err(why),
                    }
                }
            }
            if Instant::now() > until {
                break Err(anyhow::anyhow!("the runner did not come up in time"));
            }
        };
        if said.is_err() {
            lock(&self.state).waiting.remove(&record);
        }
        said
    }

    /// Starts one runner, and answers whether it took its record: another may hold it.
    async fn detaches(
        &self,
        workspace: &str,
        slot: &str,
        env: &[(String, String)],
    ) -> anyhow::Result<bool> {
        self.places.ensure_dirs()?;
        let log = OpenOptions::new()
            .create(true)
            .append(true)
            .mode(0o600)
            .open(self.places.machine.join("daemon.log"))?;
        let (reading, telling) = pipe()?;
        let fd = telling.as_raw_fd();
        // Found once, here: a runner started for a chat need not look for it again. Where there is
        // none, whatever needs one says so.
        let python = tokio::task::spawn_blocking(plugins::fills_in).await?;
        let mut command = myself()?;
        command.env("TMPDIR", temporary());
        if let Some(python) = python {
            command.env(plugins::FILLED_IN, python);
        }
        command
            .envs(env.iter().map(|(name, value)| (name, value)))
            .args(["runner", "--workspace", workspace, "--slot", slot])
            .args(["--ready-fd", &fd.to_string()])
            .stdin(Stdio::null())
            .stdout(log.try_clone()?)
            .stderr(log);
        apart(&mut command);
        // SAFETY: only async-signal-safe calls between the fork and the exec.
        unsafe {
            command.pre_exec(move || {
                // A session and a process group of its own, which outlive this daemon's.
                if libc::setsid() < 0 || libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
                Ok(())
            });
        }
        let mut child = tokio::process::Command::from(command)
            .spawn()
            .context("hmz-daemon runner")?;
        drop(telling);
        tokio::spawn(async move { child.wait().await });
        let said = tokio::time::timeout(PATIENCE, line(reading)).await;
        let said = said.unwrap_or_else(|_| Ok(String::new()))?;
        match said.trim() {
            "listening" => Ok(true),
            said if said.contains(" is held by pid ") => Ok(false),
            "" => bail!("it ended before it came up; daemon.log says why"),
            said => bail!("the runner could not start: {said}"),
        }
    }

    /// Takes in hand every runner a daemon before this one left: each still running dials by
    /// itself, and is waited for a few seconds; what one that ended left is settled.
    pub async fn adopted(self: &Arc<Self>) {
        let hosts = self.places.machine.join("hosts");
        let listed = fs::read_dir(&hosts).into_iter().flatten().flatten();
        let (expected, ended): (Vec<_>, Vec<_>) = records(listed.map(|one| one.path()))
            .into_iter()
            .partition(|one| running(one));
        for record in ended {
            let hosts = self.clone();
            let aside = left_by(&recorded(&record)).filter(|left| hosts.aside(left) == record);
            tokio::spawn(async move {
                match aside {
                    Some(left) => hosts.ends_runs(Owed::new(left, Some(record))).await,
                    None => hosts.sees_settled(&record).await,
                }
            });
        }
        // One an earlier build's process holds never dials here.
        let ours = |record: &PathBuf| recorded(record).get("workspace").is_some();
        let expected: Vec<PathBuf> = expected.into_iter().filter(ours).collect();
        let until = Instant::now() + REDIALLING;
        while Instant::now() < until {
            let held = self.listed();
            let here = |record: &PathBuf| held.iter().any(|one| one.record == *record);
            if expected.iter().all(|one| here(one) || !running(one)) {
                break;
            }
            tokio::time::sleep(Duration::from_millis(50)).await;
        }
        lock(&self.state).since = Some(Instant::now());
    }

    /// Waits for a runner whose link closed to end, and settles what it left. One that dials
    /// again is let be.
    pub(super) async fn outlasts(self: &Arc<Self>, hosted: &Arc<Hosted>) {
        let until = Instant::now() + ENDING;
        while running(&hosted.record) {
            if Instant::now() > until || self.get(&hosted.workspace, &hosted.slot).is_some() {
                return;
            }
            tokio::time::sleep(Duration::from_millis(200)).await;
        }
        self.sees_settled(&hosted.record).await;
        self.sweeps(&hosted.workspace);
    }

    /// Settles what a runner that has ended left, unless another holds its record: a runner, or
    /// one that settles it, which sees to the rest.
    pub(super) async fn sees_settled(self: &Arc<Self>, record: &Path) {
        loop {
            match self.settles(record).await {
                // Only looked at, for a moment.
                Ok(false) if !running(record) => {
                    tokio::time::sleep(Duration::from_millis(20)).await;
                }
                Ok(_) => return,
                Err(why) => return unsettled(record, &why),
            }
        }
    }

    /// Removes the record of a runner that has ended, killing what is left of its group and
    /// settling its runs first where it did not end well: locked meanwhile, so that no runner
    /// starts on it. False where it is held, by a runner or by another settling it.
    ///
    /// The slot is free though its runs could not be settled: until they are, the record is kept
    /// apart from it. What a runner left keeps nobody from its slot, and a number is killed the
    /// once.
    pub(super) async fn settles(self: &Arc<Self>, record: &Path) -> std::io::Result<bool> {
        let held = match File::open(beside(record)) {
            Ok(held) => Unlocks(held),
            Err(why) if why.kind() == ErrorKind::NotFound => {
                let _ = fs::remove_file(record);
                return Ok(true);
            }
            Err(why) => return Err(why),
        };
        if !locks(&held.0, libc::LOCK_EX)? {
            return Ok(false);
        }
        self.unsockets(record);
        if !record.exists() {
            return Ok(true);
        }
        let mut said = recorded(record);
        let well = said["state"] == "ended" && said["status"] == json!(0);
        let whose = (
            record.to_owned(),
            said["pid"].as_i64(),
            said["started"].to_string(),
        );
        // Its number may be another's by the next time, where its record cannot be changed.
        let first = lock(&self.state).settled.insert(whose.clone());
        if let Some(left) = left_by(&said).filter(|_| first && !well) {
            let pid = left.pid.and_then(|pid| i32::try_from(pid).ok());
            let killed = said["group_killed"] == json!(true) || before_boot(&said["started"]);
            if let Some(pid) = pid.filter(|_| !killed) {
                kills_left(pid).await;
                // Before anything else is waited for: this daemon may be gone the next moment, and
                // by the time of another the number may be any program's.
                said["group_killed"] = json!(true);
                if let Err(why) = atomic_write(record, format!("{said}\n").as_bytes(), 0o600) {
                    logs(format_args!(
                        "the record of a dead runner does not say that its group was killed: {why:#}"
                    ));
                }
            }
            let aside = self.aside(&left);
            let aside = fs::rename(record, &aside).is_ok().then_some(aside);
            self.ends_runs(Owed::new(left, aside)).await;
        }
        forgets(record)?;
        lock(&self.state).settled.remove(&whose);
        Ok(true)
    }

    /// Where the record of a runner whose group was killed is kept until its runs are settled:
    /// apart from its slot, which another may have by then. That it is there says that there is
    /// nobody left to kill.
    fn aside(&self, left: &Left) -> PathBuf {
        let Left { slot, started, .. } = left;
        let own = format!("{slot}\0{}\0{started}", left.pid.unwrap_or(0));
        self.places.host_record(&left.workspace, &own)
    }

    /// Settles what a dead runner left and forgets it, or has that tried again later.
    async fn ends_runs(self: &Arc<Self>, mut owed: Owed) {
        let left = &owed.left;
        let settling = lock(&self.settling).clone();
        let ended = match settling.context("nothing settles them") {
            Ok(settling) => settling.settles(left).await,
            Err(why) => Err(why),
        };
        let why = match ended {
            Ok(()) => match owed.aside.as_deref().map_or(Ok(()), forgets) {
                Ok(()) => return,
                Err(why) => epic::Unsettled::Own(why).into(),
            },
            Err(why) => why,
        };
        let workspace = left.workspace.clone();
        if owed.pause == RETRYING {
            logs(format_args!(
                "the runs of the runner of {workspace} could not be settled: {why:#}"
            ));
        }
        let unsettled = why.downcast_ref::<epic::Unsettled>();
        if unsettled.is_some_and(epic::Unsettled::lasts) {
            owed.lasted += 1;
            // All that is known to be its own is ended.
            if owed.lasted > RETRIES && matches!(unsettled, Some(epic::Unsettled::Unread(_))) {
                let _ = owed.aside.as_deref().map(forgets);
                return logs(format_args!(
                    "one of {workspace} cannot be read, whoever left it as it is: {why:#}"
                ));
            }
            if owed.lasted > RETRIES {
                return logs(format_args!(
                    "the runs of the runner of {workspace} are left to the next daemon: {why:#}"
                ));
            }
        }
        owed.due = Instant::now() + owed.pause;
        owed.pause = (owed.pause * 2).min(RETRIED);
        match lock(&self.state).unsettled.entry(workspace.clone()) {
            Entry::Occupied(mut others) => {
                let (others, joined) = others.get_mut();
                others.push(owed);
                joined.notify_one();
            }
            Entry::Vacant(none) => {
                none.insert((vec![owed], Arc::default()));
                tokio::spawn(self.clone().ends_runs_yet(workspace));
            }
        }
    }

    /// Tries again to settle what dead runners left in a workspace, each as it is due, until none
    /// is left or this daemon goes.
    fn ends_runs_yet(self: Arc<Self>, workspace: String) -> BoxFuture<'static, ()> {
        Box::pin(async move {
            loop {
                let (due, joined) = {
                    let mut state = lock(&self.state);
                    let (others, joined) = &state.unsettled[&workspace];
                    let Some(due) = others.iter().map(|one| one.due).min() else {
                        state.unsettled.remove(&workspace);
                        return;
                    };
                    (due, joined.clone())
                };
                // Another may be due before it.
                if timeout_at(due, joined.notified()).await.is_ok() {
                    continue;
                }
                let owed = {
                    let mut state = lock(&self.state);
                    if state.releasing {
                        return;
                    }
                    let (others, _) = state.unsettled.get_mut(&workspace).expect("kept above");
                    let at = others.iter().position(|one| one.due == due);
                    others.swap_remove(at.expect("only this takes any"))
                };
                self.ends_runs(owed).await;
            }
        })
    }

    /// Removes a folderless workspace once nothing is left of it: no epic nor chat recorded, and
    /// no host in it. A workspace that is somebody's folder is never touched.
    pub fn sweeps(&self, workspace: &str) {
        let at = Path::new(workspace);
        let holding = self.places.state.join("nofolder");
        let owned = holding
            .canonicalize()
            .is_ok_and(|one| Some(&*one) == at.parent());
        let recorded = [self.places.epics_dir(), self.places.chats_dir()];
        let recorded = || recorded.iter().any(|kept| holds_any(&under(kept, at)));
        let held = {
            let state = lock(&self.state);
            state.held.iter().any(|one| one.workspace == workspace)
                || state.starting.keys().any(|one| one.0 == workspace)
        };
        if owned && !holding.is_symlink() && !held && !recorded() {
            let _ = fs::remove_dir_all(at);
        }
    }
}

/// This program, to be started again. The path of one replaced or removed since it was started, as
/// an upgrade does, names it no more; what runs is still to be had from `/proc`.
fn myself() -> std::io::Result<Command> {
    let said = std::env::current_exe()?;
    let running = Path::new("/proc/self/exe");
    if said.is_file() || !running.exists() {
        return Ok(Command::new(said));
    }
    let mut command = Command::new(running);
    command.arg0("hmz-daemon");
    Ok(command)
}

/// Says that nothing can be told of a dead runner's record, or done with it.
fn unsettled(record: &Path, why: &std::io::Error) {
    logs(format_args!("{} is left as it is: {why}", record.display()));
}

/// Whether a runner started before this machine did, or does not say when: nothing it started is
/// left, and its number is anybody's.
fn before_boot(started: &Value) -> bool {
    // Both count while the machine sleeps too.
    #[cfg(target_os = "linux")]
    const UP: libc::clockid_t = libc::CLOCK_BOOTTIME;
    #[cfg(not(target_os = "linux"))]
    const UP: libc::clockid_t = libc::CLOCK_MONOTONIC;
    let mut up = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    // SAFETY: `up` is a timespec for the length of the call.
    if unsafe { libc::clock_gettime(UP, &mut up) } != 0 {
        return true;
    }
    let now = SystemTime::now().duration_since(SystemTime::UNIX_EPOCH);
    let booted = now.map_or(0.0, |one| one.as_secs_f64()) - up.tv_sec as f64;
    started.as_f64().is_none_or(|started| started < booted)
}

/// Kills what a dead runner started, which outlives it in its process group and keeps its number
/// from being given again. A process that runs under that very number says that nothing of the
/// group was left, and that the number is another's by now, unless it is the runner on its way
/// out.
///
/// Where the number was given again, and the program it was given to has ended too, reaped or
/// not, nothing here tells its group from the runner's: what is left of it is killed.
async fn kills_left(pid: i32) {
    let until = Instant::now() + EXITING;
    while exists(pid) {
        if Instant::now() > until {
            return logs(format_args!(
                "the pid {pid} of a dead runner is another's by now"
            ));
        }
        tokio::time::sleep(Duration::from_millis(20)).await;
    }
    // SAFETY: a plain system call.
    if pid == unsafe { libc::getpgid(0) } {
        return;
    }
    // SAFETY: as above; a group of nobody's is refused.
    let kills = || unsafe { libc::killpg(pid, libc::SIGKILL) } == 0;
    if cfg!(target_os = "linux") {
        // Nobody comes to a group there as it is signalled, and one that nobody reaps stays in it.
        kills();
    } else if !kills_all(kills, || exists(pid)).await {
        logs(format_args!(
            "something of the group {pid} of a dead runner goes on"
        ));
    }
}

/// Kills a group until there is nobody in it. A system that looks up who is in one before it
/// signals each, as macOS does, says nothing to who is started between the two. False where some
/// are left though they were told for so long.
async fn kills_all(kills: impl Fn() -> bool, is_anothers: impl Fn() -> bool) -> bool {
    let until = Instant::now() + KILLING;
    while kills() {
        if Instant::now() > until {
            return false;
        }
        tokio::time::sleep(Duration::from_millis(5)).await;
        // Its number is given again once nobody is in it.
        if is_anothers() {
            break;
        }
    }
    true
}

/// Whether a process of a number runs. One that ended and that nobody has reaped does not.
pub fn exists(pid: i32) -> bool {
    // SAFETY: a plain system call that sends nothing.
    let there = unsafe { libc::kill(pid, 0) } == 0
        || std::io::Error::last_os_error().raw_os_error() == Some(libc::EPERM);
    there && !unreaped(pid)
}

/// Whether a process there is has ended, and waits to be reaped by whoever that falls to. Where
/// that cannot be told it has not: nothing is killed on a guess.
#[cfg(target_os = "linux")]
fn unreaped(pid: i32) -> bool {
    // SAFETY: plain system calls; the descriptor is owned here from its making, and `polled`
    // lives as long as the call.
    unsafe {
        let held = libc::syscall(libc::SYS_pidfd_open, pid, 0);
        if held < 0 {
            return false;
        }
        let held = OwnedFd::from_raw_fd(held as i32);
        let mut polled = libc::pollfd {
            fd: held.as_raw_fd(),
            events: libc::POLLIN,
            revents: 0,
        };
        // Readable once it has ended.
        libc::poll(&mut polled, 1, 0) == 1
    }
}

/// The same, one left to this process to reap being reaped.
#[cfg(not(target_os = "linux"))]
fn unreaped(pid: i32) -> bool {
    // SAFETY: a plain system call that asks for no status.
    let own = unsafe { libc::waitpid(pid, std::ptr::null_mut(), libc::WNOHANG) == pid };
    #[cfg(target_vendor = "apple")]
    let own = own || crate::lifecycle::unreaped(pid).is_some();
    own
}

/// Whether a directory has anything in it, or cannot be told to have nothing.
fn holds_any(at: &Path) -> bool {
    match fs::read_dir(at) {
        Ok(mut there) => there.next().is_some(),
        Err(why) => why.kind() != ErrorKind::NotFound,
    }
}

/// Refuses a slot whose record an earlier build's process holds, which never dials here.
fn foreign(record: &Path) -> Result<(), RpcError> {
    let said = recorded(record);
    if !said.is_object() || said.get("workspace").is_some() || !running(record) {
        return Ok(());
    }
    let pid = said.get("pid").map_or("?".to_owned(), Value::to_string);
    Err(RpcError::conflict(format!(
        "these runs are held by an earlier Humanize (pid {pid}); stop it with that version"
    )))
}

/// A pipe that no program started is handed, but by its number.
fn pipe() -> std::io::Result<(OwnedFd, OwnedFd)> {
    let mut ends = [0; 2];
    // SAFETY: `ends` holds two descriptors, each owned once from here.
    unsafe {
        if libc::pipe(ends.as_mut_ptr()) < 0 {
            return Err(std::io::Error::last_os_error());
        }
        for end in ends {
            libc::fcntl(end, libc::F_SETFD, libc::FD_CLOEXEC);
        }
        Ok((OwnedFd::from_raw_fd(ends[0]), OwnedFd::from_raw_fd(ends[1])))
    }
}

/// The first line of a pipe, or all of it where it ends without one.
async fn line(from: OwnedFd) -> std::io::Result<String> {
    let mut from = BufReader::new(Receiver::from_owned_fd(from)?);
    let mut said = Vec::new();
    from.read_until(b'\n', &mut said).await?;
    Ok(String::from_utf8_lossy(&said).into_owned())
}

#[cfg(test)]
mod tests {
    use std::cell::Cell;

    use super::*;

    /// REQ-DAEMON-026: one that came to a group as it was killed is killed after, however many come
    /// so one after another; one that does not end is not waited for in vain; and what is told is
    /// never another's group.
    #[tokio::test(start_paused = true)]
    async fn who_comes_to_a_group_as_it_is_killed_is_killed_too() {
        // How many times somebody is there, when the number is another's, and how often it is told.
        for (comes, anothers, told) in [(0, 100, 1), (1, 100, 2), (7, 100, 8), (7, 3, 3)] {
            let times = Cell::new(0);
            let kills = || {
                times.set(times.get() + 1);
                times.get() <= comes
            };
            assert!(kills_all(kills, || times.get() >= anothers).await);
            assert_eq!(times.get(), told, "{comes}");
        }
        let began = Instant::now();
        assert!(!kills_all(|| true, || false).await);
        assert!(began.elapsed() < KILLING * 2);
    }
}
