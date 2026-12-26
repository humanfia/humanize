//! The git repositories epics are backed up to, as settings name them.

use std::sync::LazyLock;

use regex::Regex;
use serde_json::Value;

use crate::places::Places;
use crate::store::epics::framed::text;
use crate::store::settings::read_settings_json;

/// When an epic is backed up with nobody asking.
pub const POLICIES: [&str; 3] = ["session", "interval", "end"];

static NAMED: LazyLock<Regex> =
    LazyLock::new(|| Regex::new(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$").expect("a pattern"));

/// One git repository, reached as the user's own git reaches it.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Target {
    pub name: String,
    pub url: String,
    /// Made where the repository has none of it.
    pub branch: String,
    pub policies: Vec<String>,
    /// How many minutes apart `interval` backs a run up.
    pub every: u64,
}

/// Every target there is, in the order written, and the names of the defaults among them.
///
/// Settings that cannot be read hold none, and a target that is not one is left out.
pub fn configured(places: &Places) -> (Vec<Target>, Vec<String>) {
    let held = read_settings_json(&places.settings_toml()).unwrap_or_default();
    let of = |name: &str| held["backup"][name].as_array().into_iter().flatten();
    let mut targets: Vec<Target> = Vec::new();
    for one in of("targets").filter_map(target) {
        if targets.iter().all(|other| other.name != one.name) {
            targets.push(one);
        }
    }
    let mut defaults: Vec<String> = Vec::new();
    for one in of("defaults").map(|one| text(Some(one))) {
        if targets.iter().any(|other| other.name == one) && !defaults.contains(&one) {
            defaults.push(one);
        }
    }
    (targets, defaults)
}

fn target(said: &Value) -> Option<Target> {
    let name = text(said.get("name"));
    let url = text(said.get("url")).trim().to_owned();
    if !NAMED.is_match(&name) || url.is_empty() {
        return None;
    }
    let mut policies: Vec<String> = Vec::new();
    for one in said["policies"].as_array().into_iter().flatten() {
        let one = text(Some(one));
        if !POLICIES.contains(&&*one) {
            return None;
        }
        if !policies.contains(&one) {
            policies.push(one);
        }
    }
    let every = match said.get("every") {
        None => 30,
        Some(every) => every.as_u64().filter(|every| *every > 0)?,
    };
    let branch = text(said.get("branch")).trim().to_owned();
    Some(Target {
        name,
        url,
        branch: if branch.is_empty() {
            "main".into()
        } else {
            branch
        },
        policies,
        every,
    })
}

/// A text with whatever was signed into a URL in it taken out.
pub fn plain(said: &str) -> String {
    static SIGNED: LazyLock<Regex> = LazyLock::new(|| Regex::new(r"//[^/@]+@").expect("a pattern"));
    SIGNED.replace_all(said, "//***@").into_owned()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// REQ-DAEMON-037: what is no target is left out, and so is a default naming none.
    #[test]
    fn targets_are_read_off_settings() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        assert_eq!(configured(&places), (Vec::new(), Vec::new()));
        std::fs::create_dir_all(&places.config).unwrap();
        let said = r#"
            [backup]
            defaults = ["b", "gone", "a", "b"]
            [[backup.targets]]
            name = "a"
            url = " u "
            [[backup.targets]]
            name = "a"
            url = "again"
            [[backup.targets]]
            name = "a b"
            url = "u"
            [[backup.targets]]
            name = "c"
            url = "u"
            policies = ["never"]
            [[backup.targets]]
            name = "d"
            url = "u"
            every = 0
            [[backup.targets]]
            name = "e"
            url = " "
            [[backup.targets]]
            name = "b"
            url = "v"
            branch = "kept"
            policies = ["end", "interval", "end"]
            every = 5
        "#;
        std::fs::write(places.settings_toml(), said).unwrap();
        let (targets, defaults) = configured(&places);
        let of = |name: &str, url: &str, branch: &str, policies: &[&str], every| Target {
            name: name.into(),
            url: url.into(),
            branch: branch.into(),
            policies: policies.iter().map(|&one| one.into()).collect(),
            every,
        };
        assert_eq!(
            targets,
            [
                of("a", "u", "main", &[], 30),
                of("b", "v", "kept", &["end", "interval"], 5)
            ]
        );
        assert_eq!(defaults, ["b", "a"]);
        std::fs::write(places.settings_toml(), "backup = [").unwrap();
        assert_eq!(configured(&places), (Vec::new(), Vec::new()));
    }

    #[test]
    fn what_is_signed_into_a_url_is_not_said() {
        assert_eq!(
            plain("fatal: https://me:t0ken@host/a and ssh://git@host/b"),
            "fatal: https://***@host/a and ssh://***@host/b"
        );
        assert_eq!(plain("git@host:a"), "git@host:a");
    }
}
