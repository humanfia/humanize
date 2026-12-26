//! Files carried in pieces over a session, each by a handle.
//!
//! A handle is of the session that made it, and ends with it, once closed, once unused for ten
//! minutes, or once a method has taken what it holds; what it kept on disk goes with it.

use std::collections::{HashMap, HashSet};
use std::fs::{DirBuilder, File, OpenOptions};
use std::io::{self, ErrorKind};
use std::os::unix::fs::{DirBuilderExt, FileExt, OpenOptionsExt};
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use base64::Engine;
use base64::engine::general_purpose::{STANDARD, URL_SAFE_NO_PAD};
use base64::engine::{DecodePaddingMode, GeneralPurpose, GeneralPurposeConfig};

use crate::epic::{numbered, whole};
use crate::places::make_private_dir;
use crate::rpc::RpcError;
use crate::seam::reach::{Clock, SystemClock};
use crate::session::{Session, lock};

/// The most bytes one piece carries.
pub const CHUNK: usize = 1 << 20;
/// The most bytes a file sent may have.
pub const LARGEST: u64 = 1 << 31;
/// How long a handle nobody uses is kept.
const UNUSED: Duration = Duration::from_secs(600);

/// Base64 as every client writes it, taken from one that leaves bits set past its last byte.
const LENIENT: GeneralPurpose = GeneralPurpose::new(
    &base64::alphabet::STANDARD,
    GeneralPurposeConfig::new()
        .with_decode_allow_trailing_bits(true)
        .with_decode_padding_mode(DecodePaddingMode::RequireCanonical),
);

/// A directory of its own in the cache, gone with everything in it once dropped.
#[derive(Debug)]
pub struct Scratch(PathBuf);

impl Scratch {
    pub fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

/// A file a session sent, whole, taken out of its handle.
#[derive(Debug)]
pub struct Taken {
    /// What the session called it, which may be no file's name.
    pub name: String,
    pub path: PathBuf,
    _held: Scratch,
}

enum Carried {
    Reads {
        file: File,
        size: u64,
        /// The directory it is in, where the handle is what keeps it.
        _held: Option<Scratch>,
    },
    Writes {
        file: File,
        name: String,
        size: u64,
        written: u64,
        path: PathBuf,
        held: Scratch,
    },
}

/// What a handle holds, or None once a method took it.
type Holding = Arc<Mutex<Option<Carried>>>;

struct Open {
    session: usize,
    writes: bool,
    used: Instant,
    holding: Holding,
}

#[derive(Default)]
struct Handles {
    open: HashMap<String, Open>,
    /// The sessions whose end is waited for.
    watched: HashSet<usize>,
}

struct Kept {
    root: PathBuf,
    clock: Arc<dyn Clock>,
    handles: Mutex<Handles>,
}

/// Every handle open at this daemon.
#[derive(Clone)]
pub struct FileStore(Arc<Kept>);

fn unknown(handle: &str) -> RpcError {
    RpcError::not_found(format!("There is no file {handle}."))
}

fn failed(why: &io::Error) -> RpcError {
    RpcError::internal(numbered(why))
}

/// A session, told apart from every other for as long as it is watched or calls.
fn which(session: &Arc<Session>) -> usize {
    Arc::as_ptr(session) as usize
}

impl FileStore {
    pub fn new(cache: &Path) -> Self {
        Self::timed(cache, Arc::new(SystemClock))
    }

    pub fn timed(cache: &Path, clock: Arc<dyn Clock>) -> Self {
        Self(Arc::new(Kept {
            root: cache.join("files"),
            clock,
            handles: Mutex::default(),
        }))
    }

    /// Makes a directory for one file a handle is to carry, or a method is to make.
    pub fn scratch(&self) -> io::Result<Scratch> {
        make_private_dir(&self.0.root).map_err(io::Error::other)?;
        loop {
            let name = hex::encode(rand::random::<[u8; 4]>());
            let at = self.0.root.join(format!("hmz.{name}"));
            match DirBuilder::new().mode(0o700).create(&at) {
                Ok(()) => return Ok(Scratch(at)),
                Err(why) if why.kind() == ErrorKind::AlreadyExists => {}
                Err(why) => return Err(io::Error::new(why.kind(), whole(&why, &at))),
            }
        }
    }

    /// Opens a handle a session sends a file of `size` bytes through.
    pub fn create(&self, session: &Arc<Session>, name: &str, size: u64) -> io::Result<String> {
        let held = self.scratch()?;
        let path = held.path().join("bytes");
        let file = OpenOptions::new()
            .write(true)
            .create_new(true)
            .mode(0o600)
            .open(&path)?;
        let name = name.to_owned();
        Ok(self.made(
            session,
            Carried::Writes {
                file,
                name,
                size,
                written: 0,
                path,
                held,
            },
        ))
    }

    /// Opens a handle a session reads a file through, and what keeps that file, if the handle
    /// is to.
    pub fn reading(
        &self,
        session: &Arc<Session>,
        file: File,
        held: Option<Scratch>,
    ) -> io::Result<String> {
        let size = file.metadata()?.len();
        let _held = held;
        Ok(self.made(session, Carried::Reads { file, size, _held }))
    }

    fn made(&self, session: &Arc<Session>, carried: Carried) -> String {
        let handle = URL_SAFE_NO_PAD.encode(rand::random::<[u8; 16]>());
        let of = which(session);
        let mut handles = self.0.handles();
        handles.open.insert(
            handle.clone(),
            Open {
                session: of,
                writes: matches!(carried, Carried::Writes { .. }),
                used: self.0.clock.now(),
                holding: Arc::new(Mutex::new(Some(carried))),
            },
        );
        if session.peer().is_some() && handles.watched.insert(of) {
            // Held by its watcher until its handles are gone: no other session is at its
            // address until then.
            let (kept, session) = (self.0.clone(), session.clone());
            tokio::spawn(async move {
                if let Some(peer) = session.peer() {
                    peer.closed().await;
                }
                kept.ended(which(&session));
            });
        }
        handle
    }

    /// What a handle of a session's holds, marked used now.
    fn found(
        &self,
        session: &Arc<Session>,
        handle: &str,
        writes: bool,
    ) -> Result<Holding, RpcError> {
        let mut handles = self.0.handles();
        let one = handles.open.get_mut(handle);
        let one = one.filter(|one| one.session == which(session) && one.writes == writes);
        let one = one.ok_or_else(|| unknown(handle))?;
        one.used = self.0.clock.now();
        Ok(one.holding.clone())
    }

    /// Writes a piece where the last one ended, and answers how much is written.
    pub fn write(
        &self,
        session: &Arc<Session>,
        handle: &str,
        offset: u64,
        data: &str,
    ) -> Result<u64, RpcError> {
        const TOO_MUCH: &str = "That is more than a call here may carry.";
        if data.len() > CHUNK.div_ceil(3) * 4 {
            return Err(RpcError::new(413, TOO_MUCH));
        }
        let data = LENIENT
            .decode(data)
            .map_err(|_| RpcError::invalid_params("data is not base64."))?;
        if data.len() > CHUNK {
            return Err(RpcError::new(413, TOO_MUCH));
        }
        let holding = self.found(session, handle, true)?;
        let mut holding = lock(&holding);
        let Some(Carried::Writes {
            file,
            size,
            written,
            ..
        }) = &mut *holding
        else {
            return Err(unknown(handle));
        };
        if offset != *written {
            return Err(RpcError::conflict(format!("Write at {written}.")));
        }
        if *written + data.len() as u64 > *size {
            let why = format!("That is more than the {size} bytes declared.");
            return Err(RpcError::new(413, why));
        }
        // At its place rather than appended: what a write that failed left is written over.
        file.write_all_at(&data, *written)
            .map_err(|why| failed(&why))?;
        *written += data.len() as u64;
        Ok(*written)
    }

    /// At most `length` bytes from `offset`, in base64, and whether the file ends there.
    pub fn read(
        &self,
        session: &Arc<Session>,
        handle: &str,
        offset: u64,
        length: usize,
    ) -> Result<(String, bool), RpcError> {
        let holding = self.found(session, handle, false)?;
        let holding = lock(&holding);
        let Some(Carried::Reads { file, size, .. }) = &*holding else {
            return Err(unknown(handle));
        };
        let left = usize::try_from(size.saturating_sub(offset)).unwrap_or(usize::MAX);
        let mut data = vec![0; length.min(CHUNK).min(left)];
        let mut read = 0;
        while read < data.len() {
            match file.read_at(&mut data[read..], offset + read as u64) {
                // Cut since it was opened: it ends here.
                Ok(0) => break,
                Ok(more) => read += more,
                Err(why) if why.kind() == ErrorKind::Interrupted => {}
                Err(why) => return Err(failed(&why)),
            }
        }
        let ends = read < data.len() || offset.saturating_add(read as u64) >= *size;
        Ok((STANDARD.encode(&data[..read]), ends))
    }

    /// Ends a handle of a session's.
    pub fn close(&self, session: &Arc<Session>, handle: &str) -> Result<(), RpcError> {
        let mut handles = self.0.handles();
        let one = handles.open.get(handle);
        if one.is_none_or(|one| one.session != which(session)) {
            return Err(unknown(handle));
        }
        let gone = handles.open.remove(handle);
        drop(handles);
        drop(gone);
        Ok(())
    }

    /// Takes a file sent out of its handle, which is no more, whole or not.
    pub fn taken(&self, session: &Arc<Session>, handle: &str) -> Result<Taken, RpcError> {
        let holding = self.found(session, handle, true)?;
        self.0.handles().open.remove(handle);
        let Some(Carried::Writes {
            name,
            size,
            written,
            path,
            held,
            ..
        }) = lock(&holding).take()
        else {
            return Err(unknown(handle));
        };
        if written < size {
            return Err(RpcError::conflict("The file is not whole yet."));
        }
        let _held = held;
        Ok(Taken { name, path, _held })
    }
}

impl Kept {
    /// The handles, those unused too long ended.
    fn handles(&self) -> std::sync::MutexGuard<'_, Handles> {
        let now = self.clock.now();
        let mut handles = lock(&self.handles);
        handles
            .open
            .retain(|_, one| now.saturating_duration_since(one.used) <= UNUSED);
        handles
    }

    fn ended(&self, session: usize) {
        let mut handles = lock(&self.handles);
        handles.watched.remove(&session);
        handles.open.retain(|_, one| one.session != session);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::api::DaemonApp;
    use crate::places::Places;
    use crate::seam::fake::FakeClock;
    use crate::session::{Carried as From, Sessions};

    /// A session, and the client's end of it.
    fn session(root: &tempfile::TempDir) -> (Arc<Session>, tokio::io::DuplexStream) {
        let app = DaemonApp::new(Places::under(root.path()));
        let (here, there) = tokio::io::duplex(64);
        let pipe = tokio::io::split(here);
        (
            Sessions::admit(&app, pipe, From::local(), || true).unwrap(),
            there,
        )
    }

    fn store() -> (tempfile::TempDir, Arc<FakeClock>, FileStore) {
        let root = tempfile::tempdir().unwrap();
        let clock = FakeClock::new(false);
        let store = FileStore::timed(root.path(), clock.clone());
        (root, clock, store)
    }

    fn held(root: &tempfile::TempDir) -> usize {
        std::fs::read_dir(root.path().join("files")).map_or(0, Iterator::count)
    }

    /// What a handle carries is in a directory nobody else can look into.
    #[test]
    fn a_scratch_directory_is_private() {
        use std::os::unix::fs::PermissionsExt;
        let (_root, _clock, store) = store();
        let held = store.scratch().unwrap();
        let name = held.path().file_name().unwrap().to_str().unwrap();
        assert!(name.len() > 4 && name.starts_with("hmz."), "{name}");
        for one in [held.path(), held.path().parent().unwrap()] {
            let mode = one.metadata().unwrap().permissions().mode();
            assert_eq!(mode & 0o777, 0o700, "{}", one.display());
        }
    }

    /// REQ-DAEMON-035: a handle lasts as long as it is used, and ten minutes more.
    #[tokio::test]
    async fn a_handle_unused_is_gone() {
        let (root, clock, store) = store();
        let (session, _client) = session(&root);
        let handle = store.create(&session, "a", 6).unwrap();
        for at in [0, 3] {
            clock.passes(Duration::from_secs(600));
            assert_eq!(store.write(&session, &handle, at, "YWJj").unwrap(), at + 3);
        }
        clock.passes(Duration::from_millis(600_001));
        assert_eq!(held(&root), 1);
        assert_eq!(store.taken(&session, &handle).unwrap_err().code, 404);
        assert_eq!(held(&root), 0);
    }

    /// REQ-DAEMON-035: what is in place is read as it is, and is left there.
    #[tokio::test]
    async fn a_file_read_in_place_stays() {
        let (root, _, store) = store();
        let (session, _client) = session(&root);
        let at = root.path().join("kept");
        std::fs::write(&at, "kept").unwrap();
        let handle = store
            .reading(&session, File::open(&at).unwrap(), None)
            .unwrap();
        let read = |offset, length| store.read(&session, &handle, offset, length).unwrap();
        assert_eq!(read(0, 3), ("a2Vw".to_owned(), false));
        assert_eq!(read(3, 3), ("dA==".to_owned(), true));
        assert_eq!(read(u64::MAX, 3), (String::new(), true));
        store.close(&session, &handle).unwrap();
        assert!(at.is_file());
    }

    /// REQ-DAEMON-035: no more than a piece is carried, whatever is asked.
    #[tokio::test]
    async fn a_piece_is_no_larger_than_said() {
        let (root, _, store) = store();
        let (session, _client) = session(&root);
        let handle = store.create(&session, "a", LARGEST).unwrap();
        let most = STANDARD.encode(vec![0; CHUNK]);
        assert_eq!(
            store.write(&session, &handle, 0, &most).unwrap(),
            CHUNK as u64
        );
        for more in [CHUNK + 1, CHUNK * 2] {
            let more = STANDARD.encode(vec![0; more]);
            let refused = store.write(&session, &handle, CHUNK as u64, &more);
            assert_eq!(refused.unwrap_err().code, 413);
        }
        // Bits past the last byte, as some writers leave them, are let be.
        assert!(store.write(&session, &handle, CHUNK as u64, "YR==").is_ok());
    }
}
