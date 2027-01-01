//! A home whose harness keeps its conversations, and chats followed over the daemon's socket.
#![allow(dead_code)]

pub mod aichan;

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use crate::common::{DaemonGuard, IsolatedEnv, RpcClient, double};

/// How long anything here is waited for.
const PATIENCE: Duration = Duration::from_secs(20);

/// A home with the harness `talker` installed, and a daemon in it. What it started ends with it.
pub struct Home {
    pub daemon: Option<DaemonGuard>,
    pub env: IsolatedEnv,
}

impl Home {
    /// One that generates no titles, which every prompt heard would else be among.
    pub fn new() -> Self {
        Self::set("[chat]\ntitles = false\n")
    }

    /// One with settings written before its daemon starts.
    pub fn set(settings: &str) -> Self {
        let env = IsolatedEnv::new();
        std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
        std::fs::write(env.settings_toml(), settings).unwrap();
        let package = env.tmp.path().join("talker");
        std::fs::create_dir(&package).unwrap();
        for (from, to) in [
            (double("harness").join("harness_driver.py"), "base.py"),
            (double("harness").join("host.py"), "host.py"),
            (
                double("talker").join("harness_driver.py"),
                "harness_driver.py",
            ),
            (double("talker").join("hmz.toml"), "hmz.toml"),
        ] {
            std::fs::copy(from, package.join(to)).unwrap();
        }
        let daemon = Some(env.spawn_foreground());
        let home = Self { daemon, env };
        home.client()
            .does("harnessdrivers.install", json!({ "source": package }));
        home
    }

    /// Installs a copy of the harness under another id, with its manifest changed so.
    pub fn installs(&self, id: &str, changed: impl Fn(String) -> String) {
        let package = self.env.tmp.path().join(id);
        std::fs::create_dir(&package).unwrap();
        for one in ["base.py", "harness_driver.py", "host.py"] {
            let from = self.env.tmp.path().join("talker").join(one);
            std::fs::copy(from, package.join(one)).unwrap();
        }
        let said = std::fs::read_to_string(double("talker").join("hmz.toml")).unwrap();
        let said = said.replace("\"talker\"", &format!("\"{id}\""));
        let said = said.replace("[\"tlk\"]", "[]");
        std::fs::write(package.join("hmz.toml"), changed(said)).unwrap();
        self.client()
            .does("harnessdrivers.install", json!({ "source": package }));
    }

    /// Has the harness be asked anew of what it is, as one that was changed is.
    pub fn renews(&self) {
        let at = self.env.data.join("hmz/harnessdrivers/talker/hmz.toml");
        let said = std::fs::read_to_string(&at).unwrap();
        std::fs::write(at, said + "\n").unwrap();
    }

    /// Writes a session the harness of an id had of its own: its first line, and its prompts.
    pub fn logs(&self, harness: &str, ident: &str, first: Value, prompts: &[&str]) -> PathBuf {
        let at = self.env.tmp.path().join(format!(".{harness}/logs"));
        std::fs::create_dir_all(&at).unwrap();
        let mut said = json!({"cwd": self.workspace()});
        for (name, one) in first.as_object().unwrap() {
            said[name] = one.clone();
        }
        let prompts = prompts.iter().map(|one| json!({"prompt": one}).to_string());
        let lines = std::iter::once(said.to_string()).chain(prompts);
        let lines: String = lines.map(|one| one + "\n").collect();
        let at = at.join(format!("{ident}.jsonl"));
        std::fs::write(&at, lines).unwrap();
        at
    }

    pub fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    /// Starts the daemon anew with one thread for all it serves, as on a machine with one processor.
    pub fn serves_on_one_thread(&mut self) {
        self.daemon.take();
        let mut command = self.env.cmd();
        command.env("TOKIO_WORKER_THREADS", "1");
        self.daemon = Some(self.env.spawns(command));
    }

    /// Waits until the daemon waits for a file's lock that another holds.
    pub fn awaits_a_lock(&self) {
        if !Path::new("/proc/locks").exists() {
            return std::thread::sleep(Duration::from_millis(300));
        }
        let pid = self.daemon.as_ref().unwrap().0.id().to_string();
        eventually("waiting for a lock", || {
            let locks = std::fs::read_to_string("/proc/locks").unwrap();
            let waits = |one: &str| {
                let words: Vec<_> = one.split_whitespace().collect();
                words.contains(&"->") && words.contains(&"FLOCK") && words.contains(&&*pid)
            };
            locks.lines().any(waits).then_some(())
        });
    }

    /// Whether somebody who comes now is answered. One who is not is still waited for by the end of
    /// what is given back.
    pub fn is_served(&self) -> (bool, std::thread::JoinHandle<()>) {
        let (served, serves) = std::sync::mpsc::channel();
        let sock = self.env.sock();
        let other = std::thread::spawn(move || {
            let said = RpcClient::connect(&sock).hello();
            let _ = served.send(said.get("result").is_some());
        });
        let is_served = serves.recv_timeout(Duration::from_secs(10));
        (is_served == Ok(true), other)
    }

    pub fn workspace(&self) -> String {
        self.env.workspace.to_string_lossy().into_owned()
    }

    /// Everything the harness's processes were told, in order.
    pub fn heard(&self) -> Vec<Value> {
        lines(&self.env.data.join("hmz/harnessdrivers/talker/heard.jsonl"))
    }

    /// What the last call of a method was given.
    pub fn last(&self, method: &str) -> Value {
        let mut heard = self.heard().into_iter();
        let last = heard.rfind(|one| one["method"] == method);
        last.expect(method)["params"].clone()
    }

    /// The prompts of every turn taken, in order.
    pub fn prompts(&self) -> Vec<String> {
        let heard = self.heard().into_iter();
        let turns = heard.filter(|one| one["method"] == "turn.start");
        turns
            .map(|one| one["params"]["prompt"].as_str().unwrap().to_owned())
            .collect()
    }

    /// Has the harness do what a file of a name in its own home has it do, until that is removed.
    pub fn told(&self, name: &str) -> PathBuf {
        let at = self.env.tmp.path().join(".talker").join(name);
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        std::fs::write(&at, "").unwrap();
        at
    }

    pub fn record(&self, chat: &str) -> PathBuf {
        let chats = self.env.data.join("hmz/chats");
        let mut under = std::fs::read_dir(chats).unwrap().flatten();
        let found = under.find_map(|one| Some(one.path().join(chat)).filter(|one| one.is_dir()));
        found.expect("the chat is recorded")
    }

    /// The lines of a chat's record.
    pub fn written(&self, chat: &str) -> Vec<Value> {
        lines(&self.record(chat).join("chat.jsonl"))
    }

    pub fn get(&self, chat: &str) -> Value {
        self.client().does("chat.get", json!({ "chat": chat }))
    }

    /// Waits until a chat's row says a state.
    pub fn stands(&self, chat: &str, state: &str) -> Value {
        eventually(state, || {
            Some(self.get(chat)).filter(|one| one["state"] == state)
        })
    }

    /// A chat had from its first message to its end, by its name.
    pub fn had(&self, said: &[&str]) -> String {
        let mut chat = Chat::start(self, said[0]);
        chat.between();
        for one in &said[1..] {
            chat.say(one);
            chat.between();
        }
        chat.ends();
        chat.chat
    }
}

impl Drop for Home {
    fn drop(&mut self) {
        // Runners outlive their daemon: these are ended with the test.
        let hosts = self.env.runtime().join("hmz/hosts");
        for one in std::fs::read_dir(hosts).into_iter().flatten().flatten() {
            if one.path().extension().is_none_or(|kind| kind != "json") {
                continue;
            }
            let said = std::fs::read_to_string(one.path()).unwrap_or_default();
            let said: Value = serde_json::from_str(&said).unwrap_or_default();
            if let Some(pid) = said["pid"].as_i64().filter(|pid| *pid > 1) {
                let pid = nix::unistd::Pid::from_raw(pid as i32);
                let _ = nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL);
            }
        }
        self.daemon.take();
    }
}

/// Every line written to a file so far, but for one still being written.
pub fn lines(at: &Path) -> Vec<Value> {
    let said = std::fs::read_to_string(at).unwrap();
    let whole = said.rfind('\n').map_or("", |end| &said[..end]);
    whole
        .lines()
        .map(|one| serde_json::from_str(one).unwrap())
        .collect()
}

/// Waits until something is so, looking again and again.
pub fn eventually<T>(what: &str, looks: impl Fn() -> Option<T>) -> T {
    let until = Instant::now() + PATIENCE;
    while Instant::now() < until {
        if let Some(so) = looks() {
            return so;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    panic!("not {what} in time");
}

/// What a call was refused with: its code, and what it says.
pub fn refused(said: &Value) -> (i64, String) {
    let error = &said["error"];
    let code = error["code"].as_i64();
    let code = code.unwrap_or_else(|| panic!("not refused: {said}"));
    (code, error["message"].as_str().unwrap().to_owned())
}

/// A chat started, and followed from its beginning.
pub struct Chat {
    pub client: RpcClient,
    pub workspace: String,
    pub slot: String,
    pub chat: String,
    pub sub: String,
    /// Every message of the subscription so far.
    pub seen: Vec<Value>,
}

impl Chat {
    pub fn start(home: &Home, task: &str) -> Self {
        Self::with(home, json!({"agent": "talker/m:high", "task": task}))
    }

    /// Starts one that is held to nothing, whose commands run wherever this home is: no fence can be
    /// had that writes the directory for temporary files while Humanize's own are in it.
    pub fn free(home: &Home, task: &str) -> Self {
        let free = "danger-full-access";
        Self::with(
            home,
            json!({"agent": "talker/m:high", "task": task, "permission": free}),
        )
    }

    /// Carries a chat on.
    pub fn resume(home: &Home, chat: &str, task: &str) -> Self {
        Self::with(home, json!({"resume": chat, "task": task}))
    }

    /// Starts one as `chat.start` is given it, in the home's workspace.
    pub fn with(home: &Home, mut given: Value) -> Self {
        let mut client = home.client();
        let workspace = home.workspace();
        given["workspace"] = json!(workspace);
        let started = client.does("chat.start", given);
        let mut chat = Self {
            client,
            workspace,
            slot: started["slot"].as_str().unwrap().to_owned(),
            chat: started["chat"].as_str().unwrap().to_owned(),
            sub: String::new(),
            seen: Vec::new(),
        };
        assert!(!chat.chat.is_empty(), "{started}");
        chat.attach();
        chat
    }

    /// Follows one already going, by its slot.
    pub fn follows(home: &Home, workspace: &str, slot: &str) -> Self {
        let mut chat = Self {
            client: home.client(),
            workspace: workspace.to_owned(),
            slot: slot.to_owned(),
            chat: String::new(),
            sub: String::new(),
            seen: Vec::new(),
        };
        chat.attach();
        chat
    }

    fn attach(&mut self) {
        let given = self.slot();
        let attached = self.client.does("epic.attach", given);
        self.sub = attached["sub"].as_str().unwrap().to_owned();
    }

    /// Waits for a message, reading past every other.
    pub fn until(&mut self, what: &str, is: impl Fn(&Value) -> bool) -> Value {
        let until = Instant::now() + PATIENCE;
        while Instant::now() < until {
            let Some(said) = self.client.next() else {
                continue;
            };
            assert_eq!(said["method"], json!("epic.event"), "{said}");
            if said["params"]["sub"] != json!(self.sub) {
                continue;
            }
            let said = said["params"]["message"].clone();
            self.seen.push(said.clone());
            if is(&said) {
                return said;
            }
        }
        let seen: Vec<String> = self.seen.iter().map(Value::to_string).collect();
        panic!("no {what} came:\n{}", seen.join("\n"));
    }

    /// Waits for something the assistant said of a kind.
    pub fn hears(&mut self, kind: &str) -> Value {
        self.until(kind, |one| one["type"] == "event" && one["kind"] == kind)
    }

    /// Waits until the chat listens, and answers what was shown ahead of it.
    pub fn between(&mut self) -> String {
        let asked = self.until("wait for the next line", |one| {
            one["type"] == "asked" && one["mode"] == "listen"
        });
        asked["text"].as_str().unwrap().to_owned()
    }

    /// Says a line, and answers what the chat then shows as it listens again.
    pub fn answered(&mut self, text: &str) -> String {
        self.say(text);
        self.between()
    }

    pub fn slot(&self) -> Value {
        json!({"workspace": self.workspace, "slot": self.slot})
    }

    /// Calls a method of the chat's slot, with what more it takes.
    pub fn calls(&mut self, method: &str, more: Value) -> Value {
        let mut given = self.slot();
        for (name, one) in more.as_object().unwrap() {
            given[name] = one.clone();
        }
        self.client.call(method, given)
    }

    pub fn say(&mut self, text: &str) {
        let said = self.calls("chat.say", json!({ "text": text }));
        assert!(said.get("result").is_some(), "{said}");
    }

    /// Lets go of the host, which goes once nobody is there and nothing is going.
    pub fn leaves(&mut self, home: &Home) {
        self.client = home.client();
        eventually("gone", || {
            let said = home.client().does("hosts.list", json!({}));
            said["held"].as_array().unwrap().is_empty().then_some(())
        });
    }

    /// Ends it as an empty line does, and answers its end.
    pub fn ends(&mut self) -> Value {
        self.say("");
        self.until("end", |one| one["type"] == "ended")
    }
}
