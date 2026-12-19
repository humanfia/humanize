//! What a native turn does on this machine: finding the files it carries, telling a sign-in
//! that refreshes itself, and writing one back whole.
//!
//! A fenced program may write where an account keeps its credentials, so what a turn carries
//! is reached from a directory held open ([`Source`]) through no link, and a sign-in is written
//! back in the directory it was read from, held since: a link put in the way fails rather than
//! leads elsewhere.
//!
//! `refreshes` is `hmz.coganchor._lending`'s, `writes` is
//! `hmz.atomic.writes`, and `normpath`/`join` are `posixpath`'s. Unit 12's
//! `lending` declares only `lent`, so the rest of `_lending` lives here until it says more.

use std::ffi::{OsStr, OsString};
use std::fs;
use std::io::{self, Read, Write};
use std::os::fd::{AsFd, OwnedFd};
use std::os::unix::ffi::OsStrExt;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat, renameat};
use nix::sys::stat::{Mode, fstat, fstatat};
use nix::unistd::{UnlinkatFlags, unlinkat};

use crate::beneath::{Root, Stat, entries, passing};
use crate::fence::{Fence, Outside};
use crate::proto::json;

/// How large a credential carried to the target may be, which is as much of a file as is read
/// to ask whether it is a sign-in (`_lending._AT_MOST`): a token is hundreds of bytes.
pub(super) const AT_MOST: u64 = 1 << 20;

/// `posixpath.normpath`.
pub(super) fn normpath(path: &str) -> String {
    if path.is_empty() {
        return ".".into();
    }
    let slashes = path.len() - path.trim_start_matches('/').len();
    let lead = match slashes {
        0 => "",
        2 => "//",
        _ => "/",
    };
    let mut parts: Vec<&str> = Vec::new();
    for part in path.split('/') {
        match part {
            "" | "." => {}
            ".." if parts.last().is_some_and(|last| *last != "..") => {
                parts.pop();
            }
            ".." if !lead.is_empty() => {}
            _ => parts.push(part),
        }
    }
    let joined = format!("{lead}{}", parts.join("/"));
    if joined.is_empty() {
        ".".into()
    } else {
        joined
    }
}

/// `posixpath.join` of two parts.
pub(super) fn join(head: &str, tail: &str) -> String {
    if tail.starts_with('/') {
        tail.to_owned()
    } else if head.is_empty() || head.ends_with('/') {
        format!("{head}{tail}")
    } else {
        format!("{head}/{tail}")
    }
}

/// `posixpath.join` of a head and any number of parts.
pub(super) fn joined<'a>(head: &str, parts: impl IntoIterator<Item = &'a str>) -> String {
    parts
        .into_iter()
        .fold(head.to_owned(), |at, part| join(&at, part))
}

/// `posixpath.relpath` of two absolute paths.
pub(super) fn relpath(path: &str, start: &str) -> String {
    let parts = |said: &str| -> Vec<String> {
        normpath(said)
            .split('/')
            .filter(|part| !part.is_empty())
            .map(str::to_owned)
            .collect()
    };
    let (to, from) = (parts(path), parts(start));
    let common = to
        .iter()
        .zip(&from)
        .take_while(|(one, other)| one == other)
        .count();
    let mut rel: Vec<&str> = vec![".."; from.len() - common];
    rel.extend(to[common..].iter().map(String::as_str));
    if rel.is_empty() {
        ".".into()
    } else {
        rel.join("/")
    }
}

/// A directory whose files a native turn carries to the target, an account's credentials or a
/// flow's skill, held open as this machine reaches it -- as the CLI's fence here reads it,
/// where it has one ([`Source::at`]). What is beneath it is reached from it through no link and
/// read only as a regular file, never one of Humanize's stores, as the cog reads for a program
/// outside a fence whose only grant is this directory ([`Outside`]).
pub(super) struct Source {
    root: Root,
    outside: Outside,
}

/// One file of a [`Source`] as it was read.
pub(super) struct Carried {
    /// The directory it is in, held open since.
    pub(super) dir: OwnedFd,
    /// Its name there.
    pub(super) name: OsString,
    /// What it held.
    pub(super) said: Vec<u8>,
    /// Its permission bits.
    pub(super) mode: u32,
}

impl Source {
    /// The directory at `path`, held, a relative `path` taken from the turn's directory; None
    /// where nothing is there, which has nothing to carry. Where `fence` is the fence of the
    /// CLI it is carried for, reached as that fence reads it ([`Fence::lead`]): one that leads
    /// through a link a program the fence holds could have made is refused (`ELOOP`), and what
    /// it leads to is never reached.
    pub(super) fn at(path: &str, fence: Option<&Fence>) -> io::Result<Option<Source>> {
        let named = Source::named(path)?;
        let reached = match fence {
            None => Root::reach(Path::new(&named)),
            Some(fence) => match fence.lead(&named, &crate::fence::guarded()?) {
                Some(lead) => Root::led(Path::new(&named), Path::new(&lead)),
                None => {
                    return Err(crate::fence::policy::os_said(
                        libc::ELOOP,
                        "it leads through a link a fenced program could have made",
                        &named,
                    ));
                }
            },
        };
        let root = match reached {
            Ok(root) => root,
            Err(why) if why.raw_os_error() == Some(libc::ENOENT) => return Ok(None),
            Err(why) => return Err(why),
        };
        let outside = Outside::of(&Fence {
            read: vec![named],
            ..Fence::default()
        })?;
        Ok(Some(Source { root, outside }))
    }

    /// `path` made absolute, a relative one taken from the turn's directory.
    fn named(path: &str) -> io::Result<String> {
        Ok(if path.starts_with('/') {
            normpath(path)
        } else {
            let here = json::from_os(crate::fence::seat::current_dir()?.as_os_str());
            normpath(&join(&here, path))
        })
    }

    /// Where `parts` beneath it are, as its path names it.
    pub(super) fn path(&self, parts: &[String]) -> PathBuf {
        let mut at = self.root.named().to_path_buf();
        at.extend(parts);
        at
    }

    /// Every regular file beneath it, as `sorted(p for p in Path(root).rglob("*") if
    /// p.is_file())` finds them but for links, which are neither followed nor counted: in the
    /// order of their parts, each as its parts beneath it, spelled as the wire spells them.
    /// Refused where a directory beneath it cannot be listed or entered.
    pub(super) fn files(&self) -> io::Result<Vec<Vec<String>>> {
        let mut found = Vec::new();
        walk(self.root.fd(), &mut Vec::new(), &mut found)?;
        found.sort();
        Ok(found
            .into_iter()
            .map(|parts| parts.iter().map(|part| json::from_os(part)).collect())
            .collect())
    }

    /// The file at `parts` beneath it, read whole, of at most `most` bytes where that is given:
    /// refused where a name on the way or the file itself is a link (`ELOOP`), where it is not a
    /// regular file or is larger, and where it is one of Humanize's stores.
    pub(super) fn read(&self, parts: &[String], most: Option<u64>) -> io::Result<Carried> {
        let Some((name, upper)) = parts.split_last() else {
            return Err(Errno::EINVAL.into());
        };
        let dir = self.root.unlinked(&upper.join("/"), &|_, _| false)?;
        let name = json::to_os(name);
        let at = json::from_os(self.path(parts).as_os_str());
        let (said, mode) = read_in(&dir, &name, most, |file| {
            self.outside
                .allows(&at, &[dir.as_fd(), file.as_fd()], false)
        })?;
        Ok(Carried {
            dir,
            name,
            said,
            mode,
        })
    }
}

/// Each regular file beneath the directory `dir` holds, as its parts after `under`: a directory
/// is entered through no link, and a link is neither followed nor counted. An entry gone as it
/// is looked at is passed over; any other failure to list or enter one fails the walk.
fn walk(
    dir: &OwnedFd,
    under: &mut Vec<OsString>,
    found: &mut Vec<Vec<OsString>>,
) -> io::Result<()> {
    for name in entries(dir)? {
        let name = name?;
        let seen = match fstatat(dir, name.as_os_str(), AtFlags::AT_SYMLINK_NOFOLLOW) {
            Ok(seen) => Stat(seen),
            Err(Errno::ENOENT) => continue,
            Err(errno) => return Err(errno.into()),
        };
        if seen.is_dir() {
            let inner = match openat(dir, name.as_os_str(), passing(), Mode::empty()) {
                Ok(inner) => inner,
                Err(Errno::ENOENT) => continue,
                Err(errno) => return Err(errno.into()),
            };
            under.push(name);
            walk(&inner, under, found)?;
            under.pop();
        } else if seen.is_file() {
            under.push(name);
            found.push(under.clone());
            under.pop();
        }
    }
    Ok(())
}

/// The file `name` in the directory `dir` holds, opened through no link: refused (`ELOOP`)
/// where it is a link, and where it is not a regular file.
pub(super) fn regular(dir: &OwnedFd, name: &OsStr) -> io::Result<(fs::File, Stat)> {
    let flags = OFlag::O_RDONLY | OFlag::O_NOFOLLOW | OFlag::O_NONBLOCK | OFlag::O_CLOEXEC;
    let file = fs::File::from(openat(dir, name, flags, Mode::empty())?);
    let seen = Stat(fstat(&file)?);
    if !seen.is_file() {
        return Err(io::Error::new(
            io::ErrorKind::InvalidInput,
            "not a regular file",
        ));
    }
    Ok((file, seen))
}

/// What the regular file `name` in the directory `dir` holds ([`regular`]), read whole once
/// `may` lets it be read, asked with the file open, and its permission bits: refused
/// (`EFBIG`) where it holds more than `most` bytes, where that is given.
pub(super) fn read_in(
    dir: &OwnedFd,
    name: &OsStr,
    most: Option<u64>,
    may: impl FnOnce(&fs::File) -> bool,
) -> io::Result<(Vec<u8>, u32)> {
    let (file, seen) = regular(dir, name)?;
    if !may(&file) {
        return Err(io::Error::new(
            io::ErrorKind::PermissionDenied,
            "one of Humanize's own stores",
        ));
    }
    let mut said = Vec::new();
    match most {
        Some(most) => {
            file.take(most + 1).read_to_end(&mut said)?;
            if said.len() as u64 > most {
                return Err(Errno::EFBIG.into());
            }
        }
        None => {
            (&file).read_to_end(&mut said)?;
        }
    }
    Ok((said, seen.mode() & 0o7777))
}

/// Whether some bytes hold a refresh token, in any spelling `_lending.REFRESHES` knows:
/// `refresh[_-]?token`, or `"refresh":` (either quote, any space before the colon), any case.
pub(super) fn refreshes(said: &[u8]) -> bool {
    let low = said.to_ascii_lowercase();
    let at = |from: usize, word: &[u8]| low.get(from..).is_some_and(|rest| rest.starts_with(word));
    let quote = |from: usize| matches!(low.get(from), Some(b'"' | b'\''));
    (0..low.len()).filter(|i| at(*i, b"refresh")).any(|i| {
        let after = i + b"refresh".len();
        if at(after, b"token")
            || (matches!(low.get(after), Some(b'_' | b'-')) && at(after + 1, b"token"))
        {
            return true;
        }
        if i == 0 || !quote(i - 1) || !quote(after) {
            return false;
        }
        let mut next = after + 1;
        while matches!(
            low.get(next),
            Some(b' ' | b'\t' | b'\n' | b'\r' | 0x0b | 0x0c)
        ) {
            next += 1;
        }
        low.get(next) == Some(&b':')
    })
}

/// Whether some bytes are a whole JSON document, as every sign-in file of these CLIs is
/// (`anchor._json`).
pub(super) fn is_json(said: &[u8]) -> bool {
    serde_json::from_slice::<serde_json::Value>(said).is_ok()
}

/// Puts an entry in place at `name` in the directory `dir` holds, never through a link: `make`
/// makes it whole under the name it is given, `.hmz.<16 hex>.new` in that directory (failing
/// with `EEXIST` where that name is taken, for another to be tried), and it is renamed over
/// `name`, which replaces what is there rather than follows it. Where anything fails, what was
/// at `name` is left as it was and nothing is left beside it. Answers the name it was made
/// under, which a rename over another name of the same file leaves where it was.
pub(super) fn placed(
    dir: &OwnedFd,
    name: &OsStr,
    make: impl Fn(&OsStr) -> io::Result<()>,
) -> io::Result<OsString> {
    let beside = loop {
        let beside = OsString::from(format!(
            ".hmz.{}.new",
            hex::encode(rand::random::<[u8; 8]>())
        ));
        match make(&beside) {
            Ok(()) => break beside,
            Err(why) if why.raw_os_error() == Some(libc::EEXIST) => continue,
            Err(why) => {
                let _ = unlinkat(dir, beside.as_os_str(), UnlinkatFlags::NoRemoveDir);
                return Err(why);
            }
        }
    };
    if let Err(errno) = renameat(dir, beside.as_os_str(), dir, name) {
        let _ = unlinkat(dir, beside.as_os_str(), UnlinkatFlags::NoRemoveDir);
        return Err(errno.into());
    }
    Ok(beside)
}

/// Replaces the file `name` in the directory `dir` holds with `said`, whole and on disk before
/// it is moved into place ([`placed`]), with the permission bits `keeps` where given and
/// otherwise what the umask leaves of `0666` (`atomic.writes`).
pub(super) fn writes(
    dir: &OwnedFd,
    name: &OsStr,
    said: &[u8],
    keeps: Option<u32>,
) -> io::Result<()> {
    let flags =
        OFlag::O_WRONLY | OFlag::O_CREAT | OFlag::O_EXCL | OFlag::O_NOFOLLOW | OFlag::O_CLOEXEC;
    let mode = Mode::from_bits_truncate(if keeps.is_none() { 0o666 } else { 0o600 });
    placed(dir, name, |beside| {
        let mut file = fs::File::from(openat(dir, beside, flags, mode)?);
        if let Some(mode) = keeps {
            file.set_permissions(fs::Permissions::from_mode(mode))?;
        }
        file.write_all(said)?;
        file.sync_all()
    })
    .map(drop)
}

/// The path with every link on the way resolved, as far as there is anything to resolve
/// (`os.path.realpath`, not strict). `path` is absolute.
pub(super) fn resolved(path: &Path) -> PathBuf {
    let mut out = PathBuf::from("/");
    let mut pending: Vec<OsString> = path
        .components()
        .rev()
        .map(|part| part.as_os_str().to_owned())
        .collect();
    let mut hops = 0;
    while let Some(part) = pending.pop() {
        match part.as_bytes() {
            b"/" | b"" | b"." => continue,
            b".." => {
                out.pop();
                continue;
            }
            _ => {}
        }
        let next = out.join(&part);
        match fs::read_link(&next) {
            Ok(target) if hops < 40 => {
                hops += 1;
                if target.is_absolute() {
                    out = PathBuf::from("/");
                }
                pending.extend(
                    target
                        .components()
                        .rev()
                        .map(|one| one.as_os_str().to_owned()),
                );
            }
            _ => out = next,
        }
    }
    out
}

/// Whether `path` is `root` or inside it (`os.path.commonpath([path, root]) == root`).
pub(super) fn within(path: &Path, root: &Path) -> bool {
    path.starts_with(root)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normpath_is_posixpaths() {
        for (said, meant) in [
            ("", "."),
            ("/", "/"),
            ("//a", "//a"),
            ("///a/", "/a"),
            ("a/./b/../c", "a/c"),
            ("../a", "../a"),
            ("/../a", "/a"),
            ("a/..", "."),
        ] {
            assert_eq!(normpath(said), meant, "{said}");
        }
    }

    #[test]
    fn relpath_is_posixpaths() {
        assert_eq!(relpath("/h/.claude/x", "/h"), ".claude/x");
        assert_eq!(relpath("/h/a/../b", "/h/"), "b");
        assert_eq!(relpath("/h", "/h"), ".");
        assert_eq!(relpath("/h/..", "/h"), "..");
        assert_eq!(relpath("/a", "/"), "a");
    }

    #[test]
    fn join_is_posixpaths() {
        assert_eq!(join("/s", "codex_home"), "/s/codex_home");
        assert_eq!(join("/s/", "x"), "/s/x");
        assert_eq!(join("/s", ""), "/s/");
        assert_eq!(join("/s", "/abs"), "/abs");
        assert_eq!(
            joined("/s/h", ["", "review", "SKILL.md"]),
            "/s/h/review/SKILL.md"
        );
    }

    #[test]
    fn refresh_tokens_are_told_in_every_spelling() {
        for said in [
            &br#"{"tokens": {"refresh_token": "r"}}"#[..],
            br#"{"refreshToken": "r"}"#,
            br#"{"REFRESH-TOKEN": 1}"#,
            br#"{"refresh" : "r"}"#,
            br#"{'refresh':"r"}"#,
        ] {
            assert!(refreshes(said), "{}", String::from_utf8_lossy(said));
        }
        for said in [
            &br#"{"OPENAI_API_KEY": "sk-a"}"#[..],
            br#"{"refresh": }"#.split_at(9).0,
            br#"{"refreshes": 1}"#,
            br#"refresh"#,
        ] {
            assert!(!refreshes(said), "{}", String::from_utf8_lossy(said));
        }
    }

    #[test]
    fn files_are_found_as_rglob_finds_them_but_for_links() {
        let dir = tempfile::tempdir().unwrap();
        let root = dir.path();
        fs::create_dir_all(root.join("a")).unwrap();
        fs::create_dir_all(root.join("elsewhere")).unwrap();
        fs::write(root.join("a/x"), "").unwrap();
        fs::write(root.join("a-b"), "").unwrap();
        fs::write(root.join("elsewhere/y"), "").unwrap();
        std::os::unix::fs::symlink(root.join("a/x"), root.join("linked")).unwrap();
        std::os::unix::fs::symlink(root.join("elsewhere"), root.join("z")).unwrap();
        let source = Source::at(root.to_str().unwrap(), None).unwrap().unwrap();
        assert_eq!(
            source.files().unwrap(),
            [vec!["a", "x"], vec!["a-b"], vec!["elsewhere", "y"]]
        );
        assert!(Source::at("/no/such/place", None).unwrap().is_none());
    }

    #[test]
    fn a_directory_carried_for_a_fenced_cli_is_reached_as_its_fence_reads_it() {
        // Not under a temporary directory, which every fence counts as written.
        let dir = tempfile::tempdir_in(env!("CARGO_MANIFEST_DIR")).unwrap();
        let root = fs::canonicalize(dir.path()).unwrap();
        fs::create_dir_all(root.join("work/skills")).unwrap();
        fs::create_dir_all(root.join("secret")).unwrap();
        fs::write(root.join("secret/key"), "").unwrap();
        let skill = root.join("work/skills/notes");
        std::os::unix::fs::symlink(root.join("secret"), &skill).unwrap();
        let named = skill.to_str().unwrap();
        let fence = Fence {
            write: vec![root.join("work").to_string_lossy().into_owned()],
            ..Fence::default()
        };
        // A link where the CLI may write: refused, what it leads to never reached.
        let why = Source::at(named, Some(&fence)).err().unwrap();
        assert_eq!(crate::fence::policy::errno_of(&why), Some(libc::ELOOP));
        // One its fence keeps, which no turn changes, is followed; as is any for a CLI held to
        // no fence, as before.
        let kept = Fence {
            keep: vec![named.to_owned()],
            ..fence
        };
        let source = Source::at(named, Some(&kept)).unwrap().unwrap();
        assert_eq!(source.files().unwrap(), [vec!["key"]]);
        assert!(Source::at(named, None).unwrap().is_some());
    }

    #[test]
    fn writes_keep_the_mode_and_leave_nothing_beside() {
        let dir = tempfile::tempdir().unwrap();
        let at = dir.path().join("auth.json");
        fs::write(&at, "old").unwrap();
        let held = fs::File::open(dir.path()).unwrap().into();
        writes(&held, OsStr::new("auth.json"), b"new", Some(0o600)).unwrap();
        assert_eq!(fs::read(&at).unwrap(), b"new");
        assert_eq!(
            fs::metadata(&at).unwrap().permissions().mode() & 0o777,
            0o600
        );
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 1);
    }

    #[test]
    fn resolving_follows_links_as_far_as_they_go() {
        let dir = tempfile::tempdir().unwrap();
        let root = resolved(dir.path());
        std::os::unix::fs::symlink("/etc", root.join("out")).unwrap();
        assert_eq!(
            resolved(&root.join("out/x")),
            resolved(Path::new("/etc")).join("x")
        );
        assert_eq!(resolved(&root.join("a/../b")), root.join("b"));
        assert!(!within(&resolved(&root.join("out")), &root));
        assert!(within(&root.join("b"), &root));
    }
}
