//! Black-box tests of flowverses, out of repositories of this machine: added, listed and removed,
//! and their flows installed.

mod common;

use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::flows::{hears, leaves, tasked, waits};
use common::pythons::script;
use common::{DaemonGuard, IsolatedEnv, RpcClient};

struct Home {
    daemon: DaemonGuard,
    env: IsolatedEnv,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        Self {
            daemon: env.spawn_foreground(),
            env,
        }
    }

    fn at(&self, name: &str) -> PathBuf {
        self.env.tmp.path().canonicalize().unwrap().join(name)
    }

    fn starts_again(&mut self) {
        self.daemon.kill();
        self.daemon = self.env.spawn_foreground();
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
        refers(&verse.join("x"), "flow", &url);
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
         [entries.main]\nfunction = \"__init__:main\"\nname = \"Review\"\n\
         description = \"Reviews\"\n"
    );
    put(&at.join("hmz.toml"), &text);
}

fn refers(at: &Path, of: &str, url: &str) {
    let text = format!("format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"{of}\"\nurl = \"{url}\"\n");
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
    // Each entry point is told of as it says of itself.
    let listed = client.does("flowverses.get", json!({ "name": "theirs" }));
    let entry = json!({ "key": "main", "name": "Review", "description": "Reviews" });
    assert_eq!(listed["flows"][0]["entries"], json!([entry]));
    let said = client.does("flowverses.uninstall", json!({ "flow": "@theirs/x" }));
    assert_eq!(
        (&said["said"], &said["installed"]),
        (&json!("uninstalled @theirs/x"), &json!([]))
    );
    assert!(!at.exists());
}

/// REQ-DAEMON-042: where nothing can be written what is installed stays, and is told of as the
/// system says it.
#[test]
fn req_daemon_042_what_cannot_be_written_leaves_what_was_there() {
    use std::os::unix::fs::PermissionsExt;
    if nix::unistd::geteuid().is_root() {
        return; // Who may write everywhere.
    }
    let home = Home::new();
    let at = home.pointing(&["v1.0.0", "v2.0.0"]);
    let within = at.parent().unwrap();
    let mut client = home.client();
    let mut asks = |method: &str, version: Option<&str>| {
        let mut given = json!({ "flow": "@theirs/x" });
        if let Some(version) = version {
            given["version"] = version.into();
        }
        client.call(method, given)
    };
    assert!(
        asks("flowverses.install", Some("v1.0.0"))
            .get("result")
            .is_some()
    );
    let may = |mode| {
        let mode = std::fs::Permissions::from_mode(mode);
        std::fs::set_permissions(within, mode).unwrap();
    };
    may(0o555);
    let begins = format!("[Errno 13] Permission denied: '{}/.x.", within.display());
    for (method, version) in [
        ("flowverses.install", Some("v2.0.0")),
        ("flowverses.uninstall", None),
    ] {
        let said = asks(method, version);
        let message = said["error"]["message"].as_str().unwrap();
        assert!(message.starts_with(&begins), "{message}");
        let held = std::fs::read_to_string(at.join("version")).unwrap();
        assert_eq!(
            (said["error"]["code"].as_i64(), &*held),
            (Some(400), "v1.0.0")
        );
    }
    may(0o755);
    assert!(asks("flowverses.uninstall", None).get("result").is_some());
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
    let found = AtomicUsize::new(0);
    std::thread::scope(|scope| {
        let looks = scope.spawn(|| {
            let mut seen = std::collections::BTreeSet::new();
            while !done.load(Ordering::Relaxed) {
                seen.insert(std::fs::read_to_string(at.join("version")).unwrap());
                assert!(at.join("hmz.toml").is_file());
                found.store(seen.len(), Ordering::Relaxed);
            }
        });
        // Ten times, and on until who looks has found both, which a busy machine may keep from it.
        let until = Instant::now() + Duration::from_secs(60);
        for n in 0.. {
            let has_both = found.load(Ordering::Relaxed) == 2;
            if n % 2 == 0 && n >= 10 && (has_both || looks.is_finished()) {
                break;
            }
            assert!(Instant::now() < until, "only one was found");
            let said = install(["v2.0.0", "v1.0.0"][n % 2]);
            assert!(said.get("result").is_some(), "{said}");
        }
        done.store(true, Ordering::Relaxed);
        looks.join().unwrap();
        assert_eq!(found.load(Ordering::Relaxed), 2);
    });

    // A version whose skill cannot be had.
    let repository = home.at("repository");
    let names = "from hmz.flows import Agent\nclass A(Agent):\n    skills = ('file:///nowhere/skills#s',)\n";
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

/// REQ-DAEMON-042 (An epic is going): no flow is installed, uninstalled or taken away with its
/// flowverse while an epic runs or is stopping. A flowverse is added and fetched all the same.
#[test]
fn req_daemon_042_flows_change_once_no_epic_is_going() {
    let home = Home::new();
    let at = home.pointing(&["v1.0.0", "v1.1.0"]);
    let mut client = home.client();
    let older = json!({ "flow": "@theirs/x", "version": "v1.0.0" });
    client.does("flowverses.install", older);
    let slot = json!({ "workspace": home.env.workspace, "slot": "" });
    let sub = client.does("epic.attach", slot.clone())["sub"].clone();
    let start = tasked(&home.env, &sub, "wait");
    // It is stopping for as long as this is there.
    let deaf = home.env.workspace.join("tasked/deaf");
    put(&deaf, "");
    client.does("epic.start", start);
    waits(&home.env);

    let state = || home.client().does("hosts.status", slot.clone())["state"].clone();
    for going in ["running", "stopping"] {
        until(going, || state() == going);
        for (method, given) in [
            ("flowverses.install", json!({ "flow": "@theirs/x" })),
            ("flowverses.uninstall", json!({ "flow": "@theirs/x" })),
            ("flowverses.remove", json!({ "name": "theirs" })),
        ] {
            let said = home.client().call(method, given);
            let why = "An epic is running: flows change once none is.";
            refused(&said, 409, why);
        }
        let elsewhere = json!({ "name": "theirs", "workspace": "beside" });
        let said = home.client().call("flowverses.remove", elsewhere);
        let why = "Say the workspace as a whole path, not beside.";
        refused(&said, 400, why);
        let more = home.at(going);
        put(&more.join("hmz.toml"), VERSE);
        let mut other = home.client();
        other.does("flowverses.add", json!({ "url": more }));
        let said = other.does("flowverses.fetch", json!({ "name": "theirs" }));
        assert_eq!(said["installed"][0]["version"], "v1.0.0");
        assert_eq!(
            std::fs::read_to_string(at.join("version")).unwrap(),
            "v1.0.0"
        );
        if going == "running" {
            client.does("epic.stop", json!({ "sub": sub }));
        }
    }
    std::fs::remove_file(deaf).unwrap();
    hears(&mut client, "ended");
    until("it is still going", || state() != "stopping");
    let said = client.does("flowverses.remove", json!({ "name": "theirs" }));
    assert_eq!(said["installed"], json!([]));
    leaves(&home.env, &mut client);
}

/// REQ-DAEMON-042: a flowverse another workspace brings, of the name an installed flow is from,
/// neither updates that nor takes its place. No answer tells who signs in anywhere.
#[test]
fn a_flowverse_of_another_workspace_changes_nothing_installed_and_no_login_is_said() {
    let home = Home::new();
    let repository = home.at("repository");
    let releases = |tag: &str| {
        flow(&repository.join("x"), "x");
        put(&repository.join("x/version"), tag);
        commit(&repository);
        git(&repository, &["tag", tag]);
    };
    releases("v1.0.0");
    let brings = |name: &str, url: &str| {
        let verse = home.at(&format!("{name}-verse"));
        put(&verse.join("hmz.toml"), VERSE);
        refers(&verse.join("x"), "flow", url);
        let workspace = home.at(name);
        let by = workspace.join(".hmz/flows/theirs");
        refers(&by, "flowverse", verse.to_str().unwrap());
        workspace
    };
    let mine = brings("mine", &format!("git+file://{}#x", repository.display()));
    let theirs = "git+https://me:secret@127.0.0.1:1/other@v9.0.0#x";
    let theirs = brings("theirs", theirs);
    let mut client = home.client();
    let mut asks = |method: &str, workspace: &Path, more: Value| {
        let mut given = json!({ "workspace": workspace });
        let named = given.as_object_mut().unwrap();
        named.extend(more.as_object().unwrap().clone());
        let said = client.call(method, given);
        let text = said.to_string();
        let is_told = ["secret", "hidden", "me:", "you:"].map(|one| text.contains(one));
        assert_eq!(is_told, [false; 4], "{text}");
        said
    };
    asks("flowverses.install", &mine, json!({ "flow": "@theirs/x" }));
    releases("v1.1.0");
    let said = asks("flowverses.fetch", &mine, json!({ "name": "theirs" }));
    let update = json!({ "flow": "@theirs/x", "from": "v1.0.0", "to": "v1.1.0" });
    assert_eq!(said["result"]["updates"], json!([update]), "{said}");

    // As an earlier release wrote where it came from, and a flowverse not fetched yet.
    let kept = home.env.data.join("hmz");
    let at = kept.join("flowverses/theirs/installed/x");
    let record = std::fs::read_to_string(at.join(".installed.json")).unwrap();
    let mut record: Value = serde_json::from_str(&record).unwrap();
    record["url"] = json!("git+https://you:hidden@127.0.0.1:1/first#x");
    put(&at.join(".installed.json"), &record.to_string());
    let signed = "git+https://me:secret@127.0.0.1:1/signed";
    refers(&kept.join("flows/signed"), "flowverse", signed);
    let said = asks("flowverses.list", &theirs, json!({}));
    let said = &said["result"];
    assert_eq!(said["updates"], json!([]));
    let was = "git+https://***@127.0.0.1:1/first#x";
    assert_eq!(said["installed"][0]["url"], was);
    let verses = said["verses"].as_array().unwrap().iter();
    let mut signed = verses.filter(|one| one["name"] == "signed");
    let signed = &signed.next().unwrap()["url"];
    assert_eq!(signed, "git+https://***@127.0.0.1:1/signed");
    let said = asks("flowverses.get", &theirs, json!({ "name": "theirs" }));
    let is = "git+https://***@127.0.0.1:1/other@v9.0.0#x";
    assert_eq!(said["result"]["flows"][0]["url"], is, "{said}");
    let said = asks(
        "flowverses.install",
        &theirs,
        json!({ "flow": "@theirs/x" }),
    );
    let why = format!(
        "@theirs/x was installed from {was}. The flowverse now lists a different source, {is}. \
         Verify the new source, then uninstall and reinstall the flow to switch."
    );
    refused(&said, 400, &why);
    assert_eq!(
        std::fs::read_to_string(at.join("version")).unwrap(),
        "v1.0.0"
    );
}

/// A flowverse is fetched again as its ref says to sign in now, into the clone there is of it.
#[test]
fn a_flowverse_is_fetched_by_the_login_its_ref_has_now() {
    let home = Home::new();
    let repository = home.at("repository");
    put(&repository.join("hmz.toml"), VERSE);
    commit(&repository);
    let kept = home.env.data.join("hmz");
    let signs = |who: &str| {
        let url = format!("https://{who}:x@127.0.0.1:1/theirs");
        let by = kept.join("flows/theirs");
        refers(&by, "flowverse", &format!("git+{url}"));
        // Git gets to the repository by this login, and to nothing by another.
        let at = repository.display();
        let to = format!("[url \"file://{at}\"]\n\tinsteadOf = {url}\n");
        put(&home.at(".gitconfig"), &to);
    };
    let clones = || {
        let all = kept.join("flowverses/theirs").read_dir().unwrap();
        let mut all: Vec<_> = all.map(|one| one.unwrap().file_name()).collect();
        all.sort();
        all
    };
    let mut client = home.client();
    signs("first");
    client.does("flowverses.fetch", json!({ "name": "theirs" }));
    let first = clones();
    signs("second");
    flow(&repository.join("x"), "x");
    commit(&repository);
    client.does("flowverses.fetch", json!({ "name": "theirs" }));
    assert_eq!(clones(), first);
    let said = client.does("flowverses.get", json!({ "name": "theirs" }));
    assert_eq!(said["flows"][0]["id"], "x", "{said}");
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
        "git+https://me:its-secret@x.test/r",
    );
    let verse = home.at("theirs");
    put(&verse.join("hmz.toml"), VERSE);
    let url = "git+https://me:its-secret@x.test/r@v1.0.0#x";
    refers(&verse.join("x"), "flow", url);
    refers(
        &verse.join("bad"),
        "flow",
        "git+https://me:its-secret@x.test/Bad",
    );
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
    // Not a word so short that the name of a temporary directory may hold it.
    for said in [listed, theirs, signed] {
        assert!(!said.to_string().contains("its-secret"), "{said}");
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
        &client.call("flowverses.fetch", json!({ "name": "user" })),
        400,
        "flows of your own, ~/data/hmz/flows; there is nothing to fetch",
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

fn until(what: &str, mut holds: impl FnMut() -> bool) {
    let last = Instant::now() + Duration::from_secs(10);
    while !holds() {
        assert!(Instant::now() < last, "{what}");
        std::thread::sleep(Duration::from_millis(10));
    }
}

impl Waiting {
    fn new(word: &str) -> Self {
        let env = IsolatedEnv::new();
        let root = env.tmp.path().canonicalize().unwrap();
        let repository = root.join("repository");
        put(&repository.join("hmz.toml"), VERSE);
        commit(&repository);
        let (bin, asked, goes) = (root.join("bin"), root.join("asked"), root.join("goes"));
        script(
            &bin.join("git"),
            &format!(
                "case \"$*\" in *github.com*) ;; *{word}*) for i in $(seq 1000); do [ -e {1} ] && \
                 break; echo $$ > {0}; sleep 0.02; done ;; esac\nPATH=${{PATH#*:}}; exec git \"$@\"\n",
                asked.display(),
                goes.display()
            ),
        );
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

/// REQ-DAEMON-022: a daemon that stops while it lists what there is after a change ends the git that
/// asks, and does not wait for it.
#[test]
fn req_daemon_022_a_stop_ends_the_list_after_a_change() {
    let home = Waiting::new("status");
    std::fs::write(&home.goes, "").unwrap();
    let mut daemon = home.starts();
    let mut client = home.client();
    client.does(
        "flowverses.add",
        json!({ "url": home.url, "name": "theirs" }),
    );
    std::fs::remove_file(&home.goes).unwrap();
    home.asks(
        &mut client,
        "flowverses.remove",
        json!({ "name": "nobodys" }),
    );
    let began = Instant::now();
    let pid = nix::unistd::Pid::from_raw(daemon.0.id().cast_signed());
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGTERM).unwrap();
    daemon.0.wait().unwrap();
    let took = began.elapsed();
    assert!(took < Duration::from_secs(4), "it stopped after {took:?}");
    // One that waits still touches this every so often.
    std::fs::remove_file(&home.asked).unwrap();
    std::thread::sleep(Duration::from_millis(300));
    assert!(!home.asked.exists(), "a git was left behind");
}

/// The ids of the flows a flowverse lists.
fn lists(client: &mut RpcClient, name: &str) -> Vec<Value> {
    let said = client.does("flowverses.get", json!({ "name": name }));
    let flows = said["flows"].as_array().unwrap().iter();
    flows.map(|one| one["id"].clone()).collect()
}

/// REQ-DAEMON-045 (A flow has a newer version, No network): what is newer since is told of once the
/// daemon has started, with nobody asking for it, and what was known of a repository that is not
/// to be reached stays.
#[test]
fn req_daemon_045_a_newer_version_is_told_of_as_the_daemon_starts() {
    let mut home = Home::new();
    home.pointing(&["v1.0.0"]);
    let last = home.at("last");
    put(&last.join("hmz.toml"), VERSE);
    commit(&last);
    let url = format!("git+file://{}", last.display());
    let mut client = home.client();
    client.does("flowverses.add", json!({ "url": url, "name": "zlast" }));
    client.does("flowverses.install", json!({ "flow": "@theirs/x" }));
    let repository = home.at("repository");
    git(
        &repository,
        &["commit", "--quiet", "--allow-empty", "-m", "y"],
    );
    git(&repository, &["tag", "v1.1.0"]);
    let updates = |home: &Home| {
        let said = home.client().does("flowverses.list", json!({}));
        said["updates"].clone()
    };
    assert_eq!(updates(&home), json!([]));

    home.starts_again();
    let newer = json!([{ "flow": "@theirs/x", "from": "v1.0.0", "to": "v1.1.0" }]);
    until("v1.1.0 is not told of", || updates(&home) == newer);
    // The last thing done as it starts: a git killed amid its work may leave a lock.
    let clones = home.env.data.join("hmz/flowverses/zlast/clones");
    until("the first start does not come to its end", || {
        let mut clones = clones.read_dir().unwrap().map(|one| one.unwrap().path());
        let log = std::fs::read_to_string(clones.next().unwrap().join(".git/logs/HEAD"));
        log.is_ok_and(|log| log.contains("reset: moving to FETCH_HEAD"))
    });

    std::fs::rename(&repository, home.at("elsewhere")).unwrap();
    flow(&last.join("y"), "y");
    commit(&last);
    home.starts_again();
    // The flowverses are fetched by name.
    until("the last was not fetched", || {
        lists(&mut home.client(), "zlast") == ["y"]
    });
    assert_eq!(updates(&home), newer);
}

/// REQ-DAEMON-042, REQ-DAEMON-045: a flowverse stays at the branch or the tag it was added at, each
/// time it is fetched: at the branch, where its repository has both of that name.
#[test]
fn req_daemon_045_a_flowverse_is_fetched_again_at_the_ref_it_was_added_at() {
    let mut home = Home::new();
    let repository = home.at("repository");
    put(&repository.join("hmz.toml"), VERSE);
    commit(&repository);
    // A commit no other is at, which holds a flow of one more name.
    let writes = |id: &str, names: &[&str]| {
        git(&repository, &["checkout", "--quiet", "--detach"]);
        flow(&repository.join(id), id);
        commit(&repository);
        for name in names {
            git(&repository, &["update-ref", name, "HEAD"]);
        }
        git(&repository, &["checkout", "--quiet", "main"]);
    };
    let all = [("both", "both"), ("tagged", "tags/one"), ("tag", "one")];
    writes("tag", &["refs/tags/both", "refs/tags/one"]);
    writes("branch", &["refs/heads/both", "refs/heads/tags/one"]);
    let url = format!("git+file://{}", repository.display());
    let mut client = home.client();
    let stand = |client: &mut RpcClient, is: &str| {
        let at = all.map(|(name, _)| lists(client, name));
        assert_eq!(at, [[is], [is], ["tag"]]);
    };
    for (name, of) in all {
        let given = json!({ "url": format!("{url}@{of}"), "name": name });
        client.does("flowverses.add", given);
    }
    stand(&mut client, "branch");
    for (name, _) in all {
        client.does("flowverses.fetch", json!({ "name": name }));
    }
    stand(&mut client, "branch");

    writes("newer", &["refs/heads/both", "refs/heads/tags/one"]);
    drop(client);
    home.starts_again();
    // They are fetched by name, one after another.
    for name in ["both", "tagged"] {
        until("a branch was not taken on", || {
            lists(&mut home.client(), name) != ["branch"]
        });
    }
    stand(&mut home.client(), "newer");

    // What there is by then is what counts.
    git(&repository, &["update-ref", "-d", "refs/heads/both"]);
    let mut client = home.client();
    client.does("flowverses.fetch", json!({ "name": "both" }));
    assert_eq!(lists(&mut client, "both"), ["tag"]);
    git(&repository, &["update-ref", "-d", "refs/tags/both"]);
    let gone = client.call("flowverses.fetch", json!({ "name": "both" }));
    refused(
        &gone,
        400,
        "@both could not be fetched: there is no such ref",
    );
    assert_eq!(lists(&mut client, "both"), ["tag"]);
}

/// REQ-DAEMON-045: a flowverse whose branch is gone stays as it was fetched, whatever else git would
/// fetch by that name: the default branch of a remote that its repository keeps, or what follows a
/// `+`, which git takes for a word of its own.
#[test]
fn req_daemon_045_a_flowverse_whose_ref_is_gone_is_not_taken_to_another() {
    let home = Home::new();
    let repository = home.at("repository");
    put(&repository.join("hmz.toml"), VERSE);
    flow(&repository.join("other"), "other");
    commit(&repository);
    git(
        &repository,
        &["update-ref", "refs/remotes/origin/HEAD", "HEAD"],
    );
    git(&repository, &["checkout", "--quiet", "--detach"]);
    git(&repository, &["rm", "--quiet", "-r", "other"]);
    flow(&repository.join("asked"), "asked");
    commit(&repository);
    let all = [("remote", "origin"), ("forced", "+main")];
    let mut client = home.client();
    for (name, of) in all {
        let branch = format!("refs/heads/{of}");
        git(&repository, &["update-ref", &branch, "HEAD"]);
        let url = format!("git+file://{}@{of}", repository.display());
        client.does("flowverses.add", json!({ "url": url, "name": name }));
        client.does("flowverses.fetch", json!({ "name": name }));
        assert_eq!(lists(&mut client, name), ["asked"], "{of}");
        git(&repository, &["update-ref", "-d", &branch]);
        let gone = client.call("flowverses.fetch", json!({ "name": name }));
        let why = format!("@{of} could not be fetched: there is no such ref");
        refused(&gone, 400, &why);
        assert_eq!(lists(&mut client, name), ["asked"], "{of}");
    }
}

/// REQ-DAEMON-042: a ref to a flow whose repository has no ref of the name it says is refused, and
/// no commit is written down for it.
#[test]
fn req_daemon_042_a_flow_at_a_ref_there_is_not_is_refused() {
    let home = Home::new();
    let repository = home.at("repository");
    flow(&repository.join("x"), "x");
    commit(&repository);
    let verse = home.at("theirs");
    put(&verse.join("hmz.toml"), VERSE);
    let url = format!("git+file://{}@origin/main#x", repository.display());
    refers(&verse.join("x"), "flow", &url);
    let mut client = home.client();
    client.does("flowverses.add", json!({ "url": verse }));
    let said = client.call("flowverses.install", json!({ "flow": "@theirs/x" }));
    let why = "@origin/main could not be fetched: there is no such ref";
    refused(&said, 400, why);
    let kept = home.env.data.join("hmz/flowverses/theirs");
    assert!(!kept.join("installed/x").exists() && !kept.join("tags.json").exists());
}

/// REQ-DAEMON-045 (No network, A flowverse somebody edited): calls are answered while flowverses
/// are fetched, with what was fetched last; and one somebody wrote into is left as it is.
#[test]
fn req_daemon_045_the_fetch_of_a_start_is_waited_for_by_nobody() {
    let home = Waiting::new("fetch");
    let mut daemon = home.starts();
    let mut client = home.client();
    for name in ["edited", "theirs"] {
        client.does("flowverses.add", json!({ "url": home.url, "name": name }));
    }
    let edited = manifest(&home.env.data.join("hmz/flowverses/edited"));
    let mine = format!("{VERSE}# mine\n");
    std::fs::write(&edited, &mine).unwrap();
    let repository = home.env.tmp.path().join("repository");
    flow(&repository.join("x"), "x");
    commit(&repository);
    daemon.kill();
    // It may have been late to look, and have found what was added: that git is not the next one.
    std::thread::sleep(Duration::from_millis(100));
    let left = std::fs::read_to_string(&home.asked).unwrap_or_default();
    if let Ok(left) = left.trim().parse() {
        // SAFETY: a plain system call, on what this test started.
        unsafe { libc::kill(left, libc::SIGKILL) };
    }
    let _ = std::fs::remove_file(&home.asked);

    let _daemon = home.starts();
    let mut client = home.client();
    until("nothing is fetched", || home.asked.exists());
    let said = client.does("flowverses.list", json!({}));
    let all = said["verses"].as_array().unwrap();
    let one = all.iter().find(|one| one["name"] == "theirs").unwrap();
    assert_eq!((&one["fetched"], &one["error"]), (&json!(true), &json!("")));
    assert_eq!(lists(&mut client, "theirs"), [""; 0]);
    std::fs::write(&home.goes, "").unwrap();
    until("the new flow is not listed", || {
        lists(&mut home.client(), "theirs") == ["x"]
    });
    assert_eq!(std::fs::read_to_string(&edited).unwrap(), mine);
    assert_eq!(lists(&mut client, "edited"), [""; 0]);
}

/// REQ-DAEMON-045 (A flow has a newer version): a flowverse whose fetch was cut short, once git had
/// written what was fetched and not yet that it stands there, was edited by nobody: the next daemon
/// fetches it.
#[cfg(target_os = "linux")]
#[test]
fn req_daemon_045_a_fetch_cut_short_is_no_edit() {
    let home = Waiting::new("--hard");
    std::fs::write(&home.goes, "").unwrap();
    let git = home.env.tmp.path().join("bin/git");
    let waits = std::fs::read_to_string(&git).unwrap();
    // As git itself goes about it: the files and its index first, and then where it stands.
    let writes = "PATH=${PATH#*:} git -C \"$at\" read-tree -m -u HEAD FETCH_HEAD; for i in";
    let half = waits.replacen("for i in", writes, 1);
    let half = half.replacen("case", "at=${*#*-C }; at=${at%% reset*}\ncase", 1);
    let mut daemon = home.starts();
    let url = json!({ "url": home.url, "name": "theirs" });
    home.client().does("flowverses.add", url);
    daemon.kill();

    std::fs::write(&git, half).unwrap();
    std::fs::remove_file(&home.goes).unwrap();
    let _ = std::fs::remove_file(&home.asked);
    let repository = home.env.tmp.path().join("repository");
    flow(&repository.join("x"), "x");
    commit(&repository);
    let mut daemon = home.starts();
    until("nothing is fetched", || home.asked.exists());
    daemon.kill();

    std::fs::write(&git, waits).unwrap();
    std::fs::write(&home.goes, "").unwrap();
    flow(&repository.join("y"), "y");
    commit(&repository);
    let _daemon = home.starts();
    until("what was cut short is not fetched", || {
        lists(&mut home.client(), "theirs") == ["x", "y"]
    });
}

/// REQ-DAEMON-045 (A flowverse somebody edited): what somebody writes or commits into one while the
/// daemon that starts fetches it is as they left it, and that is logged. So it is where git cannot
/// tell whether anybody did.
#[test]
fn req_daemon_045_what_is_written_during_the_fetch_of_a_start_stays() {
    // It is looked through with `ls-tree` once nobody was seen to have committed there.
    let whiles = [
        ("fetch", "edited"),
        ("fetch", "committed"),
        ("fetch", "not to be told"),
        ("ls-tree", "committed"),
    ];
    for (amid, how) in whiles {
        let home = Waiting::new(amid);
        std::fs::write(&home.goes, "").unwrap();
        let mut daemon = home.starts();
        let url = json!({ "url": home.url, "name": "theirs" });
        home.client().does("flowverses.add", url);
        daemon.kill();

        std::fs::remove_file(&home.goes).unwrap();
        let _ = std::fs::remove_file(&home.asked);
        put(
            &home.env.tmp.path().join("repository/hmz.toml"),
            &format!("{VERSE}# theirs\n"),
        );
        commit(&home.env.tmp.path().join("repository"));
        let fails = home.env.tmp.path().join("fails");
        let git = home.env.tmp.path().join("bin/git");
        let waits = std::fs::read_to_string(&git).unwrap();
        let status = format!(
            "[ -e {} ] && case \"$*\" in *status*) exit 1 ;; esac\ncase",
            fails.display()
        );
        std::fs::write(&git, waits.replacen("case", &status, 1)).unwrap();
        let log = home.env.tmp.path().join("log");
        let mut command = home.env.cmd();
        command.env("PATH", &home.path);
        let to = std::fs::File::create(&log).unwrap();
        let _daemon = home.env.spawn_logging(command, to.into());
        until(&format!("no {amid} is asked for"), || home.asked.exists());
        let at = manifest(&home.env.data.join("hmz/flowverses/theirs"));
        let mine = format!("{VERSE}# mine\n");
        std::fs::write(&at, &mine).unwrap();
        match how {
            "committed" => commit(at.parent().unwrap()),
            "not to be told" => std::fs::write(&fails, "").unwrap(),
            _ => {}
        }
        let branch = at.with_file_name(".git/refs/heads/main");
        let stands = std::fs::read_to_string(&branch).unwrap();
        std::fs::write(&home.goes, "").unwrap();
        until(&format!("{how} amid {amid}: nothing is said of it"), || {
            let said = std::fs::read_to_string(&log).unwrap();
            said.contains("theirs is not fetched")
        });
        assert_eq!(
            std::fs::read_to_string(&at).unwrap(),
            mine,
            "{how} amid {amid}"
        );
        assert_eq!(
            std::fs::read_to_string(&branch).unwrap(),
            stands,
            "{how} amid {amid}"
        );
    }
}

/// REQ-DAEMON-045: a daemon that is killed as it fetches leaves no git that goes on in a clone, where
/// the one started after it fetches the same.
#[cfg(target_os = "linux")]
#[test]
fn req_daemon_045_a_fetch_ends_with_the_daemon_that_is_killed() {
    let home = Waiting::new("fetch");
    let mut daemon = home.starts();
    let mut client = home.client();
    client.does(
        "flowverses.add",
        json!({ "url": home.url, "name": "theirs" }),
    );
    home.asks(&mut client, "flowverses.fetch", json!({ "name": "theirs" }));
    // It is written again and again, so what was read whole is what is gone by.
    let mut git = String::new();
    until("git was not named", || {
        git = std::fs::read_to_string(&home.asked).unwrap_or_default();
        git.ends_with('\n')
    });
    let at = PathBuf::from("/proc").join(git.trim()).join("cmdline");
    daemon.kill();
    // One that has ended says nothing of itself, whoever has yet to wait for it.
    until("git goes on", || {
        std::fs::read(&at).unwrap_or_default().is_empty()
    });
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

    let _daemon = home.starts();
    let mut client = home.client();
    assert_eq!(named(&mut client), not_yet);
    std::fs::write(&home.goes, "").unwrap();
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
