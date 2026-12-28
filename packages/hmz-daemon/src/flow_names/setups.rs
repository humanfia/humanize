//! What a workspace last ran each flow with, as `settings.toml` keeps it.

use std::path::Path;
use std::sync::LazyLock;

use regex::Regex;
use serde_json::{Map, Value, json};

use super::given::{kept_agent, respelled};
use super::known::Known;
use crate::rpc::RpcError;
use crate::store::settings::{effective_machines, restored, update_settings};

/// How an environment is spelled now, as `spelling` of the settings says it.
const SPELLING: i64 = 2;

/// What a flow is set up with, everything of it checked.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct Setup {
    /// The agent of each role as `-a` spells it, or a list of them.
    pub agents: Map<String, Value>,
    /// What is None here is left as it was kept.
    pub envs: Option<Map<String, Value>>,
    pub params: Option<Map<String, Value>>,
    pub budget: Map<String, Value>,
    pub profile_flow: bool,
    pub profile_environment: bool,
    /// The backup targets, or None for those kept, or else the defaults.
    pub backup: Option<Vec<String>>,
}

/// The flow a workspace was last set up to run, or "".
pub fn flow(settings: &Value, workspace: &Path) -> String {
    let said = &settings["workspaces"][workspace.to_string_lossy().as_ref()]["flow"];
    said.as_str().unwrap_or("").to_owned()
}

/// What a workspace runs a flow with, every field empty for one it never ran.
pub fn remembered(known: &dyn Known, settings: &Value, workspace: &Path, flow: &str) -> Value {
    let entry = &settings["workspaces"][workspace.to_string_lossy().as_ref()]["flows"][flow];
    json!({
        "agents": agents(known, entry),
        "envs": envs(settings, entry),
        "params": table(&entry["params"]),
        "budget": table(&entry["budget"]),
        "profile_flow": entry["profile_flow"] == true,
        "profile_environment": entry["profile_environment"] == true,
        "backup": backup(entry),
    })
}

fn table(said: &Value) -> Map<String, Value> {
    said.as_object().cloned().unwrap_or_default()
}

/// The agent of each role, or none at all where any of them is no agent.
fn agents(known: &dyn Known, entry: &Value) -> Map<String, Value> {
    let read = |one: &Value| kept_agent(known, one.as_str()?).map(Value::String);
    let each = table(&entry["agents"]).into_iter().map(|(role, said)| {
        let said = match said.as_array() {
            Some(all) => Value::Array(all.iter().map(read).collect::<Option<_>>()?),
            None => read(&said)?,
        };
        Some((role, said))
    });
    each.collect::<Option<_>>().unwrap_or_default()
}

fn envs(settings: &Value, entry: &Value) -> Map<String, Value> {
    let held = table(&entry["envs"]);
    if held.values().all(Value::is_string) {
        spelled(settings, held)
    } else {
        Map::new()
    }
}

/// Environments as `-e` spells them now, whichever way the settings were written.
fn spelled(settings: &Value, held: Map<String, Value>) -> Map<String, Value> {
    if settings["spelling"].as_i64() == Some(SPELLING) {
        return held;
    }
    let machines = effective_machines(settings);
    let is_saved = |driver: &str, name: &str| {
        machines
            .get(driver)
            .is_some_and(|all| all.contains_key(name))
    };
    let each = held.into_iter().map(|(role, said)| match said.as_str() {
        Some(spec) => (role, json!(respelled(spec, &is_saved))),
        None => (role, said),
    });
    each.collect()
}

/// Spells every environment kept as one is now, and says so of the file: what is written next
/// is not to be read as spelled before.
fn respell(settings: &mut Value) {
    if settings["spelling"].as_i64() == Some(SPELLING) {
        return;
    }
    let was = settings.clone();
    let places = settings["workspaces"].as_object_mut().into_iter().flatten();
    for (_, place) in places {
        let flows = place.get_mut("flows").and_then(Value::as_object_mut);
        for (_, flow) in flows.into_iter().flatten() {
            if let Some(envs) = flow.get_mut("envs").and_then(Value::as_object_mut) {
                *envs = spelled(&was, std::mem::take(envs));
            }
        }
    }
    settings["spelling"] = json!(SPELLING);
}

fn backup(entry: &Value) -> Option<Vec<String>> {
    let named = entry["backup"].as_array()?.iter();
    let named = named.map(|one| one.as_str().map_or_else(|| one.to_string(), str::to_owned));
    Some(named.collect())
}

/// Writes down what a workspace runs a flow with, and that it is the flow it runs.
pub async fn remember(
    at: &Path,
    workspace: &Path,
    flow: &str,
    setup: Setup,
) -> Result<(), RpcError> {
    let (workspace, flow) = (workspace.to_owned(), flow.to_owned());
    update_settings(at, move |settings| {
        respell(settings);
        let mine = within(within(settings, "workspaces"), &workspace.to_string_lossy());
        mine["flow"] = json!(flow);
        let flows = within(mine, "flows");
        let was = flows.get(&flow).cloned().unwrap_or_default();
        let kept = |given: Option<Map<String, Value>>, name: &str| {
            given.unwrap_or_else(|| table(&was[name]))
        };
        let mut said = Map::from_iter([("agents".to_owned(), Value::Object(setup.agents))]);
        for (name, one) in [
            ("envs", kept(setup.envs, "envs")),
            ("params", kept(setup.params, "params")),
            ("budget", setup.budget),
        ] {
            if !one.is_empty() {
                let one = restored(Value::Object(one), &was[name]);
                said.insert(name.to_owned(), one);
            }
        }
        for (name, is_on) in [
            ("profile_flow", setup.profile_flow),
            ("profile_environment", setup.profile_environment),
        ] {
            if is_on {
                said.insert(name.to_owned(), json!(true));
            }
        }
        if let Some(mut named) = setup.backup.or_else(|| backup(&was)) {
            let mut seen = std::collections::HashSet::new();
            named.retain(|one| seen.insert(one.clone()));
            said.insert("backup".to_owned(), json!(named));
        }
        flows[&flow] = Value::Object(said);
        Ok(())
    })
    .await
}

/// A table of the settings by name, made where there is none.
fn within<'a>(said: &'a mut Value, name: &str) -> &'a mut Value {
    let one = &mut said[name];
    if !one.is_object() {
        *one = json!({});
    }
    one
}

/// The names of the backup targets there are, each entry that is no target left out.
pub fn targets(settings: &Value) -> Vec<String> {
    static NAMED: LazyLock<Regex> =
        LazyLock::new(|| Regex::new("^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$").expect("a pattern"));
    let is_policy = |one: &Value| {
        ["session", "interval", "end"]
            .map(Value::from)
            .contains(one)
    };
    let all = settings["backup"]["targets"].as_array();
    let named = all.into_iter().flatten().filter_map(|one| {
        let name = one["name"].as_str().filter(|name| NAMED.is_match(name))?;
        let has_url = !one["url"].as_str().unwrap_or("").trim().is_empty();
        let policies = one["policies"]
            .as_array()
            .is_none_or(|all| all.iter().all(is_policy));
        let every = one
            .get("every")
            .is_none_or(|one| one.as_u64().is_some_and(|one| one > 0));
        (has_url && policies && every).then(|| name.to_owned())
    });
    named.collect()
}

/// A budget as it is kept: every limit, and its duration as ISO 8601 has one. One whose duration
/// is none is left as it was said, for a start with it to be refused.
pub fn budget(said: &Map<String, Value>) -> Map<String, Value> {
    if said.is_empty() {
        return Map::new();
    }
    let duration = match said.get("duration") {
        None | Some(Value::Null) => Value::Null,
        Some(said_of) => match microseconds(said_of) {
            Some(one) => Value::String(iso(one)),
            None => return said.clone(),
        },
    };
    let unset = [
        ("cost", Value::Null),
        ("output_tokens", Value::Null),
        ("graceful", json!(true)),
    ];
    let mut kept: Map<String, Value> = unset
        .into_iter()
        .map(|(name, one)| (name.to_owned(), one))
        .collect();
    kept.extend(said.clone());
    kept.insert("duration".to_owned(), duration);
    kept
}

const SECOND: i128 = 1_000_000;
const DAY: i128 = 86_400 * SECOND;
/// The most days a duration may be, and the days of a year and of a month of one.
const MOST: i128 = 999_999_999;
const YEAR: i128 = 365;
const MONTH: i128 = 30;

/// A duration in seconds, in ISO 8601 or as a clock tells one.
fn microseconds(said: &Value) -> Option<i128> {
    let number = said.as_f64().or(said.as_bool().map(f64::from));
    let read = match (number, said) {
        (Some(one), _) if one.abs() < (MOST + 1) as f64 * 86_400.0 => {
            let whole = one.trunc() as i128;
            whole * SECOND + ((one - one.trunc()) * SECOND as f64).round() as i128
        }
        (None, Value::String(text)) => written(text)?,
        _ => return None,
    };
    (read.unsigned_abs() < (MOST as u128 + 1) * DAY as u128).then_some(read)
}

fn written(said: &str) -> Option<i128> {
    static ISO: LazyLock<Regex> = LazyLock::new(|| {
        let days = r"(?:(\d+)Y)?(?:(\d+)M)?(?:(\d+)W)?(?:(\d+)D)?";
        let clock = r"(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)(?:\.(\d+))?S)?)?";
        Regex::new(&format!("^([+-]?)P{days}{clock}$")).expect("a pattern")
    });
    static CLOCK: LazyLock<Regex> = LazyLock::new(|| {
        let clock = r"(\d{2}):([0-5]\d):([0-5]\d)(?:\.(\d{1,6}))?";
        Regex::new(&format!("^([+-]?)()()()(){clock}$")).expect("a pattern")
    });
    let found = ISO
        .captures(said)
        .filter(|_| !said.ends_with(['P', 'T']))
        .or_else(|| CLOCK.captures(said))?;
    let part = |at: usize| match found.get(at).map_or("", |one| one.as_str()) {
        "" => Some(0),
        digits => digits.parse::<i128>().ok(),
    };
    let days = [(2, YEAR), (3, MONTH), (4, 7), (5, 1)];
    let mut whole = 0_i128;
    for (at, each) in days {
        whole = whole.checked_add(part(at)?.checked_mul(each * DAY)?)?;
    }
    for (at, each) in [(6, 3600), (7, 60), (8, 1)] {
        whole = whole.checked_add(part(at)?.checked_mul(each * SECOND)?)?;
    }
    let fraction = found.get(9).map_or("", |one| one.as_str());
    let fraction: f64 = format!("0.{fraction}0").parse().ok()?;
    whole = whole.checked_add((fraction * SECOND as f64).round() as i128)?;
    Some(if &found[1] == "-" { -whole } else { whole })
}

fn iso(duration: i128) -> String {
    let sign = if duration < 0 { "-" } else { "" };
    let whole = duration.unsigned_abs() as i128;
    let (days, rest) = (whole / DAY, whole % DAY);
    let (seconds, fraction) = (rest / SECOND, rest % SECOND);
    let part = |many: i128, unit: char| match many {
        0 => String::new(),
        many => format!("{many}{unit}"),
    };
    let mut said = format!(
        "{sign}P{}{}",
        part(days / YEAR, 'Y'),
        part(days % YEAR, 'D')
    );
    if rest == 0 && days > 0 {
        return said;
    }
    said += &format!(
        "T{}{}",
        part(seconds / 3600, 'H'),
        part(seconds % 3600 / 60, 'M')
    );
    if fraction > 0 {
        let fraction = format!("{fraction:06}");
        said += &format!("{}.{}S", seconds % 60, fraction.trim_end_matches('0'));
    } else if rest == 0 || seconds % 60 > 0 {
        said += &format!("{}S", seconds % 60);
    }
    said
}
