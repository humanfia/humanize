//! What the system says of a process, asked of Linux and of a Mac alike.

use std::os::unix::ffi::OsStrExt;
use std::path::PathBuf;

use sysinfo::{Pid, ProcessRefreshKind, ProcessStatus, ProcessesToUpdate, System, UpdateKind};

/// What a shell puts before a command that is to run in a session of its own, under the number it
/// was started with: `setsid`, which a Mac has not.
pub const APART: &str =
    "python3 -c 'import os, sys; os.setsid(); os.execvp(sys.argv[1], sys.argv[1:])'";

fn asks<T>(
    pid: i32,
    what: ProcessRefreshKind,
    of: impl FnOnce(&sysinfo::Process) -> T,
) -> Option<T> {
    let pid = Pid::from_u32(pid.try_into().unwrap());
    let mut system = System::new();
    system.refresh_processes_specifics(ProcessesToUpdate::Some(&[pid]), true, what);
    system.process(pid).map(of)
}

/// Whether a process runs: one that has ended does not, though nobody has waited for it.
pub fn runs(pid: i32) -> bool {
    let state = asks(pid, ProcessRefreshKind::nothing(), |one| one.status());
    state.is_some_and(|one| !matches!(one, ProcessStatus::Zombie | ProcessStatus::Dead))
}

/// Whether a process is there, though it be only to be waited for.
pub fn is_there(pid: i32) -> bool {
    let pid = nix::unistd::Pid::from_raw(pid);
    nix::sys::signal::kill(pid, None) != Err(nix::errno::Errno::ESRCH)
}

/// The directory a process stands in.
pub fn directory(pid: i32) -> Option<PathBuf> {
    let what = ProcessRefreshKind::nothing().with_cwd(UpdateKind::Always);
    asks(pid, what, |one| one.cwd().map(ToOwned::to_owned))?
}

/// What a process was started with in its environment. A Mac tells that of no program of its own.
pub fn environ(pid: i32) -> Vec<String> {
    let what = ProcessRefreshKind::nothing().with_environ(UpdateKind::Always);
    let said = |one: &sysinfo::Process| {
        let all = one.environ().iter();
        all.map(|one| String::from_utf8_lossy(one.as_bytes()).into_owned())
            .collect()
    };
    asks(pid, what, said).unwrap_or_default()
}

/// Whether a process was started with a text among its arguments or in its environment.
pub fn is_of(pid: i32, text: &str) -> bool {
    let what = ProcessRefreshKind::nothing()
        .with_cmd(UpdateKind::Always)
        .with_environ(UpdateKind::Always);
    let has = |one: &sysinfo::Process| {
        let mut all = one.cmd().iter().chain(one.environ());
        all.any(|one| one.to_string_lossy().contains(text))
    };
    asks(pid, what, has).unwrap_or_default()
}

/// The numbers of the processes started with a text among their arguments or in their environment,
/// each with its command line.
pub fn those_of(text: &str) -> Vec<(i32, String)> {
    let what = ProcessRefreshKind::nothing()
        .with_cmd(UpdateKind::Always)
        .with_environ(UpdateKind::Always);
    let mut system = System::new();
    system.refresh_processes_specifics(ProcessesToUpdate::All, true, what);
    let all = system.processes().iter().filter(|(_, one)| {
        let mut all = one.cmd().iter().chain(one.environ());
        one.thread_kind().is_none() && all.any(|one| one.to_string_lossy().contains(text))
    });
    all.map(|(pid, one)| {
        let line: Vec<_> = one.cmd().iter().map(|one| one.to_string_lossy()).collect();
        (pid.as_u32().try_into().unwrap(), line.join(" "))
    })
    .collect()
}

/// The numbers of the processes a process has, each with its command line.
pub fn children(parent: i32) -> Vec<(i32, String)> {
    let all = std::process::Command::new("ps")
        .args(["-A", "-ww", "-o", "pid=", "-o", "ppid=", "-o", "args="])
        .output()
        .unwrap();
    let all = String::from_utf8_lossy(&all.stdout).into_owned();
    let read = all.lines().filter_map(|line| {
        let (pid, rest) = line.trim_start().split_once(' ')?;
        let (its, args) = rest.trim_start().split_once(' ')?;
        (its.parse() == Ok(parent)).then_some((pid.parse().ok()?, args.to_owned()))
    });
    read.collect()
}
