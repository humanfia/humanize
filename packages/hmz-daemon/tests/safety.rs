//! Black-box tests that no call destroys what the user keeps, and that none claims to have read
//! what is not there. Derived from `protocol/daemon/{openrpc.json,asyncapi.yaml,schemas}`.

mod common;

use std::path::Path;

use rand::RngExt;
use serde_json::{Value, json};

use common::{IsolatedEnv, RpcClient};

fn local(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

fn closed(client: &mut RpcClient) -> bool {
    client.is_closed_unanswered()
}

fn preamble(env: &IsolatedEnv, line: &str) -> RpcClient {
    let mut client = RpcClient::connect(&env.ingress_sock());
    client.send_raw(line);
    client
}

fn put(path: &Path, text: &str) {
    std::fs::create_dir_all(path.parent().unwrap()).unwrap();
    std::fs::write(path, text).unwrap();
}

/// REQ-DAEMON-004: `ingress.sock` admits only the name of a currently valid secret, and closes
/// every other preamble unanswered (asyncapi.yaml, server `ingress`).
#[test]
fn req_daemon_004_ingress_admits_only_a_held_secret() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut trusted = local(&env);
    assert!(
        trusted
            .call("secrets.generate", json!({ "name": "phone" }))
            .get("result")
            .is_some()
    );

    for line in [
        r#"{"trusted":false,"device":"stranger"}"#,
        r#"{"trusted":false,"device":"local"}"#,
        r#"{"trusted":false,"device":"Phone"}"#,
        r#"{"trusted":true,"device":"phone"}"#,
        r#"{"trusted":false,"device":"phone","more":1}"#,
        r#"{"trusted":false}"#,
    ] {
        let mut client = preamble(&env, line);
        client
            .send_unless_closed(r#"{"jsonrpc":"2.0","id":1,"method":"rpc.discover","params":{}}"#);
        assert!(closed(&mut client), "admitted by {line}");
    }

    let mut phone = preamble(&env, r#"{"trusted":false,"device":"phone"}"#);
    assert!(phone.hello().get("result").is_some());

    // Revoked: the session it admitted is closed, and it admits no other.
    let gone = trusted.call("secrets.revoke", json!({ "name": "phone" }));
    assert!(gone.get("result").is_some(), "{gone}");
    assert!(closed(&mut phone), "a revoked device kept its session");
    let mut again = preamble(&env, r#"{"trusted":false,"device":"phone"}"#);
    again.send_unless_closed(r#"{"jsonrpc":"2.0","id":1,"method":"rpc.discover","params":{}}"#);
    assert!(closed(&mut again), "a revoked device was admitted");
}

/// REQ-DAEMON-006: a settings file that cannot be read is refused, and never written over.
#[test]
fn req_daemon_006_an_unreadable_settings_file_is_left_alone() {
    let env = IsolatedEnv::new();
    let broken = "[look]\ntheme = \"dark\"\n[machines.ssh.lab\nhost = \"lab\"\n";
    put(&env.settings_toml(), broken);
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let ws = env.workspace.to_string_lossy().to_string();
    for (method, params) in [
        (
            "machines.set",
            json!({ "driver": "ssh", "name": "x", "config": { "host": "x" } }),
        ),
        ("machines.remove", json!({ "driver": "ssh", "name": "lab" })),
        ("workspaces.add", json!({ "workspace": ws })),
        ("workspaces.forget", json!({ "workspace": ws })),
        ("settings.set", json!({ "every_epic": true })),
    ] {
        let said = client.call(method, params);
        assert!(said.get("error").is_some(), "{method} answered {said}");
        assert_eq!(
            std::fs::read_to_string(env.settings_toml()).unwrap(),
            broken,
            "{method} wrote over the file"
        );
    }
}

/// INV-DAEMON-002: a secrets file that cannot be read is refused, and never written over.
#[test]
fn inv_daemon_002_an_unreadable_secrets_file_is_left_alone() {
    let env = IsolatedEnv::new();
    let at = env.data.join("hmz").join("secrets.json");
    let broken = "{\"phone\": {\"secret\": ";
    put(&at, broken);
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    for (method, params) in [
        ("secrets.generate", json!({ "name": "tablet" })),
        ("secrets.rotate", json!({ "name": "phone" })),
        ("secrets.revoke", json!({ "name": "phone" })),
    ] {
        let said = client.call(method, params);
        assert!(said.get("error").is_some(), "{method} answered {said}");
        assert_eq!(std::fs::read_to_string(&at).unwrap(), broken, "{method}");
    }
}

/// REQ-DAEMON-076: secrets that are there and cannot be read are said to be so, naming the file,
/// and are never listed as none; where there is no file, there are none.
#[test]
fn req_daemon_076_unreadable_secrets_are_said() {
    let env = IsolatedEnv::new();
    let at = env.data.join("hmz").join("secrets.json");
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    assert!(!at.exists());
    assert_eq!(client.does("secrets.list", json!({})), json!([]));
    for broken in ["{", "", "[]"] {
        put(&at, broken);
        let said = client.call("secrets.list", json!({}));
        assert_eq!(said["error"]["code"], -32603, "{broken:?}: {said}");
        let why = said["error"]["message"].as_str().unwrap();
        assert!(why.contains(at.to_str().unwrap()), "{broken:?}: {why}");
        assert_eq!(std::fs::read_to_string(&at).unwrap(), broken);
    }
    put(&at, "{}");
    assert_eq!(client.does("secrets.list", json!({})), json!([]));
}

/// INV-DAEMON-001: whatever id a call names, nothing outside that id's own directory is deleted.
#[test]
fn inv_daemon_001_no_id_reaches_another_directory() {
    let env = IsolatedEnv::new();
    let keep = [
        env.data.join("hmz").join("chats").join("mine").join("kept"),
        env.data.join("hmz").join("epics").join("1").join("kept"),
        env.data
            .join("hmz")
            .join("envdrivers")
            .join("d")
            .join("kept"),
        env.data
            .join("hmz")
            .join("harnessdrivers")
            .join("d")
            .join("kept"),
        env.workspace.join("kept"),
        env.tmp.path().join("kept"),
    ];
    for one in &keep {
        put(one, "mine");
    }
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);

    let mut ids: Vec<String> = ["", ".", "..", "../..", "../../..", "/", "./", "../chats"]
        .iter()
        .map(ToString::to_string)
        .collect();
    ids.push(env.workspace.to_string_lossy().to_string());
    let mut rng = rand::rng();
    let parts = ["..", ".", "", "chats", "epics", "hmz", "workspace", "data"];
    while ids.len() < 120 {
        let n = rng.random_range(1..6);
        let one: Vec<&str> = (0..n)
            .map(|_| parts[rng.random_range(0..parts.len())])
            .collect();
        ids.push(one.join("/"));
    }
    for id in &ids {
        for (method, key) in [
            ("chat.delete", "chat"),
            ("envdrivers.remove", "id"),
            ("harnessdrivers.remove", "id"),
        ] {
            let said = client.call(method, json!({ key: id }));
            for one in &keep {
                assert!(one.exists(), "{method} {id:?} deleted {one:?}: {said}");
            }
        }
    }
}

/// INV-DAEMON-002: workspaces are the table settings.schema.json declares, entries kept.
#[test]
fn inv_daemon_002_workspaces_are_kept_as_the_schema_has_them() {
    let env = IsolatedEnv::new();
    put(
        &env.settings_toml(),
        "[workspaces.\"/srv/one\"]\nflow = \"chat\"\n",
    );
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    let ws = env.workspace.canonicalize().unwrap();
    let ws = ws.to_string_lossy().to_string();
    let added = client.call("workspaces.add", json!({ "workspace": ws }));
    assert_eq!(added["result"]["kept"], json!(ws), "{added}");
    let held: toml::Value = std::fs::read_to_string(env.settings_toml())
        .unwrap()
        .parse()
        .unwrap();
    assert_eq!(
        held["workspaces"]["/srv/one"]["flow"].as_str(),
        Some("chat")
    );
    assert!(held["workspaces"][ws.as_str()].is_table());

    let gone = client.call("workspaces.forget", json!({ "workspace": ws }));
    assert!(gone.get("result").is_some(), "{gone}");
    let held = std::fs::read_to_string(env.settings_toml()).unwrap();
    assert!(held.contains("/srv/one") && !held.contains(&ws), "{held}");
}

/// openrpc.json `hosts.env.write`: with no epic going there is nowhere to write, and nothing is
/// written. What is written where there is one, `tests/desk/outsiders.rs` holds.
#[test]
fn hosts_env_write_writes_nothing_with_no_epic_going() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    for text in ["abcd", "aGVsbG8=", "plain text", ""] {
        let said = client.call(
            "hosts.env.write",
            json!({
                "workspace": env.workspace.to_string_lossy(),
                "env": "workspace",
                "path": "sub/file.txt",
                "text": text,
            }),
        );
        assert_eq!(said["error"]["code"], 409, "{said}");
        assert!(!env.workspace.join("sub").exists());
    }
}

/// REQ-DAEMON-001: what was said in a chat or a session that is not there is refused, and never
/// answered as though there had been one.
#[test]
fn req_daemon_001_a_trace_of_nothing_is_refused() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = local(&env);
    for (method, params) in [
        ("chat.get", json!({"chat": "none", "trace": true})),
        (
            "chat.harness.get",
            json!({"workspace": env.workspace, "harness": "claude", "session": "s", "trace": true}),
        ),
    ] {
        let said = client.call(method, params);
        assert_eq!(said["error"]["code"], json!(404), "{method}: {said}");
    }
    let _: Value = client.call("rpc.discover", json!({}));
}
