//! Humanize directory resolution (`CONFIG`, `DATA`, `MDIR`) and Unix socket peer UID verification.

use std::env;
use std::ffi::{OsStr, OsString};
use std::io;
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::MetadataExt;
use std::path::{Path, PathBuf};

use tokio::net::UnixStream;

pub const DAEMON_SOCK: &str = "daemon.sock";
pub const INGRESS_SOCK: &str = "ingress.sock";
pub const DAEMON_RECORD: &str = "daemon.json";
pub const DAEMON_LOG: &str = "daemon.log";

fn env_non_empty(name: &str) -> Option<PathBuf> {
    env::var_os(name)
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
}

/// The home of the user this runs as: `HOME`, else what `/etc/passwd` has. An empty one, and none,
/// is `/`.
fn home_dir() -> PathBuf {
    let home = env::var_os("HOME").or_else(|| {
        let users = std::fs::read("/etc/passwd").ok()?;
        home_in(&users, nix::unistd::geteuid().as_raw())
    });
    let home = home.filter(|one| !one.is_empty());
    home.map_or_else(|| PathBuf::from("/"), PathBuf::from)
}

/// The home of the first entry of a user's number. Read here, as the C library may ask a directory
/// service, or have no way to.
fn home_in(users: &[u8], uid: u32) -> Option<OsString> {
    users.split(|one| *one == b'\n').find_map(|line| {
        let entry: Vec<&[u8]> = line.split(|one| *one == b':').collect();
        let [_, _, number, _, _, home, _] = entry.as_slice() else {
            return None;
        };
        let number: u32 = std::str::from_utf8(number).ok()?.parse().ok()?;
        (number == uid && !line.starts_with(b"#")).then(|| OsStr::from_bytes(home).to_owned())
    })
}

/// `hmz` in the base directory a variable names, or in `otherwise` of the home directory where
/// that is no whole path: as `hmz-daemon` finds it.
fn based(name: &str, otherwise: &str) -> PathBuf {
    let named = env_non_empty(name).filter(|at| at.is_absolute());
    named
        .unwrap_or_else(|| home_dir().join(otherwise))
        .join("hmz")
}

/// Configuration directory: `$XDG_CONFIG_HOME/hmz`, else `~/.config/hmz`.
pub fn config_dir() -> PathBuf {
    based("XDG_CONFIG_HOME", ".config")
}

/// Data directory: `$XDG_DATA_HOME/hmz`, else `~/.local/share/hmz`.
pub fn data_dir() -> PathBuf {
    based("XDG_DATA_HOME", ".local/share")
}

/// Machine runtime directory: `$XDG_RUNTIME_DIR/hmz` when absolute and owned by the current user,
/// otherwise `hmz-<uid>` in the temporary directory, which `hmz-daemon` finds alike.
pub fn machine_dir() -> PathBuf {
    let uid = nix::unistd::geteuid().as_raw();
    if let Some(xdg) = env_non_empty("XDG_RUNTIME_DIR")
        && xdg.is_absolute()
        && let Ok(meta) = std::fs::metadata(&xdg)
        && meta.is_dir()
        && meta.uid() == uid
    {
        return xdg.join("hmz");
    }
    temporary().join(format!("hmz-{uid}"))
}

/// The first of `TMPDIR`, `TEMP`, `TMP` and the usual places a file can be made in.
fn temporary() -> PathBuf {
    use nix::unistd::{AccessFlags, access};
    let named = ["TMPDIR", "TEMP", "TMP"].map(env_non_empty);
    let usual = ["/tmp", "/var/tmp", "/usr/tmp"].map(|at| Some(PathBuf::from(at)));
    let writable = |at: &PathBuf| {
        let how = AccessFlags::W_OK | AccessFlags::X_OK;
        at.is_absolute() && at.is_dir() && access(at, how).is_ok()
    };
    let mut all = named.into_iter().chain(usual).flatten();
    all.find(writable).unwrap_or_else(|| PathBuf::from("/tmp"))
}

pub fn secrets_path() -> PathBuf {
    data_dir().join("secrets.json")
}

pub fn settings_path() -> PathBuf {
    config_dir().join("settings.toml")
}

pub fn daemon_socket_path() -> PathBuf {
    machine_dir().join(DAEMON_SOCK)
}

pub fn ingress_socket_path() -> PathBuf {
    machine_dir().join(INGRESS_SOCK)
}

/// The uid of whoever is at the other end of a connection. One that has said all it had to and closed
/// since is still told from another user's.
#[cfg(not(target_os = "macos"))]
fn peer(stream: &UnixStream) -> io::Result<u32> {
    Ok(stream.peer_cred()?.uid())
}

/// The same, of what macOS kept as it connected: `peer_cred` asks for its pid too, which macOS says
/// of nobody that has closed.
#[cfg(target_os = "macos")]
fn peer(stream: &UnixStream) -> io::Result<u32> {
    Ok(nix::unistd::getpeereid(stream)?.0.as_raw())
}

/// Verifies that the connected Unix socket's peer UID matches our effective UID.
pub fn verify_peer_uid(stream: &UnixStream, label: &str) -> io::Result<()> {
    let expected = nix::unistd::geteuid().as_raw();
    let uid = peer(stream)?;
    if uid != expected {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            format!("{label} belongs to uid {uid}, not {expected}"),
        ));
    }
    Ok(())
}

/// The longest path of a socket Linux takes, in bytes.
#[cfg(target_os = "linux")]
const SOCKET_LONGEST: usize = 107;

/// Connects to a socket whose path is too long for one through its directory, held open meanwhile.
#[cfg(target_os = "linux")]
async fn connect_through_directory(path: &Path) -> io::Result<UnixStream> {
    use std::os::fd::AsRawFd;
    use std::os::unix::fs::OpenOptionsExt;
    let (Some(above), Some(name)) = (path.parent(), path.file_name()) else {
        return Err(io::ErrorKind::InvalidInput.into());
    };
    let held = std::fs::OpenOptions::new()
        .read(true)
        .custom_flags(nix::libc::O_PATH | nix::libc::O_DIRECTORY)
        .open(above)?;
    let short = PathBuf::from(format!("/proc/self/fd/{}", held.as_raw_fd()));
    UnixStream::connect(short.join(name)).await
}

async fn connect(path: &Path) -> io::Result<UnixStream> {
    #[cfg(target_os = "linux")]
    if path.as_os_str().len() > SOCKET_LONGEST {
        return connect_through_directory(path).await;
    }
    UnixStream::connect(path).await
}

/// Connects to a Unix domain socket and verifies its peer UID before returning.
pub async fn connect_verified_unix(path: &Path) -> io::Result<UnixStream> {
    let stream = connect(path).await?;
    verify_peer_uid(&stream, &path.display().to_string())?;
    Ok(stream)
}
