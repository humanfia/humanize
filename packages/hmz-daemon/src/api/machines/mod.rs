//! `machines.*`: the machines environments may be put on, and what their drivers say of them.
//! `runtimes.*` is the same under its earlier name, which has no `auto`.

mod asking;
mod known;

use std::collections::BTreeMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use hmz_wire::env::{Capability, Check, ConfigSchema, DriverInfo, method};
use serde::Deserialize;
use serde_json::{Map, Value, json};
use sysinfo::{MemoryRefreshKind, RefreshKind, System};

use self::asking::Asking;
use self::known::Known;
use super::workspace;
use super::{Ask, DaemonApp};
use crate::plugins::finding::project;
use crate::plugins::{DiscoveredPlugin, Kind, discover_plugins, lacks, missing_envs};
use crate::rpc::{RpcError, RpcResult};
use crate::store::machines::{self, Machine, is_own};
use crate::store::settings;

methods! {
    "machines.list" => list,
    "machines.drivers" => drivers,
    "machines.set" => set,
    "machines.remove" => remove,
    "machines.check" => check,
    "machines.discover" => discover,
}

/// How long a driver is given to say what it is, or what a machine has.
const ANSWERING: Duration = Duration::from_secs(30);
/// How long past that is waited, for a driver that keeps to the time itself.
const PAST: Duration = Duration::from_secs(5);

/// What a driver answers, or that it does not in the time it is given.
async fn in_time<T>(
    limit: Duration,
    asked: impl Future<Output = Result<T, String>>,
) -> Result<T, String> {
    let slow = |_| Err(format!("it did not answer within {}s", ANSWERING.as_secs()));
    tokio::time::timeout(limit, asked)
        .await
        .unwrap_or_else(slow)
}

pub async fn list(ask: Ask) -> RpcResult {
    Ok(listed(&ask.app, ask.method.starts_with("runtimes.")))
}

/// Every machine saved, and this one, which is none of them.
fn listed(app: &DaemonApp, earlier: bool) -> Value {
    let held = settings::read(&app.places.settings_toml());
    let mut saved: Vec<Value> = machines::all(&held).iter().map(Machine::held).collect();
    if !earlier {
        return json!({ "local": local(), "machines": saved });
    }
    for one in saved.iter_mut().filter_map(Value::as_object_mut) {
        one.shift_remove("auto");
    }
    json!({ "local": local(), "runtimes": saved })
}

fn local() -> Value {
    // SAFETY: plain system calls, the first filling a buffer of its own type.
    let (named, cpus) = unsafe {
        let mut named: libc::utsname = std::mem::zeroed();
        libc::uname(&mut named);
        (named, libc::sysconf(libc::_SC_NPROCESSORS_ONLN))
    };
    // SAFETY: each is ended by a zero, as they were filled or made.
    let text = |field: &[libc::c_char]| unsafe {
        let said = std::ffi::CStr::from_ptr(field.as_ptr());
        said.to_string_lossy().into_owned()
    };
    let memory = RefreshKind::nothing().with_memory(MemoryRefreshKind::nothing().with_ram());
    json!({
        "host": text(&named.nodename),
        "system": text(&named.sysname),
        "machine": text(&named.machine),
        "cpus": cpus.max(0),
        "memory": System::new_with_specifics(memory).map_or(0, |one| one.total_memory()),
    })
}

/// The workspace a call is of, which is the home directory where it names none.
fn within(ask: &Ask) -> Result<PathBuf, RpcError> {
    let said = ask.said("workspace").filter(|one| !one.is_empty());
    let at = workspace::absolute(said.unwrap_or("~"))?;
    Ok(workspace::resolved(&at).into())
}

/// The env drivers a machine may be of: every one but this machine's own.
fn found(app: &DaemonApp) -> BTreeMap<String, DiscoveredPlugin> {
    let mut found = discover_plugins(&app.places, Kind::Env);
    found.remove("local");
    found
}

pub async fn drivers(ask: Ask) -> RpcResult {
    within(&ask)?;
    let found = found(&ask.app);
    let (names, why) = missing_envs().unwrap_or_default();
    let missing = names
        .iter()
        .filter(|id| **id != "local" && !found.contains_key(**id));
    let mut said: Vec<Value> = missing.map(|id| unread(id, &why)).collect();
    let known = ask.app.part::<Known>();
    let all = found.into_values().map(|one| described(&known, one));
    said.extend(futures_util::future::join_all(all).await);
    said.sort_by(|one, other| one["id"].as_str().cmp(&other["id"].as_str()));
    Ok(json!({ "env_drivers": said }))
}

/// One of Humanize's own drivers where there is no Python with its `hmz.toml`: that it is, and
/// why nothing more is known of it.
fn unread(id: &str, why: &str) -> Value {
    json!({
        "id": id,
        "name": id,
        "description": "",
        "source": "builtin",
        "env_mixins": [],
        "pool": "none",
        "here_default": false,
        "schema": null,
        "discovers": false,
        "addresses": false,
        "error": why,
    })
}

/// One driver: what its `hmz.toml` says, and what it says of its settings, or why it did not.
async fn described(known: &Known, plugin: DiscoveredPlugin) -> Value {
    let info = async {
        let asking = Asking::start(&plugin).await?;
        asking
            .call::<DriverInfo>(method::DRIVER_INFO, json!({}))
            .await
    };
    let info = known.info(&plugin, in_time(ANSWERING, info)).await;
    let can = |one: Capability| {
        info.as_ref()
            .is_ok_and(|info| info.capabilities.contains(&one))
    };
    let schema =
        |info: &Arc<DriverInfo>| json!(<ConfigSchema as Clone>::clone(&info.config_schema));
    let said = &plugin.manifest.driver;
    let address = said.get("address").is_some_and(|one| !one.is_null());
    json!({
        "id": plugin.manifest.id,
        "name": plugin.manifest.name,
        "description": plugin.manifest.description,
        "source": plugin.origin,
        "env_mixins": plugin.manifest.words("env-mixins").unwrap_or_default(),
        "pool": said["pool"].as_str().unwrap_or("none"),
        "here_default": said["here-default"].as_bool().unwrap_or(false),
        "schema": info.as_ref().ok().map(schema),
        "discovers": can(Capability::Discover),
        "addresses": address || can(Capability::Address),
        "error": info.as_ref().err().map_or("", String::as_str),
    })
}

/// Starts the driver of an id, or says there is none, or how one in the workspace is installed.
async fn driving(app: &DaemonApp, workspace: &Path, driver: &str) -> Result<Asking, String> {
    let found = discover_plugins(&app.places, Kind::Env).remove(driver);
    let plugin = found.ok_or_else(|| {
        let none = || format!("there is no env driver {driver}");
        let sources = || project(&app.places, workspace, Kind::Env, Some(driver));
        let source = || Some(sources().into_iter().next()?.why);
        lacks(Kind::Env, driver)
            .or_else(source)
            .unwrap_or_else(none)
    })?;
    Asking::start(&plugin).await
}

/// The machine a call describes, which its driver takes, and which is written nowhere.
async fn described_by(ask: &Ask, workspace: &Path) -> Result<Machine, RpcError> {
    let (driver, name) = (ask.text("driver"), ask.text("name"));
    let mut fields = match ask.params.get("config") {
        Some(Value::Object(config)) => config.clone(),
        _ => Map::new(),
    };
    let fallback = ask.params.get("fallback").and_then(Value::as_array);
    if fallback.is_some_and(|all| !all.iter().all(Value::is_string)) {
        let why = "Say fallback as a list of <driver>:<name>.";
        return Err(RpcError::bad_request(why));
    }
    let mut taken: Vec<&str> = fields.keys().map(String::as_str).collect();
    taken.retain(|one| is_own(one));
    taken.sort_unstable();
    if !taken.is_empty() {
        let taken = taken.join(", ");
        let why = format!("say {taken} beside the config, not in it");
        return Err(RpcError::bad_request(why));
    }
    for one in machines::OWN {
        if let Some(said) = ask.params.get(one) {
            fields.insert(one.to_owned(), said.clone());
        }
    }
    let made = Machine::new(driver, name, fields).map_err(RpcError::bad_request)?;
    let taken = async {
        let asking = driving(&ask.app, workspace, driver).await?;
        let config = json!({ "config": made.settings() });
        asking.call::<Value>(method::ENV_VALIDATE, config).await
    };
    let taken = in_time(ANSWERING + PAST, taken).await;
    taken.map_err(RpcError::bad_request)?;
    // Kept as it was given: the driver may spell a field otherwise than it reads one.
    Ok(made)
}

/// The machine a call names, as it is saved.
fn saved(ask: &Ask) -> Result<Machine, RpcError> {
    let (driver, name) = (ask.text("driver"), ask.text("name"));
    let held = settings::read(&ask.app.places.settings_toml());
    machines::find(&held, driver, name)
        .ok_or_else(|| RpcError::not_found(format!("There is no {driver} machine called {name}.")))
}

pub async fn set(ask: Ask) -> RpcResult {
    let workspace = within(&ask)?;
    let one = described_by(&ask, &workspace).await?;
    let (settings, replace) = (ask.app.places.settings_toml(), ask.flag("replace"));
    machines::write(&settings, one, replace).await?;
    Ok(listed(&ask.app, ask.method.starts_with("runtimes.")))
}

pub async fn remove(ask: Ask) -> RpcResult {
    let settings = ask.app.places.settings_toml();
    // A file that cannot be read says nothing of whether there is one.
    settings::read_settings_json(&settings)?;
    let one = saved(&ask)?;
    machines::remove(&settings, one).await?;
    Ok(listed(&ask.app, ask.method.starts_with("runtimes.")))
}

pub async fn check(ask: Ask) -> RpcResult {
    let workspace = within(&ask)?;
    let one = match ask.params.get("config") {
        None => saved(&ask)?,
        Some(_) => described_by(&ask, &workspace).await?,
    };
    let asked = async {
        let asking = driving(&ask.app, &workspace, &one.driver).await?;
        let config = json!({ "config": one.settings() });
        asking.call::<Check>(method::ENV_CHECK, config).await
    };
    Ok(match in_time(ANSWERING + PAST, asked).await {
        Ok(said) => checked(said),
        Err(why) => {
            let mut said = checked(Check::default());
            said["said"] = json!(why);
            said
        }
    })
}

/// What a check says a machine has, read the same way for every driver: reached where it is
/// usable, or said what it has all the same.
fn checked(said: Check) -> Value {
    let reached = said.ok || said.resources.is_some();
    let has = said.resources.unwrap_or_default();
    let details = said.details.unwrap_or_default();
    let message = said.message.unwrap_or_default();
    let unusable = "it is not usable".to_owned();
    let mut gpus = details.gpus.unwrap_or_default();
    if gpus.is_empty() {
        gpus = (0..has.gpu_count).map(|one| one.to_string()).collect();
    }
    let mut short = details.short.unwrap_or_default();
    if short.is_empty() && reached && !said.ok {
        short = vec![
            Some(message.clone())
                .filter(|one| !one.is_empty())
                .unwrap_or(unusable.clone()),
        ];
    }
    #[expect(clippy::cast_precision_loss, reason = "no machine has that many CPUs")]
    let cpus = has.cpu_count as f64;
    json!({
        "reached": reached,
        "said": if message.is_empty() && !reached { unusable } else { message },
        "home": details.home.unwrap_or_default(),
        "cpus": cpus,
        "memory": has.memory,
        "gpus": gpus,
        "usable": details.usable,
        "gpu_memory": has.gpu_memory,
        "runtimes": details.runtimes.unwrap_or_default(),
        "version": details.version.unwrap_or_default(),
        "short": short,
        "nodes": details.nodes.unwrap_or_default(),
    })
}

/// What `env.discover` answers.
#[derive(Deserialize)]
struct Found {
    machines: Vec<Map<String, Value>>,
}

pub async fn discover(ask: Ask) -> RpcResult {
    let workspace = within(&ask)?;
    let driver = ask.text("driver");
    let looked = async {
        let asking = driving(&ask.app, &workspace, driver).await?;
        let info: DriverInfo = asking.call(method::DRIVER_INFO, json!({})).await?;
        if !info.capabilities.contains(&Capability::Discover) {
            return Ok(Vec::new());
        }
        let source = json!({ "source": ask.text("source") });
        let found: Found = asking.call(method::ENV_DISCOVER, source).await?;
        Ok(found.machines)
    };
    let looked = in_time(ANSWERING + PAST, looked)
        .await
        .map_err(|why| RpcError::new(503, format!("The {driver} driver could not look: {why}")))?;
    let held = settings::read(&ask.app.places.settings_toml());
    let offered = |mut config: Map<String, Value>| {
        let name = config
            .get("name")
            .and_then(Value::as_str)
            .unwrap_or("")
            .to_owned();
        config.retain(|key, _| !is_own(key));
        let saved = machines::find(&held, driver, &name).is_some();
        json!({ "name": name, "config": config, "saved": saved })
    };
    let found: Vec<Value> = looked.into_iter().map(offered).collect();
    Ok(json!({ "found": found }))
}

#[cfg(test)]
mod tests {
    use tokio_util::sync::CancellationToken;

    use super::*;
    use crate::places::Places;
    use crate::session::{Carried, Sessions};

    /// REQ-DAEMON-008: a driver that never answers is given up after its time, and the check says
    /// that it was. No time passes: with nothing else to do, the clock goes to the end of it.
    #[tokio::test(start_paused = true)]
    async fn a_check_says_that_a_driver_did_not_answer() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        let at = places.data.join("envdrivers/mute");
        std::fs::create_dir_all(&at).unwrap();
        // It ends as its input does, whatever becomes of who asked it.
        let manifest = "format = \"1\"\ntype = \"env-driver\"\nid = \"mute\"\nname = \"Mute\"\n\
                        [exec]\ncommand = [\"sh\", \"-c\", \"while read -r line; do :; done\"]\n";
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        std::fs::create_dir_all(&places.config).unwrap();
        std::fs::write(places.settings_toml(), "[machines.mute.box]\n").unwrap();
        let app = DaemonApp::new(places);
        let pipe = tokio::io::split(tokio::io::duplex(64).0);
        let session = Sessions::admit(&app, pipe, Carried::local(), || true).unwrap();
        let ask = Ask {
            app,
            session,
            method: "machines.check".into(),
            params: json!({"driver": "mute", "name": "box"}),
            cancelled: CancellationToken::new(),
            answered: CancellationToken::new(),
        };
        let from = tokio::time::Instant::now();
        let said = check(ask).await.unwrap();
        assert_eq!(said["reached"], json!(false));
        assert_eq!(said["said"], json!("it did not answer within 30s"));
        assert_eq!(from.elapsed().as_secs(), 35);
    }
}
