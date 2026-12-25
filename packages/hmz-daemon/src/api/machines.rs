//! `machines.*`: the machines environments are on.

use super::{Ask, DaemonApp};
use crate::plugins::{Kind, discover_plugins, invoke_stdio_plugin};
use crate::rpc::{RpcError, RpcResult};
use crate::store::settings::{
    effective_machines, migrate_runtimes_to_machines, read_settings_json, update_settings,
    validate_machine_entry,
};
use serde_json::{Value, json};

methods! {
    "machines.list" => list,
    "machines.drivers" => drivers,
    "machines.set" => set,
    "machines.remove" => remove,
    "machines.check" => check,
    "machines.discover" => discover,
}

pub async fn list(ask: Ask) -> RpcResult {
    view(&ask.app, ask.method.starts_with("runtimes."))
}

pub async fn drivers(ask: Ask) -> RpcResult {
    let found = discover_plugins(&ask.app.places, Kind::Env);
    let drivers: Vec<Value> = found
        .values()
        .map(|p| {
            json!({
                "id": p.manifest.id,
                "name": p.manifest.name,
                "description": p.manifest.description,
                "source": p.origin,
                "env_mixins": [],
                "pool": false,
                "here_default": p.manifest.id == "local",
                "schema": {},
                "discovers": false,
                "addresses": false,
                "error": null,
            })
        })
        .collect();
    Ok(json!({ "drivers": drivers }))
}

pub async fn set(ask: Ask) -> RpcResult {
    let legacy = ask.method == "runtimes.set";
    let driver = ask.params["driver"].as_str().unwrap_or("").to_owned();
    let name = ask.params["name"].as_str().unwrap_or("").to_owned();
    let config = ask
        .params
        .get("config")
        .cloned()
        .unwrap_or_else(|| json!({}));
    let workdir = ask.params.get("workdir").cloned().unwrap_or(Value::Null);
    let fallback = ask.params.get("fallback").cloned().unwrap_or(Value::Null);
    // `auto` MUST default to `false` when omitted (`REQ-DAEMON-006`, `INV-DAEMON-004`).
    let auto = ask
        .params
        .get("auto")
        .and_then(Value::as_bool)
        .unwrap_or(false);

    let mut record = json!({
        "config": config,
        "workdir": workdir,
        "fallback": fallback,
        "auto": auto,
    });
    if let Some(cfg_obj) = config.as_object() {
        for (k, v) in cfg_obj {
            if !matches!(k.as_str(), "config" | "workdir" | "fallback" | "auto") {
                record[k] = v.clone();
            }
        }
    }
    let cfg_map = config.as_object().cloned().unwrap_or_default();
    validate_machine_entry(&driver, &name, &cfg_map, fallback.as_str())?;

    update_settings(&ask.app.places.settings_toml(), |doc| {
        // Transparently migrate legacy `[runtimes]` to `[machines]` on first write (`REQ-DAEMON-007`).
        migrate_runtimes_to_machines(doc);
        let machines = doc
            .as_object_mut()
            .unwrap()
            .entry("machines")
            .or_insert_with(|| json!({}))
            .as_object_mut()
            .unwrap();
        let drv_map = machines
            .entry(driver.clone())
            .or_insert_with(|| json!({}))
            .as_object_mut()
            .unwrap();
        if let Some(old) = ask.params.get("replace").and_then(Value::as_str)
            && old != name
        {
            drv_map.remove(old);
        }
        drv_map.insert(name.clone(), record.clone());
        Ok(())
    })?;

    view(&ask.app, legacy)
}

pub async fn remove(ask: Ask) -> RpcResult {
    let legacy = ask.method == "runtimes.remove";
    let driver = ask.params["driver"].as_str().unwrap_or("");
    let name = ask.params["name"].as_str().unwrap_or("");
    update_settings(&ask.app.places.settings_toml(), |doc| {
        migrate_runtimes_to_machines(doc);
        let removed = doc
            .get_mut("machines")
            .and_then(Value::as_object_mut)
            .and_then(|m| m.get_mut(driver))
            .and_then(Value::as_object_mut)
            .and_then(|d| d.remove(name));
        if removed.is_none() {
            return Err(RpcError::not_found(format!(
                "Machine `{driver}:{name}` does not exist."
            )));
        }
        Ok(())
    })?;
    view(&ask.app, legacy)
}

pub async fn check(ask: Ask) -> RpcResult {
    let driver = ask.params["driver"].as_str().unwrap_or("");
    let name = ask.params["name"].as_str().unwrap_or("");
    let found = discover_plugins(&ask.app.places, Kind::Env);
    if let Some(plugin) = found.get(driver)
        && let Ok(res) = invoke_stdio_plugin(
            plugin,
            "env.check",
            json!({
                "name": name,
                "config": ask.params.get("config").cloned().unwrap_or_else(|| json!({})),
            }),
        )
        .await
    {
        return Ok(res);
    }
    Ok(json!({
        "reached": false,
        "said": format!("Driver `{driver}` not reachable."),
        "home": null,
        "cpus": null,
        "memory": null,
        "gpus": null,
        "usable": null,
        "gpu_memory": null,
        "runtimes": [],
        "version": null,
        "short": null,
        "nodes": []
    }))
}

pub async fn discover(ask: Ask) -> RpcResult {
    let driver = ask.params["driver"].as_str().unwrap_or("");
    let found = discover_plugins(&ask.app.places, Kind::Env);
    if let Some(plugin) = found.get(driver)
        && let Ok(res) = invoke_stdio_plugin(
            plugin,
            "env.discover",
            json!({ "source": ask.params.get("source").cloned().unwrap_or(Value::Null) }),
        )
        .await
    {
        return Ok(res);
    }
    Ok(json!({ "machines": [] }))
}

fn view(app: &DaemonApp, legacy_runtimes: bool) -> RpcResult {
    let doc = read_settings_json(&app.places.settings_toml()).unwrap_or_else(|_| json!({}));
    let eff = effective_machines(&doc);
    let mut items = Vec::new();
    for (drv, by_name) in eff {
        for (name, val) in by_name {
            let auto = val.get("auto").and_then(Value::as_bool).unwrap_or(false);
            let workdir = val.get("workdir").filter(|one| one.is_string());
            let workdir = workdir.cloned().unwrap_or_else(|| json!(""));
            let fallback = val.get("fallback").filter(|one| one.is_array());
            let fallback = fallback.cloned().unwrap_or_else(|| json!([]));
            let config = val.get("config").cloned().unwrap_or_else(|| {
                let mut m = serde_json::Map::new();
                if let Some(obj) = val.as_object() {
                    for (k, v) in obj {
                        if !matches!(k.as_str(), "workdir" | "fallback" | "auto" | "config") {
                            m.insert(k.clone(), v.clone());
                        }
                    }
                }
                Value::Object(m)
            });
            if legacy_runtimes {
                items.push(json!({
                    "driver": drv,
                    "name": name,
                    "config": config,
                    "workdir": workdir,
                    "fallback": fallback,
                }));
            } else {
                items.push(json!({
                    "driver": drv,
                    "name": name,
                    "config": config,
                    "workdir": workdir,
                    "fallback": fallback,
                    "auto": auto,
                }));
            }
        }
    }
    let local = local_machine_info();
    if legacy_runtimes {
        Ok(json!({ "local": local, "runtimes": items }))
    } else {
        Ok(json!({ "local": local, "machines": items }))
    }
}

fn local_machine_info() -> Value {
    let host = {
        let mut buf = [0u8; 256];
        let rc = unsafe { libc::gethostname(buf.as_mut_ptr() as *mut libc::c_char, buf.len()) };
        if rc == 0 {
            let nul = buf.iter().position(|&b| b == 0).unwrap_or(buf.len());
            String::from_utf8_lossy(&buf[..nul]).to_string()
        } else {
            "localhost".to_owned()
        }
    };
    let cpus = std::thread::available_parallelism()
        .map(|n| n.get() as u64)
        .unwrap_or(1);
    json!({
        "host": host,
        "system": std::env::consts::OS,
        "machine": std::env::consts::ARCH,
        "cpus": cpus,
        "memory": 0,
    })
}
