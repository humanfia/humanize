//! A flow named by an id, its address: `host/repository[//directory][@version][:entry]`, and the
//! checkout of it that is fetched on the machine a worker of it runs on.
//!
//! The id is read here by a reading of its own until the one reading of every flow reference
//! takes its place; it takes no more than the forms of an id that the grammar of hmz-run(1) has.

pub mod fetching;

use fetching::Fetched;

/// The host whose repositories are its first two parts: on it no `//` is written.
pub const GITHUB: &str = "github.com";

/// What a flow named by an id was fetched as on this machine: the commit, and the `[exec].setup`
/// that is run where a worker of it is, once at that commit.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Pinned {
    pub fetched: Fetched,
    pub setup: Option<Vec<String>>,
}

/// A flow's id, read.
#[derive(Debug, Clone, Default, PartialEq, Eq, Hash)]
pub struct FlowId {
    /// In small letters, with its port where one is written.
    pub host: String,
    /// Its parts joined by `/`.
    pub repository: String,
    /// Within the repository, "" for its root.
    pub directory: String,
    /// A whole commit id, a tag or a branch, or None for the default branch.
    pub version: Option<String>,
}

impl FlowId {
    /// Reads what may be an id and its entry: None for a text no id could be, as a path, a name
    /// or a flow of another form; else the id or why it is none.
    pub fn read(said: &str) -> Option<Result<(Self, Option<String>), String>> {
        let said = said.trim();
        if !looks_like_one(said) {
            return None;
        }
        Some(read(said))
    }

    /// Where git asks for the repository: over https always, where the user's own `insteadOf` may
    /// send it elsewhere.
    pub fn url(&self) -> String {
        format!("https://{}/{}", self.host, self.repository)
    }

    /// The id without its version: what names one flow of one repository at any version.
    pub fn place(&self) -> String {
        let mut said = format!("{}/{}", self.host, self.repository);
        if !self.directory.is_empty() {
            let cut = if self.host == GITHUB { "/" } else { "//" };
            said.push_str(cut);
            said.push_str(&self.directory);
        }
        said
    }

    /// The id as it is written, with its version.
    pub fn written(&self) -> String {
        match &self.version {
            Some(version) => format!("{}@{version}", self.place()),
            None => self.place(),
        }
    }

    /// The repository as a message names it, its control characters escaped.
    pub fn repository_shown(&self) -> String {
        escaped(&format!("{}/{}", self.host, self.repository))
    }

    /// The version as a message names it, or what is taken where none is written.
    pub fn version_shown(&self) -> String {
        match &self.version {
            Some(version) => escaped(version),
            None => "its default branch".to_owned(),
        }
    }

    /// Whether a token of GitHub's signs in there: on its own hosts alone.
    pub fn is_githubs(&self) -> bool {
        self.host == GITHUB || self.host.ends_with(".ghe.com")
    }
}

/// Text with every control character escaped, as a message may show what somebody wrote.
pub fn escaped(said: &str) -> String {
    let mut shown = String::with_capacity(said.len());
    for one in said.chars() {
        if one.is_control() || is_format(one) {
            shown.extend(one.escape_unicode());
        } else {
            shown.push(one);
        }
    }
    shown
}

/// Whether a character is of the Unicode category Cf: invisible, or turning the direction of text.
fn is_format(one: char) -> bool {
    matches!(
        one,
        '\u{ad}'
            | '\u{600}'..='\u{605}'
            | '\u{61c}'
            | '\u{6dd}'
            | '\u{70f}'
            | '\u{890}'..='\u{891}'
            | '\u{8e2}'
            | '\u{180e}'
            | '\u{200b}'..='\u{200f}'
            | '\u{202a}'..='\u{202e}'
            | '\u{2060}'..='\u{2064}'
            | '\u{2066}'..='\u{206f}'
            | '\u{feff}'
            | '\u{fff9}'..='\u{fffb}'
            | '\u{110bd}'
            | '\u{110cd}'
            | '\u{13430}'..='\u{1343f}'
            | '\u{1bca0}'..='\u{1bca3}'
            | '\u{1d173}'..='\u{1d17a}'
            | '\u{e0001}'
            | '\u{e0020}'..='\u{e007f}'
    )
}

/// Whether a text is of the form of an id rather than of a path or a name: its first part, up to
/// a `/`, names a host by a dot or a port.
fn looks_like_one(said: &str) -> bool {
    if said.starts_with(['.', '/', '~', '@', ':']) || said.starts_with("git+") {
        return false;
    }
    if said.contains('#') || said.contains("://") {
        return false;
    }
    let Some((host, _)) = said.split_once('/') else {
        return false;
    };
    let host = host.split('@').next().unwrap_or(host);
    let (name, port) = match host.rsplit_once(':') {
        Some((name, port)) => (name, Some(port)),
        None => (host, None),
    };
    if port.is_some_and(|port| port.is_empty() || !port.bytes().all(|one| one.is_ascii_digit())) {
        return false;
    }
    let labels: Vec<&str> = name.split('.').collect();
    let is_named = labels.iter().all(|one| is_label(one));
    let top = labels.last().copied().unwrap_or("");
    // `3.20/M`: a last label that begins with a digit is no host, unless a port follows.
    let begins = top
        .bytes()
        .next()
        .is_some_and(|one| one.is_ascii_lowercase());
    is_named && (port.is_some() || labels.len() > 1 && begins)
}

fn is_label(label: &str) -> bool {
    let bytes = label.as_bytes();
    let is_end = |one: &u8| one.is_ascii_lowercase() || one.is_ascii_digit();
    !bytes.is_empty()
        && bytes.first().is_some_and(is_end)
        && bytes.last().is_some_and(is_end)
        && bytes.iter().all(|one| is_end(one) || *one == b'-')
}

fn read(said: &str) -> Result<(FlowId, Option<String>), String> {
    let shown = escaped(said);
    let (head, version, entry) = match said.split_once('@') {
        Some((head, rest)) => match rest.split_once(':') {
            Some((version, entry)) => (head, Some(version), Some(entry)),
            None => (head, Some(rest), None),
        },
        None => match said.rsplit_once(':') {
            Some((head, entry)) if !entry.contains('/') => (head, None, Some(entry)),
            _ => (said, None, None),
        },
    };
    // An `@` before the first `/` leaves the host with nothing after it.
    let Some((host, path)) = head.split_once('/') else {
        return Err(format!("{shown}: a host is followed by /<repository>"));
    };
    if let Some((_, port)) = host.rsplit_once(':') {
        let number: u32 = port.parse().unwrap_or(u32::MAX);
        if !(1..=65535).contains(&number) {
            return Err(format!(
                "{shown}: {} is no port: a port is from 1 to 65535",
                escaped(port)
            ));
        }
    }
    let is_github = host == GITHUB;
    let (repository, directory) = if is_github {
        let mut parts = path.splitn(3, '/');
        let (owner, name) = (parts.next().unwrap_or(""), parts.next().unwrap_or(""));
        if path.contains("//") {
            return Err(format!(
                "{shown}: on {GITHUB} the repository is its first two parts, and no // is written"
            ));
        }
        (
            format!("{owner}/{name}"),
            parts.next().unwrap_or("").to_owned(),
        )
    } else {
        match path.split_once("//") {
            Some((repository, directory)) => (repository.to_owned(), directory.to_owned()),
            None => (path.to_owned(), String::new()),
        }
    };
    let parts = |all: &str| -> Vec<String> { all.split('/').map(str::to_owned).collect() };
    let mut all = parts(&repository);
    if !directory.is_empty() {
        all.extend(parts(&directory));
    }
    if is_github && repository.split('/').any(str::is_empty) {
        return Err(format!(
            "{shown}: an id on {GITHUB} names an owner and a repository"
        ));
    }
    for one in &all {
        if let Some(why) = unsegmented(one, is_github) {
            return Err(format!("{shown}: {}: {why}", escaped(one)));
        }
    }
    if is_github && repository.ends_with(".git") {
        return Err(format!("{shown}: the repository is named without .git"));
    }
    let version = match version {
        Some(version) => {
            if let Some(why) = unversioned(version) {
                return Err(format!(
                    "{shown}: {} is no version: {why}",
                    escaped(version)
                ));
            }
            Some(version.to_owned())
        }
        None => None,
    };
    let entry = match entry {
        Some(entry) if !is_entry(entry) => {
            return Err(format!("{shown}: {} is no entry's name", escaped(entry)));
        }
        entry => entry.map(str::to_owned),
    };
    let id = FlowId {
        host: host.to_owned(),
        repository,
        directory,
        version,
    };
    Ok((id, entry))
}

/// Why a part of a repository or of a directory is none, or None.
fn unsegmented(one: &str, is_github: bool) -> Option<&'static str> {
    let is_taken =
        |byte: u8| byte.is_ascii_alphanumeric() || matches!(byte, b'.' | b'_' | b'-' | b'~');
    if one.is_empty() {
        return Some("a part is empty");
    }
    if !one.bytes().all(is_taken) {
        return Some("a part holds letters, digits, '.', '_', '-' and '~' alone");
    }
    if [".", "..", ".git"].contains(&one) {
        return Some("that part names no directory of a repository");
    }
    if one.starts_with('-') || is_github && one.starts_with('~') {
        return Some("a part does not begin so");
    }
    None
}

/// Why a version is none that git could name, or None: a whole commit id, or a name that
/// git-check-ref-format(1) takes, of no invisible character.
pub fn unversioned(version: &str) -> Option<&'static str> {
    if version.is_empty() {
        return Some("it is empty");
    }
    if version.starts_with('-') {
        return Some("it begins with '-'");
    }
    if version
        .chars()
        .any(|one| one.is_control() || is_format(one) || one == ' ')
    {
        return Some("it holds a character git takes in no name");
    }
    if version.contains(['~', '^', ':', '?', '*', '[', '\\']) {
        return Some("it holds a character git takes in no name");
    }
    if version.contains("..") || version.contains("@{") || version == "@" {
        return Some("git takes no name so");
    }
    if version.starts_with('/') || version.ends_with('/') || version.ends_with('.') {
        return Some("git takes no name so");
    }
    if version.contains("//") {
        return Some("git takes no name so");
    }
    let is_part = |one: &str| !one.starts_with('.') && !one.ends_with(".lock");
    if !version.split('/').all(is_part) {
        return Some("git takes no name so");
    }
    None
}

fn is_entry(said: &str) -> bool {
    let mut all = said.bytes();
    let first = all.next();
    first.is_some_and(|one| one.is_ascii_alphanumeric() || one == b'_')
        && all.all(|one| one.is_ascii_alphanumeric() || matches!(one, b'_' | b'.' | b'-'))
}

/// Whether a version is a whole commit id.
pub fn is_commit(version: &str) -> bool {
    version.len() == 40
        && version
            .bytes()
            .all(|one| matches!(one, b'0'..=b'9' | b'a'..=b'f'))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn id(said: &str) -> (FlowId, Option<String>) {
        FlowId::read(said).unwrap().unwrap()
    }

    #[test]
    fn an_id_is_split_by_its_host() {
        let (one, entry) = id("github.com/humanfia/basic-flows/goal@goal-v1.2.0:main");
        assert_eq!(one.repository, "humanfia/basic-flows");
        assert_eq!(one.directory, "goal");
        assert_eq!(one.version.as_deref(), Some("goal-v1.2.0"));
        assert_eq!(entry.as_deref(), Some("main"));
        assert_eq!(one.url(), "https://github.com/humanfia/basic-flows");
        let (one, entry) = id("gitlab.com/group/sub/repo//flows/goal@v2.0.0");
        assert_eq!(
            (one.repository.as_str(), one.directory.as_str()),
            ("group/sub/repo", "flows/goal")
        );
        assert_eq!(entry, None);
        let (one, _) = id("git.example.com:8443/team/flows//goal");
        assert_eq!(one.host, "git.example.com:8443");
        assert_eq!(one.place(), "git.example.com:8443/team/flows//goal");
        let (one, _) = id("github.com/me/review@feat/new:strict");
        assert_eq!(one.version.as_deref(), Some("feat/new"));
        assert_eq!(one.directory, "");
    }

    #[test]
    fn what_is_no_id_is_left_to_the_names_of_before() {
        for said in [
            "goal",
            "@local/x",
            "./flows/x",
            "/srv/x",
            "~/x",
            "3.20/M",
            "git+https://a.b/c",
            "flows/mine",
            "goal:main",
        ] {
            assert!(FlowId::read(said).is_none(), "{said}");
        }
    }

    #[test]
    fn an_id_the_grammar_refuses_is_said_why() {
        for said in [
            "git.example:0/a/b",
            "git.example:70000/a/b",
            "github.com/a/b.git",
            "github.com/a/~b",
            "github.com/a//b",
            "git.example/a/../b",
            "git.example/a@-x",
            "git.example/a@v1\u{202e}",
            "git.example/a@v\u{85}1",
            "git.example/a@v1..2",
            "git.example/a:b c",
            "git.example@v1/a",
        ] {
            let why = FlowId::read(said).unwrap().unwrap_err();
            assert!(!why.contains(['\u{202e}', '\u{85}']), "{why}");
        }
        let why = FlowId::read("git.example:99999/a/b").unwrap().unwrap_err();
        assert!(why.contains("99999"), "{why}");
    }
}
