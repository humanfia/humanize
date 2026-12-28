//! The list of the epics recorded, and which of them the hosts are going with.

use std::collections::{HashMap, HashSet};
use std::io;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::Recorded;
use crate::aichan::reach::Reach;
use crate::api::workspace::resolved;
use crate::api::{Ask, DaemonApp};
use crate::epic::{Had, Liveness, ending, found, liveness, still_held, text};
use crate::places::Places;
use crate::store::epics::{RanIn, labelled};

/// How much of a task is said in the list: its first line, and as much of it.
const TOLD: usize = 240;

/// What a host is going with, as it says of itself.
pub struct Going {
    chat: bool,
    flow: String,
    epic: String,
    task: String,
    workspace: String,
    slot: String,
    /// The questions it waits on, each `<run>:<question>`.
    asking: Vec<String>,
}

impl Going {
    fn hers(&self) -> bool {
        self.slot.starts_with("ai:")
    }
}

/// What each host of this machine is going with, asked now.
pub async fn running(app: &DaemonApp) -> Vec<Going> {
    let hosted = app.hosts.listed();
    let asked = hosted
        .iter()
        .map(|one| async move { (one, one.status().await) });
    let said = futures_util::future::join_all(asked).await;
    let going = said
        .into_iter()
        .filter(|(_, status)| matches!(status["state"].as_str(), Some("running" | "stopping")));
    going
        .map(|(hosted, status)| {
            let of = |name: &str| text(status.get(name));
            let run = &status["run"];
            let pending = status["pending"].as_array().into_iter().flatten();
            let asking = pending.map(|one| {
                let of = one
                    .get("run")
                    .filter(|run| run.as_u64() != Some(0) && !run.is_null());
                format!("{}:{}", of.unwrap_or(run), text(one.get("question")))
            });
            Going {
                chat: status["epic_kind"] == "chat",
                flow: of("flow"),
                epic: of("epic"),
                task: of("task"),
                workspace: hosted.workspace.clone(),
                slot: hosted.slot.clone(),
                asking: asking.collect(),
            }
        })
        .collect()
}

/// What Ai-chan's conversation may be told of an epic, where the call is one of hers.
pub struct Told<'a>(Option<&'a Reach>, HashSet<String>);

impl<'a> Told<'a> {
    pub fn of(ask: &'a Ask) -> Self {
        Self(ask.session.reach.as_ref(), hers(&ask.app.places))
    }

    /// Whether every epic may be.
    pub fn all(&self) -> bool {
        self.0.is_none()
    }

    pub fn told(&self, name: &str, workspace: &str) -> bool {
        let Some(reach) = self.0 else { return true };
        !name.is_empty()
            && !self.1.contains(name)
            && match &*reach.scope {
                "daemon" => true,
                "workspace" => reach.workspace == workspace,
                _ => reach.epic == name,
            }
    }
}

/// The epic or chat of every conversation with Ai-chan, kept or forgotten.
fn hers(places: &Places) -> HashSet<String> {
    let mut held = HashSet::new();
    for machine in std::fs::read_dir(places.ai_dir())
        .into_iter()
        .flatten()
        .flatten()
    {
        let listed = |name: &str| -> Vec<Value> {
            let said = std::fs::read_to_string(machine.path().join(name)).unwrap_or_default();
            serde_yaml_ng::from_str(&said).unwrap_or_default()
        };
        let kept = listed("conversations.yaml");
        held.extend(kept.iter().map(|one| text(one.get("record"))));
        held.extend(listed("forgotten.yaml").iter().map(|one| text(Some(one))));
    }
    held.remove("");
    held
}

/// Which epics the hosts are going with: one that says which, that; and one that has named none
/// yet, the newest of its flow and task in its workspace that has not ended and may be going.
pub fn held_by<'a>(
    runs: &[Arc<Had>],
    going: impl IntoIterator<Item = &'a Going>,
    live: &HashMap<PathBuf, Liveness>,
) -> HashMap<PathBuf, &'a Going> {
    let mut held: HashMap<PathBuf, &Going> = HashMap::new();
    let mut ran_in = RanIn::default();
    for one in going.into_iter().filter(|one| !one.chat) {
        let is = |ran: &&Arc<Had>| {
            if !ran.ended.is_empty() || held.contains_key(&ran.at) {
                return false;
            }
            let named = if one.epic.is_empty() {
                ran.flow == one.flow
                    && (one.task.is_empty() || ran.task == one.task)
                    && live.get(&ran.at) != Some(&Liveness::Stopped)
            } else {
                ran.name() == one.epic
            };
            named && ran_in.of(ran) == one.workspace
        };
        if let Some(ran) = runs.iter().find(is) {
            held.insert(ran.at.clone(), one);
        }
    }
    held
}

/// Whether an epic goes. One whose end is written is asked of its lock alone, which its
/// process may hold still: all else its record could say of that is known.
fn lives(ran: &Had) -> Liveness {
    if ran.ended.is_empty() {
        liveness(&ran.at)
    } else if still_held(&ran.at) {
        Liveness::Running
    } else {
        Liveness::Stopped
    }
}

/// What a list of the epics is searched for, "" for anything.
pub struct Found<'a> {
    pub how: &'a str,
    pub flow: &'a str,
    pub text: &'a str,
}

/// One page of the epics there are, newest first, as `runs.list` answers it. An error where
/// those of the workspace cannot be listed.
pub fn listed(
    ask: &Ask,
    going: &[Going],
    workspace: Option<&str>,
    wanted: &Found<'_>,
    (offset, limit): (usize, usize),
) -> io::Result<Value> {
    let (mut every, mut unreadable) = ask.app.part::<Recorded>().epics.inventory(workspace)?;
    let mut ran_in = RanIn::default();
    let told = Told::of(ask);
    if !told.all() {
        // Of no workspace that can be read off them.
        unreadable.clear();
        every.retain(|ran| told.told(&ran.name(), ran_in.of(ran)));
    }
    let mut hers = told.1;
    hers.extend(
        going
            .iter()
            .filter(|one| one.hers())
            .map(|one| one.epic.clone()),
    );
    every.retain(|ran| !ran.ai && !hers.contains(&ran.name()));
    unreadable.retain(|name| !hers.contains(name));
    let live = every
        .iter()
        .map(|ran| (ran.at.clone(), lives(ran)))
        .collect();
    let held = held_by(&every, going.iter().filter(|one| !one.hers()), &live);
    let mut counts: Map<String, Value> = Map::new();
    let mut shown = Vec::new();
    for ran in &every {
        let one = held.get(&ran.at).copied();
        let how = ending(ran, one.is_some() || live[&ran.at] != Liveness::Stopped);
        let count = counts.get(how).and_then(Value::as_u64).unwrap_or(0) + 1;
        counts.insert(how.to_owned(), json!(count));
        if found(ran, how, wanted.how, wanted.flow, wanted.text) {
            shown.push((ran, how, one));
        }
    }
    let page = shown.iter().skip(offset).take(limit);
    let page = page.map(|(ran, how, one)| row(&ask.app.places, ran, ran_in.of(ran), how, *one));
    let mut flows: Vec<&str> = every.iter().map(|ran| &*ran.flow).collect();
    flows.sort_unstable();
    flows.dedup();
    Ok(json!({
        "runs": page.collect::<Vec<_>>(), "total": shown.len(), "offset": offset, "limit": limit,
        "counts": counts, "flows": flows, "unreadable": unreadable,
    }))
}

/// One epic as a row of the list, `held` by the host going with it.
pub fn row(
    places: &Places,
    ran: &Had,
    workspace: &str,
    how: &str,
    held: Option<&Going>,
) -> Map<String, Value> {
    let agents = ran.agents.iter().map(|one| {
        let name = if one.name.is_empty() {
            &one.role
        } else {
            &one.name
        };
        json!({"name": name, "role": one.role, "runs": one.spec()})
    });
    let said = json!({
        "name": ran.name(), "workspace": workspace, "folderless": folderless(places, workspace),
        "kind": "flow", "flow": ran.flow, "task": first(&ran.task),
        "began": ran.began, "ended": ran.ended, "how": how, "error": ran.error,
        "agents": agents.collect::<Vec<_>>(), "sessions": ran.sessions.len(),
        "resumable": ran.resumable, "spent": ran.spent.as_ref().map(labelled),
        "held": held.is_some(), "slot": held.map_or("", |one| &one.slot),
        "asking": held.map_or(&[][..], |one| &one.asking),
        "backup": ran.backup, "backed": ran.backed,
    });
    let Value::Object(said) = said else {
        unreachable!("an object");
    };
    said
}

/// The first line of a task, cut where it is long.
fn first(task: &str) -> String {
    // What ends it is kept: this is no title.
    let blank = |one: char| one.is_whitespace() || ('\u{1c}'..='\u{1f}').contains(&one);
    let ends = |one: char| matches!(one, '\n'..='\r' | '\u{1c}'..='\u{1e}' | '\u{85}' | '\u{2028}' | '\u{2029}');
    let line = task.trim_matches(blank).split(ends).next().unwrap_or("");
    match line.char_indices().nth(TOLD) {
        Some((cut, _)) => format!("{}…", &line[..cut]),
        None => line.to_owned(),
    }
}

/// Whether a workspace is one made for a run of no folder, of this release or an earlier one.
fn folderless(places: &Places, workspace: &str) -> bool {
    let at = Path::new(workspace);
    let (Some(parent), Some(name)) = (at.parent(), at.file_name()) else {
        return false;
    };
    let state = PathBuf::from(resolved(&places.state)).join("nofolder");
    let temporary = PathBuf::from(resolved(&std::env::temp_dir()));
    let user = nix::unistd::getuid();
    let earlier = temporary.join(format!("humanize-{user}")).join("nofolder");
    let random = name.to_str().and_then(|name| name.strip_prefix("hmz-"));
    let random = random.is_some_and(|rest| {
        let digits = rest.bytes().all(|one| one.is_ascii_digit());
        let own = |one| matches!(one, b'a'..=b'z' | b'0'..=b'9' | b'_');
        rest.len() == 8 && !digits && rest.bytes().all(own)
    });
    parent == earlier || parent == state && !state.is_symlink() || parent == temporary && random
}

#[cfg(test)]
mod tests {
    use super::*;

    /// An epic is held by a host of flows, as it names it or by its flow and task: never by the
    /// host of a chat, whatever that says.
    #[test]
    fn a_host_of_a_chat_holds_no_epic() {
        let run = |name: &str, flow: &str| {
            Arc::new(Had {
                at: Path::new("/epics").join(name),
                flow: flow.into(),
                task: "do".into(),
                workspace: "/w".into(),
                ..Had::default()
            })
        };
        let runs = [run("2", ""), run("1", "f")];
        for (epic, flow, held) in [("1", "f", "1"), ("", "f", "1"), ("", "", "2")] {
            let going = |chat: bool| Going {
                chat,
                flow: flow.into(),
                epic: epic.into(),
                task: "do".into(),
                workspace: "/w".into(),
                slot: String::new(),
                asking: Vec::new(),
            };
            let holds = |one: &Going| -> Vec<PathBuf> {
                let held = held_by(&runs, [one], &HashMap::new());
                held.into_keys().collect()
            };
            assert!(holds(&going(true)).is_empty(), "{epic} {flow}");
            assert_eq!(holds(&going(false)), [Path::new("/epics").join(held)]);
        }
    }

    #[test]
    fn a_task_is_said_by_its_first_line() {
        assert_eq!(first(" \n\u{1f}do\u{2028}this"), "do");
        assert_eq!(first(&"é".repeat(240)), "é".repeat(240));
        assert_eq!(first(&"é".repeat(241)), "é".repeat(240) + "…");
        assert_eq!(first(""), "");
    }

    #[test]
    fn what_is_searched_for_has_no_case() {
        let holds = |task: &str, text: &str| {
            let ran = Had {
                task: task.to_owned(),
                ..Had::default()
            };
            found(&ran, "done", "", "", text)
        };
        assert!(holds("STRASSE ΟΔΟΣ", "straße"));
        assert!(holds("οδος", "ΟΣ"));
        assert!(!holds("οδος", "x"));
    }

    #[test]
    fn a_folderless_workspace_is_told_by_where_it_is() {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        std::fs::create_dir_all(&places.state).unwrap();
        let state = resolved(&places.state);
        let temporary = resolved(&std::env::temp_dir());
        let is = |at: String| folderless(&places, &at);
        assert!(is(format!("{state}/nofolder/tmp1")));
        assert!(!is(format!("{state}/nofolder/tmp1/deeper")));
        assert!(is(format!("{temporary}/hmz-abcd_123")));
        assert!(!is(format!("{temporary}/hmz-20260101")));
        assert!(!is(format!("{temporary}/hmz-ABCD1234")));
        assert!(!is(String::new()));
    }
}
