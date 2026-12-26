//! What a permission holds of a harness on another machine, where nothing there may fence it.

use std::path::{Component, Path};

use hmz_wire::harness::{ErrorKind, Permission, Placement, Preset};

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
    let held = match permission.preset {
        Preset::DangerFullAccess => false,
        // It writes where it works, which at `/` is everywhere.
        Preset::WorkspaceWrite => !workdir.is_some_and(rooted),
        Preset::ReadOnly => true,
    };
    held || !permission.network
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
}
