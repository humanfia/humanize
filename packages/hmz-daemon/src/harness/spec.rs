//! An agent as `-a` spells one: `<harness>[@<account>]/<model>[:<effort>]`.

use std::sync::LazyLock;

use regex::Regex;

use crate::epic::Agent;

/// The written form of no effort at all: the harness's own default.
pub const AUTO: &str = "auto";

/// One agent, read.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Spec {
    pub harness: String,
    /// The account, or "" for this machine's own.
    pub provider: String,
    pub model: String,
    /// "" for the harness's own default.
    pub effort: String,
}

/// What follows the harness, split into its model and its effort, which a word after the last
/// `:` alone is: a model may hold slashes and colons of its own.
pub fn parted(said: &str) -> (&str, &str) {
    static EFFORT: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[A-Za-z]+(?:[-_ ][A-Za-z]+)*$").expect("a pattern"));
    match said.rsplit_once(':') {
        Some((model, effort)) if effort.trim().is_empty() || EFFORT.is_match(effort.trim()) => {
            (model, effort.trim())
        }
        _ => (said, ""),
    }
}

impl Spec {
    /// Reads one, `known` saying whether there is a harness of a name and why not where one is
    /// there and broken.
    pub fn read(said: &str, known: &dyn Fn(&str) -> Result<bool, String>) -> Result<Self, String> {
        const SHAPE: &str = "expected [NAME=]CLI[@PROVIDER]/MODEL[:EFFORT]";
        // A comma inside brackets is a model's own: `gemini[context=1m,fast=false]`.
        static BRACKETED: LazyLock<Regex> =
            LazyLock::new(|| Regex::new(r"\[[^\]]*\]").expect("a pattern"));
        if BRACKETED.replace_all(said, "").contains(',') {
            return Err("expected one agent: a `,` separates several, each read on its own".into());
        }
        let (cli, rest) = said.split_once('/').unwrap_or((said, ""));
        let (model, effort) = parted(rest);
        let (harness, provider) = match cli.split_once('@') {
            Some((_, provider)) if provider.trim().is_empty() => {
                return Err(
                    "expected an account after @, as in claude@deepseek/MODEL:EFFORT".into(),
                );
            }
            Some((harness, provider)) => (harness.trim(), provider.trim()),
            None => (cli.trim(), ""),
        };
        if harness.is_empty() {
            return Err(SHAPE.to_owned());
        }
        let mut found = known(harness)?;
        // With no slash, one there is with an effort after it is missing its model.
        if !found
            && !said.contains('/')
            && let Some((named, _)) = harness.split_once(':')
        {
            // One that cannot be used is there too, and is not what is wrong first.
            found = known(named.trim()).unwrap_or(true);
        }
        if !found {
            let harness = crate::wire::pyjson::quoted(harness);
            return Err(format!(
                "unknown CLI {harness}; see the CLI reference for supported names"
            ));
        }
        if model.trim().is_empty() {
            return Err(format!("missing model; {SHAPE}"));
        }
        Ok(Self {
            harness: harness.to_owned(),
            provider: provider.to_owned(),
            model: model.trim().to_owned(),
            effort: if effort == AUTO { "" } else { effort }.to_owned(),
        })
    }

    /// The agent as a record writes it down.
    pub fn recorded(&self, role: &str, name: &str) -> Agent {
        let effort = if self.effort.is_empty() {
            AUTO
        } else {
            &self.effort
        };
        Agent {
            role: role.to_owned(),
            backend: self.harness.clone(),
            model: self.model.clone(),
            effort: effort.to_owned(),
            provider: self.provider.clone(),
            name: name.to_owned(),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What the Python `backends.read` answered for the same words.
    #[test]
    fn agents_are_read_as_they_are_spelled() {
        let read = |said: &str| {
            let known = |name: &str| Ok(["claude", "codex"].contains(&name));
            let said = Spec::read(said, &known);
            said.map(|one| one.recorded("a", "").spec())
        };
        for (said, spelled) in [
            ("claude/m", "claude/m:auto"),
            ("claude/m:high", "claude/m:high"),
            ("claude/m:auto", "claude/m:auto"),
            ("codex/a:b/c:max", "codex/a:b/c:max"),
            (" claude /x ", "claude/x:auto"),
            ("claude/a/b:c:low", "claude/a/b:c:low"),
            ("claude/m:", "claude/m:auto"),
            ("claude/m:Weird X", "claude/m:Weird X"),
            ("claude@work/m[a=1,b=2]", "claude@work/m[a=1,b=2]:auto"),
        ] {
            assert_eq!(read(said).as_deref(), Ok(spelled));
        }
        let missing = "missing model; expected [NAME=]CLI[@PROVIDER]/MODEL[:EFFORT]";
        for (said, why) in [
            ("claude", missing),
            ("claude/", missing),
            ("claude:high", missing),
            (
                "nope/x",
                "unknown CLI 'nope'; see the CLI reference for supported names",
            ),
            (
                "claude@/x",
                "expected an account after @, as in claude@deepseek/MODEL:EFFORT",
            ),
            (
                "claude/m[a=1,",
                "expected one agent: a `,` separates several, each read on its own",
            ),
            (
                "a,claude/x",
                "expected one agent: a `,` separates several, each read on its own",
            ),
            ("", "expected [NAME=]CLI[@PROVIDER]/MODEL[:EFFORT]"),
        ] {
            assert_eq!(read(said).unwrap_err(), why);
        }
    }
}
