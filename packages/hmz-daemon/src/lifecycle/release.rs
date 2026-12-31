//! Which releases of Humanize there are here, and whether one is later than this daemon.

use std::fs;
use std::str::FromStr;

use pep440_rs::Version;

use crate::envs::is_program;
use crate::places::Places;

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
    use super::*;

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
