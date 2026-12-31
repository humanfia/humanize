//! Which releases of Humanize there are here, and whether one is later than this daemon.

use std::fs;
use std::path::Path;
use std::process::Stdio;
use std::str::FromStr;
use std::time::Duration;

use pep440_rs::Version;
use tokio::process::Command;

use crate::envs::is_program;
use crate::places::Places;

/// The version of the release installed from an index, and nothing for one from anywhere else, which
/// says where in a `direct_url.json` (PEP 610).
const ASKS_INDEX: &str = "\
from importlib.metadata import distribution
hmz = distribution('hmz')
if hmz.read_text('direct_url.json') is None:
    print(hmz.version)";
/// How long it is given to say.
const ANSWERING: Duration = Duration::from_secs(10);

/// Whether there is an `hmz-daemon` of a later release than this one among the programs of this
/// machine, which a client put there: a directory for each version.
pub async fn later_installed() -> bool {
    let looks = || {
        let all = fs::read_dir(Places::resolve().ok()?.programs_dir()).ok()?;
        all.flatten().find(|one| {
            let is_later = one.file_name().to_str().is_some_and(is_later);
            is_later && is_program(&one.path().join("hmz-daemon"))
        })
    };
    let found = tokio::task::spawn_blocking(looks).await;
    found.is_ok_and(|found| found.is_some())
}

/// The version of the `hmz` a Python has from an index, or None for one from anywhere else.
pub async fn of_an_index(python: &Path) -> Option<String> {
    let said = asks(python, ASKS_INDEX).await?;
    Some(said.trim().to_owned()).filter(|said| !said.is_empty())
}

/// What an interpreter prints, or None where it is not to be had in time.
async fn asks(python: &Path, what: &str) -> Option<String> {
    let mut command = Command::new(python);
    // Which keeps nothing it compiles.
    command.args(["-BPc", what]).kill_on_drop(true);
    command.stdin(Stdio::null()).stderr(Stdio::null());
    let said = tokio::time::timeout(ANSWERING, command.output()).await;
    let said = said.ok()?.ok()?;
    Some(String::from_utf8_lossy(&said.stdout).into_owned())
}

fn is_later(installed: &str) -> bool {
    later(installed, env!("CARGO_PKG_VERSION"))
}

/// Whether one release is later than another, by PEP 440; not where either is no version.
pub fn later(one: &str, other: &str) -> bool {
    let version = |said: &str| Version::from_str(said.trim()).ok();
    version(one)
        .zip(version(other))
        .is_some_and(|(one, other)| one > other)
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::PermissionsExt;

    use super::*;

    /// A release says no `direct_url.json`, and another package of Humanize's is not the release.
    #[tokio::test]
    async fn a_release_is_of_an_index_where_it_says_no_other_place() {
        let root = tempfile::tempdir().unwrap();
        let (python, site) = (root.path().join("python3"), root.path().join("site"));
        let text = format!(
            "#!/bin/sh\nunset PYTHONDONTWRITEBYTECODE\n\
             PYTHONPYCACHEPREFIX='{}' PYTHONPATH='{}' exec python3 -S \"$@\"\n",
            root.path().join("kept").display(),
            site.display()
        );
        fs::write(&python, text).unwrap();
        fs::set_permissions(&python, fs::Permissions::from_mode(0o755)).unwrap();
        let installs = |name: &str| {
            let at = site.join(format!("{name}-1.2.3.dist-info"));
            fs::create_dir_all(&at).unwrap();
            let said = format!("Metadata-Version: 2.1\nName: {name}\nVersion: 1.2.3\n");
            fs::write(at.join("METADATA"), said).unwrap();
            at
        };
        installs("hmz_drivers");
        assert_eq!(of_an_index(&python).await, None);
        let at = installs("hmz");
        assert_eq!(of_an_index(&python).await.as_deref(), Some("1.2.3"));
        fs::write(at.join("direct_url.json"), "{}").unwrap();
        assert_eq!(of_an_index(&python).await, None);
        // effects.yaml: nothing beside any module, so none of what Python compiled for it.
        assert!(!root.path().join("kept").exists());
    }

    #[test]
    fn releases_are_ordered_as_python_orders_them() {
        for (one, other) in [
            ("1.2.0", "1.2.0rc1"),
            ("1.10.0", "1.9.0"),
            ("1.2.0-rc.2", "1.2.0rc1"),
        ] {
            assert!(later(one, other) && !later(other, one), "{one} {other}");
        }
        for one in ["", "none", "1.2.0"] {
            assert!(!later(one, "1.2.0") && !later("1.2.0", "one"));
        }
    }
}
