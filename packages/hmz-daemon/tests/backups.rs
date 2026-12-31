//! Black-box tests of epics backed up to git repositories.

mod common;
mod written;

use std::io::ErrorKind;
use std::net::TcpListener;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::pythons::script;
use written::{Home, Written, bundled};

const ONE: &str = "20260102T000000.000Z-aaaaaa";
const TWO: &str = "20260103T000000.000Z-bbbbbb";
const SECRET: &str = "correct horse battery";
const TOKEN: &str = "wrong-horse-token";

fn git(at: &Path, asked: &[&str]) -> String {
    let said = Command::new("git")
        .arg("-C")
        .arg(at)
        .args(asked)
        .output()
        .unwrap();
    assert!(
        said.status.success(),
        "{}",
        String::from_utf8_lossy(&said.stderr)
    );
    String::from_utf8(said.stdout).unwrap()
}

/// A bare repository of a home's to back up to.
fn repository(home: &Home, name: &str) -> PathBuf {
    let at = home.env.tmp.path().join(name);
    std::fs::create_dir_all(&at).unwrap();
    git(&at, &["init", "--quiet", "--bare", "--initial-branch=main"]);
    at
}

fn target(name: &str, url: &Path) -> String {
    format!(
        "[[backup.targets]]\nname = \"{name}\"\nurl = \"{}\"\n",
        url.display()
    )
}

/// How the last backup to each target went, once `many` have.
fn backed(epic: &Written, many: usize) -> Vec<Value> {
    let until = Instant::now() + Duration::from_secs(60);
    loop {
        let mut held = epic.record();
        held.retain(|one| one["event"] == "backed");
        if held.len() >= many {
            return held;
        }
        assert!(Instant::now() < until, "backed up {held:?}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// REQ-DAEMON-037: with no target set, there is nothing to back up to.
#[test]
fn a_backup_needs_a_target() {
    let home = Home::new();
    home.epic(ONE);
    // Started with a target that has been removed since.
    home.epic_of(TWO, json!({"backup": ["own"]}));
    let home = home.started();
    let mut client = home.client();
    let why = "There is no backup target: add one in Settings.";
    for asked in [
        json!({"name": ONE}),
        json!({"name": TWO}),
        json!({"name": ONE, "to": ["nowhere"]}),
    ] {
        let refused = client.call("runs.backup", asked.clone());
        let refused = &refused["error"];
        assert_eq!(
            (&refused["code"], &refused["message"]),
            (&json!(409), &json!(why)),
            "{asked}"
        );
    }
    let refused = client.call("backups.epics", json!({"target": "nowhere"}));
    assert_eq!(refused["error"]["code"], 400);

    home.settings(&target("other", &repository(&home, "other.git")));
    for (asked, unknown) in [
        (json!({"name": TWO}), "own"),
        (json!({"name": ONE, "to": ["nowhere"]}), "nowhere"),
    ] {
        let refused = client.call("runs.backup", asked);
        assert_eq!(refused["error"]["code"], 400, "{refused}");
        let why = refused["error"]["message"].as_str().unwrap();
        assert!(why.contains(unknown), "{why}");
    }
}

/// REQ-DAEMON-037: an epic is pushed as its bundle holds it, every file of it, struck, without
/// its artifacts, and is pulled where it is not.
#[test]
fn an_epic_is_backed_up_and_pulled() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    home.settings(&target("own", &kept));
    home.account("logger", "work", json!({"LOGGER_API_KEY": SECRET}));
    let epic = home.epic_of(ONE, json!({"task": format!("use {SECRET}")}));
    let digest = epic.artifact("out.txt", b"made");
    epic.session("s-1", &format!("{{\"said\": \"it is {SECRET}\"}}\n"));
    let at = "2026-01-02T00:00:02.000Z";
    let inner = "epic.inner_ab12cd34.jsonl";
    epic.says(json!({"event": "called", "at": at, "flow": "inner", "task": "", "epic": inner}));
    epic.says_in(inner, json!({"event": "began", "at": at, "flow": "inner"}));
    for one in ["resume.jsonl", "profile.jsonl", "traces/t.trace.json"] {
        epic.holds(one, "{}\n");
    }
    let home = home.started();
    let mut client = home.client();
    let (manifest, _) = bundled(&mut client, ONE, false);

    let said = client.does("runs.backup", json!({"name": ONE, "to": ["own"]}));
    assert_eq!(said, json!({"queued": ["own"]}));
    let went = backed(&epic, 1);
    assert_eq!(
        (&went[0]["to"], &went[0]["ok"]),
        (&json!("own"), &json!(true))
    );
    let files = git(&kept, &["ls-tree", "-r", "--name-only", "main"]);
    assert!(!files.contains(&digest), "{files}");
    let record = files
        .lines()
        .find(|one| one.ends_with("/epic.jsonl"))
        .unwrap();
    let key = record.strip_suffix("/epic.jsonl").unwrap().to_owned();
    let machine = nix::unistd::gethostname().unwrap();
    let machine = machine.to_string_lossy().into_owned();
    // A dash stands for what no directory is named with.
    let alike = |one: char| one.is_ascii_alphanumeric() || "._-".contains(one);
    let machine = machine
        .split('.')
        .next()
        .unwrap()
        .replace(|one| !alike(one), "-");
    let workspace = epic.at.parent().unwrap().file_name().unwrap();
    let parts: Vec<_> = key.split('/').collect();
    assert_eq!(parts, [&*machine, workspace.to_str().unwrap(), ONE]);
    let text = git(&kept, &["show", &format!("main:{record}")]);
    assert!(text.contains("use [redacted]") && !text.contains(SECRET));
    let mut held: Vec<&str> = manifest["held"]
        .as_array()
        .unwrap()
        .iter()
        .filter_map(Value::as_str)
        .collect();
    held.sort_unstable();
    let under = format!("{key}/");
    let there: Vec<&str> = files
        .lines()
        .filter_map(|one| one.strip_prefix(&under))
        .collect();
    assert_eq!(there, held);
    let all = [
        inner,
        "epic.jsonl",
        "manifest.json",
        "profile.jsonl",
        "resume.jsonl",
        "sessions/NeiKos496-logger@work-s-1/projects/p/s-1.jsonl",
        "traces/t.trace.json",
    ];
    assert_eq!(there, all);
    let log = format!("main:{key}/sessions/NeiKos496-logger@work-s-1/projects/p/s-1.jsonl");
    let log = git(&kept, &["show", &log]);
    assert_eq!(log, "{\"said\": \"it is [redacted]\"}\n");

    let said = client.does("backups.epics", json!({"target": "own"}));
    let held = &said["epics"][0];
    assert_eq!((&held["key"], &held["here"]), (&json!(key), &json!(true)));
    assert_eq!(
        (&held["how"], &held["chat"]),
        (&json!("done"), &json!(false))
    );
    std::fs::remove_dir_all(&epic.at).unwrap();
    let said = client.does("backups.epics", json!({"target": "own"}));
    assert_eq!(said["epics"][0]["here"], false);
    let pulled = client.does("backups.pull", json!({"target": "own", "key": key}));
    assert_eq!(pulled, json!({"name": ONE}));
    assert_eq!(epic.record().last().unwrap()["event"], "imported");
    let refused = client.call("backups.pull", json!({"target": "own", "key": key}));
    assert_eq!(refused["error"]["code"], 400);
    let refused = client.call("backups.pull", json!({"target": "own", "key": "a/b/../c"}));
    assert_eq!(refused["error"]["code"], 400);
    // Of its backups, those made here are read back.
    let said = client.does("runs.get", json!({"name": ONE}));
    assert_eq!(said["backed"], json!({}));
    client.does("runs.backup", json!({"name": ONE, "to": ["own"]}));
    let went = backed(&epic, 1);
    let said = client.does("runs.get", json!({"name": ONE}));
    assert_eq!(said["backed"]["own"]["ok"], true, "{went:?}");
}

/// Changes what a repository holds, as another machine that backs up to it does.
fn puts(home: &Home, kept: &Path, puts: impl FnOnce(&Path)) {
    let at = home.env.tmp.path().join("elsewhere");
    let _ = std::fs::remove_dir_all(&at);
    let (from, to) = (kept.to_str().unwrap(), at.to_str().unwrap());
    git(kept, &["clone", "--quiet", from, to]);
    puts(&at);
    git(&at, &["add", "--all"]);
    let who = ["-c", "user.name=a", "-c", "user.email=a@b"];
    git(
        &at,
        &[&who[..], &["commit", "--quiet", "-m", "theirs"]].concat(),
    );
    git(&at, &["push", "--quiet", "origin", "HEAD:main"]);
}

/// REQ-DAEMON-037: a chat a target holds is listed as one, of no flow, and is pulled among the
/// chats; one that 0.2 kept as an epic is an epic, there and here.
#[test]
fn a_chat_is_pulled_among_the_chats() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    home.settings(&target("own", &kept));
    let workspace = home.workspace();
    puts(&home, &kept, |at| {
        for (name, record, also) in [
            (ONE, "chat.jsonl", json!({})),
            (TWO, "epic.jsonl", json!({"kind": "chat", "flow": "chat"})),
        ] {
            let at = at.join("box/-w").join(name);
            std::fs::create_dir_all(&at).unwrap();
            let mut began = json!({
                "event": "began", "at": "2026-01-02T00:00:00.000Z", "task": "what is here?",
                "workspace": workspace,
            });
            let also = also.as_object().unwrap().clone();
            began.as_object_mut().unwrap().extend(also);
            std::fs::write(at.join(record), format!("{began}\n")).unwrap();
            let manifest = json!({
                "epic": name, "run": {"flow": "chat", "task": "what is here?"},
                "workspace": {"at": workspace, "head": ""},
            });
            std::fs::write(at.join("manifest.json"), manifest.to_string()).unwrap();
        }
    });
    let home = home.started();
    let mut client = home.client();
    let mut held = || client.does("backups.epics", json!({"target": "own"}))["epics"].clone();
    let there = held();
    for (at, name) in [TWO, ONE].iter().enumerate() {
        let (one, key) = (&there[at], format!("box/-w/{name}"));
        let is_chat = *name == ONE;
        let flow = if is_chat { "" } else { "chat" };
        assert_eq!((&one["key"], &one["flow"]), (&json!(key), &json!(flow)));
        assert_eq!(
            (&one["chat"], &one["here"]),
            (&json!(is_chat), &json!(false))
        );
        assert_eq!(one["task"], "what is here?");
    }
    let chats = home
        .env
        .data
        .join("hmz/chats")
        .join(written::flat(&workspace));
    let mut client = home.client();
    let epics = home.kept(&workspace);
    for (name, at, record, other) in [
        (ONE, &chats, "chat.jsonl", &epics),
        (TWO, &epics, "epic.jsonl", &chats),
    ] {
        let asked = json!({"target": "own", "key": format!("box/-w/{name}")});
        let said = client.does("backups.pull", asked.clone());
        assert_eq!(said, json!({"name": name}));
        let record = written::lines(&at.join(name).join(record));
        let last = record.last().unwrap();
        assert_eq!(last["event"], "imported");
        assert!(
            last["from"].as_str().unwrap().starts_with("box/-w/"),
            "{last}"
        );
        assert!(!other.join(name).exists(), "{name}");
        assert_eq!(client.call("backups.pull", asked)["error"]["code"], 400);
    }
    let there = client.does("backups.epics", json!({"target": "own"}));
    let here = there["epics"].as_array().unwrap().iter();
    assert!(
        here.clone().count() == 2 && here.clone().all(|one| one["here"] == true),
        "{there}"
    );
}

/// REQ-DAEMON-037: what a link in a repository leads to is no epic of it: it is neither listed nor
/// pulled, and a backup that would go there fails, having touched nothing of it.
#[test]
fn nothing_behind_a_link_in_a_repository_is_touched() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    home.settings(&(target("own", &kept) + "[backup]\ndefaults = [\"own\"]\n"));
    let epic = home.epic(ONE);
    let home = home.started();
    let mut client = home.client();
    // One started with no target goes to those set.
    let said = client.does("runs.backup", json!({"name": ONE}));
    assert_eq!(said, json!({"queued": ["own"]}));
    assert_eq!(backed(&epic, 1)[0]["ok"], true);
    let there = client.does("backups.epics", json!({"target": "own"}));
    let key = there["epics"][0]["key"].as_str().unwrap().to_owned();
    let (above, _) = key.rsplit_once('/').unwrap();

    let outside = home.env.tmp.path().join("outside");
    puts(&home, &kept, |at| {
        // What it leads to is an epic all the same, with something of its own beside it.
        std::fs::rename(at.join(above), &outside).unwrap();
        std::fs::write(outside.join(ONE).join("precious"), "kept").unwrap();
        std::os::unix::fs::symlink(&outside, at.join(above)).unwrap();
    });
    let holds = || {
        let all = walkdir::WalkDir::new(&outside).sort_by_file_name();
        let all = all.into_iter().map(Result::unwrap);
        let all = all.filter(|one| one.file_type().is_file());
        let all = all.map(|one| (one.path().to_owned(), std::fs::read(one.path()).unwrap()));
        all.collect::<Vec<_>>()
    };
    let before = holds();
    client.does("runs.backup", json!({"name": ONE}));
    let went = backed(&epic, 2);
    assert_eq!(went[1]["ok"], false, "{went:?}");
    let said = format!("{key} is not a plain directory in the backup");
    assert_eq!(went[1]["error"], json!(said));
    assert!(before == holds());
    let there = client.does("backups.epics", json!({"target": "own"}));
    assert_eq!(there["epics"], json!([]));
    std::fs::remove_dir_all(&epic.at).unwrap();
    let refused = client.call("backups.pull", json!({"target": "own", "key": key}));
    assert_eq!(refused["error"]["code"], 400, "{refused}");
    assert!(!epic.at.exists());
}

/// REQ-DAEMON-037: a push another machine came before is made again from what is there by then;
/// and a target removed while a backup to it waited is said to be none.
#[test]
fn a_push_another_came_before_is_made_again() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    home.settings(&target("own", &kept));
    let (one, two) = (home.epic(ONE), home.epic(TWO));
    let tmp = home.env.tmp.path().canonicalize().unwrap();
    // Theirs, made and not pushed yet.
    let theirs = tmp.join("theirs");
    git(
        &kept,
        &[
            "clone",
            "--quiet",
            kept.to_str().unwrap(),
            theirs.to_str().unwrap(),
        ],
    );
    std::fs::write(theirs.join("theirs.txt"), "x").unwrap();
    git(&theirs, &["add", "--all"]);
    let who = ["-c", "user.name=a", "-c", "user.email=a@b"];
    git(
        &theirs,
        &[&who[..], &["commit", "--quiet", "-m", "theirs"]].concat(),
    );
    let programs = tmp.join("programs");
    std::fs::create_dir(&programs).unwrap();
    let path = std::env::var("PATH").unwrap();
    let (first, shut) = (tmp.join("first"), tmp.join("shut"));
    std::fs::write(&shut, "").unwrap();
    let says = format!(
        "PATH='{path}'\ncase \" $* \" in *' push '*) if mkdir '{}' 2>/dev/null; then\n\
         while [ -e '{}' ]; do sleep 0.05; done\n\
         (unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE; git -C '{}' push -q origin HEAD:main)\n\
         fi;; esac\nexec git \"$@\"\n",
        first.display(),
        shut.display(),
        theirs.display()
    );
    script(&programs.join("git"), &says);
    let mut daemon = home.env.cmd();
    daemon.env("PATH", format!("{}:{path}", programs.display()));
    let _daemon = home.env.spawns(daemon);
    let mut client = home.client();
    client.does("runs.backup", json!({"name": ONE, "to": ["own"]}));
    let until = Instant::now() + Duration::from_secs(60);
    while !first.exists() {
        assert!(Instant::now() < until, "nothing was pushed");
        std::thread::sleep(Duration::from_millis(20));
    }
    client.does("runs.backup", json!({"name": TWO, "to": ["own"]}));
    home.settings("[backup]\ntargets = []\n");
    std::fs::remove_file(&shut).unwrap();
    let went = backed(&one, 1);
    assert_eq!((went.len(), &went[0]["ok"]), (1, &json!(true)), "{went:?}");
    let files = git(&kept, &["ls-tree", "-r", "--name-only", "main"]);
    assert!(
        files.contains("theirs.txt") && files.contains(ONE),
        "{files}"
    );
    let went = backed(&two, 1);
    let said = (&went[0]["ok"], &went[0]["error"]);
    let none = json!("no backup target is named own");
    assert_eq!(said, (&json!(false), &none));
    assert!(!git(&kept, &["ls-tree", "-r", "--name-only", "main"]).contains(TWO));
}

/// `effects.yaml`, `env.read`, and REQ-DAEMON-052: git, whether it backs an epic up or looks at the
/// workspace of one, is told what it reaches a repository and finds a sign-in by, and nothing else
/// of what the daemon was told; and whose the commits are, for a backup, whose ssh asks nobody.
#[test]
fn git_is_told_nothing_but_what_reaches_a_repository() {
    // Where a sign-in of the user's is found among them, and settings of git's by variables.
    const TOLD: [&str; 32] = [
        "SSH_AUTH_SOCK",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "no_proxy",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "GIT_SSL_CAINFO",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "DBUS_SESSION_BUS_ADDRESS",
        "GNUPGHOME",
        "PASSWORD_STORE_DIR",
        "GH_CONFIG_DIR",
        "GH_TOKEN",
        "GITHUB_TOKEN",
        "GH_ENTERPRISE_TOKEN",
        "GITHUB_ENTERPRISE_TOKEN",
        "GIT_ASKPASS",
        "SSH_ASKPASS",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XAUTHORITY",
        "GIT_CONFIG_COUNT",
        "GIT_CONFIG_KEY_0",
        "GIT_CONFIG_VALUE_0",
        "GIT_CONFIG_KEY_1",
        "GIT_CONFIG_VALUE_1",
    ];
    /// Whose the commits of a backup are, and those of nothing else.
    const WHOSE: [&str; 4] = [
        "GIT_AUTHOR_NAME",
        "GIT_AUTHOR_EMAIL",
        "GIT_COMMITTER_NAME",
        "GIT_COMMITTER_EMAIL",
    ];
    const OWN: [&str; 7] = [
        "OF_THE_USERS_OWN",
        "GIT_DIR",
        "GIT_WORK_TREE",
        "AWS_SECRET_ACCESS_KEY",
        "OPENAI_API_KEY",
        "GIT_CONFIG_KEY_2",
        "GIT_CONFIG_VALUE_2",
    ];
    let home = Home::new();
    let configured = home.env.config.join("git/config").display().to_string();
    let given = |name: &str| match name {
        "GIT_CONFIG_COUNT" => "2".to_owned(),
        "GIT_CONFIG_GLOBAL" => configured.clone(),
        // A setting of nobody's, and a file or a directory that is nowhere.
        _ if name.starts_with("GIT_CONFIG_KEY") => format!("of.{}", name.replace('_', "-")),
        _ => format!("/of/{name}"),
    };
    let kept = repository(&home, "kept.git");
    home.settings(&target("own", &kept));
    let workspace = home.workspace();
    let workspace = Path::new(&workspace);
    git(workspace, &["init", "--quiet"]);
    let who = ["-c", "user.name=a", "-c", "user.email=a@b"];
    let one = ["commit", "--quiet", "--allow-empty", "-m", "one"];
    git(workspace, &[&who[..], &one].concat());
    let head = git(workspace, &["rev-parse", "HEAD"]);
    let epic = home.epic(ONE);
    let imported = home.epic(TWO);
    imported.says(json!({"event": "imported", "head": head.trim()}));

    let tmp = home.env.tmp.path().canonicalize().unwrap();
    let (programs, told) = (tmp.join("programs"), tmp.join("told"));
    std::fs::create_dir(&programs).unwrap();
    std::fs::create_dir(&told).unwrap();
    let path = std::env::var("PATH").unwrap();
    // Each git leaves what it was asked and told in a file of its own.
    let says = format!(
        "PATH='{path}'\n(echo \"asked $*\"; env) > '{}'/$$\nexec git \"$@\"\n",
        told.display()
    );
    script(&programs.join("git"), &says);
    let mut daemon = home.env.cmd();
    for name in ["GIT_SSH", "GIT_SSH_COMMAND"] {
        daemon.env_remove(name);
    }
    daemon.env("PATH", format!("{}:{path}", programs.display()));
    for name in TOLD.iter().chain(&WHOSE).chain(&OWN) {
        daemon.env(name, given(name));
    }
    let _daemon = home.env.spawns(daemon);
    let mut client = home.client();
    let row = client.does("runs.get", json!({"name": TWO}));
    client.does("runs.backup", json!({"name": ONE, "to": ["own"]}));
    let went = backed(&epic, 1);

    let told = std::fs::read_dir(&told).unwrap();
    let told: Vec<String> = told
        .map(|one| std::fs::read_to_string(one.unwrap().path()).unwrap())
        .collect();
    for asked in [" cat-file ", " rev-parse HEAD", " fetch ", " push "] {
        let is_asked = |one: &String| one.lines().next().unwrap().contains(asked);
        assert!(told.iter().any(is_asked), "no git was asked to{asked}");
    }
    for one in &told {
        let told = |name: &&str| format!("{name}={}", given(name));
        let has = |name: &&&str| one.lines().any(|line| line == told(name));
        let asked = one.lines().next().unwrap();
        let less: Vec<_> = TOLD.iter().filter(|name| !has(name)).collect();
        assert!(less.is_empty(), "{asked}: not told {less:?}");
        let more: Vec<_> = OWN.iter().filter(has).collect();
        assert!(more.is_empty(), "{asked}: told {more:?}");
        let backs_up = asked.contains("commit.gpgSign=false");
        let whose = WHOSE.iter().filter(has).count();
        assert_eq!(whose, if backs_up { WHOSE.len() } else { 0 }, "{asked}");
        let ssh = one
            .lines()
            .find(|line| line.starts_with("GIT_SSH_COMMAND="));
        let asks = "GIT_SSH_COMMAND=ssh -o BatchMode=yes -o ConnectTimeout=20";
        assert_eq!(ssh, backs_up.then_some(asks), "{asked}");
    }
    assert_eq!(went[0]["ok"], true, "{went:?}");
    assert_eq!(row["foreign"], "");
    let whose = git(&kept, &["log", "-1", "--format=%an %ae %cn %ce", "main"]);
    assert_eq!(whose.trim(), WHOSE.map(given).join(" "));
}

/// REQ-DAEMON-074 (Plain http): a target named by a URL that nothing protects on the way is said to
/// have failed, naming its scheme, and no git is started for it; the one beside it is backed up to.
#[test]
fn req_daemon_074_a_target_nothing_protects_is_backed_up_to_by_no_git() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    let tmp = home.env.tmp.path().canonicalize().unwrap();
    let listener = TcpListener::bind("127.0.0.1:0").unwrap();
    listener.set_nonblocking(true).unwrap();
    let at = listener.local_addr().unwrap();
    let refused = [
        ("http", format!("http://me:{TOKEN}@{at}/x"), "http"),
        ("capitals", format!("HTTP://{at}/x"), "http"),
        ("git", format!("git://{at}/x"), "git"),
        ("ftp", format!("ftp://{at}/x"), "ftp"),
        (
            "helper",
            format!("ext::touch {}/ran", tmp.display()),
            "ext::",
        ),
        ("helped", format!("http::https://{at}/x"), "http::"),
    ];
    let mut said = target("own", &kept);
    for (name, url, _) in &refused {
        said += &target(name, Path::new(url));
    }
    home.settings(&said);
    let epic = home.epic(ONE);
    let programs = tmp.join("programs");
    std::fs::create_dir(&programs).unwrap();
    let path = std::env::var("PATH").unwrap();
    let asked = tmp.join("asked");
    let says = format!(
        "echo \"$*\" >> '{}'\nPATH='{path}' exec git \"$@\"\n",
        asked.display()
    );
    script(&programs.join("git"), &says);
    let mut daemon = home.env.cmd();
    daemon.env("PATH", format!("{}:{path}", programs.display()));
    // Not even where the user's git may ask by whatever it is told.
    for (name, value) in [
        ("GIT_CONFIG_COUNT", "1"),
        ("GIT_CONFIG_KEY_0", "protocol.allow"),
        ("GIT_CONFIG_VALUE_0", "always"),
    ] {
        daemon.env(name, value);
    }
    let _daemon = home.env.spawns(daemon);
    let mut client = home.client();
    let to: Vec<_> = refused.iter().map(|(name, ..)| *name).collect();
    let to = [&["own"], &to[..]].concat();
    client.does("runs.backup", json!({"name": ONE, "to": to}));
    let went = backed(&epic, to.len());
    let of = |name: &str| went.iter().find(|one| one["to"] == name).unwrap();
    assert_eq!(of("own")["ok"], true, "{went:?}");
    let asked = std::fs::read_to_string(asked).unwrap();
    for (name, _, scheme) in &refused {
        let went = of(name);
        assert_eq!(went["ok"], false, "{went}");
        let why = went["error"].as_str().unwrap();
        assert!(why.contains(&format!(": {scheme} is refused")), "{why}");
        assert!(!why.contains(TOKEN), "{why}");
        let is_for = |line: &&str| line.contains(&format!("/backup/{name} "));
        assert_eq!(asked.lines().find(is_for), None, "{name}");
        // Nor is it read from.
        let said = client.call("backups.epics", json!({"target": name}));
        let why = said["error"]["message"].as_str().unwrap();
        assert!(why.contains(&format!(": {scheme} is refused")), "{said}");
    }
    assert!(asked.contains("/backup/own "), "{asked}");
    let came = listener.accept().map_err(|why| why.kind());
    assert_eq!(came.unwrap_err(), ErrorKind::WouldBlock);
    assert!(!tmp.join("ran").exists());
}

/// REQ-DAEMON-037: one target that cannot be reached is said so, and the other is backed up to.
#[test]
fn a_target_that_cannot_be_reached_is_said() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    let gone = home.env.tmp.path().join("gone.git");
    let said = format!("{}{}", target("own", &kept), target("lost", &gone));
    home.settings(&said);
    let epic = home.epic_of(ONE, json!({"backup": ["own", "lost"]}));
    let home = home.started();
    let mut client = home.client();
    let said = client.does("runs.backup", json!({"name": ONE}));
    assert_eq!(said, json!({"queued": ["own", "lost"]}));
    let mut went = backed(&epic, 2);
    went.sort_by_key(|one| one["to"].to_string());
    assert_eq!(
        (&went[0]["to"], &went[0]["ok"]),
        (&json!("lost"), &json!(false))
    );
    assert_ne!(went[0]["error"], "");
    assert_eq!(
        (&went[1]["to"], &went[1]["ok"]),
        (&json!("own"), &json!(true))
    );
    let row = client.does("runs.get", json!({"name": ONE}));
    assert_eq!(row["how"], "done");
    assert_eq!(row["backed"]["lost"]["ok"], false);
    let refused = client.call("backups.epics", json!({"target": "lost"}));
    assert_eq!(refused["error"]["code"], 502);
}

/// REQ-DAEMON-037: a push the target itself refuses is made once more and then given up, with what
/// it said of it told without a credential.
#[test]
fn a_push_refused_twice_is_said() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    let hook = kept.join("hooks/pre-receive");
    std::fs::create_dir_all(hook.parent().unwrap()).unwrap();
    let pushed = home.env.tmp.path().join("pushed");
    let says = format!(
        "echo one >> '{}'\necho 'no push to https://me:hunter2hunter2@host/kept.git' >&2\n\
         exit 1\n",
        pushed.display()
    );
    script(&hook, &says);
    home.settings(&target("own", &kept));
    let epic = home.epic(ONE);
    let home = home.started();
    let mut client = home.client();
    client.does("runs.backup", json!({"name": ONE, "to": ["own"]}));
    let went = backed(&epic, 1);
    assert_eq!((went.len(), &went[0]["ok"]), (1, &json!(false)), "{went:?}");
    let why = went[0]["error"].as_str().unwrap();
    assert!(why.contains("no push to https://"), "{why}");
    assert!(!why.contains("hunter2"), "{why}");
    let pushed = std::fs::read_to_string(&pushed).unwrap();
    assert_eq!(pushed, "one\none\n");
    assert_eq!(git(&kept, &["for-each-ref"]), "");
}

/// REQ-DAEMON-037: a backup is seen through by a daemon nobody is left to serve, which then goes.
#[test]
fn a_backup_outlasts_whoever_asked_for_it() {
    let home = Home::new();
    let kept = repository(&home, "kept.git");
    home.settings(&target("own", &kept));
    let epic = home.epic(ONE);
    // A push that takes longer than a daemon lingers with nobody there.
    let slow = home.env.tmp.path().join("slow");
    std::fs::create_dir(&slow).unwrap();
    let path = std::env::var("PATH").unwrap();
    let says =
        format!("PATH='{path}'\ncase \" $* \" in *' push '*) sleep 4;; esac\nexec git \"$@\"\n");
    script(&slow.join("git"), &says);
    let mut daemon = home.env.cmd();
    daemon.env("PATH", format!("{}:{path}", slow.display()));
    assert!(daemon.arg("daemon").status().unwrap().success());
    let until = Instant::now() + Duration::from_secs(10);
    while !home.env.is_up() {
        assert!(Instant::now() < until, "no daemon came up");
        std::thread::sleep(Duration::from_millis(20));
    }
    let mut client = home.client();
    client.does("runs.backup", json!({"name": ONE, "to": ["own"]}));
    drop(client);
    let went = backed(&epic, 1);
    assert_eq!(went[0]["ok"], true, "{went:?}");
    let until = Instant::now() + Duration::from_secs(20);
    while home.env.daemon_json().exists() {
        assert!(Instant::now() < until, "the daemon stayed");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// REQ-DAEMON-037: what is signed into a target's url, however it is, is in no record and no
/// answer: of a backup that failed, of a target not reached, and of an epic pulled.
#[test]
fn nothing_signed_into_a_target_is_said() {
    const TOKEN: &str = "glpat-ABCDEFGHIJKLMNOP";
    let home = Home::new();
    // Repositories git reaches as paths, and names as it was given them where they fail.
    let kept = format!("me:hunter2@hunter2@host/kept.git?private_token={TOKEN}");
    let kept = repository(&home, &kept);
    let own = kept.to_str().unwrap().replace("/me:", "//me:");
    let gone = home.env.tmp.path().join("gone.git");
    let gone = gone.display();
    let lost = [
        ("query", format!("{gone}?private_token={TOKEN}")),
        ("minted", format!("{gone}/{TOKEN}")),
        ("named", format!("{gone}/GIT_TOKEN=hunter2hunter2")),
    ];
    let mut said = target("own", Path::new(&own));
    for (name, url) in &lost {
        said += &target(name, Path::new(url));
    }
    home.settings(&said);
    let epic = home.epic(ONE);
    let home = home.started();
    let mut client = home.client();
    let plain = |said: &Value| {
        let said = said.to_string();
        assert!(!said.contains(TOKEN) && !said.contains("hunter2"), "{said}");
        said
    };
    let names = ["own", "query", "minted", "named"];
    client.does("runs.backup", json!({"name": ONE, "to": names}));
    let went = backed(&epic, 4);
    for one in &went {
        let said = plain(one);
        assert_eq!(one["ok"], one["to"] == "own", "{said}");
        assert_eq!(said.contains("[redacted]"), one["to"] != "own", "{said}");
    }
    plain(&client.does("runs.get", json!({"name": ONE})));
    plain(&client.does("runs.list", json!({})));
    for (name, _) in &lost {
        for (method, also) in [("backups.epics", None), ("backups.pull", Some("m/w/e"))] {
            let mut asked = json!({"target": name});
            if let Some(key) = also {
                asked["key"] = json!(key);
            }
            let refused = client.call(method, asked);
            assert_eq!(refused["error"]["code"], 502, "{refused}");
            assert!(plain(&refused).contains("[redacted]"), "{refused}");
        }
    }
    let held = client.does("backups.epics", json!({"target": "own"}));
    let key = held["epics"][0]["key"].clone();
    std::fs::remove_dir_all(&epic.at).unwrap();
    client.does("backups.pull", json!({"target": "own", "key": key}));
    let record = epic.record();
    let last = record.last().unwrap();
    assert_eq!(last["event"], "imported");
    assert!(plain(last).contains("private_token=[redacted]"), "{last}");
}

/// Why a target over ssh is not reached is said without what signs in to it, though ssh names where
/// it was going by no URL.
#[test]
fn what_ssh_says_of_a_target_is_shown_without_what_signs_in() {
    // Run again by itself, as which ssh there is is told by the environment.
    const NAME: &str = "what_ssh_says_of_a_target_is_shown_without_what_signs_in";
    if std::env::var_os("SSH_REFUSES").is_none() {
        let root = tempfile::tempdir().unwrap();
        let ssh = root.path().join("ssh");
        let says = "for one; do case $one in *@*) echo \"$one: Permission denied.\" >&2;; esac; \
                    done\nexit 255\n";
        script(&ssh, says);
        let mut again = Command::new(std::env::current_exe().unwrap());
        again.args(["--exact", NAME]).env("SSH_REFUSES", "x");
        again.env("GIT_SSH_COMMAND", &ssh);
        let done = again.output().unwrap();
        let said = String::from_utf8_lossy(&done.stdout);
        assert!(done.status.success() && said.contains("1 passed"), "{said}");
        return;
    }
    let targets = [
        ("own", "me:hunter2"),
        ("mail", "me%40o.test:hunter2"),
        ("nobody", ":hunter2"),
        ("space", "me%40o.test:hunter2%20hunter2"),
        ("slash", "me%40o.test:hunter2%2Fx"),
        ("git", "git"),
    ];
    let home = Home::new();
    let said = targets.map(|(name, signed)| {
        let url = format!("ssh://{signed}@h.test/r.git");
        target(name, Path::new(&url))
    });
    home.settings(&said.concat());
    let home = home.started();
    let mut client = home.client();
    for (name, _) in targets {
        let refused = client.call("backups.epics", json!({"target": name}));
        assert_eq!(refused["error"]["code"], 502, "{refused}");
        let said = refused.to_string();
        let shown = match name {
            "git" => "git@h.test: Permission denied.",
            "slash" => "[redacted]: Permission denied.",
            _ => "[redacted]@h.test: Permission denied.",
        };
        assert!(said.contains(shown) && !said.contains("hunter2"), "{said}");
    }
}
