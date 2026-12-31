//! What no program of a session reaches, whatever its CLI left behind it and whatever its driver
//! asks: over a composer of the test's own and a double of the controller.

use std::fs;
use std::os::unix::fs::symlink;

use serde_json::Value;

use super::composed::{World, elsewhere, free};
use super::held::{One, account, acme, echoes, listed, policy, turns, written};
use super::*;
use crate::coganchor::fake::Does;
use crate::harness::composing::Place;
use crate::harness::composing::session::Opened;
use crate::wire::harness::GivenSkill;

/// Has it be mirrored here from another machine.
fn mirrored(world: &World, opened: &mut Opened) {
    elsewhere(opened, "ssh://box", Place::Mirror);
    let mirror = world.at("mirror");
    fs::create_dir_all(&mirror).unwrap();
    opened.put.far.shadow = Some(mirror);
}

/// REQ-DAEMON-099, REQ-HRNDRV-052: a fence that is put up here is told of all that Humanize keeps
/// by where it is for the daemon, whatever the environment of the program says; one that is put up
/// elsewhere is told of nothing of this machine's.
#[tokio::test]
async fn req_daemon_099_a_fence_is_told_what_humanize_keeps() {
    for place in [Place::Here, Place::Mirror, Place::There] {
        let one = One::of(written(), |world, opened| {
            fs::write(world.places.secrets_json(), "{}").unwrap();
            fs::create_dir_all(world.places.config.clone()).unwrap();
            fs::write(world.places.settings_toml(), "").unwrap();
            match place {
                Place::Mirror => mirrored(world, opened),
                Place::There => elsewhere(opened, "ssh://box", place),
                _ => {}
            }
        });
        let env = json!({"HOME": "/elsewhere", "XDG_DATA_HOME": "/elsewhere"});
        let turn = one.starts(json!({ "env": env })).await.unwrap();
        let told = listed(&policy(&turn), "private");
        if place == Place::There {
            assert_eq!(told, Vec::<String>::new());
            continue;
        }
        for kept in [
            "config/hmz",
            "config/hmz/settings.toml",
            "data/hmz",
            "data/hmz/providers",
            "data/hmz/secrets.json",
            "run/hmz",
        ] {
            assert!(told.contains(&one.at(kept)), "{place:?} {kept}: {told:?}");
        }
        // As is whoever says whether it can be held.
        let calls = one.pair.far.calls();
        let able = calls.iter().find(|one| one.0 == "fence.able").unwrap();
        assert_eq!(listed(&able.1["policy"], "private"), told);
    }
}

