//! The machine directory as a program behind Landlock finds it: empty but for what its fence
//! grants there. And the directories of this user's shared ssh connections, empty altogether.
//!
//! No right of Landlock governs a connection to a socket named by its path. So a flow's worker
//! is given a mount namespace in which an empty directory lies over each, at every place one leads
//! to it, with what the fence grants beneath the machine directory mounted where it was. The
//! kernel then finds nothing else there, by whatever name, link or descriptor it is looked for.

use std::ffi::{CStr, CString, OsStr};
use std::io;
use std::os::fd::{AsRawFd as _, FromRawFd as _, OwnedFd, RawFd};
use std::os::unix::ffi::OsStrExt as _;
use std::os::unix::fs::MetadataExt as _;
use std::path::{Component, Path, PathBuf};

use super::policy::{last_os_error, unescaped};
use super::seat::Seat;

/// The machine directories to hide from the program of `seat`, where it is a flow's worker: the
/// one its socket is in beside those the stores' protection names, which passes over a runtime
/// directory that is a link.
pub fn machines(seat: &Seat) -> Vec<PathBuf> {
    if !seat.worker {
        return Vec::new();
    }
    let own = (seat.callback.iter()).filter_map(|one| one.path().ancestors().nth(3));
    (own.map(PathBuf::from))
        .chain(super::private::machines_in(|name| {
            super::seat::var_os(name)
        }))
        .collect()
}

/// `directories` as each resolves, those that are there.
fn there(directories: impl IntoIterator<Item = PathBuf>) -> io::Result<Vec<PathBuf>> {
    let mut there = Vec::new();
    for one in directories {
        match std::fs::canonicalize(&one) {
            Ok(one) => there.push(one),
            Err(why) if why.kind() == io::ErrorKind::NotFound => {}
            Err(why) => return Err(why),
        }
    }
    Ok(there)
}

/// Every place but its own at which one of `directories` is mounted, or a part of one: what
/// bubblewrap, which leaves nothing at theirs but what is granted there, masks besides.
pub fn elsewhere(directories: impl IntoIterator<Item = PathBuf>) -> io::Result<Vec<String>> {
    let mounts = mounts(&std::fs::read_to_string("/proc/self/mountinfo")?);
    let mut found = Vec::new();
    for one in there(directories)? {
        let (whole, parts) = places(&one, &mounts)?;
        for at in whole.into_iter().chain(parts).filter(|at| *at != one) {
            found.push((at.into_os_string().into_string()).map_err(|at| {
                io::Error::other(format!("{} is not UTF-8", at.to_string_lossy()))
            })?);
        }
    }
    Ok(found)
}

/// One mount, as a line of `/proc/<pid>/mountinfo` says it.
struct Mount {
    id: u64,
    device: String,
    /// What of its file system is mounted.
    root: PathBuf,
    at: PathBuf,
}

fn mounts(info: &str) -> Vec<Mount> {
    let read = |line: &str| {
        let mut fields = line.split(' ');
        let id = fields.next()?.parse().ok()?;
        let device = fields.nth(1)?.to_owned();
        let root = unescaped(fields.next()?).into();
        let at = unescaped(fields.next()?).into();
        Some(Mount {
            id,
            device,
            root,
            at,
        })
    };
    info.lines().filter_map(read).collect()
}

/// `path` open for nothing but naming it, through no link at its end.
fn named(path: &CString) -> io::Result<OwnedFd> {
    // SAFETY: NUL-terminated and alive for the call.
    let fd = unsafe {
        libc::open(
            path.as_ptr(),
            libc::O_PATH | libc::O_NOFOLLOW | libc::O_CLOEXEC,
        )
    };
    if fd < 0 {
        return Err(last_os_error("open"));
    }
    // SAFETY: just opened, owned here.
    Ok(unsafe { OwnedFd::from_raw_fd(fd) })
}

/// Whether no directory on the way to `path` keeps this thread out.
fn reached(path: &CStr) -> bool {
    // SAFETY: NUL-terminated and alive for the call, which only fills `found`.
    unsafe {
        let mut found = std::mem::zeroed();
        libc::lstat(path.as_ptr(), &mut found) == 0
            || io::Error::last_os_error().raw_os_error() != Some(libc::EACCES)
    }
}

/// Whether a directory on the way keeps this thread, in `stands`, from coming to `path` from there,
/// by no matter what name that has.
fn barred(stands: &Path, path: &CStr) -> bool {
    let path = Path::new(OsStr::from_bytes(path.to_bytes()));
    let shared = (stands.components().zip(path.components()))
        .take_while(|(one, other)| one == other)
        .count();
    let up = stands
        .components()
        .skip(shared)
        .map(|_| Component::ParentDir);
    let from: PathBuf = up.chain(path.components().skip(shared)).collect();
    c(&from).is_ok_and(|from| !reached(&from))
}

fn c(path: &Path) -> io::Result<CString> {
    CString::new(path.as_os_str().as_bytes()).map_err(io::Error::other)
}

/// The id of the mount `path` is on.
fn mount_of(path: &Path) -> io::Result<u64> {
    let held = named(&c(path)?)?;
    let said = std::fs::read_to_string(format!("/proc/self/fdinfo/{}", held.as_raw_fd()))?;
    (said.lines())
        .find_map(|line| line.strip_prefix("mnt_id:")?.trim().parse().ok())
        .ok_or_else(|| io::Error::other("no mnt_id in fdinfo"))
}

/// Every place where `directory`, as it resolves, is found, itself among them, and every other
/// mount of something beneath it: a directory, or not.
fn places(directory: &Path, mounts: &[Mount]) -> io::Result<(Vec<PathBuf>, Vec<PathBuf>)> {
    let own = mount_of(directory)?;
    let own = (mounts.iter().find(|one| one.id == own))
        .ok_or_else(|| io::Error::other("its mount is not in mountinfo"))?;
    let within = directory.strip_prefix(&own.at).map_err(io::Error::other)?;
    let within = own.root.join(within);
    let is = std::fs::metadata(directory)?;
    let (mut whole, mut parts) = (vec![directory.to_owned()], Vec::new());
    for one in mounts.iter().filter(|one| one.device == own.device) {
        if let Ok(rest) = within.strip_prefix(&one.root) {
            // `join` of nothing would leave a trailing slash.
            let at = if rest.as_os_str().is_empty() {
                one.at.clone()
            } else {
                one.at.join(rest)
            };
            let same = std::fs::symlink_metadata(&at)
                .is_ok_and(|found| (found.dev(), found.ino()) == (is.dev(), is.ino()));
            if same && !whole.contains(&at) {
                whole.push(at);
            }
        } else if one.root.starts_with(&within)
            && !one.at.starts_with(directory)
            && one.at.symlink_metadata().is_ok()
        {
            parts.push(one.at.clone());
        }
    }
    Ok((whole, parts))
}

/// What is laid over one place.
#[derive(Debug)]
enum Over {
    /// An empty directory, in which each of these is made: what is granted, by its place among
    /// those kept, and before it the directories on the way to it.
    Directory(Vec<(CString, Option<usize>)>),
    /// Nothing: a file that is not one.
    File,
}

/// One place, and what is laid over it.
#[derive(Debug)]
struct Place {
    at: CString,
    over: Over,
    /// Whether it is a directory of ssh masters, or of one, not of a machine directory.
    masters: bool,
}

/// What lies over the directories hidden, made ready before the fork so that the child does
/// little.
#[derive(Debug)]
pub struct Hidden {
    /// What the fence grants beneath them, and whether each is a directory.
    kept: Vec<(CString, bool)>,
    over: Vec<Place>,
    /// The program's `HOME`, where it is started if its directory is hidden from it.
    home: Option<CString>,
}

impl Hidden {
    /// Hides `machines`, those that are there, but for what `granted` names in them, and
    /// `masters` whole, from a program whose `HOME` is `home`.
    pub fn of<'a>(
        machines: impl IntoIterator<Item = PathBuf>,
        masters: impl IntoIterator<Item = PathBuf>,
        granted: impl IntoIterator<Item = &'a String>,
        home: Option<&OsStr>,
    ) -> io::Result<Hidden> {
        let mounts = mounts(&std::fs::read_to_string("/proc/self/mountinfo")?);
        // As each resolves; one that is not there is not granted either.
        let granted: Vec<PathBuf> = (granted.into_iter())
            .filter_map(|one| std::fs::canonicalize(one).ok())
            .collect();
        let mut hidden = Hidden {
            kept: Vec::new(),
            over: Vec::new(),
            home: home.map(|home| c(Path::new(home))).transpose()?,
        };
        let machines = there(machines)?.into_iter().map(|one| (one, true));
        let masters = there(masters)?.into_iter().map(|one| (one, false));
        for (directory, grants) in machines.chain(masters) {
            let mut inside: Vec<&PathBuf> = (granted.iter())
                .filter(|one| grants && one.starts_with(&directory))
                .collect();
            inside.sort();
            // What is granted in what is granted comes with it.
            inside.dedup_by(|one, above| one.starts_with(above));
            let mut keeping = Vec::new();
            for one in inside {
                let rest = one.strip_prefix(&directory).expect("beneath it").to_owned();
                hidden.kept.push((c(one)?, one.is_dir()));
                keeping.push((rest, hidden.kept.len() - 1));
            }
            let (whole, parts) = places(&directory, &mounts)?;
            for at in whole {
                let mut made: Vec<(CString, Option<usize>)> = Vec::new();
                for (rest, which) in &keeping {
                    let mut path = at.clone();
                    for name in rest.parent().into_iter().flat_map(Path::components) {
                        let Component::Normal(name) = name else {
                            continue;
                        };
                        path.push(name);
                        let path = c(&path)?;
                        if !made.iter().any(|one| one.0 == path) {
                            made.push((path, None));
                        }
                    }
                    made.push((c(&at.join(rest))?, Some(*which)));
                }
                hidden.lay(&at, Over::Directory(made), !grants)?;
            }
            for at in parts {
                let over = if at.is_dir() {
                    Over::Directory(Vec::new())
                } else {
                    Over::File
                };
                hidden.lay(&at, over, !grants)?;
            }
        }
        Ok(hidden)
    }

    fn lay(&mut self, at: &Path, over: Over, masters: bool) -> io::Result<()> {
        let at = c(at)?;
        if !self.over.iter().any(|one| one.at == at) {
            self.over.push(Place { at, over, masters });
        }
        Ok(())
    }

    /// Lays them over, in the mount namespace this thread has just made of its own, and leaves
    /// its directory where that is under one of them. Call in a freshly forked child.
    pub fn mount(&self) -> io::Result<()> {
        // Before anything lies over them, and in this namespace, which mounts only its own.
        let kept: Vec<OwnedFd> = (self.kept.iter())
            .map(|(path, _)| named(path))
            .collect::<Result<_, _>>()?;
        // One place may be beneath another, which hides it: those are laid first that are.
        let mut order: Vec<&Place> = self.over.iter().collect();
        order.sort_by_key(|one| std::cmp::Reverse(one.at.as_bytes().len()));
        let stands = stands()?;
        let covered = |one: &&Place| {
            let at = Path::new(OsStr::from_bytes(one.at.as_bytes()));
            stands.as_ref().is_some_and(|stands| stands.starts_with(at))
        };
        let left = order.iter().any(covered);
        for Place { at, over, masters } in order {
            // Root may have found masters where only another user may enter: there this thread has
            // none of root's rights, so it can lay nothing, and the program find nothing.
            if *masters && !reached(at) && stands.as_deref().is_some_and(|one| barred(one, at)) {
                continue;
            }
            match over {
                Over::File => bound(c"/dev/null", at)?,
                Over::Directory(made) => {
                    laid(at, *masters)?;
                    for (path, which) in made {
                        match which {
                            Some(which) => {
                                if self.kept[*which].1 {
                                    directory(path)?;
                                } else {
                                    file(path)?;
                                }
                                bound(&own(kept[*which].as_raw_fd()), path)?;
                            }
                            None => directory(path)?,
                        }
                    }
                    let shut = libc::MS_REMOUNT | libc::MS_BIND | libc::MS_RDONLY | PLAIN;
                    mounted(None, at, None, shut, None)?;
                }
            }
        }
        match stands {
            Some(stands) if left => self.settled(&c(&stands)?),
            // What a user namespace has no capability for is not looked up again.
            _ => Ok(()),
        }
    }

    /// Stands where bubblewrap's relay would start the program: in `named`, the directory it was
    /// started in, if that is granted, else in its `HOME`, else at `/`. Never in the one it was
    /// in, from which a relative name would lead on to what is hidden.
    fn settled(&self, named: &CString) -> io::Result<()> {
        entered(c"/")?;
        let _ = std::iter::once(named)
            .chain(&self.home)
            .find(|at| entered(at).is_ok());
        Ok(())
    }
}

/// What a mount that holds nothing to run or to open as a device is made with.
const PLAIN: libc::c_ulong = libc::MS_NOSUID | libc::MS_NODEV | libc::MS_NOEXEC;

fn own(fd: RawFd) -> CString {
    CString::new(format!("/proc/self/fd/{fd}")).expect("no NUL")
}

fn mounted(
    what: Option<&CStr>,
    at: &CStr,
    kind: Option<&CStr>,
    flags: libc::c_ulong,
    options: Option<&CStr>,
) -> io::Result<()> {
    let or_null = |one: Option<&CStr>| one.map_or(std::ptr::null(), CStr::as_ptr);
    // SAFETY: each is NUL-terminated and alive for the call, or null, which the kernel takes.
    let done = unsafe {
        libc::mount(
            or_null(what),
            at.as_ptr(),
            or_null(kind),
            flags,
            or_null(options).cast(),
        )
    };
    if done != 0 {
        return Err(last_os_error("mount, hiding a directory"));
    }
    Ok(())
}

/// An empty directory over `at`: this user's alone, as a machine directory is. Over one of ssh
/// `masters` open to others, as what bubblewrap lays is, so that Humanize's own ssh behind the fence
/// takes it for none to share a connection in ([`crate::transport::road::reuse_flags`]), where no
/// socket could be made, and goes on without.
fn laid(at: &CStr, masters: bool) -> io::Result<()> {
    let options = if masters {
        c"mode=0755,size=64k"
    } else {
        c"mode=0700,size=64k"
    };
    mounted(Some(c"hmz"), at, Some(c"tmpfs"), PLAIN, Some(options))
}

/// `what` at `at` too, with whatever is mounted beneath it.
fn bound(what: &CStr, at: &CStr) -> io::Result<()> {
    mounted(Some(what), at, None, libc::MS_BIND | libc::MS_REC, None)
}

fn directory(at: &CStr) -> io::Result<()> {
    // SAFETY: NUL-terminated and alive for the call.
    if unsafe { libc::mkdir(at.as_ptr(), 0o700) } != 0 {
        return Err(last_os_error("mkdir, hiding a directory"));
    }
    Ok(())
}

fn file(at: &CStr) -> io::Result<()> {
    let flags = libc::O_CREAT | libc::O_EXCL | libc::O_WRONLY | libc::O_CLOEXEC;
    // SAFETY: NUL-terminated and alive for the call.
    let fd = unsafe { libc::open(at.as_ptr(), flags, 0o600) };
    if fd < 0 {
        return Err(last_os_error("open, hiding a directory"));
    }
    // SAFETY: just opened, owned here.
    drop(unsafe { OwnedFd::from_raw_fd(fd) });
    Ok(())
}

/// This thread's directory. None where it was removed: it holds nothing, and is left.
fn stands() -> io::Result<Option<PathBuf>> {
    match std::env::current_dir() {
        Ok(stands) => Ok(Some(stands)),
        Err(why) if why.kind() == io::ErrorKind::NotFound => Ok(None),
        Err(why) => Err(why),
    }
}

fn entered(directory: &CStr) -> io::Result<()> {
    // SAFETY: NUL-terminated and alive for the call.
    if unsafe { libc::chdir(directory.as_ptr()) } != 0 {
        return Err(last_os_error(&directory.to_string_lossy()));
    }
    Ok(())
}
