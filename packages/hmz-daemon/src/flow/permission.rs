//! Whether one permission grants all another does, wherever its anchors turn out to be.

use std::collections::{BTreeMap, BTreeSet};

use crate::harness::composing::judged::taken;
use crate::wire::flow::{Access, Grant, Permission, Preset};
use crate::wire::{harness, pyjson};

/// The one of the temporary directories that is said by a variable.
const TMPDIR: &str = "$TMPDIR";
const TEMPORARY: [&str; 3] = ["/tmp", "/var/tmp", TMPDIR];
/// What a fresh directory is named by: no path of a rule holds one.
const FRESH: &str = "\0";

/// A path laid out, component by component from the root.
type Laid = Vec<String>;

fn rank(access: Access) -> u8 {
    match access {
        Access::None => 0,
        Access::Read => 1,
        Access::Write => 2,
    }
}

fn expanded(preset: Preset) -> &'static [(&'static str, Access)] {
    match preset {
        Preset::ReadOnly => &[("/", Access::Read)],
        Preset::WorkspaceWrite => &[("/", Access::Read), (".", Access::Write)],
        Preset::DangerFullAccess => &[("/", Access::Write)],
    }
}

/// The preset's rules, then its own: the last that matches a path decides it.
fn rules(permission: &Permission) -> Vec<(String, Access)> {
    let preset = expanded(permission.preset).iter();
    let own = permission.granular.iter();
    preset
        .map(|(path, access)| ((*path).to_owned(), *access))
        .chain(own.map(|one| (one.path.clone(), one.access)))
        .collect()
}

/// A rule's path tidied, or why it is none: anchored at `/`, `~` or `.`, with no `..`, no glob
/// and no NUL.
pub(crate) fn tidied(path: &str) -> Result<String, String> {
    let (head, rest) = path.split_once('/').unwrap_or((path, ""));
    let parts: Vec<&str> = rest
        .split('/')
        .filter(|one| !matches!(*one, "" | "."))
        .collect();
    let said = !path.is_empty() && matches!(head, "" | "~" | ".");
    if !said || parts.contains(&"..") || path.contains(['*', '?', '[', '\0']) {
        return Err(format!(
            "a rule's path is /..., ~, ~/..., . or ./..., with no '..' and no glob; not {}",
            pyjson::quoted(path)
        ));
    }
    Ok(match (head, parts.is_empty()) {
        ("", _) => format!("/{}", parts.join("/")),
        (_, true) => head.to_owned(),
        _ => format!("{head}/{}", parts.join("/")),
    })
}

/// A permission as it is to be held to, every path of it tidied.
pub fn read(said: Permission) -> Result<Permission, String> {
    let granular = said.granular.into_iter().map(|one| {
        tidied(&one.path).map(|path| Grant {
            path,
            access: one.access,
        })
    });
    Ok(Permission {
        granular: granular.collect::<Result<_, _>>()?,
        ..said
    })
}

/// Whether `wide` grants at least what `narrow` does, at every path and on the network, on any
/// machine: on a Mac too, which takes names for one that are spelled otherwise. Which machine it is
/// for is not known here.
pub fn covers(wide: &Permission, narrow: &Permission) -> bool {
    if narrow.network && !wide.network {
        return false;
    }
    let (ours, theirs) = (rules(wide), rules(narrow));
    if ours == theirs {
        return true;
    }
    // Whether a volume has names in one case or not, and each form of an accent for the other.
    let as_a_mac = |rules: &[(String, Access)], folds| -> Vec<(String, Access)> {
        let rules = rules.iter();
        rules
            .map(|(path, access)| (on_a_mac(path, folds), *access))
            .collect()
    };
    let covers_there = |folds| covers_as(&as_a_mac(&ours, folds), &as_a_mac(&theirs, folds));
    stands(&ours, &theirs) && covers_as(&ours, &theirs) && covers_there(false) && covers_there(true)
}

/// A path as a Mac may take it for another, where its volume `folds` names or does not: one that is
/// by way of the links that each has for what is in `/private` too.
fn on_a_mac(path: &str, folds: bool) -> String {
    let path = taken(path, folds);
    let (way, rest) = path.split_at_checked("/private".len()).unwrap_or(("", ""));
    let name = rest.split('/').nth(1).unwrap_or_default();
    let is_linked = ["tmp", "var", "etc"]
        .iter()
        .any(|one| one.eq_ignore_ascii_case(name));
    match way.eq_ignore_ascii_case("/private") && rest.starts_with('/') && is_linked {
        true => rest.to_owned(),
        false => path,
    }
}

/// Whether nothing is granted more by a path that may be one that `ours` holds to less, or hold it,
/// and is not said so, unless `theirs` says that again after it. That may be so of each name by
/// itself, as one path may be of two volumes that compare names otherwise; and of any path that is
/// said by a number alone, by which a Mac has each thing.
fn stands(ours: &[(String, Access)], theirs: &[(String, Access)]) -> bool {
    let is_number = |path: &str| taken(path, true).starts_with("/.vol/");
    let meets = |one: &str, other: &str| {
        let is_in = |path: &str, root: &str| {
            let rest = path.strip_prefix(root.trim_end_matches('/'));
            rest.is_some_and(|rest| rest.is_empty() || rest.starts_with('/'))
        };
        [is_in(one, other), is_in(other, one)]
    };
    let may_be = |path: &str, held: &str| {
        let on_a_mac = meets(&on_a_mac(path, true), &on_a_mac(held, true));
        is_number(path) || is_number(held) || on_a_mac != meets(path, held)
    };
    theirs.iter().enumerate().all(|(at, (path, access))| {
        ours.iter().enumerate().all(|(from, (held, to))| {
            let mut later = theirs[at..].iter();
            let mut given = ours[from..].iter();
            rank(*access) <= rank(*to)
                || !may_be(path, held)
                || given.any(|one| one.0 == *path && rank(one.1) >= rank(*access))
                || later.any(|one| one.0 == *held && rank(one.1) <= rank(*to))
        })
    })
}

/// Whether the first grant at least what the second do, each path being what it is said as.
fn covers_as(ours: &[(String, Access)], theirs: &[(String, Access)]) -> bool {
    let paths: BTreeSet<&str> = ours
        .iter()
        .chain(theirs)
        .map(|one| one.0.as_str())
        .collect();
    let mut anchors = vec![".", TMPDIR];
    if paths.iter().any(|one| one.starts_with('~')) {
        anchors.push("~");
    }
    let mut parents: BTreeSet<&str> = paths.iter().copied().chain(["/tmp", "/var/tmp"]).collect();
    parents.remove("/");
    let choices: Vec<Vec<Option<&str>>> = anchors
        .iter()
        .map(|anchor| {
            let beneath = parents.iter().filter(|one| head(one) != *anchor);
            std::iter::once(None)
                .chain(beneath.map(|one| Some(*one)))
                .collect()
        })
        .collect();
    let mut at = vec![0; anchors.len()];
    loop {
        let chosen = anchors.iter().zip(&choices).zip(&at);
        let chosen = chosen.map(|((anchor, all), at)| (*anchor, all[*at]));
        if let Some(whereabouts) = placed(&chosen.collect::<Vec<_>>())
            && !covered(ours, theirs, &paths, &whereabouts)
        {
            return false;
        }
        let Some(next) = (0..at.len()).find(|one| at[*one] + 1 < choices[*one].len()) else {
            return true;
        };
        at[..next].fill(0);
        at[next] += 1;
    }
}

fn head(path: &str) -> &str {
    path.split_once('/').map_or(path, |one| one.0)
}

/// Whether, with every anchor laid out one way, no path is granted more by the second.
fn covered(
    ours: &[(String, Access)],
    theirs: &[(String, Access)],
    paths: &BTreeSet<&str>,
    whereabouts: &BTreeMap<&str, Laid>,
) -> bool {
    let (ours, theirs) = (resolved(ours, whereabouts), resolved(theirs, whereabouts));
    paths.iter().copied().chain(TEMPORARY).all(|path| {
        let laid = laid(path, whereabouts);
        let mut fresh = laid.clone();
        fresh.push(FRESH.to_owned());
        [laid, fresh]
            .iter()
            .all(|at| rank(held(&ours.0, &ours.1, at)) >= rank(held(&theirs.0, &theirs.1, at)))
    })
}

fn laid(path: &str, whereabouts: &BTreeMap<&str, Laid>) -> Laid {
    let (head, rest) = path.split_once('/').unwrap_or((path, ""));
    let mut at = whereabouts.get(head).cloned().unwrap_or_default();
    if !rest.is_empty() {
        at.extend(rest.split('/').map(str::to_owned));
    }
    at
}

/// Each anchor at a fresh directory beneath what was chosen for it; None where that is a circle.
fn placed<'a>(chosen: &[(&'a str, Option<&'a str>)]) -> Option<BTreeMap<&'a str, Laid>> {
    let mut whereabouts: BTreeMap<&str, Laid> = BTreeMap::new();
    for _ in chosen {
        for (anchor, parent) in chosen {
            let above = parent.map_or("", head);
            if whereabouts.contains_key(anchor)
                || !(above.is_empty() || whereabouts.contains_key(above))
            {
                continue;
            }
            let mut at = parent.map_or_else(Vec::new, |one| laid(one, &whereabouts));
            at.push(format!("{FRESH}{anchor}"));
            whereabouts.insert(anchor, at);
        }
    }
    (whereabouts.len() == chosen.len()).then_some(whereabouts)
}

type Resolved = (Vec<(Laid, Access)>, Vec<Laid>);

/// A permission's rules laid out, and the temporary directories it writes besides.
fn resolved(rules: &[(String, Access)], whereabouts: &BTreeMap<&str, Laid>) -> Resolved {
    let rules: Vec<(Laid, Access)> = rules
        .iter()
        .map(|(path, access)| (laid(path, whereabouts), *access))
        .collect();
    let writes = held(&rules, &[], &whereabouts["."]) == Access::Write;
    let temporary = TEMPORARY.map(|one| laid(one, whereabouts));
    let granted = if writes {
        temporary.to_vec()
    } else {
        Vec::new()
    };
    (rules, granted)
}

/// How much of a path the rules and the grants allow: the last rule that matches decides, and a
/// grant as deep as it or deeper writes the path all the same.
fn held(rules: &[(Laid, Access)], granted: &[Laid], path: &[String]) -> Access {
    let matching = rules.iter().rfind(|(laid, _)| path.starts_with(laid));
    let depth = matching.map_or(0, |(laid, _)| laid.len());
    if granted
        .iter()
        .any(|one| path.starts_with(one) && one.len() >= depth)
    {
        return Access::Write;
    }
    matching.map_or(Access::None, |one| one.1)
}

/// A permission as a flow is told of it, which is how Python prints its class.
pub fn said(permission: &Permission) -> String {
    let rules: Vec<String> = permission
        .granular
        .iter()
        .map(|one| {
            let (name, value) = match one.access {
                Access::None => ("NONE", "none"),
                Access::Read => ("READ", "read"),
                Access::Write => ("WRITE", "write"),
            };
            let path = pyjson::quoted(&one.path);
            format!("Rule(path={path}, access=<Access.{name}: '{value}'>)")
        })
        .collect();
    let granular = match rules.as_slice() {
        [one] => format!("({one},)"),
        all => format!("({})", all.join(", ")),
    };
    let preset = match permission.preset {
        Preset::ReadOnly => "read-only",
        Preset::WorkspaceWrite => "workspace-write",
        Preset::DangerFullAccess => "danger-full-access",
    };
    let network = if permission.network { "True" } else { "False" };
    format!("Permission(preset='{preset}', network={network}, granular={granular})")
}

/// The same permission as a harness is held to it.
pub fn driven(permission: &Permission) -> harness::Permission {
    let granular = permission.granular.iter().map(|one| harness::Grant {
        path: one.path.clone(),
        access: match one.access {
            Access::None => harness::Access::None,
            Access::Read => harness::Access::Read,
            Access::Write => harness::Access::Write,
        },
    });
    harness::Permission {
        preset: match permission.preset {
            Preset::ReadOnly => harness::Preset::ReadOnly,
            Preset::WorkspaceWrite => harness::Preset::WorkspaceWrite,
            Preset::DangerFullAccess => harness::Preset::DangerFullAccess,
        },
        network: permission.network,
        granular: (!permission.granular.is_empty()).then(|| granular.collect()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// One held to less asks for no more by another name of a path, which the machine it is for may
    /// take for that one.
    #[test]
    fn no_more_is_asked_for_by_another_name() {
        let of = |rules: &[(&str, Access)]| Permission {
            granular: (rules.iter())
                .map(|(path, access)| Grant {
                    path: (*path).to_owned(),
                    access: *access,
                })
                .collect(),
            ..serde_json::from_value(serde_json::json!({
                "preset": "workspace-write", "network": true, "granular": [],
            }))
            .unwrap()
        };
        let wide = of(&[("./secrets", Access::None)]);
        for (path, is) in [
            ("./secrets/key", false),
            ("./Secrets/key", false),
            ("./SECRETS", false),
            ("./other", true),
        ] {
            let narrow = of(&[("./secrets", Access::None), (path, Access::Read)]);
            assert_eq!(covers(&wide, &narrow), is, "{path}");
        }
        let stra = of(&[("/srv/stra\u{df}e", Access::None)]);
        for path in [
            "/srv/STRASSE/key",
            "/System/Volumes/Data/srv/stra\u{1e9e}e",
            "/.vol/1/2",
        ] {
            let narrow = of(&[("/srv/stra\u{df}e", Access::None), (path, Access::Read)]);
            assert!(!covers(&stra, &narrow), "{path}");
        }
        // On a volume that tells cases apart, and takes either form of an accent for the other.
        let caf = of(&[("./caf\u{e9}", Access::None)]);
        let narrow = of(&[
            ("./caf\u{e9}", Access::None),
            ("./cafe\u{301}", Access::Read),
            ("./CAF\u{c9}", Access::None),
        ]);
        assert!(!covers(&caf, &narrow));
        // And where that is in a home, wherever that may be.
        let wide = [
            ("/Users/me", Access::Read),
            ("/Users/me/caf\u{e9}", Access::None),
        ];
        let more = [
            ("~/cafe\u{301}", Access::Read),
            ("/Users/me/CAF\u{c9}", Access::None),
        ];
        assert!(!covers(&of(&wide), &of(&[wide, more].concat())));
        // Its users' volume too, and one that is found in a directory of one that does not.
        let me = of(&[("/Users/me/secrets", Access::None)]);
        for path in ["/System/Volumes/Data/Users/me/secrets", "/users/me/secrets"] {
            let narrow = of(&[
                ("/Users/me/secrets", Access::None),
                (path, Access::Read),
                ("/Users/me/SECRETS", Access::None),
            ]);
            assert!(!covers(&me, &narrow), "{path}");
        }
        // By the links that each Mac has.
        for (kept, path) in [
            ("/private/tmp/k", "/tmp/k"),
            ("/tmp/k", "/private/tmp/k"),
            ("/private/var/k", "/var/k/a"),
            ("/private/etc", "/etc/k"),
        ] {
            let wide = of(&[(kept, Access::None)]);
            for access in [Access::Read, Access::Write] {
                let narrow = of(&[(kept, Access::None), (path, access)]);
                assert!(!covers(&wide, &narrow), "{path}");
            }
            let again = [(path, Access::Read), (kept, Access::None)];
            assert!(covers(&wide, &of(&again)), "{path}");
        }
        // What the wider one gives by another name is given by that, with less beside it.
        let wide = [
            ("./secrets", Access::None),
            ("./Secrets/open", Access::Read),
        ];
        let more = [&wide[..], &[("./other", Access::None)]].concat();
        assert!(covers(&of(&wide), &of(&more)));
        // What is kept by its number alone is said again, or may be given.
        let numbered = of(&[("/.vol/1/2", Access::None)]);
        let (read, kept) = (("/srv/a", Access::Read), ("/.vol/1/2", Access::None));
        assert!(!covers(&numbered, &of(&[("/srv/a", Access::Write)])));
        assert!(covers(&numbered, &of(&[read, kept])));
        assert!(!covers(&numbered, &of(&[kept, read])));
        // And nothing usual is refused: the same rules, and more of them kept.
        let usual = of(&[("~/.ssh", Access::None), ("~/Notes", Access::Write)]);
        assert!(covers(&usual, &usual));
        let less = [
            ("~/.ssh", Access::None),
            ("~/Notes", Access::Read),
            ("./Own", Access::None),
        ];
        assert!(covers(&usual, &of(&less)));
    }
}
