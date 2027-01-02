//! How a command is run on a target.
//!
//! `ssh` (with a configured or private control socket for reuse), `docker exec -i` (with the
//! endpoint, user, variables and wrapper words the target names), `container exec -i`, an
//! `srun` step sharing a Slurm job's allocation, and for an `exec://` target the argv prefix
//! it names; `local` has no prefix.

use std::collections::{HashMap, HashSet};
use std::ffi::{OsStr, OsString};
use std::fs;
use std::io::{self, Write};
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::path::{Path, PathBuf};
use std::process::{Command, Output, Stdio};
use std::sync::{LazyLock, Mutex, OnceLock};
use std::time::{Duration, Instant};

use sha2::{Digest, Sha256};

use crate::transport::Target;
use crate::transport::target::{APPLE, EXEC, Endpoint, SLURM, ssh_flags};

/// Where coganchor is cached on a target reached over ssh or srun: `hmz` in that user's
/// XDG cache directory, `$XDG_CACHE_HOME` and `$HOME` expanded by the far side's shell, rather
/// than `~`. `transport.REMOTE_CACHE`.
pub const REMOTE_CACHE: &str = "${XDG_CACHE_HOME:-$HOME/.cache}/hmz";

/// And in a container. `transport.CONTAINER_CACHE`.
pub const CONTAINER_CACHE: &str = "/tmp/hmz";

/// What every `ssh` carries: `-T`, the far side being a pipe, and a keepalive.
/// `reach.ssh._OPTIONS`.
const SSH_OPTIONS: [&str; 5] = ["-T", "-o", "BatchMode=no", "-o", "ServerAliveInterval=30"];

/// What lets the second `ssh` to a host ride the first one's connection.
/// `reach.ssh._REUSE`.
const SSH_REUSE: [&str; 4] = ["-o", "ControlMaster=auto", "-o", "ControlPersist=120"];

/// What a control socket's path spends after its directory: `%C`'s 40 digits, the `-<8>` of a
/// target's options and the `.<16>` ssh binds it under first. `reach.ssh._CONTROL`.
const CONTROL: usize = 40 + 9 + 17;

/// The longest path a Unix socket can be bound at, the macOS limit. `unix.LONGEST`.
pub(crate) const LONGEST: usize = 103;

/// What a `docker` sent to any daemon but this machine's default runs without.
/// `transport._DOCKER_AMBIENT`.
const DOCKER_AMBIENT: [&str; 5] = [
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_TLS",
    "DOCKER_TLS_VERIFY",
    "DOCKER_CERT_PATH",
];

/// The road to one target.
#[derive(Clone, Debug)]
pub struct Road {
    pub target: Target,
}

impl Road {
    /// The road to `target`.
    pub fn to(target: &Target) -> Road {
        Road {
            target: target.clone(),
        }
    }

    /// The full command line that runs `argv` on the target.
    ///
    /// # Panics
    ///
    /// For a `tcp://` target, on whose far side nothing is started, and where a
    /// docker endpoint's `ssh` shim cannot be written. [`Road::try_line`] says so instead.
    pub fn line(&self, argv: &[OsString]) -> Vec<OsString> {
        self.try_line(argv)
            .unwrap_or_else(|error| panic!("{error}"))
    }

    /// The full command line that runs `argv` on the target. Port of `Road.line`: argv
    /// through as it is, or for ssh, and for an `exec://` target saying `quote=1`, one
    /// string, `exec` and every word shell-quoted, which the shell there reads back into the
    /// same words.
    pub fn try_line(&self, argv: &[OsString]) -> io::Result<Vec<OsString>> {
        let mut line = self.prefix()?;
        if !self.quotes() {
            line.extend(argv.iter().cloned());
            return Ok(line);
        }
        let mut joined = b"exec".to_vec();
        for word in argv {
            joined.push(b' ');
            joined.extend_from_slice(&shell_quote(word.as_bytes()));
        }
        if self.target.scheme == "ssh"
            && (joined.iter().any(|b| matches!(b, b'\n' | b'!'))
                || argv.iter().any(|word| word.as_bytes().starts_with(b"=")))
        {
            // csh expands history and rejects quoted newlines. zsh expands =program.
            // Fill all three octal digits after \0 so printf %b leaves the next byte alone.
            let mut escaped = Vec::new();
            for byte in joined {
                match byte {
                    b'\\' => escaped.extend_from_slice(br"\\"),
                    b'\n' => escaped.extend_from_slice(br"\n"),
                    b'!' => escaped.extend_from_slice(br"\0041"),
                    _ => escaped.push(byte),
                }
            }
            joined = br#"exec /bin/sh -c 'eval "$(printf %b "$0")"' "#.to_vec();
            joined.extend_from_slice(&shell_quote(&escaped));
        }
        line.push(OsString::from_vec(joined));
        Ok(line)
    }

    /// Whether the far side reads the line through a shell, so that [`Road::try_line`] hands
    /// it one quoted string. `Road.quotes`.
    pub fn quotes(&self) -> bool {
        match self.target.scheme.as_str() {
            "ssh" => true,
            EXEC => self.said("quote").is_some(),
            _ => false,
        }
    }

    /// The value an `exec://` target gives the option `key`, where it gives one.
    fn said(&self, key: &str) -> Option<String> {
        if self.target.scheme != EXEC {
            return None;
        }
        self.target
            .options
            .iter()
            .find(|(said, _)| said == key)
            .map(|(_, value)| value.clone())
    }

    /// What goes in front of a command to send it there. The prefixes of `Road.to`.
    pub fn prefix(&self) -> io::Result<Vec<OsString>> {
        let target = &self.target;
        let words: Vec<String> = match target.scheme.as_str() {
            "local" => Vec::new(),
            "ssh" => {
                let mut words = vec!["ssh".to_owned()];
                words.extend(ssh_flags(&target.options));
                words.extend(SSH_OPTIONS.map(str::to_owned));
                let reuse_at = words.len();
                if let Some(port) = target.port.filter(|port| *port != 0) {
                    words.extend(["-p".to_owned(), port.to_string()]);
                }
                let login = target.login();
                // OpenSSH keeps the first value. Disabling sharing overrides the target,
                // while private socket defaults yield to the target's own options.
                if shared() {
                    let reuse = ssh_reuse(&target.options, &words[1..], &login);
                    words.splice(reuse_at..reuse_at, reuse);
                } else {
                    words.splice(1..1, reuse_flags(false, ""));
                }
                words.push(login);
                words
            }
            "docker" => {
                let mut flags = vec!["exec".to_owned(), "-i".to_owned()];
                let mut wrapper = Vec::new();
                for (key, value) in &target.options {
                    match key.as_str() {
                        "user" => flags.extend(["-u".to_owned(), value.clone()]),
                        "env" => flags.extend(["-e".to_owned(), value.clone()]),
                        _ => wrapper.push(value.clone()),
                    }
                }
                flags.push(target.host.clone());
                let endpoint = target.endpoint().map_err(io::Error::other)?;
                let mut words = docker(&endpoint, &flags)?;
                words.extend(wrapper);
                words
            }
            APPLE => ["container", "exec", "-i", &target.host]
                .map(str::to_owned)
                .to_vec(),
            // A step of the job's own, sharing its allocation, on its one node: argv straight
            // through, nothing of this environment but whose it is, and none of its directory.
            SLURM => vec![
                "srun".to_owned(),
                format!("--jobid={}", target.host),
                "--overlap".to_owned(),
                "--nodes=1".to_owned(),
                "--ntasks=1".to_owned(),
                "--unbuffered".to_owned(),
                "--quiet".to_owned(),
                "--export=HOME,USER".to_owned(),
                "--chdir=/".to_owned(),
            ],
            // Whatever the one who named it says reaches it, in the order said: with none,
            // a command is run here as it is.
            EXEC => target
                .options
                .iter()
                .filter(|(key, _)| key == "argv")
                .map(|(_, word)| word.clone())
                .collect(),
            _ => {
                return Err(io::Error::new(
                    io::ErrorKind::InvalidInput,
                    format!("nothing is started on the far side of {target}"),
                ));
            }
        };
        Ok(words.into_iter().map(OsString::from).collect())
    }

    /// The directory coganchor keeps its binaries in on the target.
    pub fn cache(&self) -> String {
        match self.target.scheme.as_str() {
            "ssh" | SLURM => REMOTE_CACHE.to_owned(),
            EXEC => self
                .said("cache")
                .unwrap_or_else(|| REMOTE_CACHE.to_owned()),
            "docker" => CONTAINER_CACHE.to_owned() + &self.own(),
            APPLE => CONTAINER_CACHE.to_owned(),
            _ => String::new(),
        }
    }

    /// Whether [`Road::cache`] has to be checked to be the far side's user's alone before
    /// coganchor goes in it: every container's, its `/tmp` being shared by all of its users,
    /// and an `exec://` target's saying `owned=1`.
    pub fn owned(&self) -> bool {
        matches!(self.target.scheme.as_str(), "docker" | APPLE) || self.said("owned").is_some()
    }

    /// The uid a docker target's `user` names, or "".
    fn user(&self) -> String {
        self.target
            .options
            .iter()
            .filter(|(key, _)| key == "user")
            .map(|(_, value)| value.split(':').next().unwrap_or("").to_owned())
            .next_back()
            .unwrap_or_default()
    }

    /// `-UID` for a docker target naming a user, a container's `/tmp` being all of its users'.
    fn own(&self) -> String {
        match self.user() {
            user if user.is_empty() => user,
            user => format!("-{user}"),
        }
    }

    /// Runs one short command over there, feeding it `input`, and waits for it with both of
    /// its streams captured. Port of `Road.run`.
    pub fn run(
        &self,
        argv: &[OsString],
        input: &[u8],
        timeout: Option<Duration>,
    ) -> io::Result<Output> {
        let line = self.try_line(argv)?;
        let (program, args) = line
            .split_first()
            .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "nothing to run"))?;
        let mut child = Command::new(program)
            .args(args)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()?;
        let mut stdin = child.stdin.take().expect("piped");
        let input = input.to_vec();
        // Fed from a thread of its own, so a command that answers without reading all of
        // its input (an install that finds its file already there) is not waited on for it.
        // `SIGPIPE` is blocked on that thread, so a write to a command that has gone is an
        // `EPIPE` there rather than the end of this process, whatever its disposition is.
        let feeder = std::thread::spawn(move || {
            use nix::sys::signal::{SigSet, SigmaskHow, Signal, pthread_sigmask};
            let mut pipe = SigSet::empty();
            pipe.add(Signal::SIGPIPE);
            let _ = pthread_sigmask(SigmaskHow::SIG_BLOCK, Some(&pipe), None);
            let _ = stdin.write_all(&input);
        });
        let output = match timeout {
            None => child.wait_with_output()?,
            Some(limit) => wait_within(child, limit)?,
        };
        let _ = feeder.join();
        Ok(output)
    }
}

/// `child.wait_with_output()`, killing it once `limit` has passed.
fn wait_within(mut child: std::process::Child, limit: Duration) -> io::Result<Output> {
    use std::io::Read;
    let mut out = child.stdout.take().expect("piped");
    let reading = std::thread::spawn(move || {
        let mut said = Vec::new();
        let _ = out.read_to_end(&mut said);
        said
    });
    let erring = child.stderr.take().map(|mut err| {
        std::thread::spawn(move || {
            let mut said = Vec::new();
            let _ = err.read_to_end(&mut said);
            said
        })
    });
    let started = Instant::now();
    let status = loop {
        // A wrapper can exit while a descendant still holds its output pipes.
        if let Some(status) = child.try_wait()?
            && reading.is_finished()
            && erring.as_ref().is_none_or(|reader| reader.is_finished())
        {
            break status;
        }
        if started.elapsed() >= limit {
            let _ = child.kill();
            let _ = child.wait();
            return Err(io::Error::new(
                io::ErrorKind::TimedOut,
                format!("no answer within {}s", limit.as_secs_f64()),
            ));
        }
        std::thread::sleep(Duration::from_millis(20));
    };
    Ok(Output {
        status,
        stdout: reading.join().unwrap_or_default(),
        stderr: erring
            .and_then(|reader| reader.join().ok())
            .unwrap_or_default(),
    })
}

/// The `docker` command that runs `argv` against `endpoint` and no other. Port of
/// `Endpoint.docker`: docker's default finds itself; any other is named on the command line,
/// with the variables that would redirect it taken off, and an `ssh://` one with options is
/// dialled through an `ssh` told them, first on the `PATH` it runs with.
pub fn docker(endpoint: &Endpoint, argv: &[String]) -> io::Result<Vec<String>> {
    if endpoint.host.is_empty() && endpoint.context.is_empty() {
        return Ok(["docker".to_owned()]
            .into_iter()
            .chain(argv.iter().cloned())
            .collect());
    }
    let mut said = if endpoint.context.is_empty() {
        vec!["--host".to_owned(), endpoint.host.clone()]
    } else {
        vec!["--context".to_owned(), endpoint.context.clone()]
    };
    if !endpoint.certs.is_empty() {
        said.push("--tlsverify".to_owned());
        for (flag, pem) in [
            ("--tlscacert", "ca"),
            ("--tlscert", "cert"),
            ("--tlskey", "key"),
        ] {
            said.push(flag.to_owned());
            said.push(
                Path::new(&endpoint.certs)
                    .join(format!("{pem}.pem"))
                    .to_string_lossy()
                    .into_owned(),
            );
        }
    }
    let mut line = vec!["env".to_owned()];
    for name in DOCKER_AMBIENT {
        line.extend(["-u".to_owned(), name.to_owned()]);
    }
    if !endpoint.options.is_empty() {
        let shim = ssh_shim(&endpoint.options).map_err(|error| {
            io::Error::new(
                error.kind(),
                format!(
                    "could not write the ssh docker dials {} through: {error}",
                    endpoint.host
                ),
            )
        })?;
        let path = std::env::var("PATH").unwrap_or_else(|_| "/bin:/usr/bin".to_owned());
        line.push(format!("PATH={}:{path}", shim.display()));
    }
    line.push("docker".to_owned());
    line.extend(said);
    line.extend(argv.iter().cloned());
    Ok(line)
}

/// The `ssh` shims this process has written or found whole. `transport._SHIMS`.
static SHIMS: Mutex<Option<HashSet<PathBuf>>> = Mutex::new(None);

/// The directory holding an `ssh` that tells the real one these options first, for docker's
/// own ssh transport to find on `PATH`. Port of `transport._ssh_shim`: one per set of
/// options, at `<mdir>/docker-ssh/<sha16>/ssh`, written once and whole,
/// touched each time it is used and written again if it has gone.
pub fn ssh_shim(options: &[(String, String)]) -> io::Result<PathBuf> {
    let flags = ssh_flags(options)
        .iter()
        .map(|flag| String::from_utf8_lossy(&shell_quote(flag.as_bytes())).into_owned())
        .collect::<Vec<_>>()
        .join(" ");
    let at = machine()?
        .join("docker-ssh")
        .join(&hex::encode(Sha256::digest(flags.as_bytes()))[..16]);
    let ssh = at.join("ssh");
    let mut shims = SHIMS.lock().unwrap();
    let shims = shims.get_or_insert_with(HashSet::new);
    if shims.contains(&at) && touched(&ssh) {
        return Ok(at);
    }
    let prefix = format!("{}:", at.display());
    let script = format!(
        "#!/bin/sh\n\
         # The ssh docker dials its daemon's host through, told what the endpoint says.\n\
         PATH=${{PATH#{}}}\n\
         exec ssh {flags} \"$@\"\n",
        String::from_utf8_lossy(&shell_quote(prefix.as_bytes()))
    );
    if fs::read_to_string(&ssh).is_ok_and(|there| there.trim() == script.trim()) {
        shims.insert(at.clone());
        return Ok(at);
    }
    fs::DirBuilder::new()
        .recursive(true)
        .mode(0o700)
        .create(&at)?;
    let staged = at.join(format!(".ssh.{}.new", std::process::id()));
    let written = (|| {
        let mut file = fs::OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .mode(0o700)
            .open(&staged)?;
        file.write_all(script.as_bytes())?;
        fs::set_permissions(&staged, fs::Permissions::from_mode(0o700))?;
        fs::rename(&staged, &ssh)
    })();
    if let Err(error) = written {
        let _ = fs::remove_file(&staged);
        return Err(error);
    }
    shims.insert(at.clone());
    Ok(at)
}

/// Marks a file as just used, and says whether it was there to mark.
fn touched(path: &Path) -> bool {
    fs::File::options()
        .append(true)
        .open(path)
        .and_then(|file| file.set_modified(std::time::SystemTime::now()))
        .is_ok()
}

/// Whether ssh connections are shared, which `--no-ssh-reuse` turns off for the process
/// ([`unshared`]).
static SHARED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(true);

/// Turns ssh connection sharing off for this process, before anything is run over ssh.
pub fn unshared() {
    SHARED.store(false, std::sync::atomic::Ordering::Relaxed);
}

/// Whether ssh connections are shared: false once [`unshared`] has been called.
pub fn shared() -> bool {
    SHARED.load(std::sync::atomic::Ordering::Relaxed)
}

/// A config dump depends on the ssh binary, home and full ordered invocation.
#[derive(PartialEq, Eq, Hash)]
struct ConfigKey {
    path: Option<OsString>,
    home: Option<OsString>,
    flags: Vec<String>,
    login: String,
}

/// Reuse decisions from successful config probes in a bounded, short-lived cache.
fn configured_reuse(flags: &[String], login: &str) -> Option<bool> {
    const TTL: Duration = Duration::from_secs(60);
    const MAX_CACHE: usize = 256;
    static CACHE: LazyLock<Mutex<HashMap<ConfigKey, (Instant, bool)>>> =
        LazyLock::new(Mutex::default);
    let key = ConfigKey {
        path: std::env::var_os("PATH"),
        home: std::env::var_os("HOME"),
        flags: flags.to_vec(),
        login: login.to_owned(),
    };
    if let Some((seen, decision)) = CACHE
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
        .get(&key)
        && seen.elapsed() < TTL
    {
        return Some(*decision);
    }
    let child = Command::new("ssh")
        .arg("-G")
        .args(flags)
        .args(["--", login])
        .stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .ok()?;
    let dump = wait_within(child, Duration::from_secs(5)).ok()?;
    if !dump.status.success() {
        return None;
    }
    let decision = reuse_in_dump(&String::from_utf8_lossy(&dump.stdout))?;
    let mut cache = CACHE
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    cache.retain(|_, (seen, _)| seen.elapsed() < TTL);
    if cache.len() >= MAX_CACHE {
        cache.clear();
    }
    cache.insert(key, (Instant::now(), decision));
    Some(decision)
}

/// OpenSSH may omit an unset controlpath or print "none". Both forms have a
/// hostname and a controlmaster setting, which distinguish a dump from other output.
fn reuse_in_dump(dump: &str) -> Option<bool> {
    let mut host = "";
    let mut master = "";
    let mut path = "";
    for line in dump.lines() {
        if let Some((key, value)) = line.trim().split_once(char::is_whitespace) {
            match key.to_ascii_lowercase().as_str() {
                "hostname" => host = value.trim(),
                "controlmaster" => master = value.trim(),
                "controlpath" => path = value.trim(),
                _ => {}
            }
        }
    }
    if host.is_empty() || master.is_empty() {
        return None;
    }
    Some(!path.is_empty() && !path.eq_ignore_ascii_case("none"))
}

/// Supply a private socket only when neither the target nor its OpenSSH config selects reuse.
fn ssh_reuse(options: &[(String, String)], flags: &[String], login: &str) -> Vec<String> {
    static HELD: OnceLock<Vec<String>> = OnceLock::new();
    let master_disabled = options
        .iter()
        .find(|(key, _)| key.eq_ignore_ascii_case("ControlMaster"))
        .is_some_and(|(_, value)| {
            value.eq_ignore_ascii_case("no") || value.eq_ignore_ascii_case("false")
        });
    if master_disabled
        || options
            .iter()
            .any(|(key, _)| key.eq_ignore_ascii_case("ControlPath"))
        || configured_reuse(flags, login) == Some(true)
    {
        return Vec::new();
    }
    let base = HELD
        .get_or_init(|| reuse_flags(true, &std::env::var("XDG_RUNTIME_DIR").unwrap_or_default()));
    with_options(base, options)
}

/// Disable the control socket when sharing is off. Otherwise supply a private socket where
/// the control directory, `hmz-ssh-<uid>`, belongs to this user alone.
pub fn reuse_flags(shared: bool, runtime: &str) -> Vec<String> {
    if !shared {
        return vec!["-o".to_owned(), "ControlPath=none".to_owned()];
    }
    let name = controls_named();
    let under = sockets(format!("/{name}/").len() + CONTROL, runtime);
    let control = under.join(&name);
    if !private(&control) {
        return Vec::new();
    }
    let mut flags: Vec<String> = SSH_REUSE.map(str::to_owned).to_vec();
    flags.push("-o".to_owned());
    flags.push(format!("ControlPath={}/%C", control.display()));
    flags
}

/// Whether `control` is a directory of ssh masters that is this user's alone, made mode 0700
/// where it is missing and can be: a directory, no link, this user's, open to nobody else.
/// Under `/tmp` a directory of this name may be anybody's, made first, and a socket in it one
/// they could take this user's connections over: [`reuse_flags`] shares none through it.
fn private(control: &Path) -> bool {
    let _ = fs::DirBuilder::new().mode(0o700).create(control);
    fs::symlink_metadata(control).is_ok_and(|found| alone(&found))
}

/// Whether what `found` says of a path, not followed, is a directory of this user's alone: no
/// link, this user's, and open to nobody else.
fn alone(found: &fs::Metadata) -> bool {
    owned(found) && found.mode() & 0o077 == 0
}

/// Whether what `found` says of a path, not followed, is a directory of this user's: no link,
/// whatever its mode.
fn owned(found: &fs::Metadata) -> bool {
    found.is_dir() && found.uid() == nix::unistd::getuid().as_raw()
}

/// Every directory Humanize run as this process is may keep its shared ssh connections' masters
/// in -- `hmz-ssh-<uid>` in `XDG_RUNTIME_DIR`, in the temporary directory and in `/tmp`, where
/// [`reuse_flags`] puts it when neither leaves room -- that is this user's ([`owned`]), made mode
/// 0700 where it is missing: what a fence keeps its program from, whatever its mode has become
/// since. Any other holds no master of this user's, whoever made it -- maybe a link into the very
/// directory the fence grants -- and is left alone. Not where the user's own ssh configuration or
/// a target's options have ssh keep a socket (`ControlPath`): those are not Humanize's.
pub fn masters() -> Vec<PathBuf> {
    let runtime = std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from);
    masters_in(
        runtime
            .into_iter()
            .chain([temporary(), PathBuf::from("/tmp")]),
    )
}

/// [`masters`], of the directories `under` it may be in.
fn masters_in(under: impl IntoIterator<Item = PathBuf>) -> Vec<PathBuf> {
    let mut found: Vec<PathBuf> = Vec::new();
    for under in under {
        let one = under.join(controls_named());
        if !one.is_absolute() || found.contains(&one) {
            continue;
        }
        let _ = fs::DirBuilder::new().mode(0o700).create(&one);
        if fs::symlink_metadata(&one).is_ok_and(|held| owned(&held)) {
            found.push(one);
        }
    }
    found
}

/// Whether the directory `under` holds one of [`masters`] already, though none is made there: that
/// one.
pub(crate) fn master_there(under: &Path) -> Option<PathBuf> {
    let one = under.join(controls_named());
    let there = fs::symlink_metadata(&one).is_ok_and(|held| owned(&held));
    (one.is_absolute() && there).then_some(one)
}

/// The name of this user's ssh control directory, wherever it is: `hmz-ssh-<uid>`.
fn controls_named() -> String {
    format!("hmz-ssh-{}", nix::unistd::getuid().as_raw())
}

/// The reuse options for a target's own options: a digest of them joins the socket's name,
/// so two targets at one host told different things do not share a connection. The digest is of
/// Python's `repr(tuple(options))`, so both
/// halves name one target's socket alike.
fn with_options(base: &[String], options: &[(String, String)]) -> Vec<String> {
    let mut flags = base.to_vec();
    if options.is_empty() || flags.is_empty() {
        return flags;
    }
    let pairs: Vec<String> = options
        .iter()
        .map(|(key, value)| {
            use crate::transport::target::py_repr;
            format!("({}, {})", py_repr(key), py_repr(value))
        })
        .collect();
    let repr = if pairs.len() == 1 {
        format!("({},)", pairs[0])
    } else {
        format!("({})", pairs.join(", "))
    };
    let told = &hex::encode(Sha256::digest(repr.as_bytes()))[..8];
    if let Some(last) = flags.last_mut() {
        last.push('-');
        last.push_str(told);
    }
    flags
}

/// Where a directory holding a Unix socket goes so the socket's path fits in `room` more
/// bytes: `under` or the temporary directory where it fits, `/tmp` otherwise (unless `/tmp`
/// is not this user's to write in either). Port of `unix.sockets`.
fn sockets(room: usize, under: &str) -> PathBuf {
    let at = if under.is_empty() {
        temporary()
    } else {
        PathBuf::from(under)
    };
    let writable = nix::unistd::access(
        "/tmp",
        nix::unistd::AccessFlags::W_OK | nix::unistd::AccessFlags::X_OK,
    )
    .is_ok();
    if at.as_os_str().len() + room <= LONGEST || !writable {
        at
    } else {
        PathBuf::from("/tmp")
    }
}

/// The variables that name a temporary directory, in the order they are looked at.
pub(crate) const TEMPORARY_VARIABLES: [&str; 3] = ["TMPDIR", "TEMP", "TMP"];

/// Locations a simultaneous invocation can use for its temporary directory.
pub(crate) fn temporary_candidates(
    var: impl Fn(&str) -> Option<OsString>,
) -> impl Iterator<Item = OsString> {
    let named = TEMPORARY_VARIABLES
        .into_iter()
        .filter_map(var)
        .filter(|said| !said.is_empty());
    let fixed = ["/tmp", "/var/tmp", "/usr/tmp"].map(OsString::from);
    named.chain(fixed)
}

/// The temporary directory, as Python's `tempfile.gettempdir` finds it: the first of
/// `TMPDIR`, `TEMP` and `TMP`, then `/tmp`, `/var/tmp` and `/usr/tmp`, that is a directory
/// this user can write in, spelled without a trailing `/`.
pub fn temporary() -> PathBuf {
    for candidate in temporary_candidates(|key| std::env::var_os(key)) {
        let bytes = candidate.as_bytes();
        let trimmed = match bytes.iter().rposition(|byte| *byte != b'/') {
            Some(last) => &bytes[..=last],
            None => &b"/"[..],
        };
        let path = PathBuf::from(OsStr::from_bytes(trimmed));
        if path.is_dir()
            && nix::unistd::access(
                &path,
                nix::unistd::AccessFlags::W_OK | nix::unistd::AccessFlags::X_OK,
            )
            .is_ok()
        {
            return path;
        }
    }
    PathBuf::from("/tmp")
}

/// The machine directory, without creating it when drawing a fence.
pub(crate) fn machine_path() -> PathBuf {
    let uid = nix::unistd::getuid().as_raw();
    match running() {
        Some(run) => run.join("hmz"),
        None => temporary().join(format!("hmz-{uid}")),
    }
}

/// A directory owned by this user that nobody else can write. Never accept a link.
pub(crate) fn private_directory(path: &Path) -> io::Result<bool> {
    let found = path.symlink_metadata()?;
    Ok(
        found.is_dir()
            && found.uid() == nix::unistd::getuid().as_raw()
            && found.mode() & 0o022 == 0,
    )
}

/// Where in the machine directory the directories of turns are made.
pub const TURNS: &str = "tmp";

/// Where in the machine directory of a native turn's target the turn's directory is made: what
/// the turn carries there for the target's own CLI, its credentials and its virtual home.
const NATIVE: &str = "native";

/// The directory of this machine's turns: [`TURNS`] in the machine directory ([`within`]).
pub fn turns() -> io::Result<PathBuf> {
    within(TURNS)
}

/// The directory native turns keep what they carry to this machine in: [`NATIVE`] in the
/// machine directory ([`within`]), which every fence put up here is kept out of but for what
/// it grants there.
pub fn natives() -> io::Result<PathBuf> {
    within(NATIVE)
}

/// `name` in the machine directory, as it resolves, made this user's alone where it is missing
/// and refused where it is not that.
fn within(name: &str) -> io::Result<PathBuf> {
    let under = fs::canonicalize(machine()?)?.join(name);
    match fs::DirBuilder::new().mode(0o700).create(&under) {
        Err(error) if error.kind() != io::ErrorKind::AlreadyExists => return Err(error),
        _ => {}
    }
    if !alone(&fs::symlink_metadata(&under)?) {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!(
                "{} is not a directory of this user's alone",
                under.display()
            ),
        ));
    }
    Ok(under)
}

/// A socket allocated for one turn's callbacks, as it resolves: a socket in a directory of
/// this user's alone directly in the directory of a machine's turns ([`turns`]). Made by
/// [`allocated`] alone, so that one holds what was checked once, wherever it is taken on to.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Allocated(PathBuf);

impl Allocated {
    /// The socket, as it resolves.
    pub fn path(&self) -> &Path {
        &self.0
    }
}

/// `socket` as it resolves, where it is one allocated for a turn's callbacks in `turns`, the
/// directory of a machine's turns as it resolves: a socket in a directory of this user's
/// alone directly in it. `Err` where it is not that.
pub fn allocated(socket: &Path, turns: &Path) -> io::Result<Allocated> {
    let refused = || {
        io::Error::new(
            io::ErrorKind::InvalidInput,
            format!(
                "{} is no socket allocated for a turn's callbacks",
                socket.display()
            ),
        )
    };
    let resolved = fs::canonicalize(socket).map_err(|_| refused())?;
    let turn = resolved.parent().ok_or_else(refused)?;
    if turn.parent() != Some(turns) {
        return Err(refused());
    }
    let socket = fs::symlink_metadata(&resolved)?;
    if !alone(&fs::symlink_metadata(turn)?)
        || !std::os::unix::fs::FileTypeExt::is_socket(&socket.file_type())
    {
        return Err(refused());
    }
    Ok(Allocated(resolved))
}

/// This machine's own directory for this user: `hmz` in `XDG_RUNTIME_DIR` where that names an
/// absolute directory of this user's, else `<tmp>/hmz-<uid>`; made `0700` and refused where it
/// is not a directory of this user's that nobody else can write. Port of `hmz.places.machine`.
pub fn machine() -> io::Result<PathBuf> {
    let mine = machine_path();
    match fs::DirBuilder::new().mode(0o700).create(&mine) {
        Err(error) if error.kind() != io::ErrorKind::AlreadyExists => return Err(error),
        _ => {}
    }
    if !private_directory(&mine)? {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!(
                "{} is not a directory of this user's that nobody else can write",
                mine.display()
            ),
        ));
    }
    Ok(mine)
}

/// `XDG_RUNTIME_DIR`, where it names one ([`runtime`]).
fn running() -> Option<PathBuf> {
    runtime(std::env::var_os("XDG_RUNTIME_DIR")?.into())
}

/// `said`, as an `XDG_RUNTIME_DIR` says it, where it names a runtime directory: an absolute
/// directory of this user's, any link followed. The fences put up here go by this too, which
/// keep out the machine directory in it.
pub(crate) fn runtime(said: PathBuf) -> Option<PathBuf> {
    let found = fs::metadata(&said).ok()?;
    let ours = found.is_dir() && found.uid() == nix::unistd::getuid().as_raw();
    (said.is_absolute() && ours).then_some(said)
}

/// `shlex.quote` on bytes: the word itself where it is only `[A-Za-z0-9_@%+=:,./-]`, `''` for
/// an empty one, and otherwise the word in single quotes with each `'` written `'"'"'`.
pub fn shell_quote(word: &[u8]) -> Vec<u8> {
    if word.is_empty() {
        return b"''".to_vec();
    }
    if word
        .iter()
        .all(|byte| byte.is_ascii_alphanumeric() || b"_@%+=:,./-".contains(byte))
    {
        return word.to_vec();
    }
    let mut out = vec![b'\''];
    for byte in word {
        if *byte == b'\'' {
            out.extend_from_slice(b"'\"'\"'");
        } else {
            out.push(*byte);
        }
    }
    out.push(b'\'');
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn the_masters_are_the_users_own_directories_made_or_found_and_no_link() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        let name = controls_named();
        let [missing, open, linked, file] = ["missing", "open", "linked", "file"].map(|one| {
            let under = root.join(one);
            fs::create_dir(&under).unwrap();
            under
        });
        // One of the user's whatever its mode, which decides only whether it is shared through.
        fs::create_dir(open.join(&name)).unwrap();
        fs::set_permissions(open.join(&name), fs::Permissions::from_mode(0o755)).unwrap();
        // A link -- into a directory a fence grants, maybe -- and a file hold no master.
        std::os::unix::fs::symlink(&open, linked.join(&name)).unwrap();
        fs::write(file.join(&name), "").unwrap();

        let found = masters_in([missing.clone(), open.clone(), linked.clone(), file]);
        assert_eq!(found, [missing.join(&name), open.join(&name)]);
        let made = fs::symlink_metadata(missing.join(&name)).unwrap();
        assert!(made.is_dir() && made.mode() & 0o777 == 0o700);
        assert!(
            fs::symlink_metadata(linked.join(&name))
                .unwrap()
                .is_symlink()
        );
    }

    /// The line an ssh target is sent, which whatever shell somebody signs in with there reads,
    /// comes to the words it was made of.
    #[test]
    fn a_line_is_read_as_its_words_by_every_account_shell() {
        let words: [&[&str]; 2] = [
            &["=sh", "=missing-program"],
            &[
                "",
                "v1!2",
                "!7",
                "a!0b",
                "it's $HOME!history",
                "literal \\041\nand a trailing newline\n",
            ],
        ];
        let road = Road::to(&Target::parse("ssh://box").unwrap());
        let mut read = 0;
        for shell in ["sh", "bash", "ksh", "zsh", "csh", "tcsh"] {
            for words in words {
                let says = ["/bin/sh", "-c", r#"printf "%s\0" "$@""#, "sh"];
                let argv: Vec<_> = says.iter().chain(words).map(OsString::from).collect();
                let line = road.try_line(&argv).unwrap().pop().unwrap();
                let ran = match Command::new(shell).arg("-c").arg(line).output() {
                    // One that this machine has not got.
                    Err(why) if why.kind() == io::ErrorKind::NotFound => break,
                    ran => ran.unwrap(),
                };
                let why = String::from_utf8_lossy(&ran.stderr);
                assert!(ran.status.success(), "{shell}: {why}");
                let said = String::from_utf8(ran.stdout).unwrap();
                let said: Vec<_> = said.split_terminator('\0').collect();
                assert_eq!(said, words, "{shell}");
                read += 1;
            }
        }
        assert!(read >= words.len());
    }

    fn line(target: &str, argv: &[&str]) -> Vec<String> {
        let argv: Vec<OsString> = argv.iter().map(OsString::from).collect();
        Road::to(&Target::parse(target).unwrap())
            .try_line(&argv)
            .unwrap()
            .into_iter()
            .map(|word| word.into_string().unwrap())
            .collect()
    }

    #[test]
    fn detects_reuse_in_openssh_dumps() {
        for (master, path, configured) in [
            ("false", "controlpath /sockets/a b", true),
            ("auto", "controlpath /sockets/master", true),
            ("auto", "", false),
            ("yes", "", false),
            ("ask", "controlpath none", false),
            ("autoask", "", false),
            ("false", "", false),
            ("no", "controlpath NONE", false),
            ("FALSE", "controlpath  ", false),
        ] {
            let dump = format!("hostname box\ncontrolmaster {master}\n{path}\n");
            assert_eq!(reuse_in_dump(&dump), Some(configured), "{dump}");
        }
        for invalid in [
            "",
            "unexpected output",
            "controlpath /sock",
            "hostname box",
            "controlmaster yes",
        ] {
            assert_eq!(reuse_in_dump(invalid), None);
        }
    }

    #[test]
    fn explicit_control_options_are_kept_without_the_private_trio() {
        for option in [
            "controlPATH=none",
            "CONTROLMASTER=no",
            "ControlMaster=FALSE",
            "ControlPath=/custom",
        ] {
            let target = format!("ssh://box?{option}&ControlPersist=7");
            let prefix = Road::to(&Target::parse(&target).unwrap()).prefix().unwrap();
            let mut expected = vec!["ssh", "-o", option, "-o", "ControlPersist=7"];
            expected.extend(SSH_OPTIONS);
            expected.push("box");
            assert_eq!(prefix, expected);
        }
    }

    #[test]
    fn target_master_options_get_a_private_socket_without_a_configured_path() {
        let socket = format!("/hmz-ssh-{}/%C-", nix::unistd::getuid());
        for master in ["auto", "yes", "ask", "autoask"] {
            let option = format!("ControlMaster={master}");
            let target = Target::parse(&format!("ssh://box?F=/dev/null&{option}")).unwrap();
            let prefix = Road::to(&target).prefix().unwrap();
            assert_eq!(prefix[4], option.as_str());
            assert!(prefix.contains(&"ControlPersist=120".into()));
            assert!(prefix.iter().any(|w| w.to_string_lossy().contains(&socket)));
        }
    }

    #[test]
    fn reads_real_ssh_config_and_retries_after_a_failed_probe() {
        let dir = tempfile::tempdir().unwrap();
        let file = dir.path().join("config");
        let road = |config: &Path| {
            Road::to(
                &Target::parse(&format!("ssh://guest@box:2222?F={}", config.display())).unwrap(),
            )
        };
        let host = road(&file);
        assert!(
            host.prefix()
                .unwrap()
                .contains(&"ControlMaster=auto".into())
        );
        fs::write(&file, "Host box\n  ControlPath /custom/%C\n").unwrap();
        let prefix = host.prefix().unwrap();
        assert!(
            !prefix
                .iter()
                .any(|w| w.to_string_lossy().starts_with("Control"))
        );
        fs::write(&file, "").unwrap();
        assert_eq!(host.prefix().unwrap(), prefix, "a valid decision is cached");
        let master_only = dir.path().join("master_only");
        fs::write(&master_only, "Host box\n  ControlMaster auto\n").unwrap();
        let prefix = road(&master_only).prefix().unwrap();
        assert!(
            prefix
                .iter()
                .any(|w| w.to_string_lossy().starts_with("ControlPath="))
        );
    }

    #[test]
    fn quotes_as_shlex_does() {
        assert_eq!(shell_quote(b""), b"''");
        assert_eq!(shell_quote(b"/a/b-c.d"), b"/a/b-c.d");
        assert_eq!(shell_quote(b"it's"), b"'it'\"'\"'s'");
        assert_eq!(shell_quote(b"a b"), b"'a b'");
    }

    #[test]
    fn containers_take_argv_through() {
        assert_eq!(
            line(
                "docker://box?user=1000:1000&env=A=b c&exec=tini&exec=--",
                &["ls", "a b"]
            ),
            [
                "docker",
                "exec",
                "-i",
                "-u",
                "1000:1000",
                "-e",
                "A=b c",
                "box",
                "tini",
                "--",
                "ls",
                "a b"
            ]
        );
        assert_eq!(
            line("apple-container://c1", &["x"]),
            ["container", "exec", "-i", "c1", "x"]
        );
        assert_eq!(line("slurm://42", &["x"])[..2], ["srun", "--jobid=42"]);
    }

    #[test]
    fn other_daemons_are_named() {
        let said = line("docker://box@tcp://h:2376?tls=/certs", &["x"]);
        assert_eq!(said[0], "env");
        assert_eq!(said[1..3], ["-u", "DOCKER_HOST"]);
        let docker = said.iter().position(|word| word == "docker").unwrap();
        assert_eq!(
            said[docker..],
            [
                "docker",
                "--host",
                "tcp://h:2376",
                "--tlsverify",
                "--tlscacert",
                "/certs/ca.pem",
                "--tlscert",
                "/certs/cert.pem",
                "--tlskey",
                "/certs/key.pem",
                "exec",
                "-i",
                "box",
                "x"
            ]
        );
    }

    #[test]
    fn caches_are_named_for_the_user() {
        let road = Road::to(&Target::parse("docker://box?user=7:8").unwrap());
        assert_eq!(road.cache(), "/tmp/hmz-7");
        assert!(road.owned());
        let road = Road::to(&Target::parse("ssh://h").unwrap());
        assert_eq!(road.cache(), "${XDG_CACHE_HOME:-$HOME/.cache}/hmz");
        assert!(!road.owned());
    }

    #[test]
    fn an_exec_target_runs_under_its_own_prefix() {
        assert_eq!(
            line("exec://box?argv=/bin/run&argv=--in&argv=a b", &["x", "y z"]),
            ["/bin/run", "--in", "a b", "x", "y z"]
        );
        assert_eq!(
            line("exec://box?argv=/bin/run&quote=1", &["x", "it's"]),
            ["/bin/run", "exec x 'it'\"'\"'s'"]
        );
        assert_eq!(line("exec://box", &["x", "y"]), ["x", "y"]);
        let road = Road::to(&Target::parse("exec://box?argv=/bin/run").unwrap());
        assert!(!road.quotes());
        assert_eq!(road.cache(), REMOTE_CACHE);
        assert!(!road.owned());
        let road = Road::to(&Target::parse("exec://box?argv=/bin/run&cache=/c&owned=1").unwrap());
        assert_eq!(road.cache(), "/c");
        assert!(road.owned());
    }

    #[test]
    fn reuse_is_off_when_said_so() {
        assert_eq!(reuse_flags(false, ""), ["-o", "ControlPath=none"]);
        // Short enough for a socket path, as an XDG_RUNTIME_DIR is.
        let dir = tempfile::tempdir_in("/tmp").unwrap();
        let flags = reuse_flags(true, dir.path().to_str().unwrap());
        let uid = nix::unistd::getuid().as_raw();
        assert_eq!(
            flags.last().unwrap(),
            &format!("ControlPath={}/hmz-ssh-{uid}/%C", dir.path().display())
        );
        // A digest of the options joins the name, as Python's `repr` of them spells them.
        let told = with_options(&flags, &[("F".into(), "/c".into())]);
        let expected = &hex::encode(Sha256::digest(b"(('F', '/c'),)"))[..8];
        assert!(told.last().unwrap().ends_with(&format!("%C-{expected}")));
    }

    #[test]
    fn a_daemon_over_ssh_is_dialled_through_a_shim() {
        let said = line("docker://box@ssh://me@daemon?IdentityFile=/k%20ey", &["x"]);
        let path = said.iter().find(|word| word.starts_with("PATH=")).unwrap();
        let shim = PathBuf::from(path["PATH=".len()..].split(':').next().unwrap());
        let flags = "-o 'IdentityFile=\"/k ey\"'";
        let digest = &hex::encode(Sha256::digest(flags.as_bytes()))[..16];
        assert_eq!(shim, machine().unwrap().join("docker-ssh").join(digest));
        let script = fs::read_to_string(shim.join("ssh")).unwrap();
        assert!(
            script.ends_with(&format!("exec ssh {flags} \"$@\"\n")),
            "{script}"
        );
        assert_eq!(
            fs::metadata(shim.join("ssh")).unwrap().mode() & 0o777,
            0o700
        );
        let docker = said.iter().position(|word| word == "docker").unwrap();
        assert_eq!(said[docker + 1..docker + 3], ["--host", "ssh://me@daemon"]);
    }
}
