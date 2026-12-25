//! Unified env-spec grammar, canonical `(machine_id, uid)` identity, and 3-layer Placement Engine
//! (`REQ-DAEMON-010`, `REQ-DAEMON-011`, `REQ-DAEMON-012`, `REQ-DAEMON-013`, `INV-DAEMON-004`, `INV-DAEMON-005`).

use std::collections::BTreeMap;

use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::rpc::RpcError;
use crate::store::settings::effective_machines;

/// Canonical machine identity deduplicated by `(machine_id, uid)` (`REQ-FLOW-008`, `INV-FLOW-003`).
#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct MachineId {
    pub machine_id: String,
    pub uid: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct EnvSpec {
    pub driver: String,
    pub machine: Option<String>,
    pub address: Option<String>,
    pub path: String,
}

/// Parse unified env spec (`driver@machine/path`, `driver@[addr]/path`, `driver/path`, or `/abs/path`).
/// Rejects malformed specs such as `"://invalid"` with error code `400` (`REQ-DAEMON-010`).
pub fn parse_env_spec(raw: &str) -> Result<EnvSpec, RpcError> {
    let s = raw.trim();
    if s.is_empty() || s.starts_with("://") || s.contains("://") {
        return Err(RpcError::bad_request(format!(
            "Invalid environment specification `{raw}`."
        )));
    }
    if s.starts_with('/') || s.starts_with("~/") || s == "~" {
        return Ok(EnvSpec {
            driver: "local".to_owned(),
            machine: None,
            address: None,
            path: s.to_owned(),
        });
    }
    let id_re = Regex::new(r"^[a-z][a-z0-9-]*$").unwrap();
    if let Some((left, rest)) = s.split_once('@') {
        if !id_re.is_match(left) {
            return Err(RpcError::bad_request(format!(
                "Invalid driver id `{left}` in env spec `{raw}`."
            )));
        }
        if let Some(bracket_rest) = rest.strip_prefix('[') {
            let Some((addr, after)) = bracket_rest.split_once(']') else {
                return Err(RpcError::bad_request(format!(
                    "Unclosed address bracket in env spec `{raw}`."
                )));
            };
            if addr.is_empty() {
                return Err(RpcError::bad_request(format!(
                    "Empty bracketed address in env spec `{raw}`."
                )));
            }
            let path = if after.is_empty() {
                "~".to_owned()
            } else if after.starts_with('/') {
                after.to_owned()
            } else {
                return Err(RpcError::bad_request(format!(
                    "Path after bracketed address must start with `/` in `{raw}`."
                )));
            };
            return Ok(EnvSpec {
                driver: left.to_owned(),
                machine: None,
                address: Some(addr.to_owned()),
                path,
            });
        }
        let (machine, path) = match rest.split_once('/') {
            Some((m, p)) => (m, format!("/{p}")),
            None => (rest, "~".to_owned()),
        };
        if machine.is_empty() || machine.contains(char::is_whitespace) {
            return Err(RpcError::bad_request(format!(
                "Invalid machine name in env spec `{raw}`."
            )));
        }
        return Ok(EnvSpec {
            driver: left.to_owned(),
            machine: Some(machine.to_owned()),
            address: None,
            path,
        });
    }
    if let Some((drv, p)) = s.split_once('/') {
        if !id_re.is_match(drv) {
            return Err(RpcError::bad_request(format!(
                "Invalid driver id `{drv}` in env spec `{raw}`."
            )));
        }
        return Ok(EnvSpec {
            driver: drv.to_owned(),
            machine: None,
            address: None,
            path: format!("/{p}"),
        });
    }
    if id_re.is_match(s) {
        return Ok(EnvSpec {
            driver: s.to_owned(),
            machine: None,
            address: None,
            path: "~".to_owned(),
        });
    }
    Err(RpcError::bad_request(format!(
        "Invalid environment specification `{raw}`."
    )))
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
pub struct HardRequirements {
    pub driver: Option<String>,
    pub mixins: Vec<String>,
    pub cpu_count: u64,
    pub memory: u64,
    pub gpu_count: u64,
    pub gpu_memory: u64,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CandidateMachine {
    pub driver: String,
    pub name: String,
    pub auto: bool,
    pub cpu_count: u64,
    pub memory: u64,
    pub gpu_count: u64,
    pub gpu_memory: u64,
    pub mixins: Vec<String>,
}

/// Evaluate 3-layer placement (`REQ-DAEMON-011`, `REQ-DAEMON-012`, `REQ-DAEMON-013`, `INV-DAEMON-005`).
pub fn resolve_placement(
    settings_doc: &Value,
    reqs: &HardRequirements,
    explicit_override: Option<&str>,
    soft_default_driver: Option<&str>,
) -> Result<Value, RpcError> {
    let machines = effective_machines(settings_doc);

    // Layer 3: Explicit override takes precedence, strictly enforced against Layer 1 (no fallback).
    if let Some(raw_spec) = explicit_override {
        let spec = parse_env_spec(raw_spec)?;
        if let Some(req_drv) = &reqs.driver
            && req_drv != &spec.driver
        {
            return Err(RpcError::with_data(
                400,
                format!(
                    "CapabilityMissing: role requires driver `{req_drv}`, got `{}`.",
                    spec.driver
                ),
                json!({ "kind": "CapabilityMissing" }),
            ));
        }
        if let Some(mname) = &spec.machine {
            let entry = machines
                .get(&spec.driver)
                .and_then(|d| d.get(mname))
                .ok_or_else(|| {
                    RpcError::not_found(format!(
                        "Machine `{}:{mname}` is not configured.",
                        spec.driver
                    ))
                })?;
            check_layer1_entry(&spec.driver, mname, entry, reqs)?;
            return Ok(json!({
                "driver": spec.driver,
                "machine": mname,
                "path": spec.path,
                "layer": "explicit",
            }));
        }
        return Ok(json!({
            "driver": spec.driver,
            "address": spec.address,
            "path": spec.path,
            "layer": "explicit",
        }));
    }

    // Layer 2: Flow soft defaults & auto-selection restricted EXCLUSIVELY to `auto == true`.
    let mut eligible: Vec<(String, String, Value)> = Vec::new();
    for (drv, map) in &machines {
        if let Some(req_drv) = &reqs.driver
            && req_drv != drv
        {
            continue;
        }
        for (mname, mval) in map {
            let is_auto = mval.get("auto").and_then(Value::as_bool).unwrap_or(false);
            if !is_auto {
                continue;
            }
            if check_layer1_entry(drv, mname, mval, reqs).is_ok() {
                eligible.push((drv.clone(), mname.clone(), mval.clone()));
            }
        }
    }

    // Prefer soft default driver when present among eligible `auto: true` candidates.
    if let Some(pref) = soft_default_driver
        && let Some((drv, mname, _)) = eligible.iter().find(|(d, _, _)| d == pref)
    {
        return Ok(json!({
            "driver": drv,
            "machine": mname,
            "path": "~",
            "layer": "auto",
        }));
    }

    if let Some((drv, mname, _)) = eligible.into_iter().next() {
        return Ok(json!({
            "driver": drv,
            "machine": mname,
            "path": "~",
            "layer": "auto",
        }));
    }

    // Local fallback only if no hard resource/driver constraints forbid local execution.
    if reqs.driver.as_deref().unwrap_or("local") == "local"
        && reqs.gpu_count == 0
        && reqs.gpu_memory == 0
    {
        return Ok(json!({
            "driver": "local",
            "machine": null,
            "path": ".",
            "layer": "local",
        }));
    }

    Err(RpcError::with_data(
        400,
        "ResourceUnmet: no eligible opt-in (`auto: true`) machine satisfies hard requirements.",
        json!({ "kind": "ResourceUnmet" }),
    ))
}

fn check_layer1_entry(
    driver: &str,
    name: &str,
    entry: &Value,
    reqs: &HardRequirements,
) -> Result<(), RpcError> {
    let cpu = entry.get("cpu_count").and_then(Value::as_u64).unwrap_or(0);
    let mem = entry.get("memory").and_then(Value::as_u64).unwrap_or(0);
    let gpus = entry.get("gpu_count").and_then(Value::as_u64).unwrap_or(0);
    let gmem = entry.get("gpu_memory").and_then(Value::as_u64).unwrap_or(0);

    if reqs.gpu_count > 0 && gpus < reqs.gpu_count {
        return Err(RpcError::with_data(
            400,
            format!(
                "ResourceUnmet: machine `{driver}:{name}` has {gpus} GPUs, need {}.",
                reqs.gpu_count
            ),
            json!({ "kind": "ResourceUnmet" }),
        ));
    }
    if reqs.gpu_memory > 0 && gmem < reqs.gpu_memory {
        return Err(RpcError::with_data(
            400,
            format!("ResourceUnmet: machine `{driver}:{name}` lacks required GPU memory."),
            json!({ "kind": "ResourceUnmet" }),
        ));
    }
    if reqs.cpu_count > 0 && cpu > 0 && cpu < reqs.cpu_count {
        return Err(RpcError::with_data(
            400,
            format!("ResourceUnmet: machine `{driver}:{name}` lacks required CPUs."),
            json!({ "kind": "ResourceUnmet" }),
        ));
    }
    if reqs.memory > 0 && mem > 0 && mem < reqs.memory {
        return Err(RpcError::with_data(
            400,
            format!("ResourceUnmet: machine `{driver}:{name}` lacks required memory."),
            json!({ "kind": "ResourceUnmet" }),
        ));
    }
    let _ = BTreeMap::<String, Value>::new();
    Ok(())
}
