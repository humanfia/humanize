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
    #[cfg(target_os = "linux")]
    let through = Through::new(above)?;
    #[cfg(not(target_os = "linux"))]
    let through = {
        let places = super::Places::resolve().map_err(std::io::Error::other)?;
        let bases = [super::temporary(), places.state];
        Through::new(above, short_base(&bases, name, SOCKET_LONGEST)?)?
    };
    Ok(Reached {
        at: through.at().join(name),
        _through: Some(through),
    })
}

#[cfg(target_os = "linux")]
use Held as Through;
#[cfg(not(target_os = "linux"))]
use Linked as Through;

/// The socket's directory, held open.
#[cfg(target_os = "linux")]
struct Held(std::fs::File);

#[cfg(target_os = "linux")]
impl Held {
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

/// What a link's directory is called, as `mkdtemp` fills it in, and the link in it.
#[cfg(any(test, not(target_os = "linux")))]
const LINKED: (&str, &str) = ("hmz.XXXXXXXX", "at");

/// The first of these directories in which a link leaves a socket's path within `longest`.
#[cfg(any(test, not(target_os = "linux")))]
fn short_base<'a>(
    bases: &'a [PathBuf],
    name: &std::ffi::OsStr,
    longest: usize,
) -> Result<&'a Path> {
    let within = |base: &&PathBuf| {
        let at = base.join(LINKED.0).join(LINKED.1).join(name);
        at.as_os_str().len() <= longest
    };
    let found = bases.iter().find(within).map(PathBuf::as_path);
    found.ok_or_else(|| {
        let why = format!(
            "its path is longer than the {longest} bytes a socket's may be, and so is every way \
             to it: set XDG_RUNTIME_DIR or TMPDIR to a directory with a shorter path"
        );
        std::io::Error::new(std::io::ErrorKind::InvalidInput, why)
    })
}

/// A directory of its own, which nobody else can write, with a link to the socket's.
#[cfg(any(test, not(target_os = "linux")))]
struct Linked(PathBuf);

#[cfg(any(test, not(target_os = "linux")))]
impl Linked {
    fn new(above: &Path, base: &Path) -> Result<Self> {
        // One that is not there is an error here, as it is where it is opened.
        std::fs::metadata(above)?;
        let through = Self(nix::unistd::mkdtemp(&base.join(LINKED.0))?);
        std::os::unix::fs::symlink(above, through.at())?;
        Ok(through)
    }

    fn at(&self) -> PathBuf {
        self.0.join(LINKED.1)
    }
}

#[cfg(any(test, not(target_os = "linux")))]
impl Drop for Linked {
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
    /// directory and the state one, and nothing at all where the system has a way of its own.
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
        let allowed = if cfg!(target_os = "linux") {
            vec!["/proc/self/fd".into()]
        } else {
            vec![
                super::super::temporary(),
                super::super::Places::resolve().unwrap().state,
            ]
        };
        let is_allowed = allowed.iter().any(|base| way.at.starts_with(base));
        assert!(is_allowed, "{}", way.at.display());
        let _bound = UnixListener::bind(&way.at).unwrap();
        assert!(far.exists());
        drop(way);
        UnixStream::connect(&reached(&far).unwrap().at).unwrap();
        assert!(far.exists());
        assert!(reached(&root.path().join("n".repeat(200)).join("s")).is_err());
    }

    /// hmz-daemon(1), ENVIRONMENT: a machine directory in a `TMPDIR` that is long itself is reached
    /// through the state directory, with a Mac's limit as with any.
    #[test]
    fn a_link_is_made_where_it_is_short_enough() {
        let mac = PathBuf::from(format!("/private/var/folders/zz/{}/T", "z".repeat(70)));
        let state = PathBuf::from("/Users/somebody/.local/state/hmz");
        let name = "ingress.sock".as_ref();
        let of = |bases: &[&PathBuf]| {
            let bases: Vec<_> = bases.iter().map(|&one| one.clone()).collect();
            let base = short_base(&bases, name, SOCKET_LONGEST);
            base.map(Path::to_owned).map_err(|why| why.to_string())
        };
        // The socket itself is too long there, and a link there is longer.
        assert!(mac.join("hmz-501").join(name).as_os_str().len() > SOCKET_LONGEST);
        assert_eq!(of(&[&mac, &state]), Ok(state.clone()));
        assert_eq!(of(&[&"/tmp".into(), &state]), Ok("/tmp".into()));
        let why = of(&[&mac, &mac]).unwrap_err();
        assert!(why.contains("set XDG_RUNTIME_DIR or TMPDIR"), "{why}");
        // To the byte.
        let base = |long: usize| PathBuf::from(format!("/{}", "b".repeat(long - 1)));
        let most = SOCKET_LONGEST - "/hmz.XXXXXXXX/at/ingress.sock".len();
        assert_eq!(of(&[&base(most + 1), &base(most)]), Ok(base(most)));
    }

    #[test]
    fn a_link_reaches_a_socket_and_goes_with_its_way() {
        let root = tempfile::tempdir().unwrap();
        let far = root.path().join("d".repeat(200));
        let base = root.path().join("b");
        fs::create_dir(&far).unwrap();
        fs::create_dir(&base).unwrap();
        let way = Linked::new(&far, &base).unwrap();
        let _bound = UnixListener::bind(way.at().join("s")).unwrap();
        UnixStream::connect(way.at().join("s")).unwrap();
        drop(way);
        assert!(far.join("s").exists());
        assert_eq!(fs::read_dir(&base).unwrap().count(), 0);
    }
}
