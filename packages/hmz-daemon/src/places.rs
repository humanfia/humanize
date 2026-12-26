//! XDG and machine directory resolution, atomic file writes, and file locking.

use std::env;
use std::fs::{self, File, OpenOptions};
use std::io::{ErrorKind, Write};
use std::os::unix::fs::{DirBuilderExt, MetadataExt, OpenOptionsExt, PermissionsExt};
use std::os::unix::io::AsRawFd;
use std::path::{Path, PathBuf};

use anyhow::{Context, Result, bail};
use sha2::{Digest, Sha256};

#[derive(Debug, Clone)]
pub struct Places {
    pub config: PathBuf,
    pub data: PathBuf,
    pub state: PathBuf,
    pub cache: PathBuf,
    pub machine: PathBuf,
}

impl Places {
    /// Places of a test's own, each a directory of `root`.
    #[cfg(any(test, feature = "fakes"))]
    pub fn under(root: &Path) -> Self {
        let at = |name: &str| root.join(name).join("hmz");
        Self {
            config: at("config"),
            data: at("data"),
            state: at("state"),
            cache: at("cache"),
            machine: at("run"),
        }
    }

    pub fn resolve() -> Self {
        let home = env::home_dir().unwrap_or_else(|| PathBuf::from("/tmp"));

        let xdg = |var: &str, default_sub: &str| -> PathBuf {
            if let Some(val) = env::var_os(var) {
                let p = PathBuf::from(val);
                if p.is_absolute() {
                    return p.join("hmz");
                }
            }
            home.join(default_sub).join("hmz")
        };

        let config = xdg("XDG_CONFIG_HOME", ".config");
        let data = xdg("XDG_DATA_HOME", ".local/share");
        let state = xdg("XDG_STATE_HOME", ".local/state");
        let cache = xdg("XDG_CACHE_HOME", ".cache");
        let machine = resolve_machine_dir();

        Self {
            config,
            data,
            state,
            cache,
            machine,
        }
    }

    pub fn ensure_dirs(&self) -> Result<()> {
        ensure_own_dir(&self.machine)?;
        for dir in [&self.config, &self.data, &self.state, &self.cache] {
            ensure_private_dir(dir)?;
        }
        ensure_private_dir(&self.machine.join("hosts"))?;
        Ok(())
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
        ensure_private_dir(&self.state)?;
        let holding = self.state.canonicalize()?.join("nofolder");
        if holding.is_symlink() {
            bail!(
                "{} is not a current folderless workspace directory",
                holding.display()
            );
        }
        ensure_private_dir(&holding)?;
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
            .or_else(|| env::var("USER").ok())
            .or_else(|| {
                let user = nix::unistd::User::from_uid(nix::unistd::getuid());
                user.ok().flatten().map(|one| one.name)
            })
            .filter(|name| !name.is_empty())
            .unwrap_or_else(|| "somebody".to_owned())
    }

    pub fn host_record(&self, workspace: &str, slot: &str) -> PathBuf {
        self.machine
            .join("hosts")
            .join(format!("{}.json", Self::host_key(workspace, slot)))
    }
}

/// What a machine directory is called, named at random by whoever asks first. Linked into place,
/// so that of two that ask at once both read the name of one.
fn named(machine: &Path) -> Result<String> {
    let at = machine.join("name");
    if let Ok(said) = fs::read_to_string(&at)
        && !said.trim().is_empty()
    {
        return Ok(said.trim().to_owned());
    }
    fs::create_dir_all(machine.parent().unwrap_or(machine))?;
    ensure_own_dir(machine)?;
    let made = uuid::Uuid::new_v4().simple().to_string();
    let beside = machine.join(format!(".name.{}.new", &made[..16]));
    let mut file = OpenOptions::new()
        .write(true)
        .create_new(true)
        .mode(0o600)
        .open(&beside)?;
    let name = uuid::Uuid::new_v4().simple().to_string();
    let linked = writeln!(file, "{name}").and_then(|()| match fs::hard_link(&beside, &at) {
        Err(why) if why.kind() == ErrorKind::AlreadyExists => Ok(()),
        said => said,
    });
    let _ = fs::remove_file(&beside);
    linked?;
    Ok(fs::read_to_string(&at)?.trim().to_owned())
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
    let found = fs::symlink_metadata(at).with_context(|| at.display().to_string())?;
    let own = found.is_dir() && found.uid() == nix::unistd::getuid().as_raw();
    if !own || found.mode() & 0o022 != 0 {
        let at = at.display();
        bail!("{at} is not a directory only this user can write; remove it");
    }
    Ok(())
}

/// The longest path of a Unix socket, in bytes: a Mac's, the shortest there is.
const SOCKET_LONGEST: usize = 103;

/// A way to a socket short enough to bind or to connect to: its path, or where that is too long
/// one through a link under `/tmp`, taken away once this is dropped.
pub struct Reached {
    pub at: PathBuf,
    linked: Option<PathBuf>,
}

pub fn reached(socket: &Path) -> std::io::Result<Reached> {
    let whole = |at: &Path| Reached {
        at: at.to_owned(),
        linked: None,
    };
    let (Some(above), Some(name)) = (socket.parent(), socket.file_name()) else {
        return Ok(whole(socket));
    };
    if socket.as_os_str().len() <= SOCKET_LONGEST {
        return Ok(whole(socket));
    }
    let made = nix::unistd::mkdtemp("/tmp/hmz.XXXXXXXX")?;
    let mut reached = whole(&made.join("at").join(name));
    reached.linked = Some(made.clone());
    std::os::unix::fs::symlink(above, made.join("at"))?;
    Ok(reached)
}

impl Drop for Reached {
    fn drop(&mut self) {
        if let Some(made) = &self.linked {
            let _ = fs::remove_file(made.join("at"));
            let _ = fs::remove_dir(made);
        }
    }
}

/// Makes a directory private to this user. One that cannot be made so, on a file system that is
/// only read say, is taken as it is where nobody else can write it.
pub fn ensure_private_dir(dir: &Path) -> Result<()> {
    fs::create_dir_all(dir).with_context(|| format!("create dir {}", dir.display()))?;
    if let Err(why) = fs::set_permissions(dir, fs::Permissions::from_mode(0o700))
        && !fs::metadata(dir).is_ok_and(|found| found.mode() & 0o022 == 0)
    {
        return Err(why).with_context(|| format!("{} is not private", dir.display()));
    }
    Ok(())
}

/// Writes a file whole: beside it first, then in its place, so that whoever reads it finds the
/// old one or the new one. Where it cannot, nothing is left beside it.
pub fn atomic_write(path: &Path, bytes: &[u8], mode: u32) -> Result<()> {
    let parent = path
        .parent()
        .ok_or_else(|| anyhow::anyhow!("path has no parent: {}", path.display()))?;
    fs::create_dir_all(parent)?;
    let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("file");
    let beside = parent.join(format!(".{name}.{}.hmz-tmp", uuid::Uuid::new_v4().simple()));
    let written = write_beside(&beside, bytes, mode).and_then(|()| {
        fs::rename(&beside, path)
            .with_context(|| format!("rename {} -> {}", beside.display(), path.display()))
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
        .with_context(|| format!("create temp {}", at.display()))?;
    file.set_permissions(fs::Permissions::from_mode(mode))?;
    file.write_all(bytes)?;
    Ok(file.sync_all()?)
}

/// Exclusive advisory `flock(2)` guard.
pub struct FileLock {
    _file: File,
}

impl FileLock {
    pub fn try_exclusive(path: &Path) -> Result<Option<Self>> {
        if let Some(parent) = path.parent() {
            ensure_private_dir(parent)?;
        }
        let file = OpenOptions::new()
            .create(true)
            .read(true)
            .write(true)
            .truncate(false)
            .open(path)?;
        let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o600));
        let rc = unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX | libc::LOCK_NB) };
        if rc == 0 {
            Ok(Some(Self { _file: file }))
        } else {
            let err = std::io::Error::last_os_error();
            if err.raw_os_error() == Some(libc::EWOULDBLOCK) {
                Ok(None)
            } else {
                bail!("flock {}: {err}", path.display());
            }
        }
    }

    pub fn exclusive(path: &Path) -> Result<Self> {
        if let Some(parent) = path.parent() {
            ensure_private_dir(parent)?;
        }
        let file = OpenOptions::new()
            .create(true)
            .read(true)
            .write(true)
            .truncate(false)
            .open(path)?;
        let _ = fs::set_permissions(path, fs::Permissions::from_mode(0o600));
        let rc = unsafe { libc::flock(file.as_raw_fd(), libc::LOCK_EX) };
        if rc != 0 {
            bail!(
                "flock {}: {}",
                path.display(),
                std::io::Error::last_os_error()
            );
        }
        Ok(Self { _file: file })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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

    #[test]
    fn a_directory_that_cannot_be_made_private_is_refused() {
        let shared = Path::new("/tmp");
        let found = fs::metadata(shared).unwrap();
        // Another's that anybody can write, which is only so for who may not change it.
        if nix::unistd::getuid().is_root()
            || found.uid() == nix::unistd::getuid().as_raw()
            || found.mode() & 0o022 == 0
        {
            return;
        }
        let why = ensure_private_dir(shared).unwrap_err().to_string();
        assert_eq!(why, "/tmp is not private");
    }

    #[test]
    fn a_socket_is_reached_however_long_its_path() {
        let root = tempfile::tempdir().unwrap();
        let short = root.path().join("s");
        assert_eq!(reached(&short).unwrap().at, short);
        let far = root.path().join("d".repeat(200));
        fs::create_dir(&far).unwrap();
        let far = far.join("s");
        let way = reached(&far).unwrap();
        assert!(way.at.as_os_str().len() <= SOCKET_LONGEST);
        let _bound = std::os::unix::net::UnixListener::bind(&way.at).unwrap();
        assert!(far.exists());
        let made = way.linked.clone().unwrap();
        drop(way);
        assert!(!made.exists() && far.exists());
    }
}
