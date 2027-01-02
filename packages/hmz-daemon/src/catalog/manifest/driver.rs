//! What the `[driver]` table of an `hmz.toml` may say of an environment or a harness.

use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Value as Json, json};
use toml::Value;

use super::checked::{Checked, choice};
use super::{pattern, pattern_of, pointed, within};
use crate::catalog::names::quoted;
use crate::plugins::Kind;
use crate::store::settings::toml_to_json;

pub const AGENT_MIXINS: [&str; 11] = [
    "fork-in-place",
    "fork",
    "blocking-pre-tool-use-hook",
    "goal-command",
    "loop-command",
    "memory",
    "steering",
    "permission-request-hook",
    "subagent-start-hook",
    "subagent-stop-hook",
    "ask-user-hook",
];

const ENV_MIXINS: [&str; 4] = ["cpu", "memory", "gpu", "image"];

/// Reads the `[driver]` of a driver, given back as it was written.
pub fn read(top: &mut Checked, kind: Kind, program: bool, id: &str) -> Json {
    static ALIAS: LazyLock<Regex> = LazyLock::new(|| pattern_of(r"[a-z][a-z0-9-]*"));
    let env = kind == Kind::Env;
    if program && !top.table.contains_key("driver") {
        return json!({});
    }
    let what = if env { "Driver" } else { "HarnessDriverTable" };
    let Some(table) = within(top, "driver", what) else {
        return json!({});
    };
    let mut driver = Checked {
        table,
        at: "driver.",
        faults: top.faults,
    };
    let before = driver.faults.count();
    if !program {
        let held = driver.faults.count();
        let object = driver.required("object");
        if driver.faults.count() == held && !pointed(&object, !env) {
            let as_is = if env {
                "docker_driver:DockerDriver"
            } else {
                "claude_harness:Claude"
            };
            let why = format!(
                "{} is not <module>:<object>, as {as_is} is",
                quoted(&object)
            );
            driver.wrong("object", why);
        }
    }
    if env {
        let mixin = |one: &str| {
            let all = ENV_MIXINS.join(", ");
            let why = format!("{} is not an env mixin: one of {all}", quoted(one));
            ENV_MIXINS.contains(&one).then_some(()).ok_or(why)
        };
        driver.distinct("env-mixins", "env-mixins names a mixin twice", mixin);
        driver.one_of("pool", &["accelerated", "compute", "none"]);
        driver.flag("here-default");
        driver.flag("standing");
        let wrong = driver
            .text("address")
            .and_then(|said| Some((pattern::problem(&said)?, said)));
        if let Some((why, said)) = wrong {
            let said = quoted(&said);
            driver.wrong("address", format!("{said} is no regular expression: {why}"));
        }
        if program {
            driver.no_other(&["env-mixins", "pool", "here-default", "standing", "address"]);
        }
    } else {
        let alias = |one: &str| {
            let why = format!("{} is not a harness alias: [a-z][a-z0-9-]*", quoted(one));
            ALIAS.is_match(one).then_some(()).ok_or(why)
        };
        let aliases = driver.distinct("aliases", "aliases names one name twice", alias);
        let mixin = |one: &str| {
            let all = AGENT_MIXINS.join(", ");
            let why = format!("{} is not an agent mixin: one of {all}", quoted(one));
            AGENT_MIXINS.contains(&one).then_some(()).ok_or(why)
        };
        driver.distinct("agent-mixins", "agent-mixins names a mixin twice", mixin);
        let modes = reflective(&mut driver);
        let environment = driver.flag("environment");
        driver.count("order");
        if program {
            driver.no_other(&[
                "aliases",
                "agent-mixins",
                "reflective",
                "environment",
                "order",
            ]);
        }
        let shell = modes.is_some_and(|modes| modes.iter().any(|one| one == "cli"));
        if driver.faults.count() == before {
            if environment == Some(false) && shell {
                let why =
                    "reflective names cli, and a driver with environment = false has no shell";
                driver.faults.add("driver", why);
            } else if before == 0 && aliases.is_some_and(|all| all.iter().any(|one| one == id)) {
                let why = format!("aliases names {id}, which is its id already");
                driver.faults.add("", why);
            }
        }
    }
    toml_to_json(Value::Table(table.clone()))
}

/// The modes of a reflective tool a harness driver names, none twice.
fn reflective(driver: &mut Checked) -> Option<Vec<String>> {
    const MODES: [&str; 2] = ["cli", "mcp"];
    let held = driver.words("reflective")?;
    let mut fine = true;
    for (at, one) in held.iter().enumerate() {
        if !MODES.contains(&one.as_str()) {
            driver.wrong(&format!("reflective.{at}"), choice(&MODES));
            fine = false;
        }
    }
    if fine && (1..held.len()).any(|at| held[..at].contains(&held[at])) {
        driver.wrong("reflective", "reflective names a mode twice");
        fine = false;
    }
    fine.then_some(held)
}
