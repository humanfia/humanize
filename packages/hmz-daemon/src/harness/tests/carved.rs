//! What no program of a session reaches, whatever its CLI left behind it and whatever its driver
//! asks: over a composer of the test's own and a double of the controller.

use std::fs;
use std::os::unix::fs::symlink;

use serde_json::Value;

use super::callbacks::Side;
use super::composed::{World, elsewhere, free};
use super::held::{One, account, acme, echoes, listed, policy, turns, written};
use super::*;
use crate::coganchor::fake::Does;
use crate::harness::composing::Place;
use crate::harness::composing::judged::told;
use crate::harness::composing::session::Opened;
use crate::harness::process::Route;
use crate::places::Places;
use crate::seam::agent::Skill;

/// Has it be mirrored here from another machine.
fn mirrored(world: &World, opened: &mut Opened) {
    elsewhere(opened, "ssh://box", Place::Mirror);
    let mirror = world.at("mirror");
    fs::create_dir_all(&mirror).unwrap();
    opened.put.far.shadow = Some(mirror);
}

/// A skill at `<flow>/skills/note`, found in that flow.
fn noted(at: &str) -> Skill {
    let root = Path::new(at).ancestors().nth(2).unwrap();
    Skill {
        name: "note".into(),
        at: at.into(),
        root: root.into(),
    }
}

/// REQ-HRNDRV-052: a fence that is put up here is told of all that Humanize keeps
/// by where it is for the daemon, whatever the environment of the program says; one that is put up
/// elsewhere is told of nothing of this machine's.
#[tokio::test]
async fn a_fence_is_told_what_humanize_keeps() {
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

/// Whether a CLI can be held here is asked of what is to hold it. One at work here is held by what
/// was chosen to put up its fence; one in a mirror of its work by who answers it, whatever that is.
#[tokio::test]
async fn whether_a_cli_can_be_held_is_asked_of_what_is_to_hold_it() {
    for sandbox in ["auto", "bwrap"] {
        for (place, is_answered) in [(Place::Here, false), (Place::Mirror, true)] {
            let one = One::of(written(), |world, opened| {
                opened.sandbox = sandbox.to_owned();
                if is_answered {
                    mirrored(world, opened);
                }
            });
            let turn = one.starts(json!({})).await.unwrap();
            if !is_answered {
                assert_eq!(turn["fence"]["sandbox"], sandbox);
            }
            let calls = one.pair.far.calls();
            let able = calls.iter().find(|one| one.0 == "fence.able").unwrap();
            let asked = (&able.1["sandbox"], able.1["supervised"] == true);
            assert_eq!(asked, (&json!(sandbox), is_answered), "{place:?}");
        }
    }
}

/// REQ-HRNDRV-052: a skill of a flow in the workspace is read by its name. In the
/// place of one that led to an account or to what the permission keeps, whenever that was put
/// there, none is started; and no file of the work is read through it.
#[tokio::test]
async fn req_hrndrv_052_a_skill_replaced_by_a_link_grants_nothing() {
    let skill = "work/.hmz/flows/x/skills/note";
    let opens = || {
        One::of(written(), |world, opened| {
            for one in [skill, "home/.ssh", "data/hmz/providers/x/other/home"] {
                fs::create_dir_all(world.at(one)).unwrap();
            }
            fs::create_dir_all(world.at("work/.hmz/flows/x/more")).unwrap();
            fs::write(world.at("home/.ssh/id"), "secret").unwrap();
            opened.skills = vec![noted(&world.at(skill))];
            let kept = json!([{"path": world.at("home/.ssh"), "access": "none"}]);
            opened.permission.granular = serde_json::from_value(kept).unwrap();
        })
    };
    let one = opens();
    let turn = one.starts(json!({})).await.unwrap();
    assert!(listed(&policy(&turn), "read").contains(&one.at(skill)));
    // One that leads to another of the same flow is as it was found.
    fs::remove_dir(one.at(skill)).unwrap();
    symlink("../more", one.at(skill)).unwrap();
    one.starts(json!({})).await.unwrap();

    for led in [
        "data/hmz/providers/x/other",
        "home/.ssh",
        "outside",
        "data/hmz",
    ] {
        let one = opens();
        fs::create_dir_all(one.at("outside")).unwrap();
        fs::remove_dir(one.at(skill)).unwrap();
        symlink(one.at(led), one.at(skill)).unwrap();
        let refused = one.starts(json!({})).await;
        assert_eq!(refused.map(drop).unwrap_err(), "HarnessSandboxed", "{led}");
        assert_eq!(turns(&one.pair.far).len(), 0, "{led}");
    }

    // One there as the session is opened.
    let one = One::of(written(), |world, opened| {
        for one in ["work/.hmz/flows/x/skills", "home/.ssh"] {
            fs::create_dir_all(world.at(one)).unwrap();
        }
        fs::write(world.at("home/.ssh/id"), "secret").unwrap();
        symlink(world.at("home/.ssh"), world.at(skill)).unwrap();
        opened.skills = vec![noted(&world.at(skill))];
        let kept = json!([{"path": world.at("home/.ssh"), "access": "none"}]);
        opened.permission.granular = serde_json::from_value(kept).unwrap();
    });
    let refused = one.starts(json!({})).await;
    assert_eq!(refused.map(drop).unwrap_err(), "HarnessSandboxed");
    for path in [".hmz/flows/x/skills/note/id", "../home/.ssh/id"] {
        let asked = json!({"session_id": "s", "path": path});
        let refused = one.pair.asks("work.read", asked).await;
        assert_eq!(refused.map(drop).unwrap_err(), "HarnessSandboxed", "{path}");
    }
}

/// What Humanize itself fetched, unpacked or installed is still read, though it
/// keeps that, and so is a flow of the project where that is the user's home: whatever directory
/// the session works in, and with its work mirrored. That flow alone, and not what else is kept
/// there.
#[tokio::test]
async fn a_skill_of_a_fetched_repository_is_read() {
    const NAME: &str = "a_skill_of_a_fetched_repository_is_read";
    // Run again by itself, in a home that is another's.
    let Some(home) = std::env::var_os("SKILLS_HOME") else {
        let target = concat!(env!("CARGO_MANIFEST_DIR"), "/../../target");
        let home = tempfile::tempdir_in(target).unwrap();
        let home = home.path().canonicalize().unwrap();
        let mut again = std::process::Command::new(std::env::current_exe().unwrap());
        again.args(["--exact", &format!("harness::tests::carved::{NAME}")]);
        again.env("SKILLS_HOME", &home).env("HOME", &home);
        let done = again.output().unwrap();
        fs::remove_dir_all(home).unwrap();
        let said = String::from_utf8_lossy(&done.stdout);
        assert!(done.status.success() && said.contains("1 passed"), "{said}");
        return;
    };
    let home = Path::new(&home).join(".hmz");
    fs::create_dir_all(home.join("providers")).unwrap();
    let starts = async |at: &str, is_mirrored: bool, led: Option<&str>| {
        let named = |world: &World| match at.strip_prefix("~/.hmz/") {
            Some(rest) => home.join(rest).to_str().unwrap().to_owned(),
            None => world.at(at),
        };
        let one = One::of(written(), |world, opened| {
            let at = named(world);
            let _ = fs::remove_dir_all(&at);
            match led {
                None => fs::create_dir_all(&at).unwrap(),
                Some(led) => {
                    fs::create_dir_all(world.at(led)).unwrap();
                    let flow = Path::new(&at).parent().unwrap();
                    fs::create_dir_all(flow).unwrap();
                    symlink(world.at(led), &at).unwrap();
                }
            }
            opened.skills = vec![noted(&at)];
            if is_mirrored {
                mirrored(world, opened);
            }
        });
        let turn = one.starts(json!({})).await;
        turn.map(|turn| {
            let at = named(&one.side.composer.get().unwrap().0);
            assert!(listed(&policy(&turn), "read").contains(&at), "{at}");
        })
    };
    let theirs = [
        "run/hmz/skills/one/skills/note",
        "run/hmz/pinned/one/two/x/skills/note",
        "cache/hmz/archives/one/x/skills/note",
        "data/hmz/flows/x/skills/note",
        "~/.hmz/flows/x/skills/note",
    ];
    for is_mirrored in [false, true] {
        for at in theirs {
            let read = starts(at, is_mirrored, None).await;
            assert_eq!(read, Ok(()), "{at} {is_mirrored}");
            for led in [
                "data/hmz/providers/x/other",
                "run/hmz/pinned/one/other",
                "data/hmz",
            ] {
                let led = starts(at, is_mirrored, Some(led)).await;
                assert_eq!(led.unwrap_err(), "HarnessSandboxed", "{at} {is_mirrored}");
            }
        }
        for at in [
            "run/hmz/skills/note",
            "cache/hmz/skills/note",
            "data/hmz/skills/note",
            "data/hmz/providers/x/skills/note",
            "~/.hmz/skills/note",
            "~/.hmz/providers/skills/note",
        ] {
            let kept = starts(at, is_mirrored, None).await;
            assert_eq!(kept.unwrap_err(), "HarnessSandboxed", "{at} {is_mirrored}");
        }
    }
}

/// REQ-HRNDRV-052: a skill of what Humanize fetched is used by any name that its flow, and it, are
/// said by, and wherever a link has Humanize keep that; one of what it keeps besides is used by none,
/// nor is one that leads there.
#[cfg(not(target_os = "macos"))]
#[test]
fn req_hrndrv_052_a_skill_is_of_what_was_fetched_by_any_name_of_that() {
    tells_what_was_fetched();
}

/// The same on a Mac, by what the system says of each path.
#[cfg(target_os = "macos")]
#[test]
fn req_hrndrv_052_a_skill_is_of_what_was_fetched_on_a_mac() {
    tells_what_was_fetched();
}

fn tells_what_was_fetched() {
    let mut world = World::new(acme());
    let root = world.at("work").strip_suffix("/work").unwrap().to_owned();
    let is_mac = cfg!(target_os = "macos");
    let _told = (!is_mac).then(|| told::put(told::Disk::new(root.clone().into(), Some(true))));
    symlink(".", world.at("by")).unwrap();
    for is_linked in [false, true] {
        if is_linked {
            world.places = Places::under(Path::new(&world.at("by")));
        }
        for (flow, is_used) in [
            ("run/hmz/skills/one", true),
            ("run/hmz/pinned/one/two", true),
            ("cache/hmz/archives/one/x", true),
            ("data/hmz/flows/x", true),
            ("data/hmz/flowverses/x", true),
            ("data/hmz/programs/x", true),
            ("run/hmz", false),
            ("cache/hmz", false),
            ("data/hmz", false),
            ("data/hmz/providers/x", false),
        ] {
            let skills = format!("{flow}/skills");
            fs::create_dir_all(world.at(&format!("{skills}/note"))).unwrap();
            let out = world.at(&format!("{skills}/out"));
            if !Path::new(&out).exists() {
                symlink(world.at("data/hmz/providers"), out).unwrap();
            }
            let plain = world.at(flow);
            let cased = format!("{root}/{}", flow.to_uppercase());
            let by_volume = format!("{}{plain}", told::VOLUME);
            let linked = world.at(&format!("by/{flow}"));
            let loads = |of: &str, at: String| {
                let skill = Skill {
                    name: "note".into(),
                    at: at.into(),
                    root: of.into(),
                };
                let composer = world.composes(written(), |opened| opened.skills = vec![skill]);
                composer.loads().map_err(|why| why.to_string())
            };
            let said = [&plain, &cased, &by_volume];
            for of in said {
                for by in said.into_iter().chain([&linked]) {
                    let done = loads(of, format!("{by}/skills/note"));
                    assert_eq!(done.is_ok(), is_used, "{by} of {of}, {is_linked}: {done:?}");
                }
                let done = loads(of, format!("{plain}/skills/out"));
                assert!(done.is_err(), "{of}, {is_linked}");
            }
        }
    }
}

/// A skill that another session replaced by a link has a session
/// that writes nothing read nothing more by it: no file of the work or of its home that its
/// permission keeps, and no program is started for it, whenever the link was put there.
#[tokio::test]
async fn a_skill_replaced_by_another_session_grants_nothing() {
    let skill = "work/.hmz/flows/x/skills/note";
    let opens = || {
        One::of(written(), |world, opened| {
            for one in [skill, "home/.ssh"] {
                fs::create_dir_all(world.at(one)).unwrap();
            }
            fs::write(world.at("home/.ssh/id"), "secret").unwrap();
            symlink("../home/.ssh/id", world.at("work/led")).unwrap();
            symlink("../.ssh/id", world.at("home/.x/led")).unwrap();
            opened.skills = vec![noted(&world.at(skill))];
            let kept = json!({
                "preset": "read-only", "network": true,
                "granular": [{"path": world.at("home/.ssh"), "access": "none"}],
            });
            opened.permission = serde_json::from_value(kept).unwrap();
        })
    };
    let leads = |one: &One| {
        fs::remove_dir(one.at(skill)).unwrap();
        symlink(one.at("home/.ssh"), one.at(skill)).unwrap();
    };
    let one = opens();
    one.starts(json!({})).await.unwrap();
    leads(&one);
    for path in ["led", ".hmz/flows/x/skills/note/id", "../home/.ssh/id"] {
        let asked = json!({"session_id": "s", "path": path});
        let refused = one.pair.asks("work.read", asked).await;
        assert_eq!(refused.map(drop).unwrap_err(), "HarnessSandboxed", "{path}");
    }
    let asked = json!({"session_id": "s", "reads": ["led"]});
    let home = one.pair.asks("home.open", asked).await.unwrap();
    assert_eq!(home["files"], json!({"led": null}));

    // Between its being judged and its start.
    let one = opens();
    let kept = one.pair.far.keeps("fence.able");
    let starts = one.starts(json!({}));
    let replaces = async {
        waited("being asked", || one.pair.far.called("fence.able") == 1).await;
        leads(&one);
        kept.add_permits(1);
    };
    let (said, ()) = tokio::join!(starts, replaces);
    assert_eq!(said.map(drop).unwrap_err(), "HarnessSandboxed");
    assert_eq!(turns(&one.pair.far).len(), 0);
}

/// A skill in what the permission keeps is still what the session was given.
#[tokio::test]
async fn a_skill_beneath_what_is_kept_is_read() {
    let skill = "work/.hmz/flows/x/skills/note";
    let one = One::of(written(), |world, opened| {
        fs::create_dir_all(world.at(skill)).unwrap();
        fs::write(world.at(&format!("{skill}/SKILL.md")), "note").unwrap();
        fs::write(world.at("work/.hmz/kept"), "kept").unwrap();
        opened.skills = vec![noted(&world.at(skill))];
        let kept = json!([{"path": "./.hmz", "access": "none"}]);
        opened.permission.granular = serde_json::from_value(kept).unwrap();
    });
    let turn = one.starts(json!({})).await.unwrap();
    assert!(listed(&policy(&turn), "read").contains(&one.at(skill)));
    let reads = |path: &str| {
        let asked = json!({"session_id": "s", "path": path});
        one.pair.asks("work.read", asked)
    };
    let held = reads(".hmz/flows/x/skills/note/SKILL.md").await.unwrap();
    assert!(held["data"].is_string());
    let refused = reads(".hmz/kept").await;
    assert_eq!(refused.map(drop).unwrap_err(), "HarnessSandboxed");
}

/// REQ-DAEMON-102: an account in a directory that is named through `..` is used as any is, and
/// refused as any is where its sign-in is, or is in, a link.
#[tokio::test]
async fn req_daemon_102_an_account_named_through_another_directory_is_used() {
    let starts = async |is_lent: bool, link: Option<&str>| {
        let one = One::of(written(), |world, opened| {
            let accounts = match is_lent {
                true => world.at("work/../lent"),
                false => world.at("work/../data/hmz/providers/x"),
            };
            if !is_lent {
                let named = crate::places::Places::under(Path::new(&world.at("work/..")));
                opened.places = Box::leak(Box::new(named));
            }
            for one in ["own/home", "other/home"] {
                fs::create_dir_all(format!("{accounts}/{one}")).unwrap();
                fs::write(format!("{accounts}/{one}/auth.json"), "{}").unwrap();
            }
            match link {
                Some("auth.json") => {
                    let at = format!("{accounts}/own/home/auth.json");
                    fs::remove_file(&at).unwrap();
                    symlink("../../other/home/auth.json", at).unwrap();
                }
                Some(_) => {
                    fs::remove_dir_all(format!("{accounts}/own/home")).unwrap();
                    symlink("../other/home", format!("{accounts}/own/home")).unwrap();
                }
                None => {}
            }
            let own = json!({"name": "own", "directory": format!("{accounts}/own")});
            opened.account = Some(account(own));
        });
        one.starts(json!({})).await.map(drop)
    };
    for is_lent in [false, true] {
        assert_eq!(starts(is_lent, None).await, Ok(()), "{is_lent}");
        for link in ["auth.json", "home"] {
            let refused = starts(is_lent, Some(link)).await;
            assert_eq!(refused.unwrap_err(), "HarnessSandboxed", "{is_lent} {link}");
        }
    }
}

/// What is being started for a session is none's once that is closed, though
/// nobody holds that session any more and another of the driver's asks for something meanwhile.
#[tokio::test]
async fn a_session_nobody_holds_is_closed_whole() {
    for (method, held) in [
        ("process.start", "fence.able"),
        ("process.start", "turns.start"),
        ("home.open", "homes.open"),
    ] {
        let one = One::of(written(), |_, _| {});
        let other = Arc::new(Side::in_turn());
        let world = World::new(acme());
        let composer = world.composes(free(), |_| {});
        assert!(other.composer.set((world, composer)).is_ok());
        let route: Arc<dyn Route> = other.clone();
        one.pair
            .owning
            .routes
            .holds("other", Arc::downgrade(&route));
        let One { pair, side } = one;
        let kept = pair.far.keeps(held);
        let mut asked = json!({"session_id": "s"});
        if method == "process.start" {
            asked["argv"] = json!(["sh"]);
        }
        let starts = pair.asks(method, asked);
        let closes = async {
            waited("being asked", || pair.far.called(held) == 1).await;
            drop(side);
            let asked = json!({"session_id": "other", "path": "none"});
            pair.asks("work.read", asked).await.unwrap();
            let lets = async {
                tokio::time::sleep(Duration::from_millis(200)).await;
                kept.add_permits(9);
            };
            tokio::join!(pair.owning.programs.leaves("s"), lets);
        };
        let (said, ()) = tokio::join!(starts, closes);
        assert_eq!(said.map(drop).unwrap_err(), "Cancelled", "{method} {held}");
        if held == "turns.start" {
            waited("its end", || pair.far.called("turns.signal") > 0).await;
        }
        assert_eq!(pair.owning.programs.many(), (0, 0), "{method} {held}");
    }
}

/// A session that is closed as its driver is gone is over only once its programs
/// are, which have the directories of that until then.
#[tokio::test]
async fn a_session_is_closed_after_the_programs_of_a_driver_that_is_gone() {
    let outlives = |_: &crate::coganchor::fake::Asks| Does::Outlives;
    let one = One::over(World::new(acme()), acme(), written(), outlives, |_, _| {});
    one.starts(json!({})).await.unwrap();
    one.pair.owning.programs.ends();
    let killed = |one: &One| {
        let calls = one.pair.far.calls().into_iter();
        { calls }.any(|one| one.0 == "turns.signal" && one.1["sig"] == 9)
    };
    assert!(!killed(&one));
    let leaves = one.pair.owning.programs.leaves("s");
    let within = tokio::time::timeout(Duration::from_secs(30), leaves).await;
    within.unwrap();
    assert!(killed(&one) && *one.pair.owning.over().borrow());
}

/// REQ-HRNDRV-050: a CLI that is said to start nothing, whose session works on
/// another machine, is not started here: no directory of this machine is the one of its rules.
#[tokio::test]
async fn nothing_is_started_here_for_work_elsewhere_that_needs_no_machine() {
    let offline = json!({"preset": "workspace-write", "network": false});
    for permission in [written(), offline] {
        let one = One::of(permission.clone(), |_, opened| {
            elsewhere(opened, "ssh://box", Place::Here);
        });
        for method in ["process.start", "process.run"] {
            let asked = json!({"session_id": "s", "argv": ["sh"], "callbacks": false});
            let refused = one.pair.asks(method, asked).await;
            assert_eq!(
                refused.map(drop).unwrap_err(),
                "HarnessSandboxed",
                "{permission}"
            );
        }
        let refused = one.pair.asks("home.open", json!({"session_id": "s"})).await;
        assert_eq!(
            refused.map(drop).unwrap_err(),
            "HarnessSandboxed",
            "{permission}"
        );
        assert_eq!(turns(&one.pair.far).len(), 0);
    }
    let one = One::of(free(), |_, opened| {
        elsewhere(opened, "ssh://box", Place::Here);
    });
    one.starts(json!({})).await.unwrap();
}

/// What the CLI may have left a link to in what the system says of
/// each process is not read for it: the environment of the daemon, or of another session's CLI.
#[tokio::test]
async fn nothing_of_a_process_is_read_for_a_cli() {
    let one = One::of(written(), |world, _| {
        for at in ["work/linked", "home/.x/linked"] {
            symlink("/proc/self/environ", world.at(at)).unwrap();
        }
    });
    let reads = async |path: &str| {
        let asked = json!({"session_id": "s", "path": path});
        one.pair.asks("work.read", asked).await
    };
    for path in ["linked", "/proc/self/environ", "/proc/1/../self/status"] {
        assert_eq!(
            reads(path).await.map(drop).unwrap_err(),
            "HarnessSandboxed",
            "{path}"
        );
    }
    let asked = json!({"session_id": "s", "reads": ["linked"]});
    let home = one.pair.asks("home.open", asked).await.unwrap();
    assert_eq!(home["files"], json!({"linked": null}));
}

/// REQ-DAEMON-102: an account whose sign-in is, or is in, a link is used by no
/// program: neither by one that is held by nothing nor by one that its CLI's own sandbox holds.
#[tokio::test]
async fn req_daemon_102_an_account_that_leads_to_another_is_not_used() {
    let chosen: &Value = Box::leak(Box::new(json!({"sandbox": {"native": ["x"]}})));
    let accounts = "data/hmz/providers/x";
    for (permission, native) in [(free(), false), (written(), true), (written(), false)] {
        for is_file in [true, false] {
            for is_mirrored in [false, true] {
                if native && is_mirrored {
                    continue;
                }
                let one = One::of(permission.clone(), |world, opened| {
                    opened.settings = chosen;
                    let other = world.at(&format!("{accounts}/other/home"));
                    fs::create_dir_all(&other).unwrap();
                    fs::write(format!("{other}/auth.json"), "{}").unwrap();
                    let own = world.at(&format!("{accounts}/own"));
                    fs::create_dir_all(&own).unwrap();
                    if is_file {
                        fs::create_dir(format!("{own}/home")).unwrap();
                        let at = format!("{own}/home/auth.json");
                        symlink("../../other/home/auth.json", at).unwrap();
                    } else {
                        symlink("../other/home", format!("{own}/home")).unwrap();
                    }
                    opened.account = Some(account(json!({"name": "own", "directory": own})));
                    if is_mirrored {
                        mirrored(world, opened);
                    }
                });
                let refused = one.starts(json!({"native": native})).await;
                let case = format!("{permission} {native} {is_file} {is_mirrored}");
                assert_eq!(refused.map(drop).unwrap_err(), "HarnessSandboxed", "{case}");
                assert_eq!(turns(&one.pair.far).len(), 0, "{case}");
            }
        }
    }
}

/// REQ-DAEMON-102: a home on another machine shows the sign-in of the session's
/// account, what is in a directory of it as well, and never the one that machine's user has.
#[tokio::test]
async fn req_daemon_102_a_home_elsewhere_shows_the_sign_in_of_its_account() {
    let also = json!({"creds": ["auth.json", "credentials"]});
    for place in [Place::There, Place::Apart] {
        let theirs = |asks: &crate::coganchor::fake::Asks| match asks.method.as_str() {
            "exec.start" => Does::ends(0, "theirs"),
            _ => Does::Echoes,
        };
        let world = World::new(also.clone());
        let one = One::over(world, also.clone(), free(), theirs, |world, opened| {
            elsewhere(opened, "ssh://box", place);
            if place == Place::Apart {
                opened.put.far.harness = Some("ssh://third".to_owned());
            }
            let own = world.at("data/hmz/providers/x/own");
            fs::create_dir_all(format!("{own}/home/credentials")).unwrap();
            fs::write(format!("{own}/home/credentials/a.json"), "ours").unwrap();
            opened.account = Some(account(json!({"name": "own", "directory": own})));
        });
        let reads = [
            "credentials/a.json",
            "credentials/b.json",
            "auth.json",
            "credentialsx",
        ];
        let asked = json!({"session_id": "s", "reads": reads});
        let home = one.pair.asks("home.open", asked).await.unwrap();
        let said = json!({
            "credentials/a.json": "ours", "credentials/b.json": null, "auth.json": null,
            "credentialsx": "theirs",
        });
        assert_eq!(home["files"], said, "{place:?}");
    }
}

/// A program that is still being composed as its session is closed is never
/// started, and its home is not left.
#[tokio::test]
async fn what_is_composed_as_its_session_closes_is_not_started() {
    let one = One::of(written(), |_, _| {});
    let home = one.pair.asks("home.open", json!({"session_id": "s"})).await;
    let home = home.unwrap()["home"].clone();
    let kept = one.pair.far.keeps("fence.able");
    let asked = json!({"session_id": "s", "argv": ["sh"], "home": home});
    let starts = one.pair.asks("process.start", asked);
    let closes = async {
        waited("being asked", || one.pair.far.called("fence.able") == 1).await;
        one.pair.owning.programs.leaves("s").await;
        let closed = one.pair.far.called("homes.close");
        kept.add_permits(1);
        closed
    };
    let (said, closed) = tokio::join!(starts, closes);
    assert_eq!(said.unwrap_err(), "Cancelled");
    assert_eq!(closed, 1);
    tokio::time::sleep(Duration::from_millis(200)).await;
    assert_eq!(turns(&one.pair.far).len(), 0);
}

/// REQ-HRNDRV-050: a permission that writes everything by its last word is one that
/// holds nothing, wherever its CLI is.
#[tokio::test]
async fn a_permission_whose_last_word_is_everything_holds_nothing() {
    let all = json!({
        "preset": "workspace-write", "network": true,
        "granular": [{"path": "~/.ssh", "access": "none"}, {"path": "/", "access": "write"}],
    });
    let one = One::of(all, |_, opened| {
        elsewhere(opened, "ssh://box", Place::Apart);
        opened.put.far.harness = Some("ssh://third".to_owned());
    });
    let turn = one.starts(json!({})).await.unwrap();
    assert_eq!(turn["cog"]["fence"], Value::Null);
}

/// What is not installed is said by its name.
#[tokio::test]
async fn a_program_that_is_not_there_is_named() {
    let one = One::over(World::new(acme()), acme(), written(), echoes, |_, _| {});
    let asked = json!({"session_id": "s", "argv": ["no-such-program"]});
    let (kind, why) = one.pair.refuses("process.start", asked).await;
    assert_eq!(kind, "HarnessNotInstalled");
    assert!(why.contains("no-such-program"), "{why}");
}
