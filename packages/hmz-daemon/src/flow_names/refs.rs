//! What names a flow, read: an entry point, a name, a path, or a flow of a repository.

use std::sync::LazyLock;

use regex::Regex;

use super::naming::{is_key, is_path, plain, shown, split, stripped};
use crate::catalog::host;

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
        // In a path a `#` is a letter like any other.
        if said.starts_with("git+") || said.contains('#') && !is_path(said) {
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

/// Why a repository is not to be fetched, where nothing would protect it on its way here.
pub fn unprotected(written: &str) -> Option<String> {
    let url = Url::read(stripped(written).strip_prefix("git+")?).ok()?;
    let why = host::protects(&url.scheme).err()?;
    Some(format!("{}: {why}", shown(written)))
}

/// Reads `git+<url>[@<rev>][#<dir>][:<key>]`.
fn repository(said: &str) -> Result<Ref, String> {
    if let Some(why) = unprotected(said) {
        return Err(why);
    }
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
        host::checked(host, &said)?;
        let path = rest.split(['?', '#']).next().unwrap_or("");
        Ok(Self {
            scheme,
            host: host.to_owned(),
            path: path.to_owned(),
        })
    }

    /// Whether git fetches what is there.
    fn is_fetched(&self) -> bool {
        let taken = ["https", "ssh", "file"].contains(&self.scheme.as_str());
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
