//! Several clients on one slot at once, each doing something else of what a client may, and what
//! has to have become of all they did.

pub mod books;
pub mod chat;
pub mod dice;
pub mod epic;
pub mod hand;
pub mod resume;
mod told;
mod view;
mod wire;

use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use crate::common::{DaemonGuard, IsolatedEnv, RpcClient, double};
use dice::Dice;
use hand::{Hand, PATIENCE};

/// A home of its own, whose harness and flow do as each sequence has them do.
pub struct Lane {
    pub daemon: Option<DaemonGuard>,
    pub env: IsolatedEnv,
    /// How many sequences there were.
    count: u64,
}

fn copies(from: &Path, to: &Path) {
    std::fs::create_dir_all(to).unwrap();
    for one in std::fs::read_dir(from).unwrap().map(Result::unwrap) {
        if one.path().is_file() {
            std::fs::copy(one.path(), to.join(one.file_name())).unwrap();
        }
    }
}

impl Lane {
    pub fn new() -> Self {
        let env = IsolatedEnv::new();
        let settings = "prices = \"\"\nreleases = \"\"\n[chat]\ntitles = false\n";
        std::fs::write(env.settings_toml(), settings).unwrap();
        let harness = env.data.join("hmz/harnessdrivers/hands");
        // The double it is over, and what that one goes by, but for the manifest.
        copies(&double("harness"), &harness);
        let base = harness.join("base.py");
        std::fs::rename(harness.join("harness_driver.py"), base).unwrap();
        copies(&double("hands"), &harness);
        copies(&double("hands").join("flow"), &env.workspace.join("hands"));
        let daemon = Some(env.spawn_foreground());
        Self {
            daemon,
            env,
            count: 0,
        }
    }

    /// Has the daemon go as one that is killed does, and another come so long after, which the hosts
    /// go on under.
    fn restarts(&mut self, after: Duration) {
        self.daemon.take();
        std::thread::sleep(after);
        self.daemon = Some(self.env.spawn_foreground());
    }

    fn harness(&self) -> PathBuf {
        self.env.data.join("hmz/harnessdrivers/hands")
    }

    fn flow(&self) -> PathBuf {
        self.env.workspace.join("hands")
    }

    /// Has nothing that goes on end by itself, or lets it.
    fn stills(&self, still: bool) {
        for at in [self.harness(), self.flow()].map(|one| one.join("still")) {
            match still {
                true => std::fs::write(at, "").unwrap(),
                false => std::fs::remove_file(at).unwrap(),
            }
        }
    }

    /// Holds an epic to have ended, as its own record says, which it is found by as it was started.
    /// One whose runner died is said there to have failed, of nothing.
    fn is_over(&self, attempt: &Value) {
        let mut client = RpcClient::connect(&self.env.sock());
        client.hello();
        let of = json!({"workspace": self.env.workspace, "attempt": attempt});
        let found = client.does("runs.attempt", of);
        assert_eq!(found["state"], "present", "{found}");
        let until = Instant::now() + PATIENCE;
        loop {
            let epic = client.does("runs.get", json!({"name": found["epic"]}));
            let how = epic["how"].as_str().unwrap();
            if ["done", "stopped"].contains(&how) || how == "failed" && epic["error"] != "" {
                return;
            }
            // Its lock may be held a moment after its end is written.
            assert_eq!(how, "running", "{epic}");
            assert!(Instant::now() < until, "it goes on, on no host: {epic}");
            std::thread::sleep(Duration::from_millis(20));
        }
    }

    fn slot(&self, slot: &str) -> Value {
        json!({"workspace": self.env.workspace, "slot": slot})
    }

    fn hand(&self, name: String, dice: Dice, slot: &str) -> Hand {
        Hand::new(name, dice, self.env.sock(), self.slot(slot))
    }

    /// Waits until each of the hands is told what one who comes now is: how all stands. That one is
    /// told so before all that was ever said, which may take it longer than anybody waits here, and
    /// things go on meanwhile: that they differ once says nothing, so the wait begins there.
    fn agrees(&self, hands: &mut [Hand], slot: &str) {
        let mut until = None;
        loop {
            for one in hands.iter_mut() {
                one.hears(Duration::ZERO);
                if one.is_gone() {
                    one.returns();
                }
            }
            let fresh = self.hand("fresh".into(), Dice::new(0), slot);
            let stands = &fresh.view().snapshots;
            let clients = stands["clients"]["clients"].as_array().unwrap();
            let is_there = |of: &Value| clients.iter().any(|one| one["client"] == *of);
            let claims = &stands["claims"]["claims"];
            let mut owners = claims.as_object().unwrap().values();
            assert!(owners.all(is_there), "{claims} of {clients:?}");
            let mut differs = Vec::new();
            for one in hands.iter_mut() {
                if one.is_gone() {
                    one.returns();
                }
                one.hears(Duration::from_millis(15));
                for (kind, said) in stands {
                    if one.view().snapshots.get(kind) != Some(said) {
                        let has = &one.view().snapshots[kind];
                        differs.push(format!("{}: {has}\nfresh: {said}", one.name));
                    }
                }
            }
            if differs.is_empty() {
                return;
            }
            let differs = differs.join("\n");
            let now = Instant::now();
            assert!(
                until.is_none_or(|until| now < until),
                "they were told otherwise:\n{differs}"
            );
            until.get_or_insert(now + PATIENCE);
        }
    }
}

impl Drop for Lane {
    fn drop(&mut self) {
        if let Some(mut daemon) = self.daemon.take() {
            // Its runners end with their hosts, which none would tell them to once it is gone.
            if !std::thread::panicking() {
                let mut client = RpcClient::connect(&self.env.sock());
                client.hello();
                let hosts = client.does("hosts.list", json!({}));
                for one in hosts["held"].as_array().unwrap() {
                    let of = json!({"workspace": one["workspace"], "slot": one["slot"]});
                    client.call("hosts.stop", of);
                }
            }
            daemon.kill();
        }
    }
}
