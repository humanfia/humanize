//! `settings.toml` persistence with flock + atomic replacement, legacy `runtimes` auto-migration,
//! and strict `auto: false` default (`REQ-DAEMON-006`, `REQ-DAEMON-007`, `INV-DAEMON-004`).

use std::collections::BTreeMap;
use std::fs;
use std::path::Path;

use serde_json::{Map, Value, json};

use crate::places::{FileLock, atomic_write};
use crate::rpc::RpcError;

pub fn read_settings_json(path: &Path) -> Value {
    let Ok(raw) = fs::read_to_string(path) else {
        return json!({});
    };
    let Ok(tv) = raw.parse::<toml::Value>() else {
        return json!({});
    };
    toml_to_json(tv)
}

pub fn write_settings_json(path: &Path, doc: &Value) -> Result<(), RpcError> {
    let lock_path = path.with_extension("toml.lock");
    let _lock = FileLock::exclusive(&lock_path).map_err(|e| RpcError::internal(e.to_string()))?;
    let tv = json_to_toml(doc)
        .ok_or_else(|| RpcError::internal("Cannot serialize settings to TOML."))?;
    let serialized = toml::to_string_pretty(&tv).map_err(|e| RpcError::internal(e.to_string()))?;
    atomic_write(path, serialized.as_bytes(), 0o600).map_err(|e| RpcError::internal(e.to_string()))
}

/// Mutate `settings.toml` atomically under exclusive flock.
pub fn update_settings<F, R>(path: &Path, f: F) -> Result<R, RpcError>
where
    F: FnOnce(&mut Value) -> Result<R, RpcError>,
{
    let lock_path = path.with_extension("toml.lock");
    let _lock = FileLock::exclusive(&lock_path).map_err(|e| RpcError::internal(e.to_string()))?;
    let mut doc = read_settings_json(path);
    if !doc.is_object() {
        doc = json!({});
    }
    let res = f(&mut doc)?;
    let tv = json_to_toml(&doc)
        .ok_or_else(|| RpcError::internal("Cannot serialize settings to TOML."))?;
    let serialized = toml::to_string_pretty(&tv).map_err(|e| RpcError::internal(e.to_string()))?;
    atomic_write(path, serialized.as_bytes(), 0o600)
        .map_err(|e| RpcError::internal(e.to_string()))?;
    Ok(res)
}

/// Read effective machines map: merges legacy `runtimes` (if `machines` absent or missing entries)
/// and guarantees boolean `auto` defaults strictly to `false` (`INV-DAEMON-004`).
pub fn effective_machines(doc: &Value) -> BTreeMap<String, BTreeMap<String, Value>> {
    let mut out: BTreeMap<String, BTreeMap<String, Value>> = BTreeMap::new();
    for key in ["runtimes", "machines"] {
        if let Some(tbl) = doc.get(key).and_then(Value::as_object) {
            for (driver, entries) in tbl {
                if let Some(emap) = entries.as_object() {
                    let drv_bucket = out.entry(driver.clone()).or_default();
                    for (mname, mval) in emap {
                        let mut norm = mval.clone();
                        if let Some(obj) = norm.as_object_mut() {
                            obj.insert("name".into(), json!(mname));
                            let auto_val =
                                obj.get("auto").and_then(Value::as_bool).unwrap_or(false);
                            obj.insert("auto".into(), json!(auto_val));
                        }
                        drv_bucket.insert(mname.clone(), norm);
                    }
                }
            }
        }
    }
    out
}

/// Migrate legacy top-level `runtimes` table into `machines` and remove `runtimes` (`REQ-DAEMON-007`).
pub fn migrate_runtimes_to_machines(doc: &mut Value) {
    let merged = effective_machines(doc);
    let Some(root) = doc.as_object_mut() else {
        return;
    };
    root.remove("runtimes");
    let mut machines_obj = Map::new();
    for (drv, entries) in merged {
        let mut drv_obj = Map::new();
        for (mname, mut mval) in entries {
            if let Some(obj) = mval.as_object_mut() {
                obj.remove("name");
                let auto_val = obj.get("auto").and_then(Value::as_bool).unwrap_or(false);
                obj.insert("auto".into(), json!(auto_val));
            }
            drv_obj.insert(mname, mval);
        }
        machines_obj.insert(drv, Value::Object(drv_obj));
    }
    root.insert("machines".into(), Value::Object(machines_obj));
}

pub fn machines_payload(doc: &Value) -> Value {
    let merged = effective_machines(doc);
    let mut machines_obj = Map::new();
    for (drv, entries) in merged {
        let mut drv_obj = Map::new();
        for (mname, mval) in entries {
            drv_obj.insert(mname, mval);
        }
        machines_obj.insert(drv, Value::Object(drv_obj));
    }
    json!({ "machines": machines_obj })
}

pub fn runtimes_compat_payload(doc: &Value) -> Value {
    let m = machines_payload(doc);
    json!({ "runtimes": m["machines"] })
}

pub fn validate_machine_entry(
    driver: &str,
    name: &str,
    config: &Map<String, Value>,
    fallback: Option<&str>,
) -> Result<(), RpcError> {
    if driver.is_empty() || name.is_empty() {
        return Err(RpcError::bad_request(
            "Driver and machine name must be non-empty.",
        ));
    }
    if let Some(fb) = fallback
        && !fb.is_empty()
    {
        let self_ref = format!("{driver}:{name}");
        if fb == self_ref || fb == name {
            return Err(RpcError::bad_request(format!(
                "Machine `{self_ref}` cannot declare itself as fallback."
            )));
        }
    }
    if driver == "ssh" {
        let host = config.get("host").and_then(Value::as_str).unwrap_or("");
        if host.trim().is_empty() {
            return Err(RpcError::bad_request(
                "SSH machine configuration requires a non-empty `host`.",
            ));
        }
    }
    Ok(())
}

pub fn toml_to_json(v: toml::Value) -> Value {
    match v {
        toml::Value::String(s) => Value::String(s),
        toml::Value::Integer(i) => json!(i),
        toml::Value::Float(f) => json!(f),
        toml::Value::Boolean(b) => Value::Bool(b),
        toml::Value::Datetime(dt) => Value::String(dt.to_string()),
        toml::Value::Array(arr) => Value::Array(arr.into_iter().map(toml_to_json).collect()),
        toml::Value::Table(tbl) => {
            let mut m = Map::new();
            for (k, val) in tbl {
                m.insert(k, toml_to_json(val));
            }
            Value::Object(m)
        }
    }
}

pub fn json_to_toml(v: &Value) -> Option<toml::Value> {
    match v {
        Value::Null => None,
        Value::Bool(b) => Some(toml::Value::Boolean(*b)),
        Value::Number(n) => {
            if let Some(i) = n.as_i64() {
                Some(toml::Value::Integer(i))
            } else {
                n.as_f64().map(toml::Value::Float)
            }
        }
        Value::String(s) => Some(toml::Value::String(s.clone())),
        Value::Array(arr) => {
            let items: Vec<toml::Value> = arr.iter().filter_map(json_to_toml).collect();
            Some(toml::Value::Array(items))
        }
        Value::Object(map) => {
            let mut tbl = toml::map::Map::new();
            for (k, val) in map {
                if let Some(tv) = json_to_toml(val) {
                    tbl.insert(k.clone(), tv);
                }
            }
            Some(toml::Value::Table(tbl))
        }
    }
}
