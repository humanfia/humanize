//! Paths as the strings they were given, by the rules of Python's `os.path`, which the router
//! normalises its settings with too: [`normpath`], [`abspath`], [`expanduser`], [`realpath`] and
//! [`which`].

use std::ffi::{CString, OsStr, OsString};
use std::fs;
use std::os::unix::ffi::OsStrExt;
use std::path::Path;

/// `os.path.basename`.
pub(crate) fn basename(path: &str) -> &str {
    path.rsplit('/').next().unwrap_or(path)
}

/// `os.path.dirname`: everything before the last `/`, its trailing slashes dropped unless
/// that is all there is.
pub(crate) fn dirname(path: &str) -> &str {
    let Some(at) = path.rfind('/') else {
        return "";
    };
    let head = &path[..=at];
    if head.chars().all(|c| c == '/') {
        head
    } else {
        head.trim_end_matches('/')
    }
}

/// `posixpath.join(a, b)` for two parts.
pub(crate) fn join(a: &str, b: &str) -> String {
    if b.starts_with('/') {
        b.to_owned()
    } else if a.is_empty() || a.ends_with('/') {
        format!("{a}{b}")
    } else {
        format!("{a}/{b}")
    }
}

/// `posixpath.normpath`: lexical, `..` popping a name, a leading `//` kept as POSIX allows.
pub fn normpath(path: &str) -> String {
    if path.is_empty() {
        return ".".to_owned();
    }
    let slashes = if path.starts_with("//") && !path.starts_with("///") {
        2
    } else if path.starts_with('/') {
        1
    } else {
        0
    };
    let mut kept: Vec<&str> = Vec::new();
    for one in path.split('/') {
        if one.is_empty() || one == "." {
            continue;
        }
        if one != ".." || (slashes == 0 && kept.is_empty()) || kept.last() == Some(&"..") {
            kept.push(one);
        } else if !kept.is_empty() {
            kept.pop();
        }
    }
    let joined = format!("{}{}", "/".repeat(slashes), kept.join("/"));
    if joined.is_empty() {
        ".".to_owned()
    } else {
        joined
    }
}

/// A variable as Python's `os.environ` has it: set is set, whatever its bytes (a value
/// that is not UTF-8 is carried lossily, every path here being a string).
pub(crate) fn env_string(name: &str) -> Option<String> {
    crate::fence::seat::var_os(name).map(|one| one.to_string_lossy().into_owned())
}

/// This process's working directory, as a string (`/` where it has none, which Python
/// would raise for instead).
fn getcwd() -> String {
    crate::fence::seat::current_dir()
        .map(|one| one.to_string_lossy().into_owned())
        .unwrap_or_else(|_| "/".to_owned())
}

/// `os.path.abspath`: joined to the working directory where relative, then normalised.
pub fn abspath(path: &str) -> String {
    if path.starts_with('/') {
        normpath(path)
    } else {
        normpath(&join(&getcwd(), path))
    }
}

/// `os.path.expanduser`: a leading `~` or `~/` is `$HOME` (the password database's home
/// where it is unset); `~user` is that user's home; anything else is left alone.
pub fn expanduser(path: &str) -> String {
    let Some(rest) = path.strip_prefix('~') else {
        return path.to_owned();
    };
    let cut = rest.find('/').unwrap_or(rest.len());
    let (user, tail) = rest.split_at(cut);
    let home = if user.is_empty() {
        env_string("HOME").or_else(|| {
            nix::unistd::User::from_uid(nix::unistd::getuid())
                .ok()
                .flatten()
                .map(|one| one.dir.to_string_lossy().into_owned())
        })
    } else {
        nix::unistd::User::from_name(user)
            .ok()
            .flatten()
            .map(|one| one.dir.to_string_lossy().into_owned())
    };
    let Some(home) = home else {
        return path.to_owned();
    };
    let home = home.trim_end_matches('/');
    let joined = format!("{home}{tail}");
    if joined.is_empty() {
        "/".to_owned()
    } else {
        joined
    }
}

/// `os.path.realpath` (not strict): every symlink on the way followed, a name that is not
/// there kept as it was written, and a loop left where it was found -- `posixpath.realpath`
/// as Python 3.13 and later walk it.
pub fn realpath(path: &str) -> String {
    // The parts still to walk, last first; `None` marks a link resolved, the link itself
    // following it.
    let mut rest: Vec<Option<String>> = path
        .split('/')
        .rev()
        .map(|one| Some(one.to_owned()))
        .collect();
    let mut at = if path.starts_with('/') {
        "/".to_owned()
    } else {
        getcwd()
    };
    let mut seen: std::collections::HashMap<String, Option<String>> = Default::default();
    while let Some(name) = rest.pop() {
        let Some(name) = name else {
            if let Some(Some(link)) = rest.pop() {
                seen.insert(link, Some(at.clone()));
            }
            continue;
        };
        if name.is_empty() || name == "." {
            continue;
        }
        if name == ".." {
            let cut = at.rfind('/').unwrap_or(0);
            at.truncate(cut);
            if at.is_empty() {
                at.push('/');
            }
            continue;
        }
        let next = if at == "/" {
            format!("/{name}")
        } else {
            format!("{at}/{name}")
        };
        let Ok(meta) = fs::symlink_metadata(&next) else {
            at = next;
            continue;
        };
        if !meta.file_type().is_symlink() {
            at = next;
            continue;
        }
        if let Some(known) = seen.get(&next) {
            // A link already resolved is its answer; one still being resolved is a loop.
            at = known.clone().unwrap_or(next);
            continue;
        }
        let Ok(target) = fs::read_link(&next) else {
            at = next;
            continue;
        };
        let target = target.to_string_lossy().into_owned();
        seen.insert(next.clone(), None);
        rest.push(Some(next));
        rest.push(None);
        if target.starts_with('/') {
            at = "/".to_owned();
        }
        rest.extend(target.split('/').rev().map(|one| Some(one.to_owned())));
    }
    at
}

/// The links a path may lead through, as many as the kernel follows.
const LINKS: usize = 40;

/// The real path of the absolute `path`, where everything on the way is there and `may` be passed:
/// each directory and each link, by its own real path, and what it ends at.
pub(crate) fn followed(path: &str, may: impl Fn(&str) -> bool) -> Option<String> {
    let parts = |path: &str| -> Vec<String> { path.split('/').rev().map(str::to_owned).collect() };
    let (mut rest, mut at, mut links) = (parts(path), String::new(), 0);
    while let Some(name) = rest.pop() {
        match &*name {
            "" | "." => continue,
            ".." => {
                at.truncate(at.rfind('/').unwrap_or(0));
                continue;
            }
            _ => {}
        }
        let next = format!("{at}/{name}");
        if !may(&next) {
            return None;
        }
        if !fs::symlink_metadata(&next).ok()?.is_symlink() {
            at = next;
            continue;
        }
        links += 1;
        if links > LINKS {
            return None;
        }
        // A name that is not text cannot be told from another.
        let target = fs::read_link(&next).ok()?.into_os_string().into_string();
        let target = target.ok()?;
        if target.starts_with('/') {
            at.clear();
        }
        rest.extend(parts(&target));
    }
    Some(at)
}

/// Whether `path` is a regular file, through links (`os.path.isfile`).
pub(crate) fn is_file(path: &str) -> bool {
    fs::metadata(path).is_ok_and(|one| one.is_file())
}

/// `os.access(path, mode)`.
pub(crate) fn access(path: &str, mode: libc::c_int) -> bool {
    let Ok(path) = CString::new(Path::new(path).as_os_str().as_bytes()) else {
        return false;
    };
    // SAFETY: a valid NUL-terminated string, read only.
    unsafe { libc::access(path.as_ptr(), mode) == 0 }
}

/// `shutil.which(name)`: the first `dir/name` on `PATH` that exists, is executable and is
/// not a directory, as joined (not made absolute). `PATH` unset is the system's default
/// search path; `PATH` empty finds nothing; an empty entry is the working directory.
pub fn which(name: &str) -> Option<String> {
    let (directory, file) = match name.rfind('/') {
        Some(at) => (Some(dirname(name).to_owned()), &name[at + 1..]),
        None => (None, name),
    };
    let directories: Vec<String> = match directory.filter(|one| !one.is_empty()) {
        Some(one) => vec![one],
        None => {
            let path = env_string("PATH").unwrap_or_else(default_path);
            if path.is_empty() {
                return None;
            }
            path.split(':').map(str::to_owned).collect()
        }
    };
    let mut seen = std::collections::HashSet::new();
    for directory in directories {
        if !seen.insert(directory.clone()) {
            continue;
        }
        let candidate = join(&directory, file);
        // `shutil._access_check`: exists, executable, and not a directory.
        let usable = fs::metadata(&candidate).is_ok_and(|one| !one.is_dir())
            && access(&candidate, libc::F_OK | libc::X_OK);
        if usable {
            return Some(candidate);
        }
    }
    None
}

/// `os.confstr("CS_PATH")`, or `os.defpath` where the system has none: the system's standard
/// search path.
pub fn default_path() -> String {
    // SAFETY: a null buffer of length 0 asks only for the length, NUL included.
    let length = unsafe { libc::confstr(libc::_CS_PATH, std::ptr::null_mut(), 0) };
    if length == 0 {
        return "/bin:/usr/bin".to_owned();
    }
    let mut buffer = vec![0u8; length];
    // SAFETY: the buffer is as long as said; confstr writes at most that, NUL included.
    let length = unsafe { libc::confstr(libc::_CS_PATH, buffer.as_mut_ptr().cast(), buffer.len()) };
    if length == 0 || length > buffer.len() {
        return "/bin:/usr/bin".to_owned();
    }
    buffer.truncate(length - 1);
    String::from_utf8(buffer).unwrap_or_else(|_| "/bin:/usr/bin".to_owned())
}

/// The absolute entries of a `PATH`, in their order; the system's standard search path where
/// there is none, rather than nothing, which a program may take for a default of its own that
/// holds the working directory. What every mode keeps of its own `PATH` as it starts, and of
/// the environment a helper is handed for its program ([`crate::fence::seat::handed`]), so that
/// no program looks another up by name through an empty or relative entry.
pub fn kept_absolute(path: &OsStr) -> OsString {
    let kept: Vec<_> = std::env::split_paths(path)
        .filter(|one| one.is_absolute())
        .collect();
    match std::env::join_paths(kept) {
        Ok(kept) if !kept.is_empty() => kept,
        _ => default_path().into(),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Expected values printed by `posixpath` itself (Python 3.14).
    #[test]
    fn os_path_answers_as_python_does() {
        for (path, normal) in [
            ("", "."),
            ("/", "/"),
            ("//", "//"),
            ("///a//b/", "/a/b"),
            ("a/../..", ".."),
            ("/../a", "/a"),
            ("//a/./b/../c", "//a/c"),
            ("a/b/..", "a"),
            ("../../x", "../../x"),
            ("/a/b/../../..", "/"),
        ] {
            assert_eq!(normpath(path), normal, "{path:?}");
        }
        for (path, dir, base) in [
            ("/a/b", "/a", "b"),
            ("/a/b/", "/a/b", ""),
            ("a", "", "a"),
            ("/", "/", ""),
            ("//x", "//", "x"),
            ("a/", "a", ""),
            ("///", "///", ""),
        ] {
            assert_eq!(dirname(path), dir, "{path:?}");
            assert_eq!(basename(path), base, "{path:?}");
        }
    }

    /// As `os.path.realpath` answered over the same tree.
    #[test]
    fn realpath_follows_links_and_keeps_what_is_not_there() {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let root = root.to_str().unwrap();
        fs::create_dir(format!("{root}/real")).unwrap();
        std::os::unix::fs::symlink("real", format!("{root}/link")).unwrap();
        std::os::unix::fs::symlink("loop", format!("{root}/loop")).unwrap();
        assert_eq!(
            realpath(&format!("{root}/link/x/../y")),
            format!("{root}/real/y")
        );
        assert_eq!(realpath(&format!("{root}/link/..")), root);
        assert_eq!(
            realpath(&format!("{root}/loop/a")),
            format!("{root}/loop/a")
        );
    }

    /// A `PATH` keeps its absolute entries, in their order, and loses its empty and relative
    /// ones; one left with none is the system's standard search path, never an empty one.
    #[test]
    fn a_path_keeps_only_its_absolute_entries_in_their_order() {
        let kept = kept_absolute(OsStr::new(":/usr/bin:bin:./x::/opt/a b:../y:/bin:"));
        assert_eq!(kept, OsString::from("/usr/bin:/opt/a b:/bin"));
        assert_eq!(kept_absolute(OsStr::new("/usr/bin:/bin")), "/usr/bin:/bin");
        for none in ["", ".:bin:"] {
            let standard = kept_absolute(OsStr::new(none));
            let entries: Vec<_> = std::env::split_paths(&standard).collect();
            assert!(
                !entries.is_empty() && entries.iter().all(|one| one.is_absolute()),
                "{none:?} became {standard:?}"
            );
        }
    }
}
