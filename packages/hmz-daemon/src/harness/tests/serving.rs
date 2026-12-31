//! Where the files of a conversation are: with those of its run, whatever its CLI calls them.

use std::fs;
use std::os::unix::fs::symlink;
use std::path::PathBuf;

use serde_json::Value;

use super::composed::{World, elsewhere, free};
use super::held::{One, echoes, turns, written};
use super::*;
use crate::harness::composing::Place;
use crate::harness::composing::session::Opened;

/// A harness whose databases are numbered.
fn numbered(also: Value) -> Value {
    let mut said = json!({"sessions": ["sessions", "state_*.db*", "projects/*/logs"]});
    let also = also.as_object().unwrap().clone();
    said.as_object_mut().unwrap().extend(also);
    said
}

fn opens(profile: &Value, permission: Value, changes: impl FnOnce(&World, &mut Opened)) -> One {
    let world = World::new(profile.clone());
    One::over(
        world,
        profile.clone(),
        permission,
        echoes,
        |world, opened| {
            opened.kept = Some(PathBuf::from(world.at("kept/x")));
            changes(world, opened);
        },
    )
}

/// What a program was started with that is answered from elsewhere.
fn served(turn: &Value) -> Vec<(String, String)> {
    let parted = |one: &Value| {
        let (from, to) = one.as_str().unwrap().split_once('=').unwrap();
        (from.to_owned(), to.to_owned())
    };
    match turn["cog"]["redirect"].as_array() {
        Some(all) => all.iter().map(parted).collect(),
        None => serde_json::from_value(turn["cred"]["keep"].clone()).unwrap_or_default(),
    }
}

fn mirrored(world: &World, opened: &mut Opened) {
    elsewhere(opened, "ssh://box", Place::Mirror);
    fs::create_dir_all(world.at("mirror")).unwrap();
    opened.put.far.shadow = Some(world.at("mirror"));
}

/// REQ-HRNDRV-062, REQ-DAEMON-103: what the CLI keeps of its conversations is served from the
/// directory of its run, each file and pattern that its harness names, whoever holds it; and what
/// its driver has answered beside that is too.
#[tokio::test]
async fn req_hrndrv_062_a_conversation_is_kept_with_its_run() {
    let names = ["sessions", "state_*.db*", "projects/*/logs"];
    let kept = |one: &One| {
        let composer = &one.side.composer.get().unwrap().1;
        let home = composer.runs.home.clone().unwrap();
        let pair = |name: &str| {
            let there = format!("{home}/{name}");
            (there, one.at(&format!("kept/x/{name}")))
        };
        names.map(pair).to_vec()
    };
    for permission in [written(), free()] {
        for is_mirrored in [false, true] {
            let one = opens(&numbered(json!({})), permission.clone(), |world, opened| {
                if is_mirrored {
                    mirrored(world, opened);
                }
            });
            let turn = one.starts(json!({})).await.unwrap();
            assert_eq!(served(&turn), kept(&one), "{permission} {is_mirrored}");
            let lock = (one.at("home/.x.lock"), one.at("kept/x/lock"));
            let asked = json!({"answered": [lock]});
            let turn = one.starts(asked).await.unwrap();
            let mut all = kept(&one);
            all.push(lock);
            assert_eq!(served(&turn), all, "{permission} {is_mirrored}");
        }
    }

    // By each name of a home that is reached by a link, as the CLI may use either.
    let one = opens(&numbered(json!({})), written(), |world, _| {
        fs::rename(world.at("home/.x"), world.at("disk")).unwrap();
        symlink(world.at("disk"), world.at("home/.x")).unwrap();
    });
    let turn = one.starts(json!({})).await.unwrap();
    let mut from: Vec<_> = served(&turn).into_iter().map(|one| one.0).collect();
    from.sort();
    let mut both: Vec<_> = ["disk", "home/.x"]
        .iter()
        .flat_map(|at| names.map(|name| one.at(&format!("{at}/{name}"))))
        .collect();
    both.sort();
    assert_eq!(from, both);
}

/// REQ-HRNDRV-062: nothing is served from there where none is kept, where the driver tells its CLI
/// of it, or where nothing of this machine can answer.
#[tokio::test]
async fn req_hrndrv_062_what_is_not_kept_here_is_the_clis_own() {
    type Changes = fn(&World, &mut Opened);
    let cases: [(Value, Changes); 4] = [
        (json!({}), |_, opened| opened.kept = None),
        (json!({}), |_, opened| opened.answers = false),
        (json!({"told": true}), |_, _| {}),
        (json!({}), |_, opened| {
            elsewhere(opened, "ssh://box", Place::There);
        }),
    ];
    for (at, (also, changes)) in cases.into_iter().enumerate() {
        let one = opens(&numbered(also), written(), changes);
        let turn = one.starts(json!({})).await.unwrap();
        assert_eq!(served(&turn), [], "{at}");
    }
}

/// REQ-HRNDRV-052: a pattern is the harness's to name and no driver's to ask for; and one that
/// leads out of the CLI's own home, or to what Humanize keeps, starts nothing.
#[tokio::test]
async fn req_hrndrv_052_a_pattern_reaches_nothing_but_the_clis_own() {
    let one = opens(&numbered(json!({})), written(), |_, _| {});
    let asked = json!({"answered": [[one.at("home/.x/other_*"), one.at("kept/x/other")]]});
    let refused = one.starts(asked).await;
    assert_eq!(refused.map(drop).unwrap_err(), "InvalidParams");

    for odd in [
        "../.ssh",
        "/etc",
        "a/../../b",
        "a//b",
        "",
        ".",
        "state_[0-9]",
        "state_?",
    ] {
        let one = opens(&json!({ "sessions": [odd] }), written(), |_, _| {});
        let refused = one.starts(json!({})).await;
        assert!(refused.is_err(), "{odd}");
        assert_eq!(turns(&one.pair.far).len(), 0, "{odd}");
    }
    let stores: [fn(&World); 3] = [
        |world| symlink(world.at("data/hmz"), world.at("home/.x/state_1.db")).unwrap(),
        |world| {
            fs::create_dir_all(world.at("home/.x/projects")).unwrap();
            symlink(world.at("data"), world.at("home/.x/projects/a")).unwrap();
            symlink(world.at("run/hmz"), world.at("data/logs")).unwrap();
        },
        // By what it would be served from, which an earlier CLI may have written.
        |world| {
            fs::create_dir_all(world.at("kept/x")).unwrap();
            symlink(world.at("data/hmz"), world.at("kept/x/state_1.db")).unwrap();
        },
    ];
    for (at, leads) in stores.into_iter().enumerate() {
        let one = opens(&numbered(json!({})), written(), |world, _| leads(world));
        let refused = one.starts(json!({})).await;
        assert_eq!(refused.map(drop).unwrap_err(), "HarnessSandboxed", "{at}");
        assert_eq!(turns(&one.pair.far).len(), 0, "{at}");
    }
}
