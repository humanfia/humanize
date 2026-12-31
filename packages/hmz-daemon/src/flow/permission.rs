//! Whether one permission grants all another does, wherever its anchors turn out to be.

use std::collections::{BTreeMap, BTreeSet};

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

/// Whether `wide` grants at least what `narrow` does, at every path and on the network.
pub fn covers(wide: &Permission, narrow: &Permission) -> bool {
    if narrow.network && !wide.network {
        return false;
    }
    let (ours, theirs) = (rules(wide), rules(narrow));
    if ours == theirs {
        return true;
    }
    let paths: BTreeSet<&str> = ours
        .iter()
        .chain(&theirs)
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
            && !covered(&ours, &theirs, &paths, &whereabouts)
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
