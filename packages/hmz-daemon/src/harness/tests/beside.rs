//! What holds a command that a person runs beside a session, whoever starts the CLI of that: over
//! the double of a driver, and one of the controller.

use serde_json::Value;

use super::held::listed;
use super::regained::afar;
use super::*;
use crate::coganchor::fake::{Asks, Does, FakeController};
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

async fn said(bench: &Bench, opening: Opening) -> Result<Option<Value>, Failure> {
    let agent = bench.agent("double@work/m").await;
    let session = agent.open(opening).await.unwrap();
    let fence = session.fence().await?;
    // Nobody but the owner says it, as it is the owner who holds the command.
    assert!(bench.asked("double", "session.fence").is_empty());
    Ok(fence.map(Value::from))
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
                let fence = said(&bench, opening).await.unwrap().unwrap();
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
            let fence = said(&bench, opening).await.unwrap();
            assert_eq!(fence.is_none(), network, "{driver}");
            if let Some(fence) = fence {
                assert_eq!(fence["policy"]["online"], false);
            }
        }
    }
}

/// Where the work is on another machine, nothing here can hold one to anything: it is said to be
/// held to nothing only where the permission holds nothing there, whatever its rules come to here.
#[tokio::test]
async fn a_command_elsewhere_is_never_said_to_be_held_to_nothing_by_what_is_here() {
    use Access::{None as Never, Write};
    let here = crate::places::home().unwrap();
    let here = here.to_str().unwrap();
    // The home of the user here is not that of the user there.
    let gone = [("~/.ssh", Never), (here, Write)];
    let free = held(Preset::DangerFullAccess, true, &[]);
    let all = DRIVERS
        .iter()
        .flat_map(|driver| ["", NATIVE].map(|one| (*driver, one)));
    for (driver, settings) in all {
        for script in [has as fn(&Asks) -> Does, lacks] {
            for (workdir, permission, is_free) in [
                ("/work", free.clone(), true),
                ("/work", held(Preset::ReadOnly, true, &[]), false),
                ("/work", held(Preset::WorkspaceWrite, true, &[]), false),
                ("/work", held(Preset::DangerFullAccess, false, &[]), false),
                ("/work", held(Preset::DangerFullAccess, true, &gone), false),
                ("~/work", held(Preset::WorkspaceWrite, true, &[]), false),
            ] {
                let bench = bench(driver, settings, script);
                let mut opening = bench.opening();
                opening.placement = afar(workdir);
                let case = format!("{driver} {settings:?} {workdir} {permission:?}");
                opening.permission = permission;
                let fence = said(&bench, opening).await;
                if is_free {
                    assert_eq!(fence.unwrap(), None, "{case}");
                    continue;
                }
                let why = fence.expect_err(&case);
                assert_eq!(why.kind, "HarnessSandboxed", "{case}");
                assert!(why.message.contains("works on another machine"), "{case}");
            }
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
            let fence = session.fence().await.unwrap().unwrap();
            assert_eq!(fence["sandbox"], by, "{driver}");
        }
    }
}
