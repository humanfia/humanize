//! A flow named by an id, its address: `host/repository[//directory][@version][:entry]`, and the
//! checkout of it that is fetched on the machine a worker of it runs on. The id is read by
//! [`crate::flow_refs`], the one reading of the grammar of hmz-run(1).

pub mod fetching;

use fetching::Fetched;

pub use crate::flow_refs::FlowId;
use crate::flow_refs::{FlowRef, GITHUB, parse};

/// What a flow named by an id was fetched as on this machine: the commit, and the `[exec].setup`
/// that is run where a worker of it is, once at that commit.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Pinned {
    pub fetched: Fetched,
    pub setup: Option<Vec<String>>,
}

/// Reads what may be an id and its entry: None for a text that is another form, as a path or a
/// name of before; else the id, or why the grammar refuses it, its control characters escaped.
pub fn read(said: &str) -> Option<Result<(FlowId, Option<String>), String>> {
    let said = said.trim();
    match parse(said) {
        Ok(FlowRef::Id { id, entry }) => Some(Ok((id, entry))),
        Ok(_) => None,
        Err(why) if looks_like_one(said) => Some(Err(escaped(&why.0))),
        Err(_) => None,
    }
}

/// What the daemon says of an id, beside what the grammar does.
pub trait Address {
    /// Where git asks for the repository: over https always, where the user's own `insteadOf`
    /// may send it elsewhere.
    fn url(&self) -> String;
    /// The directory within the repository, "" for its root.
    fn within(&self) -> &str;
    /// The id as it is written, with its version.
    fn written(&self) -> String;
    /// The repository as a message names it, its control characters escaped.
    fn repository_shown(&self) -> String;
    /// The version as a message names it, or what is taken where none is written.
    fn version_shown(&self) -> String;
    /// Whether a token of GitHub's signs in there: on its own hosts alone.
    fn is_githubs(&self) -> bool;
    /// Why a part of it would name the git directory of a checkout on a file system that folds
    /// case, or None.
    fn names_git(&self) -> Option<String>;
    /// Why the port it names is none, from 1 to 65535, or None.
    fn port_refused(&self) -> Option<String>;
    /// Why it is not to be fetched, before any host is asked, or None.
    fn unfetched(&self) -> Option<String> {
        self.port_refused().or_else(|| self.names_git())
    }
}

impl Address for FlowId {
    fn url(&self) -> String {
        format!("https://{}/{}", self.host, self.repository)
    }

    fn within(&self) -> &str {
        self.directory.as_deref().unwrap_or("")
    }

    fn written(&self) -> String {
        self.to_string()
    }

    fn repository_shown(&self) -> String {
        escaped(&format!("{}/{}", self.host, self.repository))
    }

    fn version_shown(&self) -> String {
        match &self.version {
            Some(version) => escaped(version),
            None => "its default branch".to_owned(),
        }
    }

    fn is_githubs(&self) -> bool {
        self.host == GITHUB || self.host.ends_with(".ghe.com")
    }

    fn names_git(&self) -> Option<String> {
        let mut all = self.repository.split('/').chain(self.within().split('/'));
        let git = all.find(|one| one.eq_ignore_ascii_case(".git"))?;
        Some(format!(
            "{}: {} names the git directory of a checkout where case is not told apart",
            escaped(&self.written()),
            escaped(git)
        ))
    }

    fn port_refused(&self) -> Option<String> {
        let (_, port) = self.host.rsplit_once(':')?;
        let number: u32 = port.parse().unwrap_or(0);
        (!(1..=65535).contains(&number)).then(|| {
            format!(
                "{}: {} is no port: a port is from 1 to 65535",
                escaped(&self.written()),
                escaped(port)
            )
        })
    }
}

/// Whether a name of git's is a version the grammar takes.
pub fn is_version(name: &str) -> bool {
    matches!(
        parse(&format!("x.example/r@{name}")),
        Ok(FlowRef::Id { .. })
    )
}

/// Whether a version is a whole commit id.
pub fn is_commit(version: &str) -> bool {
    version.len() == 40
        && version
            .bytes()
            .all(|one| matches!(one, b'0'..=b'9' | b'a'..=b'f'))
}

/// Text with every control and format character escaped, as a message may show what somebody
/// wrote: those Rust's tables call control, and all of the Unicode category Cf besides.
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

fn is_format(one: char) -> bool {
    use unicode_general_category::{GeneralCategory, get_general_category};
    get_general_category(one) == GeneralCategory::Format
}

/// Whether a text the grammar refuses was meant as an id rather than as a name of before: its
/// first part, up to a `/`, names a host by a dot or a port.
fn looks_like_one(said: &str) -> bool {
    if said.starts_with(['.', '/', '~', '@', ':']) || said.contains("://") || said.contains('#') {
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
    let is_label = |label: &&str| {
        !label.is_empty()
            && label
                .bytes()
                .all(|one| one.is_ascii_lowercase() || one.is_ascii_digit() || one == b'-')
    };
    let top = labels.last().copied().unwrap_or("");
    let begins = top
        .bytes()
        .next()
        .is_some_and(|one| one.is_ascii_lowercase());
    labels.iter().all(is_label) && (port.is_some() || labels.len() > 1 && begins)
}

#[cfg(test)]
mod tests {
    use super::*;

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
            assert!(read(said).is_none(), "{said}");
        }
        let (id, entry) = read("git.example/team/flows//goal@v1:main")
            .unwrap()
            .unwrap();
        assert_eq!((id.within(), entry.as_deref()), ("goal", Some("main")));
        assert_eq!(id.url(), "https://git.example/team/flows");
        assert_eq!(id.written(), "git.example/team/flows//goal@v1");
    }

    #[test]
    fn an_id_the_grammar_refuses_is_said_why_and_shown_escaped() {
        for said in [
            "github.com/a/b.git",
            "git.example/a/../b",
            "git.example/a@-x",
            "git.example/a@v1\u{202e}",
            "git.example@v1/a",
        ] {
            let why = read(said).unwrap().unwrap_err();
            assert!(!why.contains(['\u{202e}', '\u{85}']), "{why}");
        }
        for port in ["0", "70000", "99999"] {
            let (id, _) = read(&format!("git.example:{port}/a/b")).unwrap().unwrap();
            let why = id.unfetched().unwrap_or_else(|| panic!("{port}"));
            assert!(why.contains(&format!("{port} is no port")), "{why}");
        }
        let (id, _) = read("git.example:65535/a/b").unwrap().unwrap();
        assert_eq!(id.unfetched(), None);
        // A version may hold what the grammar does not refuse, and is shown escaped.
        let (id, _) = read("git.example/a@v\u{85}1").unwrap().unwrap();
        assert_eq!(id.version_shown(), "v\\u{85}1");
        assert!(!id.written().is_empty() && !escaped(&id.written()).contains('\u{85}'));
        assert_eq!(
            escaped("a\u{85}\u{2066}\u{e0001}b"),
            "a\\u{85}\\u{2066}\\u{e0001}b"
        );
    }

    #[test]
    fn a_part_that_names_the_git_directory_in_any_case_is_refused() {
        for said in [
            "github.com/o/r/.GIT",
            "git.example/a//x/.Git/y",
            "git.example/a/.gIT//x",
        ] {
            let (id, _) = read(said).unwrap().unwrap();
            let why = id.names_git().unwrap_or_else(|| panic!("{said}"));
            assert!(why.contains("git directory"), "{why}");
        }
        let (id, _) = read("git.example/a//x/.gitlab").unwrap().unwrap();
        assert_eq!(id.names_git(), None);
        assert!(is_version("v1.2.0") && !is_version("-x") && !is_version("a..b"));
    }
}
