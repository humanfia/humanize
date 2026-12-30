//! A directory of this machine as an environment, and a terminal a test types into and reads.

use std::collections::{BTreeSet, VecDeque};
use std::io::{Read, Write};
use std::os::fd::{AsFd, AsRawFd, OwnedFd};
use std::os::unix::process::ExitStatusExt;
use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Arc, Mutex};
use std::time::{Duration, UNIX_EPOCH};

use async_trait::async_trait;
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::env::{Command, Entry, EntryKind, EnvDriver, Hardware, Placement, Pty, Ran};
use hmz_daemon::wire::harness;
use serde_json::json;
use tokio::io::unix::AsyncFd;
use tokio::sync::{Notify, watch};

/// What a machine with everything serves.
pub const EVERYTHING: &[&str] = &[
    "FilesEnvMixin",
    "ShellEnvMixin",
    "BashEnvMixin",
    "GitEnvMixin",
    "TemporaryClonedDirEnvMixin",
];

pub struct Machine {
    pub driver: String,
    pub workdir: String,
    /// Where the workdir is, for one said under `~`.
    at: PathBuf,
    /// The home a leading `~` is.
    pub home: PathBuf,
    pub serves: Vec<&'static str>,
    /// Laid over what a program is given.
    pub env: Vec<(String, String)>,
    /// What `/bin/sh` is there, where it is not this machine's own.
    pub shell: Vec<String>,
    /// Whether its terminals are [`Typed`], and its programs what `answers` says.
    pub typed: bool,
    pub ptys: Mutex<Vec<Arc<Typed>>>,
    pub answers: Mutex<Option<Ran>>,
    pub ran: Mutex<Vec<Vec<String>>>,
    /// How long each command was given.
    pub limits: Mutex<Vec<Option<Duration>>>,
    pub reads: Mutex<u32>,
    pub rewound: Mutex<Vec<String>>,
    /// What a rewind says as it starts, and waits for before it is done.
    pub rewinds: Mutex<Option<Arc<(Notify, Notify)>>>,
    /// Whether a rewind given up writes still, which whatever is asked next waits for.
    pub dies: watch::Sender<bool>,
    /// A link put in the place of a path, and what it leads to, once a command has run.
    pub swaps: Mutex<Option<(PathBuf, PathBuf)>>,
    /// Set for a machine that answers nothing.
    pub stuck: Mutex<bool>,
}

impl Machine {
    pub fn at(workdir: &Path) -> Self {
        Self {
            driver: "local".to_owned(),
            workdir: workdir.to_string_lossy().into_owned(),
            at: workdir.to_owned(),
            home: workdir.to_owned(),
            serves: EVERYTHING.to_vec(),
            env: Vec::new(),
            shell: Vec::new(),
            typed: false,
            ptys: Mutex::default(),
            answers: Mutex::default(),
            ran: Mutex::default(),
            limits: Mutex::default(),
            reads: Mutex::default(),
            rewound: Mutex::default(),
            rewinds: Mutex::default(),
            dies: watch::Sender::new(false),
            swaps: Mutex::default(),
            stuck: Mutex::default(),
        }
    }

    /// One whose workdir is said under the home its machine alone knows.
    pub fn homely(home: &Path, under: &str) -> Self {
        Self {
            driver: "ssh".to_owned(),
            workdir: format!("~/{under}"),
            at: home.join(under),
            home: home.to_owned(),
            ..Self::at(home)
        }
    }

    /// Another machine, whose workdir is spelled `workdir` there and is really kept in `at`.
    pub fn far(workdir: &Path, at: &Path) -> Self {
        Self {
            driver: "ssh".to_owned(),
            workdir: workdir.to_string_lossy().into_owned(),
            ..Self::at(at)
        }
    }

    /// One whose terminals are typed into and read by a test.
    pub fn typed(workdir: &Path) -> Self {
        Self {
            typed: true,
            ..Self::at(workdir)
        }
    }

    pub fn pty_at(&self, n: usize) -> Arc<Typed> {
        self.ptys.lock().unwrap()[n].clone()
    }

    /// Where a path is. A relative one that leads out of the workdir is refused.
    fn path(&self, path: &str) -> Result<PathBuf, Failure> {
        match path.strip_prefix('~') {
            Some("") => return Ok(self.home.clone()),
            Some(rest) if rest.starts_with('/') => {
                return Ok(self.home.join(rest.trim_start_matches('/')));
            }
            _ if path.starts_with('/') => return Ok(path.into()),
            _ => {}
        }
        let whole = self.at.join(path);
        let there = whole
            .ancestors()
            .find(|one| one.symlink_metadata().is_ok())
            .and_then(|one| one.canonicalize().ok());
        let top = self.at.canonicalize().map_err(|why| no(&why, "enter it"))?;
        if there.is_none_or(|one| !one.starts_with(top)) {
            let why = format!("could not reach {path}: it leads out of {}", self.workdir);
            return Err(Failure::new("EnvPermissionDenied", why));
        }
        Ok(whole)
    }

    async fn answering(&self) {
        let mut dies = self.dies.subscribe();
        let _ = dies.wait_for(|one| !*one).await;
        if *self.stuck.lock().unwrap() {
            std::future::pending::<()>().await;
        }
    }

    fn command(&self, program: &str) -> std::process::Command {
        let mut command = std::process::Command::new(program);
        command.current_dir(&self.at).env("HOME", &self.home);
        for name in ["GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL"] {
            command.env(
                name,
                if name.ends_with("GLOBAL") {
                    "/dev/null"
                } else {
                    "1"
                },
            );
        }
        command.envs(self.env.iter().cloned());
        command
    }
}

fn no(why: &std::io::Error, doing: &str) -> Failure {
    let kind = match why.kind() {
        std::io::ErrorKind::NotFound | std::io::ErrorKind::NotADirectory => "EnvFileNotFound",
        std::io::ErrorKind::PermissionDenied => "EnvPermissionDenied",
        _ => "EnvError",
    };
    Failure::new(kind, format!("could not {doing}: {why}"))
}

fn entry(at: &Path) -> std::io::Result<Entry> {
    let found = std::fs::symlink_metadata(at)?;
    let kind = match found.file_type() {
        one if one.is_symlink() => EntryKind::Link,
        one if one.is_dir() => EntryKind::Dir,
        one if one.is_file() => EntryKind::File,
        _ => EntryKind::Other,
    };
    let link = std::fs::read_link(at).ok();
    Ok(Entry {
        name: at
            .file_name()
            .map_or("..".into(), |one| one.to_string_lossy().into_owned()),
        kind,
        size: found.len(),
        mtime: found
            .modified()?
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_secs_f64(),
        target: link.map(|one| one.to_string_lossy().into_owned()),
    })
}

#[async_trait]
impl EnvDriver for Machine {
    fn driver(&self) -> &str {
        &self.driver
    }
    fn provider(&self) -> &str {
        ""
    }
    fn workdir(&self) -> &str {
        &self.workdir
    }
    fn spelled(&self) -> String {
        format!("{}/{}", self.driver, self.workdir)
    }
    fn capabilities(&self) -> BTreeSet<String> {
        self.serves.iter().map(|one| (*one).to_owned()).collect()
    }
    fn hardware(&self) -> Hardware {
        Hardware {
            cpus: 4,
            memory: 8 << 30,
            gpus: 0,
            gpu_memory: 0,
        }
    }
    fn available(&self) -> bool {
        true
    }
    fn placement(&self) -> Placement {
        Placement {
            wire: harness::Placement {
                driver: self.driver.clone(),
                provider: String::new(),
                workdir: self.workdir.clone(),
                anchor: None,
                env: Some("repo".to_owned()),
                harness: None,
                unfenced: None,
                machine_id: None,
                uid: None,
            },
            env: String::new(),
            machine: None,
        }
    }

    async fn exec(
        &self,
        command: Command,
        limit: Option<Duration>,
        _env: &[(String, Option<String>)],
    ) -> Result<Ran, Failure> {
        self.answering().await;
        let mut argv = match command {
            Command::Argv(argv) => argv,
            Command::Script(script) => vec!["bash".to_owned(), "-c".to_owned(), script],
        };
        if argv[0] == "/bin/sh" && !self.shell.is_empty() {
            argv.splice(..1, self.shell.iter().cloned());
        }
        self.ran.lock().unwrap().push(argv.clone());
        self.limits.lock().unwrap().push(limit);
        if let Some(ran) = self.answers.lock().unwrap().clone() {
            return Ok(ran);
        }
        let mut command = tokio::process::Command::from(self.command(&argv[0]));
        command.args(&argv[1..]).process_group(0);
        command
            .stdin(Stdio::null())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped());
        let mut child = command.spawn().map_err(|why| no(&why, &argv[0]))?;
        let group = nix::unistd::Pid::from_raw(child.id().unwrap() as i32);
        let (mut out, mut err) = (child.stdout.take().unwrap(), child.stderr.take().unwrap());
        let (mut said, mut wrote) = (Vec::new(), Vec::new());
        let ran = async {
            use tokio::io::AsyncReadExt;
            let _ = tokio::join!(out.read_to_end(&mut said), err.read_to_end(&mut wrote));
            child.wait().await
        };
        let limit = limit.unwrap_or(Duration::from_secs(3600));
        let ended = tokio::time::timeout(limit, ran).await;
        let text = |one: &[u8]| String::from_utf8_lossy(one).into_owned();
        let Ok(ended) = ended else {
            let _ = nix::sys::signal::killpg(group, nix::sys::signal::Signal::SIGKILL);
            let why = Failure::new("EnvCommandTimeout", "it ran past its time, and was killed");
            let why = why.with("stdout", json!(text(&said)));
            return Err(why.with("stderr", json!(text(&wrote))));
        };
        let ended = ended.map_err(|why| no(&why, &argv[0]))?;
        if let Some((at, to)) = self.swaps.lock().unwrap().take() {
            std::fs::rename(&at, at.with_extension("was")).unwrap();
            std::os::unix::fs::symlink(to, at).unwrap();
        }
        Ok(Ran {
            status: ended
                .code()
                .unwrap_or_else(|| 128 + ended.signal().unwrap_or(0)),
            stdout: text(&said),
            stderr: text(&wrote),
        })
    }

    async fn read(&self, path: &str) -> Result<Vec<u8>, Failure> {
        self.answering().await;
        *self.reads.lock().unwrap() += 1;
        std::fs::read(self.path(path)?).map_err(|why| no(&why, &format!("read {path}")))
    }
    async fn write(&self, path: &str, data: &[u8]) -> Result<(), Failure> {
        self.answering().await;
        let at = self.path(path)?;
        std::fs::create_dir_all(at.parent().unwrap())
            .and_then(|()| std::fs::write(at, data))
            .map_err(|why| no(&why, &format!("write {path}")))
    }
    async fn list(&self, path: &str) -> Result<Vec<Entry>, Failure> {
        self.answering().await;
        let found = std::fs::read_dir(self.path(path)?);
        let found = found.map_err(|why| no(&why, &format!("list {path}")))?;
        Ok(found
            .map(|one| entry(&one.unwrap().path()).unwrap())
            .collect())
    }
    async fn stat(&self, path: &str) -> Result<Entry, Failure> {
        self.answering().await;
        entry(&self.path(path)?).map_err(|why| no(&why, &format!("look at {path}")))
    }
    async fn mkdir(&self, path: &str) -> Result<(), Failure> {
        std::fs::create_dir_all(self.path(path)?).map_err(|why| no(&why, "make it"))
    }
    async fn rename(&self, path: &str, to: &str) -> Result<(), Failure> {
        let (from, to) = (self.path(path)?, self.path(to)?);
        let is_itself = from.components().eq(to.components());
        if !is_itself && from.symlink_metadata().is_ok() && to.symlink_metadata().is_ok() {
            let why = format!(
                "could not move {}: {} is already there",
                from.display(),
                to.display()
            );
            return Err(Failure::new("EnvError", why));
        }
        std::fs::rename(from, to).map_err(|why| no(&why, "move it"))
    }
    async fn remove(&self, path: &str) -> Result<(), Failure> {
        let at = self.path(path)?;
        let found = at.symlink_metadata().map_err(|why| no(&why, "remove it"))?;
        let gone = if found.is_dir() {
            std::fs::remove_dir_all(at)
        } else {
            std::fs::remove_file(at)
        };
        gone.map_err(|why| no(&why, "remove it"))
    }

    async fn pty(
        &self,
        argv: Option<Vec<String>>,
        cols: u16,
        rows: u16,
    ) -> Result<Arc<dyn Pty>, Failure> {
        self.answering().await;
        if self.typed {
            assert_eq!(argv, None, "the machine's own login shell");
            let made = Arc::new(Typed::new(cols, rows));
            self.ptys.lock().unwrap().push(made.clone());
            return Ok(made);
        }
        let argv = argv.unwrap_or_else(|| vec!["/bin/sh".to_owned()]);
        let mut command = self.command(&argv[0]);
        command
            .args(&argv[1..])
            .env("PS1", "$ ")
            .env("TERM", "xterm-256color");
        Ok(Arc::new(
            Real::starts(command, cols, rows).map_err(|why| no(&why, "open a terminal"))?,
        ))
    }

    async fn subdir(&self, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        unreachable!("the desk derives nothing")
    }
    async fn worktree(
        &self,
        _: Option<&str>,
        _: Option<&str>,
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        unreachable!("the desk derives nothing")
    }
    async fn temp_clone(&self, _: &str, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        unreachable!("the desk derives nothing")
    }
    async fn destroy_temp_clone(&self, _: &str) -> Result<(), Failure> {
        unreachable!("the desk derives nothing")
    }
    async fn scratch(&self, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        unreachable!("the desk derives nothing")
    }
    async fn destroy_scratch(&self, _: &str) -> Result<(), Failure> {
        unreachable!("the desk derives nothing")
    }
    async fn snapshot(&self, _: Option<&str>) -> Result<String, Failure> {
        unreachable!("the desk takes none")
    }
    async fn rewind(&self, git_ref: &str, fetches: bool) -> Result<(), Failure> {
        assert!(!fetches, "nothing is fetched for a panel");
        if git_ref == "nope" {
            let why = "could not rewind it: git knows no commit nope";
            return Err(Failure::new("RewindError", why));
        }
        let waits = self.rewinds.lock().unwrap().clone();
        if let Some(waits) = waits {
            let given_up = Dies(&self.dies);
            waits.0.notify_one();
            waits.1.notified().await;
            std::mem::forget(given_up);
        }
        self.rewound.lock().unwrap().push(git_ref.to_owned());
        Ok(())
    }
    async fn snapshots(&self) -> Result<Vec<String>, Failure> {
        Ok(vec!["refs/hmz/snapshots/a".to_owned()])
    }
    async fn released(&self) {}
    async fn close(&self) {}
}

struct Dies<'a>(&'a watch::Sender<bool>);

impl Drop for Dies<'_> {
    fn drop(&mut self) {
        self.0.send_replace(true);
    }
}

/// A terminal that echoes what is typed and prints what a test has it print.
pub struct Typed {
    pub size: Mutex<(u16, u16)>,
    out: Mutex<VecDeque<Vec<u8>>>,
    moved: Notify,
    pub reads: Mutex<u32>,
    ended: Mutex<Option<i32>>,
    pub killed: Mutex<bool>,
}

impl Typed {
    fn new(cols: u16, rows: u16) -> Self {
        Self {
            size: Mutex::new((cols, rows)),
            out: Mutex::default(),
            moved: Notify::new(),
            reads: Mutex::default(),
            ended: Mutex::default(),
            killed: Mutex::default(),
        }
    }

    pub fn prints(&self, data: &[u8]) {
        self.out.lock().unwrap().push_back(data.to_vec());
        self.moved.notify_waiters();
    }

    pub fn ends(&self, status: i32) {
        self.ended.lock().unwrap().get_or_insert(status);
        self.moved.notify_waiters();
    }

    pub fn is_killed(&self) -> bool {
        *self.killed.lock().unwrap()
    }

    pub fn unread(&self) -> usize {
        self.out.lock().unwrap().len()
    }
}

#[async_trait]
impl Pty for Typed {
    async fn read(&self) -> Vec<u8> {
        *self.reads.lock().unwrap() += 1;
        loop {
            let moved = self.moved.notified();
            tokio::pin!(moved);
            moved.as_mut().enable();
            if let Some(data) = self.out.lock().unwrap().pop_front() {
                return data;
            }
            if self.ended.lock().unwrap().is_some() {
                return Vec::new();
            }
            moved.await;
        }
    }
    async fn write(&self, data: &[u8]) {
        self.prints(data);
    }
    async fn resize(&self, cols: u16, rows: u16) {
        // As long as a machine far away may take, and some longer than others.
        tokio::time::sleep(Duration::from_millis(rows.into())).await;
        *self.size.lock().unwrap() = (cols, rows);
    }
    async fn wait(&self) -> i32 {
        loop {
            let moved = self.moved.notified();
            tokio::pin!(moved);
            moved.as_mut().enable();
            if let Some(status) = *self.ended.lock().unwrap() {
                return status;
            }
            moved.await;
        }
    }
    async fn kill(&self) {
        *self.killed.lock().unwrap() = true;
        self.ends(137);
    }
}

/// A program on a real terminal.
struct Real {
    master: AsyncFd<OwnedFd>,
    child: Mutex<std::process::Child>,
}

impl Real {
    fn starts(mut command: std::process::Command, cols: u16, rows: u16) -> std::io::Result<Self> {
        use std::os::unix::process::CommandExt;
        let pair = nix::pty::openpty(&window(cols, rows), None)?;
        let slave = std::fs::File::from(pair.slave);
        command
            .stdin(slave.try_clone()?)
            .stdout(slave.try_clone()?)
            .stderr(slave);
        // SAFETY: two system calls that are async-signal-safe.
        unsafe {
            command.pre_exec(|| {
                nix::unistd::setsid()?;
                match libc::ioctl(0, libc::TIOCSCTTY as _, 0) {
                    0 => Ok(()),
                    _ => Err(std::io::Error::last_os_error()),
                }
            });
        }
        let child = command.spawn()?;
        nix::fcntl::fcntl(
            pair.master.as_fd(),
            nix::fcntl::FcntlArg::F_SETFL(nix::fcntl::OFlag::O_NONBLOCK),
        )?;
        Ok(Self {
            // SAFETY: the descriptor is owned by what registers it.
            master: unsafe { AsyncFd::register(pair.master) }?,
            child: Mutex::new(child),
        })
    }
}

fn window(cols: u16, rows: u16) -> nix::pty::Winsize {
    nix::pty::Winsize {
        ws_row: rows,
        ws_col: cols,
        ws_xpixel: 0,
        ws_ypixel: 0,
    }
}

#[async_trait]
impl Pty for Real {
    async fn read(&self) -> Vec<u8> {
        let mut some = vec![0; 1 << 16];
        loop {
            let mut ready = self.master.readable().await.unwrap();
            let read = ready.try_io(|one| {
                let mut file = std::fs::File::from(one.get_ref().try_clone()?);
                file.read(&mut some)
            });
            match read {
                Ok(Ok(read)) => {
                    some.truncate(read);
                    return some;
                }
                Ok(Err(_)) => return Vec::new(),
                Err(_) => {}
            }
        }
    }
    async fn write(&self, data: &[u8]) {
        let mut file = std::fs::File::from(self.master.get_ref().try_clone().unwrap());
        file.write_all(data).unwrap();
    }
    async fn resize(&self, cols: u16, rows: u16) {
        let size = window(cols, rows);
        // SAFETY: reads the one window it is handed.
        unsafe { libc::ioctl(self.master.get_ref().as_raw_fd(), libc::TIOCSWINSZ, &size) };
    }
    async fn wait(&self) -> i32 {
        // Asked once it has nothing more to print: it is about to end.
        for _ in 0..4000 {
            if let Ok(Some(ended)) = self.child.lock().unwrap().try_wait() {
                return ended
                    .code()
                    .unwrap_or_else(|| 128 + ended.signal().unwrap_or(0));
            }
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
        panic!("the program goes on with nothing on its terminal");
    }
    async fn kill(&self) {
        let _ = self.child.lock().unwrap().kill();
    }
}

impl Drop for Real {
    fn drop(&mut self) {
        let mut child = self.child.lock().unwrap();
        let _ = child.kill();
        let _ = child.wait();
    }
}
