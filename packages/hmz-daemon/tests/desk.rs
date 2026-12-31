//! What frontends do in the environments a run holds: files, search, terminals and git.
//!
//! A run that holds real directories is driven by a host as a runner's link asks it to, and every
//! answer and message is held to `protocol/daemon/openrpc.json`. What needs no environment is
//! asked of the daemon itself, over its sockets.

mod common;
#[path = "desk/files.rs"]
mod files;
#[path = "desk/golden.rs"]
mod golden;
#[path = "desk/grepping.rs"]
mod grepping;
#[path = "desk/machine.rs"]
mod machine;
#[path = "desk/outsiders.rs"]
mod outsiders;
#[path = "desk/partial.rs"]
mod partial;
#[path = "desk/repositories.rs"]
mod repositories;
#[path = "desk/running.rs"]
mod running;
#[path = "desk/searching.rs"]
mod searching;
#[path = "desk/terminals.rs"]
mod terminals;

use std::path::{Path, PathBuf};

use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use common::{IsolatedEnv, RpcClient};
use machine::Machine;
use running::going;

const MIB: usize = 1 << 20;

/// What tells a file's digest: a Mac has another.
const DIGESTS: &[&str] = match cfg!(target_os = "macos") {
    true => &["shasum", "-a", "256"],
    false => &["sha256sum"],
};

/// What a grep says of a parenthesis nobody closed: that of a Mac in other words.
const UNCLOSED: &str = match cfg!(target_os = "macos") {
    true => "parentheses not balanced",
    false => "unmatched",
};

/// What a machine with nothing but its system has.
const TOOLS: &[&str] = &[
    "sh", "head", "git", "grep", "find", "tr", "cmp", "base64", "wc", "readlink", "cat", "tail",
    "cut", DIGESTS[0], "dirname", "xargs", "sed",
];

fn b64(data: impl AsRef<[u8]>) -> String {
    STANDARD.encode(data)
}

fn bytes(said: &Value) -> Vec<u8> {
    STANDARD.decode(said.as_str().unwrap()).unwrap()
}

fn sha(data: &[u8]) -> String {
    hex::encode(Sha256::digest(data))
}

fn put(root: &Path, name: &str, data: impl AsRef<[u8]>) -> PathBuf {
    let at = root.join(name);
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(&at, data).unwrap();
    at
}

/// Runs git in a directory as Ada, at a time that does not move.
fn git(root: &Path, args: &[&str]) -> String {
    let ran = std::process::Command::new("git")
        .args(["-c", "user.name=Ada", "-c", "user.email=ada@example.com"])
        .args(args)
        .current_dir(root)
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_NOSYSTEM", "1")
        .env("GIT_AUTHOR_DATE", "2026-01-02T03:04:05Z")
        .env("GIT_COMMITTER_DATE", "2026-01-02T03:04:05Z")
        .output()
        .unwrap();
    let said = String::from_utf8_lossy(&ran.stderr);
    assert!(
        ran.status.success() || args[0] == "merge",
        "{args:?}: {said}"
    );
    String::from_utf8_lossy(&ran.stdout).into_owned()
}

fn repository(root: &Path) {
    git(root, &["init", "-q", "-b", "main"]);
    for (name, value) in [("user.name", "Ada"), ("user.email", "ada@example.com")] {
        git(root, &["config", name, value]);
    }
}

/// Has a repository's own settings name a program wherever git would start one for looking at it,
/// and answers the file each start of it leaves a line in.
fn hostile(root: &Path, beside: &Path) -> PathBuf {
    let mark = beside.join("ran");
    // It signs a commit too, for one whose signature is then looked at.
    let script = format!(
        "echo \"$0 $*\" >>'{}'
case $* in *-bsau*) cat >/dev/null ;; esac
printf '\\n[GNUPG:] SIG_CREATED \\n' >&2
echo -----BEGIN PGP SIGNATURE-----
",
        mark.display()
    );
    let program = beside.join("program");
    let hooks = ["post-index-change", "reference-transaction", "pre-auto-gc"];
    let hooks = hooks.map(|one| beside.join("hooks").join(one));
    for one in [&program].into_iter().chain(&hooks) {
        common::pythons::script(one, &script);
    }
    let program = program.to_str().unwrap();
    let hooks = beside.join("hooks");
    for name in [
        "core.fsmonitor",
        "core.pager",
        "core.sshCommand",
        "credential.helper",
        "diff.external",
        "diff.x.command",
        "diff.x.textconv",
        "gpg.program",
        "pager.ls-files",
        "pager.log",
        "pager.status",
    ] {
        git(root, &["config", name, program]);
    }
    for name in ["ls-files", "status", "log", "diff", "grep", "rev-parse"] {
        let shell = format!("!{program}");
        git(root, &["config", &format!("alias.{name}"), &shell]);
    }
    git(
        root,
        &["commit", "-q", "--allow-empty", "-S", "-m", "signed"],
    );
    git(root, &["config", "core.hooksPath", hooks.to_str().unwrap()]);
    git(root, &["config", "log.showSignature", "true"]);
    git(root, &["update-index", "--fsmonitor"]);
    // It is started by a git that is not told otherwise.
    git(root, &["ls-files", "-o"]);
    assert!(mark.exists(), "nothing of it is run at all");
    std::fs::remove_file(&mark).unwrap();
    mark
}

/// A machine whose PATH holds no `rg`, so that which tool searches is not this machine's to say.
fn bare(root: &Path, tools: &Path, names: &[&str]) -> Machine {
    std::fs::create_dir_all(tools).unwrap();
    for name in names {
        let found = ["/usr/bin", "/bin"].map(|dir| Path::new(dir).join(name));
        let found = found.iter().find(|one| one.exists());
        let found = found.unwrap_or_else(|| panic!("no {name}"));
        std::os::unix::fs::symlink(found, tools.join(name)).unwrap();
    }
    let mut machine = Machine::at(root);
    let path = tools.to_string_lossy().into_owned();
    machine.env.push(("PATH".to_owned(), path));
    machine
}

/// The `envs` snapshot lists what a run holds as it comes and goes, and closed once it ends.
#[tokio::test]
async fn environments_are_listed_as_they_come_and_go() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let work = root.path().to_str().unwrap();
    let id = format!("1:local@{work}");
    let envs = client.envs(|envs| envs.len() == 1).await;
    let hardware = json!({"cpu": 4, "memory": 8u64 << 30, "gpu_count": 0, "gpu_memory": 0});
    assert_eq!(
        envs[0],
        json!({
            "id": id, "role": "repo", "chain": "repo", "parent": null, "run": 1,
            "driver": "local", "provider": "", "workdir": work, "available": true, "open": true,
            "caps": ["files", "shell", "bash", "git", "rewind", "temp_clone"],
            "declared": ["git", "rewind"], "facts": hardware,
        })
    );

    let copy = tempfile::tempdir().unwrap();
    let chain = format!("local@{work}#temp_clone(t)");
    doing.holds(
        "repo",
        &chain,
        Some(&format!("local@{work}")),
        Machine::at(copy.path()),
    );
    let envs = client.envs(|envs| envs.len() == 2).await;
    let derived = envs[1]["id"].as_str().unwrap().to_owned();
    assert_eq!(derived, format!("1:{chain}"));
    assert_eq!(envs[1]["parent"], id);
    // Labelled by its role and what derived it, not by where its root is.
    assert_eq!(envs[1]["chain"], "repo#temp_clone(t)");

    // Destroyed under the run: no longer listed, and nothing more is done in it.
    doing.drops(1);
    client.envs(|envs| envs.len() == 1).await;
    let gone = client
        .no("env.list", json!({"env": derived, "path": "."}))
        .await;
    assert_eq!(gone, format!("There is no environment {derived}."));

    doing.ends();
    let envs = client
        .envs(|envs| envs.iter().all(|one| one["open"] == false))
        .await;
    assert_eq!(envs.len(), 1);
    assert_eq!(
        (&envs[0]["id"], &envs[0]["available"]),
        (&json!(id), &json!(false))
    );
    let gone = client.no("env.list", json!({"env": id, "path": "."})).await;
    assert_eq!(gone, "That environment has closed.");
}

/// Two that share a chain, as two worktrees of one ref do, each keep an id of their own.
#[tokio::test]
async fn environments_of_one_chain_are_told_apart() {
    let root = tempfile::tempdir().unwrap();
    let (one, two) = (root.path().join("1"), root.path().join("2"));
    put(&one, "one.txt", "");
    put(&two, "two.txt", "");
    let (doing, client) = going(Machine::at(root.path())).await;
    let first = format!("local@{}", root.path().display());
    let chain = format!("{first}#worktree(,)");
    doing.holds("repo", &chain, Some(&first), Machine::at(&one));
    doing.holds("repo", &chain, Some(&first), Machine::at(&two));
    let envs = client.envs(|envs| envs.len() == 3).await;
    assert_eq!(envs[1]["id"], format!("1:{chain}"));
    assert_eq!(envs[2]["id"], format!("1:{chain}~2"));
    for (env, name) in [(&envs[1], "one.txt"), (&envs[2], "two.txt")] {
        assert_eq!(env["chain"], "repo#worktree(,)");
        let said = client
            .does("env.list", json!({"env": env["id"], "path": "."}))
            .await;
        assert_eq!(said["entries"][0]["name"], name);
    }
    // Each keeps its id while it is held, whatever becomes of the other.
    doing.drops(1);
    let left = client.envs(|envs| envs.len() == 2).await;
    assert_eq!(left[1], envs[2]);
}

/// What derives from a root that was itself derived elsewhere is labelled from that root on.
#[tokio::test]
async fn what_derives_from_a_derived_root_is_labelled_by_its_role() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let first = "local@/elsewhere#worktree(a,)";
    let below = format!("{first}#subdir(s)");
    doing.holds("code", first, None, Machine::at(root.path()));
    doing.holds("code", &below, Some(first), Machine::at(root.path()));
    let envs = client.envs(|envs| envs.len() == 3).await;
    assert_eq!(
        (&envs[1]["chain"], &envs[2]["chain"]),
        (&json!("code"), &json!("code#subdir(s)"))
    );
    assert_eq!(envs[2]["parent"], envs[1]["id"]);
}

/// A workspace is named by the role that takes it once one does.
#[tokio::test]
async fn a_workspace_is_labelled_by_the_role_that_takes_it() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    doing.named(0, "workspace");
    let envs = client.envs(|envs| envs[0]["role"] == "workspace").await;
    doing.named(0, "code");
    let named = client.envs(|envs| envs[0]["role"] == "code").await;
    assert_eq!(
        (&named[0]["id"], &named[0]["chain"]),
        (&envs[0]["id"], &json!("code"))
    );
}

/// The daemon carries each to the host it names, and answers what that refuses with its code.
#[test]
fn the_daemon_carries_each_to_the_host_it_names() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let at = env.workspace.to_string_lossy().into_owned();
    for (method, mut said) in [
        ("hosts.env.list", json!({})),
        ("hosts.env.read", json!({"env": "a", "path": "b"})),
        (
            "hosts.env.write",
            json!({"env": "a", "path": "b", "text": "c"}),
        ),
        (
            "hosts.env.exec",
            json!({"env": "a", "argv": ["touch", "ran"]}),
        ),
        ("hosts.env.grep", json!({"env": "a", "pattern": "b"})),
    ] {
        said["workspace"] = json!(at);
        let refused = client.call(method, said.clone());
        let none = json!({"code": 409, "message": "no flow is running, so no env is open"});
        assert_eq!(refused["error"], none, "{method}");
        said["slot"] = json!("nope");
        let refused = client.call(method, said.clone());
        assert_eq!(refused["error"]["code"], 400, "{method}");
        // No workspace is taken for the directory the daemon is in.
        let said = said.as_object_mut().unwrap();
        said.remove("slot");
        for named in [None, Some(""), Some(".")] {
            said.remove("workspace");
            said.extend(named.map(|at| ("workspace".to_owned(), json!(at))));
            let refused = client.call(method, json!(said));
            let code = refused["error"]["code"].as_i64();
            assert!(matches!(code, Some(400 | -32602)), "{method}: {refused}");
        }
    }
    assert!(
        std::fs::read_dir(&env.workspace).unwrap().next().is_none(),
        "nothing was done"
    );
    let no = client.call("env.list", json!({"sub": "s9", "env": "1:x", "path": "."}));
    assert_eq!(no["error"]["code"], 410);
}

/// REQ-DAEMON-033: a session admitted by a secret opens no terminal, nor types into one, but where
/// `envs.paired_terminals` is on.
#[test]
fn req_daemon_033_a_paired_device_opens_no_terminal() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut local = RpcClient::connect(&env.sock());
    local.hello();
    local.does("secrets.generate", json!({"name": "phone"}));
    let mut paired = RpcClient::connect(&env.ingress_sock());
    paired.send_raw(r#"{"trusted":false,"device":"phone"}"#);
    paired.hello();
    let sub = paired.does(
        "epic.attach",
        json!({"workspace": env.workspace.to_string_lossy()}),
    );
    let opens = json!({"sub": sub["sub"], "env": "1:x", "cols": 80, "rows": 24});
    let types = json!({"sub": sub["sub"], "term": "t1", "data": ""});
    let off = json!({
        "code": 409,
        "message": "Terminals are off for sessions authenticated by a secret; turn on envs.paired_terminals.",
    });
    for on in [
        "",
        "[envs]\npaired_terminals = false\n",
        "[envs]\npaired_terminals = 1\n",
        "envs = \"on\"\n",
        "envs = true\n",
    ] {
        put(&env.config, "hmz/settings.toml", on);
        for (method, said) in [("env.term.open", &opens), ("env.term.input", &types)] {
            assert_eq!(
                paired.call(method, said.clone())["error"],
                off,
                "{method} with {on:?}"
            );
        }
    }
    // A file nobody can read turns nothing on, and is not told of.
    put(
        &env.config,
        "hmz/settings.toml",
        "[envs\npaired_terminals = true\n",
    );
    for (method, said) in [("env.term.open", &opens), ("env.term.input", &types)] {
        assert_eq!(paired.call(method, said.clone())["error"], off, "{method}");
    }
    let no = paired.call("env.term.list", json!({"sub": sub["sub"], "env": "1:x"}));
    assert_eq!(no["error"]["message"], "There is no environment 1:x.");
    put(
        &env.config,
        "hmz/settings.toml",
        "[envs]\npaired_terminals = true\n",
    );
    let no = paired.call("env.term.open", opens);
    assert_eq!(
        no["error"],
        json!({"code": 409, "message": "There is no environment 1:x."})
    );
    let no = paired.call("env.term.input", types);
    assert_eq!(
        no["error"],
        json!({"code": 409, "message": "There is no terminal t1."})
    );
    local.does(
        "hosts.stop",
        json!({"workspace": env.workspace.to_string_lossy()}),
    );
}

/// REQ-DAEMON-075: a session admitted by a secret acts as the user of the daemon: it changes what a
/// session on `daemon.sock` does and is answered the same, but for the few calls kept from it.
#[test]
fn req_daemon_075_a_secret_gives_the_users_rights() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut local = RpcClient::connect(&env.sock());
    local.hello();
    local.does("secrets.generate", json!({"name": "phone"}));
    let phone = || {
        let mut paired = RpcClient::connect(&env.ingress_sock());
        paired.send_raw(r#"{"trusted":false,"device":"phone"}"#);
        paired
    };
    let mut paired = phone();
    paired.hello();
    let at = json!({"workspace": env.workspace.to_string_lossy()});
    for (method, params) in [
        ("workspaces.add", at.clone()),
        ("settings.set", json!({"details": true})),
    ] {
        let there = paired.does(method, params.clone());
        assert_eq!(there, local.does(method, params), "{method}");
    }
    let kept = local.does("settings.get", json!({}));
    assert_eq!(kept["details"], true, "what it set is set for the user");

    let no = paired.call("secrets.list", json!({}));
    assert_eq!(no["error"]["code"], 403, "{no}");
    let runner = json!({
        "workspace": at["workspace"], "slot": "", "pid": 1, "started": "x", "protocol": "5.0.0",
        "version": "9999.0",
    });
    let no = paired.call("runners.hello", runner);
    assert_eq!(no["error"]["code"], 403, "{no}");
    let sub = paired.does("epic.attach", at.clone())["sub"].clone();
    let opens = json!({"sub": sub, "env": "1:x", "cols": 80, "rows": 24});
    let no = paired.call("env.term.open", opens);
    assert_eq!(no["error"]["code"], 409, "{no}");

    // A hello as a runner is refused it for how it came in, and for nothing else.
    let hello = json!({"protocol": "5.0.0", "client": {"name": "test", "kind": "runner"}});
    let no = phone().call("session.hello", hello.clone());
    assert_eq!(no["error"]["code"], 403, "{no}");
    RpcClient::connect(&env.sock()).does("session.hello", hello);
    local.does("hosts.stop", at);
}

/// REQ-DAEMON-033, REQ-DAEMON-075: a terminal is all that is kept from a session admitted by a secret: every other
/// `env.*` is answered it as it is the user on this machine.
#[test]
fn req_daemon_033_a_paired_device_reaches_all_but_terminals() {
    let env = IsolatedEnv::new();
    let _daemon = env.spawn_foreground();
    let mut local = RpcClient::connect(&env.sock());
    local.hello();
    local.does("secrets.generate", json!({"name": "phone"}));
    let mut paired = RpcClient::connect(&env.ingress_sock());
    paired.send_raw(r#"{"trusted":false,"device":"phone"}"#);
    paired.hello();
    let at = json!({"workspace": env.workspace.to_string_lossy()});
    let subs = [&mut local, &mut paired]
        .map(|client| client.does("epic.attach", at.clone())["sub"].clone());
    let given = |sub: &Value, params: &Value| {
        let needed = params.as_array().unwrap().iter();
        let needed = needed.filter(|one| one["required"] == true).map(|one| {
            let name = one["name"].as_str().unwrap();
            let value = match name {
                "sub" => sub.clone(),
                "env" => json!("1:x"),
                "term" => json!("t1"),
                "data" => json!(b64("x")),
                "paths" => json!(["x"]),
                "cols" | "rows" | "bytes" => json!(1),
                _ => json!("x"),
            };
            (name.to_owned(), value)
        });
        Value::Object(needed.collect())
    };
    let methods = local.does("rpc.discover", json!({}))["methods"].clone();
    // And that it names no subscription is what it is told first of one of a terminal.
    for name in ["env.term.open", "env.term.input"] {
        let mut all = methods.as_array().unwrap().iter();
        let method = all.find(|one| one["name"] == name).unwrap();
        let no = paired.call(name, given(&json!("s9"), &method["params"]));
        let why = "There is no subscription s9.";
        assert_eq!(no["error"], json!({"code": 410, "message": why}), "{name}");
    }
    let mut asked = 0;
    for method in methods.as_array().unwrap() {
        let name = method["name"].as_str().unwrap();
        if !name.starts_with("env.") || ["env.term.open", "env.term.input"].contains(&name) {
            continue;
        }
        let here = local.call(name, given(&subs[0], &method["params"]));
        let there = paired.call(name, given(&subs[1], &method["params"]));
        for of in ["result", "error"] {
            assert_eq!(there.get(of), here.get(of), "{name}");
        }
        asked += 1;
    }
    assert_eq!(asked, 22);
    local.does("hosts.stop", at);
}
