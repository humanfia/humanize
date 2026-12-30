//! Where a flow, a flowverse or a driver is: a git repository, an archive, or a path.

use std::ffi::OsStr;
use std::os::unix::ffi::{OsStrExt, OsStringExt};
use std::path::{Component, Path, PathBuf};
use std::sync::LazyLock;

use percent_encoding::{AsciiSet, NON_ALPHANUMERIC, percent_decode_str, percent_encode};
use regex::Regex;

use super::digest::blake2b;
use super::host;
use super::names::{check_name, is_cut, parted, plain, quoted};
use crate::api::workspace::resolved;

/// What was written, quoted, without what is signed into a URL of it.
fn shown(said: &str) -> String {
    plain(&quoted(said))
}

/// The files a package may come as, by the end of their names.
pub const ARCHIVES: [&str; 5] = [".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz"];

/// The schemes git fetches over. Nothing is fetched over two of them ([`host::protects`]), which a
/// package may say it is published by.
const GIT: [&str; 5] = ["https", "http", "ssh", "git", "file"];

/// Where something is, as a `url` said it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Source {
    Git(Repository),
    /// The `https://` URL of an archive.
    Archive(String),
    /// A path on this machine, as it was written.
    Path(String),
}

/// A directory of a repository, at a ref of it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Repository {
    /// As git fetches it.
    pub url: String,
    /// The branch, tag or commit, or None for the default branch.
    pub at: Option<String>,
    /// The directory of the repository, "" for its root.
    pub within: String,
}

impl Source {
    /// Reads a `url` of an `hmz.toml`, which is no path.
    pub fn published(said: &str) -> Result<Self, String> {
        Self::read(said, false)
    }

    /// Reads a `url` something is fetched from, which may be a path of this machine as well.
    pub fn reached(said: &str) -> Result<Self, String> {
        let source = Self::read(said, true)?;
        if let Self::Git(one) = &source {
            host::protects(&Split::of(&one.url).scheme)
                .map_err(|why| format!("{}: {why}", shown(said.trim())))?;
        }
        Ok(source)
    }

    fn read(said: &str, local: bool) -> Result<Self, String> {
        let url = said.trim();
        if url.is_empty() {
            return Err("a url is empty".to_owned());
        }
        if url.starts_with("git+") {
            return repository(url).map(Self::Git);
        }
        let split = Split::of(url);
        host::checked(&split.netloc, url)?;
        if split.scheme == "https" {
            return archive(url, &split).map(|()| Self::Archive(url.to_owned()));
        }
        if local && !url.contains("://") {
            return Ok(Self::Path(url.to_owned()));
        }
        let or = if local { ", or a path" } else { "" };
        Err(format!(
            "{} is not git+<url>[@<ref>][#<dir>], an https:// archive{or}",
            shown(said)
        ))
    }

    /// `git`, `archive` or `path`.
    pub fn kind(&self) -> &'static str {
        match self {
            Self::Git(_) => "git",
            Self::Archive(_) => "archive",
            Self::Path(_) => "path",
        }
    }

    /// The name what is there goes by where nothing says another: the last of its URL.
    pub fn tail(&self) -> String {
        let last = |said: &str| {
            let name = said.trim_end_matches('/').rsplit('/').next();
            name.unwrap_or("").to_owned()
        };
        match self {
            Self::Git(one) => {
                let name = last(if one.within.is_empty() {
                    &one.url
                } else {
                    &one.within
                });
                name.strip_suffix(".git").unwrap_or(&name).to_owned()
            }
            Self::Archive(url) | Self::Path(url) => stem(&last(url)).to_owned(),
        }
    }
}

/// Where a path source is, a relative one taken from `base`, with no `.` nor `/` that says nothing.
pub fn located(written: &str, base: &Path) -> PathBuf {
    base.join(expanded(written)).components().collect()
}

/// A path with a leading `~` as the home directory it stands for.
pub fn expanded(written: &str) -> PathBuf {
    match (written.strip_prefix('~'), crate::places::home()) {
        (Some(rest), Some(home)) if rest.is_empty() || rest.starts_with('/') => {
            home.join(rest.trim_start_matches('/'))
        }
        _ => PathBuf::from(written),
    }
}

/// A file's name without what says it is an archive.
pub fn stem(name: &str) -> &str {
    let lower = name.to_ascii_lowercase();
    let mut ends: Vec<&&str> = ARCHIVES
        .iter()
        .filter(|end| lower.ends_with(**end))
        .collect();
    ends.sort_by_key(|end| std::cmp::Reverse(end.len()));
    ends.first()
        .map_or(name, |end| &name[..name.len() - end.len()])
}

/// Whether a file is named as an archive is.
pub fn archived(name: &str) -> bool {
    let lower = name.to_ascii_lowercase();
    ARCHIVES.iter().any(|end| lower.ends_with(end))
}

fn archive(said: &str, split: &Split) -> Result<(), String> {
    let shown = shown(said);
    if split.netloc.is_empty() {
        return Err(format!("{shown} names no host"));
    }
    if !split.fragment.is_empty() {
        return Err(format!("{shown}: an archive's URL has no #"));
    }
    if !archived(&downloaded(said)) {
        return Err(format!(
            "{shown} is not an archive: {}",
            ARCHIVES.join(", ")
        ));
    }
    Ok(())
}

/// The name an archive downloaded from a URL is kept under, which says its kind.
pub fn downloaded(url: &str) -> String {
    let path = Split::of(url).path;
    let path = percent_decode_str(&path).decode_utf8_lossy().into_owned();
    let path = path.trim_end_matches('/');
    path.rsplit('/').next().unwrap_or("").to_owned()
}

/// Reads `git+<scheme>://<repository>[@<ref>][#<directory>]`.
fn repository(said: &str) -> Result<Repository, String> {
    let shown = shown(said);
    let whole = said.strip_prefix("git+").unwrap_or(said);
    let (url, fragment) = parted(whole);
    let mut split = Split::of(url);
    host::checked(&split.netloc, url)?;
    let named = !split.netloc.is_empty() || split.scheme == "file";
    if !GIT.contains(&split.scheme.as_str()) || !named || is_cut(url) {
        let url = self::shown(url);
        return Err(format!("{shown}: {url} is not a URL git can fetch"));
    }
    // The first `@` that does not start a part of the path ends the repository: a ref after it
    // may hold a `/`, and a part such as `@scope` is the path's.
    let path = split.path.clone();
    let found = path
        .char_indices()
        .find(|(at, one)| *one == '@' && !path[..*at].ends_with('/'));
    let (path, at) = match found {
        Some((at, _)) => (&path[..at], Some(&path[at + 1..])),
        None => (path.as_str(), None),
    };
    if path.trim_matches('/').is_empty() {
        return Err(format!("{shown} names no repository"));
    }
    if at == Some("") {
        return Err(format!("{shown} has an @ with no ref after it"));
    }
    if at.is_some_and(|at| at.starts_with('-')) {
        return Err(format!("{shown} has an @ with an option of git after it"));
    }
    let within = inside(fragment.unwrap_or("").trim_matches('/'), said)?;
    split.path = path.to_owned();
    Ok(Repository {
        at: at.map(str::to_owned),
        url: split.whole(),
        within: if within == "." { String::new() } else { within },
    })
}

/// A relative directory made plain, once it is known not to lead out of where it starts.
pub fn inside(said: &str, whole: &str) -> Result<String, String> {
    let (shown, within) = (shown(whole), shown(said));
    if said.contains('\\') {
        return Err(format!("{shown}: {within} is written with /, not \\"));
    }
    if said.starts_with('/') || said.split('/').any(|part| part == "..") {
        return Err(format!(
            "{shown}: {within} is not a directory inside the root"
        ));
    }
    let parts: Vec<&str> = said
        .split('/')
        .filter(|part| !part.is_empty() && *part != ".")
        .collect();
    Ok(if parts.is_empty() {
        ".".to_owned()
    } else {
        parts.join("/")
    })
}

/// What a source is told apart by: the same for two spellings of one repository, ref and
/// directory, and for a path by where its links lead. "" for a path that is not whole.
pub fn key(url: &str) -> Result<String, String> {
    if !url.contains("://") {
        let at = expanded(url);
        return Ok(if at.is_absolute() {
            resolved(&at)
        } else {
            String::new()
        });
    }
    let unsigned = |netloc: &str| {
        let host = netloc.rsplit('@').next();
        host.unwrap_or("").to_lowercase()
    };
    if !url.starts_with("git+") {
        let mut split = Split::of(url);
        split.netloc = unsigned(&split.netloc);
        return Ok(split.whole());
    }
    let one = repository(url.trim())?;
    let mut split = Split::of(&one.url);
    split.netloc = unsigned(&split.netloc);
    let mut path = split.path.trim_end_matches('/').to_owned();
    if split.scheme == "file" {
        let bytes: Vec<u8> = percent_decode_str(&path).collect();
        let at = PathBuf::from(std::ffi::OsString::from_vec(bytes));
        path = escaped(Path::new(&resolved(&at)));
    } else if split.host() == "github.com"
        && let Some(short) = path.strip_suffix(".git")
    {
        path = short.to_owned();
    }
    if let Some(at) = &one.at {
        path.push('@');
        path.push_str(at);
    }
    split.path = path;
    split.fragment = one.within;
    Ok(format!("git+{}", split.whole()))
}

/// Where the clone or the archive of a source is kept, of the directory flowverses are kept in.
pub fn kept_at(name: &str, url: &str) -> Result<PathBuf, String> {
    check_name(name)?;
    let digest = blake2b(key(url)?.as_bytes(), 16);
    let at = Path::new(name);
    Ok(if url.starts_with("git+") {
        at.join("clones").join(digest)
    } else {
        at.join("downloads").join(digest).join(downloaded(url))
    })
}

/// Whether `at`, its links followed, is `root` or under it.
pub fn is_within(at: &Path, root: &Path) -> bool {
    match (at.canonicalize(), root.canonicalize()) {
        (Ok(at), Ok(root)) => at.starts_with(root),
        _ => false,
    }
}

/// A path relative to another it is under, with `/` between its parts, `.` for the same.
pub fn relative(at: &Path, root: &Path) -> String {
    let within = at.strip_prefix(root).unwrap_or(at);
    let parts: Vec<&str> = within
        .components()
        .filter(|part| *part != Component::CurDir)
        .map(|part| part.as_os_str().to_str().unwrap_or("\u{fffd}"))
        .collect();
    if parts.is_empty() {
        ".".to_owned()
    } else {
        parts.join("/")
    }
}

/// The last part of a path, as text.
pub fn name_of(at: &Path) -> String {
    at.file_name()
        .unwrap_or(OsStr::new(""))
        .to_string_lossy()
        .into_owned()
}

/// Refuses a repository of skills, or one to back up to, that is named by any scheme but those a flow
/// may be fetched by.
/// `<user>@<host>:<path>` is of ssh, and a path is one of this machine.
pub fn protects_skills(url: &str) -> Result<(), String> {
    let is_named = |one: char| one.is_ascii_alphanumeric() || "+-.".contains(one);
    let (scheme, rest) = url.split_at(url.find(|one| !is_named(one)).unwrap_or(url.len()));
    // What is before `::` is a program git hands the rest to, which may be of any scheme.
    let refused = match rest {
        _ if rest.starts_with("::") => format!("{scheme}::"),
        _ if rest.starts_with("://") => match scheme.to_ascii_lowercase() {
            scheme if ["https", "ssh", "file"].contains(&scheme.as_str()) => return Ok(()),
            scheme => scheme,
        },
        _ => return Ok(()),
    };
    let url = shown(url);
    Err(format!(
        "{url}: {refused} is refused, as nothing protects it on the way: https, ssh or file"
    ))
}

/// The host a repository is asked of, as git reads its URL, in small letters: "" for a path, and
/// where another reading of the URL could come to another host.
pub fn host_of(url: &str) -> String {
    let split = Split::of(url);
    let said = match url.split_once(':') {
        _ if split.path.starts_with('/') && !split.netloc.is_empty() => split.netloc.as_str(),
        // `<user>@<host>:<path>`: a path whose first `:` is after a `/` is one of this machine.
        Some((said, _)) if !url.contains("://") && !said.contains('/') => said,
        _ => "",
    };
    let host = said.rsplit_once('@').map_or(said, |(_, host)| host);
    host.split(':').next().unwrap_or("").to_ascii_lowercase()
}

/// A path as a `file://` URL writes it.
fn escaped(at: &Path) -> String {
    const KEPT: &AsciiSet = &NON_ALPHANUMERIC
        .remove(b'/')
        .remove(b'_')
        .remove(b'.')
        .remove(b'-')
        .remove(b'~');
    percent_encode(at.as_os_str().as_bytes(), KEPT).to_string()
}

/// A URL in its parts, read leniently: what is there is never changed but for the scheme's case.
#[derive(Debug, Clone, Default)]
struct Split {
    scheme: String,
    netloc: String,
    path: String,
    query: String,
    fragment: String,
}

impl Split {
    fn of(url: &str) -> Self {
        static SCHEME: LazyLock<Regex> =
            LazyLock::new(|| Regex::new(r"\A([A-Za-z][A-Za-z0-9+.-]*):").expect("a pattern"));
        let mut one = Self::default();
        let mut rest = url;
        if let Some(found) = SCHEME.captures(rest) {
            one.scheme = found[1].to_lowercase();
            rest = &rest[found[0].len()..];
        }
        if let Some(after) = rest.strip_prefix("//") {
            let end = after.find(['/', '?', '#']).unwrap_or(after.len());
            one.netloc = after[..end].to_owned();
            rest = &after[end..];
        }
        let (rest, fragment) = rest.split_once('#').unwrap_or((rest, ""));
        let (path, query) = rest.split_once('?').unwrap_or((rest, ""));
        one.path = path.to_owned();
        one.query = query.to_owned();
        one.fragment = fragment.to_owned();
        one
    }

    fn host(&self) -> String {
        let host = self.netloc.rsplit('@').next().unwrap_or("");
        host.split(':').next().unwrap_or("").to_lowercase()
    }

    fn whole(&self) -> String {
        let mut said = String::new();
        if !self.scheme.is_empty() {
            said.push_str(&self.scheme);
            said.push(':');
        }
        if !self.netloc.is_empty() || !self.scheme.is_empty() {
            said.push_str("//");
            said.push_str(&self.netloc);
            if !self.path.is_empty() && !self.path.starts_with('/') {
                said.push('/');
            }
        }
        said.push_str(&self.path);
        for (mark, part) in [('?', &self.query), ('#', &self.fragment)] {
            if !part.is_empty() {
                said.push(mark);
                said.push_str(part);
            }
        }
        said
    }
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;
    use serde_json::{Value, json};

    use super::*;

    /// What was answered of a URL, but for what was signed into it, which is said to nobody now.
    fn struck(url: &str, said: &Value) -> Value {
        let mut said = said.clone();
        if let Some(why) = said["error"].as_str() {
            let whole = url.trim();
            let fetched = whole.strip_prefix("git+").unwrap_or(whole);
            let fetched = fetched.split('#').next().unwrap_or("");
            let pieces = [url, whole, fetched].into_iter();
            let why = pieces.fold(why.to_owned(), |why, one| {
                why.replace(&quoted(one), &shown(one))
            });
            said["error"] = json!(why);
        }
        said
    }

    #[test]
    fn urls_read_as_they_did() {
        let all: Vec<Value> =
            serde_json::from_str(include_str!("../../tests/tables/sources.json")).unwrap();
        for case in &all {
            let url = case["url"].as_str().unwrap();
            for (name, read) in [
                ("published", Source::published(url)),
                ("reached", Source::reached(url)),
            ] {
                let said = match &read {
                    Err(why) => json!({"error": why}),
                    Ok(one) => {
                        let (url, at, within) = match one {
                            Source::Git(one) => (&one.url, one.at.clone(), one.within.as_str()),
                            Source::Archive(url) | Source::Path(url) => (url, None, ""),
                        };
                        json!({
                            "kind": one.kind(), "url": url, "at": at, "within": within,
                            "tail": one.tail(),
                        })
                    }
                };
                assert_eq!(said, struck(url, &case[name]), "{name} of {url}");
            }
            if let Some(was) = case.get("key") {
                assert_eq!(json!(key(url.trim()).unwrap()), *was, "{url}");
                let at = kept_at("x", url.trim()).unwrap();
                assert_eq!(json!(at), case["kept"], "{url}");
            }
        }
        assert!(all.len() > 150);
    }

    #[test]
    fn an_option_of_git_is_no_ref() {
        Source::reached("git+https://h/r@-f").unwrap_err();
    }

    /// What signs in is not shown of a repository written wrong, whatever in it nobody escaped.
    #[test]
    fn what_signs_in_is_not_shown_of_a_repository_written_wrong() {
        for url in [
            "git+ftp://me:TOKEN@h.test/r",
            "git+https://me:TOKEN@h.test/",
            "git+https://me:TOKEN@h.test/r@",
            "git+https://me:TOKEN@h.test/r#../out",
            "git+https://me:TOKEN@h.test/r#a\\b",
            "git+https://me:TOKEN#x@h.test/r",
            "git+ftp://me:TOKEN#x@h.test/r",
            "git+https://me:TOKEN?x@h.test/r",
            "git+https://me:TOKEN/x@h.test/r",
            "git+https://me:x/TOKEN@h.test/r",
            "git+https://me:TOKEN/\u{2100}@h.test/r",
            "git+https://me:TOKEN\u{2100}/x@h.test/r",
        ] {
            let why = Source::published(url).unwrap_err();
            assert!(
                why.contains("***@h.test") && !why.contains("TOKEN"),
                "{why}"
            );
        }
    }

    /// REQ-DAEMON-047: nothing is fetched over a connection that protects nothing, though a package
    /// may say it is published there.
    #[test]
    fn what_nothing_protects_is_not_reached() {
        for (scheme, read) in [("http", "http"), ("GIT", "git")] {
            let url = format!(" git+{scheme}://u:p@h.test/r@v1#x ");
            assert_eq!(
                Source::reached(&url).unwrap_err(),
                format!(
                    "'git+{scheme}://***@h.test/r@v1#x': git+{read} is refused, as nothing \
                     protects it on the way: git+https, git+ssh or git+file"
                )
            );
            assert_eq!(Source::published(&url).unwrap().tail(), "x");
        }
    }

    #[test]
    fn a_path_is_told_apart_by_where_it_leads() {
        let root = tempfile::tempdir().unwrap();
        let real = root.path().canonicalize().unwrap().join("real one");
        std::fs::create_dir(&real).unwrap();
        let link = root.path().join("link");
        std::os::unix::fs::symlink(&real, &link).unwrap();
        let of = |said: &str| key(said).unwrap();
        assert_eq!(of(link.to_str().unwrap()), real.to_str().unwrap());
        assert_eq!(of("./real"), "");
        assert_eq!(
            of(&format!("git+file://{}", link.display())),
            of(&format!("git+file://{}/", real.display()).replace(' ', "%20"))
        );
    }

    proptest! {
        /// A directory of a source never leads out of its root.
        #[test]
        fn a_directory_inside_stays_inside(said in "[a.\\\\/ -]{0,12}") {
            if let Ok(within) = inside(&said, &said) {
                prop_assert!(!within.starts_with('/'));
                prop_assert!(within.split('/').all(|part| part != ".." && !part.is_empty()));
            }
        }
    }
}
