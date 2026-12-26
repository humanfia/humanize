//! Environments a run wrote down before an `@` named a provider alone, as `-e` spells them now.

use crate::places::Places;
use crate::store::settings::{effective_machines, read_settings_json};

/// The drivers there were then.
const DRIVERS: [&str; 5] = ["ssh", "docker", "swarm", "apple-container", "slurm"];

/// One `<role>=<env>`.
pub(super) fn respelled(places: &Places, said: &str) -> String {
    match said.split_once('=') {
        Some((role, spec)) => {
            let saved = |driver: &str, name: &str| {
                let held = read_settings_json(&places.settings_toml()).ok();
                let held = held.map(|held| effective_machines(&held));
                held.is_some_and(|held| held.get(driver).is_some_and(|one| one.contains_key(name)))
            };
            format!("{role}={}", current(spec, saved))
        }
        None => said.to_owned(),
    }
}

/// What followed `=`, which turns on whether a machine is saved under the name it says.
fn current(spec: &str, saved: impl Fn(&str, &str) -> bool) -> String {
    let said = spec.trim();
    let Some(cut) = said
        .find(['@', '/'])
        .filter(|at| said[*at..].starts_with('@'))
    else {
        return spec.to_owned();
    };
    let driver = said[..cut].trim();
    let rest = &said[cut + 1..];
    let (provider, at) = rest.split_at(rest.find('/').unwrap_or(rest.len()));
    let provider = provider.trim();
    if driver == "local" && provider.is_empty() && !at.is_empty() {
        return format!("{driver}{at}");
    }
    let named = !provider.is_empty() && !provider.starts_with('[');
    if !DRIVERS.contains(&driver) || !named || saved(driver, provider) {
        return spec.to_owned();
    }
    match (driver, provider) {
        ("ssh", _) => format!("{driver}@[{provider}]{at}"),
        (_, "local") => format!("{driver}{at}"),
        _ => spec.to_owned(),
    }
}

#[cfg(test)]
mod tests {
    use super::current;

    #[test]
    fn an_at_names_what_is_saved_or_a_host() {
        let saved = |driver: &str, name: &str| (driver, name) == ("ssh", "gpu");
        for (said, now) in [
            ("ssh@gpu/x", "ssh@gpu/x"),
            ("ssh@me@box/x", "ssh@[me@box]/x"),
            ("ssh@[box]/x", "ssh@[box]/x"),
            ("ssh/x@y", "ssh/x@y"),
            ("docker@local/x", "docker/x"),
            ("docker@other/x", "docker@other/x"),
            ("local@/x", "local/x"),
            ("local@", "local@"),
            ("made@box/x", "made@box/x"),
            ("plain", "plain"),
        ] {
            assert_eq!(current(said, saved), now, "{said}");
        }
    }
}
