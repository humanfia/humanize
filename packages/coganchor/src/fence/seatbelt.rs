//! Seatbelt: macOS's sandbox.
//!
//! The profile is built on every platform (so it can be tested anywhere); only a Mac runs it.
//!
//! A profile names what may be read, what may be written and, where the network is cut, the
//! one TCP port on loopback that may still be connected to; [`command`] is the command line
//! that runs a program inside it: `sandbox-exec`, which applies the profile to itself and then
//! becomes the program. `sandbox-exec` rather than `sandbox_init` in a forked child, since the
//! process forking serves a proxy from threads of its own, and a child of a threaded process
//! may take no lock one of them held, which compiling a profile takes.
//!
//! Paths are named as the kernel resolves them: `/tmp` is `/private/tmp` to Seatbelt. A path
//! read is granted as the fence names it -- the protection names where each one led as it was
//! judged ([`crate::fence::Fence::prepared`]), and resolved again here it would follow a link
//! changed since; a path written as given too -- it is what the fence reached, every link on
//! the way already followed. Nor may a link be put at one, nor a directory written be taken
//! from its name. A carve-out is named as given and as it resolves, which can only deny more.
//! Each is named as the system judges it ([`crate::fence::judged`]), by which its depth is told
//! too. Metadata is readable everywhere, as is `/` itself.
//!
//! Where the network is cut the profile says only as near as Seatbelt can: a host is
//! `localhost` or `*`, and a Mach service that reaches the network for whoever asks is a way
//! out no rule on this process's own sockets closes.

use std::collections::{HashMap, HashSet};
use std::ffi::OsString;
use std::os::fd::RawFd;
use std::path::{Path, PathBuf};

use crate::fence::judged::Judged;
use crate::fence::policy::machine_dev;
use crate::fence::{Able, Fence};
use crate::transport::road::Allocated;

/// The command a profile is applied with (`SANDBOX_EXEC`).
pub const SANDBOX_EXEC: &str = "/usr/bin/sandbox-exec";

/// The pseudo-terminals and pty-allocation devices denied to a fenced program unless the
/// fence keeps this machine's `/dev`: every Unix98 slave (`/dev/ttysNNN`), `/dev/ptmx`, and
/// every legacy BSD pty master and slave (`/dev/pty*`, `/dev/tty*`).
const TERMINALS: &str = r"^/dev/(ttys[0-9]+|ptmx|pty[p-za-e][0-9a-f]|tty[p-za-e][0-9a-f])$";

/// Whether `path` names a macOS Unix98 pseudo-terminal slave (`/dev/ttysNNN`).
fn is_ttys(path: &str) -> bool {
    path.strip_prefix("/dev/ttys")
        .is_some_and(|rest| !rest.is_empty() && rest.bytes().all(|b| b.is_ascii_digit()))
}

/// The `/dev/ttysNNN` paths of `fds` that are terminals, deduplicated in descriptor order.
/// Empty off a Mac.
#[cfg(target_os = "macos")]
pub fn terminals(fds: &[RawFd]) -> Vec<String> {
    let mut found = Vec::new();
    for &fd in fds {
        // SAFETY: `isatty` takes an integer file descriptor and never dereferences pointers.
        if unsafe { libc::isatty(fd) } != 1 {
            continue;
        }
        let mut buf = [0u8; libc::PATH_MAX as usize];
        // SAFETY: `buf` is `PATH_MAX` bytes, which `F_GETPATH` requires on macOS.
        let got =
            unsafe { libc::fcntl(fd, libc::F_GETPATH, buf.as_mut_ptr().cast::<libc::c_char>()) };
        if got != 0 {
            continue;
        }
        let end = buf.iter().position(|&b| b == 0).unwrap_or(buf.len());
        let Ok(path) = std::str::from_utf8(&buf[..end]) else {
            continue;
        };
        if is_ttys(path) && !found.iter().any(|one| one == path) {
            found.push(path.to_owned());
        }
    }
    found
}

/// The `/dev/ttysNNN` paths of `fds` that are terminals, deduplicated in descriptor order.
/// Empty off a Mac.
#[cfg(not(target_os = "macos"))]
pub fn terminals(_fds: &[RawFd]) -> Vec<String> {
    Vec::new()
}

/// The system resolver's socket, shut where the network is cut: a name asked for is a name the
/// resolver sends out (`_RESOLVER`).
const RESOLVER: &str = "/private/var/run/mDNSResponder";

/// `_CS_DARWIN_USER_CACHE_DIR`, the `confstr` name of the per-user cache directory.
const DARWIN_USER_CACHE_DIR: i32 = 65538;

/// Humanize's own sockets on this machine, which a fenced program may connect to none of,
/// however its fence grants the paths around them: Seatbelt asks `network-outbound` of a
/// `connect`, so each is said as that too.
#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Sockets {
    /// The user's machine directories, each as given and as it resolves: nothing beneath them
    /// may be connected to but `callbacks`. Which they are, and that nothing beneath them is
    /// read or written but what the fence grants there, is the stores' protection's
    /// ([`crate::fence::private`]).
    pub machine: Vec<String>,
    /// The directories of this user's ssh masters, as given and as they resolve: nothing
    /// beneath them may be connected to.
    pub masters: Vec<String>,
    /// The socket allocated for the turn's callbacks, where it has one, as named beneath
    /// each spelling of the machine directory it is in.
    pub callbacks: Vec<String>,
    /// The turn's own virtual homes beneath the machine directories, and a native turn's own
    /// directory there, each as given and as it resolves ([`homes`]): what is beneath them may
    /// be hard-linked, as a CLI does in its own home, where nothing else beneath a machine
    /// directory may be.
    pub homes: Vec<String>,
    /// Whether this Mac's Seatbelt can say `file-link`, which then is denied beneath them too,
    /// so that no socket beneath them is given a name elsewhere.
    pub links: bool,
}

impl Sockets {
    /// Those a program held to `fence` is kept from here, its turn's own `callback` socket
    /// excepted ([`Sockets::at`]): beneath every machine directory of the user's the stores'
    /// protection keeps the fence out of ([`crate::fence::private::machines_in`]), the one that
    /// socket is in, and beneath the directories of ssh masters. None where the fence is open.
    pub fn of(fence: &Fence, callback: Option<&Allocated>) -> Result<Sockets, String> {
        if fence.open() {
            return Ok(Sockets::default());
        }
        // The one the callback is in, whatever the environment names, and by whatever name.
        let own = callback.and_then(|one| one.path().ancestors().nth(3));
        let machines: Vec<PathBuf> = (own.map(PathBuf::from).into_iter())
            .chain(crate::fence::private::machines_in(|name| {
                crate::fence::seat::var_os(name)
            }))
            .collect();
        Sockets::at(
            &machines,
            &crate::fence::private::masters_in(|name| crate::fence::seat::var_os(name)),
            callback,
            &fence.write,
        )
    }

    /// Those beneath the machine directories `machines` and the directories of ssh `masters`,
    /// but for `callback`, the socket allocated for the turn's callbacks, and with the virtual
    /// homes among `write`, what the fence writes, open to hard links: `Err` where `callback`
    /// was allocated in none of `machines`.
    pub fn at(
        machines: &[PathBuf],
        masters: &[PathBuf],
        callback: Option<&Allocated>,
        write: &[String],
    ) -> Result<Sockets, String> {
        let named: Vec<String> = machines
            .iter()
            .map(|one| one.to_string_lossy().into_owned())
            .collect();
        let mut callbacks: Vec<String> = Vec::new();
        if let Some(socket) = callback {
            let resolved = socket.path().to_string_lossy();
            let is = Judged::of(&resolved);
            for machine in &named {
                let real = Judged::of(&realpath(machine));
                let Some(rest) = is.beneath(&real).filter(|rest| !rest.is_empty()) else {
                    continue;
                };
                let rest = rest.join("/");
                // Named beneath every spelling of its machine directory, whichever a program
                // uses.
                for root in held(std::slice::from_ref(machine), true) {
                    let one = format!("{}/{rest}", root.trim_end_matches('/'));
                    if !callbacks.contains(&one) {
                        callbacks.push(one);
                    }
                }
            }
            if callbacks.is_empty() {
                return Err(format!(
                    "{resolved} is no socket allocated in a machine directory of the user's"
                ));
            }
        }
        let masters: Vec<String> = masters
            .iter()
            .map(|one| one.to_string_lossy().into_owned())
            .collect();
        let machine = held(&named, true);
        Ok(Sockets {
            homes: homes(write, &machine),
            machine,
            masters: held(&masters, true),
            callbacks,
            links: links(),
        })
    }
}

/// The virtual homes among `write`, each as given and as it resolves: a grant that is, as
/// given or as it resolves, `homes/<agent>/<home>` in one of `machines` (each spelling of the
/// machine directories), or the same in the machine directory of a process's private daemons,
/// `sdk/<daemons>/`, every name one that Humanize makes
/// ([`crate::cog::homes::homed`]); or `native/<turn>`, the directory a native turn's CLI and
/// its virtual home are given on the target ([`crate::cog::drive::session_here`]). The home a
/// process of an agent's CLI runs in is the one such grant of its fence; the agent's `given`,
/// `staged` and `unpacked` beside it are not homes.
fn homes(write: &[String], machines: &[String]) -> Vec<String> {
    let homed = |names: &[&str]| {
        names
            .iter()
            .all(|name| crate::cog::homes::homed(std::ffi::OsStr::new(name)))
    };
    let machines: Vec<Judged> = machines.iter().map(|one| Judged::of(one)).collect();
    let home = |path: &str| {
        let is = Judged::of(path);
        let mut beneath = machines.iter().filter_map(|machine| is.beneath(machine));
        beneath.any(|names| match names.as_slice() {
            ["homes", agent, home] => homed(&[agent, home]),
            ["sdk", daemons, "homes", agent, home] => homed(&[daemons, agent, home]),
            ["native", turn] => homed(&[turn]),
            _ => false,
        })
    };
    let found: Vec<String> = write
        .iter()
        .filter(|grant| home(&normal(grant)) || home(&realpath(grant)))
        .cloned()
        .collect();
    held(&found, true)
}

/// Whether this Mac's Seatbelt can say `file-link`, asked once: a profile it cannot compile
/// would refuse every fence.
pub fn links() -> bool {
    static LINKS: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *LINKS.get_or_init(|| compiles("(deny file-link (subpath \"/hmz-nowhere\"))"))
}

/// The profile text and its `-D` parameters for `fence`, with the loopback proxy `port` the
/// one outbound connection allowed where the network is cut, and `sockets` connected to by
/// nothing.
///
/// Reads `fence.read`; writes `fence.write` and `fence.tmp` -- which the caller hands over as
/// the paths `Fence::ready` reached them at, links followed (`_seatbelted`'s `reached`) --
/// and, on a Mac, the per-user cache's `mds` directory, whose lock native TLS takes even to
/// read the keychains (`security`).
pub fn profile(
    fence: &Fence,
    port: Option<u16>,
    sockets: &Sockets,
) -> (String, Vec<(String, String)>) {
    profile_with_terminals(fence, port, sockets, &[])
}

/// Like [`profile`], also allowing the turn's own inherited `/dev/ttysNNN` paths in
/// `own_terminals` after the terminal deny rule.
pub fn profile_with_terminals(
    fence: &Fence,
    port: Option<u16>,
    sockets: &Sockets,
    own_terminals: &[String],
) -> (String, Vec<(String, String)>) {
    let mut write = fence.write.clone();
    if !fence.tmp.is_empty() {
        write.push(fence.tmp.clone());
    }
    write.extend(security());
    // The ssh masters are carved out as every carve-out is, their names held: a program may
    // neither read nor write beneath them, nor rename them aside or open them to others. The
    // machine directories are carve-outs of the fence itself, the stores' protection's.
    let mut deny = fence.deny.clone();
    deny.extend(sockets.masters.iter().cloned());
    let (mut text, mut params) =
        rules_with_terminals(&fence.read, &write, &fence.keep, &deny, port, own_terminals);
    for line in kept(sockets, &mut params) {
        text.push('\n');
        text.push_str(&line);
    }
    if sockets.links {
        // What is kept to reading is linked nowhere.
        for (index, path) in held(&fence.keep, true).into_iter().enumerate() {
            text.push_str(&format!(
                "\n(deny file-link (subpath (param \"K{index}\")))"
            ));
            params.push((format!("K{index}"), path));
        }
    }
    (text, params)
}

/// The rules keeping a program from `sockets`, said after every other -- the network's
/// among them, which they win over: a connection beneath any of them is refused, but to the
/// callback socket beneath the machine directory, and so is a hard link made of what is
/// beneath them, where this Mac can say so, but of what is in the turn's own virtual home.
/// Each path is a parameter, as in [`rules`].
fn kept(sockets: &Sockets, params: &mut Vec<(String, String)>) -> Vec<String> {
    let mut named = |path: &str, name: String| {
        params.push((name.clone(), path.to_owned()));
        format!("(param \"{name}\")")
    };
    let except: String = (sockets.callbacks.iter().enumerate())
        .map(|(index, one)| {
            let one = named(one, format!("CB{index}"));
            format!(" (require-not (remote unix-socket (path-literal {one})))")
        })
        .collect();
    let homed: String = (sockets.homes.iter().enumerate())
        .map(|(index, one)| {
            let one = named(one, format!("H{index}"));
            format!(" (require-not (subpath {one}))")
        })
        .collect();
    let roots = (sockets.machine.iter().map(|root| (root, true)))
        .chain(sockets.masters.iter().map(|root| (root, false)));
    let mut lines = Vec::new();
    for (index, (root, machine)) in roots.enumerate() {
        let root = named(root, format!("U{index}"));
        let beneath = format!("(remote unix-socket (subpath {root}))");
        lines.push(if machine && !except.is_empty() {
            format!("(deny network-outbound (require-all {beneath}{except}))")
        } else {
            format!("(deny network-outbound {beneath})")
        });
        if sockets.links {
            lines.push(if machine && !homed.is_empty() {
                format!("(deny file-link (require-all (subpath {root}){homed}))")
            } else {
                format!("(deny file-link (subpath {root}))")
            });
        }
    }
    lines
}

/// What a path carved out, or granted again beneath a carve-out, is said with (`_DENY`,
/// `_KEEP`, `_READ`, `_WRITE`).
const DENY: &str = "(deny file-read* file-write* process-exec {})";
const KEEP: &str = "(deny file-write* {})";
const READ: &str = "(allow file-read* process-exec {})";
const WRITE: &str = "(allow file-read* file-write* process-exec {})";

/// The profile for exactly these paths and port, and the parameters the paths are named by
/// (`Profile.rules`). Named by parameter rather than written into the profile, so that a path
/// holding a quote or a backslash is a path rather than the end of a string.
///
/// What is carved out beneath a grant -- `keep` kept to reading, `deny` kept out of reach -- is
/// said after the grants, shallowest first, since a later rule in a profile wins over an
/// earlier one: so a path's level is that of the deepest path named above it, as a fence reads
/// it, and a path granted again beneath a carve-out is said again after it. Each carve-out is
/// named as given and as it resolves, which can only deny more. None may be taken from its
/// name, nor may any directory on the way down to it, nor may anything be made at any of their
/// names where it is missing.
pub fn rules(
    read: &[String],
    write: &[String],
    keep: &[String],
    deny: &[String],
    port: Option<u16>,
) -> (String, Vec<(String, String)>) {
    rules_with_terminals(read, write, keep, deny, port, &[])
}

/// Like [`rules`], with `own_terminals` naming the turn's own inherited `/dev/ttysNNN` paths
/// allowed after the terminal deny rule.
pub fn rules_with_terminals(
    read: &[String],
    write: &[String],
    keep: &[String],
    deny: &[String],
    port: Option<u16>,
    own_terminals: &[String],
) -> (String, Vec<(String, String)>) {
    let mut params = Vec::new();
    let mut named = |paths: &[String], prefix: &str| -> Vec<String> {
        paths
            .iter()
            .enumerate()
            .map(|(index, path)| {
                params.push((format!("{prefix}{index}"), path.clone()));
                format!("(param \"{prefix}{index}\")")
            })
            .collect()
    };
    let (read_held, write_held) = (held(read, false), held(write, false));
    let reading = named(&read_held, "R");
    let writing = named(&write_held, "W");
    let mut lines: Vec<String> = vec![
        "(version 1)".into(),
        "(allow default)".into(),
        "(deny file-read* file-write* process-exec)".into(),
        "(allow file-read-metadata)".into(),
        "(allow file-read-data (literal \"/\"))".into(),
    ];
    if !reading.is_empty() {
        let beneath = joined(&reading, "subpath");
        lines.push(format!("(allow file-read* process-exec {beneath})"));
    }
    if !writing.is_empty() {
        let beneath = joined(&writing, "subpath");
        let itself = joined(&writing, "literal");
        lines.push(format!(
            "(allow file-read* file-write* process-exec {beneath})"
        ));
        lines.push(format!(
            "(deny file-write-create (require-all (vnode-type SYMLINK) (require-any {itself})))"
        ));
        // A swap (`renamex_np`) is checked against what each name holds before it, so a
        // directory is never taken from its name, by a swap or otherwise.
        lines.push(format!(
            "(deny file-write-unlink (require-all (vnode-type DIRECTORY) (require-any {itself})))"
        ));
    }
    lines.extend(carved(read, write, keep, deny, &mut named));
    if !machine_dev(write_held.iter().map(String::as_str), &read_held) {
        lines.push(format!(
            "(deny file-read* file-write* (regex #\"{TERMINALS}\"))"
        ));
    }
    let mut seen_ttys = HashSet::new();
    let mut tty_index = 0usize;
    for path in own_terminals {
        let one = normal(path);
        if is_ttys(&one) && seen_ttys.insert(one.clone()) {
            let name = format!("T{tty_index}");
            tty_index += 1;
            params.push((name.clone(), one));
            lines.push(format!(
                "(allow file-read* file-write* (literal (param \"{name}\")))"
            ));
        }
    }
    if let Some(port) = port {
        lines.push("(deny network*)".into());
        lines.push(format!(
            "(allow network-outbound (remote tcp \"localhost:{port}\"))"
        ));
        lines.push("(allow network-inbound (local tcp \"localhost:*\"))".into());
        lines.push("(allow network* (local unix-socket) (remote unix-socket))".into());
        lines.push(format!(
            "(deny network-outbound (remote unix-socket (path-literal \"{RESOLVER}\")))"
        ));
    }
    (lines.join("\n"), params)
}

/// The rules that carve `keep` and `deny` out of the grants said before them (`_carved`).
///
/// Each carve-out, and each grant beneath one said again after it, shallowest first -- a
/// carve-out before a grant at the same path, which the grant then wins -- and then what holds
/// every carve-out at its name: neither it nor a directory on the way down to it taken from its
/// name, nor any entry a lookup of it passes through, each link and each directory a link leads
/// into ([`crate::fence::ways`]), and nothing made at any of them that is missing.
fn carved(
    read: &[String],
    write: &[String],
    keep: &[String],
    deny: &[String],
    named: &mut impl FnMut(&[String], &str) -> Vec<String>,
) -> Vec<String> {
    let (deny, keep) = (places(deny, true), places(keep, true));
    let cuts: Vec<&Place> = deny.iter().chain(&keep).collect();
    if cuts.is_empty() {
        return Vec::new();
    }
    let beneath = |one: &Place| cuts.iter().any(|cut| one.is.is_under(&cut.is));
    let again = |paths: &[String]| places(paths, false).into_iter().filter(beneath);
    let mut said: Vec<(&Place, u8, &str)> = Vec::new();
    let (read, write): (Vec<Place>, Vec<Place>) = (again(read).collect(), again(write).collect());
    for (all, order, rule) in [
        (&deny, 0, DENY),
        (&keep, 0, KEEP),
        (&read, 1, READ),
        (&write, 1, WRITE),
    ] {
        said.extend(all.iter().map(|one| (one, order, rule)));
    }
    said.sort_by_key(|(place, again, _)| (place.is.depth(), *again));
    let mut lines: Vec<String> = said
        .iter()
        .enumerate()
        .map(|(index, (place, _, rule))| {
            let param = named(std::slice::from_ref(&place.at), &format!("C{index}_"));
            rule.replace("{}", &format!("(subpath {})", param[0]))
        })
        .collect();
    let mut ways: Vec<String> = Vec::new();
    for path in cuts.iter().map(|cut| &cut.at) {
        let walked = crate::fence::ways::walk(path)
            .into_iter()
            .map(|step| step.at);
        for one in above(path).into_iter().chain([path.clone()]).chain(walked) {
            let is = Judged::of(&one).at().to_owned();
            for one in [is, one] {
                if !ways.contains(&one) {
                    ways.push(one);
                }
            }
        }
    }
    let held_at = joined(&named(&ways, "A"), "literal");
    lines.push("(allow file-read-metadata)".into());
    lines.push(format!("(deny file-write-unlink (require-any {held_at}))"));
    // Nothing made there either -- a directory moved in among it, as Seatbelt is taken to judge
    // a rename where it lands: where a carve-out, or a directory on the way to one, is missing,
    // a program could otherwise make it, links and all, and lead the carve-out where it chose.
    lines.push(format!("(deny file-write-create (require-any {held_at}))"));
    // A root written again beneath a carve-out is held at its name as every one is.
    let again: Vec<String> = said
        .iter()
        .filter(|(_, _, rule)| *rule == WRITE)
        .map(|(place, _, _)| place.at.clone())
        .collect();
    if !again.is_empty() {
        let itself = joined(&named(&again, "G"), "literal");
        lines.push(format!(
            "(deny file-write-create (require-all (vnode-type SYMLINK) (require-any {itself})))"
        ));
        lines.push(format!(
            "(deny file-write-unlink (require-all (vnode-type DIRECTORY) (require-any {itself})))"
        ));
    }
    lines
}

/// Every directory a path is beneath, but `/` (`_above`).
fn above(path: &str) -> Vec<String> {
    let names: Vec<&str> = path
        .split('/')
        .filter(|one| !one.is_empty() && *one != ".")
        .collect();
    (1..names.len())
        .map(|index| format!("/{}", names[..index].join("/")))
        .collect()
}

fn joined(params: &[String], kind: &str) -> String {
    params
        .iter()
        .map(|one| format!("({kind} {one})"))
        .collect::<Vec<_>>()
        .join(" ")
}

/// A path the profile names, and the one the system judges it by, which says how deep its rule is.
struct Place {
    at: String,
    is: Judged,
}

/// Each path as the system judges it and, where `resolved`, as given (normalised) and as the
/// kernel resolves it too, either form of an accent in it alike, each once, in order (`_held`).
/// What is `resolved` is what is kept, and is said in each way there is ([`Judged::forms`]).
fn places(paths: &[String], resolved: bool) -> Vec<Place> {
    let mut seen = HashSet::new();
    let mut out = Vec::new();
    for path in paths {
        let is = Judged::of(&normal(path));
        let led = resolved.then(|| Judged::of(&realpath(is.at())));
        for is in std::iter::once(is).chain(led) {
            let said = resolved.then(|| is.said().to_owned());
            for at in is.forms(resolved).into_iter().chain(said) {
                if seen.insert(at.clone()) {
                    out.push(Place { at, is: is.clone() });
                }
            }
        }
    }
    out
}

/// What [`places`] names.
fn held(paths: &[String], resolved: bool) -> Vec<String> {
    let places = places(paths, resolved).into_iter();
    places.map(|one| one.at).collect()
}

/// A path normalised lexically, always absolute, as `os.sep + normpath(path).lstrip(os.sep)`.
fn normal(path: &str) -> String {
    let mut parts: Vec<&str> = Vec::new();
    let absolute = path.starts_with('/');
    for name in path.split('/') {
        match name {
            "" | "." => {}
            ".." => {
                if parts.last().is_some_and(|last| *last != "..") {
                    parts.pop();
                } else if !absolute {
                    parts.push("..");
                }
            }
            name => parts.push(name),
        }
    }
    format!("/{}", parts.join("/"))
}

/// A path with every link resolved as far as it exists, as `os.path.realpath` (non-strict)
/// resolves it, step for step: a name that cannot be looked at is kept as written, and a link
/// met again while it is still being resolved -- a loop -- is kept as the link's own path.
pub fn realpath(path: &str) -> String {
    /// One part still to resolve, or the mark that the link before it has been.
    enum Part {
        Name(String),
        Resolved(String),
    }
    let mut rest: Vec<Part> = path
        .split('/')
        .rev()
        .map(|n| Part::Name(n.into()))
        .collect();
    let mut at = if path.starts_with('/') {
        "/".to_owned()
    } else {
        std::env::current_dir().map_or_else(|_| "/".to_owned(), |d| d.to_string_lossy().into())
    };
    let mut seen: HashMap<String, Option<String>> = HashMap::new();
    while let Some(part) = rest.pop() {
        let name = match part {
            Part::Resolved(link) => {
                seen.insert(link, Some(at.clone()));
                continue;
            }
            Part::Name(name) => name,
        };
        if name.is_empty() || name == "." {
            continue;
        }
        if name == ".." {
            at.truncate(at.rfind('/').unwrap_or(0));
            if at.is_empty() {
                at.push('/');
            }
            continue;
        }
        let next = if at == "/" {
            format!("/{name}")
        } else {
            format!("{at}/{name}")
        };
        match std::fs::symlink_metadata(&next) {
            Ok(meta) if meta.file_type().is_symlink() => {}
            _ => {
                at = next;
                continue;
            }
        }
        if let Some(known) = seen.get(&next) {
            // Resolved already, or a loop: kept as the link's own path.
            at = known.clone().unwrap_or(next);
            continue;
        }
        let Ok(target) = std::fs::read_link(&next) else {
            at = next;
            continue;
        };
        let target = target.to_string_lossy().into_owned();
        if target.starts_with('/') {
            at = "/".to_owned();
        }
        seen.insert(next.clone(), None);
        rest.push(Part::Resolved(next));
        rest.extend(target.split('/').rev().map(|n| Part::Name(n.into())));
    }
    at
}

/// The per-user cache's `mds` directory, as reached through every link above it, where it is
/// not itself a link (`_seatbelted`'s `security`). None off a Mac.
pub fn security() -> Option<String> {
    let cache = confstr(DARWIN_USER_CACHE_DIR)?;
    let mds = Path::new(&cache).join("mds");
    if mds.is_symlink() {
        return None;
    }
    Some(format!("{}/mds", realpath(&cache).trim_end_matches('/')))
}

#[cfg(target_os = "macos")]
fn confstr(name: i32) -> Option<String> {
    let size = unsafe { libc::confstr(name, std::ptr::null_mut(), 0) };
    if size == 0 {
        return None;
    }
    let mut buf = vec![0u8; size];
    // SAFETY: `buf` holds `size` bytes, which is what `confstr` was asked to fill.
    let wrote = unsafe { libc::confstr(name, buf.as_mut_ptr().cast(), size) };
    if wrote == 0 || wrote > size {
        return None;
    }
    let end = buf.iter().position(|&b| b == 0).unwrap_or(buf.len());
    let said = String::from_utf8(buf[..end].to_vec()).ok()?;
    (!said.is_empty()).then_some(said)
}

#[cfg(not(target_os = "macos"))]
fn confstr(_: i32) -> Option<String> {
    None
}

/// The `/usr/bin/sandbox-exec` command line running `argv` inside `fence`, kept from
/// `sockets` (`Profile.command`): `sandbox-exec -DNAME=PATH ... -p PROFILE -- PROGRAM ARGS...`.
pub fn command(
    fence: &Fence,
    port: Option<u16>,
    sockets: &Sockets,
    argv: &[OsString],
) -> Vec<OsString> {
    command_with_terminals(fence, port, sockets, &[], argv)
}

/// Like [`command`], also allowing the turn's own inherited `/dev/ttysNNN` paths in
/// `own_terminals` after the terminal deny rule.
pub fn command_with_terminals(
    fence: &Fence,
    port: Option<u16>,
    sockets: &Sockets,
    own_terminals: &[String],
    argv: &[OsString],
) -> Vec<OsString> {
    let (profile, params) = profile_with_terminals(fence, port, sockets, own_terminals);
    let mut line: Vec<OsString> = vec![SANDBOX_EXEC.into()];
    line.extend(
        params
            .into_iter()
            .map(|(name, value)| format!("-D{name}={value}").into()),
    );
    line.push("-p".into());
    line.push(profile.into());
    line.push("--".into());
    line.extend(argv.iter().cloned());
    line
}

/// Whether `sandbox-exec` works here, asked once (`available`): a process already inside a
/// sandbox cannot apply another, so it is run once with a profile allowing everything.
pub fn able() -> Able {
    let ok = available();
    Able { fs: ok, net: ok }
}

/// Whether a profile can be applied here at all, asked once and remembered.
pub fn available() -> bool {
    static AVAILABLE: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *AVAILABLE.get_or_init(probe)
}

fn probe() -> bool {
    compiles("")
}

/// Whether a profile allowing everything but `rules` applies here, asked of `sandbox-exec`.
#[cfg(target_os = "macos")]
fn compiles(rules: &str) -> bool {
    use std::process::{Command, Stdio};
    use std::time::{Duration, Instant};

    let profile = format!("(version 1)(allow default){rules}");
    let Ok(mut child) = Command::new(SANDBOX_EXEC)
        .args(["-p", &profile, "/usr/bin/true"])
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
    else {
        return false;
    };
    let deadline = Instant::now() + Duration::from_secs(30);
    loop {
        match child.try_wait() {
            Ok(Some(status)) => return status.success(),
            Ok(None) if Instant::now() < deadline => {
                std::thread::sleep(Duration::from_millis(10));
            }
            _ => {
                let _ = child.kill();
                let _ = child.wait();
                return false;
            }
        }
    }
}

#[cfg(not(target_os = "macos"))]
fn compiles(_: &str) -> bool {
    false
}
