//! XDG and machine directory resolution, atomic file writes, and file locking.

mod reaching;

use std::env;
use std::ffi::OsString;
use std::fs::{self, File, OpenOptions};
use std::io::{ErrorKind, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::os::unix::io::AsRawFd;
use std::path::{Path, PathBuf};
use std::sync::OnceLock;

use anyhow::{Context, Result, bail};

use crate::wire::pyjson::quoted;
use sha2::{Digest, Sha256};

use crate::{epic, users};

pub use reaching::{Reached, reached};

#[derive(Debug, Clone)]
pub struct Places {
    pub config: PathBuf,
    pub data: PathBuf,
    pub state: PathBuf,
    pub cache: PathBuf,
    pub machine: PathBuf,
}

impl Places {
    /// Places of a test's own, each a directory of `root`; the machine directory is made, as a
    /// daemon has it before it serves anybody.
    #[cfg(any(test, feature = "fakes"))]
    pub fn under(root: &Path) -> Self {
        let places = Self::named(root);
        let mut makes = fs::DirBuilder::new();
        let made = makes.recursive(true).mode(0o700).create(&places.machine);
        made.expect("a test's machine directory");
        places
    }

    /// Those of a test that reads and writes nothing of them: nothing is there.
    #[cfg(any(test, feature = "fakes"))]
    pub fn nowhere() -> Self {
        Self::named(Path::new("/nonexistent"))
    }

    #[cfg(any(test, feature = "fakes"))]
    fn named(root: &Path) -> Self {
        let at = |name: &str| root.join(name).join("hmz");
        Self {
            config: at("config"),
            data: at("data"),
            state: at("state"),
            cache: at("cache"),
            machine: at("run"),
        }
    }

    /// Those of this process. One that has no home, and whose variables do not name every
    /// base, has none: a directory anyone may write in is no place for them.
    pub fn resolve() -> Result<Self> {
        Self::found(home(), |name| env::var_os(name))
    }

    fn found(home: Option<PathBuf>, var: impl Fn(&str) -> Option<OsString>) -> Result<Self> {
        let xdg = |name: &str, otherwise: &str| {
            let said = var(name).map(PathBuf::from).filter(|at| at.is_absolute());
            let base = said.or_else(|| Some(home.as_ref()?.join(otherwise)));
            let base = base.context("Could not determine home directory.")?;
            anyhow::Ok(base.join("hmz"))
        };
        Ok(Self {
            config: xdg("XDG_CONFIG_HOME", ".config")?,
            data: xdg("XDG_DATA_HOME", ".local/share")?,
            state: xdg("XDG_STATE_HOME", ".local/state")?,
            cache: xdg("XDG_CACHE_HOME", ".cache")?,
            machine: resolve_machine_dir(),
        })
    }

    /// Makes the directories of this machine, and those of the data and the state, which only this
    /// user may look into. Any other of the home is made by whoever first writes there, and one
    /// that is there is never changed.
    pub fn ensure_dirs(&self) -> Result<()> {
        ensure_own_dir(&self.machine)?;
        ensure_own_dir(&self.hosts_dir())?;
        // Where it cannot be made nothing can be kept, which whoever has something to keep is told.
        for one in [&self.data, &self.state] {
            let _ = make_private_dir(one);
        }
        Ok(())
    }

    fn hosts_dir(&self) -> PathBuf {
        self.machine.join("hosts")
    }

    pub fn daemon_sock(&self) -> PathBuf {
        self.machine.join("daemon.sock")
    }

    pub fn ingress_sock(&self) -> PathBuf {
        self.machine.join("ingress.sock")
    }

    pub fn daemon_json(&self) -> PathBuf {
        self.machine.join("daemon.json")
    }

    pub fn daemon_lock(&self) -> PathBuf {
        self.machine.join("daemon.lock")
    }

    pub fn daemon_log(&self) -> PathBuf {
        self.machine.join("daemon.log")
    }

    pub fn settings_toml(&self) -> PathBuf {
        self.config.join("settings.toml")
    }

    pub fn secrets_json(&self) -> PathBuf {
        self.data.join("secrets.json")
    }

    pub fn epics_dir(&self) -> PathBuf {
        self.data.join("epics")
    }

    pub fn chats_dir(&self) -> PathBuf {
        self.data.join("chats")
    }

    pub fn ai_dir(&self) -> PathBuf {
        self.data.join("ai")
    }

    /// The programs of each release, a directory for each version.
    pub fn programs_dir(&self) -> PathBuf {
        self.data.join("programs")
    }

    pub fn envdrivers_dir(&self) -> PathBuf {
        self.data.join("envdrivers")
    }

    pub fn harnessdrivers_dir(&self) -> PathBuf {
        self.data.join("harnessdrivers")
    }

    pub fn flows_dir(&self) -> PathBuf {
        self.data.join("flows")
    }

    pub fn flowverses_dir(&self) -> PathBuf {
        self.data.join("flowverses")
    }

    pub fn prices_json(&self) -> PathBuf {
        self.machine.join("prices.json")
    }

    pub fn releases_json(&self) -> PathBuf {
        self.machine.join("releases.json")
    }

    pub fn coganchor_sock(&self) -> PathBuf {
        self.machine.join("coganchor.sock")
    }

    pub fn host_key(workspace: &str, slot: &str) -> String {
        let mut h = Sha256::new();
        h.update(workspace.as_bytes());
        h.update(b"\0");
        h.update(slot.as_bytes());
        hex::encode(&h.finalize()[..8])
    }

    /// Which daemon this is: its machine directory, as that directory names itself, and its
    /// store. The same across restarts, and no other daemon's.
    pub fn daemon_id(&self) -> Result<String> {
        let data = crate::api::workspace::resolved(&self.data);
        let said = format!("{}\0{data}", named(&self.machine)?);
        Ok(hex::encode(&Sha256::digest(said.as_bytes())[..6]))
    }

    /// Makes a folderless workspace: a new directory of its own, for one epic or chat alone.
    pub fn nofolder(&self) -> Result<String> {
        fs::create_dir_all(&self.state).with_context(|| self.state.display().to_string())?;
        let holding = self.state.canonicalize()?.join("nofolder");
        if holding.is_symlink() {
            bail!(
                "{} is not a current folderless workspace directory",
                holding.display()
            );
        }
        make_private_dir(&holding)?;
        loop {
            let name = uuid::Uuid::new_v4().simple().to_string();
            let made = holding.join(format!("tmp{}", &name[..8]));
            match fs::DirBuilder::new().mode(0o700).create(&made) {
                Ok(()) => return Ok(made.to_string_lossy().into_owned()),
                Err(why) if why.kind() == ErrorKind::AlreadyExists => {}
                Err(why) => return Err(why.into()),
            }
        }
    }

    /// Who whoever attaches with no name of their own is said to be.
    pub fn user(&self) -> String {
        let settings = crate::store::settings::read_settings_json(&self.settings_toml());
        let set = settings
            .ok()
            .and_then(|one| one["name"].as_str().map(ToOwned::to_owned));
        set.filter(|name| !name.is_empty())
            .unwrap_or_else(|| signed_in(|name| env::var(name).ok()))
    }

    pub fn host_record(&self, workspace: &str, slot: &str) -> PathBuf {
        self.hosts_dir()
            .join(format!("{}.json", Self::host_key(workspace, slot)))
    }
}

/// This user's home: what `HOME` says, else what the system has of the user. None where neither
/// says any.
pub fn home() -> Option<PathBuf> {
    let said = env::var_os("HOME").filter(|one| !one.is_empty());
    // The system is asked for it once, as this process starts: one found only later would be in the
    // environment of nothing started before.
    static KEPT: OnceLock<Option<PathBuf>> = OnceLock::new();
    let kept = || KEPT.get_or_init(|| Some(rooted(users::own()?.home.clone())));
    said.map(PathBuf::from).or_else(|| kept().clone())
}

/// The home of a program whose `HOME` is what is `set`: this user's where that is nothing.
pub fn home_where(set: Option<OsString>) -> Option<PathBuf> {
    set.map(|one| rooted(one.into())).or_else(home)
}

/// A home as a program is given it, or as the system has it. An empty one is `/`, and never is
/// whatever directory a process works in.
pub fn rooted(home: PathBuf) -> PathBuf {
    if home.as_os_str().is_empty() {
        "/".into()
    } else {
        home
    }
}

/// Who is signed in, as whatever started this says, and else as the system knows the user's number:
/// cron says *LOGNAME* alone.
fn signed_in(var: impl Fn(&str) -> Option<String>) -> String {
    let filled = |name: String| Some(name).filter(|name| !name.is_empty());
    let said = ["LOGNAME", "USER"]
        .into_iter()
        .find_map(|name| filled(var(name)?));
    said.or_else(|| filled(users::own()?.name.clone()))
        .unwrap_or_else(|| "somebody".to_owned())
}

/// What a machine directory is called, named at random by whoever asks first. Linked into place,
/// so that of two that ask at once both read the name of one.
fn named(machine: &Path) -> Result<String> {
    ensure_own_dir(machine)?;
    let at = machine.join("name");
    if let Ok(said) = fs::read_to_string(&at)
        && !said.trim().is_empty()
    {
        return Ok(said.trim().to_owned());
    }
    let made = uuid::Uuid::new_v4().simple().to_string();
    let beside = machine.join(format!(".name.{}.new", &made[..16]));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&beside)
        .with_context(|| beside.display().to_string())?;
    let name = uuid::Uuid::new_v4().simple().to_string();
    let written = writeln!(file, "{name}").with_context(|| beside.display().to_string());
    let linked = written.and_then(|()| match fs::hard_link(&beside, &at) {
        Err(why) if why.kind() != ErrorKind::AlreadyExists => {
            Err(why).with_context(|| at.display().to_string())
        }
        _ => Ok(()),
    });
    let _ = fs::remove_file(&beside);
    linked?;
    let said = fs::read_to_string(&at).with_context(|| at.display().to_string())?;
    Ok(said.trim().to_owned())
}

/// What this machine is called: its host name, up to the first dot.
pub fn machine_name() -> String {
    let whole = nix::unistd::gethostname().unwrap_or_default();
    up_to_a_dot(&whole.to_string_lossy()).to_owned()
}

fn up_to_a_dot(whole: &str) -> &str {
    whole.split('.').next().unwrap_or("")
}

fn resolve_machine_dir() -> PathBuf {
    match runtime_dir() {
        Some(at) => at.join("hmz"),
        None => temporary().join(format!("hmz-{}", nix::unistd::getuid())),
    }
}

/// `XDG_RUNTIME_DIR`, where it names a whole path to a directory of this user's.
pub fn runtime_dir() -> Option<PathBuf> {
    let at = PathBuf::from(env::var_os("XDG_RUNTIME_DIR")?);
    let found = at.is_absolute().then(|| fs::metadata(&at).ok())??;
    let own = found.is_dir() && found.uid() == nix::unistd::getuid().as_raw();
    own.then_some(at)
}

/// The temporary directory as every client of this machine's finds it: the first of these a file
/// can be made in.
pub fn temporary() -> PathBuf {
    let named = ["TMPDIR", "TEMP", "TMP"].map(|name| env::var_os(name).map(PathBuf::from));
    let usual = ["/tmp", "/var/tmp", "/usr/tmp"].map(|at| Some(PathBuf::from(at)));
    let writable = |at: &PathBuf| {
        use nix::unistd::{AccessFlags, access};
        at.is_absolute() && at.is_dir() && access(at, AccessFlags::W_OK | AccessFlags::X_OK).is_ok()
    };
    let mut all = named.into_iter().chain(usual).flatten();
    all.find(writable).unwrap_or_else(|| PathBuf::from("/tmp"))
}

/// Makes a directory, or takes one there that is this user's and that nobody else can write: in a
/// temporary directory anybody may have put one there, to hand this user files of their own.
pub fn ensure_own_dir(at: &Path) -> Result<()> {
    match fs::DirBuilder::new().mode(0o700).create(at) {
        Err(why) if why.kind() != ErrorKind::AlreadyExists => {
            return Err(why).with_context(|| at.display().to_string());
        }
        _ => {}
    }
    match is_own_dir(at)? {
        true => Ok(()),
        false => bail!("{} is gone", at.display()),
    }
}

/// Whether there is a directory, refused where what is there is not this user's, or is one somebody
/// else can write.
pub fn is_own_dir(at: &Path) -> Result<bool> {
    let found = match fs::symlink_metadata(at) {
        Err(why) if why.kind() == ErrorKind::NotFound => return Ok(false),
        found => found.with_context(|| at.display().to_string())?,
    };
    let own = found.is_dir() && found.uid() == nix::unistd::getuid().as_raw();
    if !own || found.mode() & 0o022 != 0 {
        let at = at.display();
        bail!("{at} is not a directory only this user can write; remove it");
    }
    Ok(true)
}

/// Makes a directory only this user can look into, where there is none, those above it as the
/// umask has them. Who may look into one that is there is its user's to say: it is left as it is.
pub fn make_private_dir(at: &Path) -> Result<()> {
    Ok(epic::makes(at, 0o700)?)
}

/// Writes a file whole: beside it first, then in its place, so that whoever reads it finds the
/// old one or the new one. Where it cannot, nothing is left beside it.
pub fn atomic_write(path: &Path, bytes: &[u8], mode: u32) -> Result<()> {
    let parent = path
        .parent()
        .ok_or_else(|| anyhow::anyhow!("path has no parent: {}", path.display()))?;
    epic::makes(parent, 0o777)?;
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("file");
    let beside = parent.join(format!(".{name}.{}.hmz-tmp", uuid::Uuid::new_v4().simple()));
    let written = write_beside(&beside, bytes, mode).and_then(|()| {
        let to = quoted(&path.to_string_lossy());
        fs::rename(&beside, path)
            .map_err(|why| failed(&why, format!("{} -> {to}", epic::whole(&why, &beside))))
    });
    if written.is_err() {
        let _ = fs::remove_file(&beside);
    }
    written
}

fn write_beside(at: &Path, bytes: &[u8], mode: u32) -> Result<()> {
    let mut opens = OpenOptions::new();
    let opens = opens.write(true).create_new(true).mode(0o600);
    let mut file = opens
        .open(at)
        .map_err(|why| failed(&why, epic::whole(&why, at)))?;
    let written = file
        .set_permissions(fs::Permissions::from_mode(mode))
        .and_then(|()| file.write_all(bytes))
        .and_then(|()| file.sync_all());
    written.map_err(|why| failed(&why, epic::numbered(&why)))
}

/// An error that says what is said of it, and is of the same kind.
fn failed(why: &std::io::Error, said: String) -> anyhow::Error {
    std::io::Error::new(why.kind(), said).into()
}

/// Exclusive advisory `flock(2)` guard.
pub struct FileLock {
    #[cfg_attr(
        not(target_os = "linux"),
        expect(dead_code, reason = "the lock is held for as long as it is open")
    )]
    file: File,
}

/// The whole of a file, for a record lock.
#[cfg(target_os = "linux")]
fn whole() -> libc::flock {
    // SAFETY: plain numbers, of which none at all is right.
    let mut whole: libc::flock = unsafe { std::mem::zeroed() };
    whole.l_type = libc::F_WRLCK as libc::c_short;
    whole.l_whence = libc::SEEK_SET as libc::c_short;
    whole
}

impl FileLock {
    /// Takes the lock of a file, or none where another has it. The file is private to this user as
    /// it is made, and made so where it is there already.
    pub fn try_exclusive(path: &Path) -> Result<Option<Self>> {
        let file = OpenOptions::new()
            .create(true)
            .read(true)
            .write(true)
            .truncate(false)
            .mode(0o600)
            .open(path)?;
        let _ = file.set_permissions(fs::Permissions::from_mode(0o600));
        let rc = unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) };
        if rc == 0 {
            Ok(Some(Self { file }))
        } else {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() == Some(libc::EWOULDBLOCK) {
                Ok(None)
            } else {
                bail!("flock {}: {err}", path.display());
            }
        }
    }

    /// Has the lock said to be this process's, which [`FileLock::owner`] tells. The `flock` is
    /// held by a child that is not exec'd yet too, whatever becomes of this process, and a
    /// record lock by no child. The process loses that one as it closes any descriptor of the
    /// file: nothing of it may open the file again.
    #[cfg(target_os = "linux")]
    pub fn owns(&self) {
        let whole = whole();
        // SAFETY: a plain system call, on a descriptor open here and a record it reads.
        let had = unsafe { libc::fcntl(self.file.as_raw_fd(), libc::F_SETLK, &raw const whole) };
        if had < 0 {
            let why = std::io::Error::last_os_error();
            crate::lifecycle::logs(format_args!("the lock is not said to be this one's: {why}"));
        }
    }

    /// Nothing says so but on Linux, where the two kinds of lock do not exclude each other.
    #[cfg(not(target_os = "linux"))]
    pub fn owns(&self) {}

    /// The process that has said the lock of a file to be its own, and is there. Never asked by
    /// one that has the lock.
    #[cfg(target_os = "linux")]
    pub fn owner(path: &Path) -> Option<i32> {
        let file = File::open(path).ok()?;
        let mut held = whole();
        // SAFETY: a plain system call, on a descriptor open here and a record that is its own.
        let asked = unsafe { libc::fcntl(file.as_raw_fd(), libc::F_GETLK, &raw mut held) };
        (asked == 0 && held.l_type != libc::F_UNLCK as libc::c_short).then_some(held.l_pid)
    }

    #[cfg(not(target_os = "linux"))]
    pub fn owner(_path: &Path) -> Option<i32> {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Writes what it finds where it runs: the test below runs it, with variables of its own.
    #[test]
    #[ignore = "run by the test below"]
    fn says_where_the_places_are() {
        let at = Places::resolve().unwrap();
        let all = [at.config, at.data, at.state, at.cache, at.machine];
        let all = all.map(|one| one.to_string_lossy().into_owned());
        fs::write("found", all.join("\n")).unwrap();
    }

    /// A user no home is known of has places where the variables name every base, and else none:
    /// they are not looked for in a directory that is everybody's.
    #[test]
    fn there_are_no_places_without_a_home() {
        let all = |name: &str| Some(format!("/base/{name}").into());
        let found = Places::found(None, all).unwrap();
        assert_eq!(found.state, Path::new("/base/XDG_STATE_HOME/hmz"));
        for base in ["CONFIG", "DATA", "STATE", "CACHE"] {
            let missing = format!("XDG_{base}_HOME");
            let why = Places::found(None, |name| all(name).filter(|_| name != missing));
            let why = why.unwrap_err().to_string();
            assert_eq!(why, "Could not determine home directory.");
        }
    }

    /// A home that a program is given, or that the system has, as nothing is `/`; a daemon whose
    /// `HOME` is nothing has the one the system has of its user.
    #[test]
    fn a_home_that_is_nothing_is_the_root_or_the_users() {
        assert_eq!(super::home_where(Some("".into())), Some("/".into()));
        assert_eq!(super::rooted(PathBuf::new()), Path::new("/"));
        let given = super::home_where(Some("/home/dana".into()));
        assert_eq!(given, Some("/home/dana".into()));

        let root = tempfile::tempdir().unwrap();
        let mut again = std::process::Command::new(env::current_exe().unwrap());
        let this = "places::tests::says_where_the_places_are";
        again.args(["--ignored", "--exact", this]);
        again.current_dir(root.path()).env_clear().env("HOME", "");
        again.env("XDG_RUNTIME_DIR", root.path());
        again.env("PATH", env::var_os("PATH").unwrap());
        let ran = again.output().unwrap();
        let known = nix::unistd::User::from_uid(nix::unistd::getuid()).unwrap();
        assert_eq!(ran.status.success(), known.is_some(), "{ran:?}");
        if let Some(user) = known {
            let found = fs::read_to_string(root.path().join("found")).unwrap();
            let found: Vec<_> = found.lines().take(4).map(PathBuf::from).collect();
            let base = ["config", "local/share", "local/state", "cache"];
            let home = super::rooted(user.dir);
            assert_eq!(found, base.map(|one| home.join(format!(".{one}/hmz"))));
        }
    }

    #[test]
    fn who_is_signed_in_is_who_the_variables_say_and_else_the_user_of_this_process() {
        let named = |logname: Option<&str>, user: Option<&str>| {
            super::signed_in(|name| {
                let said = if name == "LOGNAME" { logname } else { user };
                said.map(ToOwned::to_owned)
            })
        };
        assert_eq!(named(Some("cron's"), None), "cron's");
        assert_eq!(named(Some("signed in"), Some("other")), "signed in");
        assert_eq!(named(Some(""), Some("other")), "other");
        let own = nix::unistd::User::from_uid(nix::unistd::getuid());
        let own = own.unwrap().map_or("somebody".to_owned(), |one| one.name);
        assert_eq!(named(None, None), own);
    }

    /// The directories of a process are in the bases the variables name, where those are whole
    /// paths, and else where the home has them; and the machine's own is in the runtime
    /// directory, or, where that is none, under the user's number in the temporary one.
    #[test]
    fn the_places_are_where_the_variables_say_and_else_in_the_home() {
        let root = tempfile::tempdir().unwrap();
        let at = |name: &str| root.path().join(name).to_string_lossy().into_owned();
        for one in ["run", "tmp"] {
            fs::create_dir(root.path().join(one)).unwrap();
        }
        let bases = ["CONFIG", "DATA", "STATE", "CACHE"].map(|one| format!("XDG_{one}_HOME"));
        let resolves = |base: Option<&dyn Fn(&str) -> String>, runtime: Option<&str>| {
            let mut again = std::process::Command::new(env::current_exe().unwrap());
            again
                .args([
                    "--ignored",
                    "--exact",
                    "places::tests::says_where_the_places_are",
                ])
                .current_dir(root.path())
                .env_clear()
                .env("HOME", at("home"))
                .env("TMPDIR", at("tmp"));
            for one in &bases {
                if let Some(base) = base {
                    again.env(one, base(one));
                }
            }
            if let Some(runtime) = runtime {
                again.env("XDG_RUNTIME_DIR", runtime);
            }
            let ran = again.output().unwrap();
            assert!(ran.status.success(), "{ran:?}");
            let found = fs::read_to_string(at("found")).unwrap();
            fs::remove_file(at("found")).unwrap();
            found.lines().map(ToOwned::to_owned).collect::<Vec<_>>()
        };
        let beside = at(&format!("tmp/hmz-{}", nix::unistd::getuid()));
        let homes = ["config", "local/share", "local/state", "cache"];
        let homes = homes.map(|one| at(&format!("home/.{one}/hmz")));
        let of_home = |machine: &str| [&homes[..], &[machine.to_owned()]].concat();
        for base in [None, Some(""), Some("relative/base")] {
            let base = base.map(|base| move |_: &str| base.to_owned());
            let base = base.as_ref().map(|one| one as &dyn Fn(&str) -> String);
            for runtime in [None, Some(""), Some("run"), Some(&*at("none"))] {
                assert_eq!(resolves(base, runtime), of_home(&beside), "{runtime:?}");
            }
        }
        assert_eq!(resolves(None, Some(&at("run"))), of_home(&at("run/hmz")));
        let named = resolves(Some(&|one| at(one)), None);
        let bases = bases.each_ref().map(|one| at(&format!("{one}/hmz")));
        assert_eq!(named, [&bases[..], &[beside]].concat());
    }

    /// openrpc.json, `session.hello`, `machine`: the domain a host name may say after it is none
    /// of the name.
    #[test]
    fn a_machine_is_called_by_its_name_up_to_the_first_dot() {
        for (whole, name) in [
            ("lab", "lab"),
            ("lab.example.com", "lab"),
            ("a-b.c", "a-b"),
            ("", ""),
        ] {
            assert_eq!(up_to_a_dot(whole), name);
        }
        let whole = nix::unistd::gethostname().unwrap();
        assert_eq!(machine_name(), up_to_a_dot(&whole.to_string_lossy()));
    }

    /// openrpc.json, `epic.start`: a workspace of no folder is a new directory each time, for
    /// its user alone.
    #[test]
    fn a_folderless_workspace_is_new_and_private() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let made = [(); 2].map(|()| places.nofolder().unwrap());
        assert_ne!(made[0], made[1]);
        for one in &made {
            let found = fs::symlink_metadata(one).unwrap();
            assert!(found.is_dir());
            assert_eq!(found.mode() & 0o777, 0o700, "{one}");
        }
    }

    #[test]
    fn a_file_that_cannot_be_put_in_place_leaves_nothing_beside_it() {
        let root = tempfile::tempdir().unwrap();
        let at = root.path().join("kept");
        fs::create_dir(&at).unwrap();
        fs::write(at.join("one"), "mine").unwrap();
        assert!(atomic_write(&at, b"new", 0o600).is_err());
        assert_eq!(fs::read_to_string(at.join("one")).unwrap(), "mine");
        assert_eq!(fs::read_dir(root.path()).unwrap().count(), 1);

        let file = root.path().join("file");
        atomic_write(&file, b"old", 0o644).unwrap();
        atomic_write(&file, b"new", 0o600).unwrap();
        assert_eq!(fs::read(&file).unwrap(), b"new");
        assert_eq!(file.metadata().unwrap().mode() & 0o777, 0o600);
    }

    /// hmz-daemon(1), `daemon.lock`: one at a time holds it. It is private to this user by then,
    /// whether it is made as it is taken or was there for others to open.
    #[test]
    fn a_lock_that_is_held_is_private() {
        let root = tempfile::tempdir().unwrap();
        let [new, old] = ["new", "old"].map(|name| root.path().join(name));
        fs::write(&old, "").unwrap();
        fs::set_permissions(&old, fs::Permissions::from_mode(0o644)).unwrap();
        for at in [new, old] {
            let held = FileLock::try_exclusive(&at).unwrap();
            assert!(held.is_some());
            assert_eq!(at.metadata().unwrap().mode() & 0o777, 0o600, "{at:?}");
            assert!(FileLock::try_exclusive(&at).unwrap().is_none());
        }
    }

    /// openrpc.json, `session.hello`, `daemon`: a daemon goes by the name of a machine directory
    /// only this user can write, looked at each time it is asked for.
    #[test]
    fn a_machine_directory_others_can_write_names_no_daemon() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let named = places.daemon_id().unwrap();
        let mode = |to: u32| {
            let to = fs::Permissions::from_mode(to);
            fs::set_permissions(&places.machine, to).unwrap();
        };
        let refused = || {
            let why = places.daemon_id().unwrap_err().to_string();
            let said = "is not a directory only this user can write; remove it";
            assert!(why.ends_with(said), "{why}");
        };
        mode(0o777);
        refused();
        mode(0o700);
        assert_eq!(places.daemon_id().unwrap(), named);
        let elsewhere = root.path().join("elsewhere");
        fs::rename(&places.machine, &elsewhere).unwrap();
        std::os::unix::fs::symlink(&elsewhere, &places.machine).unwrap();
        refused();
    }

    /// openrpc.json, `session.hello`, `daemon`: however many name a machine directory at once,
    /// it has the name of one of them, which all are told, and nothing is left beside it.
    #[test]
    fn a_machine_directory_named_by_many_at_once_has_one_name() {
        for _ in 0..50 {
            let root = tempfile::tempdir().unwrap();
            let at = root.path().join("hmz");
            let begins = std::sync::Barrier::new(8);
            let names: Vec<String> = std::thread::scope(|scope| {
                let naming = [(); 8].map(|()| {
                    scope.spawn(|| {
                        begins.wait();
                        named(&at).unwrap()
                    })
                });
                naming.map(|one| one.join().unwrap()).into()
            });
            let kept = fs::read_to_string(at.join("name")).unwrap();
            assert!(!kept.trim().is_empty());
            assert!(names.iter().all(|one| one == kept.trim()), "{names:?}");
            assert_eq!(fs::read_dir(&at).unwrap().count(), 1);
        }
    }

    /// What is refused names what was being written, or moved into place, and leaves nothing.
    #[test]
    fn what_cannot_be_written_whole_says_why_and_leaves_nothing() {
        let root = tempfile::tempdir().unwrap();
        let (shut, taken) = (root.path().join("shut"), root.path().join("taken"));
        fs::create_dir(&shut).unwrap();
        fs::create_dir_all(taken.join("within")).unwrap();
        fs::set_permissions(&shut, fs::Permissions::from_mode(0o500)).unwrap();
        let begins = |at: &Path| format!("'{}/.", at.display());
        let denied = atomic_write(&shut.join("one"), b"one", 0o600).unwrap_err();
        let denied = denied.to_string();
        let said = format!("[Errno 13] Permission denied: {}one.", begins(&shut));
        assert!(denied.starts_with(&said), "{denied}");
        let taken = atomic_write(&taken, b"one", 0o600).unwrap_err().to_string();
        let said = format!("[Errno 21] Is a directory: {}taken.", begins(root.path()));
        assert!(taken.starts_with(&said), "{taken}");
        assert!(taken.ends_with("/taken'"), "{taken}");
        assert_eq!(fs::read_dir(root.path()).unwrap().count(), 2);
        assert_eq!(fs::read_dir(&shut).unwrap().count(), 0);
    }

    #[test]
    fn of_directories_that_cannot_be_made_the_one_refused_is_named() {
        let root = tempfile::tempdir().unwrap();
        let shut = root.path().join("shut");
        fs::create_dir(&shut).unwrap();
        fs::set_permissions(&shut, fs::Permissions::from_mode(0o500)).unwrap();
        let at = shut.join("one/two/three");
        let said = format!("[Errno 13] Permission denied: '{}/one'", shut.display());
        for tried in [make_private_dir(&at), atomic_write(&at, b"one", 0o600)] {
            assert_eq!(tried.unwrap_err().to_string(), said);
        }
    }

    #[test]
    fn a_directory_is_made_private_and_one_that_is_there_is_left() {
        let root = tempfile::tempdir().unwrap();
        let mode = |at: &Path| fs::metadata(at).unwrap().mode() & 0o777;
        let (plain, at) = (root.path().join("plain"), root.path().join("a/b/c"));
        fs::create_dir(&plain).unwrap();
        make_private_dir(&at).unwrap();
        assert_eq!(mode(&at), 0o700);
        assert_eq!(mode(at.parent().unwrap()), mode(&plain));

        fs::set_permissions(&at, fs::Permissions::from_mode(0o750)).unwrap();
        let linked = root.path().join("linked");
        std::os::unix::fs::symlink(&at, &linked).unwrap();
        for one in [&at, &linked] {
            make_private_dir(one).unwrap();
            assert_eq!(mode(&at), 0o750);
        }

        let file = root.path().join("file");
        fs::write(&file, "").unwrap();
        assert!(make_private_dir(&file).is_err());
    }
}
