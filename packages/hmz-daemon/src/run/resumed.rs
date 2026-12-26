//! Which epic a run picks up and what its line spent, against what the Python daemon said of the
//! same directories; and that one epic is picked up once. A path from the workspace is said whole
//! here, which Python said as it was given.

use std::path::{Path, PathBuf};
use std::sync::Barrier;

use hmz_wire::harness::Strictness;
use serde_json::{Value, json};

use super::lines::{TAKEN, line, newest, resumed};
use super::live::{Liveness, liveness};
use super::record::{JOURNAL, RESUME, name};
use super::resuming::{Cap, left, picks};
use super::spent::{certified, outlay};
use super::taking::{Bars, By, taking};
use crate::epic::{HELD, under};
use crate::places::FileLock;
use crate::seam::Failure;
use crate::seam::money::{Budget, Counting, Limit};

const REF: &str = "team/many:F";
const FLOWS: [&str; 2] = [REF, "many"];

fn counted(one: Counting) -> &'static str {
    match one {
        Counting::Exact => "exact",
        Counting::Accounted => "accounted",
        Counting::Unknown => "unknown",
    }
}

fn liveliness(one: Liveness) -> &'static str {
    match one {
        Liveness::Running => "running",
        Liveness::Stopped => "stopped",
        Liveness::Unknown => "unknown",
    }
}

/// The table, with its paths where a test's own are.
fn golden(root: &Path, work: &Path) -> Value {
    let text = |at: &Path| at.to_string_lossy().into_owned();
    let slug = under(Path::new("/"), work);
    let said = include_str!("golden/resumed.json")
        .replace("is kept at .making", "is kept at $W/.making")
        .replace("$S", text(&slug).trim_start_matches('/'))
        .replace("$W", &text(work))
        .replace("$D", &text(&root.join("data")))
        .replace("$H", &text(root));
    serde_json::from_str(&said).unwrap()
}

/// What `epic.start` with `resume` comes to: the epic, and what is left of the cost cap.
fn picked(by: By<'_>, cap: &Cap, ask: &Value) -> Value {
    let said = picks(by, true, Some(ask)).and_then(|found| {
        let found = found.expect("one was asked for");
        let left = left(cap, &found)?;
        Ok(json!([found, left.to_json()["cost"]]))
    });
    match said {
        Ok(said) => json!({"ok": said}),
        Err(why) => json!({"no": {
            "why": why.message, "code": why.code.filter(|one| *one != 409).unwrap_or(0),
            "data": *why.fields,
        }}),
    }
}

/// REQ-DAEMON-029: which epic is picked up, and why one is not, is as it was.
#[test]
fn an_epic_is_picked_up_or_refused_as_it_was() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().canonicalize().unwrap();
    let work = at.join("work");
    std::fs::create_dir(&work).unwrap();
    let epics = at.join("data/epics");
    let kept = under(&epics, &work);
    let here = work.to_string_lossy();
    let by = By {
        epics: &epics,
        workspace: &work,
        flows: FLOWS,
    };
    let mut wrong = Vec::new();
    for (number, case) in golden(&at, &work).as_array().unwrap().iter().enumerate() {
        let _ = std::fs::remove_dir_all(&epics);
        for (file, text) in case["files"].as_object().unwrap() {
            let file = kept.join(file);
            std::fs::create_dir_all(file.parent().unwrap()).unwrap();
            std::fs::write(file, text.as_str().unwrap()).unwrap();
        }
        let locked = case["locked"].as_array().unwrap().iter().map(|one| {
            let at = kept.join(one.as_str().unwrap()).join(HELD);
            FileLock::try_exclusive(&at).unwrap().unwrap()
        });
        let _locked: Vec<FileLock> = locked.collect();
        let most = match &case["cost"] {
            Value::String(_) => Some(f64::INFINITY),
            said => said.as_f64(),
        };
        let cap = Cap {
            budget: Budget {
                cost: most.map(|most| Limit {
                    most,
                    graceful: true,
                }),
                ..Budget::default()
            },
            level: match case["level"].as_str().unwrap() {
                "off" => Strictness::Off,
                "accounted" => Strictness::Accounted,
                _ => Strictness::Exact,
            },
        };
        let mut meets = |what: &str, got: Value, was: &Value| {
            if got != *was {
                wrong.push(format!("{number} {what}\n  was {was}\n  is  {got}"));
            }
        };
        for pick in case["picks"].as_array().unwrap() {
            meets(&pick[0].to_string(), picked(by, &cap, &pick[0]), &pick[1]);
        }
        for (one, was) in case["each"].as_object().unwrap() {
            let epic = kept.join(one);
            let spent = outlay(&epic).map(|one| json!([one.cost, counted(one.counting)]));
            let got = json!({
                "line": line(&epic).iter().map(|one| name(one)).collect::<Vec<_>>(),
                "spent": spent,
                "certified": certified(&epic),
                "live": liveliness(liveness(&epic)),
            });
            meets(one, got, was);
        }
        let all = newest(REF, &kept, &here);
        let all: Vec<String> = all.iter().map(|one| name(one)).collect();
        meets("newest", json!(all), &case["newest"]);
        let next = resumed(REF, &kept, &here).map(|one| name(&one));
        meets("resumed", json!(next), &case["resumed"]);
    }
    let shown = &wrong[..wrong.len().min(8)];
    assert!(wrong.is_empty(), "{}:\n{}", wrong.len(), shown.join("\n"));
}

/// One epic that stopped having saved its progress and spent 1.25, in a workspace of its own.
fn stopped(root: &Path) -> (PathBuf, PathBuf, PathBuf) {
    let (epics, work) = (root.join("epics"), root.join("work"));
    let epic = under(&epics, &work).join("one");
    std::fs::create_dir_all(&epic).unwrap();
    std::fs::create_dir_all(&work).unwrap();
    let began = json!({
        "event": "began", "flow": "many", "ref": REF, "workspace": work, "resumable": true,
        "cost_accounting": 4, "picked_up": "",
    });
    let record = [
        began,
        json!({"event": "usage", "cost": 1.25}),
        json!({"event": "ended", "how": "stopped"}),
    ];
    let saved = [
        json!({"t": "journal", "v": 1}),
        json!({"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0}),
    ];
    let lines = |all: &[Value]| all.iter().map(|one| format!("{one}\n")).collect::<String>();
    std::fs::write(epic.join(JOURNAL), lines(&record)).unwrap();
    std::fs::write(epic.join(RESUME), lines(&saved)).unwrap();
    (epics, work, epic)
}

/// REQ-DAEMON-029: of several starts picking up one epic at once, one does.
#[test]
fn an_epic_is_picked_up_by_one_start_alone() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().canonicalize().unwrap();
    let (epics, work, epic) = stopped(&at);
    let by = By {
        epics: &epics,
        workspace: &work,
        flows: FLOWS,
    };
    let (ready, epic) = (&Barrier::new(16), &epic);
    let took: Vec<Result<String, Failure>> = std::thread::scope(|all| {
        let each: Vec<_> = (0..16)
            .map(|one| {
                all.spawn(move || {
                    let mine = format!("next-{one}");
                    ready.wait();
                    let taking = taking(epic, by)?;
                    let began = taking.began();
                    assert_eq!(began["picked_up"], json!("one"));
                    assert_eq!(began["spent_before"], json!(1.25));
                    // In place before it claims the one it goes on from.
                    let next = epic.with_file_name(&mine);
                    std::fs::create_dir(&next).unwrap();
                    let mut said = json!({"event": "began", "workspace": work_of(epic)});
                    said.as_object_mut().unwrap().extend(began);
                    std::fs::write(next.join(JOURNAL), format!("{said}\n")).unwrap();
                    taking.claim(&mine)?;
                    assert!(!taking.unclaimed(&mine) && taking.unclaimed("another"));
                    Ok(mine)
                })
            })
            .collect();
        let each = each.into_iter().map(|one| one.join().unwrap());
        each.collect()
    });
    let won: Vec<&String> = took.iter().filter_map(|one| one.as_ref().ok()).collect();
    let [won] = won[..] else {
        panic!("{} picked it up", won.len());
    };
    let claim = std::fs::read_to_string(epic.join(TAKEN)).unwrap();
    assert_eq!(claim, format!("{won}\n"));
    for why in took.iter().filter_map(|one| one.as_ref().err()) {
        let said = format!(
            "one cannot be resumed: it was picked up already by {won}; the newest epic of its \
             line is {won}"
        );
        assert_eq!((why.code, why.message.as_str()), (Some(409), said.as_str()));
    }
    // Nothing is left behind of the claims that were not made.
    let left = std::fs::read_dir(epic).unwrap().flatten();
    assert!(left.count() == 3);
}

fn work_of(epic: &Path) -> Value {
    super::record::first(epic).unwrap().unwrap()["workspace"].clone()
}

/// REQ-DAEMON-029: what cannot be read now is told from what saved nothing.
#[test]
fn what_stands_in_the_way_is_told_apart() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().canonicalize().unwrap();
    let (epics, work, epic) = stopped(&at);
    let by = By {
        epics: &epics,
        workspace: &work,
        flows: FLOWS,
    };
    let bars = || match taking(&epic, by) {
        Ok(_) => panic!("it was picked up"),
        Err(bars) => (bars.clone(), Failure::from(bars)),
    };
    std::fs::write(epic.join(RESUME), "{\"t\":\"journal\",\"v\":1}\n").unwrap();
    let (bar, why) = bars();
    assert!(matches!(bar, Bars::Unsaved(_)));
    assert_eq!(
        (why.code, &why.fields["unsaved"]),
        (Some(409), &json!(true))
    );
    std::fs::write(epic.join(JOURNAL), "torn").unwrap();
    std::fs::write(epic.join(JOURNAL), "{\"event\": \n").unwrap();
    let (bar, why) = bars();
    assert!(matches!(bar, Bars::Unreadable(_)));
    assert_eq!(
        (why.code, &why.fields["unreadable"]),
        (Some(503), &json!(true))
    );
}
