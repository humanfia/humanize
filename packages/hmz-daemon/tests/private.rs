//! What is kept of its user's: written over by no change that could not read it, and readable by
//! nobody else.

mod common;

use std::collections::BTreeSet;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;
use std::process::Stdio;

use common::drivers::{Driver, daemon, settings};
use common::{DaemonGuard, IsolatedEnv, RpcClient};
use serde_json::{Value, json};

fn client(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

fn mode(at: &Path) -> u32 {
    let found = at.symlink_metadata();
    let found = found.unwrap_or_else(|why| panic!("{}: {why}", at.display()));
    found.permissions().mode() & 0o7777
}

fn names(at: &Path) -> BTreeSet<String> {
    let all = std::fs::read_dir(at).unwrap().map(|one| one.unwrap());
    all.map(|one| one.file_name().into_string().unwrap())
        .collect()
}

/// REQ-DAEMON-024: settings that are there and cannot be opened are no empty ones, which a change
/// would write over: nothing is set, and what is there stays.
#[test]
fn req_daemon_024_settings_that_cannot_be_opened_are_not_written_over() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let at = env.settings_toml();
    // Nobody opens a directory as a file, root among them.
    std::fs::remove_file(&at).unwrap();
    std::fs::create_dir(&at).unwrap();
    std::fs::write(at.join("kept"), "mine").unwrap();
    assert_eq!(
        client.does("settings.get", json!({}))["details"],
        json!(false)
    );
    let here = env.workspace.to_str().unwrap();
    for (method, params) in [
        ("settings.set", json!({"details": true})),
        ("settings.set", json!({"listen": []})),
        ("workspaces.add", json!({"workspace": here})),
    ] {
        let said = client.call(method, params);
        let why = said["error"]["message"].as_str().unwrap_or_default();
        let named = "settings.toml cannot be read: correct or remove it";
        assert!(why.contains(named), "{method}: {said}");
    }
    assert_eq!(std::fs::read_to_string(at.join("kept")).unwrap(), "mine");
}

/// Where there are no settings each is its default, reading them makes none, and those a change
/// makes are their user's alone to read.
#[test]
fn settings_made_new_are_private() {
    let env = IsolatedEnv::new();
    let at = env.settings_toml();
    std::fs::remove_file(&at).unwrap();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    assert_eq!(
        client.does("settings.get", json!({}))["details"],
        json!(false)
    );
    assert!(!at.exists());
    client.does("settings.set", json!({"details": true}));
    let held: toml::Table = std::fs::read_to_string(&at).unwrap().parse().unwrap();
    assert_eq!(held["details"], toml::Value::Boolean(true));
    assert_eq!(mode(&at), 0o600);
}

/// A `settings.yaml` of an earlier release beside the settings is neither read, nor moved, nor
/// changed.
#[test]
fn settings_of_an_earlier_release_beside_the_settings_stay_as_they_are() {
    let env = IsolatedEnv::new();
    let former = env.settings_toml().with_file_name("settings.yaml");
    let said = "details: true\nharness_sessions: true\n";
    std::fs::write(&former, said).unwrap();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let shown = client.does("settings.get", json!({}));
    assert_eq!(shown["details"], json!(false));
    client.does("settings.set", json!({"reports": false, "details": false}));
    assert_eq!(std::fs::read_to_string(&former).unwrap(), said);
    let held = std::fs::read_to_string(env.settings_toml()).unwrap();
    assert!(!held.contains("harness_sessions"), "{held}");
    let beside = names(former.parent().unwrap());
    let moved: Vec<_> = beside
        .iter()
        .filter(|one| one.contains("migrated"))
        .collect();
    assert!(moved.is_empty(), "{beside:?}");
}

/// The machine directory a daemon makes is its user's alone, and so is the name it gives it, which
/// is written with nothing left beside it.
#[test]
fn a_machine_directory_made_new_is_private() {
    let env = IsolatedEnv::new();
    let runtime = env.tmp.path().join("new");
    std::fs::create_dir(&runtime).unwrap();
    std::fs::set_permissions(&runtime, PermissionsExt::from_mode(0o700)).unwrap();
    let mut command = env.cmd();
    command.env("XDG_RUNTIME_DIR", &runtime).arg("run");
    command.stdout(Stdio::null()).stderr(Stdio::null());
    let mut daemon = DaemonGuard(command.spawn().unwrap());
    let machine = runtime.join("hmz");
    daemon.comes_up(&machine.join("daemon.sock"));
    let mut client = RpcClient::connect(&machine.join("daemon.sock"));
    assert!(client.hello().get("result").is_some());
    assert_eq!(mode(&machine), 0o700);
    assert_eq!(mode(&machine.join("name")), 0o600);
    let all = names(&machine);
    let left: Vec<_> = all.iter().filter(|one| one.starts_with(".name")).collect();
    assert!(left.is_empty(), "{all:?}");
}

/// openrpc.json `epic.attach`: each folderless workspace is a new directory, its user's alone, and
/// each new chat has a slot of its own.
#[test]
fn folderless_workspaces_are_private_and_each_a_new_one() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let mut makes = || {
        let asked = json!({"slot": "chat:", "scratch": true});
        let made = client.does("epic.attach", asked);
        ["workspace", "slot"].map(|name| made[name].as_str().unwrap().to_owned())
    };
    let ([one, slot], [two, other]) = (makes(), makes());
    assert_ne!(one, two);
    assert_ne!(slot, other);
    assert!(slot.starts_with("chat:") && slot != "chat:", "{slot}");
    for made in [&one, &two] {
        let made = Path::new(made);
        assert_eq!(mode(made), 0o700);
        assert_eq!(mode(made.parent().unwrap()), 0o700);
        assert!(names(made).is_empty());
    }
}

/// A home with one harness, whose accounts are keys and sign-ins.
fn accounts() -> (IsolatedEnv, DaemonGuard) {
    let env = IsolatedEnv::new();
    settings(&env, "");
    let ways = json!([
        {"name": "key", "about": "a key",
         "asks": [{"env": "ONE_KEY", "about": "the key", "secret": true}]},
        {"name": "sign-in", "about": "its own sign-in", "argv": ["one", "login"]},
    ]);
    Driver::install(&env, "one", 1, &[], json!({"profile": {"ways": ways}}));
    let ways = json!([{"name": "token", "about": "a token",
        "asks": [{"env": "ONE_KEY", "about": "it", "secret": true}]}]);
    Driver::install(&env, "two", 2, &[], json!({"profile": {"ways": ways}}));
    let daemon = daemon(&env);
    (env, daemon)
}

fn named(listed: &Value) -> BTreeSet<&str> {
    let all = listed["accounts"].as_array().unwrap().iter();
    all.map(|one| one["name"].as_str().unwrap()).collect()
}

/// openrpc.json `accounts.create`, `accounts.login`: a name is one plain part of a path, so that no
/// account is kept anywhere but beside the others.
#[test]
fn an_account_is_named_by_one_plain_part_of_a_path() {
    let (env, _daemon) = accounts();
    let mut client = client(&env);
    let key = json!({"ONE_KEY": "sk-1"});
    let refused = [
        ".", "..", "../a", "a/b", "/a", ".hidden", "-x", "_x", "a b", "a\n", "a\0b", "\u{e9}",
    ];
    for name in refused {
        for (method, way, answers) in [
            ("accounts.create", "key", &key),
            ("accounts.login", "sign-in", &json!({})),
        ] {
            let asked = json!({"cli": "one", "name": name, "way": way, "answers": answers});
            let said = client.call(method, asked);
            assert_eq!(said["error"]["code"], 400, "{method} {name:?}: {said}");
            let why = said["error"]["message"].as_str().unwrap();
            assert!(why.contains("is not a valid account name"), "{why}");
        }
    }
    // One of no name is the machine's own, which nobody makes.
    for (method, way) in [("accounts.create", "key"), ("accounts.login", "sign-in")] {
        let asked = json!({"cli": "one", "name": "", "way": way, "answers": key});
        let said = client.call(method, asked);
        assert!(said.get("error").is_some(), "{method}: {said}");
    }
    assert!(!env.data.join("hmz/providers").exists());

    let taken = ["9", "a.b-c_1", "A"];
    for name in taken {
        let asked = json!({"cli": "one", "name": name, "way": "key", "answers": key});
        client.does("accounts.create", asked);
        let at = env.data.join("hmz/providers/one").join(name);
        assert!(at.join("provider.json").is_file());
    }
    let listed = client.does("accounts.list", json!({}));
    let all = named(&listed);
    assert!(taken.iter().all(|one| all.contains(one)), "{listed}");
}

/// openrpc.json `accounts.correct`: an account of variables of one's own takes any other, and keeps
/// each it had that is not answered. One that says no way in is such an account.
#[test]
fn variables_of_ones_own_are_kept_as_others_are_corrected() {
    let (env, _daemon) = accounts();
    let mut client = client(&env);
    let given = json!({"ONE_KEY": "sk-1", "ONE_REGION": "here"});
    let asked = json!({"cli": "one", "name": "mine", "way": "env", "answers": given});
    client.does("accounts.create", asked);
    let unsaid = env.data.join("hmz/providers/one/unsaid");
    std::fs::create_dir_all(&unsaid).unwrap();
    let was = json!({"env": given}).to_string();
    std::fs::write(unsaid.join("provider.json"), was).unwrap();

    for name in ["mine", "unsaid"] {
        let answers = json!({"ONE_REGION": "there", "ANOTHER": "new", "ONE_KEY": ""});
        let asked = json!({"cli": "one", "name": name, "answers": answers});
        let listed = client.does("accounts.correct", asked);
        assert!(!listed.to_string().contains("sk-1"));
        let mut all = listed["accounts"].as_array().unwrap().iter();
        let one = all.find(|one| one["name"] == name).unwrap();
        assert_eq!(one["way"], "env");
        let mut sets: Vec<_> = one["sets"].as_array().unwrap().iter().collect();
        sets.sort_by_key(|one| one.as_str());
        assert_eq!(sets, ["ANOTHER", "ONE_KEY", "ONE_REGION"]);
        let at = env.data.join("hmz/providers/one").join(name);
        let kept = std::fs::read_to_string(at.join("provider.json")).unwrap();
        let kept: Value = serde_json::from_str(&kept).unwrap();
        let whole = json!({"ONE_KEY": "sk-1", "ONE_REGION": "there", "ANOTHER": "new"});
        assert_eq!(kept["env"], whole, "{name}");
    }

    let bare = env.data.join("hmz/providers/one/bare/provider.json");
    std::fs::create_dir(bare.parent().unwrap()).unwrap();
    std::fs::write(bare, r#"{"env": {"ONE_KEY": "sk-1"}}"#).unwrap();
    let asked = json!({"cli": "one", "name": "bare", "into": "two"});
    let listed = client.does("accounts.copy", asked);
    let mut all = listed["accounts"].as_array().unwrap().iter();
    let copied = all.find(|one| one["cli"] == "two" && one["name"] == "bare");
    assert_eq!(copied.unwrap()["way"], "token", "{listed}");
    let kept = env.data.join("hmz/providers/two/bare/provider.json");
    let kept: Value = serde_json::from_str(&std::fs::read_to_string(kept).unwrap()).unwrap();
    assert_eq!(kept["env"], json!({"ONE_KEY": "sk-1"}));
}
