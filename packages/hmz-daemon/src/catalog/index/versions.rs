//! The versions of a flow or a driver a flowverse lists.

use semver::Version as Semver;

/// The one version of what a flowverse holds itself, and of what an archive or a path is.
pub const CURRENT: &str = "current";

/// One version, as it is listed.
#[derive(Debug, Clone, PartialEq, Eq, Default)]
pub struct Version {
    /// A tag, the ref a ref names, or [`CURRENT`].
    pub version: String,
    /// Whether it is one in order, which alone are installed unasked and offered as updates.
    pub semver: bool,
    pub prerelease: bool,
    /// The git ref it is, or "" for what is of no repository.
    pub ref_: String,
    /// The commit it is at, or "" where that is not known.
    pub commit: String,
}

impl Version {
    pub fn current(commit: String) -> Self {
        Self {
            version: CURRENT.to_owned(),
            commit,
            ..Self::default()
        }
    }

    /// A ref of a repository, whose flow's own tags start with `prefix`.
    pub fn of(name: &str, prefix: &str, commit: &str) -> Self {
        let order = ordered(name, prefix);
        Self {
            version: name.to_owned(),
            semver: order.is_some(),
            prerelease: order.is_some_and(|one| !one.pre.is_empty()),
            ref_: name.to_owned(),
            commit: commit.to_owned(),
        }
    }
}

/// The place a tag has in order, as `v<semver>` or `<prefix>-v<semver>`, or None for another.
pub fn ordered(tag: &str, prefix: &str) -> Option<Semver> {
    let own = tag.strip_prefix(prefix).filter(|_| !prefix.is_empty());
    let own = own.and_then(|rest| rest.strip_prefix("-v"));
    let read = |said: &str| Semver::parse(said).ok();
    let plain = tag.strip_prefix('v').and_then(read);
    plain.or_else(|| own.and_then(read))
}

/// Whether a tag is of another flow of a repository of several, as `<other>-v<semver>`.
pub fn is_foreign(tag: &str, prefix: &str) -> bool {
    if prefix.is_empty() || ordered(tag, prefix).is_some() {
        return false;
    }
    let mut marks = tag.match_indices("-v").filter(|(at, _)| *at > 0);
    marks.any(|(at, _)| Semver::parse(&tag[at + 2..]).is_ok())
}

/// Every version a repository's tags are for the flow of a prefix: those in order, the newest
/// first, and then the rest by name.
pub fn listed(tags: &[(String, String)], prefix: &str) -> Vec<Version> {
    let mut all: Vec<(Option<Semver>, Version)> = tags
        .iter()
        .filter(|(tag, _)| !is_foreign(tag, prefix))
        .map(|(tag, commit)| (ordered(tag, prefix), Version::of(tag, prefix, commit)))
        .collect();
    all.sort_by(|(one, said), (other, too)| match (one, other) {
        // What is built of one version is the same in order, and stays as it came.
        (Some(one), Some(other)) => other.cmp_precedence(one),
        (None, None) => said.version.cmp(&too.version),
        (one, other) => other.is_some().cmp(&one.is_some()),
    });
    all.into_iter().map(|(_, one)| one).collect()
}

/// The version installed where none is named: the newest that is no prerelease, else the newest
/// prerelease, else the only one there is.
pub fn default(all: &[Version]) -> Option<&Version> {
    let mut ordered = all.iter().filter(|one| one.semver);
    let newest = ordered.clone().next();
    let only = || all.first().filter(|_| all.len() == 1);
    ordered.find(|one| !one.prerelease).or(newest).or_else(only)
}

/// The newest version there is after one installed: a prerelease for one alone that is on one.
pub fn newer<'a>(all: &'a [Version], than: &str, prefix: &str) -> Option<&'a Version> {
    let now = ordered(than, prefix)?;
    all.iter().find(|one| {
        ordered(&one.version, prefix).is_some_and(|one| {
            one.cmp_precedence(&now).is_gt() && (one.pre.is_empty() || !now.pre.is_empty())
        })
    })
}

#[cfg(test)]
mod tests {
    use proptest::prelude::*;
    use serde_json::{Value, json};

    use super::*;

    fn tagged(all: &[&str]) -> Vec<(String, String)> {
        let one = |tag: &&str| ((*tag).to_owned(), "c".to_owned());
        all.iter().map(one).collect()
    }

    fn names(all: &[Version]) -> Vec<&str> {
        all.iter().map(|one| one.version.as_str()).collect()
    }

    #[test]
    fn tags_are_read_as_they_were() {
        let all: Vec<Value> =
            serde_json::from_str(include_str!("../../../tests/tables/tags.json")).unwrap();
        for case in &all {
            let text = |name: &str| case[name].as_str().unwrap();
            let (tag, prefix) = (text("tag"), text("prefix"));
            let order = ordered(tag, prefix).map(|one| one.to_string());
            assert_eq!(json!(order), case["semver"], "{tag} of {prefix:?}");
            assert_eq!(
                json!(is_foreign(tag, prefix)),
                case["foreign"],
                "{tag} of {prefix:?}"
            );
        }
    }

    /// REQ-DAEMON-042: with no version named, the newest that is no prerelease is installed.
    #[test]
    fn the_newest_in_order_is_the_default() {
        let all = listed(
            &tagged(&["other", "v1.2.0", "v1.10.0", "v2.0.0-rc.1", "x-v1.5.0", "a"]),
            "x",
        );
        assert_eq!(
            names(&all),
            ["v2.0.0-rc.1", "v1.10.0", "x-v1.5.0", "v1.2.0", "a", "other"]
        );
        assert_eq!(default(&all).unwrap().version, "v1.10.0");
        let early = listed(&tagged(&["v1.0.0-a", "v1.0.0-b", "z"]), "");
        assert_eq!(default(&early).unwrap().version, "v1.0.0-b");
        assert_eq!(default(&listed(&tagged(&["a", "b"]), "")), None);
        assert_eq!(default(&listed(&tagged(&["a"]), "")).unwrap().version, "a");
        assert_eq!(default(&[]), None);
    }

    /// Of a repository that is one flow, every tag is its own.
    #[test]
    fn a_flow_of_no_directory_has_every_tag() {
        let all = tagged(&["a-v1.0.0", "b-v2.0.0"]);
        assert_eq!(names(&listed(&all, "")), ["a-v1.0.0", "b-v2.0.0"]);
        assert_eq!(names(&listed(&all, "a")), ["a-v1.0.0"]);
    }

    #[test]
    fn an_update_is_newer_and_a_prerelease_only_for_one_on_one() {
        let all = listed(
            &tagged(&["v1.0.0", "v1.1.0", "x-v1.5.0", "v2.0.0-rc.1", "other"]),
            "x",
        );
        let of = |than: &str| newer(&all, than, "x").map(|one| one.version.as_str());
        assert_eq!(of("v1.0.0"), Some("x-v1.5.0"));
        assert_eq!(of("x-v1.5.0"), None);
        assert_eq!(of("v1.0.0-rc.1"), Some("v2.0.0-rc.1"));
        assert_eq!(of("other"), None);
        assert_eq!(of(CURRENT), None);
    }

    proptest! {
        /// REQ-DAEMON-042: whatever order a repository gives its tags in, the default is the same,
        /// and nothing listed is a newer release.
        #[test]
        fn the_default_is_the_newest_release_whatever_the_order(
            all in prop::collection::vec((0u64..4, 0u64..12, any::<bool>()), 1..8),
            seed in any::<prop::sample::Index>(),
        ) {
            let tag = |(major, minor, pre): &(u64, u64, bool)| {
                let pre = if *pre { "-rc.1" } else { "" };
                format!("v{major}.{minor}.0{pre}")
            };
            let mut tags: Vec<(String, String)> =
                all.iter().map(|one| (tag(one), String::new())).collect();
            let first = listed(&tags, "");
            let chosen = default(&first).unwrap().version.clone();
            let turned = seed.index(tags.len());
            tags.rotate_left(turned);
            let again = listed(&tags, "");
            prop_assert_eq!(&default(&again).unwrap().version, &chosen);
            let releases = all.iter().filter(|one| !one.2);
            if let Some(newest) = releases.max_by_key(|one| (one.0, one.1)) {
                prop_assert_eq!(tag(newest), chosen);
            }
        }
    }
}
