//! What Humanize's own drivers are called, for where no Python is there to read their manifests
//! with: a name of one of them is then refused for that, and not as one nobody knows.

use super::{Kind, python, waited};

/// Every id and alias of its harness drivers.
const HARNESSES: [&str; 30] = [
    "acp",
    "agy",
    "antigravity",
    "claude",
    "claude-code",
    "codex",
    "cursor-agent",
    "cursor-cli",
    "deepseek-harness",
    "devin",
    "devin-cli",
    "dsh",
    "grok",
    "grok-build",
    "grokbuild",
    "kimi",
    "kimi-code",
    "litellm",
    "mcode",
    "mimo",
    "mimo-code",
    "mimocode",
    "minimax",
    "minimax-code",
    "oh-my-pi",
    "omp",
    "opencode",
    "pi",
    "qwen",
    "qwen-code",
];
/// Every id of its env drivers.
const ENVS: [&str; 6] = [
    "apple-container",
    "docker",
    "local",
    "slurm",
    "ssh",
    "swarm",
];

/// Why a driver of Humanize's own is not found by its name: there is no Python with them, and
/// which were tried. None for any other name, and where there is one.
pub fn lacks(kind: Kind, name: &str) -> Option<String> {
    let names: &[&str] = match kind {
        Kind::Harness => &HARNESSES,
        Kind::Env => &ENVS,
        Kind::Flow => &[],
    };
    names.contains(&name).then(|| waited(|| python().err()))?
}

/// Humanize's own env drivers where no Python has them, by id, and why they are not there. None
/// where one has.
pub fn missing_envs() -> Option<(&'static [&'static str], String)> {
    waited(|| python().err()).map(|why| (&ENVS[..], why))
}

#[cfg(test)]
mod tests {
    use std::path::Path;

    use super::*;
    use crate::plugins::load_manifest;

    /// The names are those the manifests in the sources give.
    #[test]
    fn every_name_of_its_own_drivers_is_known() {
        let own = Path::new(env!("CARGO_MANIFEST_DIR")).join("../hmz-drivers/src/hmz");
        for (kind, dir, held) in [
            (Kind::Harness, "harnessdrivers", &HARNESSES[..]),
            (Kind::Env, "envdrivers", &ENVS[..]),
        ] {
            let all = std::fs::read_dir(own.join(dir).join("builtin")).unwrap();
            let all = all.map(|one| one.unwrap().path());
            let read = all.filter_map(|at| load_manifest(&at, kind).ok());
            let names = read.flat_map(|one| {
                let names = one.names().into_iter().map(str::to_owned);
                names.collect::<Vec<_>>()
            });
            let mut names: Vec<_> = names.collect();
            names.sort_unstable();
            assert_eq!(names, held, "{dir}");
        }
    }
}
