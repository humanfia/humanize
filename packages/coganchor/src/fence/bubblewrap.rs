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
//! that what is mounted is what was checked. What it reads or carves out is mounted only at a
//! path that leads to itself, the protection naming where every other path led as it was
//! judged. A link on the way to a granted path is made again in the root, where no directory
//! mounted from this machine already holds it.
//!
//! The pseudo-terminals a fence writes are the program's own: its `/dev` is bubblewrap's
//! (`--dev`), with a `devpts` instance of the fence's own at `/dev/pts` and `/dev/ptmx` leading
//! into it, and the other device files the fence writes bound into it from this machine, each at
//! its name -- but for those `--dev` binds there from this machine itself, `/dev/null` and
//! `/dev/tty` among them, which no grant is mounted over. One written through a link --
//! `/dev/shm` leading to `/run/shm`, say -- or the scratch named through one is bound at its
//! name as where it leads is, unless anything else is mounted at or beneath where it leads, or
//! where it leads lies within another procfs or devpts mount or an ssh masters' directory: then
//! its name stays as that `/dev` has it, and one `--dev` does not make is not there.
//! Every `devpts` this machine has mounted is masked wherever a grant would hold it, as other
//! procfs mounts are, but in a fence that keeps this machine's `/dev`. So the pseudo-terminals
//! there are the ones the program opens itself; the terminal it was started on it holds already.
//! A fence that mounts this machine's `/dev` itself -- one that writes `/`, or grants `/dev` --
//! has every device there, as it says.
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
//!
//! And in what `bwrap` does. One older than 0.5 mounts a file only over a regular file or
//! nothing: anything else already there it opens to write first, which a socket refuses, a
//! device refuses where devices are off, and a FIFO waits on for a reader. So with such a
//! `bwrap` a fence that would mount a file over one of those -- the devices it grants over this
//! machine's, where it has no `/dev` of its own but reads `/` or keeps `/dev` to reading, or a
//! socket or a FIFO it carves out -- is refused before anything starts, naming the version it
//! needs.

use std::ffi::{OsStr, OsString};
use std::io;
use std::os::fd::RawFd;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use crate::fence::Fence;
use crate::fence::policy::{DEV, NONE, PROC, PTMX, PTS, READ, machine_dev, spelled_under as under};
#[cfg(target_os = "linux")]
use crate::fence::relay::Handed;

const PID_NAMESPACE: [&str; 2] = ["--unshare-pid", "--as-pid-1"];
const PROCFS: [&str; 2] = ["--proc", PROC];
const NO_CAPABILITIES: [&str; 2] = ["--cap-drop", "ALL"];
/// A `/dev` of bubblewrap's own: a few of this machine's devices, and a `devpts` instance of
/// the fence's own at [`PTS`] that [`PTMX`] leads into.
const OWN_DEV: [&str; 2] = ["--dev", DEV];
/// The devices [`OWN_DEV`] binds in that `/dev` from this machine's own, as bubblewrap does from
/// 0.2.0 on: the same nodes, writable, which a grant of one mounts nothing over.
const OWN_DEV_DEVICES: [&str; 6] = ["null", "zero", "full", "random", "urandom", "tty"];
/// Every other name [`OWN_DEV`] makes there: its links and its directories, and `console` where
/// its standard output is a terminal.
const OWN_DEV_OTHERS: [&str; 9] = [
    "stdin", "stdout", "stderr", "fd", "core", "shm", "pts", "ptmx", "console",
];

/// What mounts a path of this machine into the root.
#[cfg(any(target_os = "linux", test))]
const BINDS: [&str; 3] = ["--ro-bind", "--bind", "--dev-bind"];

/// What mounts something of its own there instead.
#[cfg(any(target_os = "linux", test))]
const FRESH: [&str; 3] = ["--tmpfs", "--proc", OWN_DEV[0]];

/// The first bubblewrap that mounts a file over a device, a socket or a FIFO ([`too_old`]).
#[cfg(any(target_os = "linux", test))]
const OVER_NODES: (u32, u32) = (0, 5);

/// How many fences [`fits`] keeps that they fit before it starts again.
#[cfg(target_os = "linux")]
const FITTED_KEPT: usize = 64;

/// Where `bwrap` is looked for after the `PATH`: the system's own places.
pub const PLACES: [&str; 3] = ["/usr/bin/bwrap", "/usr/local/bin/bwrap", "/bin/bwrap"];

/// The `bwrap` to run on this machine: on the `PATH`, else in [`PLACES`], as [`found`] looks.
/// Where there is none, the first passed over, if any.
pub fn program() -> Result<PathBuf, Option<PathBuf>> {
    let root = nix::unistd::getuid().is_root();
    found("bwrap", std::env::var_os("PATH").as_deref(), &PLACES, root)
}

/// The first `name` in an absolute directory of `path`, then the first of `places`, that runs
/// and is out of this user's reach both as named and where its links lead ([`out_of_reach`]),
/// by where they lead, so that what is run is what was looked at. Where none is, the first
/// passed over, if any. An empty or relative directory of `path` is never looked in. For
/// `root`, who may write anywhere, one of `places` is also taken as it is named, in the order
/// they come.
fn found(
    name: &str,
    path: Option<&OsStr>,
    places: &[&str],
    root: bool,
) -> Result<PathBuf, Option<PathBuf>> {
    let on_path = path
        .into_iter()
        .flat_map(std::env::split_paths)
        .filter(|dir| dir.is_absolute())
        .map(|dir| dir.join(name));
    let mut passed = None;
    for one in on_path.chain(places.iter().map(PathBuf::from)) {
        if !runnable(&one) {
            continue;
        }
        if root && places.iter().any(|place| one.as_path() == Path::new(place)) {
            return Ok(one);
        }
        match one.canonicalize() {
            Ok(real) if out_of_reach(&one) && out_of_reach(&real) => return Ok(real),
            _ => {
                passed.get_or_insert(one);
            }
        }
    }
    Err(passed)
}

/// Whether neither what `path` names nor any directory above it, each followed to where it
/// leads, is this user's own or one they may write. A read-only mount says nothing of what
/// another mount of the same files lets them write, so there only what no group or other may
/// write counts. What cannot be looked at does not.
fn out_of_reach(path: &Path) -> bool {
    use std::os::unix::fs::MetadataExt;

    use nix::errno::Errno;
    use nix::unistd::{AccessFlags, access, getuid};

    let me = getuid().as_raw();
    path.ancestors().all(|one| {
        let Ok(held) = one.metadata() else {
            return false;
        };
        held.uid() != me
            && match access(one, AccessFlags::W_OK) {
                Err(Errno::EACCES | Errno::EPERM) => true,
                Err(Errno::EROFS) => held.mode() & 0o022 == 0,
                _ => false,
            }
    })
}

fn runnable(path: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    path.metadata()
        .is_ok_and(|held| held.is_file() && held.permissions().mode() & 0o111 != 0)
}

/// `bwrap` as every fence and every probe starts it: with no environment, and from `/`, once
/// [`crate::fence::seat::Seat::seat`] has entered the program's directory, where it sets one,
/// and so refused one the program cannot start in. `bwrap` runs outside the fence, and nothing
/// meant for the program, a loader's variable among it, is for it: the relay is handed the
/// program's environment and directory instead, and gives them to the program inside
/// ([`put_up`]).
#[cfg(any(target_os = "linux", test))]
fn launcher(bwrap: &Path) -> std::process::Command {
    use std::os::unix::process::CommandExt;

    let mut command = std::process::Command::new(bwrap);
    command.env_clear();
    // SAFETY: what it runs is async-signal-safe.
    unsafe {
        command.pre_exec(crate::fence::seat::rooted);
    }
    command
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

/// Why bubblewrap holds no fence here, where that can be said: what the relay said as it
/// refused to start anything in the one [`available`] put up, or, where no `bwrap` is taken,
/// that the first passed over is ignored ([`program`]). `None` where it holds one, or does not
/// start for a reason it cannot say.
pub fn refused(net: bool) -> Option<&'static str> {
    held(net).as_ref().err()?.as_deref()
}

/// What putting a fence up here came to, for each of `net`: nothing, or why not, where that
/// can be said.
fn held(net: bool) -> &'static Result<(), Option<String>> {
    static FS: OnceLock<Result<(), Option<String>>> = OnceLock::new();
    static NET: OnceLock<Result<(), Option<String>>> = OnceLock::new();
    (if net { &NET } else { &FS }).get_or_init(|| probe(net))
}

#[cfg(target_os = "linux")]
fn probe(net: bool) -> Result<(), Option<String>> {
    use std::os::fd::AsRawFd;
    use std::os::unix::process::CommandExt;

    // One the user put where they could replace it, and nothing else, is said: they may have
    // installed it there to have one.
    let bwrap = program().map_err(|passed| {
        passed.map(|one| {
            format!(
                "{} is ignored: it does not pass the ownership and write-access checks",
                one.display()
            )
        })
    })?;
    let Ok(relay) = crate::transport::ship::myself() else {
        return Err(None);
    };
    let (heard, report) = report_pipe().map_err(|_| None)?;
    let told = report.as_raw_fd();
    let mut line = launcher(&bwrap);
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
            &Handed {
                report: told,
                ..Handed::default()
            },
            None,
            &[bwrap.clone().into_os_string(), "--version".into()],
        ))
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null());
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
    let ran = ended(&mut line);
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

/// Runs a probe of bubblewrap to its end in a process group of its own. What bubblewrap left
/// in its group ends with it -- one that dies putting a fence up can leave the namespace it was
/// making behind, blocked for good -- before it is collected, while the group's number is
/// still its own.
#[cfg(target_os = "linux")]
fn ended(line: &mut std::process::Command) -> io::Result<std::process::ExitStatus> {
    use std::os::unix::process::CommandExt;

    use nix::errno::Errno;
    use nix::sys::signal::{Signal, killpg};
    use nix::sys::wait::{Id, WaitPidFlag, waitid};

    line.process_group(0);
    let mut child = {
        let _forking = crate::fence::seat::forking();
        line.spawn()?
    };
    let pid = nix::unistd::Pid::from_raw(child.id() as libc::pid_t);
    let ended = WaitPidFlag::WEXITED | WaitPidFlag::WNOWAIT;
    while waitid(Id::Pid(pid), ended) == Err(Errno::EINTR) {}
    let _ = killpg(pid, Signal::SIGKILL);
    child.wait()
}

/// The relay, as bubblewrap is told to start it: `relay` saying why it starts nothing on
/// `report`, carrying loopback where the network is cut -- out through `through`, and in over
/// `inward`, its end of the [`relay::channel`] -- saying on `ready` that the fence is up, and
/// starting `argv`, with the environment and in the directory the pipe `seat` hands it
/// ([`crate::fence::seat::hand`]) where there is one, and with `input` as its standard input:
/// each of what the relay is `handed`.
///
/// [`relay::channel`]: crate::fence::relay::channel
#[cfg(target_os = "linux")]
fn relay_line(
    relay: &Path,
    handed: &Handed,
    through: Option<&str>,
    argv: &[OsString],
) -> Vec<OsString> {
    let mut said: Vec<OsString> = vec![
        relay.into(),
        "internal".into(),
        "fence".into(),
        "--report".into(),
        handed.report.to_string().into(),
    ];
    for (option, fd) in [
        ("--inward", handed.inward),
        ("--ready", handed.ready),
        ("--seat", handed.seat),
        ("--input", handed.input),
    ] {
        if let Some(fd) = fd {
            said.extend([option.into(), fd.to_string().into()]);
        }
    }
    said.push("--relay".into());
    said.extend(through.map(OsString::from));
    said.push("--".into());
    said.extend(argv.iter().cloned());
    said
}

/// Whether the relay said on `up`, with its one byte, that the fence is up: waited for until it
/// does, every writer of `up` is gone, or `bwrap` has ended -- not reaped, which is left to
/// whoever waits for it -- since a bubblewrap that dies putting a fence up can leave the
/// namespace it was making behind, holding the other end for good.
#[cfg(target_os = "linux")]
fn up_said(up: &std::os::fd::OwnedFd, bwrap: libc::pid_t) -> bool {
    use std::os::fd::AsFd as _;

    use nix::errno::Errno;
    use nix::poll::{PollFd, PollFlags, PollTimeout, poll};
    use nix::sys::wait::{Id, WaitPidFlag, WaitStatus, waitid};

    let ended = || {
        let flags = WaitPidFlag::WEXITED | WaitPidFlag::WNOHANG | WaitPidFlag::WNOWAIT;
        !matches!(
            waitid(Id::Pid(nix::unistd::Pid::from_raw(bwrap)), flags),
            Ok(WaitStatus::StillAlive) | Err(Errno::EINTR)
        )
    };
    loop {
        let mut said = [0u8; 1];
        match nix::unistd::read(up, &mut said) {
            Ok(got) => return got == 1,
            Err(Errno::EAGAIN | Errno::EINTR) => {}
            Err(_) => return false,
        }
        if ended() {
            // Ended, perhaps once it said so: whatever it said is there to read.
            return nix::unistd::read(up, &mut said) == Ok(1);
        }
        let mut watched = [PollFd::new(up.as_fd(), PollFlags::POLLIN)];
        let _ = poll(&mut watched, PollTimeout::from(50u16));
    }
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

/// The version `bwrap --version` says (`bubblewrap 0.4.0`), as its major and minor numbers;
/// `None` where it says nothing read so.
#[cfg(any(target_os = "linux", test))]
fn version(bwrap: &Path) -> Option<(u32, u32)> {
    let asked = {
        let _forking = crate::fence::seat::forking();
        launcher(bwrap)
            .arg("--version")
            .stdin(std::process::Stdio::null())
            .stdout(std::process::Stdio::piped())
            .stderr(std::process::Stdio::null())
            .spawn()
            .ok()?
    };
    let said = asked
        .wait_with_output()
        .ok()
        .filter(|said| said.status.success())?;
    let said = String::from_utf8(said.stdout).ok()?;
    let mut numbers = said.trim().strip_prefix("bubblewrap ")?.split('.');
    Some((numbers.next()?.parse().ok()?, numbers.next()?.parse().ok()?))
}

/// Refuse `line` where `bwrap` is older than 0.5 and `line` mounts over a node it cannot
/// ([`over_a_node`]). One whose version cannot be read is let try.
#[cfg(any(target_os = "linux", test))]
fn too_old(line: &[OsString], bwrap: &Path) -> Result<(), String> {
    let Some(at) = over_a_node(line) else {
        return Ok(());
    };
    match version(bwrap) {
        Some((major, minor)) if (major, minor) < OVER_NODES => Err(format!(
            "{} is bubblewrap {major}.{minor}, which cannot mount over {at}: this fence needs \
             bubblewrap {}.{} or later",
            bwrap.display(),
            OVER_NODES.0,
            OVER_NODES.1
        )),
        _ => Ok(()),
    }
}

/// Check exactly the pins used at launch, without keeping the descriptors. The scratch, made
/// as the fence is put up, holds no store.
pub fn carves(fence: &Fence) -> io::Result<()> {
    let checked = Fence {
        tmp: String::new(),
        ..fence.clone()
    };
    pin(&checked, &mut written(&checked)?)
}

/// What a fence writes, reached as bubblewrap mounts it: each path where it leads, through no
/// link a fenced program could have made, held by a descriptor. Never procfs, whose explicit
/// host PIDs mean nothing inside.
fn written(fence: &Fence) -> io::Result<Vec<(String, Option<std::os::fd::OwnedFd>)>> {
    let writes: Vec<String> = fence
        .write
        .iter()
        .filter(|path| !under(path, PROC))
        .cloned()
        .collect();
    fence.reached(Some(&writes))
}

/// Whether a fenced program can change `path`: a fence writes it as it is named, or as its
/// writes lead (`led`, the fence with each write where it led), which is where bubblewrap
/// mounts them.
fn changes(fence: &Fence, led: &Fence, path: &str) -> bool {
    [fence, led]
        .iter()
        .any(|one| one.allows(path, true) || (!one.tmp.is_empty() && under(path, &one.tmp)))
}

/// A mount pins only its own name. Also pin writable parents on both
/// sides of each link so an ancestor cannot be renamed over the mask.
/// `reached` is what the fence writes, as [`written`] reached it.
fn pin(fence: &Fence, reached: &mut Vec<(String, Option<std::os::fd::OwnedFd>)>) -> io::Result<()> {
    let led = Fence {
        write: reached.iter().map(|(at, _)| at.clone()).collect(),
        tmp: String::new(),
        ..fence.clone()
    };
    for cut in fence.deny.iter().chain(&fence.keep) {
        // The new mount itself gets its level in command(). A host PID
        // cannot identify an entry in the private procfs.
        if cut == PROC {
            continue;
        }
        let inside_proc = || {
            io::Error::other(format!(
                "{cut}: bubblewrap cannot carve out a path inside its private /proc"
            ))
        };
        if under(cut, PROC) {
            return Err(inside_proc());
        }
        let real = std::fs::canonicalize(cut).map_err(|why| {
            if why.kind() == io::ErrorKind::NotFound {
                io::Error::new(
                    why.kind(),
                    format!("{cut}: bubblewrap cannot carve out a path that is not there"),
                )
            } else {
                why
            }
        })?;
        if real.starts_with(PROC) {
            return Err(inside_proc());
        }
        let mut points = pinnable(fence, &led, cut)?;
        points.push(real);
        pin_above(fence, &led, &points, reached)?;
    }
    Ok(())
}

/// Pin, as [`pin`] does for a carve-out, what is above each of `masters`, the directories of ssh
/// masters, which are masked too: moved aside, one could be replaced with a program's own. No
/// link is pinned, and one on the way to them refuses no fence, as it does for a store.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
fn pin_masters(
    fence: &Fence,
    masters: &[PathBuf],
    reached: &mut Vec<(String, Option<std::os::fd::OwnedFd>)>,
) -> io::Result<()> {
    let led = Fence {
        write: reached.iter().map(|(at, _)| at.clone()).collect(),
        tmp: String::new(),
        ..fence.clone()
    };
    for one in masters {
        let one = one.to_string_lossy();
        let points: Vec<PathBuf> = (links(&one).into_iter())
            .chain(real(&one))
            .map(PathBuf::from)
            .collect();
        pin_above(fence, &led, &points, reached)?;
    }
    Ok(())
}

/// Pin each directory above `points`, whose names lead through no link, that a fenced program can
/// change ([`changes`]) and that is in `reached` not yet.
fn pin_above(
    fence: &Fence,
    led: &Fence,
    points: &[PathBuf],
    reached: &mut Vec<(String, Option<std::os::fd::OwnedFd>)>,
) -> io::Result<()> {
    for parent in points.iter().flat_map(|point| point.ancestors().skip(1)) {
        let path = parent
            .to_str()
            .ok_or_else(|| io::Error::other("a mount path is not UTF-8"))?;
        if !changes(fence, led, path) || reached.iter().any(|(at, _)| at == path) {
            continue;
        }
        let (fd, at) = fence.reach(path, false)?;
        if cfg!(target_os = "linux") && fd.is_none() {
            return Err(io::Error::other(format!(
                "{path}: cannot pin a carve-out's parent"
            )));
        }
        reached.push((at, fd));
    }
    Ok(())
}

/// Reserve an absent store as a mount point. Never skip a failed reservation
/// if the fenced program could create the missing entry. `led` is the fence
/// with every path where it leads.
pub(super) fn reserve(
    fence: &Fence,
    led: &Fence,
    path: &str,
    legacy: bool,
) -> io::Result<Option<String>> {
    // A system link may lead to the user's real home. Check the links
    // before creating the resolved directory.
    pinnable(fence, led, path)?;
    made(fence, led, path, legacy)
}

/// Make an absent store where it leads ([`super::seatbelt::realpath`]), with every directory
/// missing on its way, mode 0700: where it was made, or `None` where it cannot be made and no
/// fenced program could make it either, where a legacy store is skipped. A link on its way is
/// trusted because every fence holds it: bubblewrap refuses one the user could replace, and
/// Seatbelt holds each at its name ([`crate::fence::ways`]). It is reached as a write of the
/// fence is, but not judged against the carve-outs, among which it is about to be one.
pub(super) fn made(
    fence: &Fence,
    led: &Fence,
    path: &str,
    legacy: bool,
) -> io::Result<Option<String>> {
    use crate::fence::policy::{errno_of, spelled};

    let target = super::seatbelt::realpath(path);
    if legacy && !replaceable(fence, led, Path::new(&target))? {
        return Ok(None);
    }
    let bare = Fence {
        keep: Vec::new(),
        deny: Vec::new(),
        ..fence.clone()
    };
    match bare.reach(&target, true) {
        Ok((_, at)) => Ok(Some(at)),
        Err(why) => {
            if matches!(
                errno_of(&why),
                Some(libc::EACCES | libc::EPERM | libc::EROFS)
            ) && !replaceable(fence, led, Path::new(&target))?
            {
                return Ok(None);
            }
            Err(io::Error::new(
                why.kind(),
                format!("{path}: cannot reserve a private store: {}", spelled(&why)),
            ))
        }
    }
}

/// Can the fenced user change the directory entry, including by first changing
/// the directory's mode? For a missing tree, check the parent of the first
/// component the user would have to create. Judged as [`changes`] judges it.
pub(super) fn replaceable(fence: &Fence, led: &Fence, path: &Path) -> io::Result<bool> {
    replaceable_by(&|at| changes(fence, led, at), path)
}

/// [`replaceable`], of a fence whose program can change what `changes` says.
pub(super) fn replaceable_by(changes: &dyn Fn(&str) -> bool, path: &Path) -> io::Result<bool> {
    use nix::errno::Errno;
    use nix::unistd::{AccessFlags, access, getuid};
    use std::os::unix::fs::MetadataExt;

    for parent in path.ancestors().skip(1) {
        let metadata = match parent.metadata() {
            Ok(metadata) => metadata,
            Err(why) if why.kind() == io::ErrorKind::NotFound => continue,
            Err(why) => return Err(why),
        };
        let at = parent
            .to_str()
            .ok_or_else(|| io::Error::other("a mount path is not UTF-8"))?;
        if !changes(at) {
            return Ok(false);
        }
        if metadata.uid() == getuid().as_raw() {
            return Ok(true);
        }
        return match access(parent, AccessFlags::W_OK | AccessFlags::X_OK) {
            Ok(()) => Ok(true),
            Err(Errno::EACCES | Errno::EPERM | Errno::EROFS) => Ok(false),
            Err(why) => Err(why.into()),
        };
    }
    Ok(false)
}

/// Reject a link that could be replaced under the containing grant.
fn pinnable(fence: &Fence, led: &Fence, path: &str) -> io::Result<Vec<PathBuf>> {
    let links: Vec<_> = links(path).into_iter().map(PathBuf::from).collect();
    for link in &links {
        if replaceable(fence, led, link)? {
            return Err(io::Error::other(format!(
                "{}: bubblewrap cannot pin a link in a directory the user owns or can write",
                link.display()
            )));
        }
    }
    Ok(links)
}

fn depth(path: &str) -> usize {
    path.split('/').filter(|one| !one.is_empty()).count()
}

fn device(path: &str) -> bool {
    path == "/dev" || path.starts_with("/dev/")
}

/// Whether the fence mounts this machine's `/dev` with the devices in it ([`machine_dev`]): a
/// written root, or `/dev` granted itself, which is bound with its devices whether it is read or
/// written.
fn machines_dev(fence: &Fence, reached: &[(String, Option<RawFd>)]) -> bool {
    let written = reached
        .iter()
        .filter(|(_, fd)| fd.is_some())
        .map(|(at, _)| at.as_str());
    machine_dev(written, &fence.read)
}

/// Whether the fence's `/dev` is one of its own ([`OWN_DEV`]): where it writes a
/// pseudo-terminal device, [`PTS`] or [`PTMX`], and mounts no `/dev` of this machine's
/// ([`machines_dev`]).
fn own_dev(fence: &Fence, reached: &[(String, Option<RawFd>)]) -> bool {
    reached
        .iter()
        .any(|(at, fd)| fd.is_some() && (at == PTS || at == PTMX))
        && !machines_dev(fence, reached)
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

/// Where a path a fence reads or carves out is mounted: at itself, where it leads to itself.
/// A name that is a link mounts nothing -- the protection names where it led as well
/// ([`Fence::prepared`]), so a link changed since leads nowhere mounted -- and neither does a
/// path not there. Leave procfs to the private mount: never resolve an explicit /proc/self or
/// /proc/<pid> against the wrapper's processes.
fn host_path(path: &str) -> Option<String> {
    if under(path, PROC) {
        return None;
    }
    real(path).filter(|at| at == path)
}

/// Every name on the way to a path, the path included, that is a symbolic link, each where it
/// is ([`super::ways`]): beneath the directory the names before it lead to, links followed. A
/// link's target is walked name by name, as the kernel walks it, so a link that it leads through
/// is on the way too: a venv's `bin/python` leads to the Python uv installed through the link uv
/// keeps for its minor version. `/bin/sh` is at `/usr/bin/sh` where `/bin` is a link to
/// `usr/bin`, and a `/usr` mounted from this machine holds it already.
pub(crate) fn links(path: &str) -> Vec<String> {
    super::ways::walk(path)
        .into_iter()
        .filter(|step| step.link)
        .map(|step| step.at)
        .collect()
}

/// This machine's mounts that no grant of a fence holds again, each masked where one would
/// ([`command`]): other procfs mounts, including bind mounts of procfs subtrees, and, with
/// `devpts`, every devpts mount, the pseudo-terminals the fence may open being its own
/// ([`crate::fence::policy::mount_points`]).
#[cfg(any(target_os = "linux", test))]
fn other_mounts(mountinfo: &str, devpts: bool) -> io::Result<Vec<String>> {
    use crate::fence::policy::mount_points;
    let mut mounts = mount_points(mountinfo, "proc")?;
    if devpts {
        mounts.extend(mount_points(mountinfo, "devpts")?);
    }
    mounts.retain(|path| !under(path, PROC));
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
/// Every mount is made at a path that leads to itself ([`host_path`]): `bwrap` makes its
/// mounts before the root it builds is the program's, so a link at a mount's destination --
/// one `/etc/localtime` is -- would be followed into a root that has nothing in it.
///
/// `others` are this machine's mounts that no grant holds again ([`other_mounts`]), each masked
/// where a grant would hold it. `masters`, the directories of this user's ssh masters, are each
/// an empty read-only mount, made after every other, so that no grant beneath one opens it
/// again.
pub fn command(
    fence: &Fence,
    reached: &[(String, Option<RawFd>)],
    info: RawFd,
    inner: &[OsString],
    bwrap: &Path,
    others: &[String],
    masters: &[std::path::PathBuf],
) -> Vec<OsString> {
    // Each mount as the depth it is at, whether it is a grant -- which at one depth is mounted
    // after a carve-out, being the wider -- and what says it.
    let mut mounts: Vec<(usize, u8, Vec<String>)> = Vec::new();
    // What is said once they are all made, each on its own.
    let mut late: Vec<Vec<String>> = Vec::new();
    // The pseudo-terminals in a `/dev` of the fence's own stand in for this machine's: nothing
    // is mounted from this machine at or beneath them.
    let own = own_dev(fence, reached);
    let terminal = |at: &str| own && (under(at, PTS) || at == PTMX);
    // The devices that `/dev` binds from this machine itself: a grant of one mounts nothing over
    // them, which a bubblewrap before 0.5 would open to write first -- `/dev/tty` refusing a
    // process that holds no terminal.
    let its_own = |at: &str| {
        own && OWN_DEV_DEVICES
            .iter()
            .any(|one| at.strip_prefix(DEV).and_then(|rest| rest.strip_prefix('/')) == Some(*one))
    };
    // Replace /proc after any recursive bind of /. A path-by-path fence may
    // grant less than the usual devices.
    mounts.push((depth(PROC), 0, PROCFS.map(String::from).into()));
    match fence.level(PROC) {
        NONE => {
            mounts.push((depth(PROC), 0, vec!["--tmpfs".into(), PROC.into()]));
            late.push(vec!["--remount-ro".into(), PROC.into()]);
        }
        READ => late.push(vec!["--remount-ro".into(), PROC.into()]),
        _ => {}
    }
    for path in &fence.read {
        if let Some(at) = host_path(path).filter(|at| !terminal(at) && !its_own(at)) {
            let flag = if device(&at) {
                "--dev-bind"
            } else {
                "--ro-bind"
            };
            mounts.push((depth(&at), 1, vec![flag.into(), at.clone(), at]));
        }
    }
    // Each write bound where it was reached, from what reached it -- but for the devices that
    // `/dev` binds itself, whose binds are kept only for what is linked to them (below).
    let mut bound: Vec<Vec<String>> = Vec::new();
    for (at, fd) in reached {
        if let Some(fd) = fd
            && !under(at, PROC)
            && !terminal(at)
        {
            // A written root holds `/dev`, and `--bind` would leave no device in it to open.
            let flag = if at == "/" || device(at) {
                "--dev-bind"
            } else {
                "--bind"
            };
            bound.push(vec![flag.into(), format!("/proc/self/fd/{fd}"), at.clone()]);
        }
    }
    mounts.extend(
        bound
            .iter()
            .filter(|said| !its_own(&said[2]))
            .map(|said| (depth(&said[2]), 1, said.clone())),
    );
    // A device the fence writes through a link in a `/dev` of its own -- `/dev/shm` leading to
    // `/run/shm`, say -- or its scratch named through one, which its program is handed as it is
    // named, with the bind of where it leads: `--dev` may have made the name already, where no
    // link can be made, so none is made on the way to it. Whether it is bound at its name too is
    // decided once every other mount is known (below).
    let linked: Vec<(&String, &Vec<String>)> = fence
        .write
        .iter()
        .chain((!fence.tmp.is_empty()).then_some(&fence.tmp))
        .filter(|name| own && beneath(name, DEV) && !terminal(name))
        .filter_map(|name| {
            let led =
                real(name).filter(|led| led != name && !under(led, PROC) && !terminal(led))?;
            bound
                .iter()
                .find(|said| said[2] == led)
                .map(|said| (name, said))
        })
        .collect();
    // A carve-out holds to reading what the grants give, and gives nothing itself: where what
    // is mounted as granted -- each read where it leads to itself, each write where it was
    // reached -- gives no access to it, nothing is mounted for it.
    let mounted = Fence {
        read: fence
            .read
            .iter()
            .filter_map(|path| host_path(path))
            .collect(),
        write: reached
            .iter()
            .filter(|(_, fd)| fd.is_some())
            .map(|(at, _)| at.clone())
            .collect(),
        keep: fence.keep.clone(),
        deny: fence.deny.clone(),
        ..Fence::default()
    };
    // A device that `/dev` binds itself, which the fence also grants by that very name: the grant,
    // which at one depth permits more, is that bind, and no carve-out is mounted over it.
    let granted = |at: &str| {
        its_own(at)
            && mounted
                .read
                .iter()
                .chain(&mounted.write)
                .any(|one| one == at)
    };
    for path in fence.keep.iter().filter(|path| mounted.level(path) != NONE) {
        if let Some(at) = host_path(path).filter(|at| !terminal(at) && !granted(at)) {
            mounts.push((depth(&at), 0, vec!["--ro-bind".into(), at.clone(), at]));
        }
    }
    for path in &fence.deny {
        if let Some(at) = host_path(path).filter(|at| !terminal(at) && !granted(at)) {
            if Path::new(&at).is_dir() {
                mounts.push((depth(&at), 0, vec!["--tmpfs".into(), at.clone()]));
                late.push(vec!["--remount-ro".into(), at]);
            } else {
                mounts.push((
                    depth(&at),
                    0,
                    vec!["--ro-bind".into(), "/dev/null".into(), at],
                ));
            }
        }
    }
    if own {
        // After a carve-out of `/dev`, which it stands in for, holding nothing of this
        // machine's but what is bound into it.
        mounts.push((depth(DEV), 0, OWN_DEV.map(String::from).into()));
    }
    // What is mounted from this machine, and so holds every link beneath it as it is here: not
    // an empty directory of the fence's own, nor a `/dev` of its own.
    let held: Vec<String> = mounts
        .iter()
        .filter(|(_, _, said)| said[0] != "--tmpfs" && said[0] != "--dev")
        .filter_map(|(_, _, said)| said.last().cloned())
        .collect();
    let named = fence
        .read
        .iter()
        .chain(&fence.write)
        .chain((!fence.tmp.is_empty()).then_some(&fence.tmp));
    // What is made already, where no link can be made again: in a `/dev` of the fence's own,
    // every name `--dev` makes there -- its terminals among them -- whatever is bound over it.
    let mut made: Vec<String> = OWN_DEV_DEVICES
        .iter()
        .chain(&OWN_DEV_OTHERS)
        .filter(|_| own)
        .map(|one| format!("{DEV}/{one}"))
        .collect();
    for link in named
        .filter(|name| !under(name, PROC))
        .flat_map(|name| links(name))
    {
        // Nor on the way to a device written through a link.
        if made.contains(&link)
            || linked.iter().any(|(name, _)| under(name, &link))
            || held.iter().any(|one| beneath(&link, one))
        {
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
    for at in others {
        let exposed = mounts.iter().rev().find_map(|(_, _, args)| {
            let root = args.last()?;
            match args[0].as_str() {
                "--tmpfs" | "--dev" => under(at, root).then_some(false),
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
            late.push(vec!["--tmpfs".into(), at.clone()]);
            late.push(vec!["--remount-ro".into(), at.clone()]);
        } else {
            late.push(vec!["--ro-bind".into(), "/dev/null".into(), at.clone()]);
        }
    }
    if own {
        // Read-only once everything beneath it is mounted, as the root is.
        late.push(vec!["--remount-ro".into(), DEV.into()]);
    }
    if !held.iter().any(|one| one == "/") {
        // The root bubblewrap makes is an empty one of its own: nothing is there but what is
        // mounted, and read-only once it all is, so nothing can be made there either.
        late.push(vec!["--remount-ro".into(), "/".into()]);
    }
    // Each where it leads, as every mount is made: a link on the way to one, which a fence's
    // own paths have had taken out already, is no reason to leave it unmasked.
    let masked: Vec<String> = masters
        .iter()
        .filter_map(|one| real(&one.to_string_lossy()))
        .filter_map(|at| host_path(&at))
        .collect();
    // A name reached through a link is bound at its name, as where it leads is bound, only
    // where nothing else this line mounts or masks lies at or beneath where it leads, and where
    // it leads lies within none of `others` and none of the ssh masters' directories, each
    // masked above it: each of those is made where it leads alone. (No link is made there,
    // beneath a mount from this machine.) Otherwise the name is left as the fence's own `/dev`
    // has it.
    for (name, at) in &linked {
        let alone = mounts
            .iter()
            .map(|(_, _, said)| said)
            .chain(&late)
            .filter(|said| said != at)
            .filter_map(|said| said.last())
            .chain(&masked)
            .all(|one| !under(one, &at[2]))
            && !others.iter().chain(&masked).any(|one| under(&at[2], one));
        if alone {
            mounts.push((
                depth(name),
                1,
                vec![at[0].clone(), at[1].clone(), (*name).clone()],
            ));
        }
    }
    mounts.sort_by_key(|(depth, grant, _)| (*depth, *grant));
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
    for at in &masked {
        said.extend(["--tmpfs".into(), OsString::from(at)]);
    }
    said.extend(late.into_iter().flatten().map(OsString::from));
    for at in masked {
        said.extend(["--remount-ro".into(), OsString::from(at)]);
    }
    said.push("--".into());
    said.extend(inner.iter().cloned());
    said
}

/// The mounts a command line says, in order, each as its flag and what it names, up to the
/// `--` that ends its options.
#[cfg(any(target_os = "linux", test))]
fn mounts(said: &[OsString]) -> Vec<Vec<String>> {
    let said: Vec<String> = said
        .iter()
        .map(|one| one.to_string_lossy().into_owned())
        .collect();
    let mut held = Vec::new();
    let mut at = 0;
    while at < said.len() && said[at] != "--" {
        let width = match said[at].as_str() {
            "--ro-bind" | "--bind" | "--dev-bind" | "--symlink" => 3,
            "--tmpfs" | "--remount-ro" | "--proc" | "--dev" => 2,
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

/// The first path a command line mounts a file over that already holds a socket, a FIFO, or a
/// device where devices are off: what `bwrap` before 0.5 cannot mount over. A device where
/// they are on it opens to write, which most allow and a terminal the program does not hold
/// refuses; that is left to it.
#[cfg(any(target_os = "linux", test))]
fn over_a_node(said: &[OsString]) -> Option<String> {
    use std::os::unix::fs::FileTypeExt;

    let held = mounts(said);
    held.iter().enumerate().find_map(|(at, one)| {
        let to = one.last().filter(|_| BINDS.contains(&one[0].as_str()))?;
        // What is at `to` is what the last mount at or above it put there: what it mounted, if
        // at `to`; this machine's own, beneath a bind; nothing, beneath a tmpfs or a procfs; and
        // bubblewrap's own devices, devices on, beneath a `/dev` of the fence's own.
        let above = held[..at].iter().rev().find(|before| {
            let flag = before[0].as_str();
            (BINDS.contains(&flag) || FRESH.contains(&flag))
                && before.last().is_some_and(|root| under(to, root))
        })?;
        if !BINDS.contains(&above[0].as_str()) {
            return None;
        }
        let there = if above.last() == Some(to) {
            &above[1]
        } else {
            to
        };
        let kind = std::fs::metadata(there).ok()?.file_type();
        // Devices are off under any bind but `--dev-bind`, and under that one too where they
        // are off on this machine's mount it binds, which it keeps so.
        let device = (kind.is_char_device() || kind.is_block_device())
            && (above[0] != "--dev-bind" || nodev(there));
        (kind.is_socket() || kind.is_fifo() || device).then(|| to.clone())
    })
}

/// Whether the mount `path` is on holds devices off.
#[cfg(any(target_os = "linux", test))]
fn nodev(path: &str) -> bool {
    #[cfg(target_os = "linux")]
    {
        use nix::sys::statvfs::{FsFlags, statvfs};
        statvfs(path).is_ok_and(|held| held.flags().contains(FsFlags::ST_NODEV))
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = path;
        false
    }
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

/// The relay runs inside every bubblewrap fence, even with the network on.
#[cfg(target_os = "linux")]
fn with_relay(fence: &Fence) -> io::Result<(Fence, PathBuf)> {
    let ours = crate::transport::ship::myself()?;
    let held = fence.granting(&[ours.to_string_lossy().into_owned()], &[], &[], &[]);
    Ok((held, ours))
}

/// Can this installation put up these mounts? A plain availability probe
/// can succeed even where mounting a device over a read-only root fails.
/// Run only bubblewrap's own version command, never the user's program, and
/// until it fits: one agent's fence is drawn again on every turn and tool
/// call. That the last few fences fit is kept; one that did not is asked
/// again.
#[cfg(target_os = "linux")]
pub(super) fn fits(fence: &Fence) -> bool {
    use std::collections::HashSet;
    use std::sync::Mutex;
    static FITTED: OnceLock<Mutex<HashSet<String>>> = OnceLock::new();
    let asked = serde_json::to_string(fence).unwrap_or_default();
    let fitted = FITTED.get_or_init(Mutex::default);
    if fitted.lock().is_ok_and(|held| held.contains(&asked)) {
        return true;
    }
    let fits = probed(fence);
    if fits && let Ok(mut held) = fitted.lock() {
        if held.len() >= FITTED_KEPT {
            held.clear();
        }
        held.insert(asked);
    }
    fits
}

/// [`fits`], asked of bubblewrap itself.
#[cfg(target_os = "linux")]
fn probed(fence: &Fence) -> bool {
    use std::process::Stdio;
    let Ok(bwrap) = program() else { return false };
    let Ok((walled, _)) = with_relay(fence) else {
        return false;
    };
    let inner = [bwrap.clone().into_os_string(), "--version".into()];
    // Bubblewrap writes its child information to the discarded stderr.
    let Ok(mut probe) = mounted(&walled, &bwrap, &inner, libc::STDERR_FILENO, &[], None) else {
        return false;
    };
    probe
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    ended(&mut probe).is_ok_and(|status| status.success())
}

/// Hold the files pinned until spawn and pass their descriptors only in
/// the child, with `info` and those `handed` the relay: its report, and its end
/// of the channel in. The probe and the program use the same mount rules.
#[cfg(target_os = "linux")]
fn mounted(
    walled: &Fence,
    bwrap: &Path,
    inner: &[OsString],
    info: RawFd,
    handed: &[RawFd],
    seat: Option<&crate::fence::seat::Seat>,
) -> io::Result<std::process::Command> {
    use std::os::fd::AsRawFd;
    use std::os::unix::process::CommandExt;

    // The directories of Humanize's own ssh masters.
    let masters = if walled.open() {
        Vec::new()
    } else {
        super::private::masters_in(|name| super::seat::var_os(name))
    };
    // Never resolve explicit host PIDs. Check again after resolving
    // aliases and adding the descriptors that pin writable parents.
    let mut reached = written(walled)?;
    pin(walled, &mut reached)?;
    pin_masters(walled, &masters, &mut reached)?;
    reached.retain(|(at, _)| !under(at, PROC));
    let raw: Vec<(String, Option<RawFd>)> = reached
        .iter()
        .map(|(at, fd)| (at.clone(), fd.as_ref().map(AsRawFd::as_raw_fd)))
        .collect();
    // This machine's devpts mounts too, but where the fence keeps this machine's `/dev`.
    let devpts = !machines_dev(walled, &raw);
    let mut others = std::fs::read_to_string("/proc/self/mountinfo")
        .and_then(|info| other_mounts(&info, devpts))
        .map_err(|why| io::Error::other(format!("cannot read /proc/self/mountinfo: {why}")))?;
    if let Some(seat) = seat {
        let machines = super::hidden::machines(seat);
        if !machines.is_empty() {
            let hidden = machines.into_iter().chain(masters.iter().cloned());
            others.extend(super::hidden::elsewhere(hidden)?);
        }
        // As [`other_mounts`] leaves them: an outer one last.
        others.sort_unstable_by(|a, b| b.cmp(a));
        others.dedup();
    }
    let line = command(walled, &raw, info, inner, bwrap, &others, &masters);
    // Refused before anything is started for it, the probe as the program.
    too_old(&line, bwrap).map_err(io::Error::other)?;
    let mut command = launcher(Path::new(&line[0]));
    command.args(&line[1..]);
    // Only the real launch has a seat and a relay to unblock signals.
    // Block group signals in the monitor until the relay can handle them.
    let blocked = if let Some(seat) = seat {
        seat.seat(&mut command)?;
        Some(nix::sys::signal::SigSet::all())
    } else {
        None
    };
    let handed = handed.to_vec();
    // SAFETY: pthread_sigmask and fcntl are async-signal-safe.
    unsafe {
        command.pre_exec(move || {
            if let Some(mask) = &blocked {
                mask.thread_block()?;
            }
            // Only this child may inherit the mount descriptors and what the relay is handed.
            let files = reached
                .iter()
                .filter_map(|(_, fd)| fd.as_ref().map(AsRawFd::as_raw_fd));
            for fd in std::iter::once(info)
                .chain(handed.iter().copied())
                .chain(files)
            {
                if libc::fcntl(fd, libc::F_SETFD, 0) < 0 {
                    return Err(std::io::Error::last_os_error());
                }
            }
            Ok(())
        });
    }
    Ok(command)
}

/// The directory a program started in `cwd` with `env` is started in inside the fence, as
/// bubblewrap names it when started there itself (`get_current_dir_name`): `PWD` -- its last
/// value, the one the program would see -- where that is absolute and leads to the directory
/// `cwd` does, else the directory as the kernel names it. The relay goes there, or else where
/// bubblewrap would go instead ([`crate::fence::relay::main`]).
#[cfg(target_os = "linux")]
fn named(cwd: &Path, env: &[(OsString, OsString)]) -> PathBuf {
    use std::os::unix::fs::MetadataExt;

    let same = |one: &std::fs::Metadata, other: &std::fs::Metadata| {
        (one.dev(), one.ino()) == (other.dev(), other.ino())
    };
    let pwd = env
        .iter()
        .rev()
        .find(|(name, _)| name == "PWD")
        .map(|(_, pwd)| Path::new(pwd))
        .filter(|pwd| pwd.is_absolute());
    if let (Some(pwd), Ok(here)) = (pwd, std::fs::metadata(cwd))
        && std::fs::metadata(pwd).is_ok_and(|there| same(&here, &there))
    {
        return pwd.to_owned();
    }
    std::fs::canonicalize(cwd).unwrap_or_else(|_| cwd.to_owned())
}

/// The standard input of `seat`'s program, to be handed to the relay (`--input`) so that no
/// process of bubblewrap's holds it, and whoever writes to it hears once the program closed it:
/// `None` for a terminal, which is left to be every one's.
#[cfg(target_os = "linux")]
fn input(seat: &crate::fence::seat::Seat) -> io::Result<Option<std::os::fd::OwnedFd>> {
    use std::io::IsTerminal as _;

    let fd = seat.stdio.map_or(libc::STDIN_FILENO, |fds| fds[0]);
    // SAFETY: the descriptor is the seat's, open while the program is started.
    let given = unsafe { std::os::fd::BorrowedFd::borrow_raw(fd) };
    if given.is_terminal() {
        return Ok(None);
    }
    given.try_clone_to_owned().map(Some)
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

    use crate::exit;
    use crate::fence::Backend;
    use crate::fence::policy::spelled;
    use crate::fence::relay;
    use crate::fence::seat::Ended;
    use crate::fence::wrap::{Scratch, Serving, environ, waited_aimed, waited_in};

    let bwrap = program().map_err(|_| "this machine cannot fence a program: it has no bwrap")?;
    // Where the network is cut, the directory the relay carries the proxy across.
    let through = if fence.online {
        None
    } else {
        Some(Scratch::fresh("hmz.")?)
    };
    // Where the program also listens on ports, the channel each connection taken at one is
    // handed in over.
    let (inward, theirs) = (through.is_some() && !fence.listen.is_empty())
        .then(relay::channel)
        .transpose()
        .map_err(|why| spelled(&why))?
        .unzip();
    let (mut walled, ours) = with_relay(walled).map_err(|why| spelled(&why))?;
    if let Some(through) = &through {
        walled = walled.granting(&[], std::slice::from_ref(&through.path), &[], &[]);
    }
    // What the relay says why it starts nothing on, read once bubblewrap has ended; and what it
    // says the fence is up on, once it is set up inside it (`up_said`).
    let (heard, report) = report_pipe().map_err(|errno| spelled(&errno.into()))?;
    let (up, saying_up) = report_pipe().map_err(|errno| spelled(&errno.into()))?;
    // The program's environment and directory, handed to the relay, which starts the program
    // with them: `bwrap` itself is started with neither ([`launcher`]).
    let (seated, seating) = crate::fence::seat::pipe().map_err(|why| spelled(&why))?;
    let input = input(seat).map_err(|why| spelled(&why))?;
    let handed: Vec<RawFd> = [&report, &saying_up, &seated]
        .into_iter()
        .chain(&theirs)
        .chain(&input)
        .map(AsRawFd::as_raw_fd)
        .collect();
    let inner = relay_line(
        &ours,
        &Handed {
            report: report.as_raw_fd(),
            inward: theirs.as_ref().map(AsRawFd::as_raw_fd),
            ready: Some(saying_up.as_raw_fd()),
            seat: Some(seated.as_raw_fd()),
            input: input.as_ref().map(AsRawFd::as_raw_fd),
        },
        through.as_ref().map(|one| one.path.as_str()),
        argv,
    );
    let (info, said) =
        nix::unistd::pipe2(nix::fcntl::OFlag::O_CLOEXEC).map_err(|errno| spelled(&errno.into()))?;
    // Checked before anything is started for it ([`too_old`]): the proxy, its bridges, `bwrap`.
    let mut command = mounted(
        &walled,
        &bwrap,
        &inner,
        said.as_raw_fd(),
        &handed,
        Some(seat),
    )
    .map_err(|why| spelled(&why))?;
    if input.is_some() {
        command.stdin(std::process::Stdio::null());
    }
    let proxy = Serving::start(fence)?;
    let port = proxy.port();
    let env = environ(fence, seat.environ(), &walled.tmp, port);
    let cwd = seat
        .cwd
        .clone()
        .map_or_else(std::env::current_dir, Ok)
        .map_err(|why| spelled(&why))?;
    crate::fence::seat::hand(seating, &env, &named(&cwd, &env)).map_err(|why| spelled(&why))?;
    // A rejected mount must not leave relay listeners behind.
    let bridges = if let (Some(port), Some(through)) = (port, &through) {
        let inward = inward.map(|ours| (fence.listen.as_slice(), ours));
        relay::outside(&through.path, port, inward).map_err(|why| spelled(&why))?
    } else {
        Vec::new()
    };
    let forking = crate::fence::seat::forking();
    let spawned = command.spawn();
    drop(forking);
    drop(said);
    drop(report);
    drop(saying_up);
    drop(seated);
    // The relay's end of the channel is the relay's alone: once it has gone, nothing more is
    // handed in.
    drop(theirs);
    drop(input);
    drop(command);
    let child = match spawned {
        Ok(child) => child,
        Err(why) => {
            relay::stop(bridges);
            return Err(spelled(&why));
        }
    };
    let pid = child.id() as libc::pid_t;
    let init = self::child(info);
    // Its fence is up once the relay says so from inside it: bubblewrap's mounts made and the
    // relay's own checks passed. Nothing where either failed, the program never run. Heard
    // once what is sent to the program is passed on, as it is while the fence goes up.
    let settle = || seat.settle((init.is_some() && up_said(&up, pid)).then_some(Backend::Bwrap));
    let status = if let Some(mask) = mask {
        // This process ends with the program: what the program said last is passed on first.
        let parting = || relay::part(bridges);
        Ended::Code(waited_aimed(
            pid,
            init.unwrap_or(pid),
            Some(mask),
            settle,
            parting,
        ))
    } else {
        // The monitor leads the turn's process group. Release queued signals only
        // once the relay has joined it and can receive them.
        seat.settling();
        if let (Some(started), Some(relay)) = (&seat.started, init) {
            started.tell_in_group(relay, pid);
        }
        settle();
        let ended = waited_in(seat, pid);
        // This process goes on, and what it still carries with it: a turn's end waits for none.
        relay::stop(bridges);
        ended
    };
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

    /// A path kept to reading is mounted only where the fence's grants give access to it: one
    /// in a directory the fence denies beneath a read of `/`, or one outside every grant, is
    /// not mounted at all.
    #[test]
    fn a_kept_path_is_mounted_only_where_a_grant_reaches_it() {
        let (_dir, root) = tmp();
        let (work, denied) = (format!("{root}/work"), format!("{root}/denied"));
        for one in ["work/kept", "denied/deeper", "elsewhere"] {
            std::fs::create_dir_all(format!("{root}/{one}")).unwrap();
        }
        let bound = |fence: &Fence, at: &str| {
            let said = command(fence, &[], 9, &["cli".into()], Path::new("bwrap"), &[], &[]);
            said.windows(3)
                .any(|one| one[0] == "--ro-bind" && one[1] == at && one[2] == at)
        };
        let denying = Fence {
            read: vec!["/".into()],
            keep: vec![format!("{work}/kept"), format!("{denied}/deeper")],
            deny: vec![denied.clone()],
            ..Fence::default()
        };
        assert!(bound(&denying, &format!("{work}/kept")));
        assert!(!bound(&denying, &format!("{denied}/deeper")));
        let narrow = Fence {
            read: vec![work.clone()],
            keep: vec![format!("{work}/kept"), format!("{root}/elsewhere")],
            ..Fence::default()
        };
        assert!(bound(&narrow, &format!("{work}/kept")));
        assert!(!bound(&narrow, &format!("{root}/elsewhere")));
    }

    /// A path kept to reading beneath a write reached through a link -- the write named one
    /// way, mounted where it was reached -- is mounted, holding it to reading there.
    #[test]
    fn a_kept_path_beneath_a_write_reached_through_a_link_is_mounted() {
        let (_dir, root) = tmp();
        let (work, alias) = (format!("{root}/work"), format!("{root}/alias"));
        std::fs::create_dir_all(format!("{work}/kept")).unwrap();
        std::os::unix::fs::symlink(&work, &alias).unwrap();
        let fence = Fence {
            write: vec![alias.clone()],
            keep: vec![format!("{work}/kept")],
            ..Fence::default()
        };
        let said = command(
            &fence,
            &[(work.clone(), Some(7))],
            9,
            &["cli".into()],
            Path::new("bwrap"),
            &[],
            &[],
        );
        let kept = format!("{work}/kept");
        let kept = kept.as_str();
        assert!(
            said.windows(3)
                .any(|one| one[0] == "--ro-bind" && one[1] == kept && one[2] == kept),
            "{said:?}"
        );
    }

    #[test]
    fn the_shallower_is_mounted_first_and_a_carve_out_before_a_grant() {
        let (_dir, root) = tmp();
        let work = format!("{root}/work");
        let (masters, inner) = (format!("{work}/ssh"), format!("{work}/ssh/inner"));
        std::fs::create_dir_all(format!("{work}/secret")).unwrap();
        std::fs::create_dir_all(format!("{work}/kept")).unwrap();
        std::fs::create_dir_all(&inner).unwrap();
        let fence = Fence {
            read: vec!["/usr".into(), inner.clone()],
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
            &[std::path::PathBuf::from(&masters)],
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
        // The ssh masters are hidden after every grant, so none beneath them opens them again.
        assert!(index(&["--ro-bind", &inner, &inner]) < index(&["--tmpfs", &masters]));
        assert_eq!(
            &held[held.len() - 3..],
            &[
                strings(&["--remount-ro", &format!("{work}/secret")]),
                strings(&["--remount-ro", "/"]),
                strings(&["--remount-ro", &masters]),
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
            &other_mounts(&info, false).unwrap(),
            &[],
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
        // Where the link leads named as well, as the protection names it.
        let fence = Fence {
            read: vec![root.clone(), format!("{root}/link"), format!("{root}/real")],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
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
    fn a_read_named_through_a_link_is_mounted_where_it_led_when_judged() {
        let (_dir, root) = tmp();
        let (link, judged, since) = (
            format!("{root}/link"),
            format!("{root}/judged"),
            format!("{root}/since"),
        );
        std::fs::create_dir(&judged).unwrap();
        std::fs::create_dir(&since).unwrap();
        std::os::unix::fs::symlink(&judged, &link).unwrap();
        // As the protection names it, and then the link changed.
        let fence = Fence {
            read: vec![link.clone(), judged.clone()],
            ..Fence::default()
        };
        std::fs::remove_file(&link).unwrap();
        std::os::unix::fs::symlink(&since, &link).unwrap();

        let held = mounts(&command(
            &fence,
            &[],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
            &[],
        ));

        assert!(held.contains(&strings(&["--ro-bind", &judged, &judged])));
        // The link is made again, leading nowhere mounted.
        assert!(held.contains(&strings(&["--symlink", &since, &link])));
        assert!(
            !held.iter().any(|one| one.last() == Some(&since)),
            "{held:?}"
        );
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
            &[],
        ));

        let made: Vec<_> = held.iter().filter(|one| one[0] == "--symlink").collect();
        assert_eq!(
            made,
            [&strings(&["--symlink", "real", &format!("{root}/link")])]
        );
    }

    #[test]
    fn a_link_that_a_links_target_leads_through_is_made_again() {
        // A uv venv's `bin/python`, in the mounted venv, leads to the Python uv installed
        // through uv's link for the minor version, which nothing mounted holds.
        let (_dir, root) = tmp();
        let (full, minor, venv) = (
            format!("{root}/python/3.13.18"),
            format!("{root}/python/3.13"),
            format!("{root}/venv"),
        );
        std::fs::create_dir_all(format!("{full}/bin")).unwrap();
        std::fs::write(format!("{full}/bin/python3.13"), "").unwrap();
        std::fs::create_dir_all(format!("{venv}/bin")).unwrap();
        std::os::unix::fs::symlink(&full, &minor).unwrap();
        std::os::unix::fs::symlink(
            format!("{minor}/bin/python3.13"),
            format!("{venv}/bin/python"),
        )
        .unwrap();
        let fence = Fence {
            read: vec![venv.clone(), full.clone(), format!("{venv}/bin/python")],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
            &[],
        ));

        let made: Vec<_> = held.iter().filter(|one| one[0] == "--symlink").collect();
        assert_eq!(made, [&strings(&["--symlink", &full, &minor])]);
    }

    #[test]
    fn a_path_through_a_loop_of_links_is_walked_to_an_end() {
        // The kernel gives up on a loop after `LINKS` links, and so does the walk.
        let (_dir, root) = tmp();
        let link = format!("{root}/loop");
        std::os::unix::fs::symlink("loop", &link).unwrap();
        let fence = Fence {
            read: vec![format!("{link}/x")],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
            &[],
        ));

        let made: Vec<_> = held.iter().filter(|one| one[0] == "--symlink").collect();
        assert_eq!(made, [&strings(&["--symlink", "loop", &link])]);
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

    /// In a `/dev` of the fence's own, a device written through a link -- `/dev/shm` leading
    /// to `/run/shm` on some machines -- with nothing else mounted where it leads is bound at
    /// its name as it is bound there, from what reached it, a directory without its devices,
    /// and no link is made in its place; a link read there is made again, that `/dev` holding
    /// none of this machine's. Made in `/dev/shm`, where a test can make a link.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_device_written_through_a_link_is_bound_at_its_name_in_a_dev_of_the_fences_own() {
        let Ok(dev) = tempfile::tempdir_in("/dev/shm") else {
            eprintln!("skipped: no /dev/shm");
            return;
        };
        let dev = dev.path().to_string_lossy().into_owned();
        let (_dir, root) = tmp();
        let (written, led) = (format!("{dev}/shm"), format!("{root}/shm"));
        std::fs::create_dir(&led).unwrap();
        std::os::unix::fs::symlink(&led, &written).unwrap();
        let (read, read_led) = (format!("{dev}/log"), format!("{root}/log"));
        std::fs::write(&read_led, "").unwrap();
        std::os::unix::fs::symlink(&read_led, &read).unwrap();
        // Where the read link leads named as well, as the protection names it.
        let fence = Fence {
            read: vec![read.clone(), read_led.clone()],
            write: vec![PTS.into(), "/dev/null".into(), written.clone()],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[
                (PTS.into(), Some(3)),
                ("/dev/null".into(), Some(4)),
                (led.clone(), Some(5)),
            ],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
            &[],
        ));

        let at = |one: &[&str]| held.iter().position(|mount| *mount == strings(one));
        let own = at(&["--dev", DEV]).expect("a /dev of the fence's own");
        let bound = at(&["--bind", "/proc/self/fd/5", &written]);
        assert!(bound.is_some_and(|bound| bound > own), "{held:?}");
        assert!(
            at(&["--bind", "/proc/self/fd/5", &led]).is_some(),
            "{held:?}"
        );
        assert!(
            !held
                .iter()
                .any(|one| one[0] == "--symlink" && one[2] == written),
            "{held:?}"
        );
        assert!(at(&["--symlink", &read_led, &read]).is_some(), "{held:?}");
    }

    /// Where anything else is mounted beneath where a device written through a link leads --
    /// a carve-out named both ways, as the stores' protection names it, the mask of another
    /// procfs mount, or the mask of an ssh master's directory -- the name is neither bound nor
    /// linked in the fence's own `/dev`, and each of those is mounted where it leads.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_device_written_through_a_link_is_left_unbound_over_what_is_mounted_where_it_leads() {
        let Ok(dev) = tempfile::tempdir_in("/dev/shm") else {
            eprintln!("skipped: no /dev/shm");
            return;
        };
        let dev = dev.path().to_string_lossy().into_owned();
        let (_dir, root) = tmp();
        let (written, led) = (format!("{dev}/shm"), format!("{root}/shm"));
        let (store, procfs, masters) = (
            format!("{led}/hmz-1"),
            format!("{led}/proc"),
            format!("{led}/hmz-ssh-1"),
        );
        for one in [&store, &procfs, &masters] {
            std::fs::create_dir_all(one).unwrap();
        }
        std::os::unix::fs::symlink(&led, &written).unwrap();
        let reached = [(PTS.to_owned(), Some(3)), (led.clone(), Some(5))];
        let with = |deny: &[String], others: &[String], masters: &[std::path::PathBuf]| {
            let fence = Fence {
                write: vec![PTS.into(), written.clone()],
                deny: deny.to_vec(),
                ..Fence::default()
            };
            mounts(&command(
                &fence,
                &reached,
                6,
                &["x".into()],
                Path::new("bwrap"),
                others,
                masters,
            ))
        };

        for (held, mask) in [
            (
                with(&[store.clone(), format!("{written}/hmz-1")], &[], &[]),
                &store,
            ),
            (with(&[], std::slice::from_ref(&procfs), &[]), &procfs),
            (
                with(&[], &[], &[std::path::PathBuf::from(&masters)]),
                &masters,
            ),
        ] {
            assert!(held.contains(&strings(&["--bind", "/proc/self/fd/5", &led])));
            assert!(held.contains(&strings(&["--tmpfs", mask])), "{held:?}");
            assert!(
                !held.iter().any(|one| one.last() == Some(&written)),
                "{held:?}"
            );
        }
    }

    /// Where a device written through a link leads into what is masked above where it leads --
    /// another of this machine's mounts, a second devpts say, or an ssh masters' directory --
    /// the name is neither bound nor linked in the fence's own `/dev`.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_device_written_through_a_link_into_another_masked_mount_is_left_unbound() {
        let Ok(dev) = tempfile::tempdir_in("/dev/shm") else {
            eprintln!("skipped: no /dev/shm");
            return;
        };
        let dev = dev.path().to_string_lossy().into_owned();
        let (_dir, root) = tmp();
        let (second, masters) = (format!("{root}/pts2"), format!("{root}/hmz-ssh-1"));
        let info = format!("30 1 0:40 / {second} rw - devpts devpts rw\n");
        let others = other_mounts(&info, true).unwrap();
        let masked = [std::path::PathBuf::from(&masters)];
        for (above, written, others, masters) in [
            (&second, format!("{dev}/ttyV0"), &others[..], &[][..]),
            (&masters, format!("{dev}/ttyM0"), &[][..], &masked[..]),
        ] {
            let led = format!("{above}/3");
            std::fs::create_dir_all(above).unwrap();
            std::fs::write(&led, "").unwrap();
            std::os::unix::fs::symlink(&led, &written).unwrap();
            let fence = Fence {
                write: vec![PTS.into(), written.clone()],
                ..Fence::default()
            };

            let held = mounts(&command(
                &fence,
                &[(PTS.into(), Some(3)), (led.clone(), Some(5))],
                6,
                &["x".into()],
                Path::new("bwrap"),
                others,
                masters,
            ));

            assert!(held.contains(&strings(&["--tmpfs", above])), "{held:?}");
            assert!(
                !held.iter().any(|one| one.last() == Some(&written)),
                "{held:?}"
            );
        }
    }

    /// The scratch named through a link in a `/dev` of the fence's own -- `TMPDIR` inside a
    /// linked `/dev/shm` -- is bound at its name, as its program is handed it, where the link's
    /// own name is left unbound over a carve-out beneath where it leads.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_scratch_named_through_a_link_is_bound_at_its_name_in_a_dev_of_the_fences_own() {
        let Ok(dev) = tempfile::tempdir_in("/dev/shm") else {
            eprintln!("skipped: no /dev/shm");
            return;
        };
        let dev = dev.path().to_string_lossy().into_owned();
        let (_dir, root) = tmp();
        let (linked, led) = (format!("{dev}/shm"), format!("{root}/shm"));
        let (scratch, scratch_led, store) = (
            format!("{linked}/hmz.1"),
            format!("{led}/hmz.1"),
            format!("{led}/hmz-1"),
        );
        for one in [&scratch_led, &store] {
            std::fs::create_dir_all(one).unwrap();
        }
        std::os::unix::fs::symlink(&led, &linked).unwrap();
        let fence = Fence {
            write: vec![PTS.into(), linked.clone()],
            deny: vec![store.clone(), format!("{linked}/hmz-1")],
            tmp: scratch.clone(),
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[
                (PTS.into(), Some(3)),
                (led.clone(), Some(5)),
                (scratch_led.clone(), Some(6)),
            ],
            7,
            &["x".into()],
            Path::new("bwrap"),
            &[],
            &[],
        ));

        assert!(
            held.contains(&strings(&["--bind", "/proc/self/fd/6", &scratch])),
            "{held:?}"
        );
        assert!(
            held.contains(&strings(&["--bind", "/proc/self/fd/6", &scratch_led])),
            "{held:?}"
        );
        assert!(held.contains(&strings(&["--tmpfs", &store])), "{held:?}");
        assert!(
            !held.iter().any(|one| one.last() == Some(&linked)),
            "{held:?}"
        );
    }

    /// In a `/dev` of the fence's own, a grant of a device `--dev` binds there from this machine
    /// itself mounts nothing over it, read or written, while another device the fence writes is
    /// bound.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_device_a_dev_of_the_fences_own_binds_itself_is_not_bound_over() {
        let fence = Fence {
            read: vec!["/dev/zero".into()],
            write: vec![
                PTS.into(),
                "/dev/null".into(),
                "/dev/tty".into(),
                "/dev/kfd".into(),
            ],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[
                (PTS.into(), Some(3)),
                ("/dev/null".into(), Some(4)),
                ("/dev/tty".into(), Some(5)),
                ("/dev/kfd".into(), Some(6)),
            ],
            7,
            &["x".into()],
            Path::new("bwrap"),
            &[],
            &[],
        ));

        assert!(held.contains(&strings(&["--dev", DEV])), "{held:?}");
        for one in ["/dev/zero", "/dev/null", "/dev/tty"] {
            assert!(
                !held
                    .iter()
                    .any(|mount| mount.last().map(String::as_str) == Some(one)),
                "{held:?}"
            );
        }
        assert!(
            held.contains(&strings(&["--dev-bind", "/proc/self/fd/6", "/dev/kfd"])),
            "{held:?}"
        );
    }

    /// A carve-out of a device a `/dev` of the fence's own binds itself is not mounted where the
    /// fence also grants that very name -- at one depth the grant decides, and `--dev`'s node is
    /// that grant -- and is where nothing grants it. A name written through a link to such a
    /// device is bound at its name, from the device's descriptor. The link is made in `/dev/shm`.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_carve_out_of_a_device_a_dev_of_the_fences_own_binds_gives_way_to_its_grant() {
        let tty = "/dev/tty";
        let with = |write: &[&str], deny: &[&str], reached: &[(String, Option<RawFd>)]| {
            let fence = Fence {
                write: write.iter().map(|one| (*one).to_owned()).collect(),
                deny: deny.iter().map(|one| (*one).to_owned()).collect(),
                ..Fence::default()
            };
            mounts(&command(
                &fence,
                reached,
                9,
                &["x".into()],
                Path::new("bwrap"),
                &[],
                &[],
            ))
        };
        let terminals = (PTS.to_owned(), Some(3));

        let both = with(
            &[PTS, tty],
            &[tty],
            &[terminals.clone(), (tty.into(), Some(4))],
        );
        let carved = with(&[PTS], &[tty], std::slice::from_ref(&terminals));

        assert!(both.contains(&strings(&["--dev", DEV])), "{both:?}");
        assert!(
            !both
                .iter()
                .any(|one| one.last().map(String::as_str) == Some(tty)),
            "{both:?}"
        );
        assert!(
            carved.contains(&strings(&["--ro-bind", "/dev/null", tty])),
            "{carved:?}"
        );
        let Ok(dev) = tempfile::tempdir_in("/dev/shm") else {
            eprintln!("skipped: no /dev/shm");
            return;
        };
        let linked = format!("{}/term", dev.path().display());
        std::os::unix::fs::symlink(tty, &linked).unwrap();
        let held = with(
            &[PTS, tty, &linked],
            &[],
            &[terminals, (tty.into(), Some(4))],
        );
        assert!(
            held.contains(&strings(&["--dev-bind", "/proc/self/fd/4", &linked])),
            "{held:?}"
        );
    }

    /// In a `/dev` of the fence's own, no link is made at a name bubblewrap's `--dev` makes
    /// there, which bubblewrap would refuse to make again: this machine's `/dev/fd`, a link,
    /// named by the fence.
    #[cfg(target_os = "linux")]
    #[test]
    fn no_link_is_made_at_a_name_of_a_dev_of_the_fences_own() {
        let fd = format!("{DEV}/fd");
        assert!(
            Path::new(&fd).is_symlink(),
            "{fd} is a link on this machine"
        );
        let fence = Fence {
            read: vec![fd.clone()],
            write: vec![PTS.into()],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[(PTS.into(), Some(3))],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
            &[],
        ));

        assert!(held.contains(&strings(&["--dev", DEV])), "{held:?}");
        assert!(!held.iter().any(|one| one.last() == Some(&fd)), "{held:?}");
    }

    /// A `devpts` among this machine's mounts, beneath a directory written with its devices in a
    /// `/dev` of the fence's own, is masked as other procfs mounts are; `other_mounts` lists
    /// devpts mounts only where it is asked to.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_devpts_mounted_beneath_a_grant_is_masked() {
        let Ok(dev) = tempfile::tempdir_in("/dev/shm") else {
            eprintln!("skipped: no /dev/shm");
            return;
        };
        let dev = std::fs::canonicalize(dev.path())
            .unwrap()
            .to_string_lossy()
            .into_owned();
        let pts = format!("{dev}/pts");
        std::fs::create_dir(&pts).unwrap();
        let info = format!(
            "20 1 0:21 / {pts} rw - devpts devpts rw\n\
             21 1 0:6 / {PROC} rw - proc proc rw\n"
        );
        let fence = Fence {
            write: vec![PTS.into(), dev.clone()],
            ..Fence::default()
        };

        let held = mounts(&command(
            &fence,
            &[(PTS.into(), Some(3)), (dev.clone(), Some(4))],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &other_mounts(&info, true).unwrap(),
            &[],
        ));

        assert!(held.contains(&strings(&["--dev-bind", "/proc/self/fd/4", &dev])));
        assert!(held.contains(&strings(&["--tmpfs", &pts])), "{held:?}");
        assert!(held.contains(&strings(&["--remount-ro", &pts])), "{held:?}");
        assert_eq!(other_mounts(&info, false).unwrap(), Vec::<String>::new());
    }

    #[test]
    fn a_fence_that_cuts_the_network_gets_a_namespace_of_its_own() {
        let fence = Fence {
            online: false,
            ..Fence::default()
        };

        let said = command(&fence, &[], 6, &["x".into()], Path::new("bwrap"), &[], &[]);

        assert!(said.iter().any(|one| one == "--unshare-net"));
    }

    #[test]
    fn old_bubblewrap_cannot_mount_over_a_fifo_or_a_device_held_with_devices_off() {
        let (_dir, root) = tmp();
        let (fifo, file) = (format!("{root}/fifo"), format!("{root}/file"));
        nix::unistd::mkfifo(fifo.as_str(), nix::sys::stat::Mode::S_IRWXU).unwrap();
        std::fs::write(&file, "").unwrap();
        let null = vec![("/dev/null".to_owned(), Some(5))];
        let over = |read: &[&str], deny: &[&str], reached: &[(String, Option<RawFd>)]| {
            let fence = Fence {
                read: read.iter().map(|one| (*one).to_owned()).collect(),
                write: vec!["/dev/null".into()],
                deny: deny.iter().map(|one| (*one).to_owned()).collect(),
                ..Fence::default()
            };
            over_a_node(&command(
                &fence,
                reached,
                6,
                &["x".into()],
                Path::new("bwrap"),
                &[],
                &[],
            ))
        };

        // A device the fence grants, over the one a `/` it reads holds with devices off.
        assert_eq!(over(&["/"], &[], &null).as_deref(), Some("/dev/null"));
        // Nothing there, in an empty root or an emptied /dev; or devices on, where it opens one,
        // unless this machine's /dev holds them off.
        assert_eq!(over(&[], &[], &null), None);
        assert_eq!(over(&["/"], &["/dev"], &null), None);
        assert_eq!(over(&["/dev"], &[], &null).is_some(), nodev("/dev/null"));
        // A FIFO carved out of a directory it reads, but not a regular file; and a regular file
        // granted again over the device that carves it out.
        let (root, fifo, file) = (root.as_str(), fifo.as_str(), file.as_str());
        assert_eq!(over(&[root], &[fifo], &[]).as_deref(), Some(fifo));
        assert_eq!(over(&[root], &[file], &[]), None);
        assert_eq!(over(&[root, file], &[file], &[]).as_deref(), Some(file));
    }

    #[test]
    fn only_a_bubblewrap_that_says_it_is_older_than_0_5_is_refused_such_a_mount() {
        use std::os::unix::fs::PermissionsExt;

        let (_dir, root) = tmp();
        let line = command(
            &Fence {
                read: vec!["/".into()],
                write: vec!["/dev/null".into()],
                ..Fence::default()
            },
            &[("/dev/null".into(), Some(5))],
            6,
            &["x".into()],
            Path::new("bwrap"),
            &[],
            &[],
        );
        // A `bwrap` saying `said` to `--version`, written by another process: this one, whose
        // other tests fork, never holds it open to write, which would leave it busy to run.
        let saying = |name: &str, said: &str| {
            let at = PathBuf::from(format!("{root}/{name}"));
            let written = std::process::Command::new("/bin/sh")
                .args([
                    "-c",
                    "printf '#!/bin/sh\\necho \"%s\"\\n' \"$2\" > \"$1\"",
                    "sh",
                ])
                .arg(&at)
                .arg(said)
                .status()
                .unwrap();
            assert!(written.success());
            std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o755)).unwrap();
            at
        };
        let old = saying("old", "bubblewrap 0.4.0");

        assert_eq!(
            too_old(&line, &old),
            Err(format!(
                "{} is bubblewrap 0.4, which cannot mount over /dev/null: this fence needs \
                 bubblewrap 0.5 or later",
                old.display()
            ))
        );
        assert_eq!(too_old(&line, &saying("new", "bubblewrap 0.5.0")), Ok(()));
        assert_eq!(too_old(&line, &saying("odd", "bwrap, some build")), Ok(()));
    }

    /// A device bound beneath a `/dev` of the fence's own is over bubblewrap's own devices, with
    /// devices on, not over this machine's under a `/` the fence reads: a GPU's node, say, that a
    /// fence reading `/` writes. A bubblewrap before 0.5 is left to mount it. The same line
    /// without that `/dev` mounts over this machine's node, held with devices off.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_device_bound_beneath_a_dev_of_the_fences_own_is_over_no_node_of_this_machines() {
        let line = |own: bool| -> Vec<OsString> {
            let mut said = vec!["bwrap", "--ro-bind", "/", "/"];
            if own {
                said.extend(OWN_DEV);
            }
            said.extend(["--dev-bind", "/dev/null", "/dev/null", "--", "x"]);
            said.into_iter().map(OsString::from).collect()
        };

        assert_eq!(over_a_node(&line(true)), None);
        assert_eq!(over_a_node(&line(false)).as_deref(), Some("/dev/null"));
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

    #[cfg(target_os = "linux")]
    #[test]
    fn a_link_on_the_way_to_a_store_must_be_safe_from_replacement() {
        use std::os::unix::fs::{PermissionsExt, symlink};

        let (_dir, root) = tmp();
        let parent = Path::new(&root).join("parent");
        std::fs::create_dir_all(format!("{root}/real/store")).unwrap();
        std::fs::create_dir(&parent).unwrap();
        symlink("../real", parent.join("link")).unwrap();
        let mut fence = Fence {
            read: vec![root.clone()],
            deny: vec![format!("{root}/parent/link/store")],
            ..Fence::default()
        };
        carves(&fence).unwrap();
        fence.write.push(root);
        assert!(carves(&fence).is_err());
        // The owner can restore write permission during the turn.
        std::fs::set_permissions(&parent, std::fs::Permissions::from_mode(0o555)).unwrap();
        let checked = carves(&fence);
        std::fs::set_permissions(&parent, std::fs::Permissions::from_mode(0o755)).unwrap();
        assert!(checked.is_err());
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_directory_written_through_a_link_is_pinned_above_a_mask() {
        // Not under a temporary directory, where no fence follows a link to write.
        let dir = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = std::fs::canonicalize(dir.path())
            .unwrap()
            .to_string_lossy()
            .into_owned();
        std::fs::create_dir_all(format!("{root}/parent/.cache/hmz")).unwrap();
        std::os::unix::fs::symlink(format!("{root}/parent"), format!("{root}/scratch")).unwrap();
        let fence = Fence {
            read: vec!["/".into()],
            write: vec![format!("{root}/scratch")],
            deny: vec![format!("{root}/parent/.cache/hmz")],
            ..Fence::default()
        };

        let mut reached = written(&fence).unwrap();
        pin(&fence, &mut reached).unwrap();

        let pinned: Vec<&str> = reached.iter().map(|(at, _)| at.as_str()).collect();
        assert!(
            pinned.contains(&format!("{root}/parent/.cache").as_str()),
            "{pinned:?}"
        );
    }

    #[cfg(target_os = "linux")]
    #[test]
    fn a_written_directory_that_holds_ssh_masters_is_pinned() {
        let (_dir, root) = tmp();
        let path = |name: &str| format!("{root}/{name}");
        std::fs::create_dir_all(path("real/parent/masters")).unwrap();
        std::fs::create_dir(path("links")).unwrap();
        std::os::unix::fs::symlink("../real/parent", path("links/one")).unwrap();
        let masters = |name: &str| [PathBuf::from(path(name)), path("gone").into()];
        let pinned = |name: &str, write: &[&String]| {
            let fence = Fence {
                read: vec!["/".into()],
                write: write.iter().map(|one| (*one).clone()).collect(),
                ..Fence::default()
            };
            let mut reached = written(&fence).unwrap();
            pin_masters(&fence, &masters(name), &mut reached).unwrap();
            let at = reached.into_iter().map(|(at, _)| at);
            at.collect::<std::collections::BTreeSet<String>>()
        };

        let held = ["real", "real/parent"].map(path);
        let own = pinned("real/parent/masters", &[&root]);
        assert_eq!(own, held.iter().cloned().chain([root.clone()]).collect());
        // Named through a link, with what holds the link too.
        let named = pinned("links/one/masters", &[&root]);
        assert_eq!(named, own.into_iter().chain([path("links")]).collect());
        // Nothing for a fence that writes nothing above them.
        assert!(pinned("links/one/masters", &[]).is_empty());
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

    /// A program on the `PATH` or in a fixed place that this user could replace -- in a
    /// directory of theirs, or named through a link of theirs -- is passed over for one further
    /// on in a directory of the system's, by where its links lead; where there is none, it is
    /// what is said. Root takes a fixed place as it is named, in the order it comes. Nothing
    /// found is run.
    #[test]
    fn a_program_this_user_could_replace_is_passed_over() {
        use std::os::unix::fs::{MetadataExt, PermissionsExt};

        let (_dir, root) = tmp();
        let (mine, placed) = (format!("{root}/mine/sh"), format!("{root}/placed/sh"));
        for one in [&mine, &placed] {
            std::fs::create_dir_all(Path::new(one).parent().unwrap()).unwrap();
            std::fs::write(one, "").unwrap();
            std::fs::set_permissions(one, std::fs::Permissions::from_mode(0o755)).unwrap();
        }
        let linked = format!("{root}/linked/sh");
        std::fs::create_dir(format!("{root}/linked")).unwrap();
        std::os::unix::fs::symlink("/bin/sh", &linked).unwrap();
        let path = |dirs: &[&str]| std::env::join_paths(dirs).unwrap();
        let passed = |one: &str| Err(Some(PathBuf::from(one)));
        // The system's own, which only a process that may write it, such as root, passes over.
        let system = std::fs::canonicalize("/bin/sh").unwrap();
        let beyond = if out_of_reach(&system) {
            Ok(system.clone())
        } else {
            passed(&mine)
        };
        let (mine_dir, placed_dir) = (format!("{root}/mine"), format!("{root}/placed"));

        let on_path = path(&[&mine_dir, &format!("{root}/linked"), "/bin"]);
        assert_eq!(found("sh", Some(&on_path), &[], false), beyond);
        let only_linked = path(&[&format!("{root}/linked")]);
        assert_eq!(found("sh", Some(&only_linked), &[], false), passed(&linked));

        let alone = path(&[&mine_dir]);
        let places = [placed.as_str(), "/bin/sh"];
        assert_eq!(found("sh", Some(&alone), &places, false), beyond);
        assert_eq!(found("sh", Some(&alone), &[], false), passed(&mine));
        assert_eq!(
            found("sh", Some(&alone), &places, true),
            Ok(PathBuf::from(&placed))
        );
        let placed_on_path = path(&[&placed_dir]);
        assert_eq!(
            found("sh", Some(&placed_on_path), &["/bin/sh", &placed], true),
            Ok(PathBuf::from(&placed))
        );

        // A directory this user may write but does not own, as the system's /tmp is.
        let me = nix::unistd::getuid().as_raw();
        let shared = std::fs::canonicalize("/tmp").unwrap();
        let theirs = shared.metadata().unwrap().uid() != me;
        if theirs && nix::unistd::access(&shared, nix::unistd::AccessFlags::W_OK).is_ok() {
            assert!(!out_of_reach(&shared));
        }
    }
}
