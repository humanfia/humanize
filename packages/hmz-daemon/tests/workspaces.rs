//! `workspaces.*` and `paths.*`: the directories there are to work in.

mod common;

use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::process::Command;

use common::flows::{hears, leaves, tasked, waits};
use common::pythons::{installed_alone, script, started_as};
use common::{IsolatedEnv, RpcClient};
use hmz_daemon::coganchor::program::platform;
use serde_json::{Value, json};

fn client(env: &IsolatedEnv) -> RpcClient {
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    client
}

fn put(env: &IsolatedEnv, at: &str, text: &str) {
    let at = env.tmp.path().join(at);
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, text).unwrap();
}

/// openrpc.json `Workspaces`: each once, the client's own first, then the newest had, then those
/// only written down.
#[test]
fn workspaces_are_listed_with_what_was_had_in_them() {
    let env = IsolatedEnv::new();
    let root = env.tmp.path().canonicalize().unwrap();
    let at = |name: &str| root.join(name).to_string_lossy().into_owned();
    for name in ["old", "new"] {
        std::fs::create_dir(root.join(name)).unwrap();
    }
    for (name, began, ai) in [
        ("old", "2026-01-01T00:00:00.000Z", false),
        ("new", "2026-01-02T00:00:00.000Z", false),
        ("hers", "2026-01-03T00:00:00.000Z", true),
    ] {
        let line = json!({
            "event": "began", "at": began, "task": "hi", "workspace": at(name),
            "agent": { "role": "assistant", "backend": "claude", "model": "m" }, "ai": ai,
        });
        put(
            &env,
            &format!("data/hmz/chats/-{name}/{name}1/chat.jsonl"),
            &format!("{line}\n"),
        );
    }
    // What is no conversation there is passed over.
    let conversations = "- text\n- 3\n- {record: old1x}\n";
    put(&env, "data/hmz/ai/m/conversations.yaml", conversations);
    put(
        &env,
        "config/hmz/settings.toml",
        &format!("[workspaces.{:?}]\n[workspaces.\"/gone/one\"]\n", at("old")),
    );
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let entry = |name: &str, chats: u32, last: &str, here: bool| {
        json!({
            "path": at(name), "name": name, "epics": 0, "chats": chats, "last": last,
            "running": false, "here": here, "there": true,
        })
    };
    let gone = json!({
        "path": "/gone/one", "name": "one", "epics": 0, "chats": 0, "last": "",
        "running": false, "here": false, "there": false,
    });
    let expected = json!({ "here": at("workspace"), "workspaces": [
        entry("workspace", 0, "", true),
        entry("new", 1, "2026-01-02T00:00:00.000Z", false),
        entry("old", 1, "2026-01-01T00:00:00.000Z", false),
        gone,
    ] });
    let here = json!({ "here": env.workspace });
    assert_eq!(client.does("workspaces.list", here), expected);

    let added = client.does("workspaces.add", json!({ "workspace": env.workspace }));
    assert_eq!(added["kept"], json!(at("workspace")));
    assert_eq!(added["here"], json!(""));
    let paths = |said: &Value| -> Vec<String> {
        let all = said["workspaces"].as_array().unwrap().iter();
        all.map(|one| one["path"].as_str().unwrap().to_owned())
            .collect()
    };
    assert_eq!(
        paths(&added),
        [at("new"), at("old"), "/gone/one".into(), at("workspace")]
    );
    let gone = client.does("workspaces.forget", json!({ "workspace": "/gone/one" }));
    assert_eq!(paths(&gone), [at("new"), at("old"), at("workspace")]);
    let missing = client.call("workspaces.add", json!({ "workspace": "/no/such" }));
    assert_eq!(
        missing["error"],
        json!({ "code": 404, "message": "There is no directory /no/such." })
    );
}

/// openrpc.json `Workspaces`: one something goes in comes after the client's own, as running,
/// and before those something was had in.
#[test]
fn a_workspace_an_epic_runs_in_is_listed_second() {
    let env = IsolatedEnv::new();
    let root = env.tmp.path().canonicalize().unwrap();
    std::fs::create_dir(root.join("here")).unwrap();
    let line = json!({
        "event": "began", "at": "2999-01-01T00:00:00.000Z", "task": "hi",
        "workspace": root.join("had"),
        "agent": { "role": "assistant", "backend": "claude", "model": "m" },
    });
    put(
        &env,
        "data/hmz/chats/-had/had1/chat.jsonl",
        &format!("{line}\n"),
    );
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let sub = client.does("epic.attach", json!({ "workspace": env.workspace }))["sub"].clone();
    client.does("epic.start", tasked(&env, &sub, "wait"));
    waits(&env);
    let listed = |client: &mut RpcClient| {
        let said = client.does("workspaces.list", json!({ "here": root.join("here") }));
        let all = said["workspaces"].as_array().unwrap().iter();
        let all = all.map(|one| (one["name"].clone(), one["running"].clone()));
        all.collect::<Vec<_>>()
    };
    let one = |name: &str, running: bool| (json!(name), json!(running));
    let going = [
        one("here", false),
        one("workspace", true),
        one("had", false),
    ];
    assert_eq!(listed(&mut client), going);
    client.does("epic.stop", json!({ "sub": sub }));
    hears(&mut client, "ended");
    leaves(&env, &mut client);
    assert_eq!(
        listed(&mut client),
        [
            one("here", false),
            one("had", false),
            one("workspace", false)
        ]
    );
}

/// openrpc.json `workspaces.list`: a folderless workspace that whoever cleans the machine took is made again where
/// it was, for its owner alone, and is nobody's folder to pick.
#[test]
fn a_folderless_workspace_is_made_again_and_never_listed() {
    let env = IsolatedEnv::new();
    let root = env.tmp.path().canonicalize().unwrap();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let gone = root.join("state/hmz/nofolder/tmp12345678");
    let said = client.does("workspaces.add", json!({ "workspace": gone }));
    assert_eq!(said["kept"], json!(gone));
    assert_eq!(said["workspaces"], json!([]));
    let mode = std::fs::metadata(&gone).unwrap().permissions().mode();
    assert_eq!(mode & 0o777, 0o700);
    let beside = root.join("state/hmz/other/tmp12345678");
    let said = client.call("workspaces.add", json!({ "workspace": beside }));
    assert_eq!(said["error"]["code"], 404, "{said}");
    assert!(!beside.exists());
}

/// openrpc.json `paths.complete`: the directories a path could become, spelled as it was typed.
#[test]
fn paths_complete_as_typed() {
    let env = IsolatedEnv::new();
    for name in ["src/alpha", "src/beta", "src/.hidden"] {
        std::fs::create_dir_all(env.tmp.path().join(name)).unwrap();
    }
    put(&env, "src/afile", "");
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let root = env.tmp.path().to_string_lossy().into_owned();
    let mut completes =
        |typed: &str| client.does("paths.complete", json!({ "typed": typed }))["paths"].clone();
    assert_eq!(completes("~/src/"), json!(["~/src/alpha/", "~/src/beta/"]));
    assert_eq!(completes("~/src/a"), json!(["~/src/alpha/"]));
    assert_eq!(completes("~/src/."), json!(["~/src/.hidden/"]));
    assert_eq!(
        completes(&format!("{root}/sr")),
        json!([format!("{root}/src/")])
    );
    assert_eq!(completes("~/no/such"), json!([]));
    assert_eq!(completes("")[0], json!("~/cache/"));
}

/// openrpc.json `paths.list`: one directory, its directories first, `~` for the home.
#[test]
fn paths_list_one_directory() {
    let env = IsolatedEnv::new();
    for name in ["src/beta", "src/Alpha", "src/.hidden"] {
        std::fs::create_dir_all(env.tmp.path().join(name)).unwrap();
    }
    put(&env, "src/afile", "");
    std::os::unix::fs::symlink("round", env.tmp.path().join("round")).unwrap();
    let docker = env.env_driver("docker").join("hmz.toml");
    let manifest = std::fs::read_to_string(&docker).unwrap() + "here-default = true\n";
    std::fs::write(docker, manifest).unwrap();
    env.env_driver("ssh");
    std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
    std::fs::write(env.settings_toml(), "[machines.docker.box]\n").unwrap();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);
    let whole = env.tmp.path().canonicalize().unwrap();
    let whole = whole.to_string_lossy().into_owned();
    let dir = |name: &str| json!({ "name": name, "dir": true });
    let said = client.does("paths.list", json!({ "at": "~/src" }));
    let mut expected = json!({
        "at": "~/src", "whole": format!("{whole}/src"), "up": "~",
        "entries": [dir("Alpha"), dir("beta")], "more": 0,
    });
    assert_eq!(said, expected);
    let every = json!({ "at": "~/src", "files": true, "hidden": true });
    let file = json!({ "name": "afile", "dir": false });
    expected["entries"] = json!([dir(".hidden"), dir("Alpha"), dir("beta"), file]);
    assert_eq!(client.does("paths.list", every), expected);
    assert_eq!(
        client.does("paths.list", json!({ "at": "/" }))["up"],
        json!("")
    );
    for (at, why) in [
        ("~/none", "~/none cannot be read: No such file or directory"),
        ("~/src/afile", "~/src/afile cannot be read: Not a directory"),
        (
            "~/round",
            "~/round cannot be read: Too many levels of symbolic links",
        ),
    ] {
        let said = client.call("paths.list", json!({ "at": at }));
        assert_eq!(said["error"], json!({ "code": 404, "message": why }));
    }
    let there = |env: &str| json!({ "at": "~/src", "files": true, "hidden": true, "env": env });
    for env in ["local", "docker"] {
        assert_eq!(client.does("paths.list", there(env)), expected);
    }
    let unlisted = "The directories of docker@box cannot be listed from here; write the path.";
    let unsaved = "-e 'workspace=ssh@none/~/src': no ssh runtime is saved as 'none'; save one on the \
                   runtimes page of /settings";
    let nowhere = "-e 'workspace=nope/~/src': 'nope' is not a driver; one of docker, ssh";
    for (env, why) in [
        ("docker@box", unlisted),
        ("ssh@none", unsaved),
        ("nope", nowhere),
    ] {
        let said = client.call("paths.list", there(env));
        assert_eq!(said["error"], json!({ "code": 404, "message": why }));
    }
}

/// The double driver, answering to `ssh`.
fn ssh(env: &IsolatedEnv) -> PathBuf {
    let driver = env.env_driver("ssh");
    for one in std::fs::read_dir(common::double("env")).unwrap() {
        let one = one.unwrap();
        std::fs::copy(one.path(), driver.join(one.file_name())).unwrap();
    }
    let manifest = driver.join("hmz.toml");
    let said = std::fs::read_to_string(&manifest).unwrap();
    std::fs::write(&manifest, said.replace("\"double\"", "\"ssh\"")).unwrap();
    driver
}

/// openrpc.json `paths.list` with `env`: of the machine it names, which its driver brings up and
/// is told to close.
#[test]
fn paths_list_a_directory_of_a_machine() {
    let env = IsolatedEnv::new();
    let there = env.tmp.path().join("there");
    std::fs::create_dir_all(there.join("sub")).unwrap();
    std::fs::create_dir(there.join(".kept")).unwrap();
    std::fs::write(there.join("file"), "").unwrap();
    let driver = ssh(&env);
    std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
    std::fs::write(env.settings_toml(), "[machines.ssh.box]\n").unwrap();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);

    let at = there.to_string_lossy().into_owned();
    let asked = json!({ "at": at, "files": true, "env": "ssh@box" });
    let said = client.does("paths.list", asked);

    let entries = json!([{ "name": "sub", "dir": true }, { "name": "file", "dir": false }]);
    assert_eq!((&said["whole"], &said["entries"]), (&json!(at), &entries));
    let heard = std::fs::read_to_string(driver.join("heard.jsonl")).unwrap();
    assert_eq!(heard.matches("\"env.close\"").count(), 1, "{heard}");
    let missing = json!({ "at": format!("{at}/none"), "env": "ssh@box" });
    let refused = client.call("paths.list", missing);
    assert_eq!(refused["error"]["code"], 404, "{refused}");
    // Which leaves it no more brought up than one that was listed.
    let heard = std::fs::read_to_string(driver.join("heard.jsonl")).unwrap();
    assert_eq!(heard.matches("\"env.close\"").count(), 2, "{heard}");
    // Its files and its hidden ones are left out where they are not asked for, as this one's are.
    let mut names = |more: Value| {
        let mut asked = json!({ "at": at, "env": "ssh@box" });
        for (key, value) in more.as_object().unwrap() {
            asked[key] = value.clone();
        }
        let said = client.does("paths.list", asked)["entries"].clone();
        let all = said.as_array().unwrap().iter();
        all.map(|one| one["name"].as_str().unwrap().to_owned())
            .collect::<Vec<_>>()
    };
    assert_eq!(names(json!({})), ["sub"]);
    assert_eq!(names(json!({ "hidden": true })), [".kept", "sub"]);
}

/// openrpc.json `paths.list` with `env`: "`~` expanded": a directory under the home there is
/// answered whole, as the machine says it, and so is the one above it, which a client goes up to.
#[test]
fn paths_list_the_home_of_a_machine_whole() {
    let env = IsolatedEnv::new();
    let home = env.tmp.path().to_owned();
    std::fs::create_dir_all(home.join("work/repo")).unwrap();
    std::fs::write(home.join("work/notes.md"), "").unwrap();
    std::os::unix::fs::symlink("nowhere", home.join("work/link")).unwrap();
    ssh(&env);
    std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
    std::fs::write(env.settings_toml(), "[machines.ssh.box]\n").unwrap();
    let _daemon = env.spawn_foreground();
    let mut client = client(&env);

    for (at, whole) in [
        ("~/work", home.join("work")),
        ("~", home.clone()),
        ("", home.clone()),
    ] {
        let asked = json!({ "at": at, "files": true, "env": "ssh@box" });
        let said = client.does("paths.list", asked);
        let up = whole.parent().unwrap().to_string_lossy();
        let whole = whole.to_string_lossy();
        assert_eq!(
            (&said["whole"], &said["up"]),
            (&json!(whole), &json!(up)),
            "{at}"
        );
        if at == "~/work" {
            // Where a link leads is the machine's to say.
            let entry = |name: &str, dir: bool| json!({ "name": name, "dir": dir });
            let entries = [
                entry("link", true),
                entry("repo", true),
                entry("notes.md", false),
            ];
            assert_eq!(said["entries"], json!(entries));
        }
    }
    let refused = client.call("paths.list", json!({ "at": "~/none", "env": "ssh@box" }));
    assert_eq!(refused["error"]["code"], 404, "{refused}");
    let why = refused["error"]["message"].as_str().unwrap();
    assert!(why.starts_with("~/none cannot be read: "), "{why}");
}

/// openrpc.json `paths.list` with `env`: a machine that is not this one is reached through the
/// coganchor controller, and what keeps it from being reached is said.
#[test]
fn paths_list_reaches_another_machine_through_the_controller() {
    let env = IsolatedEnv::new();
    ssh(&env);
    let program = env.tmp.path().join("coganchor");
    script(&program, "echo 'coganchor: no way out' >&2");
    let settings = format!(
        "coganchor = {program:?}\n[machines.ssh.box]\nsandbox = {{ target = \"ssh://box\" }}\n"
    );
    std::fs::write(env.settings_toml(), settings).unwrap();
    let _daemon = env.spawn_foreground();
    let asked = json!({ "at": "/", "env": "ssh@box" });
    let refused = client(&env).call("paths.list", asked);
    assert_eq!(refused["error"]["code"], 404, "{refused}");
    let why = refused["error"]["message"].as_str().unwrap();
    assert!(why.contains("no way out"), "{why}");
}

/// A daemon installed in a directory, asked for a machine that is not this one: what it says of the
/// `coganchor` that is to reach it, which says no more here than which one it is.
fn reached_with(env: &IsolatedEnv, daemon: Command) -> String {
    ssh(env);
    let settings = "[machines.ssh.box]\nsandbox = { target = \"ssh://box\" }\n";
    std::fs::write(env.settings_toml(), settings).unwrap();
    let _daemon = env.spawns(daemon);
    let asked = json!({ "at": "/", "env": "ssh@box" });
    let refused = client(env).call("paths.list", asked);
    assert_eq!(refused["error"]["code"], 404, "{refused}");
    refused["error"]["message"].as_str().unwrap().to_owned()
}

/// Puts a `coganchor` that says which one it is where a `bin/` holds this machine's.
fn shelves(bin: &Path, which: &str) {
    let program = bin.join(platform()).join("coganchor");
    script(&program, &format!("echo 'coganchor: {which}' >&2"));
}

/// effects.yaml, `bin/*/coganchor`: the programs of a release are one directory, which a daemon
/// started through a symbolic link, to it or to that directory, finds them in all the same.
#[test]
fn a_daemon_runs_the_coganchor_beside_it_wherever_a_link_to_it_is() {
    for started in ["kept/hmz-daemon", "programs/hmz-daemon", "hmz-daemon"] {
        let env = IsolatedEnv::new();
        let at = |name: &str| env.tmp.path().join(name);
        shelves(&at("kept/bin"), "of its release");
        let daemon = installed_alone(&at("kept"), &env.cmd());
        symlink(at("kept"), at("programs")).unwrap();
        symlink(at("kept/hmz-daemon"), at("hmz-daemon")).unwrap();
        let why = reached_with(&env, started_as(&at(started), &daemon));
        assert!(why.contains("of its release"), "{started}: {why}");
    }
}

/// effects.yaml: no build is read from where a Python keeps its packages, which may be of another
/// release. Where there is none, it is said what gives one.
#[test]
fn a_daemon_runs_no_coganchor_of_a_python_package() {
    let env = IsolatedEnv::new();
    let package = env.tmp.path().join("site/hmz");
    shelves(&package.join("coganchor/bin"), "of the package");
    let answer = json!({
        "hmz.flows": "/x", "hmz.drivers": "/x", "hmz.envdrivers": "/x",
        "hmz.harnessdrivers": package.join("harnessdrivers"), "path": [],
        "version": "3.13.0", "implementation": "cpython", "platform": "linux-x86_64",
    });
    let python = env.tmp.path().join("python3");
    script(&python, &format!("echo '{answer}'"));
    let mut daemon = installed_alone(&env.tmp.path().join("alone"), &env.cmd());
    daemon.env("HMZ_PYTHON", &python);
    let why = reached_with(&env, daemon);
    assert!(
        why.contains("no coganchor is built for this machine"),
        "{why}"
    );
    assert!(why.contains("cargo build --locked -p coganchor"), "{why}");
    assert!(why.contains("the setting coganchor"), "{why}");
}
