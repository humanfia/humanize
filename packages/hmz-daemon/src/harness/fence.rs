//! What a permission holds of a harness on another machine, where nothing there may fence it.

use std::collections::HashMap;
use std::path::{Component, Path};

use crate::wire::harness::{Access, ErrorKind, Permission, Placement, Preset};

use crate::seam::Failure;

/// Whether a directory of another machine is `/`, or may be: `~` is the home of who signs in there.
pub fn rooted(workdir: &str) -> bool {
    let mut at = Vec::new();
    for one in Path::new(workdir).components() {
        match one {
            Component::Normal(name) => at.push(name),
            Component::ParentDir => drop(at.pop()),
            _ => {}
        }
    }
    at.is_empty() || (at.len() == 1 && at[0] == "~")
}

/// Whether a permission holds something of what works at a directory of another machine, None
/// being one made there later, which is never `/`.
pub fn holds(permission: &Permission, workdir: Option<&str>) -> bool {
    let everywhere = match permission.preset {
        Preset::DangerFullAccess => Access::Write,
        // It writes where it works, which at `/` is everywhere.
        Preset::WorkspaceWrite if workdir.is_some_and(rooted) => Access::Write,
        Preset::WorkspaceWrite | Preset::ReadOnly => Access::Read,
    };
    // Of two rules for one path the later decides, and of two paths the deeper one for what is
    // below it. A path spelled in two ways is taken for two, which can only hold more.
    let mut rules = HashMap::from([("/", everywhere)]);
    let granular = permission.granular.iter().flatten();
    rules.extend(granular.map(|one| (one.path.as_str(), one.access)));
    !permission.network || rules.values().any(|one| *one != Access::Write)
}

/// A machine, as `-e` spells one.
pub fn runtime(driver: &str, provider: &str) -> String {
    match provider {
        "" => driver.to_owned(),
        provider => format!("{driver}@{provider}"),
    }
}

/// What a harness is refused with where nothing would hold it to its permission.
pub fn fenceless(harness: &str, runtime: &str) -> String {
    format!(
        "{runtime}: {harness} cannot be held to its permission there: that runtime says its \
         machines cannot fence"
    )
}

/// Refuses a harness reached through an anchor on a machine that is said to have no fence. A
/// driver is told so as well, and one of somebody else's may take no notice of it.
pub(super) fn held(harness: &str, permission: &Permission, at: &Placement) -> Result<(), Failure> {
    let bare = at.anchor.is_some() && at.unfenced == Some(true);
    if !bare || !holds(permission, Some(&at.workdir)) {
        return Ok(());
    }
    let why = fenceless(harness, &runtime(&at.driver, &at.provider));
    Err(Failure::new(ErrorKind::HarnessSandboxed.as_str(), why))
}

#[cfg(test)]
mod tests {
    use crate::wire::harness::Grant;

    use super::*;

    #[test]
    fn a_directory_that_may_be_the_root_is_told() {
        for at in ["/", "//", "/.", "/a/..", "~", "~/.", "/../"] {
            assert!(rooted(at), "{at}");
        }
        for at in ["/a", "~/a", "~nobody", "/a/../b"] {
            assert!(!rooted(at), "{at}");
        }
        let said = [runtime("ssh", "lab"), runtime("double", "")];
        assert_eq!(said, ["ssh@lab", "double"]);
    }

    #[test]
    fn a_rule_that_grants_less_than_writing_holds_something() {
        use Access::{None as Never, Read, Write};
        type Rules<'a> = &'a [(&'a str, Access)];
        let (free, own, read) = (
            Preset::DangerFullAccess,
            Preset::WorkspaceWrite,
            Preset::ReadOnly,
        );
        let table: [(Preset, &str, Rules, bool); 14] = [
            (free, "/a", &[], false),
            (free, "/a", &[("~/.ssh", Never)], true),
            (free, "/a", &[("/etc", Read)], true),
            (free, "/a", &[("/etc", Write)], false),
            (free, "/a", &[("/", Read)], true),
            (free, "/a", &[("/", Read), ("/", Write)], false),
            // The deeper path decides, whatever comes after it.
            (free, "/a", &[("/etc", Never), ("/", Write)], true),
            (free, "/a", &[("/etc", Never), ("/etc", Write)], false),
            (own, "/a", &[], true),
            (own, "/", &[], false),
            (own, "/", &[("~/.ssh", Never)], true),
            (own, "/", &[(".", Read)], true),
            (read, "/", &[], true),
            (read, "/a", &[("/", Write)], false),
        ];
        for (preset, workdir, rules, held) in table {
            let rules = rules.iter().map(|(path, access)| Grant {
                path: (*path).to_owned(),
                access: *access,
            });
            let mut permission = Permission {
                preset,
                network: true,
                granular: Some(rules.collect()),
            };
            assert_eq!(
                holds(&permission, Some(workdir)),
                held,
                "{workdir}: {permission:?}"
            );
            permission.network = false;
            assert!(holds(&permission, Some(workdir)));
        }
    }
}
