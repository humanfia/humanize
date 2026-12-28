//! The git repositories epics are backed up to, as this machine's settings name them now.

use crate::places::Places;
use crate::store::backups::{self, Target};
use crate::store::settings;

/// Every target there is, in the order written, and the names of the defaults among them.
///
/// Settings that cannot be read hold none, and a target that is not one is left out.
pub fn configured(places: &Places) -> (Vec<Target>, Vec<String>) {
    backups::of(&settings::read(&places.settings_toml()))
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
        let said = "[backup]\ntargets = [\"nonsense\", 3, {name = \"a\", url = \"u\"}]\n";
        std::fs::write(places.settings_toml(), said).unwrap();
        assert_eq!(configured(&places).0, [of("a", "u", "main", &[], 30)]);
        std::fs::write(places.settings_toml(), "backup = [").unwrap();
        assert_eq!(configured(&places), (Vec::new(), Vec::new()));
    }
}
