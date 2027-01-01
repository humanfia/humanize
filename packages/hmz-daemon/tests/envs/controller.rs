//! A coganchor controller whose every target is this machine, for what
//! `protocol/coganchor/openrpc.json` says of `anchors.*`, `fs.*` and `exec.*`.

use std::collections::HashMap;
use std::fs::{self, File};
use std::io;
use std::os::fd::OwnedFd;
use std::os::unix::fs::MetadataExt;
use std::os::unix::process::ExitStatusExt;
use std::path::{Component, Path, PathBuf};
use std::process::Stdio;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use base64::Engine;
use base64::engine::general_purpose::STANDARD as BASE64;
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::reach::{Controller, ControllerSession};
use nix::errno::Errno;
use nix::fcntl::{FcntlArg, FdFlag, fcntl};
use serde_json::{Value, json};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWriteExt};
use tokio::process::{ChildStdin, Command};
use tokio::sync::mpsc::{self, UnboundedReceiver, UnboundedSender};
use tokio::sync::watch;
use tokio_util::sync::CancellationToken;

type Said = (String, Value);
type Hears = (UnboundedSender<Said>, Option<UnboundedReceiver<Said>>);

#[derive(Default)]
pub struct Double {
    /// Every call of every session, in order.
    pub asked: Mutex<Vec<Said>>,
    sessions: Mutex<Vec<Arc<Session>>>,
    /// The PATH of every command, where it is not this process's.
    pub path: Mutex<Option<String>>,
    /// What `/bin/sh` is there, where that is another than here.
    pub sh: Mutex<Option<PathBuf>>,
    /// The state directory of every user there, beside which they are at home, where neither is this
    /// process's.
    pub state: Mutex<Option<PathBuf>>,
    /// More variables of every user there.
    pub says: Mutex<HashMap<&'static str, String>>,
    /// Whether a terminal there cannot be held.
    pub holds_none: AtomicBool,
    /// Whether the target is a Mac, whose `/tmp` is a link to the `/private/tmp` that an anchor
    /// takes for `/tmp`.
    pub is_mac: AtomicBool,
    /// Why no anchor is opened any more, where one is not.
    pub refuses: Mutex<Option<Failure>>,
    /// A call of `fs.*` or `exec.*` that is refused, and as what.
    pub denies: Mutex<Option<(&'static str, Failure)>>,
    /// Whether nothing is said of how a command ended.
    pub ends_unsaid: AtomicBool,
    /// How long the calls of a method take: to be done, or for a command that is started there, to
    /// be answered.
    pub late: Mutex<HashMap<&'static str, Duration>>,
}

/// What a controller answers a call with, where the road to the target is gone.
pub fn gone(why: &str) -> Failure {
    Failure {
        code: Some(502),
        ..Failure::new("Gone", why)
    }
}

/// What a controller answers a call of `fs.*` with, where the machine refuses it.
pub fn refused(errno: Errno, path: &str) -> Failure {
    let why = errno.desc();
    let failure = Failure::new("Refused", why).with("errno", json!(errno as i32));
    let failure = failure.with("strerror", json!(why));
    Failure {
        code: Some(409),
        ..failure.with("filename", json!(path))
    }
}

struct Running {
    pid: i32,
    ended: AtomicBool,
    stdin: tokio::sync::Mutex<Option<ChildStdin>>,
    /// The terminal it is on, where it is on one.
    tty: Option<OwnedFd>,
    /// Whether what it writes is left unread.
    held: watch::Sender<bool>,
}

struct Session {
    double: Arc<Double>,
    numbers: AtomicUsize,
    broken: AtomicBool,
    exports: Mutex<HashMap<String, (String, String)>>,
    pending: Mutex<HashMap<String, Vec<u8>>>,
    running: Mutex<HashMap<String, Arc<Running>>>,
    /// What each command said, and who hears it from now on.
    heard: Mutex<HashMap<String, Hears>>,
    /// Once whoever opened it is done with it, which ends the calls under way.
    closed: CancellationToken,
}

impl Double {
    /// The parameters of every call of a method, in order.
    pub fn asked(&self, method: &str) -> Vec<Value> {
        let asked = self.asked.lock().unwrap();
        let asked = asked.iter().filter(|one| one.0 == method);
        asked.map(|one| one.1.clone()).collect()
    }

    /// Waits until everything that was started has ended.
    pub async fn is_quiet(&self) {
        let runs = |one: &Arc<Session>| {
            let running = one.running.lock().unwrap();
            running
                .values()
                .any(|one| !one.ended.load(Ordering::SeqCst))
        };
        while self.sessions.lock().unwrap().iter().any(runs) {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    }

    /// How many sessions whoever opened them is not done with.
    pub fn open(&self) -> usize {
        let sessions = self.sessions.lock().unwrap();
        let open = sessions.iter().filter(|one| !one.closed.is_cancelled());
        open.count()
    }

    /// Waits until whoever opened a session is done with every one.
    pub async fn is_let_go_of(&self) {
        while self.open() > 0 {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    }

    /// Waits until a method is called.
    pub async fn hears(&self, method: &str) {
        while self.asked(method).is_empty() {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    }

    pub fn is_late(&self, method: &'static str, by: Duration) {
        self.late.lock().unwrap().insert(method, by);
    }

    /// Waits for as long as the calls of a method take.
    async fn takes(&self, method: &str) {
        let late = self.late.lock().unwrap().get(method).copied();
        if let Some(late) = late {
            tokio::time::sleep(late).await;
        }
    }

    /// Ends every session there is, as a controller that dies does.
    pub fn breaks(&self) {
        drop(self.cuts());
    }

    /// Has every session there is refuse what it is asked, what follows its commands hearing
    /// that it ended only once the answer is dropped.
    pub fn cuts(&self) -> Cut {
        let cut: Vec<_> = self.sessions.lock().unwrap().drain(..).collect();
        for one in &cut {
            one.broken.store(true, Ordering::SeqCst);
        }
        Cut(cut)
    }
}

pub struct Cut(Vec<Arc<Session>>);

impl Drop for Cut {
    fn drop(&mut self) {
        for one in &self.0 {
            one.heard.lock().unwrap().clear();
        }
    }
}

/// The controller, as an environment is given it.
pub struct Over(pub Arc<Double>);

#[async_trait]
impl Controller for Over {
    async fn open(&self) -> Result<Arc<dyn ControllerSession>, Failure> {
        let session = Arc::new(Session {
            double: self.0.clone(),
            numbers: AtomicUsize::default(),
            broken: AtomicBool::default(),
            exports: Mutex::default(),
            pending: Mutex::default(),
            running: Mutex::default(),
            heard: Mutex::default(),
            closed: CancellationToken::new(),
        });
        self.0.sessions.lock().unwrap().push(session.clone());
        Ok(Arc::new(Speaks(session)))
    }
}

/// A path of an export on this machine, with a link at its end followed where it is to be; EXDEV
/// where a link or `..` of it leads out.
fn within(root: &str, path: &str, follows: bool) -> Result<PathBuf, Errno> {
    let parts = |of: &Path| -> Vec<String> {
        let parts = of.components().rev();
        let parts = parts.filter(|one| !matches!(one, Component::RootDir | Component::CurDir));
        let parts = parts.map(|one| one.as_os_str().to_str().unwrap().to_owned());
        parts.collect()
    };
    let mut at = PathBuf::from(root);
    let mut left = parts(Path::new(path));
    let mut hops = 0;
    while let Some(one) = left.pop() {
        if one == ".." {
            if at == Path::new(root) && root != "/" {
                return Err(Errno::EXDEV);
            }
            at.pop();
            continue;
        }
        let next = at.join(one);
        let target = fs::read_link(&next).ok();
        let Some(target) = target.filter(|_| follows || !left.is_empty()) else {
            at = next;
            continue;
        };
        hops += 1;
        if hops > 40 {
            return Err(Errno::ELOOP);
        }
        if target.is_absolute() {
            at = PathBuf::from(root);
            let within = target.strip_prefix(root).map_err(|_| Errno::EXDEV)?;
            left.extend(parts(within));
        } else {
            left.extend(parts(&target));
        }
    }
    Ok(at)
}

fn stat(path: &Path, name: &str) -> io::Result<Value> {
    let there = path.symlink_metadata()?;
    let kind = there.file_type();
    let kind = match () {
        () if kind.is_symlink() => "link",
        () if kind.is_dir() => "dir",
        () if kind.is_file() => "file",
        () => "other",
    };
    let target = fs::read_link(path).ok();
    let mtime = there.mtime() * 1_000_000_000 + there.mtime_nsec();
    Ok(json!({
        "name": name, "kind": kind, "size": there.size(), "mode": there.mode() & 0o7777,
        "mtime_ns": mtime, "target": target,
    }))
}

impl Session {
    fn number(&self, of: &str) -> String {
        format!("{of}{}", self.numbers.fetch_add(1, Ordering::SeqCst))
    }

    fn place(&self, params: &Value, name: &str, follows: bool) -> Result<PathBuf, Failure> {
        let path = params[name].as_str().unwrap();
        let anchor = params["anchor"].as_str().unwrap();
        let exports = self.exports.lock().unwrap();
        let Some((named, real)) = exports.get(anchor) else {
            return Err(gone("there is no such anchor"));
        };
        let under = path.strip_prefix(named.as_str());
        let under = under.unwrap_or_else(|| panic!("{path} is under no export"));
        within(real, under, follows).map_err(|why| refused(why, path))
    }

    fn files(&self, method: &str, params: &Value) -> Result<Value, Failure> {
        if method == "fs.rename" {
            let (from, to) = (
                self.place(params, "src", false)?,
                self.place(params, "dst", false)?,
            );
            let moved = fs::rename(from, to).map(|()| json!({}));
            return moved.map_err(|why| self.failed(&why, params["src"].as_str().unwrap()));
        }
        let path = params["path"].as_str().unwrap();
        if let Some((denied, why)) = &*self.double.denies.lock().unwrap()
            && *denied == method
        {
            return Err(why.clone());
        }
        let tmp = ["/tmp", "/private/tmp"].contains(&path);
        if tmp && self.double.is_mac.load(Ordering::SeqCst) {
            return Ok(match method {
                "fs.stat" => json!({"name": "", "kind": "link", "target": "private/tmp"}),
                _ => json!({"entries": []}),
            });
        }
        let follows = ["fs.read", "fs.write", "fs.listdir"].contains(&method);
        let at = self.place(params, "path", follows)?;
        let done = match method {
            "fs.stat" => stat(&at, ""),
            "fs.listdir" => fs::read_dir(&at).and_then(|held| {
                let held = held.map(|one| {
                    let one = one?;
                    stat(&one.path(), &one.file_name().to_string_lossy())
                });
                let held = held.collect::<io::Result<Vec<_>>>()?;
                Ok(json!({"entries": held, "mode": 0o755, "mtime_ns": 0}))
            }),
            "fs.read" => fs::read(&at).map(|held| {
                let from = params["offset"].as_u64().unwrap() as usize;
                let many = params["length"].as_u64().unwrap() as usize;
                let some = &held[from.min(held.len())..(from + many).min(held.len())];
                let eof = from + some.len() >= held.len();
                json!({"data": BASE64.encode(some), "eof": eof, "size": held.len()})
            }),
            "fs.write" => {
                let data = BASE64.decode(params["data"].as_str().unwrap()).unwrap();
                let mut pending = self.pending.lock().unwrap();
                let held = pending.entry(path.to_owned()).or_default();
                if params["offset"] == 0 {
                    held.clear();
                }
                assert_eq!(params["offset"], held.len(), "written in order");
                held.extend(data);
                let size = held.len();
                if params["eof"] == false {
                    return Ok(json!({"size": size}));
                }
                let held = pending.remove(path).unwrap();
                drop(pending);
                let made = fs::create_dir_all(at.parent().unwrap());
                made.and_then(|()| fs::write(&at, held))
                    .map(|()| json!({"size": size}))
            }
            "fs.mkdir" => fs::create_dir_all(&at).map(|()| json!({})),
            "fs.unlink" => fs::remove_file(&at).map(|()| json!({})),
            method => panic!("the double answers no {method}"),
        };
        done.map_err(|why| self.failed(&why, path))
    }

    fn failed(&self, why: &io::Error, path: &str) -> Failure {
        refused(Errno::from_raw(why.raw_os_error().unwrap()), path)
    }

    fn says(&self, sub: &str, method: &str, mut params: Value) {
        params["sub"] = json!(sub);
        if let Some((tells, _)) = self.heard.lock().unwrap().get(sub) {
            let _ = tells.send((method.to_owned(), params));
        }
    }

    async fn hears(
        &self,
        (running, sub): (&Running, &str),
        stream: u8,
        mut from: impl AsyncRead + Unpin,
    ) {
        let mut is_held = running.held.subscribe();
        let mut held = vec![0; 1 << 16];
        loop {
            is_held.wait_for(|one| !one).await.unwrap();
            let Ok(size @ 1..) = from.read(&mut held).await else {
                return;
            };
            let data = BASE64.encode(&held[..size]);
            self.says(sub, "exec.output", json!({"stream": stream, "data": data}));
        }
    }

    fn starts(self: Arc<Self>, params: &Value) -> Result<Value, Failure> {
        let argv: Vec<String> = serde_json::from_value(params["argv"].clone()).unwrap();
        let env: HashMap<String, String> = serde_json::from_value(params["env"].clone()).unwrap();
        let cwd = params["cwd"].as_str().unwrap();
        if !Path::new(cwd).is_dir() {
            return Err(refused(Errno::ENOENT, cwd));
        }
        let sh = self.double.sh.lock().unwrap().clone();
        let program = sh.filter(|_| argv[0] == "/bin/sh");
        let mut command = Command::new(program.unwrap_or_else(|| argv[0].clone().into()));
        command.args(&argv[1..]).envs(env).current_dir(cwd);
        if let Some(path) = &*self.double.path.lock().unwrap() {
            command.env("PATH", path);
        }
        if let Some(state) = &*self.double.state.lock().unwrap() {
            let home = state.parent().unwrap();
            command.env("XDG_STATE_HOME", state).env("HOME", home);
        }
        command.envs(&*self.double.says.lock().unwrap());
        let is_tty = params["tty"] == true;
        let mut tty = None;
        let mut screen = None;
        if is_tty {
            let size = nix::pty::Winsize {
                ws_row: params["winsize"][0].as_u64().unwrap() as u16,
                ws_col: params["winsize"][1].as_u64().unwrap() as u16,
                ws_xpixel: 0,
                ws_ypixel: 0,
            };
            let pty = nix::pty::openpty(Some(&size), None).unwrap();
            // Any other program that had them would hold the terminal open once this process, which
            // may be killed, has gone, and the one on it would never be hung up on.
            for end in [&pty.master, &pty.slave] {
                fcntl(end, FcntlArg::F_SETFD(FdFlag::FD_CLOEXEC)).unwrap();
            }
            let at = || Stdio::from(pty.slave.try_clone().unwrap());
            command.stdin(at()).stdout(at()).stderr(at());
            // SAFETY: all are system calls alone.
            unsafe {
                command.pre_exec(|| {
                    nix::unistd::setsid()?;
                    // An ignored signal stays ignored through exec, and tests run under `nohup`
                    // have this one ignored: the hangup of the terminal would end nothing.
                    libc::signal(libc::SIGHUP, libc::SIG_DFL);
                    match libc::ioctl(0, libc::TIOCSCTTY as _, 0) {
                        0 => Ok(()),
                        _ => Err(io::Error::last_os_error()),
                    }
                });
            }
            screen = Some(tokio::fs::File::from_std(File::from(
                pty.master.try_clone().unwrap(),
            )));
            tty = Some(pty.master);
        } else {
            command.stdin(Stdio::piped()).process_group(0);
            command.stdout(Stdio::piped()).stderr(Stdio::piped());
        }
        let mut child = command.spawn().map_err(|why| self.failed(&why, &argv[0]))?;
        drop(command);
        let (exec, sub) = (self.number("exec"), self.number("sub"));
        let running = Arc::new(Running {
            pid: child.id().unwrap() as i32,
            ended: AtomicBool::default(),
            stdin: tokio::sync::Mutex::new(child.stdin.take()),
            tty,
            held: watch::Sender::new(false),
        });
        self.running
            .lock()
            .unwrap()
            .insert(exec.clone(), running.clone());
        let (tells, hears) = mpsc::unbounded_channel();
        let heard = (tells, Some(hears));
        self.heard.lock().unwrap().insert(sub.clone(), heard);
        let (session, named) = (self.clone(), sub.clone());
        tokio::spawn(async move {
            let (out, err) = (child.stdout.take(), child.stderr.take());
            let of = (&*running, named.as_str());
            let reads = async {
                match (screen, out, err) {
                    (Some(screen), ..) => session.hears(of, 1, screen).await,
                    (None, Some(out), Some(err)) => {
                        tokio::join!(session.hears(of, 1, out), session.hears(of, 2, err));
                    }
                    _ => unreachable!(),
                }
            };
            let (status, ()) = tokio::join!(child.wait(), reads);
            let status = status.unwrap();
            running.ended.store(true, Ordering::SeqCst);
            let ended = match status.signal() {
                Some(signal) => json!({"exit_code": null, "signal": signal}),
                None => json!({"exit_code": status.code(), "signal": null}),
            };
            let is_unsaid = session.double.ends_unsaid.load(Ordering::SeqCst);
            let ended = if is_unsaid { json!({}) } else { ended };
            session.says(&named, "exec.exited", ended);
        });
        Ok(json!({"exec": exec, "sub": sub}))
    }

    async fn execs(&self, method: &str, params: &Value) -> Result<Value, Failure> {
        let denies = self.double.denies.lock().unwrap().clone();
        if let Some((_, why)) = denies.filter(|one| one.0 == method) {
            return Err(why);
        }
        let running = self.running.lock().unwrap()[params["exec"].as_str().unwrap()].clone();
        match method {
            "exec.stdin" => {
                let data = BASE64.decode(params["data"].as_str().unwrap()).unwrap();
                if let Some(tty) = &running.tty {
                    nix::unistd::write(tty, &data).unwrap();
                    return Ok(json!({}));
                }
                let mut stdin = running.stdin.lock().await;
                if let Some(stdin) = stdin.as_mut() {
                    let _ = stdin.write_all(&data).await;
                }
                if params["eof"] == true {
                    stdin.take();
                }
            }
            "exec.signal" => {
                let sig = params["sig"].as_i64().unwrap() as i32;
                // SAFETY: it is a system call, of a group started here and not yet reaped.
                unsafe { libc::killpg(running.pid, sig) };
            }
            "exec.resize" => {
                let dim = |name: &str| params[name].as_u64().unwrap() as u16;
                let size = nix::pty::Winsize {
                    ws_row: dim("rows"),
                    ws_col: dim("cols"),
                    ws_xpixel: 0,
                    ws_ypixel: 0,
                };
                let tty = std::os::fd::AsRawFd::as_raw_fd(running.tty.as_ref().unwrap());
                // SAFETY: the size outlives the call.
                unsafe { libc::ioctl(tty, libc::TIOCSWINSZ as _, &size) };
            }
            "exec.hold" => {
                if self.double.holds_none.load(Ordering::SeqCst) {
                    return Err(Failure::new("Refused", "there is no exec.hold"));
                }
                running.held.send_replace(params["held"].as_bool().unwrap());
            }
            method => panic!("the double answers no {method}"),
        }
        Ok(json!({}))
    }
}

/// One session, as whoever opened it holds it.
struct Speaks(Arc<Session>);

#[async_trait]
impl ControllerSession for Speaks {
    async fn call(&self, method: &str, params: Value) -> Result<Value, Failure> {
        let said = (method.to_owned(), params.clone());
        self.0.double.asked.lock().unwrap().push(said);
        if self.0.broken.load(Ordering::SeqCst) {
            return Err(gone("the session to the controller ended"));
        }
        let (session, method) = (self.0.clone(), method.to_owned());
        let does = async move { session.does(&method, params).await };
        let mut does = Box::pin(does);
        tokio::select! {
            biased;
            done = &mut does => done,
            () = self.0.closed.cancelled() => {
                // Done all the same, for nobody.
                tokio::spawn(does);
                Err(gone("the session to the controller was closed"))
            }
        }
    }

    fn follow(&self, id: &str) -> UnboundedReceiver<Said> {
        let mut heard = self.0.heard.lock().unwrap();
        let heard = heard.get_mut(id).and_then(|one| one.1.take());
        heard.unwrap_or_else(|| mpsc::unbounded_channel().1)
    }

    fn close(&self) {
        self.0.closed.cancel();
    }
}

impl Drop for Speaks {
    fn drop(&mut self) {
        self.close();
    }
}

impl Session {
    async fn does(self: &Arc<Self>, method: &str, params: Value) -> Result<Value, Failure> {
        if method != "exec.start" {
            self.double.takes(method).await;
        }
        match method {
            "anchors.open" => {
                if let Some(why) = self.double.refuses.lock().unwrap().clone() {
                    return Err(why);
                }
                let export = &params["exports"][0];
                let real = export["real"].as_str().unwrap();
                if !Path::new(real).is_dir() {
                    return Err(refused(Errno::ENOENT, real));
                }
                let named = export["virtual"].as_str().unwrap().to_owned();
                let anchor = self.number("anchor");
                let mut exports = self.exports.lock().unwrap();
                exports.insert(anchor.clone(), (named, real.to_owned()));
                Ok(json!({"anchor": anchor, "machine_id": "m", "uid": 0}))
            }
            "anchors.close" => {
                let anchor = params["anchor"].as_str().unwrap();
                self.exports.lock().unwrap().remove(anchor);
                // What was started on it is ended, as late as a signal is.
                let session = self.clone();
                tokio::spawn(async move {
                    session.double.takes("exec.signal").await;
                    for one in session.running.lock().unwrap().values() {
                        if !one.ended.load(Ordering::SeqCst) {
                            // SAFETY: it is a system call, of a group not yet reaped.
                            unsafe { libc::killpg(one.pid, libc::SIGKILL) };
                        }
                    }
                });
                Ok(json!({}))
            }
            "exec.start" => {
                let started = self.clone().starts(&params);
                self.double.takes(method).await;
                started
            }
            method if method.starts_with("exec.") => self.execs(method, &params).await,
            method => self.files(method, &params),
        }
    }
}
