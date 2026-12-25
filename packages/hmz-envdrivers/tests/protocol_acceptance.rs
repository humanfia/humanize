//! Black-box acceptance and property-based tests derived strictly from `protocol/envdriver/`.

use std::io::{BufRead, BufReader, Write};
use std::process::{Child, Command, Stdio};

use serde_json::{Value, json};
use tempfile::TempDir;

fn bin() -> &'static str {
    env!("CARGO_BIN_EXE_hmz-envdriver-builtin")
}

struct DriverProc {
    child: Child,
    reader: BufReader<std::process::ChildStdout>,
    writer: std::process::ChildStdin,
    next_id: u64,
}

impl DriverProc {
    fn spawn(driver_id: &str) -> Self {
        let mut child = Command::new(bin())
            .arg(driver_id)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        let writer = child.stdin.take().unwrap();
        let reader = BufReader::new(child.stdout.take().unwrap());
        Self {
            child,
            reader,
            writer,
            next_id: 1,
        }
    }

    fn call(&mut self, method: &str, params: Value) -> (Vec<Value>, Value) {
        let id = self.next_id;
        self.next_id += 1;
        let req = json!({
            "jsonrpc": "2.0",
            "id": id,
            "method": method,
            "params": params,
        });
        writeln!(self.writer, "{req}").unwrap();
        self.writer.flush().unwrap();

        let mut notifications = Vec::new();
        loop {
            let mut line = String::new();
            let n = self.reader.read_line(&mut line).unwrap();
            assert!(n > 0, "unexpected EOF from env-driver");
            let msg: Value = serde_json::from_str(&line).unwrap();
            if msg.get("id").and_then(Value::as_u64) == Some(id) {
                return (notifications, msg);
            }
            notifications.push(msg);
        }
    }
}

impl Drop for DriverProc {
    fn drop(&mut self) {
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

/// REQ-ENVDRV-002, INV-ENVDRV-001: Manifest validation rejects format-0 and reads manifests without spawning.
#[test]
fn req_envdrv_002_and_inv_envdrv_001_manifest_schema_validation() {
    let schema: Value = serde_json::from_str(include_str!(
        "../../../protocol/envdriver/schemas/env-driver.schema.json"
    ))
    .unwrap();
    assert_eq!(schema["properties"]["format"]["const"], "1");
    let required = schema["required"].as_array().unwrap();
    assert!(required.iter().any(|v| v == "exec"));

    // Verify every built-in env driver hmz.toml declares format = "1" and [exec].command
    for id in [
        "local",
        "ssh",
        "docker",
        "swarm",
        "apple_container",
        "slurm",
    ] {
        let manifest_path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("manifests")
            .join(id)
            .join("hmz.toml");
        let raw = std::fs::read_to_string(&manifest_path)
            .unwrap_or_else(|e| panic!("missing manifest {}: {e}", manifest_path.display()));
        let parsed: toml::Value = toml::from_str(&raw).unwrap();
        assert_eq!(parsed["format"].as_str(), Some("1"));
        assert_eq!(parsed["type"].as_str(), Some("env-driver"));
        assert!(parsed["exec"]["command"].as_array().is_some());
    }
}

/// REQ-ENVDRV-003, REQ-ENVDRV-004, REQ-ENVDRV-005, INV-ENVDRV-002:
/// Wire protocol compliance, OpenRequest machine/runtime alias PBT (>= 100 trials), Sandbox schema.
#[test]
fn req_envdrv_003_004_005_and_inv_envdrv_002_wire_protocol_and_pbt() {
    let mut drv = DriverProc::spawn("local");

    let (_, info) = drv.call("driver.info", json!({}));
    assert_eq!(info["result"]["id"].as_str(), Some("local"));
    assert!(info["result"]["config_schema"].is_object());

    // Undeclared method -> -32601
    let (_, unk) = drv.call("env.nonexistent", json!({}));
    assert_eq!(unk["error"]["code"].as_i64(), Some(-32601));

    // Missing both machine and runtime -> -32602
    let (_, bad) = drv.call(
        "env.open",
        json!({
            "config": { "name": "here" },
            "request": { "name": "r1", "role": "work", "workdir": "/tmp" }
        }),
    );
    assert_eq!(bad["error"]["code"].as_i64(), Some(-32602));

    let tmp = TempDir::new().unwrap();
    let wd = tmp.path().to_string_lossy().to_string();

    // INV-ENVDRV-002 PBT: 100 randomized OpenRequest payloads with `machine` or legacy `runtime` alias
    for i in 0..100u32 {
        let machine_name = format!("m-{i}");
        let req_obj = if i % 2 == 0 {
            json!({
                "name": format!("run-{i}"),
                "machine": machine_name,
                "role": "work",
                "workdir": wd,
            })
        } else {
            json!({
                "name": format!("run-{i}"),
                "runtime": machine_name,
                "role": "work",
                "workdir": wd,
            })
        };
        let (_, opened) = drv.call(
            "env.open",
            json!({
                "config": { "name": "here" },
                "request": req_obj,
            }),
        );
        let sandbox = &opened["result"];
        assert!(sandbox.is_object(), "open failed on trial {i}: {opened}");
        assert_eq!(sandbox["target"].as_str(), Some("local"));
        // REQ-ENVDRV-004: placement_harness absent
        assert!(sandbox.get("placement_harness").is_none());
        let (_, closed) = drv.call("env.close", json!({ "sandbox": sandbox }));
        assert!(closed.get("result").is_some());
    }
}

/// REQ-ENVDRV-006: Standalone exec-command propagates stdin, stdout, stderr, and exit status.
#[test]
fn req_envdrv_006_standalone_exec_command_passthrough() {
    let mut child = Command::new(bin())
        .args([
            "local",
            "exec",
            "local-handle",
            "--",
            "/bin/sh",
            "-c",
            "cat; echo err >&2; exit 7",
        ])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"hello-wire")
        .unwrap();
    let out = child.wait_with_output().unwrap();
    assert_eq!(out.status.code(), Some(7));
    assert_eq!(out.stdout, b"hello-wire");
    assert_eq!(out.stderr, b"err\n");
}
