//! The filesystem operations, carried out here beneath the exports. Port of
//! `hmz.coganchor.serve.fsops`. [Unit 1]
//!
//! Each takes a request's metadata, resolves its virtual paths beneath the exports
//! (`ExportTable::walk`), acts through the descriptors that leaves and never through a path
//! again, and returns the reply's metadata or this machine's exact errno. An operating-system
//! error names the real path it concerns, as Python's `OSError.filename` does; a request that is
//! itself wrong (a missing key, a value of the wrong type, a relative path) is `EINVAL`
//! "malformed {op} request: ...", as the Python server's `KeyError`/`TypeError`/`ValueError`
//! branch spells it.
//!
//! A final symbolic link is the entry itself to `stat`, `readlink`, `mkdir`, `rmdir`, `unlink`,
//! `rename` and `symlink`; `listdir`, `truncate`, a read and a write act on what it names, inside
//! the export. `chmod`, `utime` and `link`'s `src` refuse it with `EOPNOTSUPP`: a client cannot
//! say there whether it means the link or what the link names, so it resolves the links it means
//! to follow itself, and a link found there was not one it saw.

use std::ffi::{CString, OsStr, OsString};
use std::fs::File;
use std::io;
use std::os::fd::{AsRawFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::sync::atomic::{AtomicU64, Ordering};

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat, readlinkat, renameat};
use nix::sys::stat::{Mode, UtimensatFlags, fchmod, fstat, fstatat, futimens, mkdirat, utimensat};
use nix::sys::time::TimeSpec;
use nix::unistd::{UnlinkatFlags, ftruncate, linkat, symlinkat, unlinkat};
use serde_json::Value;

use crate::anchor::ExportTable;
use crate::anchor::exports::{Reached, normalise, normpath};
use crate::beneath::{Last, Stat, entries};
use crate::fence::policy::search;
use crate::meta;
use crate::proto::json::{from_os, to_os};
use crate::proto::{Meta, Op, RemoteError};

/// Why an operation failed, before it is spelled for the wire.
enum Fail {
    /// The operating system refused; carried verbatim.
    Os(RemoteError),
    /// The request itself is wrong: what is wrong with it.
    Malformed(String),
}

impl Fail {
    fn into_remote(self, op: Op) -> RemoteError {
        match self {
            Fail::Os(error) => error,
            Fail::Malformed(why) => RemoteError::new(
                libc::EINVAL,
                format!("malformed {} request: {why}", op.as_str()),
            ),
        }
    }
}

impl From<RemoteError> for Fail {
    fn from(error: RemoteError) -> Fail {
        Fail::Os(error)
    }
}

/// An errno as the wire carries it, naming `real`.
fn named(errno: Errno, real: &str) -> RemoteError {
    RemoteError::from_io(&io::Error::from(errno), Some(real))
}

/// An errno as a failure, naming `real`.
fn os(errno: Errno, real: &str) -> Fail {
    Fail::Os(named(errno, real))
}

/// Reading a request's fields the way the Python server's lambdas do.
struct Request<'a>(&'a Meta);

impl Request<'_> {
    fn field(&self, key: &str) -> Result<&Value, Fail> {
        // `str(KeyError('path'))` is `'path'`.
        self.0
            .get(key)
            .ok_or_else(|| Fail::Malformed(format!("'{key}'")))
    }

    fn str(&self, key: &str) -> Result<&str, Fail> {
        let said = self
            .field(key)?
            .as_str()
            .ok_or_else(|| Fail::Malformed(format!("{key} must be a string")))?;
        if said.contains('\0') {
            return Err(Fail::Malformed("embedded null byte".into()));
        }
        Ok(said)
    }

    fn int(&self, key: &str) -> Result<i64, Fail> {
        int(self.field(key)?, key)
    }

    /// An integer that may be absent, falling back to `default`; `null` is not one.
    fn int_or(&self, key: &str, default: i64) -> Result<i64, Fail> {
        self.0.get(key).map_or(Ok(default), |v| int(v, key))
    }

    /// An integer that may be absent or `null`.
    fn maybe_int(&self, key: &str) -> Result<Option<i64>, Fail> {
        match self.0.get(key) {
            None | Some(Value::Null) => Ok(None),
            Some(v) => int(v, key).map(Some),
        }
    }

    /// A flag, read for its truth as Python reads it.
    fn flag(&self, key: &str) -> bool {
        match self.0.get(key) {
            None | Some(Value::Null) => false,
            Some(Value::Bool(b)) => *b,
            Some(Value::Number(n)) => n.as_f64() != Some(0.0),
            Some(Value::String(s)) => !s.is_empty(),
            Some(Value::Array(a)) => !a.is_empty(),
            Some(Value::Object(o)) => !o.is_empty(),
        }
    }

    /// What the path a field names reaches beneath the exports, as `last` says.
    fn reach(&self, key: &str, exports: &ExportTable, last: Last) -> Result<Reached, Fail> {
        let said = self.str(key)?;
        // A relative path is the request's fault.
        normalise(said).map_err(Fail::Malformed)?;
        Ok(exports.walk(said, last)?)
    }
}

fn int(value: &Value, key: &str) -> Result<i64, Fail> {
    match value {
        Value::Bool(b) => Ok(i64::from(*b)),
        _ => value
            .as_i64()
            .ok_or_else(|| Fail::Malformed(format!("{key} must be an integer"))),
    }
}

/// Carries out one short operation (everything but `read`, `write`, `exec`, `signal`,
/// `connect` and `hello`), returning the reply's metadata.
pub fn run(op: Op, request: &Meta, exports: &ExportTable) -> Result<Meta, RemoteError> {
    short(op, &Request(request), exports).map_err(|fail| fail.into_remote(op))
}

fn short(op: Op, m: &Request, t: &ExportTable) -> Result<Meta, Fail> {
    match op {
        Op::Stat => {
            let at = m.reach("path", t, Last::Entry)?;
            describe(&at.dir, &at.name, &at.real, None)
        }
        Op::Listdir => listdir(&m.reach("path", t, Last::Directory)?),
        Op::Mkdir => {
            let parents = m.flag("parents");
            let at = match m.reach("path", t, Last::Entry) {
                // `os.makedirs(path, mode, exist_ok=True)`: what is missing above is made first,
                // as the umask allows.
                Err(Fail::Os(error)) if parents && error.errno == libc::ENOENT => None,
                at => Some(at?),
            };
            let mode = Mode::from_bits_truncate(m.int_or("mode", 0o777)? as libc::mode_t);
            let path = m.str("path")?;
            let at = match at {
                Some(at) => at,
                None => {
                    t.walk(&above(path), Last::MakeDirs)?;
                    m.reach("path", t, Last::Entry)?
                }
            };
            match mkdirat(&at.dir, at.name.as_os_str(), mode) {
                // No error where it is a directory already, a link to one inside the export
                // among them; one a link leads out of the export to is refused as that.
                Err(Errno::EEXIST) if parents => match t.walk(path, Last::Directory) {
                    Ok(_) => {}
                    Err(error) if error.errno == libc::EXDEV => return Err(Fail::Os(error)),
                    Err(_) => return Err(os(Errno::EEXIST, &at.real)),
                },
                made => made.map_err(|errno| os(errno, &at.real))?,
            }
            Ok(Meta::new())
        }
        Op::Rmdir => {
            let at = m.reach("path", t, Last::Entry)?;
            unlinkat(&at.dir, at.name.as_os_str(), UnlinkatFlags::RemoveDir)
                .map_err(|errno| os(errno, &at.real))?;
            Ok(Meta::new())
        }
        Op::Unlink => {
            let at = m.reach("path", t, Last::Entry)?;
            unlinkat(&at.dir, at.name.as_os_str(), UnlinkatFlags::NoRemoveDir)
                .map_err(|errno| os(errno, &at.real))?;
            Ok(Meta::new())
        }
        Op::Rename => {
            let (src, dst) = (
                m.reach("src", t, Last::Entry)?,
                m.reach("dst", t, Last::Entry)?,
            );
            // Only a `replace` that is there and false asks for `RENAME_NOREPLACE`.
            if m.0.contains_key("replace") && !m.flag("replace") {
                rename_noreplace(&src, &dst)?;
            } else {
                renameat(
                    &src.dir,
                    src.name.as_os_str(),
                    &dst.dir,
                    dst.name.as_os_str(),
                )
                .map_err(|errno| os(errno, &src.real))?;
            }
            Ok(Meta::new())
        }
        Op::Symlink => {
            let target = m.str("target")?;
            let at = m.reach("path", t, Last::Entry)?;
            symlinkat(to_os(target).as_os_str(), &at.dir, at.name.as_os_str())
                .map_err(|errno| os(errno, target))?;
            Ok(Meta::new())
        }
        Op::Link => {
            let (src, dst) = (
                m.reach("src", t, Last::Entry)?,
                m.reach("dst", t, Last::Entry)?,
            );
            unfollowed(&src)?;
            linkat(
                &src.dir,
                src.name.as_os_str(),
                &dst.dir,
                dst.name.as_os_str(),
                AtFlags::empty(),
            )
            .map_err(|errno| os(errno, &src.real))?;
            Ok(Meta::new())
        }
        Op::Readlink => {
            let at = m.reach("path", t, Last::Entry)?;
            let target =
                readlinkat(&at.dir, at.name.as_os_str()).map_err(|errno| os(errno, &at.real))?;
            Ok(meta! {"target" => from_os(&target)})
        }
        Op::Chmod => {
            let at = m.reach("path", t, Last::Entry)?;
            let mode = Mode::from_bits_truncate((m.int("mode")? & 0o7777) as libc::mode_t);
            unfollowed(&at)?;
            chmod(&at, mode).map_err(|errno| os(errno, &at.real))?;
            Ok(Meta::new())
        }
        Op::Truncate => {
            let at = m.reach("path", t, Last::Referent)?;
            let size = m.int("size")?;
            truncate(&at, size).map_err(|errno| os(errno, &at.real))?;
            Ok(Meta::new())
        }
        Op::Utime => {
            let at = m.reach("path", t, Last::Entry)?;
            let (atime, mtime) = (m.maybe_int("atime_ns")?, m.maybe_int("mtime_ns")?);
            unfollowed(&at)?;
            // Both `None` is "now"; one `None` keeps that time as it stands.
            let (atime, mtime) = match (atime, mtime) {
                (None, None) => (TimeSpec::UTIME_NOW, TimeSpec::UTIME_NOW),
                (atime, mtime) => (or_kept(atime), or_kept(mtime)),
            };
            utimensat(
                &at.dir,
                at.name.as_os_str(),
                &atime,
                &mtime,
                UtimensatFlags::NoFollowSymlink,
            )
            .map_err(|errno| os(errno, &at.real))?;
            Ok(Meta::new())
        }
        _ => Err(Fail::Os(RemoteError::new(
            libc::ENOSYS,
            format!("unsupported op {}", op.as_str()),
        ))),
    }
}

/// The virtual directory `path` is in.
fn above(path: &str) -> String {
    let path = normpath(path);
    match path.rfind('/') {
        Some(0) | None => "/".into(),
        Some(at) => path[..at].into(),
    }
}

/// `EOPNOTSUPP` where `at` is itself a symbolic link: an operation that cannot say whether it
/// means the link or what it names leaves it alone (see the module's own documentation).
fn unfollowed(at: &Reached) -> Result<(), Fail> {
    match fstatat(&at.dir, at.name.as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW) {
        Ok(info) if Stat(info).is_link() => Err(os(Errno::EOPNOTSUPP, &at.real)),
        Ok(_) => Ok(()),
        Err(errno) => Err(os(errno, &at.real)),
    }
}

/// Rename `src` to `dst` in one step, failing with `EEXIST` where `dst` is already there.
fn rename_noreplace(src: &Reached, dst: &Reached) -> Result<(), Fail> {
    let c_name = |name: &OsStr| {
        CString::new(name.as_bytes()).map_err(|_| Fail::Malformed("embedded null byte".into()))
    };
    let (from, to) = (c_name(&src.name)?, c_name(&dst.name)?);
    let (from_dir, to_dir) = (src.dir.as_raw_fd(), dst.dir.as_raw_fd());
    #[cfg(target_os = "macos")]
    let status = unsafe {
        libc::renameatx_np(
            from_dir,
            from.as_ptr(),
            to_dir,
            to.as_ptr(),
            libc::RENAME_EXCL,
        )
    };
    #[cfg(not(target_os = "macos"))]
    let status = unsafe {
        libc::syscall(
            libc::SYS_renameat2,
            from_dir,
            from.as_ptr(),
            to_dir,
            to.as_ptr(),
            libc::RENAME_NOREPLACE,
        )
    };
    if status != 0 {
        return Err(Fail::Os(RemoteError::from_io(
            &io::Error::last_os_error(),
            Some(&src.real),
        )));
    }
    Ok(())
}

/// Sets the mode of the entry `at` reaches, never through a link. Linux cannot change a mode
/// through a descriptor opened for the path alone, so it goes through that descriptor's
/// `/proc/self/fd` link, as the C library's `fchmodat(AT_SYMLINK_NOFOLLOW)` does; without
/// `/proc`, `EOPNOTSUPP`.
#[cfg(target_os = "linux")]
fn chmod(at: &Reached, mode: Mode) -> nix::Result<()> {
    let flags = OFlag::O_PATH | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let fd = openat(&at.dir, at.name.as_os_str(), flags, Mode::empty())?;
    if Stat(fstat(&fd)?).is_link() {
        return Err(Errno::EOPNOTSUPP);
    }
    let held = format!("/proc/self/fd/{}", fd.as_raw_fd());
    match nix::sys::stat::fchmodat(
        nix::fcntl::AT_FDCWD,
        held.as_str(),
        mode,
        nix::sys::stat::FchmodatFlags::FollowSymlink,
    ) {
        Err(Errno::ENOENT) => Err(Errno::EOPNOTSUPP),
        done => done,
    }
}

/// Sets the mode of the entry `at` reaches, never through a link.
#[cfg(not(target_os = "linux"))]
fn chmod(at: &Reached, mode: Mode) -> nix::Result<()> {
    nix::sys::stat::fchmodat(
        &at.dir,
        at.name.as_os_str(),
        mode,
        nix::sys::stat::FchmodatFlags::NoFollowSymlink,
    )
}

/// `truncate(2)` of the regular file `at` reaches, through a descriptor of its own.
fn truncate(at: &Reached, size: i64) -> nix::Result<()> {
    let info = Stat(fstatat(
        &at.dir,
        at.name.as_os_str(),
        AtFlags::AT_SYMLINK_NOFOLLOW,
    )?);
    if info.is_dir() {
        return Err(Errno::EISDIR);
    }
    if !info.is_file() {
        return Err(Errno::EINVAL);
    }
    let flags = OFlag::O_WRONLY | OFlag::O_NOFOLLOW | OFlag::O_NONBLOCK | OFlag::O_CLOEXEC;
    let file = openat(&at.dir, at.name.as_os_str(), flags, Mode::empty())?;
    ftruncate(&file, size as libc::off_t)
}

/// A time to set, or `UTIME_OMIT` to keep the one there.
fn or_kept(ns: Option<i64>) -> TimeSpec {
    ns.map_or(TimeSpec::UTIME_OMIT, |ns| {
        TimeSpec::new(
            ns.div_euclid(1_000_000_000) as _,
            ns.rem_euclid(1_000_000_000) as _,
        )
    })
}

/// What an entry is, as `stat.S_IS*` sorts the mode a non-following stat gave.
fn kind(info: &Stat) -> &'static str {
    if info.is_dir() {
        "dir"
    } else if info.is_link() {
        "link"
    } else if info.is_file() {
        "file"
    } else {
        "other"
    }
}

/// The wire's description of the entry `name` in `dir`, not following a final symbolic link:
/// `{kind, mode, size, mtime_ns}`, with `name` for a directory entry and `target` for a link.
fn describe(dir: &OwnedFd, name: &OsStr, real: &str, listed: Option<String>) -> Result<Meta, Fail> {
    let info =
        Stat(fstatat(dir, name, AtFlags::AT_SYMLINK_NOFOLLOW).map_err(|errno| os(errno, real))?);
    let mut entry = meta! {
        "kind" => kind(&info),
        "mode" => info.mode(),
        "size" => info.size(),
        "mtime_ns" => info.mtime_ns(),
    };
    if let Some(listed) = listed {
        entry.insert("name".into(), Value::from(listed));
    }
    if info.is_link() {
        let target = readlinkat(dir, name).map_err(|errno| os(errno, real))?;
        entry.insert("target".into(), Value::from(from_os(&target)));
    }
    Ok(entry)
}

/// A whole directory in one reply, in the order the directory gives it, with what a client
/// needs to answer `stat` and `getdents` from its mirror without asking again.
fn listdir(at: &Reached) -> Result<Meta, Fail> {
    let failed = |error: io::Error| Fail::Os(RemoteError::from_io(&error, Some(&at.real)));
    let mut listed = Vec::new();
    for name in entries(&at.dir).map_err(failed)? {
        let name = name.map_err(failed)?;
        // An entry that vanished between reading the directory and looking at it is skipped.
        if let Ok(entry) = describe(&at.dir, &name, &at.real, Some(from_os(&name))) {
            listed.push(Value::Object(entry));
        }
    }
    let info = Stat(fstat(&at.dir).map_err(|errno| os(errno, &at.real))?);
    Ok(meta! {
        "entries" => listed,
        "mode" => info.mode(),
        "mtime_ns" => info.mtime_ns(),
    })
}

/// The file a [`Last::Referent`] walk reached, open for reading, what it was as it was opened,
/// and its real path; `EISDIR` for a directory.
pub(crate) fn open_read(at: Reached) -> Result<(File, Stat, String), RemoteError> {
    let flags = OFlag::O_RDONLY | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let fd = openat(&at.dir, at.name.as_os_str(), flags, Mode::empty())
        .map_err(|errno| named(errno, &at.real))?;
    let info = Stat(fstat(&fd).map_err(|errno| named(errno, &at.real))?);
    if info.is_dir() {
        // Python's `open` refuses a directory outright; read(2) would only say so later.
        return Err(named(Errno::EISDIR, &at.real));
    }
    Ok((File::from(fd), info, at.real))
}

/// Distinguishes concurrent writers within one process: `--listen` serves every connection
/// from the same process, so a name built only from the pid would be shared by two sessions
/// writing the same path.
static WRITERS: AtomicU64 = AtomicU64::new(0);

/// Where a write lands beneath its export, as a [`Last::Landing`] walk reaches it: the directory
/// holding the file it replaces, held open, and the file's name there. A symbolic link at the
/// path is followed, inside the export alone as every link on the way is, matching the write
/// the client already made to its own copy; the directories missing on the way are made.
pub(crate) struct Landing {
    dir: OwnedFd,
    name: OsString,
    /// Its real path, what an error about it names.
    real: String,
}

impl Landing {
    /// The landing a [`Last::Landing`] walk reached.
    pub(crate) fn at(at: Reached) -> Landing {
        Landing {
            dir: at.dir,
            name: at.name,
            real: at.real,
        }
    }

    /// The landing of `at` itself, a path of this machine's in a directory there is.
    pub(crate) fn in_place(at: &std::path::Path) -> io::Result<Landing> {
        let (Some(parent), Some(name)) = (at.parent(), at.file_name()) else {
            return Err(io::Error::from(Errno::EINVAL));
        };
        let flags = search() | OFlag::O_DIRECTORY;
        Ok(Landing {
            dir: nix::fcntl::open(parent, flags, Mode::empty())?,
            name: name.to_owned(),
            real: at.to_string_lossy().into_owned(),
        })
    }

    /// A temporary file of its own beside the landing, `<name>.hmz-<pid>-<n>.tmp`, made where
    /// nothing is (`n` is unique within this process): its name, and the file, open to write.
    /// Whoever has it open reads all that is written to it, whatever its mode is made later: it
    /// is made for nobody the mode it is to land with, as [`Landing::commit`] takes `mode`, keeps
    /// out.
    pub(crate) fn spare(&self, mode: Option<u32>) -> Result<(OsString, File), RemoteError> {
        let flags =
            OFlag::O_WRONLY | OFlag::O_CREAT | OFlag::O_EXCL | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
        let mode = self.mode(mode).unwrap_or(0o666) & 0o666 | 0o600;
        loop {
            let seq = WRITERS.fetch_add(1, Ordering::Relaxed);
            let mut temp = self.name.clone();
            temp.push(format!(".hmz-{}-{seq}.tmp", std::process::id()));
            match openat(
                &self.dir,
                temp.as_os_str(),
                flags,
                Mode::from_bits_truncate(mode as libc::mode_t),
            ) {
                Ok(fd) => return Ok((temp, File::from(fd))),
                Err(Errno::EEXIST) => continue,
                Err(errno) => return Err(named(errno, &self.beside(&temp))),
            }
        }
    }

    /// The mode a file lands with: `mode`, else that of the file it replaces, if any.
    fn mode(&self, mode: Option<u32>) -> Option<u32> {
        mode.or_else(|| {
            fstatat(
                &self.dir,
                self.name.as_os_str(),
                AtFlags::AT_SYMLINK_NOFOLLOW,
            )
            .ok()
            .map(|info| Stat(info).mode())
        })
    }

    /// Lands `file`, written as the temporary `temp`: gives it `mode`, else the mode of the
    /// file it replaces, and `mtime_ns` where given, and renames it over the landing; a
    /// temporary that cannot land is removed. What the landing is now.
    pub(crate) fn commit(
        &self,
        temp: &OsStr,
        file: File,
        mode: Option<u32>,
        mtime_ns: Option<i64>,
    ) -> Result<Stat, RemoteError> {
        let failed = |errno: Errno| named(errno, &self.beside(temp));
        let mode = self.mode(mode);
        let landed = (|| {
            if let Some(mode) = mode {
                fchmod(
                    &file,
                    Mode::from_bits_truncate((mode & 0o7777) as libc::mode_t),
                )?;
            }
            if mtime_ns.is_some() {
                futimens(&file, &TimeSpec::UTIME_OMIT, &or_kept(mtime_ns))?;
            }
            drop(file);
            renameat(&self.dir, temp, &self.dir, self.name.as_os_str())
        })();
        if let Err(errno) = landed {
            self.discard(temp);
            return Err(failed(errno));
        }
        fstatat(
            &self.dir,
            self.name.as_os_str(),
            AtFlags::AT_SYMLINK_NOFOLLOW,
        )
        .map(Stat)
        .map_err(|errno| named(errno, &self.real))
    }

    /// Removes the temporary `temp`, which was not landed.
    pub(crate) fn discard(&self, temp: &OsStr) {
        let _ = unlinkat(&self.dir, temp, UnlinkatFlags::NoRemoveDir);
    }

    /// The temporary `temp` beside the landing, open to read.
    pub(crate) fn reopen(&self, temp: &OsStr) -> Result<File, RemoteError> {
        let flags = OFlag::O_RDONLY | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
        openat(&self.dir, temp, flags, Mode::empty())
            .map(File::from)
            .map_err(|errno| named(errno, &self.beside(temp)))
    }

    /// A temporary's real path, for what an error about it names.
    pub(crate) fn beside(&self, temp: &OsStr) -> String {
        let name = from_os(&self.name);
        let at = self.real.strip_suffix(name.as_str()).unwrap_or(&self.real);
        format!("{at}{}", from_os(temp))
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeMap;
    use std::fs;
    use std::io::Write;
    use std::os::unix::fs::{MetadataExt, PermissionsExt, symlink};
    use std::path::Path;

    use serde_json::json;

    /// Writes `data` where a write of `path` lands, as `fs.write` and S3 do.
    fn land(t: &ExportTable, path: &str, data: &[u8], mode: Option<u32>) -> Stat {
        let landing = Landing::at(t.walk(path, Last::Landing).unwrap());
        let (temp, mut file) = landing.spare(mode).unwrap();
        file.write_all(data).unwrap();
        landing.commit(&temp, file, mode, None).unwrap()
    }

    fn table(real: &Path) -> ExportTable {
        let spec = format!("/w:{}", real.display());
        ExportTable::parse(&[spec]).unwrap()
    }

    fn req(pairs: Value) -> Meta {
        pairs.as_object().unwrap().clone()
    }

    fn mtime_ns(info: &fs::Metadata) -> i64 {
        info.mtime() * 1_000_000_000 + info.mtime_nsec()
    }

    /// Whoever opens a file while it may be opened reads on whatever its mode is made later.
    #[test]
    fn a_temporary_is_made_for_nobody_its_mode_keeps_out() {
        let dir = tempfile::tempdir().unwrap();
        let landing = Landing::in_place(&dir.path().join("f")).unwrap();
        let made = |mode| {
            let (_, file) = landing.spare(mode).unwrap();
            file.metadata().unwrap().mode() & 0o777
        };
        assert_eq!(made(Some(0o600)), 0o600);
        assert_eq!(made(Some(0o100_400)), 0o600);
        assert_eq!(made(Some(0o755)) & 0o133, 0);
        fs::write(dir.path().join("f"), "kept").unwrap();
        fs::set_permissions(dir.path().join("f"), fs::Permissions::from_mode(0o600)).unwrap();
        assert_eq!(made(None), 0o600);
    }

    #[test]
    fn stat_and_listdir() {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join("f"), b"hello").unwrap();
        std::os::unix::fs::symlink("f", dir.path().join("l")).unwrap();
        let t = table(dir.path());
        let said = run(Op::Stat, &req(serde_json::json!({"path": "/w/f"})), &t).unwrap();
        assert_eq!(said["kind"], "file");
        assert_eq!(said["size"], 5);
        assert!(!said.contains_key("target"));
        let link = run(Op::Stat, &req(serde_json::json!({"path": "/w/l"})), &t).unwrap();
        assert_eq!(link["kind"], "link");
        assert_eq!(link["target"], "f");
        let listed = run(Op::Listdir, &req(serde_json::json!({"path": "/w"})), &t).unwrap();
        let mut names: Vec<_> = listed["entries"]
            .as_array()
            .unwrap()
            .iter()
            .map(|e| e["name"].as_str().unwrap().to_owned())
            .collect();
        names.sort();
        assert_eq!(names, ["f", "l"]);
        assert!(listed["mtime_ns"].as_i64().unwrap() > 0);
    }

    #[test]
    fn errors_are_spelled_as_python_spells_them() {
        let dir = tempfile::tempdir().unwrap();
        let t = table(dir.path());
        let missing = run(Op::Stat, &req(serde_json::json!({"path": "/w/nope"})), &t).unwrap_err();
        assert_eq!(missing.errno, libc::ENOENT);
        assert_eq!(
            missing.filename.as_deref(),
            Some(dir.path().join("nope").to_str().unwrap())
        );
        let keyless = run(Op::Stat, &Meta::new(), &t).unwrap_err();
        assert_eq!(keyless.errno, libc::EINVAL);
        assert_eq!(keyless.strerror, "malformed stat request: 'path'");
        let relative = run(Op::Unlink, &req(serde_json::json!({"path": "w"})), &t).unwrap_err();
        assert_eq!(
            relative.strerror,
            "malformed unlink request: virtual paths must be absolute, got 'w'"
        );
        let outside = run(Op::Stat, &req(serde_json::json!({"path": "/x"})), &t).unwrap_err();
        assert_eq!(outside.errno, libc::EACCES);
    }

    #[test]
    fn a_rename_told_not_to_replace_leaves_a_destination_that_is_there() {
        let dir = tempfile::tempdir().unwrap();
        let t = table(dir.path());
        let (src, dst) = (dir.path().join("src"), dir.path().join("dst"));
        fs::write(&src, b"new").unwrap();
        fs::write(&dst, b"precious").unwrap();
        let rename = |replace: Option<bool>| {
            let mut request = serde_json::json!({"src": "/w/src", "dst": "/w/dst"});
            if let Some(replace) = replace {
                request["replace"] = replace.into();
            }
            run(Op::Rename, &req(request), &t)
        };
        let refused = rename(Some(false)).unwrap_err();
        assert_eq!(refused.errno, libc::EEXIST);
        assert_eq!(fs::read(&src).unwrap(), b"new");
        assert_eq!(fs::read(&dst).unwrap(), b"precious");
        // Without the flag, as with it true, the destination is replaced.
        rename(None).unwrap();
        assert_eq!(fs::read(&dst).unwrap(), b"new");
        fs::write(&src, b"newer").unwrap();
        rename(Some(true)).unwrap();
        assert_eq!(fs::read(&dst).unwrap(), b"newer");
        assert!(!src.exists());
    }

    /// Whether the filesystem `dir` is on has `RENAME_NOREPLACE`: NFS has not, and the kernel
    /// then answers `EINVAL` to what the anchor passes on as it is. Asked of the kernel, by
    /// renaming a file to a name that is free.
    #[cfg(target_os = "linux")]
    fn renames_without_replacing(dir: &Path) -> bool {
        let (one, other) = (dir.join("probe-one"), dir.join("probe-other"));
        fs::write(&one, b"").unwrap();
        let (from, to) = (
            CString::new(one.as_os_str().as_bytes()).unwrap(),
            CString::new(other.as_os_str().as_bytes()).unwrap(),
        );
        let status = unsafe {
            libc::syscall(
                libc::SYS_renameat2,
                libc::AT_FDCWD,
                from.as_ptr(),
                libc::AT_FDCWD,
                to.as_ptr(),
                libc::RENAME_NOREPLACE,
            )
        };
        let refused = io::Error::last_os_error().raw_os_error();
        let _ = fs::remove_file(one);
        let _ = fs::remove_file(other);
        // Only `EINVAL` says it is not there; anything else is not this test's to explain.
        match (status, refused) {
            (0, _) => true,
            (_, Some(libc::EINVAL)) => false,
            (_, other) => panic!("renameat2 probe: {other:?}"),
        }
    }

    #[cfg(not(target_os = "linux"))]
    fn renames_without_replacing(_: &Path) -> bool {
        true
    }

    #[test]
    fn short_operations() {
        let dir = tempfile::tempdir().unwrap();
        let replace = !renames_without_replacing(dir.path());
        let t = table(dir.path());
        let go = |op, v: Value| run(op, &req(v), &t);
        go(
            Op::Mkdir,
            serde_json::json!({"path": "/w/a/b/c", "parents": true}),
        )
        .unwrap();
        go(
            Op::Mkdir,
            serde_json::json!({"path": "/w/a/b/c", "parents": true}),
        )
        .unwrap();
        assert_eq!(
            go(Op::Mkdir, serde_json::json!({"path": "/w/a"}))
                .unwrap_err()
                .errno,
            libc::EEXIST
        );
        fs::write(dir.path().join("f"), b"0123456789").unwrap();
        go(Op::Truncate, serde_json::json!({"path": "/w/f", "size": 3})).unwrap();
        assert_eq!(fs::read(dir.path().join("f")).unwrap(), b"012");
        go(
            Op::Chmod,
            serde_json::json!({"path": "/w/f", "mode": 0o100600}),
        )
        .unwrap();
        assert_eq!(
            fs::metadata(dir.path().join("f")).unwrap().mode() & 0o7777,
            0o600
        );
        go(
            Op::Rename,
            serde_json::json!({"src": "/w/f", "dst": "/w/g", "replace": replace}),
        )
        .unwrap();
        go(Op::Link, serde_json::json!({"src": "/w/g", "dst": "/w/h"})).unwrap();
        go(
            Op::Symlink,
            serde_json::json!({"target": "../anywhere", "path": "/w/s"}),
        )
        .unwrap();
        assert_eq!(
            go(Op::Readlink, serde_json::json!({"path": "/w/s"})).unwrap()["target"],
            "../anywhere"
        );
        go(
            Op::Utime,
            serde_json::json!({"path": "/w/g", "atime_ns": null, "mtime_ns": 5_000_000_123i64}),
        )
        .unwrap();
        let info = fs::metadata(dir.path().join("g")).unwrap();
        assert_eq!(mtime_ns(&info), 5_000_000_123);
        go(Op::Utime, serde_json::json!({"path": "/w/g"})).unwrap();
        assert!(mtime_ns(&fs::metadata(dir.path().join("g")).unwrap()) > 5_000_000_123);
        go(Op::Unlink, serde_json::json!({"path": "/w/h"})).unwrap();
        go(Op::Rmdir, serde_json::json!({"path": "/w/a/b/c"})).unwrap();
        assert!(!dir.path().join("a/b/c").exists());
    }

    #[test]
    fn writes_land_through_a_temporary_and_a_link() {
        let dir = tempfile::tempdir().unwrap();
        fs::write(dir.path().join("old"), b"x").unwrap();
        fs::set_permissions(dir.path().join("old"), fs::Permissions::from_mode(0o640)).unwrap();
        symlink("deep/new", dir.path().join("link")).unwrap();
        let t = table(dir.path());
        assert_eq!(land(&t, "/w/old", b"abcd", None).size(), 4);
        assert_eq!(fs::read(dir.path().join("old")).unwrap(), b"abcd");
        assert_eq!(
            fs::metadata(dir.path().join("old")).unwrap().mode() & 0o7777,
            0o640
        );

        land(&t, "/w/link", b"", Some(0o600));
        assert!(dir.path().join("deep/new").is_file());
        assert!(
            fs::symlink_metadata(dir.path().join("link"))
                .unwrap()
                .file_type()
                .is_symlink()
        );
        let left: Vec<_> = fs::read_dir(dir.path())
            .unwrap()
            .map(|e| e.unwrap().file_name())
            .collect();
        assert!(!left.iter().any(|n| n.to_string_lossy().ends_with(".tmp")));
    }

    /// Everything under `dir`, links not followed: each path below it, its kind, mode, times
    /// and content.
    fn snapshot(dir: &Path) -> BTreeMap<String, (u32, i64, Vec<u8>)> {
        let mut seen = BTreeMap::new();
        let mut pending = vec![dir.to_path_buf()];
        while let Some(at) = pending.pop() {
            let info = fs::symlink_metadata(&at).unwrap();
            let body = if info.is_dir() {
                pending.extend(fs::read_dir(&at).unwrap().map(|e| e.unwrap().path()));
                Vec::new()
            } else {
                fs::read(&at).unwrap()
            };
            seen.insert(
                at.display().to_string(),
                (info.mode(), mtime_ns(&info), body),
            );
        }
        seen
    }

    /// An export holding links out of it, absolute and relative: what would go through them is
    /// refused before anything is done, and the directory they name is left as it was, while
    /// links that stay inside the export lead on, however they are spelled.
    #[test]
    fn links_out_of_an_export_lead_nowhere() {
        let base = tempfile::tempdir().unwrap();
        let (w, outside) = (base.path().join("w"), base.path().join("outside"));
        fs::create_dir_all(w.join("sub")).unwrap();
        fs::create_dir_all(outside.join("keep")).unwrap();
        fs::write(outside.join("secret"), b"secret").unwrap();
        fs::write(w.join("f"), b"f").unwrap();
        fs::write(w.join("sub/g"), b"g").unwrap();
        symlink(&outside, w.join("out")).unwrap();
        symlink("../outside", w.join("up")).unwrap();
        symlink("sub", w.join("in")).unwrap();
        symlink(w.join("sub"), w.join("inabs")).unwrap();
        let before = snapshot(&outside);
        let t = table(&w);
        let go = |op, v: Value| run(op, &req(v), &t);
        let out = |result: Result<Meta, RemoteError>| result.unwrap_err().errno;
        for via in ["/w/out", "/w/up"] {
            let at = |name: &str| format!("{via}/{name}");
            assert_eq!(
                out(go(Op::Stat, json!({"path": at("secret")}))),
                libc::EXDEV
            );
            assert_eq!(out(go(Op::Listdir, json!({"path": via}))), libc::EXDEV);
            // Where a read or a write would land.
            for last in [Last::Referent, Last::Landing] {
                let walked = t.walk(&at("new"), last).err().unwrap();
                assert_eq!(walked.errno, libc::EXDEV);
            }
            for (op, request) in [
                (Op::Mkdir, json!({"path": at("made")})),
                (Op::Mkdir, json!({"path": at("a/b"), "parents": true})),
                (Op::Mkdir, json!({"path": via, "parents": true})),
                (Op::Symlink, json!({"target": "x", "path": at("l")})),
                (Op::Unlink, json!({"path": at("secret")})),
                (Op::Rmdir, json!({"path": at("keep")})),
                (Op::Rename, json!({"src": "/w/f", "dst": at("f")})),
                (Op::Rename, json!({"src": at("secret"), "dst": "/w/taken"})),
                (Op::Link, json!({"src": "/w/f", "dst": at("h")})),
                (Op::Link, json!({"src": at("secret"), "dst": "/w/h"})),
                (Op::Chmod, json!({"path": at("secret"), "mode": 0o777})),
                (Op::Truncate, json!({"path": at("secret"), "size": 0})),
                (Op::Utime, json!({"path": at("secret")})),
            ] {
                assert_eq!(out(go(op, request.clone())), libc::EXDEV, "{request}");
            }
        }
        assert_eq!(snapshot(&outside), before);
        // The links are the export's own entries, as any other.
        assert_eq!(
            go(Op::Stat, json!({"path": "/w/out"})).unwrap()["kind"],
            "link"
        );
        go(Op::Unlink, json!({"path": "/w/up"})).unwrap();
        assert_eq!(snapshot(&outside), before);

        for via in ["/w/in", "/w/inabs"] {
            let g = go(Op::Stat, json!({"path": format!("{via}/g")})).unwrap();
            assert_eq!(g["size"], 1);
        }
        land(&t, "/w/in/new", b"n", None);
        go(Op::Rename, json!({"src": "/w/f", "dst": "/w/in/f"})).unwrap();
        go(Op::Link, json!({"src": "/w/in/f", "dst": "/w/inabs/h"})).unwrap();
        assert_eq!(fs::read(w.join("sub/new")).unwrap(), b"n");
        let (f, h) = (w.join("sub/f"), w.join("sub/h"));
        assert_eq!(
            fs::metadata(f).unwrap().ino(),
            fs::metadata(h).unwrap().ino()
        );
    }

    /// `link`, `chmod` and `utime` cannot say whether they mean a final link or what it names:
    /// a link there is refused, and neither the link nor what it names changes.
    #[test]
    fn a_final_link_is_refused_where_the_request_cannot_say() {
        let dir = tempfile::tempdir().unwrap();
        let (f, l) = (dir.path().join("f"), dir.path().join("l"));
        fs::write(&f, b"f").unwrap();
        fs::set_permissions(&f, fs::Permissions::from_mode(0o640)).unwrap();
        symlink("f", &l).unwrap();
        let t = table(dir.path());
        let go = |op, v: Value| run(op, &req(v), &t);
        let stamps = || {
            let (file, link) = (fs::metadata(&f).unwrap(), fs::symlink_metadata(&l).unwrap());
            (file.mode(), mtime_ns(&file), mtime_ns(&link))
        };
        let before = stamps();
        for (op, request) in [
            (Op::Link, json!({"src": "/w/l", "dst": "/w/h"})),
            (Op::Chmod, json!({"path": "/w/l", "mode": 0o600})),
            (
                Op::Utime,
                json!({"path": "/w/l", "mtime_ns": 1_000_000_000}),
            ),
            (Op::Utime, json!({"path": "/w/l"})),
        ] {
            let refused = go(op, request.clone()).unwrap_err();
            assert_eq!(refused.errno, libc::EOPNOTSUPP, "{request}");
        }
        assert_eq!(stamps(), before);
        assert!(fs::symlink_metadata(dir.path().join("h")).is_err());
        // What the link names, asked for by its own name, is linked.
        go(Op::Link, json!({"src": "/w/f", "dst": "/w/h"})).unwrap();
        let h = fs::symlink_metadata(dir.path().join("h")).unwrap();
        assert_eq!(h.ino(), fs::metadata(&f).unwrap().ino());
    }
}
