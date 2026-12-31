//! What the daemon does with the home of a release before 0.4: nothing (hmz-daemon(1),
//! `HUMANIZE_HOME`; effects.yaml, `~/.hmz`).

mod common;

use std::collections::BTreeMap;
use std::io::Read;
use std::os::unix::fs::{MetadataExt, PermissionsExt};
use std::path::{Path, PathBuf};

use common::{DaemonGuard, IsolatedEnv, RpcClient};
use serde_json::{Value, json};

/// What each file and directory of a tree is: its mode, when it was written, and what it holds.
type Tree = BTreeMap<PathBuf, (u32, i64, i64, Vec<u8>)>;

fn tree(at: &Path) -> Tree {
    let all = walkdir::WalkDir::new(at).into_iter().map(Result::unwrap);
    all.map(|one| {
        let said = std::fs::symlink_metadata(one.path()).unwrap();
        let holds = said.is_file().then(|| std::fs::read(one.path()).unwrap());
        let is = (said.mode(), said.mtime(), said.mtime_nsec());
        let held = (is.0, is.1, is.2, holds.unwrap_or_default());
        (one.path().to_owned(), held)
    })
    .collect()
}

fn put(at: &Path, text: &str) {
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, text).unwrap();
}

/// A home as 0.3 left it: its settings, a flow, an account with its key, a run and a chat.
fn home(at: &Path, workspace: &Path) {
    put(
        &at.join("settings.yaml"),
        "enable_sentry: false\nruntimes: {ssh: {old: {host: h}}}\nnous: {old: {graph: claude/m}}\n",
    );
    put(
        &at.join("flows/old/hmz.toml"),
        "format = \"0\"\nid = \"old\"\ntype = \"flow\"\n",
    );
    put(&at.join("flows/old/__init__.py"), "");
    let key = at.join("providers/claude/old/provider.json");
    put(
        &key,
        "{\"way\": \"key\", \"env\": {\"ANTHROPIC_API_KEY\": \"secret\"}}",
    );
    std::fs::set_permissions(&key, std::fs::Permissions::from_mode(0o600)).unwrap();
    for (kind, record, said) in [
        (
            "epics",
            "epic.jsonl",
            json!({"kind": "flow", "flow": "old"}),
        ),
        ("chats", "chat.jsonl", json!({"agents": []})),
    ] {
        let mut began = json!({
            "event": "began", "at": "2026-01-02T03:04:05.000Z", "task": "of old",
            "workspace": workspace,
        });
        let said = said.as_object().unwrap().clone();
        began.as_object_mut().unwrap().extend(said);
        let one = at.join(kind).join("-w/20260102T030405.000Z-aaaaaa");
        put(&one.join(record), &format!("{began}\n"));
    }
    put(&at.join("history.jsonl"), "{\"task\": \"of old\"}\n");
}

fn started(env: &IsolatedEnv, named: &Path) -> (DaemonGuard, RpcClient) {
    let mut command = env.cmd();
    command.env("HUMANIZE_HOME", named);
    let daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    (daemon, client)
}

/// Ends a daemon, and answers what it wrote to standard error.
fn said(mut daemon: DaemonGuard) -> String {
    // SAFETY: a plain system call on a child not waited for yet.
    unsafe { libc::kill(daemon.0.id().cast_signed(), libc::SIGTERM) };
    let mut said = String::new();
    let mut from = daemon.0.stderr.take().unwrap();
    from.read_to_string(&mut said).unwrap();
    daemon.0.wait().unwrap();
    said
}

/// Files, "`HUMANIZE_HOME`": neither the home the variable names nor `~/.hmz` is read or changed,
/// nothing of either is listed, nothing is said of it, and no record of a look at it is kept.
#[test]
fn a_home_of_0_3_is_neither_read_nor_changed() {
    let env = IsolatedEnv::new();
    let root = env.tmp.path().to_owned();
    let homes = [root.join(".hmz"), root.join("named")];
    for one in &homes {
        home(one, &env.workspace);
    }
    // What 0.3 kept of LiteLLM and of mirrors, beside its home.
    put(
        &root.join(".cache/humanize/litellm/sessions/one.jsonl"),
        "{}\n",
    );
    let old = || -> Vec<Tree> {
        let mut all: Vec<_> = homes.iter().map(|one| tree(one)).collect();
        all.push(tree(&root.join(".cache")));
        all
    };
    let was = old();

    let (daemon, mut client) = started(&env, &homes[1]);
    for (method, list) in [
        ("runs.list", "runs"),
        ("chat.list", "chats"),
        ("workspaces.list", "workspaces"),
        ("nous.list", "nous"),
    ] {
        assert_eq!(client.does(method, json!({}))[list], json!([]), "{method}");
    }
    for method in ["accounts.list", "machines.list", "flows.list"] {
        let params = json!({"workspace": env.workspace});
        let params = if method == "flows.list" {
            params
        } else {
            json!({})
        };
        let listed = client.does(method, params).to_string();
        for old in ["\"old\"", "@user/old", "@local/old", ".hmz"] {
            assert!(!listed.contains(old), "{method} {old}: {listed}");
        }
    }
    client.does("settings.set", json!({"details": true}));
    drop(client);
    assert_eq!(said(daemon), "");

    assert_eq!(old(), was);
    for one in ["migration.json", ".migration.lock"] {
        assert!(!root.join("state/hmz").join(one).exists(), "{one}");
    }
}

/// What an earlier release noted of its look at such a home is no more read than the home, and
/// stays as it is.
#[test]
fn the_record_of_a_migration_stays_as_it_is() {
    for text in [
        "{\"version\": 2}",
        "{\"version\": 1, \"phase\": \"copying\", \"found\": true}\n",
    ] {
        let env = IsolatedEnv::new();
        let at = env.tmp.path().join("state/hmz/migration.json");
        put(&at, text);
        let (daemon, _client) = started(&env, Path::new(""));
        assert_eq!(said(daemon), "");
        assert_eq!(std::fs::read_to_string(&at).unwrap(), text);
    }
}

/// openrpc.json `runs.list`, `chat.list`: a chat that 0.2 kept as an epic is an epic as any other,
/// and is not changed. openrpc.json `EpicRow.folderless`: nor is a directory in the system's own
/// temporary one, where 0.2 and 0.3 made those of no folder, told from a folder somebody made.
#[test]
fn a_chat_that_was_kept_as_an_epic_is_listed_as_one() {
    let env = IsolatedEnv::new();
    let root = env.tmp.path().canonicalize().unwrap();
    let uid = nix::unistd::getuid();
    let epics = env.data.join("hmz/epics");
    let places = [
        root.join(format!("humanize-{uid}/nofolder/one")),
        root.join("hmz-abcd1234"),
    ];
    let said = [json!({"kind": "chat"}), json!({"flow": "chat"})];
    let mut made = Vec::new();
    for (at, (place, said)) in places.iter().zip(said).enumerate() {
        std::fs::create_dir_all(place).unwrap();
        let mut began = json!({
            "event": "began", "at": "2026-01-02T03:04:05.000Z", "task": "hello",
            "workspace": place, "agents": [],
        });
        let said = said.as_object().unwrap().clone();
        began.as_object_mut().unwrap().extend(said);
        let flat = place
            .to_str()
            .unwrap()
            .replace(|one: char| !one.is_ascii_alphanumeric(), "-");
        let one = epics
            .join(flat)
            .join(format!("20260102T03040{at}.000Z-aaaaaa"));
        put(&one.join("epic.jsonl"), &format!("{began}\n"));
        made.push(one);
    }
    // Each of the epics: what may be picked up is asked under a lock beside them.
    let held = || made.iter().map(|one| tree(one)).collect::<Vec<_>>();
    let was = held();
    let (_daemon, mut client) = started(&env, Path::new(""));
    let listed = client.does("runs.list", json!({}));
    let of = |key: &str| -> Vec<Value> {
        let all = listed["runs"].as_array().unwrap().iter();
        all.map(|one| one[key].clone()).collect()
    };
    assert_eq!(of("workspace"), [json!(places[1]), json!(places[0])]);
    assert_eq!(of("folderless"), [json!(false), json!(false)]);
    assert_eq!(of("kind"), [json!("flow"), json!("flow")]);
    assert_eq!(client.does("chat.list", json!({}))["total"], json!(0));
    let name = &of("name")[1];
    assert_eq!(
        client.does("runs.get", json!({"name": name}))["task"],
        "hello"
    );
    assert_eq!(
        client.call("chat.get", json!({"chat": name}))["error"]["code"],
        json!(404)
    );
    let listed = client.does("workspaces.list", json!({}))["workspaces"].clone();
    let listed: Vec<_> = listed
        .as_array()
        .unwrap()
        .iter()
        .map(|one| &one["path"])
        .cloned()
        .collect();
    for place in &places {
        assert!(listed.contains(&json!(place)), "{listed:?}");
    }
    assert_eq!(held(), was);
}
