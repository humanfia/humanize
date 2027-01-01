//! What holds a command that a person runs beside a session, whoever starts the CLI of that: over
//! the double of a driver, and one of the controller.

use serde_json::Value;

use super::held::listed;
use super::regained::afar;
use super::*;
use crate::coganchor::fake::{Asks, Does, FakeController};
use crate::seam::agent::{Confined, ConfinedThere};
use crate::wire::harness::{Access, Grant};

/// A machine that has the CLI of whoever works there.
fn has(asks: &Asks) -> Does {
    match asks.argv.first().map(String::as_str) {
        Some("/bin/sh") => Does::ends(0, "/home/there\0"),
        Some("true") => Does::ends(1, ""),
        _ => Does::Echoes,
    }
}

/// One that has not, so that the CLI runs here, in a mirror of the work.
fn lacks(asks: &Asks) -> Does {
    match asks.argv.first().map(String::as_str) {
        Some("/bin/sh") => Does::ends(69, ""),
        _ => Does::ends(1, ""),
    }
}

/// Whose CLI its driver starts itself, has its owner start, or starts none for.
const DRIVERS: [&str; 3] = ["itself", "owner", "none"];
const NATIVE: &str = "[sandbox]\nnative = [\"double\"]\n";

fn bench(driver: &str, settings: &str, script: fn(&Asks) -> Does) -> Bench {
    let mut bench = Bench::new();
    if driver != "itself" {
        std::fs::write(bench.package("double").join("starts"), "").unwrap();
    }
    if driver == "none" {
        bench.installs("double", |said| said + "environment = false\n");
    }
    let places = Places::under(bench.home.path());
    std::fs::create_dir_all(places.settings_toml().parent().unwrap()).unwrap();
    std::fs::write(places.settings_toml(), settings).unwrap();
    let far = FakeController::new(script);
    far.numbers();
    bench.means.controller = Some(far.clone());
    bench.means.accounts = Some(Arc::new(Saved));
    bench.drivers = bench.drivers.clone().reaching(far);
    bench
}

fn held(preset: Preset, network: bool, granular: &[(&str, Access)]) -> Permission {
    let granular = granular.iter().map(|(path, access)| Grant {
        path: (*path).to_owned(),
        access: *access,
    });
    Permission {
        preset,
        network,
        granular: Some(granular.collect()),
    }
}

async fn said(bench: &Bench, opening: Opening) -> Option<Confined> {
    let agent = bench.agent("double@work/m").await;
    let session = agent.open(opening).await.unwrap();
    let held = session.fence().await.unwrap();
    // Nobody but the owner says it, as it is the owner who holds the command.
    assert!(bench.asked("double", "session.fence").is_empty());
    held
}

/// A fence of this machine's own.
fn fence(held: Option<Confined>) -> Value {
    match held {
        Some(Confined::Here(fence)) => fence.into(),
        other => panic!("{other:?}"),
    }
}

/// It is held to the permission of the session and to nothing less, whoever starts the CLI of that
/// and whatever holds it: what a CLI needs besides, its state, its sign-in, its conversations and
/// its model's host among it, is not the person's command's.
#[tokio::test]
async fn a_command_is_held_to_the_permission_alone_whoever_starts_the_cli() {
    use Access::{None as Never, Read, Write};
    for driver in DRIVERS {
        for settings in ["", NATIVE] {
            for (preset, rule, is_written) in [
                (Preset::ReadOnly, ("/", Read), false),
                (Preset::WorkspaceWrite, (".", Write), true),
            ] {
                let bench = bench(driver, settings, has);
                let network = is_written;
                let mut opening = bench.opening();
                opening.permission = held(preset, network, &[("~/.ssh", Never)]);
                let moved = json!({"kind": "auto", "env_vars": {"X_BASE_URL": "http://a.test"}});
                let harness = Some(serde_json::from_value(moved).unwrap());
                opening.placement.wire.harness = harness;
                let fence = fence(said(&bench, opening).await);
                let case = format!("{driver} {settings:?} {preset:?}");
                assert_eq!(fence["sandbox"], "auto", "{case}");
                let policy = &fence["policy"];
                assert_eq!(policy["online"], network, "{case}");
                assert_eq!(listed(policy, "hosts"), [""; 0], "{case}");
                assert!(policy["listen"].as_array().unwrap().is_empty(), "{case}");
                let drawn = policy["drawn"].as_array().unwrap();
                assert!(
                    drawn.contains(&json!([rule.0, rule.1])),
                    "{case}: {drawn:?}"
                );
                assert!(
                    listed(policy, "deny")
                        .iter()
                        .any(|one| one.ends_with("/.ssh"))
                );
                // Of this home, which every path of Humanize's and of the CLI's is in here, it has
                // but what it works in.
                let of_home = |name: &str| {
                    let all = listed(policy, name).into_iter();
                    let home = bench.at("");
                    all.filter(|one| one.starts_with(&home)).collect::<Vec<_>>()
                };
                let work = bench.at("work");
                let written = if is_written { vec![work] } else { Vec::new() };
                assert_eq!(of_home("write"), written, "{case}");
                assert_eq!(of_home("read"), [""; 0], "{case}");
                let theirs = crate::places::home().unwrap();
                let theirs = theirs.to_str().unwrap();
                let wrote = listed(policy, "write");
                let temporary = listed(policy, "temporary");
                let of_user = |one: &&String| {
                    let is_known = written.contains(one) || temporary.contains(one);
                    one.starts_with(theirs) && !is_known
                };
                assert_eq!(wrote.iter().find(of_user), None, "{case}");
                // And none of what Humanize keeps.
                let kept = listed(policy, "private");
                let data = Places::under(bench.home.path()).data;
                assert!(kept.contains(&data.to_str().unwrap().to_owned()), "{case}");
            }
        }
    }
}

/// Nothing holds one beside a session that is held to nothing, and a session that may write all but
/// reach no host is held all the same.
#[tokio::test]
async fn a_command_is_held_to_nothing_just_where_the_permission_is_nothing() {
    for driver in DRIVERS {
        for network in [true, false] {
            let bench = bench(driver, "", has);
            let mut opening = bench.opening();
            opening.permission = held(Preset::DangerFullAccess, network, &[]);
            let held = said(&bench, opening).await;
            assert_eq!(held.is_none(), network, "{driver}");
            if held.is_some() {
                assert_eq!(fence(held)["policy"]["online"], false);
            }
        }
    }
}

/// Where the work is on another machine, that one is to put up the fence, of the permission alone
/// and around the directory the session works in, wherever its CLI runs. It is said to be held to
/// nothing only where the permission holds nothing there, whatever its rules come to here.
#[tokio::test]
async fn a_command_elsewhere_is_held_there_to_the_permission_alone() {
    use Access::{None as Never, Write};
    let here = crate::places::home().unwrap();
    let here = here.to_str().unwrap();
    // The home of the user here is not that of the user there.
    let gone = [("~/.ssh", Never), (here, Write)];
    let full = Preset::DangerFullAccess;
    let all = || json!(["/", "write"]);
    let all_read = || json!(["/", "read"]);
    let works = || json!([all_read(), [".", "write"]]);
    for driver in DRIVERS {
        for (settings, script) in [("", has as fn(&Asks) -> Does), ("", lacks), (NATIVE, has)] {
            for (workdir, permission, rules) in [
                ("/work", held(full, true, &[]), None),
                ("/", held(Preset::WorkspaceWrite, true, &[]), None),
                (
                    "/work",
                    held(Preset::ReadOnly, true, &[]),
                    Some(json!([all_read()])),
                ),
                (
                    "/",
                    held(Preset::ReadOnly, true, &[]),
                    Some(json!([all_read()])),
                ),
                (
                    "/work",
                    held(Preset::WorkspaceWrite, true, &[]),
                    Some(works()),
                ),
                ("/", held(Preset::WorkspaceWrite, false, &[]), Some(works())),
                ("/work", held(full, false, &[]), Some(json!([all()]))),
                (
                    "/work",
                    held(full, true, &gone),
                    Some(json!([all(), ["~/.ssh", "none"], [here, "write"]])),
                ),
            ] {
                let bench = bench(driver, settings, script);
                let mut opening = bench.opening();
                opening.placement = afar(workdir);
                opening.placement.wire.anchor.as_mut().unwrap().workspace = Some(workdir.into());
                let case = format!("{driver} {settings:?} {workdir} {permission:?}");
                let online = permission.network;
                opening.permission = permission;
                let held = said(&bench, opening).await;
                let wanted = rules.map(|rules| {
                    Confined::There(ConfinedThere {
                        target: "ssh://box".into(),
                        named: workdir.into(),
                        real: workdir.into(),
                        fence: json!({"rules": rules, "online": online, "hosts": []}),
                        sandbox: None,
                    })
                });
                assert_eq!(held, wanted, "{case}");
            }
        }
    }
}

/// That is the directory the session works in and no more of its workspace, where it is on its
/// machine, though its home may not be known: never the mirror of it here.
#[tokio::test]
async fn a_command_elsewhere_is_held_to_the_directory_of_its_session() {
    for driver in DRIVERS {
        for (script, workdir, workspace, remote, named, real) in [
            (
                has as fn(&Asks) -> Does,
                "/w/in",
                Some("/w"),
                None,
                "/w/in",
                "/w/in",
            ),
            (lacks, "/w/in", Some("/w"), None, "/w/in", "/w/in"),
            (has, "~/w", None, Some("~/w"), "/workspace", "~/w"),
        ] {
            let bench = bench(driver, "", script);
            let how = How {
                name: "Ada".into(),
                fence: "bwrap".into(),
                ..How::default()
            };
            let agent = bench.harnesses().open("double/m", how).await.unwrap();
            let mut opening = bench.opening();
            opening.placement = afar(workdir);
            let anchor = opening.placement.wire.anchor.as_mut().unwrap();
            anchor.workspace = workspace.map(str::to_owned);
            anchor.remote_path = remote.map(str::to_owned);
            opening.permission = held(Preset::WorkspaceWrite, true, &[]);
            let session = agent.open(opening).await.unwrap();
            let Some(Confined::There(held)) = session.fence().await.unwrap() else {
                panic!("it is held there");
            };
            assert_eq!((&*held.named, &*held.real), (named, real));
            assert_eq!(held.sandbox.as_deref(), Some("bwrap"), "as the run pinned");
        }
    }
}

/// What the run has its agent's fence put up by puts up that of the command too.
#[tokio::test]
async fn a_command_is_fenced_by_what_the_run_pinned() {
    for driver in DRIVERS {
        let bench = bench(driver, "[sandbox]\nbackend = \"landlock\"\n", has);
        for (pinned, by) in [("bwrap", "bwrap"), ("", "landlock")] {
            let how = How {
                name: "Ada".into(),
                fence: pinned.into(),
                ..How::default()
            };
            let agent = bench.harnesses().open("double/m", how).await.unwrap();
            let session = agent.open(bench.opening()).await.unwrap();
            let fence = fence(session.fence().await.unwrap());
            assert_eq!(fence["sandbox"], by, "{driver}");
        }
    }
}
