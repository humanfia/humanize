//! Humanize's stores on the machine putting up the wall. The controller
//! returns this same decision to helpers acting on the program's behalf.

use std::collections::{BTreeMap, BTreeSet};
use std::io;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};
use std::sync::LazyLock;

use serde::Deserialize;

use super::policy::{PROC, absolute, spelled, under};
use super::seatbelt::realpath;
use super::{Backend, Fence, Prepared, Sandbox, bubblewrap, seat, wrap};
use crate::transport::{road, ship};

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
    serde_json::from_str(include_str!(
        "../../../hmz/src/hmz/coganchor/fence/private.json"
    ))
    .expect("the bundled list of private stores")
});

/// Each requested write Landlock withdrew and the first store beneath it.
pub(crate) type Withdrawn = BTreeMap<String, String>;

/// Where each path a fence names leads: every link followed, and a tail that is not there yet
/// resolved through its nearest existing ancestor ([`realpath`]). Bubblewrap mounts a grant
/// where it leads and Landlock opens one following its links, so every store is judged there,
/// as resolved once when the fence is protected. Procfs is held as named: `/proc/self` would
/// lead to this process, not the fenced one.
struct Leads(BTreeMap<String, String>);

impl Leads {
    fn of(fence: &Fence) -> Leads {
        let tmp = (!fence.tmp.is_empty()).then_some(&fence.tmp);
        let led = |path: &String| {
            let real = realpath(path);
            let held = if under(&real, PROC) { path } else { &real };
            (path.clone(), held.clone())
        };
        Leads(
            fence
                .read
                .iter()
                .chain(&fence.write)
                .chain(&fence.keep)
                .chain(&fence.deny)
                .chain(tmp)
                .map(led)
                .collect(),
        )
    }

    /// Where a path the fence names leads; any other path, such as a store, as it is.
    fn to<'a>(&'a self, path: &'a str) -> &'a str {
        self.0.get(path).map_or(path, String::as_str)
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

/// Skip links, foreign directories and non-directories without resolving
/// them. Only the active location needs a mount point when still absent.
fn machine_root(path: &Path, active: bool) -> bool {
    match path.symlink_metadata() {
        Ok(m) => m.is_dir() && m.uid() == nix::unistd::getuid().as_raw(),
        Err(why) => active && why.kind() == io::ErrorKind::NotFound,
    }
}

/// The cog, this turn and a simultaneous login or cron job can each
/// have a different runtime directory.
fn machines() -> BTreeSet<PathBuf> {
    let uid = nix::unistd::getuid().as_raw();
    let mut found = BTreeSet::new();
    let current = road::machine_path();
    for base in [
        seat::var_os("XDG_RUNTIME_DIR"),
        std::env::var_os("XDG_RUNTIME_DIR"),
    ]
    .into_iter()
    .flatten()
    .map(PathBuf::from)
    {
        if base.is_absolute() && machine_root(&base, false) {
            let path = base.join("hmz");
            if machine_root(&path, true) {
                found.insert(path);
            }
        }
    }
    let standard = PathBuf::from(format!("/run/user/{uid}"));
    if machine_root(&standard, false) && machine_root(&standard.join("hmz"), false) {
        found.insert(standard.join("hmz"));
    }
    let temps = road::temporary_candidates(|key| seat::var_os(key))
        .chain(road::temporary_candidates(|key| std::env::var_os(key)));
    for base in temps.map(PathBuf::from) {
        let path = base.join(format!("hmz-{uid}"));
        if base.is_absolute() && machine_root(&path, path == current) {
            found.insert(path);
        }
    }
    found
}

impl Fence {
    /// Check the kernel before considering Landlock, even for a pinned backend.
    pub(crate) fn prepared(&self, asked: Sandbox) -> Result<(Prepared, Self, Withdrawn), String> {
        let backend = wrap::required(!self.online, "program", asked)?;
        let method = match backend {
            Backend::Landlock => return self.landlock_or_mask(asked),
            Backend::Seatbelt => Prepared::Seatbelt,
            Backend::Bwrap => Prepared::Bwrap,
        };
        let held = self.protected(backend).map_err(|why| spelled(&why))?;
        Ok((method, held, Withdrawn::new()))
    }

    /// Landlock is available. Prefer a working mask if a requested write
    /// would be lost or a directory cannot be listed. Never retry a program.
    fn landlock_or_mask(&self, asked: Sandbox) -> Result<(Prepared, Self, Withdrawn), String> {
        let (held, withdrawn) = self
            .protection(Backend::Landlock)
            .map_err(|why| spelled(&why))?;
        let expanded = wrap::expanded(&held);
        // Bubblewrap can hold what Landlock cannot list, but no backend holds a carve-out
        // beneath what is not a directory.
        #[cfg(target_os = "linux")]
        if asked == Sandbox::Auto
            && (!withdrawn.is_empty()
                || expanded
                    .as_ref()
                    .is_err_and(|why| super::policy::errno_of(why) != Some(libc::ENOTDIR)))
        {
            let reason = if !bubblewrap::available(!self.online) {
                "Auto checked bubblewrap, but it is unavailable for this permission."
            } else if let Ok(masked) = self.protected(Backend::Bwrap)
                && bubblewrap::fits(&masked)
            {
                return Ok((Prepared::Bwrap, masked, Withdrawn::new()));
            } else {
                "Auto tried bubblewrap, but it could not put up this fence."
            };
            if let Err(why) = &expanded {
                return Err(format!("{}. {reason}", spelled(why)));
            }
        }
        let grants = expanded.map_err(|why| {
            let message = spelled(&why);
            if asked == Sandbox::Landlock && why.kind() == io::ErrorKind::PermissionDenied {
                format!("{message}. Try bubblewrap if you cannot list this directory.")
            } else {
                message
            }
        })?;
        Ok((Prepared::Landlock(grants), held, withdrawn))
    }

    pub(crate) fn protected(&self, backend: Backend) -> io::Result<Self> {
        self.protection(backend).map(|(held, _)| held)
    }

    fn protection(&self, backend: Backend) -> io::Result<(Self, Withdrawn)> {
        let mut held = self.clone();
        let mut withdrawn = Withdrawn::new();
        if self.open() {
            return Ok((held, withdrawn));
        }
        let leads = Leads::of(self);
        let led = self.led(&leads);
        // Caller-supplied paths never authorize mkdir. These include the
        // SDK's existing private stores and the user's original machine.
        for path in &self.private {
            held.exclude(path, &realpath(path), backend, &leads, &mut withdrawn)?;
        }
        let home = PathBuf::from(wrap::home());
        let xdg = |variable: &str, default: &str| {
            seat::var_os(variable)
                .filter(|base| Path::new(base).is_absolute())
                .map_or_else(|| home.join(default), PathBuf::from)
                .join("hmz")
        };
        // Whole directories cover new and atomically replaced files too.
        // Named entries beneath them also protect links to external files.
        let mut protect = |root: PathBuf, names: &[String], legacy: bool| -> io::Result<()> {
            for name in names {
                let path = root.join(name);
                let named = as_text(&path)?;
                let at = absolute(named);
                // As named, or through a grant whose links lead above it.
                let reaches =
                    |write: bool| self.allows(&at, write) || led.allows(&realpath(&at), write);
                let real = match path.canonicalize() {
                    Ok(real) => as_text(&real)?.to_owned(),
                    Err(why) if why.kind() != io::ErrorKind::NotFound => return Err(why),
                    // Read-only grants cannot plant a missing legacy store.
                    // Seatbelt can deny the name without reserving it.
                    Err(_) if legacy && backend != Backend::Seatbelt && !reaches(true) => {
                        continue;
                    }
                    Err(_) if backend != Backend::Bwrap => realpath(named),
                    // Mount over directories only. Never seed an empty settings,
                    // history or sign-in file. The containing store hides those.
                    Err(_) if (name == "." || legacy) && reaches(false) => {
                        let Some(reserved) = bubblewrap::reserve(self, &led, &at, legacy)? else {
                            continue;
                        };
                        reserved
                    }
                    Err(_) => continue,
                };
                held.exclude(&at, &real, backend, &leads, &mut withdrawn)?;
            }
            Ok(())
        };
        protect(xdg("XDG_CONFIG_HOME", ".config"), &STORES.config, false)?;
        protect(xdg("XDG_DATA_HOME", ".local/share"), &STORES.data, false)?;
        protect(xdg("XDG_STATE_HOME", ".local/state"), &STORES.state, false)?;
        let cache = xdg("XDG_CACHE_HOME", ".cache");
        // A container or exec target can keep the shipped build in a
        // separate cache. Never treat a shared directory, / or the
        // user's home as a store just because the build runs there.
        if let Ok(exe) = std::env::current_exe()
            && ship::shipped_digest(&exe).is_some()
            && let Some(dir) = exe.parent()
            && dir != cache
            && dir != Path::new("/")
            && dir != home
            && dir != Path::new(&realpath(as_text(&home)?))
            && road::private_directory(dir)?
        {
            // Where a grant holds the cache itself, say what it is and what to change.
            protect(dir.to_owned(), &STORES.cache, false).map_err(|why| {
                if !why.get_ref().is_some_and(|inner| inner.is::<Refused>()) {
                    return why;
                }
                io::Error::new(
                    why.kind(),
                    format!(
                        "{why}: it is the cache this target keeps its coganchor in (cache= of \
                         an exec:// target); give the target a cache directory that only \
                         Humanize uses"
                    ),
                )
            })?;
        }
        protect(cache, &STORES.cache, false)?;
        for path in machines() {
            protect(path, &STORES.machine, false)?;
        }
        protect(home.join(".hmz"), &STORES.former, true)?;
        if let Some(old) = seat::var_os("HUMANIZE_HOME").filter(|old| !old.is_empty()) {
            protect(PathBuf::from(old), &STORES.former, true)?;
        }
        protect(home.clone(), &STORES.home, true)?;
        if cfg!(target_os = "macos") {
            protect(home, &STORES.macos, false)?;
        }
        Ok((held.with_leads(&leads), withdrawn))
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
    /// through no link a fenced program could have made ([`Fence::reach`]).
    fn with_leads(mut self, leads: &Leads) -> Fence {
        let to = |paths: &[String]| -> Vec<String> {
            paths.iter().map(|one| leads.to(one).to_owned()).collect()
        };
        // A path kept to reading is read where it leads, too: there no grant above holds it.
        let kept: Vec<String> = self
            .keep
            .iter()
            .filter(|one| leads.to(one) != one.as_str() && self.allows(one, false))
            .map(|one| leads.to(one).to_owned())
            .collect();
        let (read, keep, deny) = (to(&self.read), to(&self.keep), to(&self.deny));
        self.read.extend(read.into_iter().chain(kept));
        self.keep.extend(keep);
        self.deny.extend(deny);
        self.settled().expect("a fence protected keeps its rules")
    }

    /// Carve the store named `at`, which leads to `real`, out of this fence: judged where each
    /// grant leads (`leads`), and where its name does.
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
            let inside = under(led, real) && !store.iter().any(|one| under(grant, one));
            if store.contains(&grant.as_str()) || led == real || inside {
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
            && store
                .iter()
                .any(|one| under(one, tmp) || under(one, leads.to(tmp)))
        {
            return Err(io::Error::new(
                io::ErrorKind::PermissionDenied,
                format!("{at}: a private Humanize store is inside the fence's scratch"),
            ));
        }
        if backend == Backend::Landlock {
            self.write.retain(|root| {
                let cause = if under(at, root) {
                    at
                } else if under(real, root) || under(real, leads.to(root)) {
                    real
                } else {
                    return true;
                };
                if self.requested.contains(root) {
                    withdrawn
                        .entry(root.clone())
                        .or_insert_with(|| cause.to_owned());
                }
                self.read.push(root.clone());
                false
            });
        }
        // Wherever a grant reaches it, as named or where its links lead.
        for path in store {
            if self.allows(path, false) || self.led(leads).allows(path, false) {
                self.deny.push(path.to_owned());
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn at(home: &Path) -> seat::Holding {
        seat::hold(
            Some(vec![
                ("HOME".into(), home.as_os_str().to_owned()),
                ("XDG_RUNTIME_DIR".into(), home.as_os_str().to_owned()),
                ("TMPDIR".into(), home.as_os_str().to_owned()),
            ]),
            None,
        )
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
        let tmp = tempfile::tempdir().unwrap();
        let home = fs::canonicalize(tmp.path()).unwrap();
        let _held = at(&home);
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
}
