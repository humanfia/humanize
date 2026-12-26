//! What names a flow, read: an entry point, a name, a path, or a flow of a repository.

use std::path::Path;
use std::sync::LazyLock;

use regex::Regex;
use unicode_normalization::UnicodeNormalization;

use super::naming::{is_key, is_path, plain, shown, split, stripped};
use super::shelves::{ARCHIVES, is_archive};

/// A ref, read.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Ref {
    /// The repository, as git fetches it, or None for a flow of this machine.
    pub url: Option<String>,
    /// What is after its `@`, or None for the repository's default branch.
    pub rev: Option<String>,
    /// The flow: its name, its path, or "" for the one asking. Of a repository, the directory
    /// it is in, "" for the root.
    pub place: String,
    /// The entry point, or "" where none is named.
    pub key: String,
}

impl Ref {
    /// Reads one, or says why it is none, without what is signed into a URL of it.
    pub fn read(written: &str) -> Result<Self, String> {
        let said = stripped(written);
        if said.is_empty() {
            return Err(format!("{} is not a flow ref", shown(written)));
        }
        if said.contains('#') || said.starts_with("git+") {
            return repository(said);
        }
        if let Some(key) = said.strip_prefix(':') {
            if !is_key(key) {
                let (written, key) = (shown(written), shown(key));
                return Err(format!("{written}: {key} is not an entry point's key"));
            }
            return Ok(Self {
                key: key.to_owned(),
                ..Self::default()
            });
        }
        let (place, key) = match said.rsplit_once(':') {
            Some((_, key)) if key.contains('/') => (said, ""),
            None => (said, ""),
            Some((place, key)) if !place.is_empty() && is_key(key) => (place, key),
            Some(_) => return Err(format!("{} is not <flow>:<key>", shown(written))),
        };
        if !is_path(place) {
            split(place).map_err(|why| format!("{why}; a path starts with ./, / or ~"))?;
        }
        Ok(Self {
            place: place.to_owned(),
            key: key.to_owned(),
            ..Self::default()
        })
    }
}

/// Reads `git+<url>[@<rev>][#<dir>][:<key>]`.
fn repository(said: &str) -> Result<Ref, String> {
    let whole = shown(said);
    let (url, fragment) = match said.split_once('#') {
        Some((url, fragment)) => (url, Some(fragment)),
        None => (said, None),
    };
    let Some(url) = url.strip_prefix("git+") else {
        return Err(format!(
            "{whole}: a ref naming a repository is git+<url>[@<rev>][#<subdir>][:<key>]"
        ));
    };
    let (url, place, key) = match fragment {
        Some(fragment) => match fragment.split_once(':') {
            Some((place, key)) => (url, place, Some(key)),
            None => (url, fragment, None),
        },
        // Told from a port by what follows it: a name, where a port is followed by a path.
        None => match url.rsplit_once(':') {
            Some((head, key))
                if is_key(key)
                    && head
                        .split_once("://")
                        .is_some_and(|(_, rest)| rest.contains('/')) =>
            {
                (head, "", Some(key))
            }
            _ => (url, "", None),
        },
    };
    let read = Url::read(url)?;
    if !read.is_fetched() {
        let url = shown(url);
        return Err(format!("{whole}: {url} is not a URL git can fetch"));
    }
    let (path, rev) = parted(&read.path);
    if path.trim_matches('/').is_empty() {
        return Err(format!("{whole}: {} names no repository", shown(url)));
    }
    let place = place.trim_matches('/');
    let named = |one: &str| is_key(one) && !one.starts_with('.');
    if !place.is_empty() && !place.split('/').all(named) || key.is_some_and(|one| !is_key(one)) {
        let fragment = plain(fragment.unwrap_or(""));
        return Err(format!("{whole}: #{fragment} is not <subdir>[:<key>]"));
    }
    Ok(Ref {
        url: Some(read.at(path)),
        rev: Some(rev.to_owned()).filter(|one| !one.is_empty()),
        place: place.to_owned(),
        key: key.unwrap_or("").to_owned(),
    })
}

/// Refuses what no `url` of an `hmz.toml` may be: anything but a repository, an archive on the web
/// and, for a ref, a path on this machine.
pub fn sourced(written: &str, is_ref: bool) -> Result<(), String> {
    let said = stripped(written);
    if said.is_empty() {
        return Err("a url is empty".to_owned());
    }
    let whole = shown(said);
    if let Some(rest) = said.strip_prefix("git+") {
        let (url, directory) = rest.split_once('#').unwrap_or((rest, ""));
        let read = Url::read(url)?;
        if !read.is_fetched() {
            let url = shown(url);
            return Err(format!("{whole}: {url} is not a URL git can fetch"));
        }
        let (path, rev) = parted(&read.path);
        if path.trim_matches('/').is_empty() {
            return Err(format!("{whole} names no repository"));
        }
        if rev.is_empty() && path.len() < read.path.len() {
            return Err(format!("{whole} has an @ with no ref after it"));
        }
        let directory = directory.trim_matches('/');
        if directory.contains('\\') {
            let directory = shown(directory);
            return Err(format!("{whole}: {directory} is written with /, not \\"));
        }
        if directory.split('/').any(|one| one == "..") {
            let directory = shown(directory);
            return Err(format!(
                "{whole}: {directory} is not a directory inside the root"
            ));
        }
        return Ok(());
    }
    let read = Url::read(said)?;
    if read.scheme == "https" {
        if read.host.is_empty() {
            return Err(format!("{whole} names no host"));
        }
        if read.has_fragment {
            return Err(format!("{whole}: an archive's URL has no #"));
        }
        if !is_archive(Path::new(&unquoted(&read.path))) {
            let kinds = ARCHIVES.join(", ");
            return Err(format!("{whole} is not an archive: {kinds}"));
        }
        return Ok(());
    }
    if is_ref && !said.contains("://") {
        return Ok(());
    }
    let whole = shown(written);
    let or_path = if is_ref { ", or a path" } else { "" };
    Err(format!(
        "{whole} is not git+<url>[@<ref>][#<dir>], an https:// archive{or_path}"
    ))
}

/// A path of a URL with each `%XX` of it as the byte it stands for.
fn unquoted(path: &str) -> String {
    let mut bytes = Vec::with_capacity(path.len());
    let mut rest = path.as_bytes();
    while let [one, after @ ..] = rest {
        let digits = after.get(..2).filter(|_| *one == b'%');
        let digits = digits.and_then(|two| hex::decode(two).ok());
        bytes.push(digits.as_ref().map_or(*one, |byte| byte[0]));
        rest = if digits.is_some() { &after[2..] } else { after };
    }
    String::from_utf8_lossy(&bytes).into_owned()
}

/// A repository's path and the rev after the first `@` of it that does not start a part, as the
/// one of `@scope` does.
fn parted(path: &str) -> (&str, &str) {
    let mut before = None;
    for (at, one) in path.char_indices() {
        if one == '@' && before != Some('/') {
            return (&path[..at], &path[at + 1..]);
        }
        before = Some(one);
    }
    (path, "")
}

/// A URL as far as a repository's is read, the way Python's `urlsplit` reads one.
struct Url {
    scheme: String,
    host: String,
    path: String,
    has_fragment: bool,
}

impl Url {
    fn read(said: &str) -> Result<Self, String> {
        static SCHEME: LazyLock<Regex> =
            LazyLock::new(|| Regex::new("^[A-Za-z][A-Za-z0-9+.-]*:").expect("a pattern"));
        let said = said.trim_start_matches(|one| one <= ' ');
        let said: String = said
            .chars()
            .filter(|one| !matches!(one, '\t' | '\r' | '\n'))
            .collect();
        let (scheme, rest) = match SCHEME.find(&said) {
            Some(found) => (
                said[..found.end() - 1].to_ascii_lowercase(),
                &said[found.end()..],
            ),
            None => (String::new(), said.as_str()),
        };
        let (host, rest) = match rest.strip_prefix("//") {
            Some(rest) => rest.split_at(rest.find(['/', '?', '#']).unwrap_or(rest.len())),
            None => ("", rest),
        };
        bracketed(host)?;
        folded(host).map_err(|()| {
            // Up to its path, as a key that was not escaped may hold what ends a host.
            let signed = said.split_once("//").map_or("", |(_, rest)| rest);
            let signed = plain(&format!("//{}", signed.split('/').next().unwrap_or("")));
            let host = signed[2..].split(['?', '#']).next().unwrap_or("");
            format!("netloc '{host}' contains invalid characters under NFKC normalization")
        })?;
        let path = rest.split(['?', '#']).next().unwrap_or("");
        let fragment = said.split_once('#').map_or("", |(_, fragment)| fragment);
        Ok(Self {
            has_fragment: !fragment.is_empty(),
            scheme,
            host: host.to_owned(),
            path: path.to_owned(),
        })
    }

    /// Whether git fetches what is there.
    fn is_fetched(&self) -> bool {
        let taken = ["https", "http", "ssh", "file", "git"].contains(&self.scheme.as_str());
        taken && (!self.host.is_empty() || self.scheme == "file")
    }

    /// It, with another path and nothing after that. Its path begins with the `/` that ended its
    /// host, where it has one.
    fn at(&self, path: &str) -> String {
        let slashes = if self.host.is_empty() && !path.starts_with('/') {
            ""
        } else {
            "//"
        };
        format!("{}:{slashes}{}{path}", self.scheme, self.host)
    }
}

/// Refuses a host whose brackets hold no IPv6 address.
fn bracketed(host: &str) -> Result<(), String> {
    const INVALID: &str = "Invalid IPv6 URL";
    if !host.contains(['[', ']']) {
        return Ok(());
    }
    if !(host.contains('[') && host.contains(']')) {
        return Err(INVALID.to_owned());
    }
    let address = host.rsplit_once('@').map_or(host, |(_, address)| address);
    let inside = match address.split_once('[') {
        Some((before, _)) if !before.is_empty() => return Err(INVALID.to_owned()),
        Some((_, rest)) => match rest.split_once(']') {
            Some((_, port)) if !port.is_empty() && !port.starts_with(':') => {
                return Err(INVALID.to_owned());
            }
            Some((inside, _)) => inside,
            None => rest,
        },
        None => address.split(':').next().unwrap_or(""),
    };
    if let Some(future) = inside.strip_prefix('v') {
        let read = future.split_once('.');
        let is_hex = |one: &str| !one.is_empty() && one.bytes().all(|one| one.is_ascii_hexdigit());
        return match read {
            Some((version, rest)) if is_hex(version) && !rest.is_empty() => Ok(()),
            _ => Err("IPvFuture address is invalid".to_owned()),
        };
    }
    // Python takes a scope after a `%`, which its address has as well.
    let (address, scope) = match inside.split_once('%') {
        Some((address, scope)) => (address, Some(scope)),
        None => (inside, None),
    };
    if scope.is_none() && address.parse::<std::net::Ipv4Addr>().is_ok() {
        return Err("An IPv4 address cannot be in brackets".to_owned());
    }
    let scoped = scope.is_none_or(|one| !one.is_empty() && !one.contains('%'));
    if scoped && address.parse::<std::net::Ipv6Addr>().is_ok() {
        return Ok(());
    }
    Err(format!(
        "{} does not appear to be an IPv4 or IPv6 address",
        shown(inside)
    ))
}

/// Refuses a host that comes to hold a delimiter once its look-alikes are folded.
fn folded(host: &str) -> Result<(), ()> {
    if host.is_ascii() {
        return Ok(());
    }
    let bare: String = host
        .chars()
        .filter(|one| !matches!(one, '@' | ':' | '#' | '?'))
        .collect();
    let folded: String = bare.nfkc().collect();
    if folded != bare && folded.contains(['/', '?', '#', '@', ':']) {
        return Err(());
    }
    Ok(())
}
