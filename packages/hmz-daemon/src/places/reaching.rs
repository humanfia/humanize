//! Short ways to sockets whose paths are too long for one.

use std::io::Result;
use std::path::{Path, PathBuf};

/// The longest path of a Unix socket, in bytes: a Mac's, the shortest there is.
const SOCKET_LONGEST: usize = 103;

/// A way to a socket short enough to bind or to connect to, for as long as this is held.
pub struct Reached {
    pub at: PathBuf,
    /// What the way goes through, where it is not the socket's own path.
    _through: Option<Through>,
}

pub fn reached(socket: &Path) -> Result<Reached> {
    let far = socket.as_os_str().len() > SOCKET_LONGEST;
    let (Some(above), Some(name), true) = (socket.parent(), socket.file_name(), far) else {
        return Ok(Reached {
            at: socket.to_owned(),
            _through: None,
        });
    };
    let through = Through::new(above)?;
    Ok(Reached {
        at: through.at().join(name),
        _through: Some(through),
    })
}

/// The socket's directory, held open.
#[cfg(target_os = "linux")]
struct Through(std::fs::File);

#[cfg(target_os = "linux")]
impl Through {
    fn new(above: &Path) -> Result<Self> {
        use std::os::unix::fs::OpenOptionsExt;
        let how = libc::O_PATH | libc::O_DIRECTORY;
        let mut opens = std::fs::OpenOptions::new();
        opens.read(true).custom_flags(how).open(above).map(Self)
    }

    fn at(&self) -> PathBuf {
        use std::os::fd::AsRawFd;
        PathBuf::from(format!("/proc/self/fd/{}", self.0.as_raw_fd()))
    }
}

/// A directory of its own in the temporary one, with a link to the socket's.
#[cfg(not(target_os = "linux"))]
struct Through(PathBuf);

#[cfg(not(target_os = "linux"))]
impl Through {
    fn new(above: &Path) -> Result<Self> {
        let made = nix::unistd::mkdtemp(&super::temporary().join("hmz.XXXXXXXX"))?;
        let through = Self(made);
        std::os::unix::fs::symlink(above, through.at())?;
        Ok(through)
    }

    fn at(&self) -> PathBuf {
        self.0.join("at")
    }
}

#[cfg(not(target_os = "linux"))]
impl Drop for Through {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(self.at());
        let _ = std::fs::remove_dir(&self.0);
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::os::unix::net::{UnixListener, UnixStream};

    use super::*;

    /// effects.yaml, filesystem: on the way to a socket nothing is made outside the temporary
    /// directory, and nothing at all where the system has a way of its own.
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
        let own = cfg!(target_os = "linux") && way.at.starts_with("/proc/self/fd");
        assert!(
            own || way.at.starts_with(super::super::temporary()),
            "{}",
            way.at.display()
        );
        let _bound = UnixListener::bind(&way.at).unwrap();
        assert!(far.exists());
        drop(way);
        UnixStream::connect(&reached(&far).unwrap().at).unwrap();
        assert!(far.exists());
        assert!(reached(&root.path().join("n".repeat(200)).join("s")).is_err());
    }
}
