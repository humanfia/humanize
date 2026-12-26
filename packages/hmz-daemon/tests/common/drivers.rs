//! Harness drivers of a test's own, each what the files beside it say: `doubles/told`.

use std::path::PathBuf;

use serde_json::{Value, json};

use super::{DaemonGuard, IsolatedEnv, double};

/// A daemon whose only harness drivers are those installed: none of Humanize's own is found.
pub fn daemon(env: &IsolatedEnv) -> DaemonGuard {
    let mut command = env.cmd();
    command.env("HMZ_PYTHON", "/nonexistent/python3");
    env.spawns(command)
}

/// Writes the settings, after what keeps the daemon from asking anybody anything as it starts.
pub fn settings(env: &IsolatedEnv, more: &str) {
    let at = env.settings_toml();
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, format!("scan_harnesses = false\n{more}")).unwrap();
}

/// A driver installed in a home, read when a daemon there next looks.
pub struct Driver(pub PathBuf);

impl Driver {
    /// One that answers to `aliases` too, whose `driver.info` says `also` beside what every
    /// other's does.
    pub fn install(env: &IsolatedEnv, id: &str, order: i64, aliases: &[&str], also: Value) -> Self {
        let at = env.data.join("hmz/harnessdrivers").join(id);
        std::fs::create_dir_all(&at).unwrap();
        let source = double("told").join("harness_driver.py");
        std::fs::copy(source, at.join("harness_driver.py")).unwrap();
        let manifest = format!(
            "format = \"1\"\ntype = \"harness-driver\"\nid = \"{id}\"\nname = \"{id}\"\n\n[exec]\n\
             command = [\"python3\", \"harness_driver.py\"]\n\n[driver]\norder = {order}\n\
             aliases = {aliases:?}\n"
        );
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        let names = [&[id], aliases].concat();
        let mut info = json!({
            "profile": {
                "name": id, "aliases": names, "home_var": "", "home_dir": format!(".{id}"),
                "logs": [], "efforts": ["high", "low"],
            },
            "models": {"advisory": []},
            "accounts": {"ways": "any", "local": "", "unaccounted": ""},
            "mirror": null, "adoption": null, "tally": null,
            "install": {"requirement": "", "programless": true},
            "traces": false, "skills": false,
        });
        merged(&mut info, also);
        let driver = Self(at);
        driver.says("info.json", &info);
        driver
    }

    /// Writes one of the files it answers by.
    pub fn says(&self, name: &str, said: &Value) {
        std::fs::write(self.0.join(name), said.to_string()).unwrap();
    }

    /// The params of every call of a method it was asked, in order.
    pub fn asked(&self, method: &str) -> Vec<Value> {
        let heard = std::fs::read_to_string(self.0.join("heard.jsonl")).unwrap_or_default();
        let heard = heard
            .lines()
            .map(|one| serde_json::from_str::<Value>(one).unwrap());
        let asked = heard.filter(|one| one["method"] == method);
        asked.map(|one| one["params"].clone()).collect()
    }
}

fn merged(onto: &mut Value, more: Value) {
    match (onto, more) {
        (Value::Object(onto), Value::Object(more)) => {
            for (name, one) in more {
                merged(onto.entry(name).or_insert(Value::Null), one);
            }
        }
        (onto, more) => *onto = more,
    }
}
