//! Bubblewrap: a fence put up with namespaces, where Landlock cannot hold it.
//!
//! A Linux kernel older than 6.2 (Landlock ABI 3, the first that can keep a file that may only
//! be read from being truncated), or one booted without Landlock, holds no fence with Landlock
//! at all, and one older than 6.7 cannot cut the network with it. Most such kernels still lend an
//! unprivileged process a user namespace, and with it a mount namespace and a network
//! namespace of its own -- which is what `bwrap` builds a sandbox out of. So where `--sandbox`
//! leaves the choice to this machine and Landlock cannot, or where it names `bwrap`, a fence is
//! put up this way instead ([`crate::fence::backend`]).
//!
//! The program is given a root of its own, empty and read-only, and every path the fence
//! grants is mounted into it from this machine at the path it leads to -- read-only where it
//! may be read, writable where it may be written, the devices as devices -- the shallower
//! first, so that a deeper one is mounted over it. A carve-out is a mount too, over the grant
//! it lies beneath and before any grant at its own depth: read-only where it may be read, and
//! an empty read-only directory or an empty file where it may not be reached. What it writes
//! is mounted from the descriptor [`Fence::reached`] held it by, never from its name again, so
//! that what is mounted is what was checked. A link on the way to a granted path is made again
//! in the root, where no directory mounted from this machine already holds it.
//!
//! Each fence has its own PID namespace and procfs. The relay runs as PID 1 so that it
//! can pass signals on to the program and collect orphans. The wrapper outside waits for
//! bubblewrap and knows the relay only by the outer PID bubblewrap reports.
//!
//! No fence holds a capability. bubblewrap drops them all for a caller who is not root, but
//! keeps a caller of uid 0 its own unless told otherwise, so every fence tells it to drop them
//! all, and the relay refuses to start the program where any is left. What the relay says as it
//! refuses is said back on a pipe, for the wrapper to refuse the fence with.
//!
//! Where the network is cut the program gets a network namespace of its own, whose loopback is
//! the only interface it has; what still has to cross that edge -- the proxy that is the one
//! way out, and a port a CLI serves itself to its driver at -- is carried across it by
//! [`crate::fence::relay`], which the program is started beneath.
//!
//! It differs from Landlock in what a kernel lets it do. A carve-out that is not there cannot
//! be mounted over without making it on this machine, so a fence carving out such a path is
//! refused ([`carves`]) rather than held; and what is not granted is not there at all, rather
//! than there and unreachable.

use std::ffi::OsString;
use std::io;
use std::os::fd::RawFd;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use crate::fence::Fence;
use crate::fence::policy::{NONE, PROC, READ, under};

const PID_NAMESPACE: [&str; 2] = ["--unshare-pid", "--as-pid-1"];
const PROCFS: [&str; 2] = ["--proc", PROC];
const NO_CAPABILITIES: [&str; 2] = ["--cap-drop", "ALL"];

/// Where `bwrap` is looked for where it is not on the `PATH`.
pub const PLACES: [&str; 3] = ["/usr/bin/bwrap", "/usr/local/bin/bwrap", "/bin/bwrap"];

/// The `bwrap` on this machine: on the `PATH`, else in [`PLACES`].
pub fn program() -> Option<PathBuf> {
    let on_path = std::env::var_os("PATH")
        .into_iter()
        .flat_map(|path| std::env::split_paths(&path).collect::<Vec<_>>())
        .map(|dir| dir.join("bwrap"));
    on_path
        .chain(PLACES.iter().map(PathBuf::from))
        .find(|one| runnable(one))
}

fn runnable(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    path.metadata()
        .is_ok_and(|held| held.is_file() && held.permissions().mode() & 0o111 != 0)
}

/// Whether bubblewrap holds a fence here, cutting the network too where `net`; asked of it
/// once.
///
/// By putting one up, around the relay a fence's program is started beneath: a `bwrap` that
/// is installed is not one that starts, on a kernel that lends no unprivileged user namespace,
/// in a container whose seccomp profile refuses one, or inside a fence already -- Landlock
/// forbids the mounts it is made of. Nor does one older than 0.2.0, which knows neither
/// `--as-pid-1` nor `--cap-drop`. And one that starts but leaves its fence a capability, as it
/// does a caller of uid 0 that may not drop them, holds nothing: the relay starts nothing
/// there, and says why ([`refused`]).
pub fn available(net: bool) -> bool {
    held(net).is_ok()
}

/// Why bubblewrap, which starts here, holds no fence: what the relay said as it refused to
/// start anything in the one [`available`] put up. `None` where it holds one, or does not start.
pub fn refused(net: bool) -> Option<&'static str> {
    held(net).as_ref().err()?.as_deref()
}

/// What putting a fence up here came to, for each of `net`: nothing, or what the relay said.
fn held(net: bool) -> &'static Result<(), Option<String>> {
    static FS: OnceLock<Result<(), Option<String>>> = OnceLock::new();
    static NET: OnceLock<Result<(), Option<String>>> = OnceLock::new();
    (if net { &NET } else { &FS }).get_or_init(|| probe(net))
}

#[cfg(target_os = "linux")]
fn probe(net: bool) -> Result<(), Option<String>> {
    use std::os::fd::AsRawFd;
    use std::os::unix::process::CommandExt;

    let (Some(bwrap), Ok(relay)) = (program(), crate::transport::ship::myself()) else {
        return Err(None);
    };
    let (heard, report) = report_pipe().map_err(|_| None)?;
    let told = report.as_raw_fd();
    let mut line = std::process::Command::new(&bwrap);
    line.args(["--ro-bind", "/", "/", "--die-with-parent"])
        .args(PID_NAMESPACE)
        .args(PROCFS)
        .args(NO_CAPABILITIES);
    if net {
        line.arg("--unshare-net");
    }
    line.arg("--")
        .args(relay_line(
            &relay,
            told,
            None,
            &[bwrap.clone().into_os_string(), "--version".into()],
        ))
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null())
        .process_group(0);
    // SAFETY: fcntl is async-signal-safe.
    unsafe {
        line.pre_exec(move || {
            // Only this child may inherit the descriptor the relay says why on.
            if libc::fcntl(told, libc::F_SETFD, 0) < 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(())
        });
    }
    let ran = {
        let _forking = crate::fence::seat::forking();
        line.spawn()
    }
    .and_then(|mut child| {
        use nix::errno::Errno;
        use nix::sys::signal::{Signal, killpg};
        use nix::sys::wait::{Id, WaitPidFlag, waitid};

        // What bubblewrap left in its group ends with it -- one that dies putting a fence up
        // can leave the namespace it was making behind, blocked for good -- before it is
        // collected, while the group's number is still its own.
        let pid = nix::unistd::Pid::from_raw(child.id() as libc::pid_t);
        let ended = WaitPidFlag::WEXITED | WaitPidFlag::WNOWAIT;
        while waitid(Id::Pid(pid), ended) == Err(Errno::EINTR) {}
        let _ = killpg(pid, Signal::SIGKILL);
        child.wait()
    });
    drop(report);
    let why =
        refusal(heard).map_err(|why| Some(format!("cannot read what the relay said: {why}")))?;
    if !why.is_empty() {
        return Err(Some(why));
    }
    match ran {
        Ok(status) if status.success() => Ok(()),
        _ => Err(None),
    }
}

#[cfg(not(target_os = "linux"))]
fn probe(_: bool) -> Result<(), Option<String>> {
    Err(None)
}

/// The relay, as bubblewrap is told to start it: `relay` saying why it starts nothing on
/// `report`, carrying loopback through `through` where the network is cut, and starting `argv`.
#[cfg(target_os = "linux")]
fn relay_line(
    relay: &Path,
    report: RawFd,
    through: Option<&str>,
    argv: &[OsString],
) -> Vec<OsString> {
    let mut said: Vec<OsString> = vec![
        relay.into(),
        "internal".into(),
        "fence".into(),
        "--report".into(),
        report.to_string().into(),
        "--relay".into(),
    ];
    said.extend(through.map(OsString::from));
    said.push("--".into());
    said.extend(argv.iter().cloned());
    said
}

/// A pipe for the relay to say why it starts nothing on: the end read, and the end it writes.
/// Neither blocks: what is read is read once bubblewrap has ended, and a bubblewrap that dies
/// putting a fence up can leave the namespace it was making behind, blocked for good, holding
/// a copy of the other end.
#[cfg(target_os = "linux")]
fn report_pipe() -> nix::Result<(std::os::fd::OwnedFd, std::os::fd::OwnedFd)> {
    use nix::fcntl::OFlag;
    nix::unistd::pipe2(OFlag::O_CLOEXEC | OFlag::O_NONBLOCK)
}

/// What the relay said on `heard` by the time bubblewrap ended: all it says, having ended
/// first, read as far as there is anything to read.
#[cfg(target_os = "linux")]
fn refusal(heard: std::os::fd::OwnedFd) -> io::Result<String> {
    use std::io::Read;

    let mut held = Vec::new();
    match std::fs::File::from(heard).read_to_end(&mut held) {
        Err(why) if why.kind() != io::ErrorKind::WouldBlock => Err(why),
        _ => Ok(String::from_utf8_lossy(&held).into_owned()),
    }
}

/// Refuse a missing carve-out, or one whose host path cannot name the same entry in
/// the private procfs. Access to /proc itself is set on the new mount.
pub fn carves(fence: &Fence) -> io::Result<()> {
    for path in fence.keep.iter().chain(&fence.deny) {
        if path != PROC && (under(path, PROC) || real(path).is_some_and(|at| under(&at, PROC))) {
            return Err(io::Error::other(format!(
                "{path}: bubblewrap cannot carve out a path inside its private /proc"
            )));
        }
        if std::fs::symlink_metadata(path).is_err() {
            return Err(io::Error::new(
                io::ErrorKind::NotFound,
                format!("{path}: bubblewrap cannot carve out a path that is not there"),
            ));
        }
    }
    Ok(())
}

fn depth(path: &str) -> usize {
    path.split('/').filter(|one| !one.is_empty()).count()
}

fn device(path: &str) -> bool {
    path == "/dev" || path.starts_with("/dev/")
}

/// Whether `path` is strictly beneath `root`.
fn beneath(path: &str, root: &str) -> bool {
    path != root && (root == "/" || path.starts_with(&format!("{root}/")))
}

/// Where a path leads, every link followed; `None` where it leads nowhere.
fn real(path: &str) -> Option<String> {
    std::fs::canonicalize(path)
        .ok()
        .map(|one| one.to_string_lossy().into_owned())
}

/// Leave procfs to the private mount, including links to it. Never resolve an explicit
/// /proc/self or /proc/<pid> against the wrapper's processes.
fn host_path(path: &str) -> Option<String> {
    if under(path, PROC) {
        return None;
    }
    real(path).filter(|at| !under(at, PROC))
}

/// Every name on the way to a path, the path included, that is a symbolic link, each where it
/// is: beneath the directory the names before it lead to, links followed. `/bin/sh` is at
/// `/usr/bin/sh` where `/bin` is a link to `usr/bin`, and a `/usr` mounted from this machine
/// holds it already.
fn links(path: &str) -> Vec<String> {
    let mut at = String::new();
    let mut found = Vec::new();
    for part in path.split('/').filter(|one| !one.is_empty()) {
        at = format!("{at}/{part}");
        if Path::new(&at).is_symlink() {
            found.push(at.clone());
            match real(&at) {
                Some(led) => at = if led == "/" { String::new() } else { led },
                None => break,
            }
        }
    }
    found
}

/// Other procfs mounts, including bind mounts of procfs subtrees. Mountinfo's fifth
/// field is the mount point. Decode backslashes last so a literal escape stays literal.
#[cfg(any(target_os = "linux", test))]
fn other_procfs(mountinfo: &str) -> io::Result<Vec<String>> {
    let mut mounts = Vec::new();
    for line in mountinfo.lines() {
        let (fields, fs) = line.split_once(" - ").ok_or_else(|| {
            io::Error::new(io::ErrorKind::InvalidData, "missing mountinfo separator")
        })?;
        if !fs.starts_with("proc ") {
            continue;
        }
        let path = fields
            .split(' ')
            .nth(4)
            .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "missing mount point"))?;
        if !under(path, PROC) {
            mounts.push(
                path.replace(r"\040", " ")
                    .replace(r"\011", "\t")
                    .replace(r"\012", "\n")
                    .replace(r"\134", "\\"),
            );
        }
    }
    // Cover an outer mount last, including anything mounted beneath it.
    mounts.sort_unstable_by(|a, b| b.cmp(a));
    mounts.dedup();
    Ok(mounts)
}

/// The `bwrap` command line that puts a program inside a fence.
///
/// `reached` is what the fence writes, as [`Fence::reached`] held it, each path with the
/// descriptor holding it; one with none is not there, and is granted nothing. `bwrap` says the
/// relay's outer pid on `info`. `inner` runs the relay and the program it looks after.
///
/// Every mount is made at the path it leads to, links followed: `bwrap` makes its mounts
/// before the root it builds is the program's, so a link at a mount's destination -- one
/// `/etc/localtime` is -- would be followed into a root that has nothing in it.
pub fn command(
    fence: &Fence,
    reached: &[(String, Option<RawFd>)],
    info: RawFd,
    inner: &[OsString],
    bwrap: &Path,
    other_procfs: &[String],
) -> Vec<OsString> {
    // Each mount as the depth it is at, whether it is a grant -- which at one depth is mounted
    // after a carve-out, being the wider -- and what says it.
    let mut mounts: Vec<(usize, u8, Vec<String>)> = Vec::new();
    let mut late: Vec<String> = Vec::new();
    // Replace /proc after any recursive bind of /. A path-by-path fence may
    // grant less than the usual devices.
    mounts.push((depth(PROC), 0, PROCFS.map(String::from).into()));
    match fence.level(PROC) {
        NONE => {
            mounts.push((depth(PROC), 0, vec!["--tmpfs".into(), PROC.into()]));
            late.extend(["--remount-ro".into(), PROC.into()]);
        }
        READ => late.extend(["--remount-ro".into(), PROC.into()]),
        _ => {}
    }
    for path in &fence.read {
        if let Some(at) = host_path(path) {
            let flag = if device(&at) {
                "--dev-bind"
            } else {
                "--ro-bind"
            };
            mounts.push((depth(&at), 1, vec![flag.into(), at.clone(), at]));
        }
    }
    for (at, fd) in reached {
        if let Some(fd) = fd
            && !under(at, PROC)
        {
            // A written root holds `/dev`, and `--bind` would leave no device in it to open.
            let flag = if at == "/" || device(at) {
                "--dev-bind"
            } else {
                "--bind"
            };
            mounts.push((
                depth(at),
                1,
                vec![flag.into(), format!("/proc/self/fd/{fd}"), at.clone()],
            ));
        }
    }
    for path in &fence.keep {
        if let Some(at) = host_path(path) {
            mounts.push((depth(&at), 0, vec!["--ro-bind".into(), at.clone(), at]));
        }
    }
    for path in &fence.deny {
        if let Some(at) = host_path(path) {
            if Path::new(&at).is_dir() {
                mounts.push((depth(&at), 0, vec!["--tmpfs".into(), at.clone()]));
                late.extend(["--remount-ro".into(), at]);
            } else {
                mounts.push((
                    depth(&at),
                    0,
                    vec!["--ro-bind".into(), "/dev/null".into(), at],
                ));
            }
        }
    }
    // What is mounted from this machine, and so holds every link beneath it as it is here.
    let held: Vec<String> = mounts
        .iter()
        .filter(|(_, _, said)| said[0] != "--tmpfs")
        .filter_map(|(_, _, said)| said.last().cloned())
        .collect();
    let named = fence
        .read
        .iter()
        .chain(&fence.write)
        .chain((!fence.tmp.is_empty()).then_some(&fence.tmp));
    let mut made: Vec<String> = Vec::new();
    for link in named
        .filter(|name| !under(name, PROC))
        .flat_map(|name| links(name))
    {
        if made.contains(&link) || held.iter().any(|one| beneath(&link, one)) {
            continue;
        }
        if let Ok(to) = std::fs::read_link(&link) {
            mounts.push((
                depth(&link),
                1,
                vec![
                    "--symlink".into(),
                    to.to_string_lossy().into_owned(),
                    link.clone(),
                ],
            ));
            made.push(link);
        }
    }
    mounts.sort_by_key(|(depth, grant, _)| (*depth, *grant));
    // The last mount covering this path decides whether a recursive bind still
    // exposes it. A deeper bind can also bring back part of a hidden procfs.
    for at in other_procfs {
        let exposed = mounts.iter().rev().find_map(|(_, _, args)| {
            let root = args.last()?;
            match args[0].as_str() {
                "--tmpfs" => under(at, root).then_some(false),
                "--bind" | "--dev-bind" | "--ro-bind" => {
                    (under(at, root) || beneath(root, at)).then_some(true)
                }
                _ => None,
            }
        });
        if exposed != Some(true) {
            continue;
        }
        // A mount below an unsearchable directory is unreachable in the fence
        // too. Asking bubblewrap to create its parents there would fail setup.
        let Ok(metadata) = std::fs::symlink_metadata(at) else {
            continue;
        };
        if metadata.is_dir() {
            late.extend([
                "--tmpfs".into(),
                at.clone(),
                "--remount-ro".into(),
                at.clone(),
            ]);
        } else {
            late.extend(["--ro-bind".into(), "/dev/null".into(), at.clone()]);
        }
    }
    if !held.iter().any(|one| one == "/") {
        // The root bubblewrap makes is an empty one of its own: nothing is there but what is
        // mounted, and read-only once it all is, so nothing can be made there either.
        late.extend(["--remount-ro".into(), "/".into()]);
    }
    let mut said: Vec<OsString> = vec![
        bwrap.into(),
        "--die-with-parent".into(),
        "--info-fd".into(),
        info.to_string().into(),
    ];
    said.extend(PID_NAMESPACE.map(OsString::from));
    said.extend(NO_CAPABILITIES.map(OsString::from));
    if !fence.online {
        said.push("--unshare-net".into());
    }
    said.extend(
        mounts
            .into_iter()
            .flat_map(|(_, _, one)| one)
            .map(OsString::from),
    );
    said.extend(late.into_iter().map(OsString::from));
    said.push("--".into());
    said.extend(inner.iter().cloned());
    said
}

/// PID 1's outer pid, as `bwrap` says it on its info descriptor: read up to the end of the one
/// object rather than to the end of the stream, which the program may hold open as long as it
/// runs. `None` where `bwrap` said nothing, having failed before it started the program.
pub fn child(info: std::os::fd::OwnedFd) -> Option<i32> {
    use std::io::Read;
    let mut file = std::fs::File::from(info);
    let mut held = Vec::new();
    let mut chunk = [0u8; 4096];
    loop {
        let read = match file.read(&mut chunk) {
            Ok(0) | Err(_) => return None,
            Ok(read) => read,
        };
        held.extend_from_slice(&chunk[..read]);
        let mut stream =
            serde_json::Deserializer::from_slice(&held).into_iter::<serde_json::Value>();
        if let Some(Ok(said)) = stream.next() {
            return said
                .get("child-pid")
                .and_then(serde_json::Value::as_i64)
                .and_then(|pid| i32::try_from(pid).ok());
        }
    }
}

/// Linux: `run` from the scratch on, under bubblewrap; `walled` is the fence with its scratch.
#[cfg(target_os = "linux")]
pub(crate) fn put_up(
    fence: &Fence,
    walled: &Fence,
    argv: &[OsString],
    seat: &crate::fence::seat::Seat,
    mask: Option<nix::sys::signal::SigSet>,
) -> Result<crate::fence::seat::Ended, String> {
    use std::os::fd::AsRawFd;
    use std::os::unix::process::CommandExt;

    use crate::exit;
    use crate::fence::policy::spelled;
    use crate::fence::relay;
    use crate::fence::seat::Ended;
    use crate::fence::wrap::{Scratch, Serving, environ, waited_aimed, waited_in};

    let bwrap = program().ok_or("this machine cannot fence a program: it has no bwrap")?;
    carves(fence).map_err(|why| spelled(&why))?;
    let proxy = Serving::start(fence)?;
    let port = proxy.port();
    let through = if port.is_some() {
        Some(Scratch::fresh("hmz.")?)
    } else {
        None
    };
    let ours = crate::transport::ship::myself().map_err(|why| spelled(&why))?;
    let mut walled = walled.granting(&[ours.to_string_lossy().into_owned()], &[], &[], &[]);
    let mut bridges = Vec::new();
    if let (Some(port), Some(through)) = (port, &through) {
        walled = walled.granting(&[], std::slice::from_ref(&through.path), &[], &[]);
        bridges =
            relay::outside(&through.path, port, &fence.listen).map_err(|why| spelled(&why))?;
    }
    // What the relay says why it starts nothing on, read once bubblewrap has ended.
    let (heard, report) = report_pipe().map_err(|errno| spelled(&errno.into()))?;
    let inner = relay_line(
        &ours,
        report.as_raw_fd(),
        through.as_ref().map(|one| one.path.as_str()),
        argv,
    );
    // Do not resolve host PIDs or hand bubblewrap a descriptor for the host's procfs,
    // even through a link.
    let written: Vec<_> = walled
        .write
        .iter()
        .filter(|path| !under(path, PROC))
        .cloned()
        .collect();
    let mut reached = walled
        .reached(Some(&written))
        .map_err(|why| spelled(&why))?;
    reached.retain(|(at, _)| !under(at, PROC));
    let (info, said) =
        nix::unistd::pipe2(nix::fcntl::OFlag::O_CLOEXEC).map_err(|errno| spelled(&errno.into()))?;
    let handed: Vec<RawFd> = [said.as_raw_fd(), report.as_raw_fd()]
        .into_iter()
        .chain(
            reached
                .iter()
                .filter_map(|(_, fd)| fd.as_ref().map(AsRawFd::as_raw_fd)),
        )
        .collect();
    let raw: Vec<(String, Option<RawFd>)> = reached
        .iter()
        .map(|(at, fd)| (at.clone(), fd.as_ref().map(AsRawFd::as_raw_fd)))
        .collect();
    let procfs = std::fs::read_to_string("/proc/self/mountinfo")
        .and_then(|info| other_procfs(&info))
        .map_err(|why| format!("cannot read /proc/self/mountinfo: {why}"))?;
    let line = command(&walled, &raw, said.as_raw_fd(), &inner, &bwrap, &procfs);
    let env = environ(fence, seat.environ(), &walled.tmp, port);
    let mut command = std::process::Command::new(&line[0]);
    command.args(&line[1..]).env_clear().envs(env);
    seat.seat(&mut command).map_err(|why| spelled(&why))?;
    // Keep a group signal from killing the monitor and thus the whole namespace before
    // the program can handle it. The relay clears the mask inside.
    let blocked = nix::sys::signal::SigSet::all();
    // SAFETY: pthread_sigmask and fcntl are async-signal-safe.
    unsafe {
        command.pre_exec(move || {
            blocked.thread_block()?;
            // Only this child may inherit the mount descriptors and both pipes.
            for fd in &handed {
                if libc::fcntl(*fd, libc::F_SETFD, 0) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
            }
            Ok(())
        });
    }
    let forking = crate::fence::seat::forking();
    let spawned = command.spawn();
    drop(forking);
    drop(said);
    drop(report);
    drop(reached);
    let child = match spawned {
        Ok(child) => child,
        Err(why) => return Err(spelled(&why)),
    };
    let pid = child.id() as libc::pid_t;
    let init = self::child(info);
    let status = if let Some(mask) = mask {
        Ended::Code(waited_aimed(pid, init.unwrap_or(pid), Some(mask)))
    } else {
        // The monitor leads the turn's process group. Release queued signals only
        // once the relay has joined it and can receive them.
        if let (Some(started), Some(relay)) = (&seat.started, init) {
            started.tell_in_group(relay, pid);
        }
        waited_in(seat, pid)
    };
    for bridge in bridges {
        bridge.stop();
    }
    drop(proxy);
    drop(through);
    // A relay that started nothing said why: no fence was put up, and whoever asked says so.
    let why = refusal(heard).map_err(|why| format!("cannot read what the relay said: {why}"))?;
    if !why.is_empty() {
        return Err(why);
    }
    // A `bwrap` that never said it started the program put no fence up: it said why.
    Ok(if init.is_some() {
        status
    } else {
        Ended::Code(exit::UNFENCED)
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    /// The mounts a command line says, in order, each as its flag and what it names.
    fn mounts(said: &[OsString]) -> Vec<Vec<String>> {
        let said: Vec<String> = said
            .iter()
            .map(|one| one.to_string_lossy().into_owned())
            .collect();
        let end = said.iter().position(|one| one == "--").unwrap();
        let mut held = Vec::new();
        let mut at = 0;
        while at < end {
            let width = match said[at].as_str() {
                "--ro-bind" | "--bind" | "--dev-bind" | "--symlink" => 3,
                "--tmpfs" | "--remount-ro" | "--proc" => 2,
                _ => {
                    at += 1;
                    continue;
                }
            };
            held.push(said[at..at + width].to_vec());
            at += width;
        }
        held
    }

    fn strings(said: &[&str]) -> Vec<String> {
        said.iter().map(|one| (*one).to_owned()).collect()
    }

    fn tmp() -> (tempfile::TempDir, String) {
        let dir = tempfile::tempdir().unwrap();
        let path = std::fs::canonicalize(dir.path())
            .unwrap()
            .to_string_lossy()
            .into_owned();
        (dir, path)
    }

    #[test]
    fn the_shallower_is_mounted_first_and_a_carve_out_before_a_grant() {
        let (_dir, root) = tmp();
        let work = format!("{root}/work");
        std::fs::create_dir_all(format!("{work}/secret")).unwrap();
        std::fs::create_dir_all(format!("{work}/kept")).unwrap();
        let fence = Fence {
            read: vec!["/usr".into()],
            write: vec![work.clone()],
            keep: vec![format!("{work}/kept")],
            deny: vec![format!("{work}/secret")],
            ..Fence::default()
        };

        let said = command(
            &fence,
            &[(work.clone(), Some(7))],
            9,
            &["cli".into(), "-x".into()],
            Path::new("bwrap"),
            &[],
        );

        assert_eq!(
            &said[..4],
            &["bwrap", "--die-with-parent", "--info-fd", "9"]
        );
        assert!(!said.iter().any(|one| one == "--unshare-net"));
        assert_eq!(&said[said.len() - 2..], &["cli", "-x"]);
        let held = mounts(&said);
        let index = |one: &[&str]| held.iter().position(|it| *it == strings(one)).unwrap();
        assert!(
            index(&["--ro-bind", "/usr", "/usr"]) < index(&["--bind", "/proc/self/fd/7", &work])
        );
        assert!(
            index(&["--bind", "/proc/self/fd/7", &work])
                < index(&["--tmpfs", &format!("{work}/secret")])
        );
        index(&[
            "--ro-bind",
            &format!("{work}/kept"),
            &format!("{work}/kept"),
        ]);
        assert_eq!(
            &held[held.len() - 2..],
            &[
                strings(&["--remount-ro", &format!("{work}/secret")]),
                strings(&["--remount-ro", "/"]),
            ]
        );
    }

    #[test]
    fn a_procfs_mask_follows_the_visible_binds_through_a_carve_out() {
        let (_dir, root) = tmp();
        let denied = format!("{root}/hidden");
        let granted = format!("{denied}/allowed");
        let visible = format!("{root}/host proc");
        let hidden = format!("{denied}/proc");
        let exposed_again = format!("{granted}/proc");
        for path in [&visible, &hidden, &exposed_again] {
            std::fs::create_dir_all(path).unwrap();
        }
        let info = format!(
            "10 1 0:6 / {root}/host\\040proc rw shared:2 - proc proc rw\n\
             11 1 0:6 / {hidden} rw - proc proc rw\n\
             12 1 0:6 / {exposed_again} rw - proc proc rw\n"
        );
        let fence = Fence {
            read: vec![root, granted],
            deny: vec![denied],
            ..Fence::default()
        };
        let held = mounts(&command(
            &fence,
            &[],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &other_procfs(&info).unwrap(),
        ));
        for path in [&visible, &exposed_again] {
            assert!(held.contains(&strings(&["--tmpfs", path])));
            assert!(held.contains(&strings(&["--remount-ro", path])));
        }
        assert!(!held.iter().any(|mount| mount.last() == Some(&hidden)));
    }

    #[test]
    fn a_carve_out_at_the_depth_of_a_grant_is_mounted_before_it() {
        let (_dir, root) = tmp();
        std::fs::create_dir(format!("{root}/a")).unwrap();
        let fence = Fence {
            write: vec![format!("{root}/b")],
            deny: vec![format!("{root}/a")],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[(format!("{root}/b"), Some(3))],
            4,
            &["x".into()],
            Path::new("bwrap"),
            &[],
        ));

        let mask = strings(&["--tmpfs", &format!("{root}/a")]);
        let grant = strings(&["--bind", "/proc/self/fd/3", &format!("{root}/b")]);
        assert!(
            held.iter().position(|one| one == &mask).unwrap()
                < held.iter().position(|one| one == &grant).unwrap()
        );
    }

    #[test]
    fn a_denied_file_is_an_empty_one() {
        let (_dir, root) = tmp();
        let secret = format!("{root}/secret.env");
        std::fs::write(&secret, "TOKEN=1").unwrap();
        let fence = Fence {
            write: vec![root.clone()],
            deny: vec![secret.clone()],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[(root, Some(3))],
            4,
            &["x".into()],
            Path::new("bwrap"),
            &[],
        ));

        assert!(held.contains(&strings(&["--ro-bind", "/dev/null", &secret])));
    }

    #[test]
    fn a_path_written_through_a_link_is_mounted_where_it_leads_and_linked_again() {
        let (_dir, root) = tmp();
        std::fs::create_dir_all(format!("{root}/data/codex")).unwrap();
        std::fs::create_dir(format!("{root}/home")).unwrap();
        let (name, at) = (format!("{root}/home/.codex"), format!("{root}/data/codex"));
        std::os::unix::fs::symlink(&at, &name).unwrap();
        let fence = Fence {
            write: vec![name.clone()],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[(at.clone(), Some(5))],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
        ));

        assert!(held.contains(&strings(&["--bind", "/proc/self/fd/5", &at])));
        assert!(held.contains(&strings(&["--symlink", &at, &name])));
    }

    #[test]
    fn a_link_in_a_mounted_directory_is_not_made_again() {
        let (_dir, root) = tmp();
        std::fs::create_dir(format!("{root}/real")).unwrap();
        std::os::unix::fs::symlink(format!("{root}/real"), format!("{root}/link")).unwrap();
        let fence = Fence {
            read: vec![root.clone(), format!("{root}/link")],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
        ));

        assert!(held.contains(&strings(&[
            "--ro-bind",
            &format!("{root}/real"),
            &format!("{root}/real")
        ])));
        assert!(!held.iter().any(|one| one[0] == "--symlink"));
    }

    #[test]
    fn a_link_reached_through_a_linked_directory_that_is_mounted_is_not_made_again() {
        // `/bin/sh` on a machine whose `/bin` is a link to `usr/bin`: with `/usr` mounted,
        // the link `sh` is in it already, and making it again is refused as existing.
        let (_dir, root) = tmp();
        std::fs::create_dir(format!("{root}/real")).unwrap();
        std::fs::write(format!("{root}/real/target"), "").unwrap();
        std::os::unix::fs::symlink("target", format!("{root}/real/inner")).unwrap();
        std::os::unix::fs::symlink("real", format!("{root}/link")).unwrap();
        let fence = Fence {
            read: vec![format!("{root}/real"), format!("{root}/link/inner")],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
        ));

        let made: Vec<_> = held.iter().filter(|one| one[0] == "--symlink").collect();
        assert_eq!(
            made,
            [&strings(&["--symlink", "real", &format!("{root}/link")])]
        );
    }

    #[test]
    fn a_path_not_there_is_granted_nothing() {
        let fence = Fence {
            read: vec!["/nowhere/at/all".into()],
            write: vec!["/nowhere".into()],
            ..Fence::default()
        };

        let said = command(
            &fence,
            &[("/nowhere".into(), None)],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
        );

        assert!(
            !said
                .iter()
                .any(|one| one.to_string_lossy().starts_with("/nowhere"))
        );
    }

    #[test]
    fn devices_are_mounted_as_devices() {
        let fence = Fence {
            read: vec!["/dev/zero".into()],
            write: vec!["/dev/null".into()],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[("/dev/null".into(), Some(5))],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
        ));

        assert!(held.contains(&strings(&["--dev-bind", "/dev/zero", "/dev/zero"])));
        assert!(held.contains(&strings(&["--dev-bind", "/proc/self/fd/5", "/dev/null"])));
    }

    #[test]
    fn a_written_root_is_this_machines_with_its_devices_and_stays_writable() {
        let fence = Fence {
            write: vec!["/".into()],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[("/".into(), Some(5))],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
        ));

        assert_eq!(
            held,
            vec![
                strings(&["--dev-bind", "/proc/self/fd/5", "/"]),
                strings(&["--proc", "/proc"])
            ]
        );
    }

    #[test]
    fn a_fence_that_cuts_the_network_gets_a_namespace_of_its_own() {
        let fence = Fence {
            online: false,
            ..Fence::default()
        };

        let said = command(&fence, &[], 6, &["x".into()], Path::new("bwrap"), &[]);

        assert!(said.iter().any(|one| one == "--unshare-net"));
    }

    #[test]
    fn carves_refuses_missing_paths_and_private_procfs_entries() {
        let (_dir, root) = tmp();
        let missing = Fence {
            write: vec![root.clone()],
            deny: vec![format!("{root}/missing")],
            ..Fence::default()
        };
        std::fs::create_dir(format!("{root}/kept")).unwrap();
        let there = Fence {
            write: vec![root.clone()],
            keep: vec![format!("{root}/kept")],
            ..Fence::default()
        };

        assert!(
            carves(&missing)
                .unwrap_err()
                .to_string()
                .contains("not there")
        );
        assert!(carves(&there).is_ok());
        #[cfg(target_os = "linux")]
        assert!(
            carves(&Fence {
                write: vec![PROC.into()],
                deny: vec!["/proc/self/status".into()],
                ..Fence::default()
            })
            .is_err()
        );
    }

    #[test]
    fn child_is_the_pid_bwrap_says_and_reads_no_further() {
        let (read, write) = nix::unistd::pipe().unwrap();
        nix::unistd::write(&write, b"{\n    \"child-pid\": 7\n}\n").unwrap();
        // The other end still open, as it is while the program that holds it runs.
        assert_eq!(child(read), Some(7));
        drop(write);
    }

    #[test]
    fn child_is_none_where_bwrap_said_nothing() {
        let (read, write) = nix::unistd::pipe().unwrap();
        drop(write);
        assert_eq!(child(read), None);
    }
}
