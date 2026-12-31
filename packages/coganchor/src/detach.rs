//! What a process held apart from its starter needs: a record's lock, a socket bound in a
//! private directory, streams let go of, files kept from cleaners of temporary files, and the
//! user at the other end of a connection. The controller ([`crate::controller`]) is held so.

use std::fs::{File, OpenOptions};
use std::io;
use std::os::fd::{AsFd, AsRawFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::{MetadataExt, OpenOptionsExt, PermissionsExt};
use std::os::unix::net::UnixListener;
use std::path::{Path, PathBuf};
use std::time::{Duration, SystemTime, UNIX_EPOCH};

use nix::fcntl::{Flock, FlockArg, OFlag};

/// How often a held process's files are touched, so that no cleaner of temporary files takes
/// them.
pub const TOUCHING: Duration = Duration::from_secs(3600);

/// Starts this program over without the callback variable of a turn, where it was started with
/// one: what is held apart serves whoever finds it, and is no process of the turn that happened
/// to start it, all of which go with that. Where that fails, it goes on as it is.
pub(crate) fn of_no_turn() {
    use std::os::unix::process::CommandExt as _;

    if std::env::var_os(crate::cog::callbacks::VARIABLE).is_none() {
        return;
    }
    let mut said = std::env::args_os();
    let name = said.next().unwrap_or_else(|| "coganchor".into());
    if let Ok(me) = crate::transport::ship::my_path() {
        let why = std::process::Command::new(me)
            .arg0(name)
            .args(said)
            .env_remove(crate::cog::callbacks::VARIABLE)
            .exec();
        tracing::warn!("cannot start over apart from the turn: {why}");
    }
}

/// Takes the record's lock, or says who holds it.
pub(crate) fn locked(record: &Path) -> Result<Flock<File>, String> {
    let path = lock_of(record);
    let file = OpenOptions::new()
        .read(true)
        .write(true)
        .create(true)
        .truncate(false)
        .mode(0o600)
        .open(&path)
        .map_err(|e| format!("cannot open {}: {e}", path.display()))?;
    Flock::lock(file, FlockArg::LockExclusiveNonblock).map_err(|(_, errno)| {
        if errno == nix::errno::Errno::EWOULDBLOCK {
            let pid = std::fs::read(record)
                .ok()
                .and_then(|raw| serde_json::from_slice::<serde_json::Value>(&raw).ok())
                .and_then(|record| record.get("pid").and_then(serde_json::Value::as_i64))
                .map_or_else(|| "?".to_owned(), |pid| pid.to_string());
            format!("{} is held by pid {pid}", record.display())
        } else {
            format!("cannot lock {}: {errno}", path.display())
        }
    })
}

/// Binds the socket, in a directory only the user can write.
pub(crate) fn bound(socket: &Path) -> Result<UnixListener, String> {
    let directory = socket.parent().unwrap_or(Path::new("/"));
    let meta = std::fs::symlink_metadata(directory)
        .map_err(|e| format!("cannot read {}: {e}", directory.display()))?;
    if !meta.is_dir()
        || meta.uid() != nix::unistd::getuid().as_raw()
        || meta.permissions().mode() & 0o022 != 0
    {
        return Err(format!(
            "{} is not a directory of this user that nobody else can write",
            directory.display()
        ));
    }
    match std::fs::remove_file(socket) {
        Ok(()) => {}
        Err(e) if e.kind() == io::ErrorKind::NotFound => {}
        Err(e) => return Err(format!("cannot remove {}: {e}", socket.display())),
    }
    let listener =
        bind_long(socket).map_err(|e| format!("cannot listen on {}: {e}", socket.display()))?;
    std::fs::set_permissions(socket, std::fs::Permissions::from_mode(0o600))
        .map_err(|e| format!("cannot set the mode of {}: {e}", socket.display()))?;
    listener
        .set_nonblocking(true)
        .map_err(|e| format!("cannot listen on {}: {e}", socket.display()))?;
    Ok(listener)
}

/// The longest path a Unix socket is bound by, in bytes: macOS's, the shorter of the two.
const LONGEST: usize = 103;

/// Binds a socket however long its path: one too long for an address is bound from inside
/// its directory, which is safe here, where the process has a single thread.
fn bind_long(path: &Path) -> io::Result<UnixListener> {
    if path.as_os_str().len() <= LONGEST {
        return UnixListener::bind(path);
    }
    let (Some(directory), Some(name)) = (path.parent(), path.file_name()) else {
        return UnixListener::bind(path);
    };
    let was = std::env::current_dir()?;
    std::env::set_current_dir(directory)?;
    let bound = UnixListener::bind(name);
    std::env::set_current_dir(was)?;
    bound
}

/// `stream`, connected to `socket`, where the process at the other end is this user's:
/// `PermissionDenied` where it is another user's, or the system names none -- a listener
/// another user put where this user's own was looked for.
pub(crate) fn mine<S: AsFd>(stream: S, socket: &Path) -> std::io::Result<S> {
    if peer_uid(&stream) == Some(nix::unistd::getuid().as_raw()) {
        return Ok(stream);
    }
    Err(std::io::Error::new(
        std::io::ErrorKind::PermissionDenied,
        format!("{} is another user's", socket.display()),
    ))
}

/// The user id of the process at the other end of a Unix-domain stream.
#[cfg(any(target_os = "linux", target_os = "android"))]
pub(crate) fn peer_uid(stream: &impl AsFd) -> Option<u32> {
    nix::sys::socket::getsockopt(stream, nix::sys::socket::sockopt::PeerCredentials)
        .ok()
        .map(|credentials| credentials.uid())
}

/// The user id of the process at the other end of a Unix-domain stream.
#[cfg(not(any(target_os = "linux", target_os = "android")))]
pub(crate) fn peer_uid(stream: &impl AsFd) -> Option<u32> {
    nix::unistd::getpeereid(stream)
        .ok()
        .map(|(uid, _)| uid.as_raw())
}

/// Points descriptor 0 at `/dev/null` and descriptor 1 at what descriptor 2 is.
pub(crate) fn detach_streams() {
    if let Ok(null) = File::open("/dev/null") {
        // SAFETY: dup2 onto the standard descriptors, which nothing else here holds.
        unsafe {
            libc::dup2(null.as_raw_fd(), 0);
            libc::dup2(2, 1);
        }
    }
}

/// Sets a path's access and modification times to now, not following a link.
pub(crate) fn touch(path: &Path) {
    let Ok(name) = std::ffi::CString::new(path.as_os_str().as_bytes()) else {
        return;
    };
    // SAFETY: a valid C string and null times, which mean now.
    unsafe {
        libc::utimensat(
            libc::AT_FDCWD,
            name.as_ptr(),
            std::ptr::null(),
            libc::AT_SYMLINK_NOFOLLOW,
        );
    }
}

/// A close-on-exec pipe, non-blocking at both ends where asked; portable where `pipe2` is not.
pub(crate) fn pipe(nonblocking: bool) -> io::Result<(OwnedFd, OwnedFd)> {
    let (read, write) = nix::unistd::pipe()?;
    for fd in [&read, &write] {
        nix::fcntl::fcntl(
            fd,
            nix::fcntl::FcntlArg::F_SETFD(nix::fcntl::FdFlag::FD_CLOEXEC),
        )?;
        if nonblocking {
            nix::fcntl::fcntl(fd, nix::fcntl::FcntlArg::F_SETFL(OFlag::O_NONBLOCK))?;
        }
    }
    Ok((read, write))
}

/// `<record>.lock`.
pub(crate) fn lock_of(record: &Path) -> PathBuf {
    let mut name = record.as_os_str().to_owned();
    name.push(".lock");
    PathBuf::from(name)
}

/// A path made absolute against the working directory, or as it is where that cannot be.
pub(crate) fn absolute(path: &Path) -> PathBuf {
    std::path::absolute(path).unwrap_or_else(|_| path.to_owned())
}

/// This moment, in seconds since the Unix epoch.
pub(crate) fn now() -> f64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0.0, |since| since.as_secs_f64())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn private() -> tempfile::TempDir {
        let dir = tempfile::tempdir().unwrap();
        std::fs::set_permissions(dir.path(), std::fs::Permissions::from_mode(0o700)).unwrap();
        dir
    }

    #[test]
    fn the_lock_is_beside_the_record() {
        assert_eq!(
            lock_of(Path::new("/m/hosts/ab.json")),
            PathBuf::from("/m/hosts/ab.json.lock")
        );
    }

    #[test]
    fn a_second_lock_on_one_record_names_who_holds_it() {
        let dir = private();
        let record = dir.path().join("one.json");
        std::fs::write(&record, br#"{"pid": 4242}"#).unwrap();
        let _held = locked(&record).unwrap();
        let why = locked(&record).unwrap_err();
        assert!(why.ends_with("is held by pid 4242"), "{why}");
    }

    #[test]
    fn a_socket_is_bound_private_in_a_private_directory() {
        let dir = private();
        let socket = dir.path().join("one.sock");
        let _listener = bound(&socket).unwrap();
        let mode = std::fs::metadata(&socket).unwrap().permissions().mode();
        assert_eq!(mode & 0o777, 0o600);
    }

    #[test]
    fn a_socket_in_a_directory_others_can_write_is_refused() {
        let dir = tempfile::tempdir().unwrap();
        std::fs::set_permissions(dir.path(), std::fs::Permissions::from_mode(0o777)).unwrap();
        let why = bound(&dir.path().join("one.sock")).unwrap_err();
        assert!(why.contains("nobody else can write"), "{why}");
    }

    #[test]
    fn a_pipe_is_closed_on_exec_and_non_blocking_where_asked() {
        let (read, write) = pipe(true).unwrap();
        for fd in [&read, &write] {
            let flags = nix::fcntl::fcntl(fd, nix::fcntl::FcntlArg::F_GETFD).unwrap();
            assert_ne!(flags & libc::FD_CLOEXEC, 0);
            let status = nix::fcntl::fcntl(fd, nix::fcntl::FcntlArg::F_GETFL).unwrap();
            assert_ne!(status & libc::O_NONBLOCK, 0);
        }
    }

    #[test]
    fn a_path_is_made_absolute() {
        assert!(absolute(Path::new("relative")).is_absolute());
        assert!(now() > 1.0e9);
    }
}
