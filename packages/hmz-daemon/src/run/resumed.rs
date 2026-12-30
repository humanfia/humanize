//! Which epic a run picks up and what its line spent, against what the Python daemon said of the
//! same directories. A path from the workspace is said whole here, which Python said as it was
//! given.

use std::path::Path;

use crate::wire::harness::Strictness;
use serde_json::{Value, json};

use super::bench::{SHOWN, SIGNED};
use super::ending::ending;
use super::resuming::{By, left, picks};
use super::stage::House;
use crate::epic::{
    HEADER, HELD, Liveness, Making, RESUME, certified, line, liveness, name_of, newest, outlay,
    resumed, under,
};
use crate::places::{FileLock, Places};
use crate::seam::money::{Budget, Cap, Counting, Limit};
use crate::seam::record::{Ending, EpicBegins, Records};
use crate::seam::run::Running;

const REF: &str = "team/many:F";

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
    let places = Places {
        data: at.join("data"),
        ..Places::under(&at)
    };
    let epics = places.epics_dir();
    let kept = under(&epics, &work);
    let by = By {
        places: &places,
        workspace: &work,
        flows: &[REF, "many"].map(str::to_owned),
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
        let cap = Cap::new(
            Budget {
                cost: most.map(|most| Limit {
                    most,
                    graceful: true,
                }),
                ..Budget::default()
            },
            match case["level"].as_str().unwrap() {
                "off" => Strictness::Off,
                "accounted" => Strictness::Accounted,
                _ => Strictness::Exact,
            },
        );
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
                "line": line(&epic).iter().map(|one| name_of(one)).collect::<Vec<_>>(),
                "spent": spent,
                "certified": certified(&epic),
                "live": liveliness(liveness(&epic)),
            });
            meets(one, got, was);
        }
        let all = newest(&places, REF, &work).map(|one| name_of(&one));
        let all: Vec<String> = all.collect();
        meets("newest", json!(all), &case["newest"]);
        let next = resumed(&places, REF, &work).map(|one| name_of(&one));
        meets("resumed", json!(next), &case["resumed"]);
    }
    let shown = &wrong[..wrong.len().min(8)];
    assert!(wrong.is_empty(), "{}:\n{}", wrong.len(), shown.join("\n"));
}

/// REQ-DAEMON-029: what a run was admitted with is what its cost is held to as its epic is made:
/// by what the line it goes on from has spent by then.
#[tokio::test]
async fn a_run_is_held_to_its_cost_again_as_its_epic_is_made() {
    let house = House::new("", "strict_cost_caps = true\n", true);
    let (workspace, places) = house.places();
    let making = Making(places);
    let begins = || EpicBegins {
        flow: "many".to_owned(),
        git_ref: REF.to_owned(),
        workspace: workspace.clone(),
        resumable: true,
        ..EpicBegins::default()
    };
    let before = making.epic(begins()).unwrap();
    let call = json!({"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0});
    let saved = [HEADER, format!("{call}\n").as_bytes()].concat();
    std::fs::write(before.path().join(RESUME), saved).unwrap();
    let spends = |cost: f64| {
        let said = json!({"cost": cost}).as_object().unwrap().clone();
        before.write("usage", said).unwrap();
    };
    spends(1.0);
    before.end(Ending::Stopped).unwrap();
    let one = house.attaches();
    let agents = json!({"lead": "claude/opus:high", "crew": ["claude/opus:high"]});
    let given = json!({
        "flow": "many", "agents": agents, "resume": true, "budget": {"cost": 4},
    });
    one.starts(given).await.unwrap();
    let launch = &house.run(0).launch;
    let most = || launch.may_spend().cost.unwrap().most;
    assert_eq!(
        (most(), launch.resume.as_deref()),
        (3.0, Some(before.path()))
    );
    let next = || EpicBegins {
        resumes: launch.resume.clone(),
        cap: launch.admitted.cap.clone(),
        ..begins()
    };
    spends(4.0);
    let why = making.epic(next()).err().expect("its line spent it all");
    let own = name_of(before.path());
    let said = format!(
        "{own} cannot be resumed: its line has spent $4.00 of cost=4 already; raise budget.cost \
         to go on"
    );
    assert_eq!(
        (&why.message, ending(Err(why.clone())).how),
        (&said, "refused")
    );
    let told = || house.run(0).budget().unwrap()["cost"].clone();
    assert_eq!((most(), told()), (3.0, json!(3.0)));
    // What the line spent between the two looks holds the run, and is what clients are told.
    spends(2.0);
    making.epic(next()).unwrap();
    assert_eq!((most(), told()), (2.0, json!(2.0)));
    assert_eq!(launch.budget.cost.unwrap().most, 3.0);
}

/// An epic of another flow is refused with neither flow's sign-in, and one of the very flow named
/// is still told by the whole name.
#[tokio::test]
async fn an_epic_of_another_flow_is_refused_without_a_sign_in() {
    let house = House::new("", "", true);
    let (workspace, places) = house.places();
    let begins = |flow: &str| EpicBegins {
        flow: flow.to_owned(),
        workspace: workspace.clone(),
        resumable: true,
        ..EpicBegins::default()
    };
    let named = format!("{SIGNED}one");
    let epic = Making(places.clone()).epic(begins(&named)).unwrap();
    let call = json!({"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0});
    let saved = [HEADER, format!("{call}\n").as_bytes()].concat();
    std::fs::write(epic.path().join(RESUME), saved).unwrap();
    epic.end(Ending::Stopped).unwrap();
    let own = json!(name_of(epic.path()));
    let picked = |flows: [String; 2]| {
        let by = By {
            places: &places,
            workspace: &workspace,
            flows: &flows,
        };
        picks(by, true, Some(&own))
    };
    let other = format!("{SIGNED}many");
    let why = picked([other.clone(), other]).unwrap_err().message;
    let ends = format!("cannot be resumed by {SHOWN}many: it is an epic of {SHOWN}one");
    assert!(why.ends_with(&ends), "{why}");
    let found = picked([REF.to_owned(), named]).unwrap();
    assert_eq!(found.as_deref(), Some(epic.path()));
}
