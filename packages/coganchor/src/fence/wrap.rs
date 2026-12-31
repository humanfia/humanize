//! Running a program inside a fence and waiting for it ([`run_seated`]): what a plain cog holds a
//! turn's program in ([`crate::cog::plain`]), and `coganchor internal fence`, what the anchor
//! holds a command a fenced agent runs on it in. Port of `hmz.coganchor.fence.wrap`. [Unit 4;
//! the macOS branch calls [`crate::fence::seatbelt`]]
//!
//! Exits 126 (`hmz internal fence: <why>`) where the fence cannot be put up, 127 where the
//! program cannot be run, and otherwise with the program's own status.
//!
//! On Linux the program is forked, and the child walls itself in just before `execve`, the
//! only place it can be: where the network is cut, the socket filter and the `bind`/`listen`
//! filter are loaded and the latter's listener handed up to the parent
//! ([`crate::fence::loopback`]); then the Landlock ruleset is applied, with the filter on what
//! Landlock leaves open of other processes. A step that fails is a program that does not run,
//! never one that runs with less of the wall than was asked for.
//! Landlock only allows, so what a fence carves out of a grant is held by granting what is
//! around it instead ([`expanded`]), worked out before the fork; a carve-out that cannot be
//! held so is a program that does not run either. The fence's pseudo-terminals are held the same
//! way ([`walled`]): this machine's `/dev/pts` carved out, and a `devpts` of the fence's own
//! mounted by the child, in a user and mount namespace of its own, just before its ruleset. The
//! parent stays outside: serving the proxy, answering binds, passing signals on, and --
//! where the network is cut -- reaping every orphan as the subreaper of the tree. Where
//! Landlock cannot hold the fence, or `--sandbox` names it, the wall on Linux is bubblewrap
//! instead ([`crate::fence::bubblewrap`]). On a Mac the child is `sandbox-exec` with the
//! fence's Seatbelt profile.
//!
//! The program has a seat ([`Seat`]): this process's own, which it stands for, or a turn's of
//! the shared cog, its streams, environment and directory its own and its pid alone waited for.

use std::ffi::{OsStr, OsString};
use std::os::fd::{AsRawFd as _, FromRawFd as _, RawFd};
use std::os::unix::ffi::{OsStrExt, OsStringExt as _};
use std::path::Path;
use std::sync::Arc;
use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};

use nix::sys::signal::{SigSet, Signal};

use crate::cli::FenceArgs;
use crate::exit;
use crate::fence::policy::{PTMX, PTS, spelled};
use crate::fence::proxy::Proxy;
use crate::fence::seat::{self, Ended, Seat, Started};
use crate::fence::{Backend, Fence, Prepared, Sandbox, Terminals};

/// The variables every common HTTP client reads its proxy from, in both spellings.
pub const PROXIES: [&str; 6] = [
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "ALL_PROXY",
    "https_proxy",
    "http_proxy",
    "all_proxy",
];

/// The variables that say where a build keeps its caches, each with where it keeps them when
/// nothing is said.
pub const CACHES: [(&str, &str); 5] = [
    ("XDG_CACHE_HOME", "~/.cache"),
    ("UV_CACHE_DIR", "~/.cache/uv"),
    ("npm_config_cache", "~/.npm"),
    ("PIP_CACHE_DIR", "~/.cache/pip"),
    ("GOCACHE", "~/.cache/go-build"),
];

/// Runs `coganchor internal fence`.
pub fn main(args: FenceArgs) -> i32 {
    let mut argv = args.command;
    if argv.first().is_some_and(|one| one == "--") {
        argv.remove(0);
    }
    if argv.is_empty() {
        eprintln!(
            "hmz internal fence: error: no program given; try `hmz internal fence \
             --policy=... -- claude`"
        );
        return exit::USAGE;
    }
    if let (Some(through), Some(report)) = (&args.relay, args.report) {
        return crate::fence::relay::main(
            through.as_deref(),
            &crate::fence::relay::Handed {
                report,
                inward: args.inward,
                ready: args.ready,
                seat: args.seat,
                input: args.input,
            },
            &argv,
        );
    }
    // Its own, where the program's are not: of them only the `PATH` is taken for this process's,
    // which the program is looked up on. What the fence keeps out is found by both.
    let given = match args.seat.map(crate::fence::seat::handed).transpose() {
        Ok(given) => given,
        Err(why) => {
            eprintln!("hmz internal fence: cannot take the program's environment: {why}");
            return exit::UNFENCED;
        }
    };
    if let Some((_, path)) = (given.iter().flat_map(|(env, _)| env)).find(|one| one.0 == "PATH") {
        // SAFETY: before this mode starts any thread, as this process's first acts do.
        unsafe { std::env::set_var("PATH", path) };
    }
    let _held = (given.clone())
        .map(|(env, cwd)| seat::hold_beside(Some(env), Some(cwd), seat::Beside::Own));
    let (env, cwd) = given.unzip();
    // A node alone hands both over.
    let worker = env.is_some() && args.callback.is_some();
    let asked = Sandbox::of(args.sandbox.as_deref());
    let policy = args.policy.unwrap_or_default();
    // Where what puts the fence up is said, kept from everything this process starts.
    let started = match args.fenced_fd.map(reporting).transpose() {
        Ok(started) => started,
        Err(why) => {
            eprintln!("hmz internal fence: error: {why}");
            return exit::USAGE;
        }
    };
    // The socket a native turn's relay allocated, refused before anything runs where it is
    // no socket of a turn's directory here.
    let callback = args.callback.map(|said| {
        let turns = crate::transport::road::turns()?;
        crate::transport::road::allocated(Path::new(&said), &turns)
    });
    let callback = match callback.transpose() {
        Ok(callback) => callback,
        Err(why) => {
            eprintln!("hmz internal fence: {why}");
            return exit::UNFENCED;
        }
    };
    // What the fence lets through for the turn's callbacks, as a cog does for a turn of its
    // own: the directory the relay made here, which the machine directory's protection
    // otherwise keeps out, and this program, which the directory's `coganchor` is.
    let reached: Vec<String> = callback
        .iter()
        .filter_map(|allocated| allocated.path().parent())
        .flat_map(|dir| {
            let me = crate::transport::ship::my_path()
                .map(|me| me.to_string_lossy().into_owned())
                .ok();
            std::iter::once(dir.to_string_lossy().into_owned()).chain(me)
        })
        .collect();
    let seat = Seat {
        env,
        cwd,
        callback,
        started,
        worker,
        ..Seat::own()
    };
    // Refused rather than run without it: a program the fence was meant to hold, run
    // unfenced, would be one reaching whatever it liked while the flow believed it held.
    let ran = Fence::loads(&policy)
        .map(|fence| fence.granting(&reached, &[], &[], &[]))
        .and_then(|fence| run_seated(&fence, &argv, asked, &seat).map(Ended::status));
    match ran {
        Ok(status) => status,
        Err(why) => {
            eprintln!("hmz internal fence: {why}");
            exit::UNFENCED
        }
    }
}

/// What says on `fd` what put the fence up ([`Started::reporting`]): the descriptor, made
/// close-on-exec so that no program started here holds it, and owned from here on. Refused for
/// a standard stream, or a descriptor that is not open.
fn reporting(fd: RawFd) -> Result<Arc<Started>, String> {
    // SAFETY: fcntl takes no pointers; on a descriptor that is not open it fails `EBADF`.
    if fd < 3 || unsafe { libc::fcntl(fd, libc::F_SETFD, libc::FD_CLOEXEC) } != 0 {
        return Err(format!("--fenced-fd {fd} is no open descriptor of its own"));
    }
    // SAFETY: an open descriptor this process was handed to say this on alone, owned from
    // here on and closed once said.
    let report = unsafe { std::fs::File::from_raw_fd(fd) };
    Ok(Started::reporting(report))
}

/// The command line that runs `argv` inside `fence`: this binary's own `internal fence`.
pub fn command(fence: &Fence, argv: &[OsString], sandbox: Option<&str>) -> Vec<OsString> {
    let mut line: Vec<OsString> = vec![
        crate::transport::ship::my_path().map_or_else(|_| "coganchor".into(), OsString::from),
        "internal".into(),
        "fence".into(),
        format!("--policy={}", fence.dumps()).into(),
    ];
    if let Some(sandbox) = sandbox {
        line.push(format!("--sandbox={sandbox}").into());
    }
    line.push("--".into());
    line.extend(argv.iter().cloned());
    line
}

/// `~` as `os.path.expanduser` reads it: `$HOME`, else the password database.
pub fn home() -> String {
    home_in(|name| crate::fence::seat::var_os(name))
}

/// [`home`], of the environment `var` reads.
pub(crate) fn home_in(var: impl Fn(&str) -> Option<OsString>) -> String {
    home_of(var("HOME")).to_string_lossy().into_owned()
}

/// [`home`], where `HOME` is what is `set`: the one rule of every part, whichever environment it
/// reads.
pub(crate) fn home_of(set: Option<OsString>) -> OsString {
    rooted(set.or_else(|| {
        let user = nix::unistd::User::from_uid(nix::unistd::getuid());
        Some(user.ok()??.dir.into_os_string())
    }))
}

/// A home as it is set or kept, with no slash at its end. One that is nothing, and none, is `/`.
fn rooted(home: Option<OsString>) -> OsString {
    let mut home = home.unwrap_or_default().into_vec();
    while home.ends_with(b"/") {
        home.pop();
    }
    if home.is_empty() {
        home.push(b'/');
    }
    OsString::from_vec(home)
}

/// Sets a variable, keeping its place where it was already set.
fn set(env: &mut Vec<(OsString, OsString)>, name: &str, value: impl Into<OsString>) {
    let value = value.into();
    match env.iter_mut().find(|(one, _)| one == name) {
        Some(slot) => slot.1 = value,
        None => env.push((name.into(), value)),
    }
}

/// The environment the program is run with inside the fence (`environ`): the scratch as the
/// temporary directory, every cache the fence would not let it write pointed into the
/// scratch, and -- where the network is cut -- the proxy as every client's proxy, with nothing
/// exempted from it.
pub fn environ(
    fence: &Fence,
    given: impl IntoIterator<Item = (OsString, OsString)>,
    tmp: &str,
    port: Option<u16>,
) -> Vec<(OsString, OsString)> {
    let mut held: Vec<(OsString, OsString)> = given.into_iter().collect();
    for name in ["TMPDIR", "TMP", "TEMP"] {
        set(&mut held, name, tmp);
    }
    let of = |name: &str| held.iter().find(|one| one.0 == name);
    let home = of("HOME").map_or_else(home, |(_, home)| home_in(|_| Some(home.clone())));
    for (name, usual) in CACHES {
        let named = held
            .iter()
            .find(|(one, _)| one == name)
            .map(|(_, value)| value.to_string_lossy().into_owned())
            .filter(|value| !value.is_empty());
        let at = named.unwrap_or_else(|| usual.replacen('~', &home, 1));
        if !(at.starts_with('/') && fence.allows(&at, true)) {
            let moved = Path::new(tmp).join("cache").join(name.to_lowercase());
            set(&mut held, name, moved.into_os_string());
        }
    }
    if let Some(port) = port {
        let proxy = format!("http://127.0.0.1:{port}");
        for name in PROXIES {
            set(&mut held, name, proxy.as_str());
        }
        // Emptied rather than removed: a `NO_PROXY` somebody exported would otherwise send
        // the hosts it names around the proxy, into a wall.
        set(&mut held, "NO_PROXY", "");
        set(&mut held, "no_proxy", "");
        set(&mut held, "NODE_USE_ENV_PROXY", "1");
    }
    held
}

/// The read and write grants of one Landlock directory walk.
pub type Expansion = (Vec<String>, Vec<String>);

/// What a Landlock wall grants a fence ([`expanded`]), and its pseudo-terminals: as the fence
/// grants them where it keeps this machine's `/dev`, or where this process is inside a Landlock
/// fence already; otherwise with this machine's `/dev/pts`, and every other place a `devpts`
/// is mounted as this is asked, carved out of every grant -- and `/dev/ptmx` too, where the
/// fence gets no `devpts` of its own ([`Terminals`]).
///
/// # Errors
/// As [`expanded`], and where `/proc/self/mountinfo` cannot be read.
pub fn walled(fence: &Fence) -> std::io::Result<(Expansion, Terminals)> {
    let terminals = terminals(fence);
    let devpts = match terminals {
        Terminals::Machine | Terminals::Outer => Vec::new(),
        Terminals::Own | Terminals::Withheld => devpts_mounts()?,
    };
    Ok((walled_as(fence, terminals, &devpts)?, terminals))
}

/// [`walled`] for pseudo-terminals held as `terminals`, `devpts` the places a `devpts` is
/// mounted on this machine.
fn walled_as(fence: &Fence, terminals: Terminals, devpts: &[String]) -> std::io::Result<Expansion> {
    let mut carved: Vec<&str> = vec![PTS];
    carved.extend(devpts.iter().map(String::as_str));
    match terminals {
        Terminals::Machine | Terminals::Outer => expanded(fence),
        Terminals::Own => expanded(&fence.withholding(&carved)),
        Terminals::Withheld => {
            carved.push(PTMX);
            expanded(&fence.withholding(&carved))
        }
    }
}

/// Every place a `devpts` is mounted on this machine that its user can reach by name, as
/// `/proc/self/mountinfo` lists them: one beneath a directory the user may not go through is no
/// more within a fence's reach than it is within theirs.
fn devpts_mounts() -> std::io::Result<Vec<String>> {
    let mounts = std::fs::read_to_string("/proc/self/mountinfo")
        .and_then(|info| crate::fence::policy::mount_points(&info, "devpts"))
        .map_err(|why| std::io::Error::other(format!("cannot read /proc/self/mountinfo: {why}")))?;
    Ok(mounts
        .into_iter()
        .filter(|at| std::fs::symlink_metadata(at).is_ok())
        .collect())
}

/// What `fence`'s pseudo-terminals are, under Landlock on this machine.
fn terminals(fence: &Fence) -> Terminals {
    if fence.keeps_machine_dev() {
        return Terminals::Machine;
    }
    #[cfg(target_os = "linux")]
    let offered = crate::fence::landlock::offered();
    #[cfg(not(target_os = "linux"))]
    let offered = Terminals::Withheld;
    match offered {
        Terminals::Outer => Terminals::Outer,
        Terminals::Own if fence.write.iter().any(|one| one == PTS) => Terminals::Own,
        _ => Terminals::Withheld,
    }
}

/// What Landlock grants to read, and to write, to hold a fence's carve-outs (`expanded`): the
/// fence's own grants where nothing is carved out of them.
///
/// Landlock only allows: a rule grants a directory and everything beneath it, and nothing a
/// rule beneath it says takes any of that back. So a grant that holds a path carved out
/// narrower than it is not granted itself. Its entries are, one by one -- each as it is, but
/// one on the way to such a path, which is taken apart the same way, down to the path itself,
/// which is granted at its own level or not at all. A path granted beneath a carve-out is
/// granted on its own, being in the fence's grants -- but one granted to read where the fence
/// writes, which the grant above it holds as it holds every other entry.
///
/// What is granted is what is there as this is asked: an entry made later in a directory that
/// was taken apart is in nothing granted, and so out of reach -- the fence failing closed. So
/// is the directory itself, which can be neither listed nor added to, only gone through --
/// but for one that keeps nothing beneath it out of reach, only to reading: that one is read,
/// as everything beneath it already is, and can be listed, and an entry made in it later
/// read, though still nothing added to it. Nor
/// is a symbolic link among the entries granted, a rule on a link being a rule on wherever it
/// leads. For the same reason a path is granted to read only where it leads to itself: the
/// protection names where every other one led as it was judged, and a link changed since leads
/// nowhere granted. What is written is reached from its name, through no link a fenced program
/// could have made ([`Fence::ready`]).
///
/// # Errors
/// Where a directory that has to be taken apart cannot be listed, or a grant holding a
/// carve-out is not a directory: the carve-out cannot be held.
pub fn expanded(fence: &Fence) -> std::io::Result<Expansion> {
    use crate::fence::seatbelt::realpath;

    let (read, write) = taken_apart(fence)?;
    let read = read
        .into_iter()
        .filter(|one| realpath(one) == *one)
        .collect();
    Ok((read, write))
}

/// [`expanded`], each path read as it is named.
fn taken_apart(fence: &Fence) -> std::io::Result<Expansion> {
    use crate::fence::policy::{LEVELS, WRITE, os_said, rank};

    if fence.keep.is_empty() && fence.deny.is_empty() {
        return Ok((fence.read.clone(), fence.write.clone()));
    }
    let mut ranked: Vec<(String, usize)> = Vec::new();
    for one in fence
        .read
        .iter()
        .chain(&fence.write)
        .chain(&fence.keep)
        .chain(&fence.deny)
    {
        let level = rank(fence.level(one)).unwrap_or(0);
        // What is read inside what is written is written, as all around it is: an entry like
        // any other of the grant above it, and no path of its own for a wall to reach.
        if LEVELS[level] == WRITE && !fence.write.contains(one) {
            continue;
        }
        if !ranked.iter().any(|(path, _)| path == one) {
            ranked.push((one.clone(), level));
        }
    }
    let mut read: Vec<String> = Vec::new();
    let mut write: Vec<String> = Vec::new();
    let mut granted = |path: String, level: usize| {
        let into = if LEVELS[level] == WRITE {
            &mut write
        } else {
            &mut read
        };
        if !into.contains(&path) {
            into.push(path);
        }
    };
    fn apart(
        directory: &str,
        level: usize,
        narrower: &[&str],
        ranked: &[(String, usize)],
        granted: &mut dyn FnMut(String, usize),
    ) -> std::io::Result<()> {
        let unlisted = |why: std::io::Error| {
            let errno = why.raw_os_error().unwrap_or(libc::EIO);
            os_said(
                errno,
                &format!(
                    "{}. Landlock must list every directory above a protected path",
                    nix::errno::Errno::from_raw(errno).desc()
                ),
                directory,
            )
        };
        let mut entries: Vec<std::fs::DirEntry> = std::fs::read_dir(directory)
            .map_err(unlisted)?
            .collect::<Result<_, _>>()
            .map_err(unlisted)?;
        // The directory itself at the lowest level carved out beneath it, where that is still
        // reading: nothing beneath it is out of reach, so a listing gives no name away. Where
        // it leads, which is what was just listed: a grant read is kept only where it leads to
        // itself ([`expanded`]).
        let lowest = ranked
            .iter()
            .filter(|(one, _)| narrower.contains(&one.as_str()))
            .map(|(_, below)| *below)
            .min()
            .unwrap_or(0);
        if lowest > 0 {
            granted(crate::fence::seatbelt::realpath(directory), lowest);
        }
        entries.sort_by_key(std::fs::DirEntry::file_name);
        for entry in entries {
            let path = format!(
                "{}/{}",
                directory.trim_end_matches('/'),
                entry.file_name().to_string_lossy()
            );
            if ranked.iter().any(|(one, _)| *one == path)
                || entry.file_type().is_ok_and(|kind| kind.is_symlink())
            {
                continue;
            }
            let beneath: Vec<&str> = narrower
                .iter()
                .copied()
                .filter(|one| strictly(one, &path))
                .collect();
            if beneath.is_empty() {
                granted(path, level);
            } else {
                apart(&path, level, &beneath, ranked, granted)?;
            }
        }
        Ok(())
    }
    for (path, level) in &ranked {
        if *level == 0 {
            continue;
        }
        let narrower: Vec<&str> = ranked
            .iter()
            .filter(|(one, below)| strictly(one, path) && below < level)
            .map(|(one, _)| one.as_str())
            .collect();
        if narrower.is_empty() {
            granted(path.clone(), *level);
        } else if Path::new(path).is_dir() {
            apart(path, *level, &narrower, &ranked, &mut granted)?;
        } else if std::fs::symlink_metadata(path).is_ok() {
            return Err(os_said(
                libc::ENOTDIR,
                "a path carved out beneath it cannot be held, it not being a directory",
                path.clone(),
            ));
        }
    }
    Ok((read, write))
}

/// Whether `path` is strictly beneath `root`.
fn strictly(path: &str, root: &str) -> bool {
    path.starts_with(&format!("{}/", root.trim_end_matches('/')))
}

/// A scratch made for one run, removed when it is dropped.
pub(crate) struct Scratch {
    pub(crate) path: String,
    made: bool,
}

impl Scratch {
    /// A fresh directory `<prefix>XXXXXX` under the temporary directory, `0700`.
    pub(crate) fn fresh(prefix: &str) -> Result<Scratch, String> {
        let template = std::env::temp_dir().join(format!("{prefix}XXXXXX"));
        let mut bytes = template.as_os_str().as_bytes().to_vec();
        bytes.push(0);
        // SAFETY: `bytes` is a NUL-terminated template mkdtemp rewrites in place.
        if unsafe { libc::mkdtemp(bytes.as_mut_ptr().cast()) }.is_null() {
            return Err(spelled(&std::io::Error::last_os_error()));
        }
        bytes.pop();
        Ok(Scratch {
            path: OsStr::from_bytes(&bytes).to_string_lossy().into_owned(),
            made: true,
        })
    }

    /// The fence's own, or a fresh `hmz.XXXXXX` under the temporary directory.
    pub(crate) fn of(fence: &Fence) -> Result<Scratch, String> {
        if !fence.tmp.is_empty() {
            return Ok(Scratch {
                path: fence.tmp.clone(),
                made: false,
            });
        }
        Scratch::fresh("hmz.")
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        if self.made {
            removed(Path::new(&self.path));
        }
    }
}

/// Removes a directory made for one run, with everything in it. What the run started and is
/// ending with it can still make an entry, and a network file system keeps a socket another
/// descriptor holds, renamed aside, until that one is closed: tried again for [`REMOVING`].
pub(crate) fn removed(path: &Path) {
    for _ in 0..REMOVING {
        match std::fs::remove_dir_all(path) {
            Ok(()) => return,
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => return,
            Err(_) => std::thread::sleep(std::time::Duration::from_millis(25)),
        }
    }
}

/// How many times a directory is tried to be removed, 25 milliseconds apart.
const REMOVING: u32 = 20;

/// Select the backend once, before preparing the paths it can hold.
pub(crate) fn required(net: bool, what: &str, asked: Sandbox) -> Result<Backend, String> {
    if let Some(backend) = crate::fence::backend(net, asked) {
        return Ok(backend);
    }
    // What no backend holds, each backend tried lacks something for: the same rule over the
    // same answers decides both.
    #[cfg(target_os = "linux")]
    let needs = crate::fence::lacking(net, asked).expect("what no backend holds lacks something");
    #[cfg(not(target_os = "linux"))]
    let needs = "Seatbelt, which a process already inside a sandbox cannot apply";
    Err(format!(
        "this machine cannot fence a {what}: it needs {needs}"
    ))
}

/// The proxy, where the network is cut, stopped however `put_up` ends (the Python's
/// `finally`).
pub(crate) struct Serving(Option<Proxy>);

impl Serving {
    pub(crate) fn start(fence: &Fence) -> Result<Serving, String> {
        if fence.online {
            return Ok(Serving(None));
        }
        Proxy::start(&fence.hosts)
            .map(|proxy| Serving(Some(proxy)))
            .map_err(|why| spelled(&why))
    }

    pub(crate) fn port(&self) -> Option<u16> {
        self.0.as_ref().map(|proxy| proxy.port)
    }
}

impl Drop for Serving {
    fn drop(&mut self) {
        if let Some(proxy) = self.0.take() {
            proxy.stop();
        }
    }
}

/// Runs a program inside a fence, in `seat`, and waits for it: how it ended, or why the fence
/// could not be put up.
pub fn run_seated(
    fence: &Fence,
    argv: &[OsString],
    asked: Sandbox,
    seat: &Seat,
) -> Result<Ended, String> {
    // An open fence holds nothing, so it needs nothing to put it up: the program as it is.
    if fence.open() {
        seat.open();
        return Ok(as_it_is(argv, seat));
    }
    // Chosen here, and said only once the fence is up (`put_up`): setting it up can still fail.
    let (backend, held, _) = fence.prepared(asked)?;
    let fence = &held;
    let tmp = Scratch::of(fence)?;
    let walled = Fence {
        tmp: tmp.path.clone(),
        ..fence.clone()
    };
    let status = match backend {
        #[cfg(target_os = "linux")]
        Prepared::Landlock(grants, terminals) => {
            put_up(fence, &walled, grants, terminals, argv, seat)
        }
        #[cfg(target_os = "linux")]
        Prepared::Bwrap => {
            // A standalone wrapper must survive until the relay can receive its signals.
            // Block before starting the proxy so that its threads inherit the mask.
            let mask = seat
                .alone()
                .then(|| SigSet::all().thread_swap_mask(nix::sys::signal::SigmaskHow::SIG_BLOCK))
                .transpose()
                .map_err(|why| spelled(&why.into()))?;
            let result = crate::fence::bubblewrap::put_up(fence, &walled, argv, seat, mask);
            if let Some(mask) = mask {
                // Also restore it on setup errors, before we got as far as waiting.
                let _ = mask.thread_set_mask();
            }
            result
        }
        #[cfg(not(target_os = "linux"))]
        Prepared::Seatbelt => put_up(fence, &walled, argv, seat),
        _ => unreachable!("the backend must be available on this machine"),
    };
    drop(tmp);
    status
}

/// The program as it is, in `seat`: started and waited for as a fenced one is, and 127 where
/// it cannot be started, said as a fenced one says it.
fn as_it_is(argv: &[OsString], seat: &Seat) -> Ended {
    let mut line = std::process::Command::new(&argv[0]);
    line.args(&argv[1..]).env_clear().envs(seat.environ());
    let started = seat.seat(&mut line).and_then(|()| {
        let _forking = crate::fence::seat::forking();
        line.spawn()
    });
    // The seat's streams as this process holds them for the program, closed once it has its own.
    drop(line);
    match started {
        Ok(child) => {
            let pid = child.id() as libc::pid_t;
            seat.tell(pid);
            waited_in(seat, pid)
        }
        Err(why) => {
            let said = format!(
                "hmz internal fence: cannot run {}: {}\n",
                argv[0].to_string_lossy(),
                spelled(&why)
            );
            match seat.stdio {
                // SAFETY: writing a buffer we own to a descriptor the seat holds open.
                Some(fds) => unsafe {
                    libc::write(fds[2], said.as_ptr().cast(), said.len());
                },
                None => eprint!("{said}"),
            }
            Ended::Code(exit::NOT_INSTALLED)
        }
    }
}

/// Wait for a turn's child alone, or forward signals and reap orphans in a standalone wrapper.
pub(crate) fn waited_in(seat: &Seat, pid: libc::pid_t) -> Ended {
    if seat.alone() {
        return Ended::Code(waited_aimed(pid, pid, None, || {}, || {}));
    }
    match seat.waited_raw(pid) {
        Ok(status) => Ended::of_raw(status),
        Err(_) => Ended::Code(exit::FAILED),
    }
}

/// The process the signals meant for the program are passed on to.
static PROGRAM: AtomicI32 = AtomicI32::new(0);

/// Whether a stop signal came while the program, or what it runs in, was still there.
static ASKED: AtomicBool = AtomicBool::new(false);

/// Whether a stop signal came once the program had ended.
static STOPPED: AtomicBool = AtomicBool::new(false);

/// Whether this process was told to stop once its program had ended: what is still done for
/// the program then is to end ([`waited_aimed`]).
pub(super) fn stopped() -> bool {
    STOPPED.load(Ordering::SeqCst)
}

/// Whether this process was told to stop before that, which leaves its program time to say its
/// last words, and them the time to be passed on, but none to waste.
pub(super) fn asked() -> bool {
    ASKED.load(Ordering::SeqCst)
}

const STOP_SIGNALS: [Signal; 4] = [
    Signal::SIGINT,
    Signal::SIGTERM,
    Signal::SIGHUP,
    Signal::SIGQUIT,
];

/// The first cancellation waiting behind the signal mask during bubblewrap setup.
pub(super) fn pending_stop() -> Option<Signal> {
    let mut pending = *SigSet::empty().as_ref();
    // SAFETY: sigpending fills a valid sigset_t, initialized by sigemptyset.
    let pending = unsafe {
        if libc::sigpending(&mut pending) != 0 {
            return None;
        }
        SigSet::from_sigset_t_unchecked(pending)
    };
    STOP_SIGNALS
        .into_iter()
        .find(|signal| pending.contains(*signal))
}

extern "C" fn passed(signal: libc::c_int) {
    let pid = PROGRAM.load(Ordering::SeqCst);
    if pid > 0 {
        // SAFETY: kill is async-signal-safe.
        unsafe { libc::kill(pid, signal) };
        ASKED.store(true, Ordering::SeqCst);
    } else {
        STOPPED.store(true, Ordering::SeqCst);
    }
}

/// A terminal interrupt, which the program was sent as this process was.
extern "C" fn shared(_: libc::c_int) {
    ASKED.store(true, Ordering::SeqCst);
}

/// Puts `/dev/null` in the place of this process's standard input where that is a pipe or a
/// socket, which the program it started has its own copy of: whoever writes to it hears that
/// nobody reads it once the program closed it, or ended.
fn let_go_of_input() {
    use std::os::unix::fs::FileTypeExt as _;
    let input = std::mem::ManuallyDrop::new(
        // SAFETY: only looked at, and never closed by this.
        unsafe { std::fs::File::from_raw_fd(libc::STDIN_FILENO) },
    );
    let piped = (input.metadata())
        .is_ok_and(|held| held.file_type().is_fifo() || held.file_type().is_socket());
    if piped && let Ok(null) = std::fs::File::open("/dev/null") {
        // SAFETY: descriptors this process holds.
        unsafe { libc::dup2(null.as_raw_fd(), libc::STDIN_FILENO) };
    }
}

/// Reap orphans while waiting for `pid`, passing signals to `aimed` (the relay's outer
/// PID when waiting for bubblewrap). A terminal interrupt already reaches the group.
/// `meanwhile` runs once signals are passed on, before the wait. `parting` runs once the program
/// has ended, while a stop signal still kills nothing: one that comes then is what [`stopped`]
/// says, and the program's own status is what this process ends with. The standard input is the
/// program's alone from here on ([`let_go_of_input`]).
pub(crate) fn waited_aimed(
    pid: libc::pid_t,
    aimed: libc::pid_t,
    mask: Option<SigSet>,
    meanwhile: impl FnOnce(),
    parting: impl FnOnce(),
) -> i32 {
    use nix::sys::signal::{SaFlags, SigAction, SigHandler, sigaction};
    let_go_of_input();
    ASKED.store(false, Ordering::SeqCst);
    STOPPED.store(false, Ordering::SeqCst);
    PROGRAM.store(aimed, Ordering::SeqCst);
    // An interrupt sent before the relay joined the group reached only the
    // wrapper. Forward it: the handler below does not.
    if aimed != pid && pending_stop() == Some(Signal::SIGINT) {
        passed(libc::SIGINT);
    }
    let mut was = Vec::new();
    for signal in STOP_SIGNALS {
        let handler = if signal == Signal::SIGINT {
            SigHandler::Handler(shared)
        } else {
            SigHandler::Handler(passed)
        };
        let action = SigAction::new(handler, SaFlags::SA_RESTART, SigSet::empty());
        // SAFETY: the handlers only call kill and store a flag, which are async-signal-safe.
        if let Ok(before) = unsafe { sigaction(signal, &action) } {
            was.push((signal, before));
        }
    }
    // PID 1 would discard a pending termination signal before its handler was installed.
    if let Some(mask) = mask {
        let _ = mask.thread_set_mask();
    }
    meanwhile();
    let status = loop {
        let mut status = 0;
        // Any child rather than the program alone: an orphan handed to this subreaper is
        // collected as it exits, rather than left a zombie until the wrapper goes.
        // SAFETY: `status` is a valid out-pointer.
        let done = unsafe { libc::waitpid(-1, &mut status, 0) };
        if done < 0 {
            match std::io::Error::last_os_error().raw_os_error() {
                Some(libc::EINTR) => continue,
                _ => break exit::FAILED,
            }
        }
        if done == pid && (libc::WIFEXITED(status) || libc::WIFSIGNALED(status)) {
            break match nix::sys::wait::WaitStatus::from_raw(
                nix::unistd::Pid::from_raw(done),
                status,
            ) {
                Ok(said) => exit::of_wait(said),
                Err(_) => exit::FAILED,
            };
        }
    };
    PROGRAM.store(0, Ordering::SeqCst);
    // A terminal interrupt reaches no program any more: it stops this process as the others do.
    let action = SigAction::new(
        SigHandler::Handler(passed),
        SaFlags::SA_RESTART,
        SigSet::empty(),
    );
    // SAFETY: the handler only stores a flag now, which is async-signal-safe.
    let _ = unsafe { sigaction(Signal::SIGINT, &action) };
    parting();
    for (signal, before) in was {
        // SAFETY: putting back what was there.
        let _ = unsafe { sigaction(signal, &before) };
    }
    status
}

/// Linux: `run` from the scratch on, the proxy, the fork and the wall.
#[cfg(target_os = "linux")]
fn put_up(
    fence: &Fence,
    walled: &Fence,
    (read, write): Expansion,
    terminals: Terminals,
    argv: &[OsString],
    seat: &Seat,
) -> Result<Ended, String> {
    use std::ffi::CString;
    use std::io::IoSliceMut;
    use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
    use std::path::PathBuf;

    use nix::sys::socket::{
        AddressFamily, ControlMessage, ControlMessageOwned, MsgFlags, SockFlag, SockType, recvmsg,
        sendmsg, socketpair,
    };

    use crate::fence::hidden::{self, Hidden};
    use crate::fence::landlock::{self, Devpts, Namespace, Ruleset};
    use crate::fence::{loopback, netfilter};

    landlock::abi();
    // Made and opened here, where it is put up, and handed down open: what the child grants
    // is what was checked, never a link put at one of its names since.
    let held = walled.ready(Some(&write)).map_err(|why| spelled(&why))?;
    let proxy = Serving::start(fence)?;
    let port = proxy.port();
    // The subreaper of everything inside, where binds are answered: a process that left its
    // parent behind is still a descendant, which pidfd_getfd asks of it.
    // SAFETY: integer arguments only.
    if port.is_some() && unsafe { libc::prctl(libc::PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) } != 0 {
        return Err(
            crate::fence::policy::last_os_error("prctl(PR_SET_CHILD_SUBREAPER)").to_string(),
        );
    }
    let env = environ(fence, seat.environ(), &walled.tmp, port);
    let taken = seat.prepared().map_err(|why| spelled(&why))?;
    let machines = hidden::machines(seat);
    let hidden = if machines.is_empty() {
        None
    } else if landlock::offered() == Terminals::Own {
        let granted = read.iter().chain(&write).chain([&walled.tmp]);
        let home = env.iter().find(|(name, _)| *name == "HOME");
        let home = home.map(|(_, home)| home.as_os_str());
        // As bubblewrap hides them.
        let masters = crate::fence::private::masters_in(|name| super::seat::var_os(name));
        let hidden = Hidden::of(machines, masters, granted, home).map_err(|why| spelled(&why))?;
        Some((Namespace::of_user(), hidden))
    } else {
        seat.unhidden();
        None
    };
    let ruleset = Ruleset {
        read: read.iter().map(PathBuf::from).collect(),
        write: held,
        connect_ports: port.into_iter().collect(),
        // A port the kernel picks is a listener only, which reaches nothing: a CLI that
        // serves itself on loopback cannot start without one. A CLI that has to be found at
        // a port of its own names it in `listen`.
        bind_ports: port
            .map(|_| {
                std::iter::once(0)
                    .chain(fence.listen.iter().copied())
                    .collect()
            })
            .unwrap_or_default(),
        net: port.is_some(),
        devpts: (terminals == Terminals::Own).then(Devpts::of_user),
        hidden,
    };
    // What the child needs is made before the fork where it can be: a child of a process
    // with threads -- the proxy's -- should do as little as it can before it becomes the
    // program. (What it still allocates relies on the C library's malloc being fork-safe, as
    // glibc's and musl's are.)
    let cstring =
        |one: &OsStr| CString::new(one.as_bytes()).map_err(|_| "a NUL in the command".to_owned());
    let program = cstring(&argv[0])?;
    let args: Vec<CString> = argv
        .iter()
        .map(|one| cstring(one))
        .collect::<Result<_, _>>()?;
    let envs: Vec<CString> = env
        .iter()
        .filter_map(|(name, value)| {
            let mut pair = name.as_bytes().to_vec();
            pair.push(b'=');
            pair.extend(value.as_bytes());
            CString::new(pair).ok()
        })
        .collect();
    let mut arg_ptrs: Vec<*const libc::c_char> = args.iter().map(|one| one.as_ptr()).collect();
    arg_ptrs.push(std::ptr::null());
    let mut env_ptrs: Vec<*const libc::c_char> = envs.iter().map(|one| one.as_ptr()).collect();
    env_ptrs.push(std::ptr::null());
    let name = argv[0].to_string_lossy().into_owned();
    let handoff = if port.is_some() {
        Some(
            socketpair(
                AddressFamily::Unix,
                SockType::Stream,
                None,
                SockFlag::SOCK_CLOEXEC,
            )
            .map_err(|errno| spelled(&errno.into()))?,
        )
    } else {
        None
    };
    // A byte the child writes once it is walled in, just before it becomes the program: what put
    // the fence up is said of a fence that is up, and of nothing that failed before.
    let (walled_up, saying_walled) =
        nix::unistd::pipe2(nix::fcntl::OFlag::O_CLOEXEC).map_err(|errno| spelled(&errno.into()))?;
    // SAFETY: getpid has no preconditions.
    let parent = unsafe { libc::getpid() };
    let forking = crate::fence::seat::forking();
    // SAFETY: the child only walls itself in and execs, never returning into this code.
    let pid = unsafe { libc::fork() };
    drop(forking);
    if pid < 0 {
        return Err(spelled(&std::io::Error::last_os_error()));
    }
    if pid == 0 {
        // The child's half: wall itself in and become the program. Never returns.
        let theirs = handoff.as_ref().map(|(_, theirs)| theirs);
        let walled_in = (|| -> Result<(), String> {
            // It goes when the wrapper does, however the wrapper went.
            // SAFETY: integer arguments only.
            unsafe { libc::prctl(libc::PR_SET_PDEATHSIG, libc::SIGKILL, 0, 0, 0) };
            // SAFETY: getppid has no preconditions.
            if unsafe { libc::getppid() } != parent {
                // SAFETY: leaving the forked child at once.
                unsafe { libc::_exit(exit::UNFENCED) };
            }
            taken.take().map_err(String::from)?;
            if let Some(theirs) = theirs {
                netfilter::install_socket_filter().map_err(|why| spelled(&why))?;
                let listener = match netfilter::install_listener() {
                    Ok(listener) => listener,
                    Err(why) if crate::fence::policy::errno_of(&why) == Some(libc::EBUSY) => {
                        // A thread answers to one supervisor, and this one already has.
                        return Err("it is already inside a fence that cuts the network".into());
                    }
                    Err(why) => return Err(spelled(&why)),
                };
                let fds = [listener.as_raw_fd()];
                sendmsg::<()>(
                    theirs.as_raw_fd(),
                    &[std::io::IoSlice::new(b"!")],
                    &[ControlMessage::ScmRights(&fds)],
                    MsgFlags::empty(),
                    None,
                )
                .map_err(|errno| spelled(&errno.into()))?;
                // Closed before the program runs, not merely on exec: a program holding the
                // listener could answer its own calls.
                drop(listener);
            }
            ruleset.restrict_self().map_err(|why| spelled(&why))
        })();
        if let Some((ours, theirs)) = handoff {
            drop(ours);
            drop(theirs);
        }
        if let Err(why) = walled_in {
            let said = format!("hmz internal fence: cannot fence {name}: {why}\n");
            // SAFETY: writing a buffer we own to standard error, then leaving.
            unsafe {
                libc::write(2, said.as_ptr().cast(), said.len());
                libc::_exit(exit::UNFENCED);
            }
        }
        // Walled in: said, and the descriptor closed by the exec.
        // SAFETY: writing one byte we own to a descriptor this child holds.
        unsafe { libc::write(saying_walled.as_raw_fd(), b"!".as_ptr().cast(), 1) };
        // SAFETY: NULL-terminated arrays of NUL-terminated strings, alive for the call.
        unsafe { libc::execvpe(program.as_ptr(), arg_ptrs.as_ptr(), env_ptrs.as_ptr()) };
        let why = std::io::Error::last_os_error();
        let said = format!("hmz internal fence: cannot run {name}: {}\n", spelled(&why));
        // SAFETY: as above.
        unsafe {
            libc::write(2, said.as_ptr().cast(), said.len());
            libc::_exit(exit::NOT_INSTALLED);
        }
    }
    drop(ruleset);
    drop(saying_walled);
    let mut supervisor = None;
    if let Some((ours, theirs)) = handoff {
        drop(theirs);
        let mut byte = [0u8; 1];
        let mut space = nix::cmsg_space!([std::os::fd::RawFd; 1]);
        let mut iov = [IoSliceMut::new(&mut byte)];
        // Nothing where the child failed before it could hand the listener up, and then it
        // exits unfenced rather than runs: it is waited for as it is.
        if let Ok(said) = recvmsg::<()>(
            ours.as_raw_fd(),
            &mut iov,
            Some(&mut space),
            MsgFlags::MSG_CMSG_CLOEXEC,
        ) && let Ok(mut messages) = said.cmsgs()
            && let Some(ControlMessageOwned::ScmRights(fds)) = messages.next()
            && let Some(&fd) = fds.first()
        {
            // SAFETY: the descriptor was just received, and nothing else owns it.
            supervisor = Some(loopback::supervise(unsafe { OwnedFd::from_raw_fd(fd) }));
        }
    }
    // Told at once, so that what it is sent reaches it while it walls itself in. Its fence is
    // up once it says so: nothing where it failed walling itself in, and so never ran.
    seat.settling();
    seat.tell(pid);
    seat.settle(walled_in_said(walled_up).then_some(Backend::Landlock));
    let status = waited_in(seat, pid);
    // The supervisor ends with the process: every call left is answered `ENOSYS` once its
    // listener closes on exit.
    drop(supervisor);
    drop(proxy);
    Ok(status)
}

/// Whether the child said on `walled_up` that it is walled in: one byte before the pipe's end,
/// which the exec, or the child's leaving, brings.
#[cfg(target_os = "linux")]
fn walled_in_said(walled_up: std::os::fd::OwnedFd) -> bool {
    use std::io::Read as _;

    let mut said = [0u8; 1];
    let mut file = std::fs::File::from(walled_up);
    loop {
        match file.read(&mut said) {
            Ok(got) => return got == 1,
            Err(why) if why.kind() == std::io::ErrorKind::Interrupted => {}
            Err(_) => return false,
        }
    }
}

/// macOS's `confstr` selector for its per-user cache, `_CS_DARWIN_USER_CACHE_DIR`.
#[cfg(target_os = "macos")]
const DARWIN_USER_CACHE_DIR: libc::c_int = 65538;

/// The Mac: the program run under `sandbox-exec`, and waited for (`_seatbelted`).
#[cfg(target_os = "macos")]
fn put_up(fence: &Fence, walled: &Fence, argv: &[OsString], seat: &Seat) -> Result<Ended, String> {
    use crate::fence::seatbelt;

    // Granted as the paths they were reached at, every link on the way followed where it may
    // be: a link put at one of them since leads nowhere granted.
    let reached: Vec<String> = walled
        .reached(None)
        .map_err(|why| spelled(&why))?
        .into_iter()
        .map(|(path, _)| path)
        .collect();
    let proxy = Serving::start(fence)?;
    let port = proxy.port();
    let mut write = reached;
    // Native TLS needs the module database's lock writable even when the program only reads
    // the keychains; granted nothing where it is a link.
    if let Some(cache) = user_cache() {
        let mds = Path::new(&cache).join("mds");
        if !mds.is_symlink()
            && let Ok((_, at)) = fence.reach(&mds.to_string_lossy(), false)
        {
            write.push(at);
        }
    }
    let profiled = Fence {
        write,
        ..walled.clone()
    };
    let sockets = seatbelt::Sockets::of(walled, seat.callback.as_ref())?;
    let fds = seat.stdio.unwrap_or([0, 1, 2]);
    let own_terminals = seatbelt::terminals(&fds);
    let line = seatbelt::command_with_terminals(&profiled, port, &sockets, &own_terminals, argv);
    let env = environ(fence, seat.environ(), &walled.tmp, port);
    let mut command = std::process::Command::new(&line[0]);
    command.args(&line[1..]).env_clear().envs(env);
    seat.seat(&mut command).map_err(|why| spelled(&why))?;
    let forking = crate::fence::seat::forking();
    let spawned = command.spawn();
    drop(forking);
    // The seat's streams as this process holds them for the program: it has its own.
    drop(command);
    let status = match spawned {
        Ok(child) => {
            let pid = child.id() as libc::pid_t;
            // Said once what applies the profile has started, nothing of the setup here left
            // to fail: whether it applies it is sandbox-exec's to say, by its own status.
            seat.settle(Some(Backend::Seatbelt));
            seat.tell(pid);
            Ok(waited_in(seat, pid))
        }
        Err(why) => Err(spelled(&why)),
    };
    drop(proxy);
    status
}

#[cfg(target_os = "macos")]
fn user_cache() -> Option<String> {
    let mut buffer = vec![0u8; 1024];
    // SAFETY: `buffer` is as long as said.
    let length = unsafe {
        libc::confstr(
            DARWIN_USER_CACHE_DIR,
            buffer.as_mut_ptr().cast(),
            buffer.len(),
        )
    };
    if length == 0 || length > buffer.len() {
        return None;
    }
    buffer.truncate(length - 1);
    String::from_utf8(buffer).ok().filter(|one| !one.is_empty())
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
fn put_up(_: &Fence, _: &Fence, _: &[OsString], _: &Seat) -> Result<Ended, String> {
    Err("this machine cannot fence a program".into())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn value<'a>(env: &'a [(OsString, OsString)], name: &str) -> Option<&'a OsStr> {
        env.iter()
            .find(|(one, _)| one == name)
            .map(|(_, value)| value.as_os_str())
    }

    #[test]
    fn a_home_that_is_nothing_is_the_root() {
        for (home, is) in [
            (None, "/"),
            (Some(""), "/"),
            (Some("/"), "/"),
            (Some("/home/dana/"), "/home/dana"),
        ] {
            let home = home.map(OsString::from);
            assert_eq!(rooted(home.clone()), is);
            if home.is_some() {
                assert_eq!(home_of(home), is);
            }
        }
    }

    #[test]
    fn the_environment_points_scratch_caches_and_proxies_inward() {
        let fence = Fence {
            write: vec!["/w".into()],
            ..Fence::default()
        };
        let given = vec![
            (OsString::from("XDG_CACHE_HOME"), OsString::from("/w/cache")),
            (OsString::from("GOCACHE"), OsString::from("/elsewhere")),
            (OsString::from("NO_PROXY"), OsString::from("x")),
        ];
        let env = environ(&fence, given, "/s", Some(9));
        assert_eq!(value(&env, "TMPDIR"), Some(OsStr::new("/s")));
        assert_eq!(value(&env, "TEMP"), Some(OsStr::new("/s")));
        assert_eq!(value(&env, "XDG_CACHE_HOME"), Some(OsStr::new("/w/cache")));
        assert_eq!(value(&env, "GOCACHE"), Some(OsStr::new("/s/cache/gocache")));
        assert_eq!(
            value(&env, "npm_config_cache"),
            Some(OsStr::new("/s/cache/npm_config_cache"))
        );
        assert_eq!(value(&env, "NO_PROXY"), Some(OsStr::new("")));
        assert_eq!(
            value(&env, "all_proxy"),
            Some(OsStr::new("http://127.0.0.1:9"))
        );
        assert_eq!(value(&env, "NODE_USE_ENV_PROXY"), Some(OsStr::new("1")));
        assert_eq!(env[0].0, "XDG_CACHE_HOME");
        let online = environ(&fence, Vec::new(), "/s", None);
        assert_eq!(value(&online, "HTTPS_PROXY"), None);
    }

    fn strings(list: &[&str]) -> Vec<String> {
        list.iter().map(|one| (*one).to_owned()).collect()
    }

    /// Lays out `names` under `root`: a directory where the name ends in `/`, else a file.
    fn tree(root: &Path, names: &[&str]) -> String {
        for name in names {
            let at = root.join(name.trim_end_matches('/'));
            if name.ends_with('/') {
                std::fs::create_dir_all(&at).unwrap();
            } else {
                std::fs::create_dir_all(at.parent().unwrap()).unwrap();
                std::fs::write(&at, "").unwrap();
            }
        }
        root.to_string_lossy().into_owned()
    }

    fn sorted(mut paths: Vec<String>) -> Vec<String> {
        paths.sort();
        paths
    }

    #[test]
    fn expanded_leaves_a_fence_with_nothing_carved_out_as_it_is() {
        let fence = Fence {
            read: strings(&["/r"]),
            write: strings(&["/w"]),
            ..Fence::default()
        };
        assert_eq!(
            expanded(&fence).unwrap(),
            (strings(&["/r"]), strings(&["/w"]))
        );
    }

    #[test]
    fn expanded_takes_a_grant_apart_down_to_what_is_carved_out_of_it() {
        let dir = tempfile::tempdir().unwrap();
        let w = tree(
            &std::fs::canonicalize(dir.path()).unwrap(),
            &[
                "ok",
                "src/",
                "a/secret/key",
                "a/b",
                "a/c/",
                "ro/notes",
                "ro/d/x",
            ],
        );
        std::os::unix::fs::symlink(format!("{w}/a/secret"), format!("{w}/link")).unwrap();
        let fence = Fence {
            write: vec![w.clone()],
            keep: vec![format!("{w}/ro")],
            deny: vec![format!("{w}/a/secret"), format!("{w}/ro/d")],
            ..Fence::default()
        };
        let (read, write) = expanded(&fence).unwrap();
        assert_eq!(
            sorted(write),
            vec![
                format!("{w}/a/b"),
                format!("{w}/a/c"),
                format!("{w}/ok"),
                format!("{w}/src"),
            ]
        );
        assert_eq!(read, vec![format!("{w}/ro/notes")]);
    }

    #[test]
    fn expanded_lets_a_directory_that_keeps_nothing_out_of_reach_be_listed() {
        let dir = tempfile::tempdir().unwrap();
        let root = std::fs::canonicalize(dir.path()).unwrap();
        let w = tree(
            &root.join("home"),
            &["state.json", "a/kept/program", "a/b", "c/hidden/key", "c/d"],
        );
        let fence = Fence {
            write: vec![w.clone()],
            keep: vec![format!("{w}/a/kept")],
            ..Fence::default()
        };
        let (read, write) = expanded(&fence).unwrap();
        // Read, so listed: the grant taken apart around what it only keeps to reading, and
        // each directory on the way to that.
        assert_eq!(
            sorted(read),
            vec![w.clone(), format!("{w}/a"), format!("{w}/a/kept")]
        );
        assert_eq!(
            sorted(write),
            vec![
                format!("{w}/a/b"),
                format!("{w}/c"),
                format!("{w}/state.json")
            ]
        );
        // But not where something beneath is kept out of reach.
        let hiding = Fence {
            deny: vec![format!("{w}/c/hidden")],
            ..fence.clone()
        };
        let (read, _) = expanded(&hiding).unwrap();
        assert!(!read.contains(&w));
        assert!(read.contains(&format!("{w}/a")));
    }

    #[test]
    fn expanded_grants_again_what_is_granted_beneath_a_carve_out() {
        let dir = tempfile::tempdir().unwrap();
        let w = tree(
            &std::fs::canonicalize(dir.path()).unwrap(),
            &["home/.cli/state", "home/.bashrc", "etc/hosts"],
        );
        let fence = Fence {
            read: vec![w.clone()],
            write: vec![format!("{w}/home/.cli")],
            deny: vec![format!("{w}/home")],
            ..Fence::default()
        };
        let (read, write) = expanded(&fence).unwrap();
        assert_eq!(read, vec![format!("{w}/etc")]);
        assert_eq!(write, vec![format!("{w}/home/.cli")]);
    }

    #[test]
    fn expanded_takes_apart_every_grant_above_a_carve_out() {
        let dir = tempfile::tempdir().unwrap();
        let w = tree(
            &std::fs::canonicalize(dir.path()).unwrap(),
            &["x/secret/key", "x/y"],
        );
        let fence = Fence {
            read: vec![w.clone()],
            write: vec![format!("{w}/x")],
            deny: vec![format!("{w}/x/secret")],
            ..Fence::default()
        };
        let (read, write) = expanded(&fence).unwrap();
        assert!(read.is_empty(), "{read:?}");
        assert_eq!(write, vec![format!("{w}/x/y")]);
    }

    #[test]
    fn expanded_leaves_what_is_read_inside_what_is_written_to_the_grant_above_it() {
        let dir = tempfile::tempdir().unwrap();
        let w = tree(
            &std::fs::canonicalize(dir.path()).unwrap(),
            &["bin/real", "lib/", "secret/key"],
        );
        std::os::unix::fs::symlink(format!("{w}/bin/real"), format!("{w}/bin/cli")).unwrap();
        std::os::unix::fs::symlink(format!("{w}/lib"), format!("{w}/python")).unwrap();
        let fence = Fence {
            read: vec![
                format!("{w}/bin/cli"),
                format!("{w}/bin/real"),
                format!("{w}/python"),
                format!("{w}/lib"),
            ],
            write: vec![w.clone()],
            deny: vec![format!("{w}/secret")],
            ..Fence::default()
        };
        let (read, write) = expanded(&fence).unwrap();
        assert!(read.is_empty(), "{read:?}");
        assert_eq!(
            sorted(write.clone()),
            vec![format!("{w}/bin"), format!("{w}/lib")]
        );
        // No link among them, so the fence can be put up.
        fence.ready(Some(&write)).unwrap();
    }

    /// What a wall withholds -- this machine's pseudo-terminals -- no grant covers, wider or
    /// deeper, while what is granted around it still is.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_withheld_path_is_granted_at_no_depth() {
        use crate::fence::policy::under;

        let fence = Fence {
            read: strings(&["/"]),
            write: strings(&["/dev/null", PTS, "/dev/pts/9", PTMX]),
            ..Fence::default()
        };
        let (read, write) = expanded(&fence.withholding(&[PTS])).unwrap();
        for one in read.iter().chain(&write) {
            assert!(!under(one, PTS) && !under(PTS, one), "{one} grants {PTS}");
        }
        assert!(write.contains(&"/dev/null".to_owned()) && write.contains(&PTMX.to_owned()));
        assert!(read.contains(&"/usr".to_owned()), "{read:?}");
    }

    /// Where this machine's pseudo-terminals are carved out, every place a `devpts` is mounted
    /// is, and `/dev/ptmx` with them where the fence gets no `devpts` of its own; where the
    /// fence keeps this machine's `/dev`, or the outer fence's, nothing is.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_wall_carves_out_every_devpts_its_mode_withholds() {
        use crate::fence::policy::under;
        use crate::fence::seatbelt::realpath;

        let dir = tempfile::tempdir().unwrap();
        let root = realpath(dir.path().to_str().unwrap());
        let elsewhere = format!("{root}/chroot/dev/pts");
        std::fs::create_dir_all(&elsewhere).unwrap();
        std::fs::create_dir(format!("{root}/kept")).unwrap();
        let fence = Fence {
            read: vec![root.clone()],
            write: strings(&["/dev/null", PTS, "/dev/pts/9", PTMX]),
            ..Fence::default()
        };
        let devpts = vec![PTS.to_owned(), elsewhere.clone()];
        for (terminals, carved, ptmx) in [
            (Terminals::Own, true, true),
            (Terminals::Withheld, true, false),
            (Terminals::Outer, false, true),
            (Terminals::Machine, false, true),
        ] {
            let (read, write) = walled_as(&fence, terminals, &devpts).unwrap();
            let grants = |path: &str| {
                read.iter()
                    .chain(&write)
                    .any(|one| under(one, path) || under(path, one))
            };
            assert_eq!(
                grants(PTS),
                !carved,
                "{terminals:?}: {PTS} in {read:?} {write:?}"
            );
            assert_eq!(grants(&elsewhere), !carved, "{terminals:?}: {elsewhere}");
            assert_eq!(
                write.contains(&PTMX.to_owned()),
                ptmx,
                "{terminals:?}: {PTMX}"
            );
            assert!(read.contains(&format!("{root}/kept")) || read.contains(&root));
            assert!(write.contains(&"/dev/null".to_owned()));
        }
    }

    #[test]
    fn expanded_refuses_a_carve_out_it_cannot_hold() {
        use std::os::unix::fs::PermissionsExt;
        let dir = tempfile::tempdir().unwrap();
        let w = tree(
            &std::fs::canonicalize(dir.path()).unwrap(),
            &["shut/secret/key", "shut/other", "file"],
        );
        let not_a_directory = Fence {
            write: vec![format!("{w}/file")],
            deny: vec![format!("{w}/file/x")],
            ..Fence::default()
        };
        let why = expanded(&not_a_directory).unwrap_err();
        assert_eq!(
            why.to_string(),
            format!(
                "[Errno {}] a path carved out beneath it cannot be held, it not being a \
                 directory: '{w}/file'",
                libc::ENOTDIR
            )
        );
        let shut = format!("{w}/shut");
        std::fs::set_permissions(&shut, std::fs::Permissions::from_mode(0o0)).unwrap();
        // Root lists anything.
        if std::fs::read_dir(&shut).is_err() {
            let fence = Fence {
                write: vec![w.clone()],
                deny: vec![format!("{shut}/secret")],
                ..Fence::default()
            };
            let why = expanded(&fence).unwrap_err();
            assert_eq!(crate::fence::policy::errno_of(&why), Some(libc::EACCES));
            let message = why.to_string();
            assert!(message.contains(&shut) && message.contains("Landlock"));
        }
        std::fs::set_permissions(&shut, std::fs::Permissions::from_mode(0o700)).unwrap();
    }

    #[test]
    fn the_command_is_this_binarys_own_fence() {
        let line = command(&Fence::default(), &["true".into()], None);
        assert_eq!(&line[1..3], &[OsString::from("internal"), "fence".into()]);
        assert!(line[3].to_string_lossy().starts_with("--policy={\"read\""));
        assert_eq!(&line[4..], &[OsString::from("--"), "true".into()]);
    }
}
