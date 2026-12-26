//! Black-box acceptance and property-based tests derived strictly from `protocol/daemon/`.

mod common;

use std::io::BufRead;

use serde_json::{Value, json};

use common::{IsolatedEnv, RpcClient};

/// REQ-DAEMON-001, REQ-DAEMON-002, REQ-DAEMON-015, INV-DAEMON-001, INV-DAEMON-002:
/// Standalone CLI (`run`, `--version`, invalid flags), `rpc.discover`, strict dispatch (-32601/-32602),
/// and schema-conformant `daemon.json`.
#[test]
fn req_daemon_001_002_015_cli_discover_and_strict_dispatch() {
    let env = IsolatedEnv::new();

    // Unknown CLI flag exits 2 with no sockets created
    let bad = env.cmd().arg("--unknown-flag").output().unwrap();
    assert_eq!(bad.status.code(), Some(2));
    assert!(!env.daemon_json().exists());

    // --version exits 0
    let ver = env.cmd().arg("--version").output().unwrap();
    assert_eq!(ver.status.code(), Some(0));

    let _daemon = env.spawn_foreground();

    let mut client = RpcClient::connect(&env.sock());
    let hello = client.hello();
    assert!(hello.get("result").is_some(), "hello failed: {hello}");

    // daemon.json, there once a call is answered, conforms to daemon-record.schema.json
    let rec: Value =
        serde_json::from_str(&std::fs::read_to_string(env.daemon_json()).unwrap()).unwrap();
    assert!(rec["pid"].as_i64().unwrap_or(0) > 0);
    assert_eq!(rec["protocol"].as_str(), Some("4.16.0"));

    // REQ-DAEMON-001: rpc.discover returns canonical OpenRPC doc
    let disc = client.call("rpc.discover", json!({}));
    assert_eq!(disc["result"]["info"]["version"].as_str(), Some("4.16.0"));
    assert_eq!(
        disc["result"]["methods"].as_array().map(Vec::len),
        Some(165)
    );

    // REQ-DAEMON-001: undeclared method -> -32601
    let unk = client.call("no.such.method", json!({}));
    assert_eq!(unk["error"]["code"].as_i64(), Some(-32601));

    // REQ-DAEMON-002: missing required param -> -32602
    let missing = client.call("machines.remove", json!({ "driver": "ssh" }));
    assert_eq!(missing["error"]["code"].as_i64(), Some(-32602));

    // REQ-DAEMON-002: unknown param -> -32602
    let extra = client.call("machines.list", json!({ "unexpected": 1 }));
    assert_eq!(extra["error"]["code"].as_i64(), Some(-32602));
}

/// REQ-DAEMON-003, INV-DAEMON-003:
/// Idempotent write replay determinism (>= 100 randomized keys) and cross-method 409 conflict.
#[test]
fn req_daemon_003_and_inv_daemon_003_idempotency_pbt() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());

    for i in 0..100u32 {
        let key = format!(
            "idem-pbt-{i:04}-{}",
            (i.wrapping_mul(2654435761u32).wrapping_add(17)) % 99991
        );
        let name = format!("dev{i}");
        let r1 = client.call("secrets.generate", json!({ "name": name, "idem": key }));
        assert!(r1.get("result").is_some(), "first generate failed: {r1}");
        let r2 = client.call("secrets.generate", json!({ "name": name, "idem": key }));
        assert_eq!(
            r1["result"], r2["result"],
            "idempotent replay differed for {key}"
        );
    }

    // Cross-method reuse -> 409
    let conflict = client.call(
        "secrets.revoke",
        json!({ "name": "dev0", "idem": "idem-pbt-0000-17" }),
    );
    assert_eq!(conflict["error"]["code"].as_i64(), Some(409));
}

/// REQ-DAEMON-004: Ingress identity downgrade enforcement on ingress.sock.
#[test]
fn req_daemon_004_ingress_downgrade_preamble() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();

    // Missing preamble -> daemon closes connection without executing RPC
    let mut raw = RpcClient::connect(&env.ingress_sock());
    raw.send_raw(r#"{"jsonrpc":"2.0","id":1,"method":"session.hello","params":{"protocol":"4.16.0","client":{"name":"x","kind":"cli"}}}"#);
    let mut buf = String::new();
    let n = raw.reader.read_line(&mut buf).unwrap_or(0);
    assert_eq!(
        n, 0,
        "expected ingress socket close without preamble, got: {buf}"
    );

    let mut local = RpcClient::connect(&env.sock());
    assert!(local.hello().get("result").is_some());
    let made = local.call("secrets.generate", json!({ "name": "phone-1" }));
    assert!(made.get("result").is_some(), "generate failed: {made}");

    // Valid downgrade preamble -> session is non-trusted, `secrets.list` (scope: never) -> 403
    let mut degraded = RpcClient::connect(&env.ingress_sock());
    degraded.send_raw(r#"{"trusted":false,"device":"phone-1"}"#);
    assert!(degraded.hello().get("result").is_some());
    let forbidden = degraded.call("secrets.list", json!({}));
    assert_eq!(forbidden["error"]["code"].as_i64(), Some(403));
    let allowed = degraded.call("machines.list", json!({}));
    assert!(allowed.get("result").is_some());
}

fn find_entry<'a>(arr: &'a Value, driver: &str, name: &str) -> &'a Value {
    arr.as_array()
        .expect("expected array")
        .iter()
        .find(|m| m["driver"].as_str() == Some(driver) && m["name"].as_str() == Some(name))
        .unwrap_or_else(|| panic!("entry {driver}:{name} not found in {arr}"))
}

/// REQ-DAEMON-006, REQ-DAEMON-007, REQ-DAEMON-008, REQ-DAEMON-009, INV-DAEMON-004:
/// Machines settings storage, opt-in auto default false (100-trial PBT), legacy runtimes migration & alias forwarding.
#[test]
fn req_daemon_006_to_009_and_inv_daemon_004_machines_and_runtimes() {
    let env = IsolatedEnv::new();
    std::fs::create_dir_all(env.config.join("hmz")).unwrap();
    std::fs::write(
        env.settings_toml(),
        "[runtimes.ssh.lab]\nhost = \"lab.example\"\n",
    )
    .unwrap();
    env.env_driver("ssh");

    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());

    // REQ-DAEMON-007: transparently read legacy runtimes
    let list = client.call("machines.list", json!({}));
    assert!(list.get("result").is_some(), "machines.list failed: {list}");
    let lab = find_entry(&list["result"]["machines"], "ssh", "lab");
    assert_eq!(lab["auto"].as_bool(), Some(false));

    // REQ-DAEMON-006 & INV-DAEMON-004: 100 randomized machine records omit auto -> always false
    for i in 0..100u32 {
        let mname = format!("box-{i}");
        let res = client.call(
            "machines.set",
            json!({
                "driver": "ssh",
                "name": mname,
                "config": { "host": format!("h{i}.example") }
            }),
        );
        assert!(res.get("result").is_some(), "machines.set failed: {res}");
        let entry = find_entry(&res["result"]["machines"], "ssh", &mname);
        assert_eq!(entry["auto"].as_bool(), Some(false));
    }

    // Legacy runtimes table auto-migrated away after write
    let toml_text = std::fs::read_to_string(env.settings_toml()).unwrap();
    assert!(
        !toml_text.contains("[runtimes"),
        "legacy runtimes key remained in settings.toml"
    );

    // REQ-DAEMON-008: removing missing machine -> 404
    let rm = client.call(
        "machines.remove",
        json!({ "driver": "ssh", "name": "missing" }),
    );
    assert_eq!(rm["error"]["code"].as_i64(), Some(404));

    // REQ-DAEMON-009: deprecated runtimes.list forwards to machines
    let legacy = client.call("runtimes.list", json!({}));
    let lab_rt = find_entry(&legacy["result"]["runtimes"], "ssh", "lab");
    assert_eq!(lab_rt["name"].as_str(), Some("lab"));
}

/// REQ-DAEMON-010, REQ-DAEMON-016, INV-DAEMON-005:
/// Malformed `flow_env`, the manifests of both formats, and stored `auto` opt-outs.
#[test]
fn req_daemon_010_016_flow_env_and_manifests() {
    let env = IsolatedEnv::new();
    env.env_driver("ssh");
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());

    // REQ-DAEMON-010: malformed flow_env rejected with 400
    let bad_env = client.call(
        "flows.check",
        json!({
            "workspace": env.workspace.to_string_lossy(),
            "flow": "missing",
            "flow_env": "://invalid"
        }),
    );
    assert_eq!(bad_env["error"]["code"].as_i64(), Some(400));

    // REQ-DAEMON-016: a driver of either format is installed as its manifest says it is.
    let source = env.tmp.path().join("legacy-drv");
    std::fs::create_dir_all(&source).unwrap();
    let manifest = |format: &str, rest: &str| {
        let said = format!(
            "format = \"{format}\"\ntype = \"env-driver\"\nid = \"legacy\"\nname = \"Legacy\"\n{rest}\n"
        );
        std::fs::write(source.join("hmz.toml"), said).unwrap();
    };
    let mut installs = || {
        let source = json!({ "source": source.to_string_lossy() });
        client.call("envdrivers.install", source)
    };
    manifest("0", "[driver]\nobject = \"legacy_driver:LegacyDriver\"");
    let legacy = installs();
    assert!(legacy.get("result").is_some(), "{legacy}");
    manifest("1", "[exec]\ncommand = [\"./legacy\"]");
    let own = installs();
    assert!(own.get("result").is_some(), "{own}");
    // Neither says what is to be run.
    for (format, rest) in [
        ("0", "[driver]"),
        ("0", "[exec]\ncommand = [\"./legacy\"]"),
        ("1", "[driver]\nobject = \"x:Y\""),
        ("1", "[exec]\ncommand = []"),
        ("2", "[exec]\ncommand = [\"./legacy\"]"),
    ] {
        manifest(format, rest);
        let refused = installs();
        assert_eq!(refused["error"]["code"].as_i64(), Some(400), "{refused}");
    }

    // INV-DAEMON-005 PBT (>= 100 trials): non-opt-in machines never auto-selected
    for i in 0..100u32 {
        let mname = format!("prod-{i}");
        let set_res = client.call(
            "machines.set",
            json!({
                "driver": "ssh",
                "name": mname,
                "config": { "host": format!("prod{i}.example") },
                "auto": false
            }),
        );
        assert!(set_res.get("result").is_some());
    }
    let listed = client.call("machines.list", json!({}));
    for i in 0..100u32 {
        let mname = format!("prod-{i}");
        let entry = find_entry(&listed["result"]["machines"], "ssh", &mname);
        assert_eq!(entry["auto"].as_bool(), Some(false));
    }
}

/// REQ-DAEMON-005: a second `epic.start` on a host whose epic is going is refused with 409.
///
/// Red until runs really start: the earlier stub passed this by setting a string. The requirements
/// it also claimed (REQ-DAEMON-011 to REQ-DAEMON-014, INV-DAEMON-006) need a running flow.
#[test]
#[ignore = "epic.start is not implemented yet"]
fn req_daemon_005_exclusive_epic_start() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());

    // REQ-DAEMON-005, REQ-DAEMON-011..014, INV-DAEMON-006:
    // Verify hosts.open / epic.attach / epic.start exclusivity (409 on double start)
    let opened = client.call(
        "hosts.open",
        json!({ "workspace": env.workspace.to_string_lossy() }),
    );
    assert!(
        opened.get("result").is_some(),
        "hosts.open failed: {opened}"
    );

    let att = client.call(
        "epic.attach",
        json!({ "workspace": env.workspace.to_string_lossy() }),
    );
    let sub = att["result"]["sub"]
        .as_str()
        .expect("sub missing")
        .to_owned();
    let s1 = client.call("epic.start", json!({ "sub": sub, "task": "first" }));
    assert!(s1.get("result").is_some(), "first epic.start failed: {s1}");
    let s2 = client.call("epic.start", json!({ "sub": sub, "task": "second" }));
    assert_eq!(s2["error"]["code"].as_i64(), Some(409));
}
