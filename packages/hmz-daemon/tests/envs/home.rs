//! A home with a driver in it whose machines are directories of this machine.

use std::path::PathBuf;
use std::sync::Arc;
use std::time::{Duration, Instant};

use hmz_daemon::envs::Environments;
use hmz_daemon::places::Places;
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::env::{EnvDriver, Pty};
use hmz_daemon::seam::reach::{Controller, Envs, Need};
use hmz_daemon::wire::env::Owner;
use serde_json::Value;
use tempfile::TempDir;

/// A process that is of no driver's concern.
pub const OWNER: u64 = 4242;

/// A home with the double installed in it, the machines saved there, and a workspace.
pub struct Home {
    held: TempDir,
    pub places: Places,
    pub envs: Environments,
}

impl Home {
    /// `machines` is a TOML of what `machines.double` holds.
    pub fn new(machines: &str) -> Self {
        Self::with(machines, None)
    }

    /// One whose machines are reached through a controller.
    pub fn with(machines: &str, controller: Option<Arc<dyn Controller>>) -> Self {
        let held = TempDir::new().unwrap();
        let at = |name: &str| held.path().join(name).join("hmz");
        let places = Places {
            config: at("config"),
            data: at("data"),
            state: at("state"),
            cache: at("cache"),
            machine: at("run"),
        };
        let owner = Owner {
            pid: OWNER,
            started: "2026-01-01T00:00:00Z".to_owned(),
            run: None,
        };
        let envs = Environments::new(places.clone(), owner, controller);
        let home = Self { held, places, envs };
        std::fs::create_dir_all(home.work()).unwrap();
        std::fs::create_dir_all(&home.places.config).unwrap();
        std::fs::write(home.places.settings_toml(), machines).unwrap();
        home.installs("double");
        home
    }

    /// Another copy of the double, answering to `id`.
    pub fn installs(&self, id: &str) -> PathBuf {
        let there = self.driver(id);
        std::fs::create_dir_all(&there).unwrap();
        for one in std::fs::read_dir(crate::common::double("env")).unwrap() {
            let one = one.unwrap();
            std::fs::copy(one.path(), there.join(one.file_name())).unwrap();
        }
        let manifest = there.join("hmz.toml");
        let said = std::fs::read_to_string(&manifest).unwrap();
        std::fs::write(manifest, said.replace("\"double\"", &format!("{id:?}"))).unwrap();
        there
    }

    pub fn driver(&self, id: &str) -> PathBuf {
        self.places.data.join("envdrivers").join(id)
    }

    pub fn work(&self) -> PathBuf {
        self.held.path().canonicalize().unwrap().join("work")
    }

    /// The pid a script wrote to a file, once it has.
    pub async fn pid(&self, name: &str) -> i32 {
        let until = Instant::now() + LONG;
        while Instant::now() < until {
            let said = std::fs::read_to_string(self.work().join(name)).unwrap_or_default();
            if let (true, Ok(pid)) = (said.ends_with('\n'), said.trim().parse()) {
                return pid;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        panic!("no pid is in {name}");
    }

    /// An `-e` of a machine of the double's, in the workspace.
    pub fn spec(&self, machine: &str) -> String {
        let work = self.work();
        let at = if machine.is_empty() { "" } else { "@" };
        format!("double{at}{machine}{}", work.display())
    }

    pub fn heard_by(&self, id: &str) -> Vec<Value> {
        let said = std::fs::read_to_string(self.driver(id).join("heard.jsonl"));
        let said = said.unwrap_or_default();
        said.lines()
            .map(|one| serde_json::from_str(one).unwrap())
            .collect()
    }

    /// The parameters of every call of a method the double heard, in order.
    pub fn heard(&self, method: &str) -> Vec<Value> {
        let heard = self.heard_by("double").into_iter();
        let heard = heard.filter(|one| one["method"] == method);
        heard.map(|one| one["params"].clone()).collect()
    }

    pub fn methods(&self) -> Vec<String> {
        let heard = self.heard_by("double").into_iter();
        let heard = heard.map(|one| one["method"].as_str().unwrap().to_owned());
        heard.collect()
    }

    /// Waits until the double heard a method so often.
    pub async fn hears(&self, method: &str, times: usize) {
        let until = Instant::now() + LONG;
        while Instant::now() < until {
            if self.heard(method).len() >= times {
                return;
            }
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        panic!("{method} was not heard {times} times: {:?}", self.methods());
    }

    /// The environment a role is given, asked for on a machine of the double's.
    pub async fn settles(&self, machine: &str, need: &Need) -> Result<Arc<dyn EnvDriver>, Failure> {
        let moved = |_: String, _: String| ();
        self.envs.open_for(&self.spec(machine), need, &moved).await
    }

    pub async fn refuses(&self, spec: &str) -> Failure {
        let opened = soon(self.envs.open(spec)).await;
        opened.err().expect("it is refused")
    }
}

pub fn need(role: &str) -> Need {
    Need {
        flow: "a-flow".to_owned(),
        role: role.to_owned(),
        ..Need::default()
    }
}

/// Whether a process is gone now, but for whoever is to reap it.
pub fn is_gone(pid: i32) -> bool {
    !crate::common::processes::runs(pid)
}

/// Waits for a process to be gone, which it is of itself no sooner than after a minute.
pub async fn ends(pid: i32) {
    let until = Instant::now() + LONG;
    while Instant::now() < until {
        if is_gone(pid) {
            return;
        }
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
    panic!("{pid} goes on");
}

/// Reads a terminal until it has said something.
pub async fn says(pty: &Arc<dyn Pty>, what: &str) -> String {
    let mut said = String::new();
    while !said.contains(what) {
        let read = tokio::time::timeout(Duration::from_secs(30), pty.read()).await;
        let read = read.unwrap_or_else(|_| panic!("{what:?} is not in {said:?}"));
        assert!(!read.is_empty(), "it ended with {said:?}");
        said.push_str(&String::from_utf8_lossy(&read));
    }
    said
}

/// Reads a terminal to its end.
pub async fn reads(pty: &Arc<dyn Pty>) -> Vec<u8> {
    let mut held = Vec::new();
    loop {
        let read = pty.read().await;
        if read.is_empty() {
            return held;
        }
        held.extend(read);
    }
}

/// What something comes to, which it does within seconds or not at all.
pub async fn soon<T>(does: impl Future<Output = T>) -> T {
    let done = tokio::time::timeout(Duration::from_secs(10), does).await;
    done.expect("it is over within seconds")
}

/// How long a busy machine may take over what is dozens of programs. Less than what a script of a
/// test sleeps for.
pub const LONG: Duration = Duration::from_secs(45);

/// What a whole rewind comes to, beside whatever else is at work on it: each is dozens of programs.
pub async fn rewound<T>(does: impl Future<Output = T>) -> T {
    let done = tokio::time::timeout(LONG, does).await;
    done.expect("the rewind is over")
}

/// Asks for something, and is gone as a process it started has said its pid; answers that. A
/// rewind may have run dozens of programs before that one.
pub async fn gives_up<T>(
    asked: impl Future<Output = T>,
    started: impl Future<Output = i32>,
) -> i32 {
    let given_up = tokio::time::timeout(LONG, async {
        tokio::select! {
            _ = asked => panic!("it was over before it was given up"),
            pid = started => pid,
        }
    });
    given_up.await.expect("it is started")
}
