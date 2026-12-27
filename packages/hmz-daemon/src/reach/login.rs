//! The environment `run` takes where it is started without a terminal, as under a service manager:
//! the one its user's login shell exports, which has the programs and keys a profile adds.

use std::collections::BTreeMap;
use std::env;
use std::ffi::{CStr, OsStr, OsString};
use std::fs::OpenOptions;
use std::io::{ErrorKind, Read, Write};
use std::os::fd::AsRawFd;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::os::unix::fs::OpenOptionsExt;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::time::{Duration, Instant};

use anyhow::{Context, bail, ensure};

use crate::lifecycle::{apart, logs, signals};
use crate::plugins::{FILLED_IN, NAMED};
use crate::{places, users};

/// How long the shell is given, and a directory service: a profile that hangs, or asks something,
/// holds up no daemon.
const ANSWERING: Duration = Duration::from_secs(5);
const TICK: Duration = Duration::from_millis(10);

/// Written on both sides of the environment, which what a profile prints is not read as.
const MARK: &str = "__HMZ_ENV__";

/// Where the daemon keeps what it does, which is as whoever started it says and not as a
/// profile: each stays as it was, or unset.
const PLACES: [&str; 6] = [
    "HUMANIZE_HOME",
    "XDG_RUNTIME_DIR",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_STATE_HOME",
    "XDG_CACHE_HOME",
];
/// What a shell says of itself, which is true of nothing it starts.
const SHELLS: [&str; 4] = ["PWD", "OLDPWD", "SHLVL", "_"];

type Environment = BTreeMap<OsString, OsString>;

/// Drops the entries of `PATH` that are not whole paths, for this process and all it starts: a
/// program found by name comes from a directory named in full. One with none left is the
/// system's own, rather than none, for which a program may have a meaning of its own.
///
/// # Safety
/// No other thread may run.
pub unsafe fn path_kept_absolute() {
    let path = kept_absolute(&env::var_os("PATH").unwrap_or_default());
    // SAFETY: the caller's to hold.
    unsafe { env::set_var("PATH", path) };
}

/// Has `HOME` be the home this process found, for all it starts, where it is unset or empty.
///
/// # Safety
/// No other thread may run.
pub unsafe fn home_kept() {
    if let Some(home) = places::home() {
        // SAFETY: the caller's to hold.
        unsafe { env::set_var("HOME", home) };
    }
}

fn kept_absolute(path: &OsStr) -> OsString {
    let kept = env::split_paths(path).filter(|one| one.is_absolute());
    match env::join_paths(kept) {
        Ok(path) if !path.is_empty() => path,
        _ => standard_path(),
    }
}

fn standard_path() -> OsString {
    let mut said = [0_u8; 1024];
    // SAFETY: writes no more than the buffer it is given, its end included.
    let long = unsafe { libc::confstr(libc::_CS_PATH, said.as_mut_ptr().cast(), said.len()) };
    let said = CStr::from_bytes_until_nul(&said).ok();
    match said.filter(|_| (2..=1024).contains(&long)) {
        Some(said) => OsStr::from_bytes(said.to_bytes()).to_owned(),
        None => "/bin:/usr/bin".into(),
    }
}

/// Takes the environment of the user's login shell, where this process has no terminal. Where the
/// shell does not say it, this process keeps its own.
///
/// # Safety
/// No other thread may run.
pub unsafe fn takes_login() {
    if has_terminal() {
        return;
    }
    let own: Environment = env::vars_os().collect();
    let taken = asked().unwrap_or_else(|why| {
        logs(format_args!(
            "Could not read the login environment ({why:#}). Using the inherited \
             environment."
        ));
        own.clone()
    });
    let taken = settled(taken, &own);
    // SAFETY: the caller's to hold.
    unsafe {
        for name in own.keys().filter(|name| !taken.contains_key(*name)) {
            env::remove_var(name);
        }
        for (name, value) in taken {
            env::set_var(name, value);
        }
        path_kept_absolute();
        // A profile may have taken it away.
        home_kept();
    }
}

fn has_terminal() -> bool {
    let mut opens = OpenOptions::new();
    let opens = opens.read(true).custom_flags(libc::O_NOCTTY);
    opens.open("/dev/tty").is_ok()
}

/// A login shell's environment as a daemon is to have it, which had `own`.
fn settled(mut taken: Environment, own: &Environment) -> Environment {
    for name in PLACES {
        match own.get(OsStr::new(name)) {
            Some(value) => taken.insert(name.into(), value.clone()),
            None => taken.remove(OsStr::new(name)),
        };
    }
    if places::runtime_dir().is_none() {
        // The machine directory is under it, wherever a profile says temporary files go.
        taken.insert("TMPDIR".into(), places::temporary().into());
    }
    if let Some(python) = own.get(OsStr::new(NAMED)) {
        taken.insert(NAMED.into(), python.clone());
    }
    // Whoever started this process said that, and it was taken from them already.
    taken.remove(OsStr::new(FILLED_IN));
    for name in SHELLS {
        taken.remove(OsStr::new(name));
    }
    let said = |name: &str| taken.get(OsStr::new(name)).cloned().unwrap_or_default();
    let home = Some(PathBuf::from(said("HOME"))).filter(|one| one.is_absolute());
    let home = home.or_else(places::home).unwrap_or_default();
    let mut path = said("PATH");
    for one in [
        home.join(".local/bin").into_os_string(),
        said("UV_TOOL_BIN_DIR"),
        "/opt/homebrew/bin".into(),
        "/usr/local/bin".into(),
        "/usr/bin".into(),
        "/bin".into(),
    ] {
        let there = env::split_paths(&path).any(|held| held.as_os_str() == one);
        if !one.is_empty() && !there {
            path.push(":");
            path.push(one);
        }
    }
    taken.insert("PATH".into(), path);
    taken
}

/// What the user's login shell exports.
fn asked() -> anyhow::Result<Environment> {
    let shell = env::var_os("SHELL").filter(|one| !one.is_empty());
    let shell = shell.map(PathBuf::from).or_else(|| {
        let shell = users::own()?.shell.clone();
        (!shell.as_os_str().is_empty()).then_some(shell)
    });
    let shell = shell.unwrap_or_else(|| "/bin/sh".into());
    let program = ["/bin/env", "/usr/bin/env"]
        .into_iter()
        .find(|one| Path::new(one).is_file());
    let program = program.context("env is missing from the system search path")?;
    let frame = format!(r#"printf "\0%s\0" {MARK}"#);
    let script = format!("{frame}; {program} -0 && {frame}");
    let mut command = Command::new(&shell);
    apart(&mut command);
    let name = shell.file_name().unwrap_or_default();
    // A csh is a login shell only with nothing more said to it.
    let typed = (name == "csh" || name == "tcsh").then(|| format!("exec /bin/sh -c '{script}'\n"));
    match &typed {
        Some(_) => command.arg("-l").stdin(Stdio::piped()),
        None => command.args(["-ilc", &script]).stdin(Stdio::null()),
    };
    command.stdout(Stdio::piped()).stderr(Stdio::null());
    // A group of its own, which is ended whole where it does not answer.
    let mut child = command
        .process_group(0)
        .spawn()
        .with_context(|| shell.display().to_string())?;
    if let (Some(typed), Some(mut to)) = (typed, child.stdin.take()) {
        // Less than any pipe holds, so that a shell that reads nothing is not waited for.
        let _ = to.write_all(typed.as_bytes());
    }
    let (status, said) = answered(&mut child, usize::MAX)?;
    ensure!(status.success(), "{} ended with {status}", shell.display());
    framed(&said).with_context(|| format!("{} returned an incomplete environment", shell.display()))
}

/// All a child writes until it ends, which leads a group of its own: what it leaves running may hold
/// the pipe for longer. One that takes too long, or writes more than `most`, is ended with its group.
pub(crate) fn answered(child: &mut Child, most: usize) -> anyhow::Result<(ExitStatus, Vec<u8>)> {
    let mut from = child.stdout.take().context("it has no output")?;
    // SAFETY: plain system calls on a descriptor owned here.
    unsafe {
        let how = libc::fcntl(from.as_raw_fd(), libc::F_GETFL);
        libc::fcntl(from.as_raw_fd(), libc::F_SETFL, how | libc::O_NONBLOCK);
    }
    let until = Instant::now() + ANSWERING;
    let (mut said, mut some) = (Vec::new(), [0; 1 << 16]);
    loop {
        // Asked before the last of it is read, so that nothing is written after.
        let ended = child.try_wait()?;
        while said.len() <= most && Instant::now() < until {
            match from.read(&mut some) {
                Ok(0) => break,
                Ok(read) => said.extend_from_slice(&some[..read]),
                Err(why) if why.kind() == ErrorKind::Interrupted => {}
                Err(_) => break,
            }
        }
        let much = said.len() > most;
        if let Some(status) = ended {
            ensure!(!much, "it wrote more than {most} bytes");
            return Ok((status, said));
        }
        let told = signals::told().is_some();
        if told || much || Instant::now() >= until {
            // SAFETY: a plain system call, on the group its child leads, not waited for yet.
            unsafe { libc::killpg(child.id() as i32, libc::SIGKILL) };
            let _ = child.wait();
            if told {
                bail!("the daemon was stopped");
            }
            ensure!(!much, "it wrote more than {most} bytes");
            bail!("it did not answer within {} seconds", ANSWERING.as_secs());
        }
        std::thread::sleep(TICK);
    }
}

/// The environment between the first two marks of what a shell wrote.
fn framed(said: &[u8]) -> Option<Environment> {
    let mark = format!("\0{MARK}\0").into_bytes();
    let find = |some: &[u8]| some.windows(mark.len()).position(|one| one == mark);
    let said = &said[find(said)? + mark.len()..];
    let said = &said[..find(said)?];
    let entries = said.split(|one| *one == 0).filter_map(|one| {
        let named = one.iter().position(|one| *one == b'=')?;
        let (name, value) = (&one[..named], &one[named + 1..]);
        let owned = |some: &[u8]| OsString::from_vec(some.to_vec());
        (!name.is_empty()).then(|| (owned(name), owned(value)))
    });
    Some(entries.collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn an_environment_is_what_is_between_the_marks() {
        let said = b"hello\n\0__HMZ_ENV__\0A=1\nB=2\0C=a=b\0=no\0no\0D=\0\0__HMZ_ENV__\0bye";
        let taken = framed(said).unwrap();
        let taken: Vec<_> = taken
            .iter()
            .map(|(name, value)| (name.to_str().unwrap(), value.to_str().unwrap()))
            .collect();
        assert_eq!(taken, [("A", "1\nB=2"), ("C", "a=b"), ("D", "")]);
        for cut in [&said[..30], b"", b"\0__HMZ_ENV__\0"] {
            assert!(framed(cut).is_none());
        }
    }

    /// Never empty, which would have a program looked for in the working directory.
    #[test]
    fn a_path_of_no_whole_entry_is_the_system_s_own() {
        assert_eq!(kept_absolute(OsStr::new("/a:.:b::/c")), "/a:/c");
        for none in ["", ".", ".:bin:", "::"] {
            assert_eq!(kept_absolute(OsStr::new(none)), standard_path(), "{none:?}");
        }
    }

    #[test]
    fn a_system_has_a_path_of_its_own() {
        let path = standard_path();
        assert!(env::split_paths(&path).any(|one| one == Path::new("/bin")));
    }
}
