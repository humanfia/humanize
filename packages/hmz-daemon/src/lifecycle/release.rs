//! Whether there is a later release of Humanize than the one this daemon is: installed, or out.

use std::process::Stdio;
use std::str::FromStr;
use std::time::Duration;

use pep440_rs::Version;
use serde_json::Value;
use tokio::process::Command;

use crate::places::Places;
use crate::plugins;

/// Asked of an interpreter started for it: what is installed changes under one that runs.
const ASKS: &str = "from importlib.metadata import version; print(version('hmz'))";
/// How long it is given to say.
const ANSWERING: Duration = Duration::from_secs(10);
/// The release this daemon is. Under test it is one: the sources say 0.0.0, behind no other.
const OWN: &str = if cfg!(test) {
    "1.2.0"
} else {
    env!("CARGO_PKG_VERSION")
};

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
fn later(one: &str, other: &str) -> bool {
    let version = |said: &str| Version::from_str(said.trim()).ok();
    version(one)
        .zip(version(other))
        .is_some_and(|(one, other)| one > other)
}

/// The newest release this machine has heard of, where it is later than this daemon's, else "".
/// What is built from the sources, which says it is 0.0.0, is behind none.
pub fn newer(places: &Places) -> String {
    let said = std::fs::read_to_string(places.releases_json()).unwrap_or_default();
    newer_than(OWN, &said)
}

fn newer_than(own: &str, releases: &str) -> String {
    let said: Value = serde_json::from_str(releases).unwrap_or_default();
    let latest = said["latest"].as_str().unwrap_or_default();
    if own != "0.0.0" && later(latest, own) {
        return latest.to_owned();
    }
    String::new()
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

    /// openrpc.json `session.hello`, `newer`; releases.schema.json.
    #[test]
    fn a_newer_release_is_the_one_kept_where_it_is_later() {
        let kept = r#"{"latest": "1.3.0"}"#;
        assert_eq!(newer_than("1.2.0", kept), "1.3.0");
        for (own, kept) in [
            ("1.3.0", kept),
            ("0.0.0", kept),
            ("1.2.0", ""),
            ("1.2.0", "[]"),
        ] {
            assert_eq!(newer_than(own, kept), "");
        }
    }
}
