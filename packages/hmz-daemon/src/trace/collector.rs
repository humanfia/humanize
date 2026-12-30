//! The sessions of an epic, read out of the logs their CLIs keep.

use std::collections::{HashMap, HashSet};
use std::path::PathBuf;

use crate::wire::harness::{TraceSession, TracesCollectParams};
use serde_json::Value;

use super::drivers::{Logs, home};
use crate::epic::Had;
use crate::seam::Failure;

/// The times a trace is of, both ends included, in epoch seconds. JSON has no infinity.
pub type Window = (f64, f64);

pub const ALWAYS: Window = (f64::MIN, f64::MAX);

/// The sessions gathered of an epic.
pub struct Gathered {
    pub sessions: Vec<TraceSession>,
    /// Whether every harness it opened a session of, and whose driver is here, could be asked for
    /// them.
    pub whole: bool,
}

/// Reads every session an epic opened, with the subagents of each, whose agent is named after
/// whoever opened it.
///
/// Each harness is read in its CLI's own home and in every place of `kept`, which holds a
/// directory per CLI laid out as that home is. A session in both -- one continued as a chat --
/// is one, and the fuller reading of it.
pub async fn gather(
    logs: &dyn Logs,
    ran: &Had,
    kept: &[PathBuf],
    window: Window,
) -> Result<Gathered, Failure> {
    let mut held: Vec<TraceSession> = Vec::new();
    let mut whole = true;
    let mut known: HashMap<String, usize> = HashMap::new();
    for harness in logs.harnesses() {
        let own = ran.sessions.iter().filter(|one| one.backend == harness);
        let mut keys: Vec<String> = own.map(|one| format!("{harness}:{}", one.ident)).collect();
        keys.dedup();
        if keys.is_empty() {
            continue;
        }
        let Some(info) = logs.info(&harness).await else {
            whole = false;
            continue;
        };
        if !info.traces {
            continue;
        }
        let own = home(&info.profile, |name| std::env::var_os(name));
        let kept = kept.iter().map(|one| one.join(&harness));
        for home in std::iter::once(own).chain(kept) {
            // Its own links followed here, since its driver reads below it through none: an
            // agent's fence may write there.
            let Some(home) = home.canonicalize().ok().filter(|one| one.is_dir()) else {
                continue;
            };
            let asked = TracesCollectParams {
                home: home.to_string_lossy().into_owned(),
                workspace: None,
                sessions: Some(keys.clone()),
                window,
            };
            for one in logs.collect(&harness, &asked).await? {
                let at = *known.entry(one.key.clone()).or_insert(held.len());
                if at == held.len() {
                    held.push(one);
                } else if one.actions.len() > held[at].actions.len() {
                    held[at] = one;
                }
            }
        }
    }
    let names: Vec<String> = held
        .iter()
        .map(|one| named(one, &held, &known, ran))
        .collect();
    for (one, name) in held.iter_mut().zip(names) {
        one.agent = Some(name);
    }
    Ok(Gathered {
        sessions: held,
        whole,
    })
}

/// The agent a session ran on. Whatever ran a session ran every subagent under it, whatever
/// those were configured with, so each is named after the root it hangs from.
fn named(
    of: &TraceSession,
    held: &[TraceSession],
    known: &HashMap<String, usize>,
    ran: &Had,
) -> String {
    let (mut root, mut seen) = (of, HashSet::from([of.key.as_str()]));
    while let Some(over) = root.parent.as_ref().and_then(|one| known.get(one)) {
        if !seen.insert(&held[*over].key) {
            break;
        }
        root = &held[*over];
    }
    let opened = ran
        .sessions
        .iter()
        .rev()
        .find(|one| one.ident == root.ident);
    let agent = opened.map_or(&root.backend, |one| &one.agent);
    let said = |name: &str| {
        let said = root.args.as_ref().and_then(|args| args.get(name));
        match said {
            Some(Value::String(said)) => said.clone(),
            None | Some(Value::Null | Value::Bool(false)) => String::new(),
            Some(said) => said.to_string(),
        }
    };
    let parts = [agent.clone(), said("model"), said("effort")];
    let parts: Vec<_> = parts.into_iter().filter(|one| !one.is_empty()).collect();
    parts.join(" · ")
}

#[cfg(test)]
mod tests {
    use std::path::Path;
    use std::sync::Mutex;

    use crate::wire::harness::{DriverInfo, TallyEntry};
    use async_trait::async_trait;
    use serde_json::{Map, json};

    use super::*;
    use crate::epic::Kept;
    use crate::session::lock;

    /// Logs that are files of sessions, by the harness and the home each is under.
    #[derive(Default)]
    struct Shelves {
        held: HashMap<PathBuf, Vec<TraceSession>>,
        blind: Vec<String>,
        asked: Mutex<Vec<(String, TracesCollectParams)>>,
    }

    #[async_trait]
    impl Logs for Shelves {
        fn harnesses(&self) -> Vec<String> {
            ["zed", "ada", "blind", "gone"].map(str::to_owned).into()
        }
        async fn info(&self, harness: &str) -> Option<DriverInfo> {
            let nothing = json!({
                "profile": {"name": harness, "aliases": [harness], "home_var": "", "home_dir": "none",
                    "logs": [], "efforts": []},
                "models": null, "accounts": null, "mirror": null, "adoption": null, "tally": null,
                "install": null, "traces": !self.blind.iter().any(|one| one == harness),
                "skills": false,
            });
            (harness != "gone").then(|| serde_json::from_value(nothing).unwrap())
        }
        async fn collect(
            &self,
            harness: &str,
            asked: &TracesCollectParams,
        ) -> Result<Vec<TraceSession>, Failure> {
            lock(&self.asked).push((harness.to_owned(), asked.clone()));
            let held = self.held.get(Path::new(&asked.home));
            Ok(held.cloned().unwrap_or_default())
        }
        async fn tally(
            &self,
            _harness: &str,
            _rows: Vec<Map<String, Value>>,
        ) -> Result<Vec<TallyEntry>, Failure> {
            unreachable!()
        }
    }

    fn session(key: &str, parent: Option<&str>, args: Value, actions: usize) -> TraceSession {
        let (backend, ident) = key.split_once(':').unwrap();
        let action = json!({"name": "a", "category": "turn", "start": 1.0, "end": 2.0});
        let mut said = json!({
            "key": key, "backend": backend, "ident": ident, "label": "main", "title": key,
            "args": args, "actions": vec![action; actions],
        });
        if let Some(parent) = parent {
            said["parent"] = json!(parent);
        }
        serde_json::from_value(said).unwrap()
    }

    fn opened(agent: &str, backend: &str, ident: &str) -> Kept {
        Kept {
            agent: agent.into(),
            backend: backend.into(),
            ident: ident.into(),
            ..Kept::default()
        }
    }

    #[tokio::test]
    async fn sessions_are_read_in_every_place_and_named_after_who_opened_them() {
        let root = tempfile::tempdir().unwrap();
        let root = root.path().canonicalize().unwrap();
        let places = ["one", "two", "three"].map(|one| root.join(one));
        for (place, cli) in [
            (0, "zed"),
            (0, "ada"),
            (0, "blind"),
            (0, "gone"),
            (1, "zed"),
        ] {
            std::fs::create_dir_all(places[place].join(cli)).unwrap();
        }
        let mut logs = Shelves {
            blind: vec!["blind".into()],
            ..Shelves::default()
        };
        let zed = |args, actions| session("zed:a", None, args, actions);
        logs.held.insert(
            places[0].join("zed"),
            vec![
                zed(json!({"model": "m"}), 1),
                session("zed:sub", Some("zed:a"), json!({"model": "other"}), 1),
                session("zed:ring", Some("zed:gnir"), json!({}), 1),
                session("zed:gnir", Some("zed:ring"), json!({}), 1),
            ],
        );
        let fuller = zed(json!({"model": "m", "effort": "high"}), 2);
        logs.held.insert(places[1].join("zed"), vec![fuller]);
        let mut ran = Had {
            sessions: vec![
                opened("reviewer", "zed", "a"),
                opened("reviewer", "zed", "a"),
                opened("x", "blind", "b"),
                opened("x", "gone", "c"),
            ],
            ..Had::default()
        };
        let window = (1.0, 2.0);
        let held = gather(&logs, &ran, &places, window).await.unwrap();
        assert!(!held.whole, "one there is no harness of is left out");
        let said: Vec<_> = held
            .sessions
            .iter()
            .map(|one| {
                (
                    one.key.as_str(),
                    one.agent.as_deref().unwrap(),
                    one.actions.len(),
                )
            })
            .collect();
        assert_eq!(
            said,
            [
                ("zed:a", "reviewer · m · high", 2),
                ("zed:sub", "reviewer · m · high", 1),
                ("zed:ring", "zed", 1),
                ("zed:gnir", "zed", 1),
            ]
        );
        let asked = std::mem::take(&mut *lock(&logs.asked));
        let homes: Vec<_> = asked.iter().map(|(_, one)| one.home.as_str()).collect();
        let expected = [&places[0], &places[1]].map(|one| one.join("zed"));
        assert_eq!(homes, expected.each_ref().map(|one| one.to_str().unwrap()));
        assert_eq!(asked[0].1.sessions, Some(vec!["zed:a".to_owned()]));
        assert_eq!(asked[0].1.window, window);
        // One that keeps no logs is asked for none, and one no driver reads has none to ask of:
        // neither is left out.
        ran.sessions.pop();
        ran.sessions.push(opened("x", "removed", "d"));
        assert!(gather(&logs, &ran, &places, window).await.unwrap().whole);
    }

    #[test]
    fn a_window_of_every_time_is_said_in_json() {
        let asked = TracesCollectParams {
            home: "/".into(),
            workspace: None,
            sessions: None,
            window: ALWAYS,
        };
        let said = serde_json::to_string(&asked).unwrap();
        let read: TracesCollectParams = serde_json::from_str(&said).unwrap();
        assert_eq!(read.window, ALWAYS);
    }
}
