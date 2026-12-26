//! Whether the release of Humanize that is installed is later than the one this daemon is.

use std::process::Stdio;
use std::str::FromStr;
use std::time::Duration;

use pep440_rs::Version;
use tokio::process::Command;

use crate::plugins;

/// Asked of an interpreter started for it: what is installed changes under one that runs.
const ASKS: &str = "from importlib.metadata import version; print(version('hmz'))";
/// How long it is given to say.
const ANSWERING: Duration = Duration::from_secs(10);

/// Whether the release installed is later than this one; not where nothing says which it is.
pub async fn later_installed() -> bool {
    let python = tokio::task::spawn_blocking(plugins::python).await;
    let Ok(Ok(python)) = python else {
        return false;
    };
    let mut command = Command::new(python.program);
    command.args(["-Pc", ASKS]).kill_on_drop(true);
    command.stdin(Stdio::null()).stderr(Stdio::null());
    match tokio::time::timeout(ANSWERING, command.output()).await {
        Ok(Ok(said)) => is_later(&String::from_utf8_lossy(&said.stdout)),
        _ => false,
    }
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
