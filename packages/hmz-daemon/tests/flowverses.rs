//! Black-box tests of flowverses, out of repositories of this machine: added, listed and removed,
//! and their flows installed.

mod common;

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, Ordering};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::flows::{hears, leaves, tasked, waits};
use common::{DaemonGuard, IsolatedEnv, RpcClient};

struct Home {
    _daemon: DaemonGuard,
    env: IsolatedEnv,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        Self {
            _daemon: env.spawn_foreground(),
            env,
        }
    }

    fn at(&self, name: &str) -> PathBuf {
        self.env.tmp.path().canonicalize().unwrap().join(name)
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    /// The flow `x` in a repository, tagged, and a flowverse in a directory that points at it.
    fn pointing(&self, tags: &[&str]) -> PathBuf {
        let repository = self.at("repository");
        for tag in tags {
            flow(&repository.join("x"), "x");
            put(&repository.join("x/version"), tag);
            commit(&repository);
            git(&repository, &["tag", tag]);
        }
        let verse = self.at("theirs");
        put(&verse.join("hmz.toml"), VERSE);
        let url = format!("git+file://{}#x", repository.display());
        let to = format!("format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"flow\"\nurl = \"{url}\"\n");
        put(&verse.join("x/hmz.toml"), &to);
        self.client()
            .does("flowverses.add", json!({ "url": verse }));
        self.env.data.join("hmz/flowverses/theirs/installed/x")
    }
}

const VERSE: &str = "format = \"0\"\ntype = \"flowverse\"\nname = \"Theirs\"\nflows = \".\"\n";

fn put(at: &Path, text: &str) {
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, text).unwrap();
}

fn flow(at: &Path, id: &str) {
    let text = format!(
        "format = \"0\"\ntype = \"flow\"\nid = \"{id}\"\nname = \"The {id}\"\n\
         [entries.main]\nfunction = \"__init__:main\"\n"
    );
    put(&at.join("hmz.toml"), &text);
}

fn git(at: &Path, all: &[&str]) {
    let done = Command::new("git")
        .args(["-c", "user.name=t", "-c", "user.email=t@t.test"])
        .args(["-c", "commit.gpgsign=false", "-c", "tag.gpgsign=false"])
        .args(all)
        .current_dir(at)
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_SYSTEM", "/dev/null")
        .output()
        .unwrap();
    let err = String::from_utf8_lossy(&done.stderr);
    assert!(done.status.success(), "{all:?}: {err}");
}

fn commit(at: &Path) {
    if !at.join(".git").exists() {
        git(at, &["init", "--quiet", "--initial-branch=main"]);
    }
    git(at, &["add", "--all"]);
    git(at, &["commit", "--quiet", "-m", "x"]);
}

fn refused(said: &Value, code: i64, why: &str) {
    assert_eq!(said["error"]["code"], code, "{said}");
    let message = said["error"]["message"].as_str().unwrap();
    assert!(message.contains(why), "{message}");
}

/// REQ-DAEMON-042 (No version is named): the newest that is no prerelease is installed, and an
/// installed one is told of a newer.
#[test]
fn req_daemon_042_the_newest_release_is_installed_where_none_is_named() {
    let home = Home::new();
    let at = home.pointing(&["v1.2.0", "v1.10.0", "v2.0.0-rc.1"]);
    let mut client = home.client();
    let listed = client.does("flowverses.get", json!({ "name": "theirs" }));
    let x = &listed["flows"][0];
    assert_eq!(
        (&x["default"], &x["flow"]),
        (&json!("v1.10.0"), &json!("@theirs/x"))
    );
    let versions = x["versions"].as_array().unwrap().iter();
    let versions: Vec<&str> = versions
        .map(|one| one["version"].as_str().unwrap())
        .collect();
    assert_eq!(versions, ["v2.0.0-rc.1", "v1.10.0", "v1.2.0"]);

    let mut install = |version: &str| {
        let given = json!({ "flow": "@theirs/x", "version": version });
        client.does("flowverses.install", given)
    };
    let said = install("");
    assert_eq!(said["said"], "@theirs/x v1.10.0");
    assert_eq!(said["touched"], said["installed"]);
    assert_eq!(
        (said["touched"][0]["path"].clone(), said["updates"].clone()),
        (json!("x"), json!([]))
    );
    assert_eq!(
        std::fs::read_to_string(at.join("version")).unwrap(),
        "v1.10.0"
    );
    let said = install("v1.2.0");
    let update = json!({ "flow": "@theirs/x", "from": "v1.2.0", "to": "v1.10.0" });
    assert_eq!(said["updates"], json!([update]));
    let said = client.does("flowverses.uninstall", json!({ "flow": "@theirs/x" }));
    assert_eq!(
        (&said["said"], &said["installed"]),
        (&json!("uninstalled @theirs/x"), &json!([]))
    );
    assert!(!at.exists());
}

/// REQ-DAEMON-042: one rename puts a version in place of another, so that whoever looks finds one
/// of them whole; and what cannot be installed leaves the one there is.
#[test]
fn req_daemon_042_a_switch_is_never_seen_half_done() {
    let home = Home::new();
    let at = home.pointing(&["v1.0.0", "v2.0.0"]);
    let install = |version: &str| {
        let given = json!({ "flow": "@theirs/x", "version": version });
        home.client().call("flowverses.install", given)
    };
    assert!(install("v1.0.0").get("result").is_some());
    let done = AtomicBool::new(false);
    std::thread::scope(|scope| {
        let looks = scope.spawn(|| {
            let mut seen = std::collections::BTreeSet::new();
            while !done.load(Ordering::Relaxed) {
                seen.insert(std::fs::read_to_string(at.join("version")).unwrap());
                assert!(at.join("hmz.toml").is_file());
            }
            seen
        });
        for n in 0..10 {
            let said = install(["v2.0.0", "v1.0.0"][n % 2]);
            assert!(said.get("result").is_some(), "{said}");
        }
        done.store(true, Ordering::Relaxed);
        assert_eq!(looks.join().unwrap().len(), 2);
    });

    // A version whose skill cannot be had.
    let repository = home.at("repository");
    let names = "class A:\n    _skills = ('file:///nowhere/skills#s',)\n";
    put(&repository.join("x/roles.py"), names);
    commit(&repository);
    git(&repository, &["tag", "v3.0.0"]);
    home.client()
        .does("flowverses.fetch", json!({ "name": "theirs" }));
    refused(
        &install("v3.0.0"),
        400,
        "names a skill that cannot be fetched",
    );
    assert_eq!(
        std::fs::read_to_string(at.join("version")).unwrap(),
        "v1.0.0"
    );
    assert_eq!(at.parent().unwrap().read_dir().unwrap().count(), 1);
}

/// REQ-DAEMON-042 (An epic is going): nothing installed changes under an epic, and what is only
/// fetched does; `req_daemon_032_a_conversation_is_said_to_as_a_chat_is` and
/// `drivers_change_once_nothing_is_going` have what holds nothing still.
#[test]
fn req_daemon_042_flows_stay_as_they_are_while_an_epic_goes() {
    let home = Home::new();
    let mut client = home.client();
    for name in ["theirs", "others"] {
        put(&home.at(name).join("hmz.toml"), VERSE);
        flow(&home.at(name).join("inner"), "inner");
    }
    client.does("flowverses.add", json!({ "url": home.at("theirs") }));
    let one = json!({ "flow": "@theirs/inner" });
    client.does("flowverses.install", one.clone());
    let at = json!({ "workspace": home.env.workspace });
    let sub = client.does("epic.attach", at)["sub"].clone();
    client.does("epic.start", tasked(&home.env, &sub, "wait"));
    waits(&home.env);

    let changes = [
        ("flowverses.remove", json!({ "name": "theirs" })),
        ("flowverses.install", one.clone()),
        ("flowverses.uninstall", one.clone()),
    ];
    for (method, given) in &changes {
        let error = client.call(method, given.clone())["error"].clone();
        let why = "An epic is running: flows change once none is.";
        assert_eq!(
            (&error["code"], &error["message"]),
            (&json!(409), &json!(why)),
            "{method}"
        );
    }
    client.does("flowverses.add", json!({ "url": home.at("others") }));
    let said = client.does("flowverses.fetch", json!({ "name": "theirs" }));
    assert_eq!(said["verses"].as_array().unwrap().len(), 3, "{said}");
    assert_eq!(said["installed"][0]["flow"], "@theirs/inner", "{said}");

    client.does("epic.stop", json!({ "sub": sub }));
    assert_eq!(hears(&mut client, "ended")["how"], "stopped");
    until("flows stay as they are", || {
        let said = home.client().call("flowverses.uninstall", one.clone());
        said.get("result").is_some()
    });
    leaves(&home.env, &mut client);
}

/// openrpc.json `flowverses.get`: what signs a URL is in no answer about a flowverse, what it lists or what was
/// installed out of it.
#[test]
fn no_answer_has_what_signs_a_url() {
    let home = Home::new();
    let refers = |at: &Path, of: &str, url: &str| {
        let to = format!("format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"{of}\"\nurl = \"{url}\"\n");
        put(&at.join("hmz.toml"), &to);
    };
    let data = home.env.data.join("hmz");
    refers(
        &data.join("flows/signed"),
        "flowverse",
        "git+https://me:key@x.test/r",
    );
    let verse = home.at("theirs");
    put(&verse.join("hmz.toml"), VERSE);
    let url = "git+https://me:key@x.test/r@v1.0.0#x";
    refers(&verse.join("x"), "flow", url);
    refers(&verse.join("bad"), "flow", "git+https://me:key@x.test/Bad");
    let mut client = home.client();
    client.does("flowverses.add", json!({ "url": verse }));
    // As a release that kept what signs it wrote it down.
    let installed = data.join("flowverses/theirs/installed/x");
    flow(&installed, "x");
    let record = json!({ "verse": "theirs", "id": "x", "version": "v1.0.0", "url": url });
    put(&installed.join(".installed.json"), &record.to_string());

    let shown = "git+https://***@x.test/r@v1.0.0#x";
    let listed = client.does("flowverses.list", json!({}));
    let mut verses = listed["verses"].as_array().unwrap().iter();
    let signed = verses.find(|one| one["name"] == "signed").unwrap();
    assert_eq!(signed["url"], "git+https://***@x.test/r");
    assert_eq!(listed["installed"][0]["url"], shown);
    let theirs = client.does("flowverses.get", json!({ "name": "theirs" }));
    assert_eq!(theirs["flows"][0]["url"], shown);
    let why = theirs["skipped"][0]["why"].as_str().unwrap();
    assert!(why.starts_with("git+https://***@x.test/Bad "), "{why}");
    let signed = client.does("flowverses.get", json!({ "name": "signed" }));
    assert_eq!(signed["url"], "git+https://***@x.test/r");
    for said in [listed, theirs, signed] {
        assert!(!said.to_string().contains("key"), "{said}");
    }
}

/// What a flowverse that is wrong is refused with, and that nothing of it is left.
#[test]
fn a_flowverse_that_is_none_is_refused_and_nothing_is_left() {
    let home = Home::new();
    let mut client = home.client();
    flow(&home.at("flow"), "flow");
    put(&home.at("verse/hmz.toml"), VERSE);
    let verse = home.at("verse").display().to_string();
    let theirs = home.at("flow").display().to_string();
    for (url, name, why) in [
        (theirs.as_str(), "", "is a flow, not a flowverse"),
        ("ftp://x.test/v", "", "is not git+<url>"),
        ("git+file:///nowhere/at-all", "", "nowhere/at-all"),
        (&verse, "official", "official"),
        (&verse, "local", "local"),
        (&verse, "user", "user"),
    ] {
        let said = client.call("flowverses.add", json!({ "url": url, "name": name }));
        refused(&said, 400, why);
        let said = client.does("flowverses.list", json!({}));
        assert_eq!(said["verses"].as_array().unwrap().len(), 1, "{url}");
    }
    let said = client.does("flowverses.add", json!({ "url": verse }));
    assert_eq!(said["said"], "added verse");
    let one = json!({
        "name": "verse", "url": verse, "source": "local", "origin": "user", "fetched": true,
        "fixed": false, "edited": false, "installed": 0, "error": "",
    });
    assert_eq!(said["verses"][1], one);
    assert_eq!(
        (&said["verses"][0]["name"], &said["verses"][0]["origin"]),
        (&json!("official"), &json!("builtin"))
    );
    refused(
        &client.call("flowverses.add", json!({ "url": verse })),
        400,
        "already",
    );
    for name in ["official", "local", "user"] {
        refused(
            &client.call("flowverses.remove", json!({ "name": name })),
            400,
            "always",
        );
    }
    refused(
        &client.call("flowverses.fetch", json!({ "name": "local" })),
        400,
        "nothing to fetch",
    );
    refused(
        &client.call("flowverses.get", json!({ "name": "none" })),
        404,
        "There is no flowverse none.",
    );
    let said = client.does("flowverses.remove", json!({ "name": "verse" }));
    assert_eq!(said["said"], "removed verse");
    assert!(home.at("verse/hmz.toml").is_file());
}

/// A home whose git waits, at the commands that hold `word`, for a file to be there.
struct Waiting {
    env: IsolatedEnv,
    path: String,
    /// There once one waits, and what lets it go on.
    asked: PathBuf,
    goes: PathBuf,
    /// A repository of a flowverse.
    url: String,
}

fn until(what: &str, holds: impl Fn() -> bool) {
    let last = Instant::now() + Duration::from_secs(10);
    while !holds() {
        assert!(Instant::now() < last, "{what}");
        std::thread::sleep(Duration::from_millis(10));
    }
}

impl Waiting {
    fn new(word: &str) -> Self {
        use std::os::unix::fs::PermissionsExt;
        let env = IsolatedEnv::new();
        let root = env.tmp.path().canonicalize().unwrap();
        let repository = root.join("repository");
        put(&repository.join("hmz.toml"), VERSE);
        commit(&repository);
        let (bin, asked, goes) = (root.join("bin"), root.join("asked"), root.join("goes"));
        put(
            &bin.join("git"),
            &format!(
                "#!/bin/sh\ncase \"$*\" in *{word}*) for i in $(seq 1000); do [ -e {1} ] && \
                 break; touch {0}; sleep 0.02; done ;; esac\nPATH=${{PATH#*:}}; exec git \"$@\"\n",
                asked.display(),
                goes.display()
            ),
        );
        let runs = std::fs::Permissions::from_mode(0o755);
        std::fs::set_permissions(bin.join("git"), runs).unwrap();
        Self {
            path: format!("{}:{}", bin.display(), std::env::var("PATH").unwrap()),
            url: format!("git+file://{}", repository.display()),
            env,
            asked,
            goes,
        }
    }

    fn starts(&self) -> DaemonGuard {
        let mut command = self.env.cmd();
        command.env("PATH", &self.path).arg("run");
        let child = command.stdout(std::process::Stdio::null()).spawn().unwrap();
        let mut daemon = DaemonGuard(child);
        daemon.comes_up(&self.env.sock());
        daemon
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    /// Asks for something under the id 99, and comes back once git waits.
    fn asks(&self, client: &mut RpcClient, method: &str, params: Value) {
        let _ = std::fs::remove_file(&self.asked);
        let call = json!({ "jsonrpc": "2.0", "id": 99, "method": method, "params": params });
        client.send_raw(&call.to_string());
        until("git was not asked", || self.asked.exists());
    }
}

/// REQ-DAEMON-022: what is given up as it looks is answered so, and not with what it had not seen;
/// what was changed by then is answered as that, with all there is.
#[test]
fn req_daemon_022_a_list_given_up_is_no_answer() {
    let home = Waiting::new("status");
    std::fs::write(&home.goes, "").unwrap();
    let _daemon = home.starts();
    let mut client = home.client();
    client.does(
        "flowverses.add",
        json!({ "url": home.url, "name": "theirs" }),
    );
    let clone = home.env.data.join("hmz/flowverses/theirs");
    let cancel = json!({ "jsonrpc": "2.0", "method": "session.cancel", "params": { "id": 99 } });
    let cancel = cancel.to_string();
    std::fs::remove_file(&home.goes).unwrap();
    for (method, params) in [
        ("flowverses.list", json!({})),
        ("flowverses.get", json!({ "name": "theirs" })),
    ] {
        home.asks(&mut client, method, params);
        client.send_raw(&cancel);
        let said = client.read_json();
        assert_eq!(said["error"]["code"], -32800, "{method}: {said}");
    }

    // Written into, which only git says.
    let edited = manifest(&clone);
    std::fs::write(edited, format!("{VERSE}# mine\n")).unwrap();
    home.asks(
        &mut client,
        "flowverses.remove",
        json!({ "name": "nobodys" }),
    );
    client.send_raw(&cancel);
    std::thread::sleep(Duration::from_millis(300));
    std::fs::write(&home.goes, "").unwrap();
    let said = client.read_json();
    let all = said["result"]["verses"].as_array().unwrap();
    let one = all.iter().find(|one| one["name"] == "theirs").unwrap();
    assert_eq!(one["edited"], true, "{said}");
}

/// The `hmz.toml` somewhere in a directory.
fn manifest(at: &Path) -> PathBuf {
    let mut left = vec![at.to_owned()];
    while let Some(at) = left.pop() {
        if at.join("hmz.toml").is_file() {
            return at.join("hmz.toml");
        }
        let all = at.read_dir().unwrap().map(|one| one.unwrap().path());
        left.extend(all.filter(|one| one.is_dir()));
    }
    panic!("there is none");
}

/// A flowverse being added is one that is not fetched yet, and says where it is; where the daemon
/// died meanwhile, fetching it goes on from there.
#[test]
fn a_flowverse_is_named_before_it_is_fetched() {
    let home = Waiting::new("clone");
    let url = &home.url;
    let mut daemon = home.starts();
    let mut adding = home.client();
    home.asks(
        &mut adding,
        "flowverses.add",
        json!({ "url": url, "name": "theirs" }),
    );
    let named = |client: &mut RpcClient| {
        let said = client.does("flowverses.list", json!({}));
        let all = said["verses"].as_array().unwrap().clone();
        let one = all.into_iter().find(|one| one["name"] == "theirs").unwrap();
        (
            one["url"].clone(),
            one["fetched"].clone(),
            one["error"].clone(),
        )
    };
    let not_yet = (json!(url), json!(false), json!(""));
    assert_eq!(named(&mut home.client()), not_yet);
    daemon.kill();
    std::fs::write(&home.goes, "").unwrap();

    let _daemon = home.starts();
    let mut client = home.client();
    assert_eq!(named(&mut client), not_yet);
    client.does("flowverses.fetch", json!({ "name": "theirs" }));
    assert_eq!(named(&mut client), (json!(url), json!(true), json!("")));

    // What cannot be fetched is not there after.
    let gone = format!("{url}-gone");
    let said = client.call("flowverses.add", json!({ "url": gone, "name": "gone" }));
    assert_eq!(said["error"]["code"], 400);
    for left in ["flows/gone", "flowverses/gone"] {
        assert!(!home.env.data.join("hmz").join(left).exists(), "{left}");
    }
}
