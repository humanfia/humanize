//! A lazily materialised mirror of the target's workspace. Port of `hmz.coganchor.shadow`.
//! [Unit 9]
//!
//! Instead of forwarding every `read` and `getdents64`, the cog reproduces the target's
//! structure here the first time a directory is touched: real directories, real symlinks, and
//! sparse placeholder files of the target's size, mode and mtime. From then on `stat`,
//! `getdents64`, `read`, `write`, `mmap` and `lseek` run natively and still tell the truth.
//! Only two things cross the network per file: its content, pulled the first time it is
//! opened for reading, and pushed when it was changed here and must be seen there (before any
//! remote command runs). A remote command may change anything, so finishing one bumps a
//! generation that invalidates every cached listing.
//!
//! Several turns may share one mirror, each a cog of its own, through the ledger beside the
//! mirror's registry entry (`<base>.journal` and `<base>.live`, `flock`ed), in the line format
//! `hmz.coganchor.shadow._Ledger` writes: see [`ledger`].
//!
//! Paths are kept as the wire spells them ([`crate::proto::json::from_os`]), the strings the
//! ledger records and Python's surrogate-escaped `str`s stand for.
//!
//! Nothing here touches the mirror but through [`beneath`]: what the target lists, and the
//! links it has, never take the tree out of the mirror.

mod beneath;
mod ledger;
mod registry;
#[cfg(test)]
mod tests;

use std::collections::{BTreeSet, HashMap, HashSet};
use std::io;
use std::os::fd::OwnedFd;
use std::path::Path;
use std::sync::{Arc, Mutex, PoisonError};

use serde_json::{Value, json};

use crate::client::RemoteClient;
use crate::cog::router::Router;
use crate::cog::statepaths::{join, normpath};
use crate::proto::json::from_os;
use crate::proto::{Meta, Op, RemoteError};

pub use crate::beneath::Root;
pub use registry::{REGISTRY_DIR, UNMIRRORED};

use crate::beneath::{Last, Stat, escapes};
use ledger::Ledger;

/// Why a mirror is refused that would be made over the target's own files.
const TARGETS_OWN: &str = "it is the target's own directory, whose files it would replace";

/// How many files of a directory are to be the target's own for the rest not to be asked for:
/// more than one, where there are more, since two file systems may number a file alike.
const ENOUGH: usize = 4;

/// How many times a file that is replaced as it is looked at is looked at.
const LOOKS: usize = 3;

/// How many files of a directory are to be others than the target's for its file system to be
/// taken for another: one may be replaced, there or here, just as it is asked for.
const STRANGERS: usize = 2;

/// Why the target does not say which file one is, that of another may tell.
const UNTOLD: [i32; 8] = [
    libc::ENOENT,
    libc::EACCES,
    libc::EPERM,
    libc::EISDIR,
    libc::ENOTDIR,
    libc::ELOOP,
    libc::ENAMETOOLONG,
    libc::EINVAL,
];

/// Why the target fails to say it, which another may tell, but which is no word of there being
/// none: where none is told of, nothing is known of the directory.
const FAILED: [i32; 2] = [libc::ESTALE, libc::EIO];

/// What a fetch is written to beside its file before it is moved over it (`_FETCH_SUFFIX`).
pub const FETCH_SUFFIX: &str = ".hmz-fetch";

/// The calls the tree makes of the target: [`RemoteClient`]'s, behind a trait a test fakes.
trait Remote: Send + Sync {
    /// `LISTDIR`: `{"entries": [{name, kind, mode, size, mtime_ns, target?}, ..], ..}`.
    fn listdir(&self, path: &str) -> Result<Meta, RemoteError>;
    /// A whole file and `{size, mode, mtime_ns}`.
    fn read_file(&self, path: &str) -> Result<(Vec<u8>, Meta), RemoteError>;
    /// The inode of a file.
    fn number(&self, path: &str) -> Result<u64, RemoteError>;
    /// Writes a whole file, returning its `stat`.
    fn write_file(&self, path: &str, data: &[u8], mode: Option<u32>) -> Result<Meta, RemoteError>;
}

impl Remote for RemoteClient {
    fn listdir(&self, path: &str) -> Result<Meta, RemoteError> {
        let mut request = Meta::new();
        request.insert("path".into(), Value::from(path));
        self.call(Op::Listdir, request)
    }

    fn read_file(&self, path: &str) -> Result<(Vec<u8>, Meta), RemoteError> {
        RemoteClient::read_file(self, path)
    }

    fn number(&self, path: &str) -> Result<u64, RemoteError> {
        RemoteClient::number(self, path)
    }

    fn write_file(&self, path: &str, data: &[u8], mode: Option<u32>) -> Result<Meta, RemoteError> {
        RemoteClient::write_file(self, path, data, mode)
    }
}

/// What the tree last knew about one path, on both sides (`FileRecord`). Its fields, in this
/// order, are a ledger `file` entry's.
#[derive(Clone, Debug, PartialEq, Eq)]
struct FileRecord {
    /// `file`, `dir`, `link` or `other`, as the target listed it.
    kind: String,
    mode: u32,
    remote_size: i64,
    remote_mtime_ns: i64,
    /// Whether the bytes here are the file's (fetched, written, or empty), not a placeholder.
    content_present: bool,
    /// `(size, mtime_ns)` here when the tree last wrote it, or `-1`s.
    local_size: i64,
    local_mtime_ns: i64,
}

impl FileRecord {
    fn new(kind: &str, mode: u32, remote_size: i64, remote_mtime_ns: i64) -> FileRecord {
        FileRecord {
            kind: kind.to_owned(),
            mode,
            remote_size,
            remote_mtime_ns,
            content_present: false,
            local_size: -1,
            local_mtime_ns: -1,
        }
    }

    /// Whether the target still has what this records, by kind, size and mtime.
    fn matches_remote(&self, entry: &Listed) -> bool {
        self.kind == entry.kind
            && self.remote_size == entry.size
            && self.remote_mtime_ns == entry.mtime_ns
    }

    /// The record a ledger `file` entry's fields after the path make: `FileRecord(*rest)`,
    /// four to seven of them, the rest defaulted.
    fn from_fields(rest: &[Value]) -> Option<FileRecord> {
        if !(4..=7).contains(&rest.len()) {
            return None;
        }
        let int = |at: usize| match rest.get(at) {
            None => Some(-1),
            Some(value) => value.as_i64(),
        };
        Some(FileRecord {
            kind: rest[0].as_str()?.to_owned(),
            mode: u32::try_from(rest[1].as_u64()?).ok()?,
            remote_size: rest[2].as_i64()?,
            remote_mtime_ns: rest[3].as_i64()?,
            content_present: match rest.get(4) {
                None => false,
                Some(Value::Bool(said)) => *said,
                Some(other) => other.as_i64()? != 0,
            },
            local_size: int(5)?,
            local_mtime_ns: int(6)?,
        })
    }
}

/// One entry of a `LISTDIR` reply.
struct Listed {
    name: String,
    kind: String,
    mode: u32,
    size: i64,
    mtime_ns: i64,
    target: String,
}

impl Listed {
    /// One entry, or `None` for one malformed: a name that is not one entry's own, the
    /// directory's itself or its parent's, or one that is a path rather than a name, among them.
    fn parse(said: &Value) -> Option<Listed> {
        let name = said.get("name")?.as_str()?;
        if name.is_empty() || name == "." || name == ".." || name.contains(['/', '\0']) {
            return None;
        }
        Some(Listed {
            name: name.to_owned(),
            kind: said.get("kind")?.as_str()?.to_owned(),
            mode: u32::try_from(said.get("mode")?.as_u64()?).ok()?,
            size: said.get("size")?.as_i64()?,
            mtime_ns: said.get("mtime_ns")?.as_i64()?,
            target: said
                .get("target")
                .and_then(Value::as_str)
                .unwrap_or("")
                .to_owned(),
        })
    }
}

/// Every entry of a `LISTDIR` reply.
fn parsed(listing: &Meta) -> Result<Vec<Listed>, RemoteError> {
    listing
        .get("entries")
        .and_then(Value::as_array)
        .and_then(|entries| entries.iter().map(Listed::parse).collect())
        .ok_or_else(|| RemoteError::new(libc::EPROTO, "a listing the anchor sent is malformed"))
}

/// What a tree knows, behind its lock.
struct State {
    /// The generation each directory was last listed in.
    dirs: HashMap<String, u64>,
    files: HashMap<String, FileRecord>,
    /// Paths that may have been written since last pushed; flushed in sorted order.
    dirty: BTreeSet<String>,
    generation: u64,
    /// The file systems here, by device, found to hold other files than the target's.
    apart: HashSet<u64>,
    /// Shared with the other turns in the mirror; `None` for a tree that keeps to itself.
    ledger: Option<Ledger>,
}

impl Root {
    /// Makes `local` a directory beneath this root and returns it held open.
    pub(super) fn make_directory(&self, local: &Path) -> io::Result<OwnedFd> {
        let local = from_path(local);
        self.make_dirs(&local).map_err(|why| {
            if escapes(&why) {
                io::Error::other(format!("{local} leads out of the mirror"))
            } else {
                why
            }
        })
    }
}

/// The mirror one turn works in.
pub struct ShadowTree {
    remote: Arc<dyn Remote>,
    router: Arc<Router>,
    /// The mirror's root, which everything the tree does here is done beneath.
    root: Root,
    /// Whether it is used even where it is the target's own directory (`--force`).
    is_forced: bool,
    state: Mutex<State>,
}

impl ShadowTree {
    /// The mirror `root` holds, as [`prepare_shadow_root`] kept it, joining its ledger. A
    /// ledger that cannot be opened is said and done without: the tree then keeps what it knows
    /// to itself.
    pub fn new(
        client: Arc<RemoteClient>,
        router: Arc<Router>,
        root: Root,
        is_forced: bool,
    ) -> ShadowTree {
        let mirror = root.named().to_path_buf();
        let entry = registry::registry_entry(&registry::registry_dir(), &mirror);
        let tree = ShadowTree::build(client, router, root, Some((&entry, &mirror)));
        ShadowTree { is_forced, ..tree }
    }

    /// A tree over any target and mapping, working beneath `root`; with `ledger`, sharing the
    /// ledger kept beside the registry entry given (`<entry>` less `.json`) for the mirror named.
    fn build(
        remote: Arc<dyn Remote>,
        router: Arc<Router>,
        root: Root,
        ledger: Option<(&Path, &Path)>,
    ) -> ShadowTree {
        let ledger = ledger.and_then(|(entry, mirror)| {
            let base = entry.with_extension("");
            Ledger::open(&base)
                .map_err(|why| {
                    tracing::warn!(
                        "{} cannot be shared with other turns working in it, which may then \
                         lose what this one writes: {why}",
                        mirror.display()
                    );
                })
                .ok()
        });
        ShadowTree {
            remote,
            router,
            root,
            is_forced: false,
            state: Mutex::new(State {
                dirs: HashMap::new(),
                files: HashMap::new(),
                dirty: BTreeSet::new(),
                generation: 0,
                apart: HashSet::new(),
                ledger,
            }),
        }
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(PoisonError::into_inner)
    }

    /// Stops sharing what this tree knows, for the other turns in the mirror to go on alone.
    /// A tree not closed is let go of when dropped, or when its process ends.
    pub fn close(&self) {
        self.lock().ledger = None;
    }

    /// Materializes the parent and returns the entry's name, without following the leaf.
    pub fn ensure_path(&self, local: &Path) -> Result<String, RemoteError> {
        self.resolve(local, Last::Entry)
    }

    /// Lists a directory only after reaching it through its parents' listings.
    pub fn ensure_directory(&self, local: &Path) -> Result<(), RemoteError> {
        let path = from_path(local);
        if self.router.to_virtual(&path).is_none() {
            return Ok(());
        }
        self.shared(&mut self.lock(), |s| {
            let reached = self.materialize(s, &path, Last::Directory, true)?;
            self.list_directory(s, &reached, true)
        })
    }

    /// Refuses a mirror that is found to be the target's own directory, asked once the target
    /// answers and before anything works in it. What is not told now is asked again as each
    /// directory is listed.
    pub fn check(&self) -> io::Result<()> {
        let root = from_path(self.root.named());
        let Some(listed) = self.router.to_virtual(&root) else {
            return Ok(());
        };
        let looked = self.shared(&mut self.lock(), |s| {
            let entries = parsed(&self.remote.listdir(&listed)?)?;
            self.check_apart(s, &root, &entries)
        });
        match looked {
            Err(why) if why.errno == libc::EBUSY => {
                let why = format!("{UNMIRRORED} {root}: {TARGETS_OWN}");
                Err(io::Error::new(io::ErrorKind::AlreadyExists, why))
            }
            _ => Ok(()),
        }
    }

    /// Makes `local` a directory of the mirror without asking the target anything, and returns
    /// it held open: the one an agent is started in, made before anything may be asked, and
    /// entered by its descriptor. Never out of the mirror.
    pub fn make_directory(&self, local: &Path) -> io::Result<OwnedFd> {
        self.root.make_directory(local)
    }

    /// Returns the followed name. Only creation may accept an absent final entry.
    pub fn ensure_inside(&self, local: &Path, missing_leaf: bool) -> Result<String, RemoteError> {
        self.resolve(
            local,
            if missing_leaf {
                Last::Creatable
            } else {
                Last::Referent
            },
        )
    }

    fn resolve(&self, local: &Path, last: Last) -> Result<String, RemoteError> {
        let path = from_path(local);
        self.shared(&mut self.lock(), |s| self.materialize(s, &path, last, true))
    }

    /// Inspect the entry without following it. Lookup failures retain their errno.
    pub fn is_link(&self, local: &Path) -> Result<bool, RemoteError> {
        let path = from_path(local);
        self.root
            .lstat(&path)
            .map(|info| info.is_link())
            .map_err(|why| local_error(&why, &path))
    }

    /// Fetches the regular file a path names when it is still a placeholder.
    pub fn ensure_content(&self, local: &Path) -> Result<(), RemoteError> {
        let path = from_path(local);
        if self.router.to_virtual(&path).is_none() {
            return Ok(());
        }
        self.shared(&mut self.lock(), |s| {
            let path = self.materialize(s, &path, Last::Referent, true)?;
            self.fetch(s, &path)
        })
    }

    /// Notes that `local` may be written, so the next flush compares and pushes it.
    pub fn note_write(&self, local: &Path) {
        let local = from_path(local);
        if self.router.to_virtual(&local).is_none() {
            return;
        }
        let noted = self.shared(&mut self.lock(), |s| {
            if s.dirty.insert(local.clone()) {
                tell(s, json!(["dirty", local]));
            }
            Ok(())
        });
        if let Err(why) = noted {
            tracing::warn!("{local} is noted as written by this turn alone: {why}");
        }
    }

    /// Notes that `from` was renamed to `to` on the target, carrying what is known across
    /// (`rename`): a renamed placeholder that lost its record would read as zeroes.
    pub fn note_renamed(&self, from: &Path, to: &Path) {
        let (from, to) = (from_path(from), from_path(to));
        let noted = self.shared(&mut self.lock(), |s| {
            relocate(s, &from, &to);
            tell(s, json!(["rename", from, to]));
            Ok(())
        });
        if let Err(why) = noted {
            tracing::warn!("{from} is noted as renamed by this turn alone: {why}");
        }
    }

    /// Notes that `to` now names what `from` does, as a hard link does (`duplicate`): without
    /// a record of its own, a placeholder never fetched would read as zeroes through it.
    pub fn note_linked(&self, from: &Path, to: &Path) -> Result<(), RemoteError> {
        let (from, to) = (from_path(from), from_path(to));
        self.shared(&mut self.lock(), |s| {
            let Some(mut copy) = s.files.get(&from).cloned() else {
                return Ok(());
            };
            self.record_local_state(&to, &mut copy);
            keep(s, &to, copy);
            Ok(())
        })
    }

    /// Pushes every written file whose size or mtime changed.
    pub fn flush(&self) -> Result<(), RemoteError> {
        self.flush_counted().map(drop)
    }

    /// [`ShadowTree::flush`], returning how many files were pushed. Every turn working in the
    /// mirror is flushed for, whichever does it: a file another turn wrote is on the target
    /// before this one reads a directory holding it.
    pub fn flush_counted(&self) -> Result<usize, RemoteError> {
        self.shared(&mut self.lock(), |s| self.flush_in(s, None))
    }

    /// Flush first, then verify the operands and send while holding the mirror's shared lock.
    #[cfg(target_os = "linux")]
    pub(super) fn replay_mutation(
        &self,
        op: Op,
        mut request: Meta,
        send: impl FnOnce(Meta) -> Result<Meta, RemoteError>,
    ) -> Result<Meta, RemoteError> {
        self.shared(&mut self.lock(), |s| {
            let removed = if matches!(op, Op::Unlink | Op::Rmdir) {
                let path = request
                    .get("path")
                    .and_then(Value::as_str)
                    .ok_or_else(|| RemoteError::errno(libc::EINVAL))?;
                // Resolve the entry before flushing, even when its parents need a listing.
                let entry = self.materialize(s, path, Last::Entry, false)?;
                request.insert("path".into(), Value::from(entry.clone()));
                Some(entry)
            } else {
                None
            };
            self.flush_in(s, removed.as_deref())?;
            let request = mutation_paths(op, request, |local, last| {
                self.check_operand(s, local, last)?;
                self.router
                    .to_virtual(local)
                    .ok_or_else(|| RemoteError::errno(libc::EXDEV))
            })?;
            let reply = send(request)?;
            if let Some(path) = removed {
                forget(s, &path);
            }
            Ok(reply)
        })
    }

    /// Forgets every cached listing (a remote command may have changed anything).
    pub fn invalidate(&self) {
        self.lock().generation += 1;
    }

    // ------------------------------------------------------------------ internals

    /// Runs `f` holding the mirror, having first caught up with the other turns (`_shared`).
    fn shared<R>(
        &self,
        s: &mut State,
        f: impl FnOnce(&mut State) -> Result<R, RemoteError>,
    ) -> Result<R, RemoteError> {
        let Some(ledger) = s.ledger.as_mut() else {
            return f(s);
        };
        let entries = ledger
            .enter()
            .map_err(|why| RemoteError::from_io(&why, None))?;
        for entry in entries {
            replay(s, entry);
        }
        // Let go of even when `f` panics, as Python's `finally` does: a journal left locked
        // stalls every other turn in the mirror for good.
        let done = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| f(&mut *s)));
        if let Some(ledger) = s.ledger.as_mut() {
            ledger.exit();
        }
        done.unwrap_or_else(|panic| std::panic::resume_unwind(panic))
    }

    fn materialize(
        &self,
        s: &mut State,
        local: &str,
        last: Last,
        flush_before_listing: bool,
    ) -> Result<String, RemoteError> {
        self.walk_in(s, local, last, |s, parent| {
            self.list_directory(s, parent, flush_before_listing)
        })
    }

    /// With the shared lock held, visit each reached directory. A lookup materializes the
    /// parents. A pre-request check validates the same route against the current mirror.
    fn walk_in(
        &self,
        s: &mut State,
        local: &str,
        last: Last,
        mut visit: impl FnMut(&mut State, &str) -> Result<(), RemoteError>,
    ) -> Result<String, RemoteError> {
        let reached = self
            .root
            .walk_listed(local, last, |parent| {
                self.check_local_parent(s, parent)
                    .map_err(io::Error::other)?;
                visit(s, parent).map_err(io::Error::other)
            })
            .map(|(_, _, path)| path)
            .map_err(|why| {
                why.downcast::<RemoteError>()
                    .unwrap_or_else(|why| local_error(&why, local))
            })?;
        self.check_local_parent(s, &reached)?;
        Ok(reached)
    }

    fn check_operand(&self, s: &mut State, path: &str, last: Last) -> Result<(), RemoteError> {
        if self.walk_in(s, path, last, |_, _| Ok(()))? != path {
            return Err(RemoteError::errno(libc::ESTALE).with_filename(path));
        }
        Ok(())
    }

    /// A remote file or link cannot occupy a directory reserved for a local descendant.
    fn check_local_parent(&self, s: &State, path: &str) -> Result<(), RemoteError> {
        if s.files.get(path).is_some_and(|file| file.kind != "dir") && self.router.keeps_below(path)
        {
            return Err(RemoteError::errno(libc::EBUSY).with_filename(path));
        }
        Ok(())
    }

    /// The caller reached this directory through held descriptors under the shared lock.
    fn list_directory(
        &self,
        s: &mut State,
        local: &str,
        flush_before_listing: bool,
    ) -> Result<(), RemoteError> {
        let Some(virtual_path) = self.router.to_virtual(local) else {
            return Ok(());
        };
        if s.dirs.get(local) == Some(&s.generation) {
            return Ok(());
        }
        if flush_before_listing {
            self.flush_in(s, None)?;
        }
        self.check_operand(s, local, Last::Directory)?;
        match self.remote.listdir(&virtual_path) {
            Err(why) if [libc::ENOENT, libc::ENOTDIR, libc::EACCES].contains(&why.errno) => {
                if self.root.lstat(local).is_ok_and(|info| info.is_dir())
                    && let Err(error) = self.discard(s, local)
                {
                    tracing::warn!(
                        "could not retire {local} after its listing was refused: {error}"
                    );
                }
                Err(why)
            }
            Err(why) => Err(why),
            Ok(listing) => {
                self.apply_listing(s, local, &listing)?;
                s.dirs.insert(local.to_owned(), s.generation);
                Ok(())
            }
        }
    }

    fn fetch(&self, s: &mut State, path: &str) -> Result<(), RemoteError> {
        let Some(virtual_path) = self.router.to_virtual(path) else {
            return Ok(());
        };
        let Some(mut record) = s.files.get(path).cloned() else {
            return Ok(());
        };
        // Here already, or written over since: newer than what the target has to give.
        if record.kind != "file" || record.content_present || self.unpushed(s, path) {
            return Ok(());
        }
        self.check_operand(s, path, Last::Referent)?;
        let (data, meta) = self.remote.read_file(&virtual_path)?;
        let mtime_ns = meta_i64(&meta, "mtime_ns").unwrap_or(record.remote_mtime_ns);
        let placed = self
            .root
            .replace(path, &data, record.mode, mtime_ns)
            .map_err(|why| local_error(&why, path))?;
        record.remote_size = meta_i64(&meta, "size").unwrap_or(data.len() as i64);
        record.remote_mtime_ns = mtime_ns;
        record.content_present = true;
        record.local_size = placed.size();
        record.local_mtime_ns = placed.mtime_ns();
        keep(s, path, record);
        Ok(())
    }

    fn flush_in(&self, s: &mut State, except: Option<&str>) -> Result<usize, RemoteError> {
        let mut pushed = 0;
        for candidate in s.dirty.clone() {
            if except == Some(candidate.as_str()) {
                continue;
            }
            // A dirty candidate may name a file that was never created.
            // Keep tracked files dirty if a lookup or read fails.
            let local = self.walk_in(s, &candidate, Last::Creatable, |_, _| Ok(()))?;
            let virtual_path = self
                .router
                .to_virtual(&local)
                .ok_or_else(|| RemoteError::errno(libc::EXDEV).with_filename(&candidate))?;
            let info = match self.root.lstat(&local) {
                Err(why)
                    if why.kind() == io::ErrorKind::NotFound
                        && !s.files.contains_key(&candidate) =>
                {
                    continue;
                }
                info => info.map_err(|why| local_error(&why, &local))?,
            };
            if !info.is_file() {
                if s.files
                    .get(&candidate)
                    .is_some_and(|record| record.kind == "file")
                {
                    return Err(RemoteError::errno(libc::ESTALE).with_filename(&candidate));
                }
                continue;
            }
            if s.files.get(&local).is_some_and(|record| {
                record.local_size == info.size() && record.local_mtime_ns == info.mtime_ns()
            }) {
                continue;
            }
            self.push(s, &local, &virtual_path)?;
            pushed += 1;
        }
        Ok(pushed)
    }

    fn push(&self, s: &mut State, local: &str, virtual_path: &str) -> Result<(), RemoteError> {
        let (data, info) = self
            .root
            .read(local)
            .map_err(|why| local_error(&why, local))?;
        self.check_operand(s, local, Last::Referent)?;
        let meta = self
            .remote
            .write_file(virtual_path, &data, Some(info.mode()))
            .map_err(|mut why| {
                why.filename.get_or_insert_with(|| local.to_owned());
                why
            })?;
        // Record the opened file's metadata so subsequent edits remain eligible for write-back.
        let record = FileRecord {
            kind: "file".into(),
            mode: info.mode(),
            remote_size: meta_i64(&meta, "size").unwrap_or(info.size()),
            remote_mtime_ns: meta_i64(&meta, "mtime_ns").unwrap_or(0),
            content_present: true,
            local_size: info.size(),
            local_mtime_ns: info.mtime_ns(),
        };
        keep(s, local, record);
        tracing::debug!("pushed {local} -> {virtual_path} ({} bytes)", info.size());
        Ok(())
    }

    /// Refuses, with `EBUSY`, a directory whose files are the target's very own: as a mirror's
    /// they would be replaced, there too, by placeholders of what they hold. Asked of the target
    /// until enough of a file system here are found to be others than the target's.
    fn check_apart(
        &self,
        s: &mut State,
        local: &str,
        entries: &[Listed],
    ) -> Result<(), RemoteError> {
        if self.is_forced {
            return Ok(());
        }
        let Ok(device) = self.root.lstat(local).map(|info| info.dev()) else {
            return Ok(()); // it is not there, nor is anything of anybody's in it
        };
        if s.apart.contains(&device) {
            return Ok(());
        }
        let (mut same, mut others) = (0, 0);
        let mut failed = None;
        for entry in entries.iter().filter(|entry| entry.kind == "file") {
            match self.is_the_targets(&join(local, &entry.name)) {
                Ok(Some(true)) => same += 1,
                Ok(Some(false)) => others += 1,
                Ok(None) => continue,
                Err(why) if FAILED.contains(&why.errno) => {
                    failed = Some(why);
                    continue;
                }
                Err(why) => return Err(why),
            }
            if same == ENOUGH {
                break;
            }
            if others > same && others >= STRANGERS {
                s.apart.insert(device);
                return Ok(());
            }
        }
        if same + others == 0 {
            if let Some(why) = failed {
                return Err(why);
            }
            same = self.unlisted(local, entries)?;
        }
        if same == 0 || same < others {
            return Ok(());
        }
        tracing::error!("{local} is left as it is: {TARGETS_OWN}");
        Err(RemoteError::new(libc::EBUSY, TARGETS_OWN).with_filename(local))
    }

    /// How many files of a directory here the target has too, though it did not list them: it
    /// was asked before they came to be, or said what it knew of the directory before.
    fn unlisted(&self, local: &str, entries: &[Listed]) -> Result<usize, RemoteError> {
        let names = self.root.names(local);
        let names = names.map_err(|why| local_error(&why, local))?;
        let listed: HashSet<&str> = entries.iter().map(|entry| entry.name.as_str()).collect();
        let is_file = |path: &String| self.root.lstat(path).is_ok_and(|info| info.is_file());
        let files = names
            .iter()
            .filter(|name| !listed.contains(name.as_str()))
            .map(|name| join(local, name))
            .filter(is_file);
        let mut same = 0;
        for path in files.take(ENOUGH) {
            same += usize::from(self.is_the_targets(&path)? == Some(true));
        }
        Ok(same)
    }

    /// Whether the file at `path` is the very one the target has there; None where that cannot be
    /// told, as where either has none.
    fn is_the_targets(&self, path: &str) -> Result<Option<bool>, RemoteError> {
        if !self.router.is_remote_path(path) {
            return Ok(None);
        }
        let Some(virtual_path) = self.router.to_virtual(path) else {
            return Ok(None);
        };
        // Looked at again where it was replaced meanwhile, which tells nothing.
        for _ in 0..LOOKS {
            let Some(info) = self.root.seen(path).ok().filter(Stat::is_file) else {
                return Ok(None);
            };
            let number = match self.remote.number(&virtual_path) {
                Ok(number) => number,
                Err(why) if UNTOLD.contains(&why.errno) => return Ok(None),
                Err(why) => return Err(why),
            };
            if number == info.ino() {
                return Ok(Some(true));
            }
            let now = self.root.seen(path);
            if now.is_ok_and(|now| now.ino() == info.ino()) {
                return Ok(Some(false));
            }
        }
        Ok(None)
    }

    fn apply_listing(&self, s: &mut State, local: &str, listing: &Meta) -> Result<(), RemoteError> {
        // Every entry read, and every name checked to be one, before anything is changed here.
        let entries = parsed(listing)?;
        self.check_apart(s, local, &entries)?;
        let mut expected = HashSet::new();
        for entry in entries {
            let path = join(local, &entry.name);
            if !self.router.is_remote_path(&path) {
                continue;
            }
            self.apply_entry(s, &path, &entry)
                .map_err(|why| local_error(&why, &path))?;
            expected.insert(entry.name);
        }
        self.remove_vanished(s, local, &expected)
            .map_err(|why| local_error(&why, local))
    }

    fn apply_entry(&self, s: &mut State, path: &str, entry: &Listed) -> io::Result<()> {
        if self.unpushed(s, path) {
            return Ok(()); // the next flush carries it there, over whatever the target has
        }
        if entry.kind != "dir" && self.router.keeps_below(path) {
            self.discard(s, path)?;
            keep(
                s,
                path,
                FileRecord::new(&entry.kind, entry.mode, entry.size, entry.mtime_ns),
            );
            return Ok(());
        }
        match entry.kind.as_str() {
            "dir" => {
                if self.root.lstat(path).is_ok_and(|info| !info.is_dir()) {
                    self.discard(s, path)?;
                }
                self.root.make_dirs(path)?;
                let mut record = FileRecord::new("dir", entry.mode, entry.size, entry.mtime_ns);
                record.content_present = true;
                if s.files.get(path) != Some(&record) {
                    keep(s, path, record);
                }
            }
            "link" => {
                if self
                    .root
                    .read_link(path)
                    .is_ok_and(|was| was == entry.target)
                {
                    return Ok(());
                }
                self.discard(s, path)?;
                // As the target has it: what it names here is for whatever reaches through it.
                self.root.symlink(&entry.target, path)?;
                let mut record = FileRecord::new("link", entry.mode, entry.size, entry.mtime_ns);
                record.content_present = true;
                keep(s, path, record);
            }
            _ => self.apply_file(s, path, entry)?,
        }
        Ok(())
    }

    /// A sparse placeholder of the target's size, mode and mtime, which makes `stat`,
    /// `getdents64` and `ls` here report the target's truth for free (`_apply_file`).
    fn apply_file(&self, s: &mut State, path: &str, entry: &Listed) -> io::Result<()> {
        if s.files
            .get(path)
            .is_some_and(|record| record.matches_remote(entry) && self.is_intact(path, record))
        {
            return Ok(());
        }
        // Never made here, so it is no mirror's to replace: a socket of the target's own, say.
        if entry.kind != "file" && self.root.lstat(path).is_ok_and(|info| info.is_special()) {
            let mut left = FileRecord::new(&entry.kind, entry.mode, entry.size, entry.mtime_ns);
            self.record_local_state(path, &mut left);
            keep(s, path, left);
            return Ok(());
        }
        // Replace the existing entry, including a read-only placeholder.
        self.discard(s, path)?;
        let mut fresh = FileRecord::new(&entry.kind, entry.mode, entry.size, entry.mtime_ns);
        fresh.content_present = entry.size == 0 && entry.kind == "file";
        let size = if entry.kind == "file" { entry.size } else { 0 };
        let made = self.root.place(path, size, entry.mode, entry.mtime_ns)?;
        fresh.local_size = made.size();
        fresh.local_mtime_ns = made.mtime_ns();
        keep(s, path, fresh);
        Ok(())
    }

    /// Removes what the target no longer lists (`_remove_vanished`). Scratch from an
    /// interrupted fetch goes too: nothing else removes it, and no fetch can be in flight,
    /// both running holding the mirror, whichever turn runs them.
    fn remove_vanished(
        &self,
        s: &mut State,
        local: &str,
        expected: &HashSet<String>,
    ) -> io::Result<()> {
        for name in self.root.names(local)? {
            if expected.contains(&name) {
                continue;
            }
            let path = join(local, &name);
            if !self.router.is_remote_path(&path) || self.unpushed(s, &path) {
                continue;
            }
            self.note_unforwarded(s, &path);
            self.discard(s, &path)?;
        }
        Ok(())
    }

    /// Says out loud when what is about to be dropped was never carried across
    /// (`_note_unforwarded`). The mirror is authoritative, so what the target lacks is
    /// deleted: right for a file the target removed, silent loss for one written here without
    /// passing a handler, as through a path the routing did not recognise. The two are told
    /// apart by the record a file mirrored from the target has.
    fn note_unforwarded(&self, s: &State, path: &str) {
        let virtual_path = self.router.to_virtual(path);
        let regular = self.root.lstat(path).is_ok_and(|info| info.is_file());
        match virtual_path {
            Some(virtual_path)
                if !s.files.contains_key(path) && !path.ends_with(FETCH_SUFFIX) && regular =>
            {
                tracing::warn!(
                    "{path} was written here but never reached the target as {virtual_path}, \
                     and is being dropped; the agent may have been told it succeeded"
                );
            }
            _ => tracing::debug!("dropping {path}: gone on the target"),
        }
    }

    /// Whether a file here was written since last pushed, by any turn in the mirror
    /// (`_unpushed`): newer than anything the target says of it.
    fn unpushed(&self, s: &State, path: &str) -> bool {
        if !s.dirty.contains(path) {
            return false;
        }
        let Ok(info) = self.root.lstat(path) else {
            return false;
        };
        if !info.is_file() {
            return false;
        }
        s.files.get(path).is_none_or(|record| {
            (record.local_size, record.local_mtime_ns) != (info.size(), info.mtime_ns())
        })
    }

    /// Records `(size, mtime_ns)` as `path` has them now (`_record_local_state`).
    fn record_local_state(&self, path: &str, record: &mut FileRecord) {
        if let Ok(info) = self.root.lstat(path) {
            record.local_size = info.size();
            record.local_mtime_ns = info.mtime_ns();
        }
    }

    /// Whether `path` still is as the tree last made it (`_is_intact`).
    fn is_intact(&self, path: &str, record: &FileRecord) -> bool {
        self.root.lstat(path).is_ok_and(|info| {
            info.size() == record.local_size && info.mtime_ns() == record.local_mtime_ns
        })
    }

    /// Retire an obsolete target entry and its ledger subtree together. Directories leading
    /// to a local exclusion retain their local children, including when the root is refused.
    fn discard(&self, s: &mut State, path: &str) -> io::Result<()> {
        let directory = match self.root.lstat(path) {
            Ok(info) => info.is_dir(),
            Err(why) if why.kind() == io::ErrorKind::NotFound => {
                if s.files.contains_key(path) {
                    forget(s, path);
                }
                return Ok(());
            }
            Err(why) => return Err(why),
        };
        if directory {
            // Preserve descendants with unpushed changes.
            let prefix = format!("{}/", path.trim_end_matches('/'));
            if s.dirty
                .range(prefix.clone()..)
                .take_while(|p| p.starts_with(&prefix))
                .any(|p| self.unpushed(s, p))
            {
                return Err(io::Error::from_raw_os_error(libc::EBUSY));
            }
        }
        if directory && self.router.keeps_below(path) {
            self.remove_vanished(s, path, &HashSet::new())?;
        } else {
            self.root.remove(path).or_else(|why| {
                if why.kind() == io::ErrorKind::NotFound {
                    Ok(())
                } else {
                    Err(why)
                }
            })?;
        }
        forget(s, path);
        Ok(())
    }
}

/// Translate only the path operands the wire operation resolves. A symlink target is data.
#[cfg(target_os = "linux")]
pub(super) fn mutation_paths(
    op: Op,
    mut request: Meta,
    mut resolve: impl FnMut(&str, Last) -> Result<String, RemoteError>,
) -> Result<Meta, RemoteError> {
    let operands: &[(&str, Last)] = match op {
        Op::Mkdir | Op::Unlink | Op::Rmdir | Op::Symlink => &[("path", Last::Entry)],
        Op::Chmod | Op::Utime => &[("path", Last::Referent)],
        Op::Rename => &[("src", Last::Entry), ("dst", Last::Entry)],
        Op::Link => &[("src", Last::Referent), ("dst", Last::Entry)],
        _ => return Err(RemoteError::errno(libc::EINVAL)),
    };
    for &(key, last) in operands {
        let local = request
            .get(key)
            .and_then(Value::as_str)
            .ok_or_else(|| RemoteError::errno(libc::EINVAL))?;
        let virtual_path = resolve(local, last)?;
        request.insert(key.into(), Value::from(virtual_path));
    }
    Ok(request)
}

/// Records `record` for `path`, and tells the other turns (`_keep`).
fn keep(s: &mut State, path: &str, record: FileRecord) {
    let entry = json!([
        "file",
        path,
        record.kind,
        record.mode,
        record.remote_size,
        record.remote_mtime_ns,
        record.content_present,
        record.local_size,
        record.local_mtime_ns,
    ]);
    s.files.insert(path.to_owned(), record);
    tell(s, entry);
}

fn tell(s: &mut State, entry: Value) {
    if let Some(ledger) = s.ledger.as_mut() {
        ledger.tell(&entry);
    }
}

/// Drops what is known of `path`'s subtree, and tells the other turns (`forget`).
fn forget(s: &mut State, path: &str) {
    drop_subtree(s, path);
    tell(s, json!(["forget", path]));
}

/// Applies one change another turn made to what it knows (`_replay`); one not understood is
/// passed over, as Python passes over one it cannot unpack.
fn replay(s: &mut State, entry: Value) {
    let understood = (|| {
        let items = entry.as_array()?;
        let what = items.first()?.as_str()?;
        let path = items.get(1)?.as_str()?;
        match what {
            "file" => {
                let record = FileRecord::from_fields(&items[2..])?;
                s.files.insert(path.to_owned(), record);
            }
            "dirty" => {
                s.dirty.insert(path.to_owned());
            }
            "forget" => drop_subtree(s, path),
            "rename" if items.len() == 3 => relocate(s, path, items[2].as_str()?),
            "rename" => return None,
            _ => {}
        }
        Some(())
    })();
    if understood.is_none() {
        tracing::debug!("ignoring a journal entry {entry}");
    }
}

/// Whether `path` is `root` or beneath it (`_subtree_test`); a `root` spelled with trailing
/// slashes names the same directory as one without.
fn covers(root: &str, path: &str) -> bool {
    let stem = root.trim_end_matches('/');
    path == root
        || path == stem
        || path
            .strip_prefix(stem)
            .is_some_and(|rest| rest.starts_with('/'))
}

fn drop_subtree(s: &mut State, root: &str) {
    s.files.retain(|key, _| !covers(root, key));
    s.dirs.retain(|key, _| !covers(root, key));
    s.dirty.retain(|key| !covers(root, key));
}

/// Moves what is known from under `from` to the same place under `to` (`_move`).
fn relocate(s: &mut State, from: &str, to: &str) {
    drop_subtree(s, to);
    // Python slices `len(source)` off; here the part past `from` is cut where `covers`
    // matched it, so a `from` spelled with a trailing slash keeps the separator.
    let stem = from.trim_end_matches('/');
    let rebase = |key: String| {
        if key == from || key == stem {
            to.to_owned()
        } else if covers(from, &key) {
            format!("{}{}", to.trim_end_matches('/'), &key[stem.len()..])
        } else {
            key
        }
    };
    s.files = std::mem::take(&mut s.files)
        .into_iter()
        .map(|(key, value)| (rebase(key), value))
        .collect();
    s.dirs = std::mem::take(&mut s.dirs)
        .into_iter()
        .map(|(key, value)| (rebase(key), value))
        .collect();
    s.dirty = std::mem::take(&mut s.dirty)
        .into_iter()
        .map(rebase)
        .collect();
}

fn meta_i64(meta: &Meta, key: &str) -> Option<i64> {
    meta.get(key).and_then(Value::as_i64)
}

/// A failure here, as the error the tree's callers carry.
fn local_error(why: &io::Error, path: &str) -> RemoteError {
    RemoteError::from_io(why, Some(path))
}

/// A path as the wire spells it.
fn from_path(path: &Path) -> String {
    from_os(path.as_os_str())
}

/// Guards and records a mirror directory: refuses one holding files that was never a mirror,
/// or was one of another target, unless `force`, with the
/// kind [`io::ErrorKind::AlreadyExists`] (Python's `FileExistsError`). A mirror path that is not a
/// directory, or cannot be made or recorded, is refused with a message beginning
/// [`UNMIRRORED`]. Records live in `$XDG_STATE_HOME/hmz/shadows`,
/// else [`REGISTRY_DIR`]. Returns the open root directory used for mirror operations.
pub fn prepare_shadow_root(root: &Path, force: bool, target: &str) -> io::Result<Root> {
    registry::prepare_in(&registry::registry_dir(), root, force, target)
}
