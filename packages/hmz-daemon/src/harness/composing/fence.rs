//! What a program and all it starts may reach: the `Fence` of the coganchor controller, drawn from
//! the permission of a session.
//!
//! Drawn as coganchor draws one from the same rules, which it does itself for the machine of a
//! session's work. What Humanize keeps to itself is carved out by the controller, once it is
//! asked whether this machine can hold it.

use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::paths::{depth, real, text, under};
use crate::coganchor::fence as anchor;
use crate::wire::Fault;
use crate::wire::harness::{Access, ErrorKind, Permission, Preset};

/// What any program needs to read to run at all.
#[cfg(not(target_os = "macos"))]
const SYSTEM: &[&str] = &[
    "/usr",
    "/bin",
    "/sbin",
    "/lib",
    "/lib32",
    "/lib64",
    "/libx32",
    "/etc/ssl",
    "/etc/ca-certificates",
    "/etc/pki",
    "/etc/resolv.conf",
    "/etc/hosts",
    "/etc/host.conf",
    "/etc/gai.conf",
    "/etc/nsswitch.conf",
    "/etc/passwd",
    "/etc/group",
    "/etc/localtime",
    "/etc/timezone",
    "/etc/os-release",
    "/etc/ld.so.cache",
    "/etc/ld.so.conf",
    "/etc/ld.so.conf.d",
    "/etc/alternatives",
    "/sys",
];
#[cfg(target_os = "macos")]
const SYSTEM: &[&str] = &[
    "/usr",
    "/bin",
    "/sbin",
    "/System",
    "/private/var/select",
    "/private/var/db/timezone",
    XCODE_SELECT,
    "/Library/Developer/CommandLineTools",
    "/Library/Preferences/com.apple.dt.Xcode.plist",
    "/Applications/Xcode.app",
    "/etc/ssl",
    "/etc/resolv.conf",
    "/etc/hosts",
    "/etc/services",
    "/etc/protocols",
    "/etc/passwd",
    "/etc/group",
    "/etc/shells",
    "/etc/localtime",
];

/// The link `xcode-select` keeps to the developer directory it chose.
#[cfg(target_os = "macos")]
const XCODE_SELECT: &str = "/private/var/db/xcode_select_link";

/// What any program needs to write to run at all.
#[cfg(not(target_os = "macos"))]
const DEVICES: &[&str] = &[
    "/dev/null",
    "/dev/zero",
    "/dev/full",
    "/dev/random",
    "/dev/urandom",
    "/dev/tty",
    "/dev/pts",
    "/dev/ptmx",
    "/dev/shm",
    "/proc",
];
#[cfg(target_os = "macos")]
const DEVICES: &[&str] = &[
    "/dev/null",
    "/dev/zero",
    "/dev/random",
    "/dev/urandom",
    "/dev/tty",
    "/dev/ptmx",
    "/dev/fd",
    "/dev/dtracehelper",
];

/// The nodes a program reaches accelerators by, there or not.
const ACCELERATORS: [&str; 3] = ["/dev/dri", "/dev/kfd", "/dev/infiniband"];

const EVERYWHERE: &str = "/";
/// Where a home is that is not known.
const NOWHERE: &str = "/~";

/// The controller's own keys, each path absolute and normal.
///
/// A path grants all beneath it: `read` to be read, listed and run, `write` to be changed as
/// well. Beneath them `keep` holds one to reading and `deny` keeps one out of reach. Of a grant
/// and a carve-out the deeper decides, and at one depth the grant.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct Fence {
    #[serde(default)]
    pub read: Vec<String>,
    #[serde(default)]
    pub write: Vec<String>,
    #[serde(default)]
    pub keep: Vec<String>,
    #[serde(default)]
    pub deny: Vec<String>,
    /// Whether every host may be reached. Those in `hosts` may be, either way.
    pub online: bool,
    #[serde(default)]
    pub hosts: Vec<String>,
    /// The temporary directory of what it holds.
    #[serde(default)]
    pub tmp: String,
    /// The rules it was drawn from, for another machine to draw it from again.
    #[serde(default)]
    pub drawn: Vec<(String, Access)>,
    /// The ports of this machine that may be listened on.
    #[serde(default)]
    pub listen: Vec<u16>,
    /// What of `write` the rules ask for.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub requested: Vec<String>,
    /// The temporary directories every program of the machine has.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub temporary: Vec<String>,
    /// What else of this machine is Humanize's own.
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub private: Vec<String>,
    /// Where copies of credentials are kept for what it holds to read.
    #[serde(default, skip_serializing_if = "String::is_empty")]
    pub stage: String,
}

/// What of this machine a fence is drawn by.
#[derive(Debug, Clone)]
pub struct Machine {
    /// The home of the user, where that is known.
    pub home: Option<PathBuf>,
    /// The temporary directories, by each name each has.
    temporary: Vec<String>,
    /// What this process's user may change: everything, but for root, who is held to less.
    theirs: Vec<String>,
}

impl Machine {
    pub fn known() -> Self {
        Self::of(nix::unistd::geteuid().is_root())
    }

    pub fn temporary(&self) -> &[String] {
        &self.temporary
    }

    /// The home of the user. Refused where that is not known: what a permission says of it could
    /// not be held.
    pub fn home(&self) -> Result<&Path, Fault> {
        self.home.as_deref().ok_or_else(|| {
            let why = "the home of the user of this machine is not known, and what is in it could \
                       not be held to its permission";
            ErrorKind::HarnessSandboxed.fault(why)
        })
    }

    /// The same, as root here or as anybody else.
    pub fn of(is_root: bool) -> Self {
        let own = std::env::var_os("TMPDIR").map(PathBuf::from);
        let own = own.filter(|one| one.is_absolute());
        let named = ["/tmp", "/var/tmp"]
            .map(PathBuf::from)
            .into_iter()
            .chain(own);
        let spelled = named.flat_map(|one| [text(&one), text(&real(&one))]);
        let mut temporary = Vec::new();
        for one in spelled.flatten() {
            if !temporary.contains(&one) {
                temporary.push(one);
            }
        }
        let theirs = match is_root {
            true => {
                let runtime = "/run/user/0".to_owned();
                temporary.iter().cloned().chain([runtime]).collect()
            }
            false => vec![EVERYWHERE.to_owned()],
        };
        Self {
            home: crate::places::home(),
            temporary,
            theirs,
        }
    }
}

/// A permission as rules, of which the last that holds a path decides it.
pub fn rules(permission: &Permission) -> Result<Vec<(String, Access)>, Fault> {
    let preset: &[_] = match permission.preset {
        Preset::ReadOnly => &[("/", Access::Read)],
        Preset::WorkspaceWrite => &[("/", Access::Read), (".", Access::Write)],
        Preset::DangerFullAccess => &[("/", Access::Write)],
    };
    let preset = preset
        .iter()
        .map(|(path, access)| Ok(((*path).to_owned(), *access)));
    let own = permission.granular.iter().flatten();
    let own = own.map(|one| match crate::flow::permission::tidied(&one.path) {
        Ok(path) => Ok((path, one.access)),
        Err(why) => Err(ErrorKind::InvalidParams.fault(why)),
    });
    preset.chain(own).collect()
}

/// A fence of these rules alone as another machine is to draw it, on its own paths.
pub fn there(rules: &[(String, Access)], online: bool) -> anchor::Fence {
    let rules = rules.iter().map(|(path, access)| {
        let access = match access {
            Access::None => anchor::Access::None,
            Access::Read => anchor::Access::Read,
            Access::Write => anchor::Access::Write,
        };
        (path.clone(), access)
    });
    anchor::Fence {
        rules: rules.collect(),
        online,
        hosts: Vec::new(),
    }
}

/// The rules that a later one does not take away wherever a session works and whatever its user's
/// home is: one of everything, or one at or above the same path said from the same place.
fn standing(rules: &[(String, Access)]) -> impl Iterator<Item = &(String, Access)> {
    rules.iter().enumerate().filter_map(|(at, one)| {
        let mut later = rules[at + 1..].iter();
        let is_gone = later.any(|(over, _)| over == EVERYWHERE || under(&one.0, over));
        (!is_gone).then_some(one)
    })
}

/// Whether what these rules come to holds nothing on any machine, whoever its user is there.
pub fn holds_nothing(rules: &[(String, Access)], online: bool) -> bool {
    let writes = |one: &(String, Access)| one.1 == Access::Write;
    online && standing(rules).all(writes) && standing(rules).any(|one| one.0 == EVERYWHERE)
}

/// Whether rules of a session that works at `/` come to nothing on any machine.
pub fn is_open_at_root(rules: &[(String, Access)], online: bool) -> bool {
    // What a home is there is not known, and no rule may lean on it.
    let laid = laid(rules, EVERYWHERE, NOWHERE);
    let writes = laid.iter().all(|one| one.1 == Access::Write);
    online && writes && deepest(&laid, EVERYWHERE) == Access::Write
}

fn once<T: PartialEq>(all: &mut Vec<T>) {
    let mut kept = Vec::with_capacity(all.len());
    for one in all.drain(..) {
        if !kept.contains(&one) {
            kept.push(one);
        }
    }
    *all = kept;
}

/// The access of the deepest path that holds this one.
fn deepest(laid: &[(String, Access)], path: &str) -> Access {
    let over = laid.iter().filter(|(one, _)| under(path, one));
    let found = over.max_by_key(|(one, _)| depth(one));
    found.map_or(Access::None, |one| one.1)
}

/// Where each rule lands: a later one takes away what is at or beneath it.
fn laid(rules: &[(String, Access)], at: &str, home: &str) -> Vec<(String, Access)> {
    let mut laid: Vec<(String, Access)> = Vec::new();
    for (path, access) in rules {
        let (head, rest) = path.split_once('/').unwrap_or((path, ""));
        let root = match head {
            "~" => home,
            "." => at,
            _ => EVERYWHERE,
        };
        let path = Path::new(root).join(rest);
        // No rule holds a `..`, and both roots are normal.
        let path = path.to_string_lossy();
        let path = match path.trim_end_matches('/') {
            "" => EVERYWHERE,
            path => path,
        };
        laid.retain(|(one, _)| !under(one, path));
        laid.push((path.to_owned(), *access));
    }
    laid
}

impl Fence {
    /// What rules come to where a session works, with the least any program needs besides.
    pub fn of(
        rules: Vec<(String, Access)>,
        online: bool,
        at: &Path,
        hosts: Vec<String>,
        machine: &Machine,
    ) -> Result<Self, Fault> {
        let is_named = rules.iter().any(|one| one.0.starts_with('~'));
        let home = match &machine.home {
            // By no name that one could have.
            None if !is_named => NOWHERE.to_owned(),
            _ => text(machine.home()?)?,
        };
        let at = text(at)?;
        let laid_out = laid(&rules, &at, &home);
        let works = deepest(&laid_out, &at) == Access::Write;
        let mut writes = Vec::new();
        if works {
            writes.push(at.clone());
            writes.extend(machine.temporary.iter().cloned());
        }
        // The home as itself, and not as what the work is in.
        let users = rules.iter().filter(|one| !one.0.starts_with('.'));
        let users: Vec<_> = users.cloned().collect();
        let writes_home = |rules: &[_]| deepest(&laid(rules, &at, &home), &home) == Access::Write;
        if writes_home(&rules) && writes_home(&users) {
            writes.extend(machine.theirs.iter().cloned());
        }
        let mut fence = Self {
            online,
            hosts,
            requested: if works { vec![at] } else { Vec::new() },
            temporary: machine.temporary.clone(),
            drawn: rules,
            ..Self::default()
        };
        fence.grants(&[], &writes);
        fence.rules(laid_out);
        let system = SYSTEM.iter().map(|one| (*one).to_owned());
        let reads: Vec<_> = system.chain(developer()).collect();
        let devices = DEVICES.iter().map(|one| (*one).to_owned());
        let writes: Vec<_> = devices.chain(accelerators()).collect();
        fence.grants(&reads, &writes);
        Ok(fence)
    }

    /// Holds each path that rules land on to its access, the shallowest first: what is wider than
    /// it has by then is granted, and what is narrower carved out.
    fn rules(&mut self, mut laid: Vec<(String, Access)>) {
        laid.sort_by_key(|(path, _)| depth(path));
        for (path, access) in laid {
            let has = self.level(&path);
            match access {
                Access::Write => {
                    self.requested.push(path.clone());
                    self.grants(&[], &[path]);
                }
                Access::Read if has == Access::None => self.grants(&[path], &[]),
                // Written at that very path, which nothing carved out there takes back.
                _ if self.write.contains(&path) => {}
                Access::Read if has == Access::Write => self.keep.push(path),
                Access::None if has != Access::None => self.deny.push(path),
                _ => {}
            }
            self.settles();
        }
    }

    fn settles(&mut self) {
        for all in [
            &mut self.read,
            &mut self.write,
            &mut self.keep,
            &mut self.deny,
            &mut self.hosts,
            &mut self.requested,
        ] {
            once(all);
        }
        once(&mut self.listen);
        self.read.retain(|one| !self.write.contains(one));
        self.keep.retain(|one| !self.deny.contains(one));
    }

    /// Lets more through, whatever is carved out above it.
    pub fn grants(&mut self, read: &[String], write: &[String]) {
        self.read.extend_from_slice(read);
        self.write.extend_from_slice(write);
        self.settles();
    }

    /// Holds these to reading.
    pub fn keeps(&mut self, all: &[String]) {
        self.keep.extend_from_slice(all);
    }

    /// Lets more hosts be reached, and more ports of this machine be listened on.
    pub fn reaches(&mut self, hosts: &[String], listen: &[i64]) {
        self.hosts.extend_from_slice(hosts);
        let ports = listen.iter().filter_map(|one| u16::try_from(*one).ok());
        self.listen.extend(ports);
        self.settles();
    }

    /// How much of a path it grants, with no link of it followed.
    pub fn level(&self, path: &str) -> Access {
        let given = [
            (&self.deny, false, 0),
            (&self.keep, false, 1),
            (&self.read, true, 1),
            (&self.write, true, 2),
        ];
        let over = given.iter().flat_map(|(roots, grants, level)| {
            let over = roots.iter().filter(|root| under(path, root));
            over.map(|root| (depth(root), *grants, *level))
        });
        let mut over: Vec<(usize, bool, u8)> = over.collect();
        over.sort_unstable();
        let level = over.into_iter().fold(0, |level, (_, grants, given)| {
            if grants {
                given.max(level)
            } else {
                given.min(level)
            }
        });
        [Access::None, Access::Read, Access::Write][usize::from(level)]
    }

    /// Whether it holds nothing at all here.
    pub fn is_open(&self) -> bool {
        let is_whole = self.write.iter().any(|one| one == EVERYWHERE);
        self.online && is_whole && self.keep.is_empty() && self.deny.is_empty()
    }

    /// As the controller takes it, and answers it.
    pub fn told(&self) -> Value {
        serde_json::to_value(self).unwrap_or_default()
    }
}

/// The nodes of the accelerators here.
fn accelerators() -> Vec<String> {
    let all = std::fs::read_dir("/dev").into_iter().flatten().flatten();
    let names = all.filter_map(|one| one.file_name().into_string().ok());
    let nvidia = names.filter(|name| name.starts_with("nvidia"));
    let mut nodes: Vec<_> = nvidia.map(|name| format!("/dev/{name}")).collect();
    nodes.sort();
    nodes.extend(ACCELERATORS.map(str::to_owned));
    nodes
}

/// The developer directory chosen on a Mac: the whole app of one that is in an app.
#[cfg(target_os = "macos")]
fn developer() -> Vec<String> {
    let chosen = Path::new(XCODE_SELECT).canonicalize().ok();
    let chosen = chosen.and_then(|one| text(&one).ok());
    let chosen = chosen.filter(|one| !SYSTEM.iter().any(|root| under(one, root)));
    let whole = chosen.map(|one| match one.split_once(".app/") {
        Some((app, _)) => format!("{app}.app"),
        None => one,
    });
    whole.into_iter().collect()
}

#[cfg(not(target_os = "macos"))]
fn developer() -> Vec<String> {
    Vec::new()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-HRNDRV-050: what a later rule takes away holds nothing, where it does so
    /// on every machine.
    #[test]
    fn a_permission_holds_nothing_by_the_rules_that_stand() {
        use Access::{None as Never, Read, Write};
        type Rules<'a> = &'a [(&'a str, Access)];
        let table: [(Rules, bool); 12] = [
            (&[("/", Write)], true),
            (&[("/", Read), ("/", Write)], true),
            (&[("/", Read), (".", Write), ("/", Write)], true),
            (&[("/", Write), ("~/.ssh", Never), ("/", Write)], true),
            (&[("/", Write), ("/srv/a", Never), ("/srv", Write)], true),
            (&[("/", Write), ("~/.ssh", Never), ("~", Write)], true),
            (&[("/", Write), ("~/.ssh", Never)], false),
            // Where the home is, and where it works, is not known.
            (&[("/", Write), ("~/.ssh", Never), ("/home", Write)], false),
            (&[("/", Write), ("./a", Never), ("~", Write)], false),
            (&[("/", Write), ("/srv", Never), ("/srv/a", Write)], false),
            (&[("/", Read), (".", Write)], false),
            (&[(".", Write)], false),
        ];
        for (rules, is_free) in table {
            let rules = rules.iter().map(|one| (one.0.to_owned(), one.1));
            let rules: Vec<_> = rules.collect();
            assert_eq!(holds_nothing(&rules, true), is_free, "{rules:?}");
            assert!(!holds_nothing(&rules, false));
        }
    }

    /// Where no home of the user's is known, what a permission says of one is
    /// refused and never drawn anywhere else. One that says nothing of it is held as ever.
    #[test]
    fn a_home_that_is_not_known_is_not_guessed() {
        let known = Machine::of(false);
        let unknown = Machine {
            home: None,
            ..known.clone()
        };
        let draws = |machine: &Machine, own: &[(&str, Access)]| {
            let preset = [("/", Access::Read), (".", Access::Write)];
            let rules = preset.iter().chain(own);
            let rules = rules.map(|(path, access)| ((*path).to_owned(), *access));
            Fence::of(rules.collect(), true, Path::new("/w"), Vec::new(), machine)
        };
        for rule in [("~/.ssh", Access::None), ("~", Access::Write)] {
            assert!(draws(&known, &[rule]).is_ok());
            let refused = draws(&unknown, &[rule]).unwrap_err();
            assert_eq!(refused.kind(), "HarnessSandboxed");
        }
        for own in [&[][..], &[("/srv", Access::None)]] {
            assert_eq!(draws(&unknown, own).unwrap(), draws(&known, own).unwrap());
        }
        let state = ["~/.x".to_owned()];
        let placed = |machine| super::super::install::placed(&state, machine);
        assert_eq!(placed(&unknown).unwrap_err().kind(), "HarnessSandboxed");
        assert_eq!(
            placed(&known).unwrap(),
            [known.home.clone().unwrap().join(".x")]
        );
    }
}
