//! Flow references as hmz-run(1) GRAMMAR writes them: `:entry`, a path, or an id with its
//! address. The flow library reads them with a parser of its own; both are held to one table of
//! examples, `tests/tables/flow_refs.json`.

use std::fmt;
use std::str::FromStr;

use unicode_general_category::{GeneralCategory, get_general_category};

#[cfg(test)]
mod tests;

/// The one host whose first two segments are the repository.
pub const GITHUB: &str = "github.com";

/// The forms, for a refusal to name.
pub const FORMS: &str = "write a path (`./DIR`, `../DIR`, `/DIR`, `~/DIR`), an id \
    (`github.com/OWNER/REPO[/DIR][@VERSION]`, `HOST/REPO[//DIR][@VERSION]`), \
    either with `:ENTRY` after it, or `:ENTRY` alone";

/// The address of a flow: where its repository is, the directory in it, and its version.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub struct FlowId {
    /// The host, with `:port` where one was given.
    pub host: String,
    /// The repository's path on that host: two segments on `github.com`.
    pub repository: String,
    /// The directory of the flow in the repository, None for its root.
    pub directory: Option<String>,
    /// A commit, tag or branch, None for the default branch.
    pub version: Option<String>,
}

/// A flow reference, read.
#[derive(Debug, Clone, PartialEq, Eq, Hash)]
pub enum FlowRef {
    /// `:entry`: another entry of the calling package.
    Own { entry: String },
    /// A path, as written, and the entry after its last `:`.
    Path { path: String, entry: Option<String> },
    /// An id, and the entry after the `:` that ends it.
    Id { id: FlowId, entry: Option<String> },
}

impl FlowRef {
    /// The entry named, None where none was.
    pub fn entry(&self) -> Option<&str> {
        match self {
            Self::Own { entry } => Some(entry),
            Self::Path { entry, .. } | Self::Id { entry, .. } => entry.as_deref(),
        }
    }
}

/// A text that is no flow reference, and why.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Refused(pub String);

impl fmt::Display for Refused {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(&self.0)
    }
}

impl std::error::Error for Refused {}

impl fmt::Display for FlowId {
    /// The id as it is written.
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}/{}", self.host, self.repository)?;
        if let Some(directory) = &self.directory {
            let between = if self.host == GITHUB { "/" } else { "//" };
            write!(f, "{between}{directory}")?;
        }
        if let Some(version) = &self.version {
            write!(f, "@{version}")?;
        }
        Ok(())
    }
}

impl fmt::Display for FlowRef {
    /// The reference as it is written: what [`parse`] reads as this one.
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Own { .. } => {}
            Self::Path { path, .. } => f.write_str(path)?,
            Self::Id { id, .. } => write!(f, "{id}")?,
        }
        match self.entry() {
            Some(entry) => write!(f, ":{entry}"),
            None => Ok(()),
        }
    }
}

impl FromStr for FlowRef {
    type Err = Refused;

    fn from_str(text: &str) -> Result<Self, Refused> {
        parse(text)
    }
}

/// Reads `text` by the rule `flow-ref`; nothing is stripped or changed.
pub fn parse(text: &str) -> Result<FlowRef, Refused> {
    if let Some(entry) = text.strip_prefix(':') {
        if !is_entry(entry) {
            return Err(refused(text, &no_entry(entry)));
        }
        return Ok(FlowRef::Own {
            entry: entry.to_owned(),
        });
    }
    if text.starts_with(['.', '/', '~']) {
        return path(text);
    }
    id(text)
}

fn refused(text: &str, why: &str) -> Refused {
    Refused(format!("{text:?} is no flow reference: {why}"))
}

fn is_entry(entry: &str) -> bool {
    let mut chars = entry.chars();
    chars
        .next()
        .is_some_and(|one| one.is_ascii_alphanumeric() || one == '_')
        && chars.all(|one| one.is_ascii_alphanumeric() || matches!(one, '_' | '.' | '-'))
}

fn no_entry(entry: &str) -> String {
    format!("{entry:?} is no entry: a letter, digit or `_`, then those, `.` and `-`")
}

fn path(text: &str) -> Result<FlowRef, Refused> {
    if text.chars().any(char::is_control) {
        return Err(refused(text, "a path holds no control character"));
    }
    let (place, entry) = match text.rsplit_once(':') {
        Some((place, entry)) if !entry.contains('/') => (place, Some(entry)),
        _ => (text, None),
    };
    let starts = ["./", "../", "/", "~/"];
    if !(place == "." || place == ".." || starts.iter().any(|one| place.starts_with(one))) {
        return Err(refused(
            text,
            &format!("a path is `.`, `..` or begins `./`, `../`, `/` or `~/`; {FORMS}"),
        ));
    }
    if let Some(entry) = entry.filter(|entry| !is_entry(entry)) {
        return Err(refused(
            text,
            &format!(
                "{}; a path that holds this `:` is written with `/` at its end: {:?}",
                no_entry(entry),
                format!("{text}/"),
            ),
        ));
    }
    Ok(FlowRef::Path {
        path: place.to_owned(),
        entry: entry.map(str::to_owned),
    })
}

fn id(text: &str) -> Result<FlowRef, Refused> {
    let Some((host, rest)) = text.split_once('/') else {
        return Err(refused(text, FORMS));
    };
    let github = host == GITHUB;
    if !github {
        check_host(text, host)?;
    }
    let (place, version, entry) = match rest.split_once('@') {
        Some((place, after)) => {
            let (version, entry) = match after.split_once(':') {
                Some((version, entry)) => (version, Some(entry)),
                None => (after, None),
            };
            check_version(text, version)?;
            (place, Some(version), entry)
        }
        None => match rest.split_once(':') {
            Some((place, entry)) => (place, None, Some(entry)),
            None => (rest, None, None),
        },
    };
    if let Some(entry) = entry.filter(|entry| !is_entry(entry)) {
        return Err(refused(text, &no_entry(entry)));
    }
    let (repository, directory) = if github {
        let segments: Vec<&str> = place.split('/').collect();
        for one in &segments {
            check_segment(text, one, true)?;
        }
        if segments.len() < 2 {
            return Err(refused(
                text,
                &format!("on {GITHUB} an id names its owner and repository"),
            ));
        }
        if segments[1].ends_with(".git") {
            return Err(refused(
                text,
                &format!("a repository on {GITHUB} is named without `.git`"),
            ));
        }
        let directory = (segments.len() > 2).then(|| segments[2..].join("/"));
        (segments[..2].join("/"), directory)
    } else {
        let (repository, directory) = match place.split_once("//") {
            Some((repository, directory)) => (repository, Some(directory)),
            None => (place, None),
        };
        for one in repository
            .split('/')
            .chain(directory.into_iter().flat_map(|d| d.split('/')))
        {
            check_segment(text, one, false)?;
        }
        (repository.to_owned(), directory.map(str::to_owned))
    };
    Ok(FlowRef::Id {
        id: FlowId {
            host: host.to_owned(),
            repository,
            directory,
            version: version.map(str::to_owned),
        },
        entry: entry.map(str::to_owned),
    })
}

fn check_host(text: &str, host: &str) -> Result<(), Refused> {
    let (name, port) = match host.split_once(':') {
        Some((name, port)) => (name, Some(port)),
        None => (host, None),
    };
    let labels: Vec<&str> = name.split('.').collect();
    let label = |one: &&str| {
        !one.is_empty()
            && one
                .bytes()
                .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
            && !one.starts_with('-')
            && !one.ends_with('-')
    };
    let ok = labels.iter().all(label)
        && name != GITHUB
        && match port {
            Some(port) => (1..=5).contains(&port.len()) && port.bytes().all(|b| b.is_ascii_digit()),
            None => {
                labels.len() > 1
                    && labels[labels.len() - 1].starts_with(|c: char| c.is_ascii_lowercase())
            }
        };
    match ok {
        true => Ok(()),
        false => Err(refused(
            text,
            &format!(
                "{host:?} is no host: small letters, digits, `-` and `.`, with its port \
                 where its last label does not begin with a letter"
            ),
        )),
    }
}

fn check_segment(text: &str, segment: &str, github: bool) -> Result<(), Refused> {
    let ok = !segment.is_empty()
        && segment
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b'-' | b'~'))
        && !matches!(segment, "." | ".." | ".git")
        && !segment.starts_with('-')
        && !(github && segment.starts_with('~'));
    match ok {
        true => Ok(()),
        false => Err(refused(
            text,
            &format!(
                "{segment:?} is no segment of an id: letters, digits, `.`, `_`, `-` and `~`, \
                 not `.`, `..` or `.git`, not beginning `-`{}",
                if github {
                    ", nor `~` on github.com"
                } else {
                    ""
                },
            ),
        )),
    }
}

/// A commit, tag or branch name as git-check-ref-format(1) allows one, holding no Cf.
fn check_version(text: &str, version: &str) -> Result<(), Refused> {
    let ok = !version.is_empty()
        && version != "@"
        && !version.starts_with('-')
        && !version.ends_with('.')
        && !version.contains("..")
        && !version.contains("@{")
        && version
            .split('/')
            .all(|one| !one.is_empty() && !one.starts_with('.') && !one.ends_with(".lock"))
        && !version.chars().any(|one| {
            matches!(one, ' ' | '~' | '^' | ':' | '?' | '*' | '[' | '\\')
                || u32::from(one) < 0x20
                || one == '\x7f'
                || get_general_category(one) == GeneralCategory::Format
        });
    match ok {
        true => Ok(()),
        false => Err(refused(
            text,
            &format!(
                "{version:?} is no version: a whole commit id, or a tag or branch name \
                 git-check-ref-format(1) allows, that holds no invisible character"
            ),
        )),
    }
}
