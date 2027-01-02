//! Humanize's stores on the machine putting up the wall. The controller
//! returns this same decision to helpers acting on the program's behalf.
//!
//! One enumeration names them ([`stores`]): each store's kind and the path the environment of
//! whoever asks names it at, with nothing made and no link followed. A fence protects what it
//! names ([`Fence::protection`]), what a backend reserves, masks or withdraws being the fence's
//! own decision; the cog acting outside a fence for the program in it keeps clear of every one
//! ([`Outside`]). The same protection keeps the machine's crash stores out of a fence's wider
//! grants ([`CRASHES`]).

use std::cell::OnceCell;
use std::collections::{BTreeMap, BTreeSet};
use std::ffi::OsString;
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use serde::Deserialize;

use super::judged::{Judged, Levels};
use super::policy::{Judging, PROC, absolute, spelled, spelled_under};
use super::seatbelt::realpath;
use super::{Backend, Fence, Prepared, Sandbox, bubblewrap, seat, ways, wrap};
use crate::transport::{road, ship};

/// Where a machine keeps what crashed processes leave behind: their core dumps, as
/// `systemd-coredump`, apport, ABRT and macOS keep them, and the system journal, which records
/// crashes too. Not Humanize's own: a fence keeps them out of reach without refusing a grant of
/// one (`Fence::withhold`).
pub(crate) const CRASHES: &[&str] = &[
    "/var/lib/systemd/coredump",
    "/var/log/journal",
    "/run/log/journal",
    "/var/crash",
    "/var/lib/apport/coredump",
    "/var/spool/abrt",
    "/cores",
];

/// The catalogue of stores (`private.json`): the names of each kind's stores in a directory
/// of that kind, `.` for the whole directory.
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Stores {
    config: Vec<String>,
    data: Vec<String>,
    state: Vec<String>,
    cache: Vec<String>,
    machine: Vec<String>,
    former: Vec<String>,
    home: Vec<String>,
    macos: Vec<String>,
}

static STORES: LazyLock<Stores> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../hmz/coganchor/fence/private.json"))
        .expect("the bundled list of private stores")
});

/// What a store is, as the catalogue names its kinds.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Kind {
    Config,
    Data,
    State,
    Cache,
    Machine,
    /// An earlier release's home (`~/.hmz`, `HUMANIZE_HOME`).
    Former,
    /// What an earlier release kept beneath the home itself.
    Home,
    Macos,
}

impl Kind {
    /// The names of its stores in a directory of its kind, as the catalogue lists them.
    fn names(self) -> &'static [String] {
        let stores: &'static Stores = &STORES;
        match self {
            Kind::Config => &stores.config,
            Kind::Data => &stores.data,
            Kind::State => &stores.state,
            Kind::Cache => &stores.cache,
            Kind::Machine => &stores.machine,
            Kind::Former => &stores.former,
            Kind::Home => &stores.home,
            Kind::Macos => &stores.macos,
        }
    }

    /// An earlier release's: protected only where a grant could plant or reach it.
    fn legacy(self) -> bool {
        matches!(self, Kind::Former | Kind::Home)
    }
}

/// One of Humanize's stores: its kind, and the path an environment names it at.
#[derive(Clone, Debug)]
pub(crate) struct Store {
    pub(crate) kind: Kind,
    /// The directory of its kind it is in, as the environment names that.
    root: PathBuf,
    /// Its name there, as the catalogue gives it: `.` for the whole directory.
    name: &'static str,
    /// Whether it is the cache a target keeps the build running here in, apart from the
    /// user's own (`cache=` of an `exec://` target).
    shipped: bool,
}

impl Store {
    /// Where it is, as named: no link followed.
    pub(crate) fn path(&self) -> PathBuf {
        if self.whole() {
            self.root.clone()
        } else {
            self.root.join(self.name)
        }
    }

    /// Whether it is a whole directory of its kind, rather than an entry named in one.
    fn whole(&self) -> bool {
        self.name == "."
    }

    /// `why` this store refuses a grant, said of the shipped cache as what to change there.
    fn refusing(&self, why: io::Error) -> io::Error {
        if !self.shipped || !why.get_ref().is_some_and(|inner| inner.is::<Refused>()) {
            return why;
        }
        io::Error::new(
            why.kind(),
            format!(
                "{why}: it is the cache this target keeps its coganchor in (cache= of an \
                 exec:// target); give the target a cache directory that only Humanize uses"
            ),
        )
    }
}

/// Where Humanize's own stores on this machine are, as places no fence lets a program change,
/// which [`Fence::lead`] takes no link in, nor the first link on the way to one, for one such a
/// program could have made.
///
/// # Errors
/// Where a store cannot be placed.
pub(crate) fn guarded() -> io::Result<Vec<String>> {
    guarded_by(&stores(|name| seat::var_os(name))?)
}

/// The paths of `stores`, made absolute, each as the system judges it.
fn guarded_by(stores: &[Store]) -> io::Result<Vec<String>> {
    stores
        .iter()
        .map(|store| {
            let at = absolute(as_text(&store.path())?);
            Ok(Judged::of(&at).at().to_owned())
        })
        .collect()
}

/// Every store of Humanize's on this machine, in the catalogue's order, each with its kind and
/// the path the environment `var` names it at: a turn's where one is held, this process's own
/// otherwise. Nothing is made and no link followed; the machine directories are placed by both
/// environments ([`machines_in`]).
pub(crate) fn stores(var: impl Fn(&str) -> Option<OsString>) -> io::Result<Vec<Store>> {
    let home = PathBuf::from(wrap::home_in(&var));
    let xdg = |variable: &str, default: &str| {
        var(variable)
            .filter(|base| Path::new(base).is_absolute())
            .map_or_else(|| home.join(default), PathBuf::from)
            .join("hmz")
    };
    let cache = xdg("XDG_CACHE_HOME", ".cache");
    // Each directory of a kind, and whether it is the shipped cache.
    let mut places = vec![
        (Kind::Config, xdg("XDG_CONFIG_HOME", ".config"), false),
        (Kind::Data, xdg("XDG_DATA_HOME", ".local/share"), false),
        (Kind::State, xdg("XDG_STATE_HOME", ".local/state"), false),
    ];
    if let Some(shipped) = shipped(&cache, &home)? {
        places.push((Kind::Cache, shipped, true));
    }
    places.push((Kind::Cache, cache, false));
    places.extend(
        machines_in(&var)
            .into_iter()
            .map(|at| (Kind::Machine, at, false)),
    );
    places.push((Kind::Former, home.join(".hmz"), false));
    if let Some(old) = var("HUMANIZE_HOME").filter(|old| !old.is_empty()) {
        places.push((Kind::Former, PathBuf::from(old), false));
    }
    places.push((Kind::Home, home.clone(), false));
    if cfg!(target_os = "macos") {
        places.push((Kind::Macos, home, false));
    }
    Ok(places
        .into_iter()
        .flat_map(|(kind, root, shipped)| {
            kind.names().iter().map(move |name| Store {
                kind,
                root: root.clone(),
                name,
                shipped,
            })
        })
        .collect())
}

/// The directory the build running here is in, where a target keeps it apart from the user's
/// `cache` (`cache=` of an `exec://` target): a private directory of this user's, never a
/// shared directory, `/` or the user's `home` just because the build runs there.
fn shipped(cache: &Path, home: &Path) -> io::Result<Option<PathBuf>> {
    let Ok(exe) = ship::my_path() else {
        return Ok(None);
    };
    let Some(dir) = exe
        .parent()
        .filter(|_| ship::shipped_digest(&exe).is_some())
    else {
        return Ok(None);
    };
    let apart = dir != cache
        && dir != Path::new("/")
        && dir != home
        && dir != Path::new(&realpath(&absolute(as_text(home)?)));
    Ok((apart && road::private_directory(dir)?).then(|| dir.to_path_buf()))
}

/// Whether this program is a build Humanize shipped to a machine it reaches, rather than one
/// installed otherwise, as on the machine Humanize runs on or for a `tcp://` target's anchor: a
/// `coganchor-<digest>`, as a target's cache names each build, whose digest is that of what it
/// is (a test build's name holds another hash).
fn reached() -> bool {
    ship::my_path().is_ok_and(|me| {
        ship::shipped_digest(&me)
            .is_some_and(|named| ship::digest(&me).is_ok_and(|held| held == named))
    })
}

/// Each write Landlock withdrew, and the first store it was withdrawn to protect: one beneath it,
/// or one whose way an entry beneath it is on ([`ways`]).
pub(crate) type Withdrawn = BTreeMap<String, String>;

/// Where each path a fence names leads: every link followed, and a tail that is not there yet
/// resolved through its nearest existing ancestor ([`realpath`]); a read, as its fence reads it
/// (`read`, from [`Fence::lead`]). Bubblewrap mounts a grant where it leads and Landlock opens
/// one following its links, so every store is judged there, as resolved once when the fence is
/// protected. Procfs is held as named: `/proc/self` would lead to this process, not the fenced
/// one. With them, each path as the system judges it, as it is compared.
struct Leads {
    to: BTreeMap<String, String>,
    judging: Judging,
}

impl Leads {
    fn of(fence: &Fence, read: &BTreeMap<String, String>) -> Leads {
        let tmp = (!fence.tmp.is_empty()).then_some(&fence.tmp);
        let led = |path: &String| {
            let real = read.get(path).cloned().unwrap_or_else(|| realpath(path));
            let held = if spelled_under(&real, PROC) {
                path
            } else {
                &real
            };
            (path.clone(), held.clone())
        };
        Leads {
            to: fence
                .read
                .iter()
                .chain(&fence.write)
                .chain(&fence.keep)
                .chain(&fence.deny)
                .chain(tmp)
                .map(led)
                .collect(),
            judging: Judging::default(),
        }
    }

    /// Where a path the fence names leads; any other path, such as a store, as it is.
    fn to<'a>(&'a self, path: &'a str) -> &'a str {
        self.to.get(path).map_or(path, String::as_str)
    }

    /// Whether `path` is `root`, or beneath it, as the system judges the two.
    fn under(&self, path: &str, root: &str) -> bool {
        self.judging.is_under(path, root)
    }

    /// Whether `path` is beneath `root`, as it is named or where it leads.
    fn holds(&self, root: &str, path: &str) -> bool {
        self.under(path, root) || self.under(path, self.to(root))
    }
}

/// A grant the protection refuses: one at a private store, or one leading to it (`led`), or
/// into it from outside it.
#[derive(Debug)]
struct Refused {
    grant: String,
    led: String,
}

impl std::fmt::Display for Refused {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        write!(f, "{}: cannot grant a private Humanize store", self.grant)?;
        if self.led != self.grant {
            write!(f, ": it leads to {}", self.led)?;
        }
        Ok(())
    }
}

impl std::error::Error for Refused {}

fn as_text(path: &Path) -> io::Result<&str> {
    path.to_str()
        .ok_or_else(|| io::Error::other("a private path is not UTF-8"))
}

/// Whether a machine directory is at `path`: links, foreign directories and
/// non-directories are none, and are skipped without resolving them. Only the
/// active location needs a mount point when still absent.
fn machine_root(path: &Path, active: bool) -> bool {
    match path.symlink_metadata() {
        Ok(m) => m.is_dir() && m.uid() == nix::unistd::getuid().as_raw(),
        Err(why) => active && why.kind() == io::ErrorKind::NotFound,
    }
}

/// The cog, this turn and a simultaneous login or cron job can each
/// have a different runtime directory: of a process whose environment `var` reads, beside
/// this process's own. One that is a link is where it leads ([`road::runtime`]), as it is to
/// whoever makes the machine directory in it.
pub(crate) fn machines_in(var: impl Fn(&str) -> Option<OsString>) -> BTreeSet<PathBuf> {
    let uid = nix::unistd::getuid().as_raw();
    let mut found = BTreeSet::new();
    let current = road::machine_path();
    for base in [var("XDG_RUNTIME_DIR"), std::env::var_os("XDG_RUNTIME_DIR")]
        .into_iter()
        .flatten()
        .filter_map(|said| road::runtime(said.into()))
    {
        let path = base.join("hmz");
        if machine_root(&path, true) {
            found.insert(path);
        }
    }
    if let Some(standard) = road::runtime(format!("/run/user/{uid}").into())
        && machine_root(&standard.join("hmz"), false)
    {
        found.insert(standard.join("hmz"));
    }
    let temps = road::temporary_candidates(&var)
        .chain(road::temporary_candidates(|key| std::env::var_os(key)));
    for base in temps.map(PathBuf::from) {
        let path = base.join(format!("hmz-{uid}"));
        if base.is_absolute() && machine_root(&path, path == current) {
            found.insert(path);
        }
    }
    found
}

/// [`road::masters`], and each that is there wherever [`machines_in`] looks: another process of the
/// user's keeps its own by an environment of its own.
pub(crate) fn masters_in(var: impl Fn(&str) -> Option<OsString>) -> Vec<PathBuf> {
    let own = |name: &str| std::env::var_os(name);
    let uid = nix::unistd::getuid().as_raw();
    let runtimes = [var("XDG_RUNTIME_DIR"), own("XDG_RUNTIME_DIR")];
    let under = (runtimes.into_iter().flatten())
        .chain([format!("/run/user/{uid}").into()])
        .chain(road::temporary_candidates(&var))
        .chain(road::temporary_candidates(own));
    let mut found = road::masters();
    for one in under.filter_map(|under| road::master_there(Path::new(&under))) {
        if !found.contains(&one) {
            found.push(one);
        }
    }
    found
}

impl Fence {
    /// Check the kernel before considering Landlock, even for a pinned backend.
    pub(crate) fn prepared(&self, asked: Sandbox) -> Result<(Prepared, Self, Withdrawn), String> {
        self.prepared_as(asked, true)
    }

    /// [`Fence::prepared`], for a fence whose program could be held by another backend
    /// (`switchable`) or not: a supervised agent's, which Landlock alone walls in on Linux, is
    /// refused, where it is, without bubblewrap named as a way.
    pub(crate) fn prepared_as(
        &self,
        asked: Sandbox,
        switchable: bool,
    ) -> Result<(Prepared, Self, Withdrawn), String> {
        let backend = wrap::required(!self.online, "program", asked)?;
        let method = match backend {
            Backend::Landlock => return self.landlock_or_mask(asked, switchable),
            Backend::Seatbelt => Prepared::Seatbelt,
            Backend::Bwrap => Prepared::Bwrap,
        };
        let held = self.protected(backend).map_err(|why| spelled(&why))?;
        Ok((method, held, Withdrawn::new()))
    }

    /// The temporary directories of this fence, which its workdir writes where it is written:
    /// those it names (`temporary`, drawn where its rules were), those a fence drawn here would
    /// ([`super::policy::temporary`]) and the one the turn's environment names, each as named
    /// and where it leads.
    pub(crate) fn temporaries(&self) -> Vec<String> {
        let named = seat::var_os("TMPDIR")
            .map(|said| said.to_string_lossy().into_owned())
            .filter(|said| said.starts_with('/'));
        let mut held: Vec<String> = Vec::new();
        for one in (self.temporary.iter().cloned())
            .chain(super::policy::temporary())
            .chain(named)
        {
            for each in [realpath(&one), one] {
                if !held.contains(&each) {
                    held.push(each);
                }
            }
        }
        held
    }

    /// Landlock is available. Prefer a working mask if a write would be lost, a directory cannot be
    /// listed, the fence's program would open no pseudo-terminal, or a write no rule asked for
    /// would be taken apart around more than it keeps. Never retry a program, and never one whose
    /// shared temporary directory Landlock would take the write of ([`Fence::temporaries_lost`]).
    fn landlock_or_mask(
        &self,
        asked: Sandbox,
        switchable: bool,
    ) -> Result<(Prepared, Self, Withdrawn), String> {
        let (held, withdrawn) = self
            .protection(Backend::Landlock)
            .map_err(|why| spelled(&why))?;
        let expanded = wrap::walled(&held);
        // Bubblewrap can hold what Landlock cannot list, and what is kept to reading beneath a
        // write the rules did not ask for -- a program's own state around its program -- without
        // taking that write apart, which would leave it no new entries; but no backend holds a
        // carve-out beneath what is not a directory. Why it is not holding it, where auto tried it.
        #[cfg(not(target_os = "linux"))]
        let tried: Option<&str> = None;
        #[cfg(target_os = "linux")]
        let tried = if asked == Sandbox::Auto
            && (!withdrawn.is_empty()
                || expanded
                    .as_ref()
                    .is_ok_and(|(_, terminals)| terminals.withheld_from(&held))
                || expanded
                    .as_ref()
                    .is_ok_and(|((_, granted), _)| !held.apart(granted).is_empty())
                || expanded
                    .as_ref()
                    .is_err_and(|why| super::policy::errno_of(why) != Some(libc::ENOTDIR)))
        {
            let reason = if !bubblewrap::available(!self.online) {
                let here = bubblewrap::refused(!self.online)
                    .map(|why| format!("; here, {why}"))
                    .unwrap_or_default();
                format!("Auto checked bubblewrap, but it is unavailable for this permission{here}.")
            } else if let Ok(masked) = self.protected(Backend::Bwrap)
                && bubblewrap::fits(&masked)
            {
                return Ok((Prepared::Bwrap, masked, Withdrawn::new()));
            } else {
                "Auto tried bubblewrap, but it could not put up this fence.".to_owned()
            };
            if let Err(why) = &expanded {
                return Err(format!("{}. {reason}", spelled(why)));
            }
            Some(reason)
        } else {
            None
        };
        let (grants, terminals) = expanded.map_err(|why| {
            let message = spelled(&why);
            if switchable
                && asked == Sandbox::Landlock
                && why.kind() == io::ErrorKind::PermissionDenied
            {
                format!("{message}. Try bubblewrap if you cannot list this directory.")
            } else {
                message
            }
        })?;
        if let Some(why) = self.temporaries_lost(&withdrawn, switchable && tried.is_none()) {
            return Err(match tried {
                Some(reason) => format!("{why} {reason}"),
                None => why,
            });
        }
        Ok((Prepared::Landlock(grants, terminals), held, withdrawn))
    }

    pub(crate) fn protected(&self, backend: Backend) -> io::Result<Self> {
        self.protection(backend).map(|(held, _)| held)
    }

    /// This fence protected for Landlock alone (a supervised turn's walls), refused where that
    /// would take the write of a shared temporary directory ([`Fence::temporaries_lost`]).
    #[cfg_attr(not(target_os = "linux"), allow(dead_code))]
    pub(crate) fn landlocked(&self) -> io::Result<Self> {
        let (held, withdrawn) = self.protection(Backend::Landlock)?;
        match self.temporaries_lost(&withdrawn, false) {
            Some(why) => Err(io::Error::new(io::ErrorKind::PermissionDenied, why)),
            None => Ok(held),
        }
    }

    /// Why Landlock alone cannot hold this fence: where it withdrew (`withdrawn`) the write of
    /// a temporary directory the fence grants -- one holding a store of Humanize's, such as the
    /// machine directory a process with no `XDG_RUNTIME_DIR` makes there -- a program writing
    /// there by name would be refused, so the fence is refused instead, saying why and what to
    /// change, by what each store is. Never by a build Humanize shipped to a machine it reaches
    /// ([`reached`]), which keeps its own stores where it must (a container's `/tmp`): there the
    /// withdrawal is told as every other is. Anywhere else that can be changed.
    /// Bubblewrap is named among the ways where `bubblewrap` (the backend was pinned, and could
    /// be another), and as a way only where the agent is not walled in by Landlock alone. None
    /// where no such write is lost.
    fn temporaries_lost(&self, withdrawn: &Withdrawn, bubblewrap: bool) -> Option<String> {
        if withdrawn.is_empty() {
            return None;
        }
        // Each withdrawal by where its grant leads too, so another name for one is one.
        let shared = self.temporaries();
        let lost: Vec<(&String, &String)> = withdrawn
            .iter()
            .filter(|(root, _)| shared.contains(root) || shared.contains(&realpath(root)))
            .collect();
        if lost.is_empty() || reached() {
            return None;
        }
        let roots = lost
            .iter()
            .map(|(root, _)| root.as_str())
            .collect::<Vec<_>>()
            .join(" and ");
        let catalogue = stores(|name| seat::var_os(name)).unwrap_or_default();
        let ours = road::machine_path();
        let same = |store: &str, path: &Path| {
            path == Path::new(store) || realpath(&path.to_string_lossy()) == store
        };
        let (mut said, mut machines, mut held) = (Vec::new(), false, false);
        for (root, store) in &lost {
            // What the store is, as the catalogue found it: never told from its path.
            if !catalogue
                .iter()
                .any(|one| one.kind == Kind::Machine && same(store, &one.path()))
            {
                said.push(format!(
                    "Landlock cannot keep {root} writable for the agent while it keeps out \
                     {store}, which Humanize keeps out of every fence: keep it outside {root}."
                ));
                continue;
            }
            machines = true;
            said.push(format!(
                "Landlock cannot keep {root} writable for the agent while it keeps out \
                 Humanize's machine directory {store}."
            ));
            if same(store, &ours) {
                // Removing it would only have the next Humanize make it again.
                held = true;
            } else {
                let quoted =
                    String::from_utf8_lossy(&road::shell_quote(store.as_bytes())).into_owned();
                said.push(format!(
                    "Stop every Humanize process that uses it, remote jobs included, and keep \
                     them from starting again; if it is no longer needed, look through it and \
                     remove it with rm -ri -- {quoted}."
                ));
            }
        }
        if held {
            let ours = ours.to_string_lossy();
            let named = std::env::var("XDG_RUNTIME_DIR")
                .ok()
                .filter(|run| spelled_under(&ours, run) || spelled_under(&ours, &realpath(run)));
            said.push(match named {
                Some(run) => format!(
                    "This Humanize keeps it there because XDG_RUNTIME_DIR names {run}, which \
                     lies inside {roots}: set it to the same private directory outside {roots} \
                     for every Humanize process on this machine, and start them again."
                ),
                None => format!(
                    "This Humanize keeps it there because XDG_RUNTIME_DIR names no directory \
                     of yours: set it to the same private directory outside {roots} for every \
                     Humanize process on this machine, and start them again."
                ),
            });
        } else if machines {
            said.push(format!(
                "Set XDG_RUNTIME_DIR to the same private directory outside {roots} for every \
                 Humanize process on this machine."
            ));
        }
        let mut said = said.join(" ");
        if bubblewrap {
            said.push_str(&format!(
                " Where bubblewrap can hold the agent, sandbox.backend = \"bwrap\" keeps the rest \
                 of {roots} writable."
            ));
        }
        Some(said)
    }

    /// The writes the rules did not ask for -- each one the fence grants whatever its rules,
    /// such as a program's own state -- that Landlock, granting `granted` in place of what this
    /// fence writes, takes apart around what is kept to reading beneath them, each with the
    /// first path it keeps there: those that hold more than what is kept, entries of their own
    /// that Landlock grants one by one, leaving the write to take none new. That is the conflict
    /// between keeping a program to reading and writing the state around it which `auto` moves
    /// to bubblewrap, and what a fence Landlock holds anyway is said to cost (`fence.able`'s
    /// `apart`). A fence drawn path by path asked for every write it has.
    #[cfg(target_os = "linux")]
    pub(crate) fn apart(&self, granted: &[String]) -> Withdrawn {
        let asked = if self.drawn.is_empty() {
            &self.write
        } else {
            &self.requested
        };
        let mut apart = Withdrawn::new();
        for root in &self.write {
            if asked.iter().any(|one| spelled_under(root, one))
                || !(granted.iter()).any(|one| spelled_under(one, root) && one != root)
            {
                continue;
            }
            if let Some(kept) = self
                .keep
                .iter()
                .find(|kept| spelled_under(kept, root) && *kept != root)
            {
                apart.insert(root.clone(), kept.clone());
            }
        }
        apart
    }

    fn protection(&self, backend: Backend) -> io::Result<(Self, Withdrawn)> {
        let mut withdrawn = Withdrawn::new();
        if self.open() {
            return Ok((self.clone(), withdrawn));
        }
        let drawn = self.judged()?;
        let stores = stores(|name| seat::var_os(name))?;
        let guarded = guarded_by(&stores)?;
        // A read is granted where it leads only through links no program this fence holds
        // could have made ([`Fence::lead`]); one that leads through any other is not granted at
        // all, neither as named nor where it led.
        let mut read = BTreeMap::new();
        let mut trusted = drawn.clone();
        trusted.read.retain(|one| {
            drawn
                .lead(one, &guarded)
                .map(|to| read.insert(one.clone(), to))
                .is_some()
        });
        let this = &trusted;
        let mut held = trusted.clone();
        let mut leads = Leads::of(this, &read);
        let led = this.led(&leads);
        let reaching = [this, &led].map(|one| leads.judging.levels(one));
        // Caller-supplied paths never authorize mkdir. These include the
        // SDK's existing private stores and the user's original machine.
        for path in &this.private {
            held.exclude(path, &realpath(path), backend, &leads, &mut withdrawn)?;
        }
        // A name that steps back with `..` over a link, now or once a program has made one,
        // leads where its tidied name does not, by a way no lookup of that name walks: refused
        // before any store is made.
        for store in &stores {
            let path = store.path();
            if path
                .components()
                .any(|one| one == std::path::Component::ParentDir)
            {
                return Err(io::Error::new(
                    io::ErrorKind::PermissionDenied,
                    format!(
                        "{}: a private Humanize store is named with '..', which a link before \
                         it would lead elsewhere; name it without '..'",
                        path.display()
                    ),
                ));
            }
        }
        // Whole directories cover new and atomically replaced files too.
        // Named entries beneath them also protect links to external files.
        for store in stores {
            let path = store.path();
            let named = as_text(&path)?;
            // A relative name taken against the working directory held for this thread, as
            // every lookup of it below is: the program's, where a helper stands for it.
            let at = Judged::of(&absolute(named)).at().to_owned();
            let legacy = store.kind.legacy();
            // As named, or through a grant whose links lead above it.
            let reaches = |write: bool| {
                let [named, led] = &reaching;
                let (is, real) = (Judged::of(&at), Judged::of(&realpath(&at)));
                named.allows(&is, write) || led.allows(&is, write) || led.allows(&real, write)
            };
            let real = match Path::new(&at).canonicalize() {
                Ok(real) => as_text(&real)?.to_owned(),
                Err(why) if why.kind() != io::ErrorKind::NotFound => return Err(why),
                // Read-only grants cannot plant a missing legacy store.
                Err(_) if legacy && backend != Backend::Seatbelt && !reaches(true) => continue,
                // Seatbelt holds a place at its name, which a program could make under another
                // name the volume takes for the same entry. So a store a fenced program could
                // make is made, with every directory on its way, before the profile is drawn: a
                // place that is there cannot be made again, under any name. Judged by the fence
                // as carved so far: the catalogue lists a store before the entries named in it,
                // which are not made.
                Err(_) if backend == Backend::Seatbelt => {
                    let led = held.led(&leads);
                    let could_make = |at: &str| held.could_make(at, &led, &leads);
                    if could_make(&at)?.is_some() {
                        let made = bubblewrap::made(&held, &led, &at, false)?
                            .unwrap_or_else(|| realpath(&at));
                        // Made where it leads, it may still lie past a missing name a program
                        // could make: one that a link's target steps back over with `..`.
                        if let Some(missing) = could_make(&at)? {
                            return Err(io::Error::new(
                                io::ErrorKind::PermissionDenied,
                                format!(
                                    "{missing}: missing on the way to {at}, a private Humanize \
                                     store, where a fenced program could make it, and Humanize \
                                     could not make it"
                                ),
                            ));
                        }
                        made
                    } else {
                        realpath(&at)
                    }
                }
                // Landlock makes nothing: it withdraws each write that holds a store, or an entry
                // on its way ([`Fence::hold_ways`]).
                Err(_) if backend != Backend::Bwrap => realpath(&at),
                // Mount over directories only. Never seed an empty settings,
                // history or sign-in file. The containing store hides those.
                Err(_) if (store.whole() || legacy) && reaches(false) => {
                    let Some(reserved) = bubblewrap::reserve(this, &led, &at, legacy)? else {
                        continue;
                    };
                    reserved
                }
                Err(_) => continue,
            };
            // Where a grant holds the shipped cache itself, say what it is and what to change.
            held.exclude(&at, &real, backend, &leads, &mut withdrawn)
                .map_err(|why| store.refusing(why))?;
        }
        // And the way to each, and to each path kept private: made or not, reached or not.
        let ways: Vec<String> = this.private.iter().chain(&guarded).cloned().collect();
        held.hold_ways(&ways, backend, &leads, &mut withdrawn)?;
        held.withhold(CRASHES, &leads)?;
        // A write Landlock withdrew to a read is read where it leads only as any read is.
        let withdrawn_reads: Vec<String> = held
            .read
            .iter()
            .filter(|one| this.write.contains(one) && !this.read.contains(one))
            .cloned()
            .collect();
        for root in withdrawn_reads {
            match this.lead(&root, &guarded) {
                Some(to) => {
                    leads.to.insert(root, to);
                }
                None => held.read.retain(|one| *one != root),
            }
        }
        Ok((held.with_leads(&leads).judged()?, withdrawn))
    }

    /// Keep each of `crashes` out of this fence, whatever its rules say: each that is a
    /// directory this user may search, and so whose files a fenced program could open. A grant
    /// at it or inside it, as named or where it leads, is dropped, and it is carved out of every
    /// grant above it, as named or where the grant's links lead; so what a fence reaches never
    /// depends on whether its rules name one. Unlike a store of Humanize's, it refuses no grant
    /// and withdraws no write that holds it.
    ///
    /// # Errors
    /// `PermissionDenied` where the fence's scratch, which it writes whatever its grants say,
    /// would hold one or lie inside one: the scratch it names, as named or where it leads, or,
    /// where it names none, the temporary directory a scratch is made in.
    fn withhold(&mut self, crashes: &[&str], leads: &Leads) -> io::Result<()> {
        use nix::unistd::{AccessFlags, access};

        let made = self.tmp.is_empty();
        let base = if made {
            std::env::temp_dir().to_string_lossy().into_owned()
        } else {
            self.tmp.clone()
        };
        let scratch = [realpath(&base), leads.to(&base).to_owned(), base];
        for at in crashes {
            if !Path::new(at).is_dir() || access(*at, AccessFlags::X_OK).is_err() {
                continue;
            }
            let real = realpath(at);
            let store = [*at, real.as_str()];
            let overlaps = |tmp: &String| {
                store
                    .iter()
                    .any(|one| leads.under(tmp, one) || (!made && leads.under(one, tmp)))
            };
            if let Some(tmp) = scratch.iter().find(|tmp| overlaps(tmp)) {
                return Err(io::Error::new(
                    io::ErrorKind::PermissionDenied,
                    format!(
                        "{at}: the fence's scratch cannot overlap a crash store, and {tmp} does; \
                         give the fence a scratch, or set TMPDIR to a directory, outside it"
                    ),
                ));
            }
            let inside = |grant: &String| {
                store
                    .iter()
                    .any(|one| leads.under(grant, one) || leads.under(leads.to(grant), one))
            };
            self.read.retain(|grant| !inside(grant));
            self.write.retain(|grant| !inside(grant));
            let led = leads.judging.levels(&self.led(leads));
            for path in store {
                let is = leads.judging.is(path);
                let reached =
                    leads.judging.levels(self).allows(&is, false) || led.allows(&is, false);
                if reached && !self.deny.iter().any(|one| one == path) {
                    self.deny.push(path.to_owned());
                }
            }
        }
        Ok(())
    }

    /// This fence with every path where it leads.
    fn led(&self, leads: &Leads) -> Fence {
        let to = |paths: &[String]| paths.iter().map(|one| leads.to(one).to_owned()).collect();
        Fence {
            read: to(&self.read),
            write: to(&self.write),
            keep: to(&self.keep),
            deny: to(&self.deny),
            tmp: leads.to(&self.tmp).to_owned(),
            ..self.clone()
        }
    }

    /// This fence with each read and carve-out also named where it led as it was judged.
    /// A backend grants a read only at a path that leads to itself, so a link changed since
    /// leads nowhere granted. Writes are reached from their names when the fence is put up,
    /// through no link a fenced program could have made ([`Fence::reach`]). Where a path kept
    /// to reading leads is carved out with it and never granted: a carve-out takes away and
    /// gives nothing.
    fn with_leads(mut self, leads: &Leads) -> Fence {
        let to = |paths: &[String]| -> Vec<String> {
            paths.iter().map(|one| leads.to(one).to_owned()).collect()
        };
        let (read, keep, deny) = (to(&self.read), to(&self.keep), to(&self.deny));
        self.read.extend(read);
        self.keep.extend(keep);
        self.deny.extend(deny);
        self.settled().expect("a fence protected keeps its rules")
    }

    /// Carve the store named `at`, which leads to `real`, out of this fence: judged where each
    /// grant leads (`leads`), and where its name does; under Seatbelt wherever it is. The way to
    /// it is held apart ([`Fence::hold_ways`]).
    fn exclude(
        &mut self,
        at: &str,
        real: &str,
        backend: Backend,
        leads: &Leads,
        withdrawn: &mut Withdrawn,
    ) -> io::Result<()> {
        let store = [at, real];
        let tmp = (!self.tmp.is_empty()).then_some(&self.tmp);
        let grants = self.read.iter().chain(&self.keep).chain(&self.write);
        // A grant at the store wins a tie. Only deeper grants named inside it are safe: one
        // that leads into it from outside could open another account's part of it.
        for grant in grants.chain(tmp) {
            let led = leads.to(grant);
            let is = leads.judging.is(grant);
            let store = store.map(|one| leads.judging.is(one));
            let inside = leads.under(led, real) && !store.iter().any(|one| is.is_granted_by(one));
            if store.contains(&is) || leads.judging.is(led) == store[1] || inside {
                return Err(io::Error::new(
                    io::ErrorKind::PermissionDenied,
                    Refused {
                        grant: grant.clone(),
                        led: led.to_owned(),
                    },
                ));
            }
        }
        if let Some(tmp) = tmp
            && store.iter().any(|one| leads.holds(tmp, one))
        {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                format!("{at}: a private Humanize store is inside the fence's scratch"),
            ));
        }
        if backend == Backend::Landlock {
            // A write that holds the store as it is named, or where it leads, wherever the
            // write itself leads: Landlock grants a write where it leads.
            self.write.retain(|root| {
                let cause = if leads.holds(root, at) {
                    at
                } else if leads.holds(root, real) {
                    real
                } else {
                    return true;
                };
                withdrawn
                    .entry(root.clone())
                    .or_insert_with(|| cause.to_owned());
                self.read.push(root.clone());
                false
            });
        }
        // Wherever a grant reaches it, as named or where its links lead -- and under Seatbelt
        // wherever it is, so that the profile holds the way to it as it holds every carve-out's.
        for path in store {
            let is = || leads.judging.is(path);
            let reached = |fence: &Fence| leads.judging.levels(fence).allows(&is(), false);
            if backend == Backend::Seatbelt || reached(self) || reached(&self.led(leads)) {
                self.deny.push(path.to_owned());
            }
        }
        Ok(())
    }

    /// The first name missing on the way to the missing place `at` ([`ways`]), where a program
    /// this fence holds could make it, under some name, in a directory it could change. `led` is
    /// this fence with every path where it leads.
    fn could_make(&self, at: &str, led: &Fence, leads: &Leads) -> io::Result<Option<String>> {
        let first = match ways::walk(at).pop() {
            Some(first) if Path::new(&first.at).symlink_metadata().is_err() => first.at,
            _ => return Ok(None),
        };
        let fences = [self, led].map(|one| (leads.judging.levels(one), &one.tmp));
        let changes = |path: &str| {
            let is = leads.judging.is(path);
            (fences.iter()).any(|(levels, tmp)| {
                levels.allows(&is, true) || !tmp.is_empty() && leads.under(path, tmp)
            })
        };
        Ok(bubblewrap::replaceable_by(&changes, Path::new(&first))?.then_some(first))
    }

    /// Hold the way to each of `places` -- Humanize's stores and the paths kept private -- every
    /// entry a lookup of one passes through, and the first name missing on it ([`ways`]): a
    /// program that could change one could move the place, or make it where it chose. Seatbelt
    /// holds the way to every carve-out at its names, and every store is one there
    /// ([`Fence::exclude`]). Landlock withdraws to a read a write that holds an entry on a way, as
    /// named or where it leads. Bubblewrap mounts each carve-out and pins the way to it
    /// ([`bubblewrap::carves`]): every directory above one, and a link on the way to one, which it
    /// refuses where the user could replace it. Any other entry holds only where this fence could
    /// change none of it.
    ///
    /// # Errors
    /// `PermissionDenied` where bubblewrap cannot hold a way, or a way passes the scratch under
    /// Landlock.
    fn hold_ways(
        &mut self,
        places: &[String],
        backend: Backend,
        leads: &Leads,
        withdrawn: &mut Withdrawn,
    ) -> io::Result<()> {
        match backend {
            Backend::Seatbelt => {}
            Backend::Landlock => {
                let tmp = (!self.tmp.is_empty()).then(|| self.tmp.clone());
                for at in places {
                    let way = ways::walk(at);
                    // A program writes its scratch, which no withdrawal takes from it: an entry
                    // of a way there refuses the fence, as a store there does.
                    if let Some(tmp) = &tmp
                        && let Some(step) = way.iter().find(|step| leads.holds(tmp, &step.at))
                    {
                        return Err(io::Error::new(
                            io::ErrorKind::PermissionDenied,
                            format!(
                                "{}: the way to {at}, a private Humanize store, passes the \
                                 fence's scratch",
                                step.at
                            ),
                        ));
                    }
                    self.write.retain(|root| {
                        if !way.iter().any(|step| leads.holds(root, &step.at)) {
                            return true;
                        }
                        withdrawn.entry(root.clone()).or_insert_with(|| at.clone());
                        self.read.push(root.clone());
                        false
                    });
                }
            }
            Backend::Bwrap => {
                let led = self.led(leads);
                // Each carve-out as named, where its links lead, and as resolved: an entry at one
                // is a mount, and one above one is pinned. One beneath it holds only as far as
                // this fence changes nothing there: a grant beneath a carve-out opens it again.
                let cuts: Vec<String> = self
                    .deny
                    .iter()
                    .chain(&self.keep)
                    .flat_map(|cut| [cut.clone(), leads.to(cut).to_owned(), realpath(cut)])
                    .collect();
                for at in places {
                    for step in ways::walk(at) {
                        let pinned = cuts.iter().any(|cut| spelled_under(cut, &step.at));
                        if !pinned && bubblewrap::replaceable(self, &led, Path::new(&step.at))? {
                            return Err(io::Error::new(
                                io::ErrorKind::PermissionDenied,
                                format!(
                                    "{}: bubblewrap cannot hold the way to {at}, a private \
                                     Humanize store: this fence could change it",
                                    step.at
                                ),
                            ));
                        }
                    }
                }
            }
        }
        Ok(())
    }
}

/// What the cog may do outside a fence for the program in it: a path judged where its links
/// lead, by the fence as [`seen`], and clear of Humanize's stores.
#[derive(Debug)]
pub(crate) struct Outside {
    levels: Levels,
    /// Every store, the caller's own among them, as named and where it leads; none where the
    /// fence is open.
    stores: Vec<Judged>,
}

/// `fence` as a path is judged where its links lead (`_within` in
/// `hmz/src/hmz/coganchor/agents/base.py`): every root also where it is reached
/// ([`Fence::reach`]), its scratch among what it writes, and every carve-out also where it
/// resolves, which can only keep out more.
fn seen(fence: &Fence) -> Fence {
    let levels = OnceCell::new();
    let reached = |roots: Vec<String>| -> Vec<String> {
        let led: Vec<String> = roots
            .iter()
            .filter_map(|root| fence.reach_by(root, false, &levels).ok())
            .map(|(_, at)| at)
            .collect();
        roots.into_iter().chain(led).collect()
    };
    let resolved = |cuts: &[String]| -> Vec<String> {
        cuts.iter()
            .cloned()
            .chain(cuts.iter().map(|cut| realpath(cut)))
            .collect()
    };
    let scratch = (!fence.tmp.is_empty()).then(|| fence.tmp.clone());
    Fence {
        read: reached(fence.read.clone()),
        write: reached(fence.write.iter().cloned().chain(scratch).collect()),
        keep: resolved(&fence.keep),
        deny: resolved(&fence.deny),
        ..fence.clone()
    }
}

impl Outside {
    /// `fence`, protected, as it reaches and resolves now, with the stores the environment
    /// held for this thread names.
    pub(crate) fn of(fence: &Fence) -> io::Result<Outside> {
        let mut stores = Vec::new();
        if !fence.open() {
            let named = fence.private.iter().map(PathBuf::from).chain(
                self::stores(|name| seat::var_os(name))?
                    .into_iter()
                    .map(|store| store.path()),
            );
            for path in named {
                let at = Judged::of(&absolute(as_text(&path)?));
                stores.push(Judged::of(&realpath(at.at())));
                stores.push(at);
            }
        }
        Ok(Outside {
            levels: seen(&fence.judged()?).levels(),
            stores,
        })
    }

    /// What the cog may do for a program it puts no walls of its own around: one walled in by
    /// nothing, or by bubblewrap, whose wall holds the cog beside the program as it holds the
    /// program. Judged as an open fence is, which names no store: the cog acts where the
    /// program could, but never on procfs, whose entries would be the cog's own.
    #[cfg(target_os = "linux")]
    pub(crate) fn unwalled() -> &'static Outside {
        static UNWALLED: LazyLock<Outside> = LazyLock::new(|| Outside {
            levels: Fence {
                write: vec!["/".into()],
                ..Fence::default()
            }
            .levels(),
            stores: Vec::new(),
        });
        &UNWALLED
    }

    /// Whether the cog may act at `at`, a path with every link in it followed: read it, or
    /// write it where `write`. `held` is what holds it open: the directory it is in, and the
    /// file to be read.
    pub(crate) fn allows(
        &self,
        at: &str,
        held: &[std::os::fd::BorrowedFd<'_>],
        write: bool,
    ) -> bool {
        use nix::sys::stat::{fstat, stat};
        let identity = super::policy::identity;
        // Each by device and inode, and whether it is on procfs; nothing that cannot be told.
        let Ok(held) = held
            .iter()
            .map(|fd| Ok((identity(&fstat(fd)?), on_proc(*fd)?)))
            .collect::<nix::Result<Vec<_>>>()
        else {
            return false;
        };
        let is = Judged::of(at);
        // Never a store, a directory on the way to one, or anything in a store's directory;
        // and nothing on procfs, whose entries are those of the process that reads them.
        self.levels.asked(&is) >= if write { 2 } else { 1 }
            && !spelled_under(at, PROC)
            && held.iter().all(|(_, proc)| !proc)
            && !self.stores.iter().any(|store| {
                store.is_under(&is)
                    || is.is_under(store) && is.depth() == store.depth() + 1
                    || match stat(store.at()) {
                        Ok(seen) => held.iter().any(|(one, _)| *one == identity(&seen)),
                        // One that cannot be looked at could be what is held.
                        Err(errno) => !matches!(errno, nix::Error::ENOENT | nix::Error::ENOTDIR),
                    }
            })
    }
}

/// Whether what `fd` holds is on procfs, as the file system it is on says.
#[cfg(target_os = "linux")]
fn on_proc(fd: std::os::fd::BorrowedFd<'_>) -> nix::Result<bool> {
    use nix::sys::statfs::{PROC_SUPER_MAGIC, fstatfs};
    Ok(fstatfs(fd)?.filesystem_type() == PROC_SUPER_MAGIC)
}

/// Whether what `fd` holds is on procfs: there is none here.
#[cfg(not(target_os = "linux"))]
fn on_proc(_: std::os::fd::BorrowedFd<'_>) -> nix::Result<bool> {
    Ok(false)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    #[cfg(target_os = "linux")]
    use std::os::fd::AsFd;
    #[cfg(target_os = "linux")]
    use std::os::unix::fs::{PermissionsExt, symlink};

    fn at(home: &Path) -> seat::Holding {
        held_at(home, home)
    }

    /// [`at`], with the turn's `TMPDIR` at `tmp`: for a home that is no temporary directory,
    /// as the one the turn names is ([`Fence::temporaries`]).
    fn held_at(home: &Path, tmp: &Path) -> seat::Holding {
        seat::hold(
            Some(vec![
                ("HOME".into(), home.as_os_str().to_owned()),
                ("XDG_RUNTIME_DIR".into(), home.as_os_str().to_owned()),
                ("TMPDIR".into(), tmp.as_os_str().to_owned()),
            ]),
            None,
        )
    }

    /// The ssh masters' directory of every place an environment names is found where it is there,
    /// and is looked for alone: none is made, and one that is a link is no master's.
    #[test]
    fn the_ssh_masters_an_environment_names_are_found_where_they_are() {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let named = format!("hmz-ssh-{}", nix::unistd::getuid());
        for dir in ["run", "tmp"] {
            fs::create_dir_all(root.join(dir).join(&named)).unwrap();
        }
        for dir in ["empty", "linked"] {
            fs::create_dir(root.join(dir)).unwrap();
        }
        std::os::unix::fs::symlink(root.join("tmp"), root.join("linked").join(&named)).unwrap();
        let found = |temp: &str| {
            masters_in(|name| match name {
                "XDG_RUNTIME_DIR" => Some(root.join("run").into()),
                "TMPDIR" => Some(root.join("tmp").into()),
                "TEMP" => Some(root.join(temp).into()),
                _ => None,
            })
        };
        for passed in ["empty", "linked"] {
            let found = found(passed);
            for dir in ["run", "tmp"] {
                assert!(found.contains(&root.join(dir).join(&named)), "{found:?}");
            }
            assert!(
                !found.contains(&root.join(passed).join(&named)),
                "{found:?}"
            );
        }
        assert!(!root.join("empty").join(&named).exists());
    }

    /// A crash store this user may search is out of every fence's reach, whatever its rules
    /// say: carved out of a grant above it, and a grant at it or inside it dropped, in a fence
    /// that reads everything and in one that reads only a path inside it. One this user cannot
    /// search is left to its permissions. Every one of this machine's that is so is out of the
    /// reach of a fence that reads everything.
    #[test]
    fn crash_stores_are_out_of_every_fences_reach() {
        use nix::unistd::{AccessFlags, access};
        use std::os::unix::fs::PermissionsExt;

        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let _held = at(&root);
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        for dir in ["dumps", "journal", "logs/mine", "shut"] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        fs::set_permissions(root.join("shut"), fs::Permissions::from_mode(0o600)).unwrap();
        let named = [
            path("dumps"),
            path("journal"),
            path("logs"),
            path("shut"),
            path("missing"),
        ];
        let crashes: Vec<&str> = named.iter().map(String::as_str).collect();
        let held = |rules: &[(String, &str)]| {
            let rules: Vec<(String, String)> = rules
                .iter()
                .map(|(rule, access)| (rule.clone(), (*access).to_owned()))
                .collect();
            let fence = Fence::of(&rules, true, "/w", "/h", "", &[], &[], &[]).unwrap();
            let mut held = fence.clone();
            held.withhold(&crashes, &Leads::of(&fence, &BTreeMap::new()))
                .unwrap();
            held
        };
        let wide = held(&[
            ("/".to_owned(), "read"),
            (path("journal"), "read"),
            (path("logs/mine"), "read"),
        ]);
        for inside in [
            "dumps/core",
            "journal/user.journal",
            "logs/mine/x",
            "logs/other",
        ] {
            assert!(!wide.allows(&path(inside), false), "{inside}");
        }
        assert!(wide.allows(&path("other"), false));
        let narrow = held(&[(path("logs/mine"), "read")]);
        assert!(!narrow.allows(&path("logs/mine/x"), false));
        // The scratch, which the fence writes whatever its grants say, never overlaps one.
        for tmp in [path("dumps/scratch"), root.to_string_lossy().into_owned()] {
            let mut scratched = Fence {
                tmp: tmp.clone(),
                ..Fence::default()
            };
            let leads = Leads::of(&scratched, &BTreeMap::new());
            let refused = scratched.withhold(&crashes, &leads).unwrap_err();
            assert_eq!(refused.kind(), io::ErrorKind::PermissionDenied, "{tmp}");
        }
        if !nix::unistd::geteuid().is_root() {
            assert!(wide.allows(&path("shut"), false));
        }
        fs::set_permissions(root.join("shut"), fs::Permissions::from_mode(0o700)).unwrap();

        let everything = Fence {
            read: vec!["/".into()],
            ..Fence::default()
        }
        .protected(Backend::Landlock)
        .unwrap();
        for crash in CRASHES {
            if Path::new(crash).is_dir() && access(*crash, AccessFlags::X_OK).is_ok() {
                assert!(!everything.allows(crash, false), "{crash}");
            }
        }
    }

    /// Landlock alone is refused where it would take the write of a temporary directory the
    /// fence grants -- here one holding a machine directory a process with no `XDG_RUNTIME_DIR`
    /// made -- whether the rules ask for that write or it comes with the workdir; the refusal
    /// names the store, how to remove it and what to set, and bubblewrap only where it could
    /// hold the fence. Every write it withdraws is told. A temporary directory the fence names
    /// as its own, which neither this process nor the turn names -- a caller's `TMPDIR` where
    /// it was drawn -- is refused the same way, and another name for one is that one.
    #[test]
    fn landlock_refuses_a_temporary_directory_it_would_take_the_write_of() {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        let uid = nix::unistd::getuid();
        let machine = path(&format!("tmp/hmz-{uid}"));
        for dir in ["home", "work", &format!("tmp/hmz-{uid}")] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        fs::create_dir_all(root.join("shared/cache")).unwrap();
        std::os::unix::fs::symlink(root.join("shared"), root.join("alias")).unwrap();
        let _held = seat::hold(
            Some(vec![
                ("HOME".into(), root.join("home").into_os_string()),
                ("TMPDIR".into(), root.join("tmp").into_os_string()),
                (
                    "XDG_CACHE_HOME".into(),
                    root.join("shared/cache").into_os_string(),
                ),
            ]),
            None,
        );
        let fence = Fence {
            read: vec!["/".to_owned()],
            write: vec![path("work"), path("tmp")],
            requested: vec![path("work")],
            ..Fence::default()
        };
        let (held, lost) = fence.protection(Backend::Landlock).unwrap();
        assert_eq!(lost.get(&path("tmp")), Some(&machine));
        assert!(!held.allows(&path("tmp/new"), true) && held.allows(&path("work/x"), true));
        let said = fence.temporaries_lost(&lost, true).unwrap();
        for part in [
            "machine directory",
            &format!("rm -ri -- {machine}"),
            "XDG_RUNTIME_DIR",
            "bwrap",
        ] {
            assert!(said.contains(part), "{part}: {said}");
        }
        let alone = fence.landlocked().unwrap_err();
        assert_eq!(alone.kind(), io::ErrorKind::PermissionDenied);
        assert!(!alone.to_string().contains("bwrap"), "{alone}");
        // Asked for by name, it is refused the same way.
        let asked = Fence {
            requested: vec![path("work"), path("tmp")],
            ..fence.clone()
        };
        let (_, told) = asked.protection(Backend::Landlock).unwrap();
        assert!(asked.temporaries_lost(&told, false).is_some());
        assert!(asked.landlocked().is_err());
        for write in ["shared", "alias"] {
            let named = Fence {
                write: vec![path("work"), path(write)],
                temporary: vec![path("shared")],
                ..fence.clone()
            };
            let (_, lost) = named.protection(Backend::Landlock).unwrap();
            assert!(
                named.temporaries_lost(&lost, false).is_some(),
                "{write}: {lost:?}"
            );
            let unnamed = Fence {
                temporary: Vec::new(),
                ..named
            };
            assert!(unnamed.temporaries_lost(&lost, false).is_none(), "{write}");
        }
    }

    /// What `auto` asks of a fence before it chooses Landlock: whether holding what it keeps to
    /// reading would take apart a write its rules did not ask for, around more than it keeps.
    #[cfg(target_os = "linux")]
    #[test]
    fn a_kept_path_beneath_a_write_no_rule_asked_for_is_one_landlock_would_take_apart() {
        let fence = |keep: &str, requested: &[&str]| Fence {
            write: vec!["/h/.cli".into(), "/h/work".into()],
            keep: vec![keep.into()],
            drawn: vec![(".".into(), "write".into())],
            requested: requested.iter().map(|one| (*one).to_owned()).collect(),
            ..Fence::default()
        };
        // What Landlock grants once it took `/h/.cli` apart: its other entries, or none.
        let state = ["/h/.cli/state.json".to_owned(), "/h/work".to_owned()];
        let bare = ["/h/work".to_owned()];
        assert_eq!(
            fence("/h/.cli/versions", &["/h/work"]).apart(&state),
            Withdrawn::from([("/h/.cli".to_owned(), "/h/.cli/versions".to_owned())])
        );
        assert!(
            fence("/h/.cli/versions", &["/h/work"])
                .apart(&bare)
                .is_empty()
        );
        assert!(
            fence("/h/work/notes", &["/h/work"])
                .apart(&state)
                .is_empty()
        );
        assert!(fence("/h/.cli/versions", &["/h"]).apart(&state).is_empty());
        assert!(fence("/elsewhere/kept", &[]).apart(&state).is_empty());
        let by_path = Fence {
            drawn: Vec::new(),
            ..fence("/h/.cli/versions", &[])
        };
        assert!(by_path.apart(&state).is_empty());
    }

    #[test]
    fn landlock_withdraws_containing_writes_but_keeps_independent_grants() {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path();
        let _held = at(home);
        let path = |name: &str| home.join(name).to_string_lossy().into_owned();
        let root = home.to_string_lossy().into_owned();
        let fence = Fence {
            write: vec![root.clone(), path("project"), path("hmz/tmp/mine")],
            requested: vec![root.clone(), path("project")],
            ..Fence::default()
        };
        let (held, lost) = fence.protection(Backend::Landlock).unwrap();
        assert_eq!(lost.get(&root), Some(&path(".config/hmz")));
        assert!(!held.allows(&path("existing"), true));
        assert!(held.allows(&path("existing"), false));
        assert!(!held.allows(&path(".local/share/hmz/secrets.json"), false));
        assert!(!held.allows(&path(".cache/hmz/archives/flow"), false));
        assert!(held.allows(&path("project/new"), true));
        assert!(held.allows(&path("hmz/tmp/mine/callback"), true));
        assert!(!held.allows(&path("hmz/tmp/other/callback"), false));
        assert!(
            fence
                .granting(&[path(".config/hmz")], &[], &[], &[])
                .protected(Backend::Landlock)
                .is_err()
        );
    }

    #[test]
    fn landlock_withdraws_a_write_whose_link_leads_above_a_store() {
        // Not under a temporary directory, which every fence counts as written.
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let home = fs::canonicalize(tmp.path()).unwrap();
        let elsewhere = tempfile::tempdir().unwrap();
        let _held = held_at(&home, elsewhere.path());
        let path = |name: &str| home.join(name).to_string_lossy().into_owned();
        fs::create_dir_all(home.join(".config/hmz")).unwrap();
        fs::write(home.join(".config/other"), "").unwrap();
        std::os::unix::fs::symlink(home.join(".config"), home.join("settings")).unwrap();
        let fence = Fence {
            write: vec![path("settings")],
            requested: vec![path("settings")],
            ..Fence::default()
        };
        let (held, lost) = fence.protection(Backend::Landlock).unwrap();
        assert_eq!(lost.get(&path("settings")), Some(&path(".config/hmz")));
        // Read where it led, around the store, and never through the link.
        assert_eq!(
            wrap::expanded(&held).unwrap(),
            (vec![path(".config/other")], vec![])
        );
        // A link a fenced program could have made, in what the fence writes, is withdrawn as
        // well, and then read nowhere it leads.
        fs::create_dir(home.join("work")).unwrap();
        std::os::unix::fs::symlink(home.join(".config"), home.join("work/settings")).unwrap();
        let planted = Fence {
            write: vec![path("work"), path("work/settings")],
            requested: vec![path("work/settings")],
            ..Fence::default()
        };
        let (held, lost) = planted.protection(Backend::Landlock).unwrap();
        assert_eq!(lost.get(&path("work/settings")), Some(&path(".config/hmz")));
        assert!(!held.allows(&path(".config/other"), false));
    }

    #[test]
    fn landlock_withdraws_a_write_that_leads_over_a_store_as_it_is_named() {
        // A data directory named through a link to another disk, and a write named through a
        // link to the directory that link is in.
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        for dir in ["home", "other", "data", "disk/xdg/hmz"] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        std::os::unix::fs::symlink(root.join("disk/xdg"), root.join("data/xdg")).unwrap();
        std::os::unix::fs::symlink(root.join("data"), root.join("w")).unwrap();
        let env = |name: &str, at: &str| (OsString::from(name), OsString::from(path(at)));
        let _held = seat::hold(
            Some(vec![
                env("HOME", "home"),
                env("XDG_DATA_HOME", "data/xdg"),
                env("XDG_CONFIG_HOME", "other/config"),
                env("XDG_STATE_HOME", "other/state"),
                env("XDG_CACHE_HOME", "other/cache"),
                env("XDG_RUNTIME_DIR", "other"),
                env("TMPDIR", "other"),
            ]),
            None,
        );
        let fence = Fence {
            write: vec![path("w")],
            requested: vec![path("w")],
            ..Fence::default()
        };
        let (_, lost) = fence.protection(Backend::Landlock).unwrap();
        assert!(
            lost.get(&path("w"))
                .is_some_and(|cause| cause.starts_with(&path("data/xdg/hmz"))),
            "{lost:?}"
        );
    }

    #[test]
    fn a_missing_store_reached_through_a_write_that_leads_over_it_is_held() {
        // An earlier release's home named beneath a link, missing, and a write named through a
        // link to the directory that link is in.
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        for dir in ["home", "other", "data", "disk/xdg"] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        std::os::unix::fs::symlink(root.join("disk/xdg"), root.join("data/xdg")).unwrap();
        std::os::unix::fs::symlink(root.join("data"), root.join("w")).unwrap();
        let env = |name: &str, at: &str| (OsString::from(name), OsString::from(path(at)));
        let _held = seat::hold(
            Some(vec![
                env("HOME", "home"),
                env("HUMANIZE_HOME", "data/xdg/old"),
                env("XDG_DATA_HOME", "other/data"),
                env("XDG_CONFIG_HOME", "other/config"),
                env("XDG_STATE_HOME", "other/state"),
                env("XDG_CACHE_HOME", "other/cache"),
                env("XDG_RUNTIME_DIR", "other"),
                env("TMPDIR", "other"),
            ]),
            None,
        );
        let fence = Fence {
            write: vec![path("w")],
            requested: vec![path("w")],
            ..Fence::default()
        };
        let (_, lost) = fence.protection(Backend::Landlock).unwrap();
        assert!(
            lost.get(&path("w"))
                .is_some_and(|cause| cause.starts_with(&path("data/xdg/old"))),
            "{lost:?}"
        );
    }

    /// A read is granted where it leads only through links no program the fence holds could
    /// have made: one through a link where the fence writes is not granted at all, as named or
    /// where it led, and a carve-out there holds; one through a link elsewhere is granted where
    /// it leads.
    #[test]
    fn a_read_through_a_link_a_fenced_program_could_have_made_is_not_granted() {
        // Not under a temporary directory, which every fence counts as written.
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let elsewhere = tempfile::tempdir().unwrap();
        let _held = held_at(&root, elsewhere.path());
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        for one in ["work/flow/skills", "secret", "shared/skill"] {
            fs::create_dir_all(root.join(one)).unwrap();
        }
        fs::write(root.join("secret/key"), "").unwrap();
        std::os::unix::fs::symlink(root.join("secret"), root.join("work/flow/skills/notes"))
            .unwrap();
        std::os::unix::fs::symlink(root.join("shared/skill"), root.join("linked")).unwrap();
        let fence = Fence {
            read: vec![path("work/flow/skills/notes"), path("linked")],
            write: vec![path("work")],
            requested: vec![path("work")],
            deny: vec![path("secret")],
            ..Fence::default()
        };
        let held = fence.protected(Backend::Landlock).unwrap();
        assert!(!held.read.contains(&path("work/flow/skills/notes")));
        assert!(!held.read.contains(&path("secret")));
        assert!(!held.allows(&path("secret/key"), false));
        assert!(held.read.contains(&path("shared/skill")));
        // Nor through one in the directory the turn names as its `TMPDIR`.
        drop(_held);
        let _held = at(&root);
        let held = fence.protected(Backend::Landlock).unwrap();
        assert!(!held.read.contains(&path("shared/skill")));
    }

    /// A path kept to reading that is a link grants nothing where it leads: what it leads to,
    /// and everything beneath that, stays as the rest of the fence says.
    #[test]
    fn a_kept_link_grants_nothing_where_it_leads() {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let _held = at(&root);
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        fs::create_dir_all(root.join("out/deeper")).unwrap();
        fs::write(root.join("out/deeper/file"), "").unwrap();
        fs::create_dir(root.join("work")).unwrap();
        std::os::unix::fs::symlink(root.join("out"), root.join("work/link")).unwrap();
        let fence = Fence {
            read: vec!["/".into()],
            write: vec![path("work")],
            keep: vec![path("work/link")],
            deny: vec![path("out")],
            ..Fence::default()
        };
        let held = fence.protected(Backend::Landlock).unwrap();
        assert!(!held.allows(&path("out"), false));
        assert!(!held.allows(&path("out/deeper/file"), false));
        assert!(held.allows(&path("work/new"), true));
        assert!(!held.read.contains(&path("out")));
    }

    #[test]
    fn an_owned_fallback_is_private_alongside_a_login_but_a_link_is_not_followed() {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path();
        let _held = at(home);
        let other = home.join(format!("hmz-{}", nix::unistd::getuid()));
        fs::create_dir(home.join("hmz")).unwrap();
        fs::create_dir(&other).unwrap();
        let fence = Fence {
            read: vec!["/".into()],
            ..Fence::default()
        };
        let held = fence.protected(Backend::Landlock).unwrap();
        assert!(!held.allows(&home.join("hmz").to_string_lossy(), false));
        assert!(!held.allows(&other.to_string_lossy(), false));
        fs::remove_dir(&other).unwrap();
        std::os::unix::fs::symlink(home, &other).unwrap();
        let held = fence.protected(Backend::Landlock).unwrap();
        assert!(held.allows(&home.to_string_lossy(), false));
        assert!(!held.deny.contains(&other.to_string_lossy().into_owned()));
    }

    /// The machine directory in a runtime directory that is named by a link is private by that
    /// name and where it leads, there already or yet to be made, whatever holds the fence.
    /// Seatbelt holds the link at its name; bubblewrap, which cannot, refuses a fence whose program
    /// could replace it.
    #[test]
    fn a_machine_directory_is_private_where_a_link_names_the_runtime_directory() {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        fs::create_dir(root.join("home")).unwrap();
        for one in ["run", "new"] {
            fs::create_dir(root.join(one)).unwrap();
            std::os::unix::fs::symlink(one, root.join(format!("to-{one}"))).unwrap();
        }
        fs::create_dir(root.join("run/hmz")).unwrap();
        let fence = Fence {
            read: vec!["/".into()],
            ..Fence::default()
        };
        for backend in [Backend::Landlock, Backend::Seatbelt, Backend::Bwrap] {
            for run in ["run", "new"] {
                let _held = seat::hold(
                    Some(vec![
                        ("HOME".into(), path("home").into()),
                        ("TMPDIR".into(), path("home").into()),
                        ("XDG_RUNTIME_DIR".into(), path(&format!("to-{run}")).into()),
                    ]),
                    None,
                );
                let held = fence.protected(backend).unwrap();
                for name in [format!("{run}/hmz"), format!("to-{run}/hmz")] {
                    let kept = path(&format!("{name}/homes/one"));
                    assert!(!held.allows(&kept, false), "{backend:?}: {name}");
                }
                assert!(held.allows(&path(&format!("{run}/beside")), false));
                if cfg!(target_os = "linux") && backend == Backend::Bwrap {
                    let put_up = |name: &str| {
                        let writes = Fence {
                            write: vec![path(name)],
                            ..fence.clone()
                        };
                        (writes.protected(backend))
                            .and_then(|one| super::super::bubblewrap::carves(&one))
                    };
                    put_up(run).unwrap();
                    let why = put_up("").unwrap_err().to_string();
                    assert!(why.contains(&format!("to-{run}: ")), "{why}");
                }
                if backend == Backend::Seatbelt {
                    let (_, params) = super::super::seatbelt::rules(
                        &held.read,
                        &held.write,
                        &held.keep,
                        &held.deny,
                        None,
                    );
                    let link = path(&format!("to-{run}"));
                    assert!(
                        (params.iter()).any(|(name, at)| name.starts_with('A') && *at == link),
                        "{params:?}"
                    );
                }
            }
        }
    }

    /// The cog keeps clear of a store, a directory on the way to one and what is in a store's
    /// own directory, as named and by device and inode, but not of what is granted deeper in
    /// one, such as an account's own files.
    #[cfg(target_os = "linux")]
    #[test]
    fn the_cog_keeps_clear_of_a_store_by_its_path_and_by_what_it_is() {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        for dir in ["share/hmz/providers/account", "work", "locked/hmz"] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        fs::write(root.join("share/hmz/secrets.json"), "").unwrap();
        fs::hard_link(
            root.join("share/hmz/secrets.json"),
            root.join("work/auth.json"),
        )
        .unwrap();
        let outside = Outside {
            levels: Fence {
                write: vec!["/".into()],
                ..Fence::default()
            }
            .levels(),
            stores: ["share/hmz", "share/hmz/secrets.json", "share/hmz/providers"]
                .map(|store| Judged::of(&path(store)))
                .to_vec(),
        };
        let held = |name: &str| fs::File::open(root.join(name)).unwrap();
        let (work, linked) = (held("work"), held("work/auth.json"));
        let allows = |name: &str, held: &[&fs::File]| {
            let held: Vec<_> = held.iter().map(|one| one.as_fd()).collect();
            outside.allows(&path(name), &held, true)
        };

        assert!(allows("share/hmz/providers/account/auth.json", &[]));
        assert!(allows("share/other", &[]));
        assert!(allows("work/new.json", &[&work]));
        for refused in [
            "share/hmz/secrets.json",
            "share/hmz",
            "share",
            "share/hmz/new.json",
            "share/hmz/providers/x",
        ] {
            assert!(!allows(refused, &[]), "{refused}");
        }
        assert!(!allows("work/auth.json", &[&work, &linked]));
        assert!(!allows("work/new.json", &[&held("share/hmz")]));
        // A store that cannot be looked at could be what is held.
        let locked = Outside {
            stores: vec![Judged::of(&path("locked/hmz"))],
            ..outside
        };
        fs::set_permissions(root.join("locked"), fs::Permissions::from_mode(0o000)).unwrap();
        let unseen = nix::sys::stat::stat(root.join("locked/hmz").as_path()).is_err();
        let judged = locked.allows(&path("work/new.json"), &[work.as_fd()], true);
        fs::set_permissions(root.join("locked"), fs::Permissions::from_mode(0o700)).unwrap();
        assert_eq!(judged, !unseen);
    }

    /// Nothing in procfs is acted on, whose entries are those of the process that reads them:
    /// told by its path, and by what holds it open where it is reached under another; for a
    /// program the cog puts no walls around as well.
    #[cfg(target_os = "linux")]
    #[test]
    fn the_cog_acts_on_nothing_in_procfs() {
        let outside = Outside::unwalled();
        let tmp = tempfile::tempdir().unwrap();
        let at = tmp.path().join("x").to_string_lossy().into_owned();
        let (here, proc) = (
            fs::File::open(tmp.path()).unwrap(),
            fs::File::open("/proc/self").unwrap(),
        );

        assert!(outside.allows(&at, &[here.as_fd()], false));
        assert!(!outside.allows("/proc/self/comm", &[], false));
        assert!(!outside.allows(&at, &[proc.as_fd()], false));
    }

    /// The judge keeps clear of the stores the turn's environment names and of the caller's
    /// own private paths, of none where the fence is open, and writes the fence's scratch.
    #[cfg(target_os = "linux")]
    #[test]
    fn the_judge_is_drawn_from_the_fence_and_the_turns_environment() {
        let tmp = tempfile::tempdir().unwrap();
        let home = fs::canonicalize(tmp.path()).unwrap();
        let _held = at(&home);
        let path = |name: &str| home.join(name).to_string_lossy().into_owned();
        for dir in [".local/share/hmz", "daemon", "scratch"] {
            fs::create_dir_all(home.join(dir)).unwrap();
        }
        let fence = Fence {
            read: vec![home.to_string_lossy().into_owned()],
            private: vec![path("daemon")],
            tmp: path("scratch"),
            ..Fence::default()
        };
        let open = Fence {
            write: vec!["/".into()],
            ..Fence::default()
        };
        let (outside, unfenced) = (Outside::of(&fence).unwrap(), Outside::of(&open).unwrap());
        let store = path(".local/share/hmz/secrets.json");

        assert!(outside.allows(&path("notes"), &[], false));
        assert!(!outside.allows(&path("notes"), &[], true));
        assert!(!outside.allows(&store, &[], false));
        assert!(!outside.allows(&path("daemon/socket"), &[], false));
        assert!(outside.allows(&path("scratch/x"), &[], true));
        assert!(unfenced.allows(&store, &[], false));
    }

    /// A path is judged where the fence's own links lead: a root named through a link holds
    /// where it leads, and a carve-out named through one keeps out where it resolves. Made in
    /// `/dev/shm`, where no link is one a fenced program could have made.
    #[cfg(target_os = "linux")]
    #[test]
    fn the_cog_judges_by_the_fence_where_its_links_lead() {
        let Ok(tmp) = tempfile::tempdir_in("/dev/shm") else {
            eprintln!("skipped: no /dev/shm");
            return;
        };
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        fs::create_dir_all(root.join("real/secret")).unwrap();
        symlink(root.join("real"), root.join("named")).unwrap();
        symlink(root.join("real/secret"), root.join("cut")).unwrap();
        let fence = Fence {
            write: vec![path("named")],
            deny: vec![path("cut")],
            ..Fence::default()
        };

        let seen = seen(&fence);

        assert!(seen.allows(&path("real/x"), true));
        assert!(!seen.allows(&path("real/secret/x"), false));
    }

    /// A grant that leads into a store is refused but where its name is surely in that store too.
    #[cfg(not(target_os = "macos"))]
    #[test]
    fn a_link_in_what_may_be_another_directory_leads_into_no_store() {
        use crate::fence::judged::told::{Disk, Finds, put, tree};

        let held_in = tempfile::tempdir().unwrap();
        let (_tree, root, _put) = tree(held_in.path(), None, &["store/x/y", "STORE"]);
        let _told = put(Disk::new(root.clone().into(), None).by(Finds::Cased));
        let at = |name: &str| format!("{root}/{name}");
        std::os::unix::fs::symlink(at("store/x"), at("STORE/x")).unwrap();
        for (grant, is_refused) in [("STORE/x", true), ("store/x", false)] {
            let mut fence = Fence {
                write: vec![at(grant)],
                ..Fence::default()
            };
            let leads = Leads::of(&fence, &BTreeMap::new());
            let store = at("store");
            let mut withdrawn = Withdrawn::new();
            let done = fence.exclude(&store, &store, Backend::Seatbelt, &leads, &mut withdrawn);
            assert_eq!(done.is_err(), is_refused, "{grant}: {done:?}");
        }
    }

    /// A store's way that passes another disk: `~/.local` is a link there, and on it a link to
    /// where the data store really is, and one to where the state store would be, so that the
    /// disk holds no store, as named or where it leads. Held at it, with the config and cache
    /// stores elsewhere.
    fn way_through_a_disk(root: &Path) -> seat::Holding {
        let path = |name: &str| root.join(name).as_os_str().to_owned();
        for dir in [
            "home",
            "other",
            "work",
            "disk/.local",
            "big/share/hmz",
            "big/state",
        ] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        std::os::unix::fs::symlink(root.join("disk/.local"), root.join("home/.local")).unwrap();
        std::os::unix::fs::symlink(root.join("big/share"), root.join("disk/.local/share")).unwrap();
        std::os::unix::fs::symlink(root.join("big/state"), root.join("disk/.local/state")).unwrap();
        seat::hold(
            Some(vec![
                ("HOME".into(), path("home")),
                ("XDG_CONFIG_HOME".into(), path("other/config")),
                ("XDG_CACHE_HOME".into(), path("other/cache")),
                ("XDG_RUNTIME_DIR".into(), path("other")),
                ("TMPDIR".into(), path("other")),
            ]),
            None,
        )
    }

    /// Landlock withdraws a write that holds an entry on the way to a store, though it holds
    /// the store neither as named nor where it leads: a link past the first, and the directory
    /// that link is in.
    #[test]
    fn landlock_withdraws_a_write_that_holds_the_way_to_a_store() {
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let _held = way_through_a_disk(&root);
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        let fence = Fence {
            read: vec!["/".into()],
            write: vec![path("disk")],
            requested: vec![path("disk")],
            ..Fence::default()
        };
        let (_, lost) = fence.protection(Backend::Landlock).unwrap();
        assert!(
            lost.get(&path("disk"))
                .is_some_and(|store| store.starts_with(&path("home/.local/s"))),
            "{lost:?}"
        );
        // A scratch that holds the way is refused: no withdrawal takes it from the program.
        let scratch = Fence {
            read: vec!["/".into()],
            tmp: path("disk"),
            ..Fence::default()
        };
        let refused = scratch.protection(Backend::Landlock).unwrap_err();
        assert!(
            refused
                .to_string()
                .starts_with(&format!("{}:", path("disk"))),
            "{refused}"
        );
    }

    /// Under Seatbelt every store is carved out, whether or not a grant reaches it, and the
    /// profile holds each entry on the way to it at its name: a link past the first, and the
    /// directory that link is in.
    #[test]
    fn seatbelt_holds_every_entry_on_the_way_to_a_store() {
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let _held = way_through_a_disk(&root);
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        // No grant reaches the data store, as named or where it leads.
        let fence = Fence {
            read: vec![path("work")],
            write: vec![path("disk")],
            ..Fence::default()
        };
        let (held, _) = fence.protection(Backend::Seatbelt).unwrap();
        assert!(
            held.deny.contains(&path("big/share/hmz")),
            "{:?}",
            held.deny
        );
        let (profile, params) =
            super::super::seatbelt::rules(&held.read, &held.write, &held.keep, &held.deny, None);
        let held_at = |line: &str| {
            profile
                .lines()
                .find(|one| one.starts_with(line))
                .unwrap()
                .to_owned()
        };
        let unlinked = held_at("(deny file-write-unlink (require-any");
        let made = held_at("(deny file-write-create (require-any");
        for entry in ["disk/.local", "disk/.local/share", "home/.local"] {
            let name = params
                .iter()
                .find(|(name, at)| name.starts_with('A') && *at == path(entry))
                .map(|(name, _)| format!("(literal (param \"{name}\"))"))
                .unwrap_or_else(|| panic!("{entry} is held at no name: {params:?}"));
            assert!(unlinked.contains(&name) && made.contains(&name), "{entry}");
        }
    }

    /// Bubblewrap refuses a fence that could change the way to a store no grant of it reaches,
    /// whether the store is there or not, and where a grant beneath a carve-out opens it again.
    #[cfg(target_os = "linux")]
    #[test]
    fn bubblewrap_refuses_a_fence_that_could_change_the_way_to_a_store_it_does_not_reach() {
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let _held = way_through_a_disk(&root);
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        let fence = Fence {
            read: vec![path("work")],
            write: vec![path("disk")],
            ..Fence::default()
        };
        let reopened = Fence {
            read: vec![path("work")],
            write: vec![path("disk/.local")],
            deny: vec![path("disk")],
            ..Fence::default()
        };
        for (there, fence, changed) in [
            (true, &fence, "disk/.local"),
            (true, &reopened, "disk/.local/share"),
            (false, &fence, "disk/.local"),
        ] {
            if !there && root.join("big/share/hmz").exists() {
                fs::remove_dir(root.join("big/share/hmz")).unwrap();
            }
            let refused = fence.protection(Backend::Bwrap).unwrap_err();
            assert!(
                refused
                    .to_string()
                    .starts_with(&format!("{}:", path(changed))),
                "{there}: {refused}"
            );
        }
    }

    /// Bubblewrap holds the way to a store beneath what it carves out -- an entry of a store,
    /// or a store beneath a carve-out of the fence's own -- by the carve-out's mount and pins:
    /// a fence that writes the home is put up with entries in its stores.
    #[cfg(target_os = "linux")]
    #[test]
    fn bubblewrap_holds_the_way_to_a_store_beneath_a_carve_out() {
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let home = fs::canonicalize(tmp.path()).unwrap();
        let _held = at(&home);
        for entry in [".config/hmz/settings.toml", ".local/share/hmz/secrets.json"] {
            fs::create_dir_all(home.join(entry).parent().unwrap()).unwrap();
            fs::write(home.join(entry), "").unwrap();
        }
        let home = home.to_string_lossy().into_owned();
        let writing = Fence {
            write: vec![home.clone()],
            ..Fence::default()
        };
        writing.protection(Backend::Bwrap).unwrap();
        let hiding = Fence {
            deny: vec![format!("{home}/.config")],
            ..writing
        };
        hiding.protection(Backend::Bwrap).unwrap();
    }

    /// Bubblewrap refuses a fence that could change a link a store's way meets inside another
    /// link's target, walked name by name as a lookup walks it.
    #[cfg(target_os = "linux")]
    #[test]
    fn bubblewrap_refuses_a_fence_that_could_change_a_link_inside_a_links_target() {
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        for dir in [
            "home",
            "other",
            "s/u",
            "big/u/.local/share/hmz",
            "big/u/.local/state/hmz",
        ] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        std::os::unix::fs::symlink(root.join("s/u/lnk/.local"), root.join("home/.local")).unwrap();
        std::os::unix::fs::symlink(root.join("big/u"), root.join("s/u/lnk")).unwrap();
        let _held = seat::hold(
            Some(vec![
                ("HOME".into(), path("home").into()),
                ("XDG_CONFIG_HOME".into(), path("other/config").into()),
                ("XDG_CACHE_HOME".into(), path("other/cache").into()),
                ("XDG_RUNTIME_DIR".into(), path("other").into()),
                ("TMPDIR".into(), path("other").into()),
            ]),
            None,
        );
        let fence = Fence {
            read: vec!["/".into()],
            write: vec![path("s/u")],
            ..Fence::default()
        };
        let refused = fence.protection(Backend::Bwrap).unwrap_err();
        assert!(
            refused.to_string().starts_with(&path("s/u/lnk")),
            "{refused}"
        );
    }

    /// Seatbelt refuses a fence that would leave a name on a store's way missing where a fenced
    /// program could make it: one a link's target steps back over, past which the store is made.
    #[test]
    fn seatbelt_refuses_a_fence_that_leaves_a_name_a_program_could_make() {
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        for dir in ["home", "other", "disk/cfg"] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        std::os::unix::fs::symlink(root.join("disk/missing/../cfg"), root.join("home/.config"))
            .unwrap();
        let _held = seat::hold(
            Some(vec![
                ("HOME".into(), path("home").into()),
                ("XDG_RUNTIME_DIR".into(), path("other").into()),
                ("TMPDIR".into(), path("other").into()),
            ]),
            None,
        );
        let fence = Fence {
            write: vec![path("disk")],
            ..Fence::default()
        };
        let refused = fence.protection(Backend::Seatbelt).unwrap_err();
        assert!(
            refused
                .to_string()
                .starts_with(&format!("{}:", path("disk/missing"))),
            "{refused}"
        );
    }

    /// A store named with `..` refuses every fence: through a link before it, the kernel leads it
    /// where its tidied name does not.
    #[test]
    fn a_store_named_with_dot_dot_refuses_every_fence() {
        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        for dir in ["home", "other", "x/y", "work"] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        std::os::unix::fs::symlink(root.join("x/y"), root.join("home/l")).unwrap();
        let _held = seat::hold(
            Some(vec![
                ("HOME".into(), path("home").into()),
                ("XDG_CONFIG_HOME".into(), path("home/l/../cfg").into()),
                ("XDG_RUNTIME_DIR".into(), path("other").into()),
                ("TMPDIR".into(), path("other").into()),
            ]),
            None,
        );
        let fence = Fence {
            write: vec![path("work")],
            ..Fence::default()
        };
        let refused = fence.protection(Backend::Seatbelt).unwrap_err();
        assert!(
            refused.to_string().starts_with(&path("home/l/../cfg/hmz")),
            "{refused}"
        );
    }

    /// Under Seatbelt each missing store a fenced program could make is made, with every
    /// directory on its way, before the profile is drawn: through the user's own link, and
    /// beneath a carve-out held only by its name -- but no entry of a store, and nothing a
    /// program could not make.
    #[test]
    fn seatbelt_makes_each_missing_store_a_write_could_make() {
        use std::os::unix::fs::PermissionsExt;

        let tmp = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let path = |name: &str| root.join(name).to_string_lossy().into_owned();
        for dir in ["home/kept", "other", "work"] {
            fs::create_dir_all(root.join(dir)).unwrap();
        }
        std::os::unix::fs::symlink(root.join("home/kept"), root.join("home/.cache")).unwrap();
        let _held = seat::hold(
            Some(vec![
                ("HOME".into(), path("home").into()),
                ("XDG_RUNTIME_DIR".into(), path("other").into()),
                ("TMPDIR".into(), path("other").into()),
            ]),
            None,
        );
        let reading = Fence {
            read: vec![path("home")],
            write: vec![path("work")],
            ..Fence::default()
        };
        reading.protection(Backend::Seatbelt).unwrap();
        assert!(!root.join("home/.config").exists());
        let hiding = Fence {
            write: vec![path("home")],
            deny: vec![path("home/.config")],
            ..Fence::default()
        };
        hiding.protection(Backend::Seatbelt).unwrap();
        assert!(root.join("home/.config/hmz").is_dir());
        let writing = Fence {
            write: vec![path("home")],
            ..Fence::default()
        };
        let (held, _) = writing.protection(Backend::Seatbelt).unwrap();
        assert!(!root.join("home/.config/hmz/settings.toml").exists());
        assert!(root.join("home/kept/hmz").is_dir());
        for store in [
            ".config/hmz",
            ".local/share/hmz",
            ".local/state/hmz",
            ".cache/hmz",
            ".hmz",
        ] {
            let made = fs::symlink_metadata(root.join("home").join(store)).unwrap();
            assert!(made.is_dir(), "{store}");
            assert_eq!(made.permissions().mode() & 0o777, 0o700, "{store}");
            assert!(
                held.deny.contains(&path(&format!("home/{store}"))),
                "{store}"
            );
        }
    }
}
