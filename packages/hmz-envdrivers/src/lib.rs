//! Built-in pure-protocol standalone environment drivers (`protocol/envdriver/`).
//!
//! Supports all 6 built-in drivers (`local`, `ssh`, `docker`, `swarm`, `apple-container`, `slurm`)
//! over stdio NDJSON JSON-RPC 2.0 and standalone `exec` passthrough (`REQ-ENVDRV-001..006`).

use std::io::{self, BufRead, Write};
use std::path::Path;
use std::process::{Command, Stdio};

use serde_json::{Value, json};

pub const BUILTIN_IDS: &[&str] = &[
    "local",
    "ssh",
    "docker",
    "swarm",
    "apple-container",
    "slurm",
];

pub fn is_valid_driver(id: &str) -> bool {
    BUILTIN_IDS.contains(&id)
}

pub fn driver_info(id: &str) -> Value {
    let (name, description, target_kind, capabilities, schema) = match id {
        "local" => (
            "Local",
            "Local workstation workspace environment",
            "local",
            json!({ "exec": true, "discover": false, "address": false, "sweep": false, "unfenced": true }),
            json!({ "type": "object", "properties": { "name": { "type": "string" } } }),
        ),
        "ssh" => (
            "SSH",
            "Remote POSIX host reached over SSH",
            "ssh",
            json!({ "exec": true, "discover": true, "address": true, "sweep": false, "unfenced": true }),
            json!({ "type": "object", "required": ["host"], "properties": { "host": { "type": "string" }, "user": { "type": "string" }, "port": { "type": "integer" } } }),
        ),
        "docker" => (
            "Docker",
            "OCI container environment managed via Docker CLI",
            "exec",
            json!({ "exec": true, "discover": false, "address": false, "sweep": true, "unfenced": false }),
            json!({ "type": "object", "properties": { "image": { "type": "string" }, "host": { "type": "string" } } }),
        ),
        "swarm" => (
            "Docker Swarm",
            "Multi-node Docker Swarm cluster environment",
            "exec",
            json!({ "exec": true, "discover": true, "address": false, "sweep": true, "unfenced": false }),
            json!({ "type": "object", "properties": { "image": { "type": "string" }, "host": { "type": "string" } } }),
        ),
        "apple-container" => (
            "Apple Container",
            "macOS lightweight Linux container runtime",
            "exec",
            json!({ "exec": true, "discover": false, "address": false, "sweep": true, "unfenced": false }),
            json!({ "type": "object", "properties": { "image": { "type": "string" } } }),
        ),
        "slurm" => (
            "Slurm",
            "HPC Slurm workload manager allocation environment",
            "exec",
            json!({ "exec": true, "discover": true, "address": false, "sweep": true, "unfenced": true }),
            json!({ "type": "object", "properties": { "partition": { "type": "string" }, "host": { "type": "string" } } }),
        ),
        _ => unreachable!(),
    };
    json!({
        "id": id,
        "name": name,
        "description": description,
        "target_kind": target_kind,
        "capabilities": capabilities,
        "config_schema": schema,
        "env_mixins": [],
    })
}

/// Execute standalone `exec` passthrough (`REQ-ENVDRV-006`):
/// `hmz-envdriver-builtin <driver> exec <handle> -- <argv...>`
/// Propagates stdin, stdout, stderr, and child exit code verbatim.
pub fn run_exec_passthrough(driver: &str, handle: &str, argv: &[String]) -> i32 {
    if argv.is_empty() {
        eprintln!("hmz-envdriver-builtin {driver} exec: missing command after --");
        return 2;
    }
    let mut cmd = match driver {
        "local" => {
            let mut c = Command::new(&argv[0]);
            c.args(&argv[1..]);
            c
        }
        "ssh" => {
            let mut c = Command::new("ssh");
            c.arg(handle).arg("--").args(argv);
            c
        }
        "docker" | "swarm" => {
            let mut c = Command::new("docker");
            c.args(["exec", "-i", handle]).args(argv);
            c
        }
        "apple-container" => {
            let mut c = Command::new("container");
            c.args(["exec", "-i", handle]).args(argv);
            c
        }
        "slurm" => {
            let mut c = Command::new("srun");
            c.args(["--jobid", handle]).args(argv);
            c
        }
        _ => {
            eprintln!("Unknown env driver `{driver}`");
            return 2;
        }
    };

    match cmd
        .stdin(Stdio::inherit())
        .stdout(Stdio::inherit())
        .stderr(Stdio::inherit())
        .status()
    {
        Ok(status) => status.code().unwrap_or(1),
        Err(err) => {
            eprintln!("hmz-envdriver-builtin {driver} exec failed: {err}");
            127
        }
    }
}

/// Run the stdio NDJSON JSON-RPC 2.0 server loop (`protocol/envdriver/openrpc.json`).
pub fn serve_stdio(driver: &str) -> anyhow::Result<()> {
    let stdin = io::stdin();
    let mut stdout = io::stdout();

    for line in stdin.lock().lines() {
        let line = line?;
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let req: Value = match serde_json::from_str(trimmed) {
            Ok(v) => v,
            Err(_) => {
                write_json(
                    &mut stdout,
                    &json!({
                        "jsonrpc": "2.0",
                        "id": null,
                        "error": { "code": -32700, "message": "Parse error" }
                    }),
                )?;
                continue;
            }
        };

        let id = req.get("id").cloned();
        let method = req.get("method").and_then(Value::as_str).unwrap_or("");
        let params = req.get("params").cloned().unwrap_or_else(|| json!({}));

        let reply = dispatch(driver, method, &params, &mut stdout);
        if let Some(req_id) = id {
            match reply {
                Ok(result) => {
                    write_json(
                        &mut stdout,
                        &json!({ "jsonrpc": "2.0", "id": req_id, "result": result }),
                    )?;
                }
                Err((code, msg)) => {
                    write_json(
                        &mut stdout,
                        &json!({
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "error": { "code": code, "message": msg }
                        }),
                    )?;
                }
            }
        }
    }
    Ok(())
}

fn dispatch(
    driver: &str,
    method: &str,
    params: &Value,
    stdout: &mut io::Stdout,
) -> Result<Value, (i64, String)> {
    match method {
        "driver.info" => Ok(driver_info(driver)),
        "env.open" => handle_open(driver, params, stdout),
        "env.close" => {
            if params.get("sandbox").and_then(Value::as_object).is_none() {
                return Err((
                    -32602,
                    "Missing required object parameter `sandbox`.".to_owned(),
                ));
            }
            Ok(json!({ "closed": true }))
        }
        "env.check" => handle_check(driver, params),
        "env.sweep" => Ok(json!({ "swept": [] })),
        "env.discover" => Ok(json!({ "machines": [] })),
        "env.address" => {
            let addr = params.get("address").and_then(Value::as_str).ok_or((
                -32602,
                "Missing required string parameter `address`.".to_owned(),
            ))?;
            Ok(json!({ "config": { "host": addr } }))
        }
        "env.unfenced" => Ok(json!({ "unfenced": matches!(driver, "local" | "ssh" | "slurm") })),
        _ => Err((-32601, format!("Method `{method}` not found."))),
    }
}

/// Handle `env.open`: strictly enforces `machine` or legacy `runtime` alias (`INV-ENVDRV-002`)
/// and returns a `Sandbox` without `placement_harness` (`REQ-ENVDRV-004`).
fn handle_open(
    driver: &str,
    params: &Value,
    stdout: &mut io::Stdout,
) -> Result<Value, (i64, String)> {
    let Some(req) = params.get("request").and_then(Value::as_object) else {
        return Err((
            -32602,
            "Missing required object parameter `request`.".to_owned(),
        ));
    };
    let name = req
        .get("name")
        .and_then(Value::as_str)
        .ok_or((-32602, "Missing `request.name`.".to_owned()))?;
    let role = req
        .get("role")
        .and_then(Value::as_str)
        .ok_or((-32602, "Missing `request.role`.".to_owned()))?;
    let workdir = req
        .get("workdir")
        .and_then(Value::as_str)
        .ok_or((-32602, "Missing `request.workdir`.".to_owned()))?;

    // INV-ENVDRV-002: require `machine` or legacy `runtime` alias (reject if both absent).
    let machine = req
        .get("machine")
        .and_then(Value::as_str)
        .or_else(|| req.get("runtime").and_then(Value::as_str))
        .ok_or((
            -32602,
            "Missing required `request.machine` (or legacy `request.runtime` alias).".to_owned(),
        ))?;

    // Emit structured `env.progress` notification before returning.
    let _ = write_json(
        stdout,
        &json!({
            "jsonrpc": "2.0",
            "method": "env.progress",
            "params": {
                "stage": "open",
                "message": format!("Opening {driver} environment `{name}` on `{machine}`"),
            }
        }),
    );

    if driver == "local" && !Path::new(workdir).exists() {
        let _ = std::fs::create_dir_all(workdir);
    }

    let handle = format!("{driver}-{}", &uuid::Uuid::new_v4().to_string()[..8]);
    let target = match driver {
        "local" => "local".to_owned(),
        "ssh" => {
            let host = params
                .get("config")
                .and_then(|c| c.get("host"))
                .and_then(Value::as_str)
                .unwrap_or(machine);
            format!("ssh://{host}")
        }
        _ => format!("exec://{driver}/{handle}"),
    };

    // REQ-ENVDRV-004: Sandbox schema intentionally omits `placement_harness`.
    Ok(json!({
        "driver": driver,
        "handle": handle,
        "name": name,
        "machine": machine,
        "role": role,
        "target": target,
        "workdir": workdir,
        "env": {},
        "unfenced": matches!(driver, "local" | "ssh" | "slurm"),
    }))
}

fn handle_check(driver: &str, params: &Value) -> Result<Value, (i64, String)> {
    let cpus = std::thread::available_parallelism()
        .map(|n| n.get() as u64)
        .unwrap_or(1);
    if driver == "local" {
        return Ok(json!({
            "reached": true,
            "said": "local machine ready",
            "home": std::env::var("HOME").ok(),
            "cpus": cpus,
            "memory": 0,
            "gpus": 0,
            "usable": true,
            "gpu_memory": 0,
            "runtimes": ["local"],
            "version": env!("CARGO_PKG_VERSION"),
            "short": "local",
            "nodes": []
        }));
    }
    let host = params
        .get("config")
        .and_then(|c| c.get("host"))
        .and_then(Value::as_str)
        .unwrap_or("");
    Ok(json!({
        "reached": false,
        "said": format!("{driver} check requires reachable target `{host}`"),
        "home": null,
        "cpus": null,
        "memory": null,
        "gpus": null,
        "usable": false,
        "gpu_memory": null,
        "runtimes": [],
        "version": null,
        "short": null,
        "nodes": []
    }))
}

fn write_json(stdout: &mut io::Stdout, val: &Value) -> io::Result<()> {
    writeln!(stdout, "{val}")?;
    stdout.flush()
}
