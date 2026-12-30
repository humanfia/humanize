//! Records as the Python daemon reads them and writes them, which this one's readings and its
//! own records are held to: over many random ones, kept in `oracle/golden`, and over others made
//! anew wherever its checkout is at hand.

use std::collections::BTreeMap;
use std::fs::{self, File};
use std::io::Write;
use std::os::fd::AsRawFd;
use std::os::unix::fs::MetadataExt;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, LazyLock};

use hmz_daemon::epic::{self, Agent, Called, Check, Had, Kept, Making, Spent, Uncarried};
use hmz_daemon::places::Places;
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::money::Counting;
use hmz_daemon::seam::record::{ChatBegins, Ending, EpicBegins, Record, Records, SessionLine};
use hmz_daemon::wire::pyjson::{Style, dumps};
use regex::Regex;
use serde_json::{Map, Value, json};
use time::macros::datetime;

type Readings = BTreeMap<String, String>;

/// Random runs, and what the Python daemon wrote of them: `asked`, what `came` of each, `names`,
/// and the `tree` they left.
const WROTE: &str = include_str!("oracle/golden/runs.json");
/// Random records and what the Python daemon read of them: `files`, and `readings`.
const MADE: &str = include_str!("oracle/golden/records.json");

fn places(root: &Path) -> Places {
    let at = |name: &str| root.join(name).join("hmz");
    Places {
        config: at("config"),
        data: at("data"),
        state: at("state"),
        cache: at("cache"),
        machine: at("run"),
    }
}

fn name(at: &Path) -> String {
    at.file_name().unwrap().to_str().unwrap().to_owned()
}

fn names(all: &[PathBuf]) -> Vec<String> {
    all.iter().map(|one| name(one)).collect()
}

fn flat(said: &str) -> String {
    let plain = |one: char| {
        if one.is_ascii_alphanumeric() {
            one
        } else {
            '-'
        }
    };
    said.chars().map(plain).collect()
}

/// Puts files under a root as `records.py` does.
fn put(root: &Path, files: &Map<String, Value>) {
    let mut files: Vec<_> = files.iter().collect();
    files.sort_by_key(|one| one.0);
    let said_root = root.to_str().unwrap();
    for (name, said) in files {
        let at = root.join(name.replace("-ROOT", &flat(said_root)));
        let above = at.parent().unwrap();
        fs::create_dir_all(above).unwrap();
        let number = fs::metadata(above.join(".held")).map_or(0, |one| one.ino());
        let said = said.as_str().unwrap().replace("/ROOT", said_root);
        let said = said.replace("\"$INO\"", &number.to_string());
        let bytes: Vec<u8> = said.chars().map(|one| u8::try_from(one).unwrap()).collect();
        fs::write(at, bytes).unwrap();
    }
    for one in fs::read_dir(root.join("work")).unwrap() {
        let at = one.unwrap().path();
        if !at.join(".repo").exists() {
            continue;
        }
        for said in [
            ["init", "-q", "."].as_slice(),
            &["commit", "-q", "--allow-empty", "-m", "x"],
        ] {
            let done = Command::new("git")
                .current_dir(&at)
                .env("GIT_CONFIG_GLOBAL", "/dev/null")
                .args(["-c", "user.name=x", "-c", "user.email=x"])
                .args(said)
                .status();
            assert!(done.unwrap().success());
        }
    }
}

fn agent(one: &Agent) -> Value {
    one.to_json()
}

fn session(one: &Kept) -> Value {
    json!({
        "agent": one.agent, "backend": one.backend, "provider": one.provider, "ident": one.ident,
        "name": one.name, "at": one.opened, "flow": one.flow, "parent": one.parent,
        "record": one.record, "where": one.at, "harness": one.harness,
    })
}

fn called(all: &[Called]) -> Value {
    all.iter()
        .map(|one| {
            json!({
                "flow": one.flow, "task": one.task, "record": one.record, "began": one.began,
                "ended": one.ended, "how": one.how, "calls": called(&one.calls),
            })
        })
        .collect()
}

fn had(one: &Had) -> Value {
    json!({
        "at": one.name(), "flow": one.flow, "task": one.task, "workspace": one.workspace,
        "began": one.began, "ended": one.ended, "how": one.how,
        "agents": one.agents.iter().map(agent).collect::<Vec<_>>(),
        "sessions": one.sessions.iter().map(session).collect::<Vec<_>>(),
        "called": called(&one.called), "resumable": one.resumable, "ref": one.canonical,
        "envs": one.envs, "used": one.used, "params": one.params, "budget": one.budget,
        "picked_up": one.picked_up, "reopened": one.reopened, "profile_flow": one.profile_flow,
        "profile_environment": one.profile_environment, "spent": one.spent, "backup": one.backup,
        "backed": one.backed, "kind": one.kind(), "prefer": one.prefer,
        "permission": one.permission, "title": one.title, "archived": one.archived,
        "workdir": one.workdir, "env": one.env, "forked": one.forked, "adopted": one.adopted,
        "updated": one.updated, "ai": one.ai, "error": one.error,
        "spent_before": one.spent_before, "unread": one.unread,
    })
}

fn bytes(said: &[u8]) -> String {
    said.iter().map(|one| char::from(*one)).collect()
}

fn checked(said: Result<Vec<u8>, Uncarried>) -> Value {
    match said {
        Ok(journal) => json!(bytes(&journal)),
        Err(Uncarried::Stands(why)) => json!({"uncarried": why}),
        Err(Uncarried::Unreadable(why)) => json!({"unreadable": why}),
        Err(Uncarried::Unsaved(why)) => json!({"unsaved": why}),
    }
}

fn error(why: impl ToString) -> Value {
    json!({"error": why.to_string()})
}

fn sorted(at: &Path) -> Vec<PathBuf> {
    let all = fs::read_dir(at).into_iter().flatten();
    let mut all: Vec<PathBuf> = all.map(|one| one.unwrap().path()).collect();
    all.sort();
    all
}

/// Every reading of every record under a root, as `records.py` names and says each.
fn readings(root: &Path) -> Readings {
    let places = places(root);
    let mut said: BTreeMap<String, Value> = BTreeMap::new();
    let mut runs = Vec::new();
    let (local, plain) = ("local:f".to_owned(), "f".to_owned());
    let flows = [local.as_str(), "f", "g"];
    let own = [local.clone(), plain];
    let mut all = Vec::new();
    for kind in sorted(&root.join("data/hmz")) {
        for workspace in sorted(&kind) {
            all.extend(sorted(&workspace));
        }
    }
    let mut going = Vec::new();
    for one in all.iter().filter(|one| one.join(".going").exists()) {
        let lock = File::open(one.join(".held")).unwrap();
        // SAFETY: a plain system call on a descriptor held open.
        assert_eq!(unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX) }, 0);
        going.push(lock);
    }
    for at in all {
        if name(&at).starts_with('.') || !at.is_dir() {
            continue;
        }
        let (workspace, kind) = (at.parent().unwrap(), at.ancestors().nth(2).unwrap());
        let of = format!("{}/{}/{}", name(kind), name(workspace), name(&at));
        let mut say = |what: &str, value: Value| said.insert(format!("{of} {what}"), value);
        let lenient = epic::read_some(&places, &at);
        if let Some(one) = &lenient {
            let went = epic::ending(one, epic::going(&at)).to_owned();
            let finds = |how, flow, text| json!(epic::found(one, &went, how, flow, text));
            let found = [
                json!(went),
                finds("done", "", ""),
                finds("", "chat", ""),
                finds("", "f", ""),
                finds("", "", "STRASSE"),
            ];
            say("found", json!(found));
            runs.push(one.clone());
        }
        let strict = epic::read(&places, &at);
        let strict = strict.map_or_else(error, |one| one.as_ref().map_or(Value::Null, had));
        say("read", strict);
        say("read some", lenient.as_ref().map_or(Value::Null, had));
        say("liveness", json!(epic::liveness(&at).as_str()));
        say("tree", called(&epic::tree(&at)));
        say("records", json!(names(&epic::records(&at))));
        say("historical", json!(epic::historical(&at)));
        say("chatted", json!(epic::chatted(&at)));
        for flow in ["", "local:f", "f", "g"] {
            let state = epic::state(&at, flow);
            let state = state.map_or_else(error, |one| Value::Object(one.read()));
            say(&format!("state {flow}"), state);
            let some = epic::state_some(&at, flow);
            say(&format!("state some {flow}"), Value::Object(some.read()));
        }
        if name(kind) == "chats" {
            continue;
        }
        let workspace_name = name(workspace);
        let number = workspace_name.rsplit('-').next().unwrap();
        let here = root.join("work").join(number);
        say("line", json!(names(&epic::line(&at))));
        let spent = |one: Spent| json!([one.cost, one.counting == Counting::Exact]);
        say("outlay", epic::outlay(&at).map_or(Value::Null, spent));
        say("certified", json!(epic::certified(&at)));
        say("foreign", json!(epic::foreign(&at)));
        let any = epic::checked(&places, &at, &Check::default());
        say("checked", checked(any));
        let asks = Check {
            workspace: Some(&here),
            flows: &own,
            unnamed: true,
            live: None,
        };
        say("checked here", checked(epic::checked(&places, &at, &asks)));
        let before = epic::predecessor(&at, workspace);
        let before = before.map_or_else(error, |one| json!(one.as_deref().map(name)));
        say("predecessor", before);
    }
    for here in sorted(&root.join("work")) {
        let of = name(&here);
        let mut say = |what: &str, value: Value| said.insert(format!("{of} {what}"), value);
        say("epics", json!(names(&epic::epics(&places, &here))));
        say("chats", json!(names(&epic::chats(&places, Some(&here)))));
        for flow in flows {
            let newest: Vec<PathBuf> = epic::newest(&places, flow, &here).collect();
            say(&format!("newest {flow}"), json!(names(&newest)));
            let one = epic::resumed(&places, flow, &here);
            say(&format!("resumed {flow}"), json!(one.as_deref().map(name)));
        }
        let (made, unread) = epic::attempted(&places, "attempt-1", &here);
        let made: Vec<PathBuf> = made.into_iter().map(|one| one.0).collect();
        say("attempted", json!([names(&made), unread]));
    }
    for days in [1, 7, 400] {
        let spent = epic::spending(&runs, days, datetime!(2026-11-20 12:00 UTC));
        said.insert(format!("spending {days}"), spent);
    }
    let root = root.to_str().unwrap();
    let flat = flat(root);
    let rootless = |said: String| said.replace(root, "$ROOT").replace(&flat, "-ROOT");
    said.into_iter()
        .map(|(key, one)| (rootless(key), rootless(dumps(&one, Style::DEFAULT))))
        .collect()
}

/// Holds this daemon's readings to the Python one's, and says how many there are.
fn alike(root: &Path, theirs: &Value) -> usize {
    let ours = readings(root);
    let theirs: Readings = serde_json::from_value(theirs.clone()).unwrap();
    let mut wrong = Vec::new();
    for (key, their) in &theirs {
        let our = ours.get(key).map_or("nothing", String::as_str);
        if our != their {
            let same = our.bytes().zip(their.bytes()).take_while(|(a, b)| a == b);
            let from = same.count().saturating_sub(60);
            let near = |said: &str| said.chars().skip(from).take(300).collect::<String>();
            wrong.push(format!(
                "{key}\n  here   {}\n  Python {}",
                near(our),
                near(their)
            ));
        }
    }
    let some = &wrong[..wrong.len().min(8)];
    assert!(
        wrong.is_empty(),
        "{} differ:\n{}",
        wrong.len(),
        some.join("\n")
    );
    assert_eq!(ours.len(), theirs.len());
    ours.len()
}

/// The Python daemon's checkout, beside the built things, where there is one.
fn oracle() -> Option<PathBuf> {
    let repo = Path::new(env!("CARGO_MANIFEST_DIR")).join("../..");
    let python = repo.join("target/oracle/.venv/bin/python");
    python.exists().then_some(python)
}

/// Asks the Python daemon, with a home of its own under the root.
fn asks(python: &Path, root: &Path, what: &[&str]) -> Value {
    let script = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/oracle/records.py");
    let mut command = Command::new(python);
    command.env_clear().env("PATH", "/usr/bin:/bin");
    for (name, at) in [
        ("HOME", "home"),
        ("TMPDIR", "tmp"),
        ("CLAUDE_CONFIG_DIR", "home/.claude"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_STATE_HOME", "state"),
        ("XDG_CACHE_HOME", "cache"),
    ] {
        let at = root.join(at);
        fs::create_dir_all(&at).unwrap();
        command.env(name, at);
    }
    let said = command
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .current_dir(root)
        .arg(script)
        .arg(what[0])
        .arg(root)
        .args(&what[1..])
        .output()
        .unwrap();
    let why = String::from_utf8_lossy(&said.stderr);
    assert!(said.status.success(), "{why}");
    serde_json::from_slice(&said.stdout).unwrap()
}

fn root() -> (tempfile::TempDir, PathBuf) {
    let made = tempfile::tempdir().unwrap();
    let at = made.path().canonicalize().unwrap();
    (made, at)
}

/// REQ-DAEMON-029: what the Python daemon read of random records is what this one does.
#[test]
fn records_are_read_as_the_python_daemon_read_them() {
    let golden: Value = serde_json::from_str(MADE).unwrap();
    let (_made, root) = root();
    put(&root, golden["files"].as_object().unwrap());
    assert!(alike(&root, &golden["readings"]) > 1000);
}

/// The same of records made anew at each run.
#[test]
fn records_are_read_as_the_python_daemon_reads_them() {
    let Some(python) = oracle() else {
        eprintln!("not asked: there is no checkout of the Python daemon here");
        return;
    };
    let (_made, root) = root();
    let seed = (rand::random::<u32>() >> 8).to_string();
    eprintln!("seed {seed}");
    let said = asks(&python, &root, &["made", &seed, "120"]);
    alike(&root, &said["readings"]);
}

/// What was asked of the Python daemon's records, done by this one's.
struct Doing {
    root: PathBuf,
    making: Making,
    made: BTreeMap<String, Arc<dyn Record>>,
    at: BTreeMap<String, PathBuf>,
}

/// Why something asked was not done: by the class Python raises, and in words.
struct Undone(&'static str, String);

impl From<Failure> for Undone {
    fn from(why: Failure) -> Self {
        let kind = match why.code {
            Some(503) if why.fields["unreadable"] == true => "Unreadable",
            Some(409) if why.fields.contains_key("unsaved") => "Unsaved",
            Some(409) if why.message.contains("resumed") => "Uncarried",
            _ => "Refused",
        };
        Self(kind, why.message)
    }
}

impl From<String> for Undone {
    fn from(why: String) -> Self {
        Self("ValueError", why)
    }
}

impl From<std::io::Error> for Undone {
    fn from(why: std::io::Error) -> Self {
        Self("ValueError", why.to_string())
    }
}

fn texts(said: &Value) -> Vec<String> {
    serde_json::from_value(said.clone()).unwrap()
}

fn drove(said: &Value) -> Agent {
    let text = |name: &str| said[name].as_str().unwrap().to_owned();
    Agent {
        role: text("agent"),
        backend: text("backend"),
        model: text("model"),
        effort: text("effort"),
        provider: text("provider"),
        name: text("name"),
    }
}

impl Doing {
    fn new(root: &Path) -> Self {
        Self {
            root: root.to_owned(),
            making: Making(places(root)),
            made: BTreeMap::new(),
            at: BTreeMap::new(),
        }
    }

    fn does(&mut self, one: &Value) -> Value {
        match self.tries(one) {
            Ok(came) => came,
            Err(Undone(kind, why)) => json!([kind, why]),
        }
    }

    fn known(&self, name: &Value) -> Result<PathBuf, Undone> {
        let at = self.at.get(name.as_str().unwrap()).cloned();
        at.ok_or(Undone("KeyError", String::new()))
    }

    fn of(&self, one: &Value) -> Result<Arc<dyn Record>, Undone> {
        let made = self.made.get(one["of"].as_str().unwrap()).cloned();
        made.ok_or(Undone("KeyError", String::new()))
    }

    fn keeps(&mut self, one: &Value, made: Arc<dyn Record>) {
        let name = one["name"].as_str().unwrap().to_owned();
        self.at.insert(name.clone(), made.path().to_owned());
        self.made.insert(name, made);
    }

    fn line(&self, one: &Value, into: &dyn Record) -> SessionLine {
        let said = &one["line"];
        let text = |name: &str| said[name].as_str().unwrap().to_owned();
        SessionLine {
            agent: text("agent"),
            backend: text("backend"),
            provider: text("provider"),
            ident: text("ident"),
            parent: text("parent"),
            kept: said["kept"].as_str().map(|at| into.path().join(at)),
            harness: text("harness"),
            holder: Some(said["holder"].clone()).filter(|one| !one.is_null()),
        }
    }

    fn tries(&mut self, one: &Value) -> Result<Value, Undone> {
        let here = self.root.join("work").join(one["workspace"].to_string());
        fs::create_dir_all(&here).unwrap();
        let text = |name: &str| one[name].as_str().unwrap().to_owned();
        let said = |name: &str| one[name].as_object().unwrap().clone();
        match one["ask"].as_str().unwrap() {
            "epic" => {
                let begins = &one["begins"];
                let text = |name: &str| begins[name].as_str().unwrap().to_owned();
                let resumes = match &one["resumes"] {
                    Value::Null => None,
                    of => Some(self.known(of)?),
                };
                let made = self.making.epic(EpicBegins {
                    flow: text("flow"),
                    task: text("task"),
                    workspace: here,
                    git_ref: text("ref"),
                    attempt: text("attempt"),
                    agents: begins["agents"].as_array().unwrap().clone(),
                    envs: texts(&begins["envs"]),
                    used: begins["used"].is_array().then(|| texts(&begins["used"])),
                    params: begins["params"].clone(),
                    budget: Some(begins["budget"].clone()).filter(|one| !one.is_null()),
                    resumable: begins["resumable"] == true,
                    backup: texts(&begins["backup"]),
                    ai: begins["ai"] == true,
                    resumes,
                    ..EpicBegins::default()
                })?;
                self.keeps(one, made);
            }
            "chat" => {
                let made = self.making.chat(ChatBegins {
                    task: text("task"),
                    workspace: here,
                    agent: one["agent"].clone(),
                    backup: texts(&one["backup"]),
                    ai: one["ai"] == true,
                    prefer: one["prefer"].as_str().map(str::to_owned),
                    permission: one["permission"].as_str().map(str::to_owned),
                    workdir: text("workdir"),
                    env: text("env"),
                })?;
                self.keeps(one, made);
            }
            "reopen" => {
                let made = self
                    .making
                    .reopen(&self.known(&one["of"])?, &text("task"))?;
                self.keeps(one, made);
            }
            "fork" => {
                let made = epic::forked(&self.known(&one["of"])?)?;
                self.at.insert(text("name"), made);
            }
            "adopt" => {
                let home = self.root.join("cli");
                let mut files = Vec::new();
                for (name, said) in said("files") {
                    let at = home.join(&name);
                    fs::create_dir_all(at.parent().unwrap()).unwrap();
                    fs::write(&at, said.as_str().unwrap()).unwrap();
                    files.push((name, at));
                }
                let (places, agent) = (places(&self.root), drove(&one["agent"]));
                let (session, title) = (text("session"), text("title"));
                let made = epic::adopted(&places, &here, &agent, &session, &files, &title)?;
                self.at.insert(text("name"), made);
            }
            "called" => {
                let of = self.of(one)?;
                let resumable = one["resumable"] == true;
                let made = of.called(&text("flow"), &text("task"), resumable)?;
                self.made.insert(text("name"), made);
            }
            what @ ("session" | "held") => {
                let of = self.of(one)?;
                let line = self.line(one, &*of);
                if what == "held" {
                    of.held(&line)?;
                } else {
                    of.session(&line)?;
                }
            }
            "write" if one["by"] == "note" => {
                epic::note(&self.known(&one["of"])?, &text("event"), said("said"))?;
            }
            "write" => {
                let of = self.of(one)?;
                if one["by"] == "keep" {
                    of.keep(&text("event"), said("said"))?;
                } else {
                    of.write(&text("event"), said("said"))?;
                }
            }
            "end" => self.of(one)?.end(match one["how"].as_str().unwrap() {
                "done" => Ending::Done,
                "stopped" => Ending::Stopped,
                "exceeded" => Ending::Exceeded(text("error")),
                _ => Ending::Failed(text("error")),
            })?,
            "vanish" => {
                self.of(one)?;
                self.made.remove(&text("of"));
                if !self.at.contains_key(&text("of")) {
                    return Err("a call has no lock".to_owned().into());
                }
            }
            what @ ("journal" | "torn") => {
                let at = self.known(&one["of"])?;
                let (at, said) = if what == "torn" {
                    (epic::journal(&at), "{\"event\": \"se".to_owned())
                } else {
                    (at.join("resume.jsonl"), text("said"))
                };
                let mut file = File::options().append(true).create(true).open(at).unwrap();
                file.write_all(said.as_bytes()).unwrap();
            }
            "settled" => {
                let pid = std::process::id() + one["pid"].as_u64().unwrap() as u32;
                let x = if one["elsewhere"] == true { "x" } else { "" };
                let here = format!("{}{x}", here.display());
                let at = self.known(&one["of"])?;
                return Ok(json!(epic::settled(&at, "failed", pid, &here)));
            }
            what => panic!("nothing is {what}"),
        }
        Ok(json!(""))
    }
}

/// Every file of the records under a root: who may read it, and what it holds.
fn tree(root: &Path) -> BTreeMap<String, (u32, String)> {
    let mut held = BTreeMap::new();
    let mut left = vec![root.join("data")];
    while let Some(at) = left.pop() {
        for one in sorted(&at) {
            if one.is_dir() {
                left.push(one);
                continue;
            }
            let name = one.strip_prefix(root).unwrap().to_str().unwrap().to_owned();
            let mode = fs::metadata(&one).unwrap().permissions().mode() & 0o755;
            let said = bytes(&fs::read(&one).unwrap());
            held.insert(name, (mode, said.replace(root.to_str().unwrap(), "$ROOT")));
        }
    }
    held
}

/// What each run of the same writes otherwise, and what is written in its place.
static RANDOM: LazyLock<[(Regex, &str); 3]> = LazyLock::new(|| {
    let lock = r#""held": \{"ino": \d+(, "handle": "\d+:[0-9a-f]+")?\}"#;
    [
        (r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", "<moment>"),
        (r#""pid": \d+"#, "<pid>"),
        (lock, "<lock>"),
    ]
    .map(|(pattern, by)| (Regex::new(pattern).unwrap(), by))
});

/// Everything written with what is random or the moment's own said by what it is of, and in the
/// order it came: so that the same runs are the same text.
struct Normal {
    /// Each name an epic or a chat was given, and what it was asked for as.
    names: BTreeMap<String, String>,
    calls: Vec<String>,
}

impl Normal {
    fn text(&self, said: &str) -> String {
        let mut said = said.to_owned();
        for (name, asked) in &self.names {
            said = said.replace(name, asked);
        }
        for (at, call) in self.calls.iter().enumerate() {
            said = said.replace(call, &format!("epic.<{at}>.jsonl"));
        }
        for (pattern, by) in RANDOM.iter() {
            said = pattern.replace_all(&said, *by).into_owned();
        }
        said
    }

    fn files(
        &mut self,
        files: &BTreeMap<String, (u32, String)>,
        root: &str,
    ) -> BTreeMap<String, (u32, String)> {
        // Each call's record in the order they were called in, from the run's own down.
        let call = Regex::new(r"epic\.[^/ ]*?_[0-9a-f]{6}\.jsonl").unwrap();
        let mut left: Vec<&String> = files.keys().collect();
        left.retain(|one| one.ends_with("/epic.jsonl"));
        left.sort_by_key(|one| {
            let name = one.rsplit('/').nth(1).unwrap();
            self.names.get(name)
        });
        left.reverse();
        while let Some(at) = left.pop() {
            for one in call.find_iter(&files[at].1) {
                if !self.calls.iter().any(|call| call == one.as_str()) {
                    self.calls.push(one.as_str().to_owned());
                    let beside = Path::new(at).with_file_name(one.as_str());
                    let named = |one: &&String| Path::new(one) == beside;
                    left.extend(files.keys().find(named));
                }
            }
        }
        let all = files.iter().map(|(name, (mode, said))| {
            let name = self.text(&name.replace(&flat(root), "-ROOT"));
            (name, (*mode, self.text(said)))
        });
        all.collect()
    }
}

/// Does what the Python daemon was asked, and holds what came of each and every file it left to
/// what that one's did. Answers how many files there are.
fn written_alike(root: &Path, theirs: &Value, their_root: &str) -> usize {
    let mut doing = Doing::new(root);
    let asked = theirs["asked"].as_array().unwrap();
    let came: Vec<Value> = asked.iter().map(|one| doing.does(one)).collect();
    let names = |all: BTreeMap<String, String>| all.into_iter().map(|(asked, name)| (name, asked));
    let ours = doing.at.iter().map(|(asked, at)| (asked.clone(), name(at)));
    let mut ours = Normal {
        names: names(ours.collect()).collect(),
        calls: Vec::new(),
    };
    let mut other = Normal {
        names: names(serde_json::from_value(theirs["names"].clone()).unwrap()).collect(),
        calls: Vec::new(),
    };
    let our_files = ours.files(&tree(root), root.to_str().unwrap());
    let their_files = serde_json::from_value(theirs["tree"].clone()).unwrap();
    let their_files = other.files(&their_files, their_root);
    for ((asked, our), their) in asked
        .iter()
        .zip(&came)
        .zip(theirs["came"].as_array().unwrap())
    {
        let our = our.to_string().replace(root.to_str().unwrap(), "$ROOT");
        let our = ours.text(&our.replace(&flat(root.to_str().unwrap()), "-ROOT"));
        let their = other.text(&their.to_string().replace(&flat(their_root), "-ROOT"));
        assert_eq!(our, their, "of {asked}");
    }
    for (name, their) in &their_files {
        assert_eq!(our_files.get(name), Some(their), "{name}");
    }
    assert_eq!(our_files.len(), their_files.len());
    our_files.len()
}

/// INV-DAEMON-002: what the Python daemon wrote of random runs, this one writes byte for byte.
#[test]
fn records_are_written_as_the_python_daemon_wrote_them() {
    let golden: Value = serde_json::from_str(WROTE).unwrap();
    let (_made, root) = root();
    let their_root = golden["root"].as_str().unwrap();
    assert!(written_alike(&root, &golden, their_root) > 200);
}

/// The same of runs made anew at each run; and each daemon reads the other's records as that one
/// reads them itself.
#[test]
fn records_are_written_as_the_python_daemon_writes_them() {
    let Some(python) = oracle() else {
        eprintln!("not asked: there is no checkout of the Python daemon here");
        return;
    };
    let ((_mine, own), (_theirs, other)) = (root(), root());
    let seed = (rand::random::<u32>() >> 8).to_string();
    eprintln!("seed {seed}");
    let said = asks(&python, &other, &["wrote", &seed, "60"]);
    alike(&other, &said["readings"]);
    fs::create_dir_all(own.join("config/hmz")).unwrap();
    let settings = "config/hmz/settings.toml";
    fs::copy(other.join(settings), own.join(settings)).unwrap();
    written_alike(&own, &said, other.to_str().unwrap());
    let said = asks(&python, &own, &["read"]);
    alike(&own, &said["readings"]);
}
