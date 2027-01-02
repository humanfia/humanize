//! What a program of a session is held to, signed in as and started in, as the controller is asked
//! for it: over a composer of the test's own and a double of the controller.

use std::os::unix::fs::symlink;

use proptest::prelude::*;
use serde_json::Value;

use super::callbacks::{Side, pair, started};
use super::composed::{World, elsewhere, free};
use super::programs::Pair;
use super::*;
use crate::coganchor::fake::{Asks, Does, FakeController};
use crate::harness::composing::Place;
use crate::harness::composing::fence::Machine;
use crate::harness::composing::install::Own;
use crate::harness::composing::session::{Opened, Wants};
use crate::wire::harness::Needs;

pub(super) fn echoes(_: &Asks) -> Does {
    Does::Echoes
}

pub(super) fn written() -> Value {
    json!({"preset": "workspace-write", "network": true})
}

/// What the harness is: signed in by a file, a key or a token.
pub(super) fn acme() -> Value {
    json!({
        "creds": ["auth.json"], "rewrites": ["config.toml"], "sessions": ["sessions/*"],
        "ways": [
            {"name": "key", "about": "", "asks": [{"env": "X_KEY", "about": ""}]},
            {"name": "token", "about": "", "asks": [{"env": "X_TOKEN", "about": ""}]},
        ],
    })
}

/// A session `s` of a driver, held to a permission.
pub(super) struct One {
    pub pair: Pair,
    pub side: Arc<Side>,
}

impl One {
    pub fn of(permission: Value, changes: impl FnOnce(&World, &mut Opened)) -> Self {
        let script = echoes;
        Self::over(World::new(acme()), acme(), permission, script, changes)
    }

    /// The same in a world of the test's own, over a controller that does as this says.
    pub fn over(
        world: World,
        profile: Value,
        permission: Value,
        script: impl Fn(&Asks) -> Does + Send + Sync + 'static,
        changes: impl FnOnce(&World, &mut Opened),
    ) -> Self {
        let composer = world.composes(permission, |opened| changes(&world, opened));
        let side = Arc::new(Side::in_turn());
        assert!(side.composer.set((world, composer)).is_ok());
        let pair = pair(profile, &[("s", &side)], script);
        Self { pair, side }
    }

    pub fn at(&self, name: &str) -> String {
        self.side.composer.get().unwrap().0.at(name)
    }

    /// Has a program be started, asked for so beside, and says what the controller was asked.
    pub async fn starts(&self, also: Value) -> Result<Value, String> {
        let mut asked = json!({"session_id": "s", "argv": ["sh"], "callbacks": false});
        asked
            .as_object_mut()
            .unwrap()
            .extend(also.as_object().unwrap().clone());
        self.pair.asks("process.start", asked).await?;
        Ok(turns(&self.pair.far).pop().unwrap())
    }
}

/// Every program the controller was asked to start.
pub(super) fn turns(far: &FakeController) -> Vec<Value> {
    let calls = far.calls().into_iter();
    let turns = calls.filter(|one| one.0 == "turns.start");
    turns.map(|one| one.1).collect()
}

pub(super) fn listed(of: &Value, name: &str) -> Vec<String> {
    let all = of[name].as_array().into_iter().flatten();
    all.map(|one| one.as_str().unwrap().to_owned()).collect()
}

/// The policy of a fence, wherever the controller is told it.
pub(super) fn policy(turn: &Value) -> Value {
    match turn["cog"]["fence"].as_str() {
        Some(said) => serde_json::from_str(said).unwrap(),
        None => turn["fence"]["policy"].clone(),
    }
}

/// REQ-HRNDRV-050: a program may write in the workspace, and not in the user's
/// home outside its CLI's own state, but where `needs` of its call says.
#[tokio::test]
async fn req_hrndrv_050_a_program_is_held_to_the_permission_of_its_session() {
    let one = One::of(written(), |_, _| {});
    let turn = one.starts(json!({})).await.unwrap();
    let writes = listed(&policy(&turn), "write");
    let is_in = |at: &str| writes.iter().any(|one| Path::new(at).starts_with(one));
    assert!(is_in(&one.at("work/a")));
    for kept in ["home/a", "home", "beside", "data/hmz/providers/x"] {
        assert!(!is_in(&one.at(kept)), "{kept}: {writes:?}");
    }

    std::fs::create_dir(one.at("needed")).unwrap();
    let needs = json!({"needs": {"write": [one.at("needed")]}});
    let more = one.starts(needs).await.unwrap();
    let mut wider = listed(&policy(&more), "write");
    wider.retain(|one| !writes.contains(one));
    assert_eq!(wider, [one.at("needed")]);
    // And that alone.
    let mut all = policy(&more);
    all["write"] = policy(&turn)["write"].clone();
    let mut least = policy(&turn);
    for one in [&mut all, &mut least] {
        for own in ["drawn", "requested"] {
            one.as_object_mut().unwrap().remove(own);
        }
    }
    assert_eq!(all, least);
}

/// REQ-HRNDRV-050: what a rule keeps out of reach in the state of its CLI, or in what its driver
/// says that it needs, is opened by neither, where all about it is out of reach too.
#[cfg(not(target_os = "macos"))]
#[tokio::test]
async fn req_hrndrv_050_what_a_cli_needs_opens_nothing_that_is_kept_in_it() {
    opens_nothing_that_is_kept().await;
}

/// The same on a Mac, by what the system says of each path.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn req_hrndrv_050_what_a_cli_needs_opens_nothing_that_is_kept_in_it_on_a_mac() {
    opens_nothing_that_is_kept().await;
}

async fn opens_nothing_that_is_kept() {
    for above in ["/", "home"] {
        let one = One::of(written(), |world, opened| {
            for name in ["home/.x/kept", "home/.more/kept", "home/other"] {
                std::fs::create_dir_all(world.at(name)).unwrap();
                std::fs::write(world.at(&format!("{name}/a")), "held").unwrap();
            }
            std::fs::write(world.at("home/.x/a"), "held").unwrap();
            let rules = [
                (above, "none"),
                ("work", "write"),
                ("home/.x/kept", "none"),
                ("home/.more/kept", "none"),
            ];
            let at = |path: &str| match path {
                "/" => path.to_owned(),
                _ => world.at(path),
            };
            let rules = rules.map(|(path, access)| json!({"path": at(path), "access": access}));
            opened.permission.granular = serde_json::from_value(json!(rules)).unwrap();
        });
        for (at, is_read) in [
            ("home/.x/a", true),
            ("home/.x/kept/a", false),
            ("home/other/a", false),
        ] {
            let asked = json!({"session_id": "s", "path": one.at(at)});
            let said = one.pair.asks("work.read", asked).await;
            assert_eq!(said.is_ok(), is_read, "{at} beneath {above}: {said:?}");
        }
        let needs = json!({"needs": {"write": [one.at("home/.more")]}});
        let (plain, more) = (json!({}), needs);
        for (asked, is_more) in [(plain, false), (more, true)] {
            let turn = one.starts(asked).await.unwrap();
            let deny = listed(&policy(&turn), "deny");
            assert!(deny.contains(&one.at("home/.x/kept")), "{above}: {deny:?}");
            let is_kept = deny.contains(&one.at("home/.more/kept"));
            assert_eq!(is_kept, is_more, "{above}: {deny:?}");
        }
    }
}

/// A directory its driver says that it writes is made first, as no fence lets that be made which it
/// was not put up around: but no file, nor anything for a program that nothing holds.
#[tokio::test]
async fn what_a_program_needs_to_write_is_made_first() {
    let free = json!({"preset": "danger-full-access", "network": true});
    for (permission, is_made) in [(written(), true), (free, false)] {
        let one = One::of(permission, |_, _| {});
        let (state, file) = (one.at("home/.state/deep"), one.at("home/kept.json"));
        let needs = json!({"needs": {"write": [state, file]}});
        one.starts(needs).await.unwrap();
        assert_eq!(Path::new(&state).is_dir(), is_made);
        assert!(!Path::new(&file).exists());
    }
}

/// Makes a program of a world, and says where it is.
fn program(world: &World, name: &str) -> String {
    use std::os::unix::fs::PermissionsExt as _;
    let at = world.at(name);
    std::fs::create_dir_all(Path::new(&at).parent().unwrap()).unwrap();
    std::fs::write(&at, "#!/bin/sh\n").unwrap();
    std::fs::set_permissions(&at, std::fs::Permissions::from_mode(0o755)).unwrap();
    at
}

/// The CLI's own program is not let be changed for being where its driver says that it writes, as it
/// is not in the state that is known of it: but where the rules themselves name it.
#[tokio::test]
async fn a_cli_never_changes_itself_where_its_driver_says_it_writes() {
    for by_rule in [false, true] {
        let world = World::new(acme());
        let (state, bin) = (world.at("home/.mine"), world.at("home/.mine/bin"));
        let program = program(&world, "home/.mine/bin/x");
        let mut permission = written();
        if by_rule {
            permission["granular"] = json!([{"path": bin, "access": "write"}]);
        }
        let named = program.clone();
        let is_that = move |_: &World, opened: &mut Opened| opened.program = named;
        let one = One::over(world, acme(), permission, echoes, is_that);
        for argv in [json!([program]), json!(["sh"])] {
            let asked = json!({"argv": argv, "needs": {"write": [state]}});
            let turn = one.starts(asked).await.unwrap();
            assert!(listed(&policy(&turn), "write").contains(&state));
            let keep = listed(&policy(&turn), "keep");
            assert_eq!(keep.contains(&program), !by_rule, "{keep:?}");
            assert_eq!(keep.contains(&bin), !by_rule, "{keep:?}");
        }
    }
}

/// Nor the link that its command leads to it by, which may be one to the version that runs: that
/// is held by its own name, as what is at the end of it is.
#[tokio::test]
async fn a_link_on_the_way_to_a_clis_program_is_held_by_its_name() {
    let world = World::new(acme());
    let state = world.at("home/.mine");
    let program = program(&world, "home/.mine/versions/1/bin/x");
    let (current, command) = (world.at("home/.mine/current"), world.at("home/x"));
    symlink("versions/1", &current).unwrap();
    symlink(format!("{current}/bin/x"), &command).unwrap();
    let named = command.clone();
    let is_that = move |_: &World, opened: &mut Opened| opened.program = named;
    let one = One::over(world, acme(), written(), echoes, is_that);
    let asked = json!({"argv": [command], "needs": {"write": [state]}});
    let turn = one.starts(asked).await.unwrap();
    let keep = listed(&policy(&turn), "keep");
    let bin = state.clone() + "/versions/1/bin";
    for kept in [&current, &program, &bin] {
        assert!(keep.contains(kept), "{kept} is not in {keep:?}");
    }
    assert!(!keep.contains(&state), "{keep:?}");
}

/// Nor what it has not got yet: a directory that its driver says its programs are in is made before
/// it starts, and is not let be written in the state around it.
#[tokio::test]
async fn a_directory_of_a_clis_programs_is_made_before_it_starts() {
    let world = World::new(acme());
    let (state, bin) = (world.at("home/.acme"), world.at("home/.acme/bin"));
    let program = program(&world, "home/installed/acme");
    std::fs::create_dir_all(&state).unwrap();
    let mut profile = acme();
    profile["mirror"] = json!({"state_paths": [state], "launched": []});
    profile["beside"] = json!([
        {"program": program, "shebang": ["/bin/sh"], "programs": [bin]},
        {"program": "", "shebang": [], "programs": [bin]},
    ]);
    let named = program.clone();
    let is_that = move |_: &World, opened: &mut Opened| opened.program = named;
    let one = One::over(world, profile, written(), echoes, is_that);
    assert!(!Path::new(&bin).exists());
    let turn = one.starts(json!({"argv": [program]})).await.unwrap();
    assert!(Path::new(&bin).is_dir());
    let policy = policy(&turn);
    assert!(listed(&policy, "keep").contains(&bin), "{policy}");
    assert!(listed(&policy, "write").contains(&state), "{policy}");
}

/// Nor where the rules let all of this machine be written for writing the user's home, which asks
/// for no change of what is in neither that nor the work.
#[tokio::test]
async fn a_cli_never_changes_itself_where_its_rules_come_to_all_of_the_machine() {
    for is_declared in [false, true] {
        let world = World::new(acme());
        let (state, bin) = (world.at("mine"), world.at("mine/bin"));
        let program = program(&world, "mine/bin/x");
        let permission = json!({
            "preset": "workspace-write", "network": false,
            "granular": [{"path": "~", "access": "write"}],
        });
        let (named, declared) = (program.clone(), state.clone());
        let is_that = move |world: &World, opened: &mut Opened| {
            opened.program = named;
            opened.machine = Machine::of(false);
            opened.machine.home = Some(PathBuf::from(world.at("home")));
            if is_declared {
                opened.is_added = true;
                world.declares(&[&declared]);
            }
        };
        let one = One::over(world, acme(), permission, echoes, is_that);
        let mut asked = json!({"argv": [program]});
        if !is_declared {
            asked["needs"] = json!({"write": [state]});
        }
        let turn = one.starts(asked).await.unwrap();
        assert!(listed(&policy(&turn), "write").contains(&"/".to_owned()));
        let keep = listed(&policy(&turn), "keep");
        assert!(keep.contains(&program) && keep.contains(&bin), "{keep:?}");
        assert!(!keep.contains(&state), "{keep:?}");
    }
}

/// What a person declared that the CLI they added keeps its state in is its own, though it holds
/// what Humanize keeps: that alone is kept from it. What a driver names so is refused.
#[tokio::test]
async fn a_state_declared_for_a_cli_may_hold_what_humanize_keeps() {
    for permission in [free(), written()] {
        let world = World::new(acme());
        let (state, store) = (world.at("data"), world.at("data/hmz"));
        let (missing, beside) = (world.at("home/.mine"), world.at("beside"));
        world.declares(&[&state, &missing]);
        let declares = |_: &World, opened: &mut Opened| opened.is_added = true;
        let is_held = permission != free();
        let one = One::over(world, acme(), permission, echoes, declares);
        let turn = one.starts(json!({})).await.unwrap();
        assert_eq!(!policy(&turn).is_null(), is_held, "{turn}");
        if is_held {
            let writes = listed(&policy(&turn), "write");
            assert!(
                writes.contains(&state) && writes.contains(&missing),
                "{writes:?}"
            );
            assert!(!writes.contains(&beside), "{writes:?}");
            let private = listed(&policy(&turn), "private");
            assert!(private.contains(&store), "{private:?}");
            assert!(Path::new(&missing).is_dir());
        }
        let named = json!({"needs": {"write": [state]}});
        assert_eq!(one.starts(named).await.unwrap_err(), "HarnessSandboxed");
    }
}

/// Read for each program of one session: a path that a person took out of the settings is closed
/// to the next, and one they put in is open to it. None is open for a CLI that nobody added.
#[tokio::test]
async fn a_state_declared_for_a_cli_is_read_anew_for_each_program() {
    for is_added in [true, false] {
        let world = World::new(acme());
        let (first, second) = (world.at("first"), world.at("second"));
        world.declares(&[&first]);
        let adds = |_: &World, opened: &mut Opened| opened.is_added = is_added;
        let one = One::over(world, acme(), written(), echoes, adds);
        for declared in [vec![&first], vec![&second], vec![&first, &second], vec![]] {
            let said: Vec<_> = declared.iter().map(|one| one.as_str()).collect();
            one.side.composer.get().unwrap().0.declares(&said);
            let turn = one.starts(json!({})).await.unwrap();
            let writes = listed(&policy(&turn), "write");
            for state in [&first, &second] {
                let is_open = is_added && declared.contains(&state);
                assert_eq!(writes.contains(state), is_open, "{writes:?}");
            }
        }
    }
}

/// Of a user's home as it is written, theirs by name too. What names none is left out.
#[tokio::test]
async fn a_state_declared_for_a_cli_may_be_in_the_home_of_a_user_named() {
    let root = crate::users::named("root").unwrap().home;
    let root = root.to_str().unwrap();
    let world = World::new(acme());
    world.declares(&[
        "~root//",
        "~nobody-of-this-name/.acme",
        "named/nowhere",
        "~/.mine",
    ]);
    let adds = |world: &World, opened: &mut Opened| {
        opened.is_added = true;
        opened.machine.home = Some(PathBuf::from(world.at("home")));
    };
    let one = One::over(world, acme(), written(), echoes, adds);
    let turn = one.starts(json!({})).await.unwrap();
    let writes = listed(&policy(&turn), "write");
    assert!(writes.contains(&root.to_owned()), "{writes:?}");
    assert!(!writes.contains(&"/".to_owned()), "{writes:?}");
    assert!(writes.contains(&one.at("home/.mine")), "{writes:?}");
    assert!(
        !writes
            .iter()
            .any(|one| one.contains("nobody-of-this") || one.contains("nowhere")),
        "{writes:?}"
    );
}

/// What its driver says that it writes is let through in what the rules carve out of all of the
/// machine too, and is not said again where they let it be written.
#[tokio::test]
async fn what_a_program_needs_to_write_is_let_through_what_is_carved_out() {
    let at = World::new(acme());
    let carved = json!([{"path": at.at("home"), "access": "read"}]);
    let all = json!({"preset": "danger-full-access", "network": true, "granular": carved});
    let one = One::over(at, acme(), all, echoes, |_, _| {});
    let (state, beside) = (one.at("home/.mine"), one.at("beside"));
    let needs = json!({"needs": {"write": [state, beside]}});
    let turn = one.starts(needs).await.unwrap();
    let writes = listed(&policy(&turn), "write");
    assert!(writes.contains(&"/".to_owned()), "{writes:?}");
    assert!(writes.contains(&state), "{writes:?}");
    assert!(!writes.contains(&beside), "{writes:?}");
}

/// A file of the user's that is there and is no text is not told as one that is missing: what a
/// driver then wrote in its place would leave out all that it says.
#[tokio::test]
async fn a_file_of_a_home_that_is_no_text_is_not_told_as_missing() {
    let one = One::of(written(), |_, _| {});
    std::fs::write(one.at("home/.x/config.toml"), b"name = \"caf\xe9\"\n").unwrap();
    let asked = json!({"session_id": "s", "reads": ["config.toml", "missing.toml"]});
    let why = one.pair.asks("home.open", asked).await.unwrap_err();
    assert_eq!(why, "HarnessUnrecoverable");
}

/// Nor is one that cannot be opened, but where its permission keeps it from the session: that is
/// told as the CLI would find it.
#[tokio::test]
async fn a_file_of_a_home_that_cannot_be_opened_is_not_told_as_missing() {
    use std::os::unix::fs::PermissionsExt as _;
    if nix::unistd::geteuid().is_root() {
        return;
    }
    for is_withheld in [false, true] {
        let world = World::new(acme());
        let file = world.at("home/.x/config.toml");
        let mut permission = written();
        if is_withheld {
            permission["granular"] = json!([{"path": file, "access": "none"}]);
        }
        let one = One::over(world, acme(), permission, echoes, |_, _| {});
        std::fs::write(&file, "theirs").unwrap();
        std::fs::set_permissions(&file, std::fs::Permissions::from_mode(0o000)).unwrap();
        let asked = json!({"session_id": "s", "reads": ["config.toml"]});
        let said = one.pair.asks("home.open", asked).await;
        match is_withheld {
            true => assert_eq!(said.unwrap()["files"], json!({"config.toml": null})),
            false => assert_eq!(said.unwrap_err(), "HarnessUnrecoverable"),
        }
    }
}

/// REQ-HRNDRV-050: the CLI's own sandbox holds a program only where that was chosen.
#[tokio::test]
async fn req_hrndrv_050_a_sandbox_of_the_clis_own_holds_only_where_it_was_chosen() {
    let one = One::of(written(), |_, _| {});
    let refused = one.starts(json!({"native": true})).await;
    assert_eq!(refused.unwrap_err(), "HarnessSandboxed");
    assert_eq!(turns(&one.pair.far).len(), 0);

    let chosen = json!({"sandbox": {"native": ["x"]}});
    let native = One::of(written(), |_, opened| {
        opened.settings = Box::leak(Box::new(chosen));
    });
    let asked = json!({"session_id": "s", "argv": ["sh"], "native": true});
    let said = native.pair.asks("process.start", asked).await.unwrap();
    assert_eq!(said["holder"]["kind"], "native");
    // One that does not say it is held as any is.
    let asked = json!({"session_id": "s", "argv": ["sh"]});
    let said = native.pair.asks("process.start", asked).await.unwrap();
    assert_eq!(said["holder"]["kind"], "fence");
}

/// Where nothing can hold a program, none is started: for this
/// machine, for a CLI here whose work is on another, and for one that runs there.
#[tokio::test]
async fn nothing_is_started_that_cannot_be_held() {
    let none = json!({"fs": false, "net": false, "unheld": "no Landlock here", "why": "x"});
    for place in [Place::Here, Place::Mirror] {
        let one = One::of(written(), |world, opened| {
            if place == Place::Mirror {
                elsewhere(opened, "ssh://box", place);
                let mirror = world.at("mirror");
                std::fs::create_dir(&mirror).unwrap();
                opened.put.far.shadow = Some(mirror);
            }
        });
        one.pair.far.says("fence.able", none.clone());
        for method in ["process.start", "process.run"] {
            let asked = json!({"session_id": "s", "argv": ["sh"]});
            let refused = one.pair.asks(method, asked).await;
            assert_eq!(refused.unwrap_err(), "HarnessSandboxed", "{place:?}");
        }
        // Nor is one where the machine can fence, and not what this session is held to.
        let why = "this session is held by nothing here";
        let some = json!({"fs": true, "net": true, "unheld": why});
        one.pair.far.says("fence.able", some);
        for method in ["process.start", "process.run"] {
            let asked = json!({"session_id": "s", "argv": ["sh"]});
            let (kind, said) = one.pair.refuses(method, asked).await;
            assert_eq!(kind, "HarnessSandboxed", "{place:?}");
            assert!(said.contains(why), "{place:?}: {said}");
        }
        assert_eq!(turns(&one.pair.far).len(), 0, "{place:?}");
        // Nor is one where whoever would hold it does not say whether it can.
        let why = crate::seam::Failure::refused(500, "it does not answer");
        one.pair.far.fails("fence.able", why);
        one.starts(json!({})).await.unwrap_err();
        assert_eq!(turns(&one.pair.far).len(), 0, "{place:?}");
    }

    let there = One::of(written(), |_, opened| {
        elsewhere(opened, "ssh://box", Place::There);
    });
    let checked = json!({
        "hostname": "far", "platform": "linux", "pid": 1, "machine_id": "far", "uid": 1000,
        "exports": [], "fence": {"fs": false, "net": false},
    });
    there.pair.far.says("targets.check", checked);
    let refused = there.starts(json!({})).await;
    assert_eq!(refused.unwrap_err(), "HarnessSandboxed");
    assert_eq!(turns(&there.pair.far).len(), 0);
}

/// What a machine that can hold a fence answers as it is looked at, with this besides.
fn there(also: &Value) -> Value {
    let mut said = json!({
        "hostname": "far", "platform": "linux", "pid": 1, "machine_id": "far", "uid": 1000,
        "exports": [], "fence": {"fs": true, "net": true},
    });
    let also = also.as_object().unwrap().clone();
    said.as_object_mut().unwrap().extend(also);
    said
}

/// A session held to a permission, whose CLI is placed so for work on another machine, or here.
fn placed(place: Place, permission: Value) -> One {
    One::of(permission, |world, opened| {
        if place != Place::Here {
            elsewhere(opened, "ssh://box", place);
        }
        if place == Place::Mirror {
            let mirror = world.at("mirror");
            std::fs::create_dir(&mirror).unwrap();
            opened.put.far.shadow = Some(mirror);
        }
    })
}

/// What the fence of a session takes away is said once of it, by the machine of its CLI and by the
/// one of its work, whatever is started for it; and nothing is said of one that is free.
#[tokio::test]
async fn what_a_fence_takes_away_is_said_once() {
    let here = json!({"fs": true, "net": true, "readonly": {"/here": "/here/x"}});
    for (place, words) in [
        (Place::Here, &["/here"][..]),
        (Place::Mirror, &["/here", "pseudo-terminals"][..]),
        (Place::There, &["pseudo-terminals"][..]),
    ] {
        for is_free in [false, true] {
            let one = placed(place, if is_free { free() } else { written() });
            one.pair.far.says("fence.able", here.clone());
            let checked = there(&json!({"terminals": false}));
            one.pair.far.says("targets.check", checked);
            // One that is no CLI of its is asked for before there is any.
            let asked = json!({"session_id": "s", "argv": ["sh"]});
            one.pair.asks("process.run", asked).await.unwrap();
            assert!(lock(&one.side.warned).is_empty(), "{place:?}");
            for _ in 0..2 {
                one.starts(json!({})).await.unwrap();
            }
            let told = lock(&one.side.warned).clone();
            let words = if is_free { &[] } else { words };
            assert_eq!(told.len(), words.len(), "{place:?} {told:?}");
            for (one, word) in told.iter().zip(words) {
                assert!(one.contains(word), "{place:?} {told:?}");
            }
        }
    }
}

/// No CLI is started for work on a machine that says it cannot put up the fence of it, however
/// often it is asked for.
#[tokio::test]
async fn nothing_is_started_that_the_machine_of_its_work_cannot_fence() {
    for place in [Place::There, Place::Mirror] {
        let one = placed(place, written());
        let checked = there(&json!({"unheld": "no such rule"}));
        one.pair.far.says("targets.check", checked);
        for _ in 0..2 {
            let refused = one.starts(json!({})).await;
            assert_eq!(refused.unwrap_err(), "HarnessSandboxed", "{place:?}");
        }
        assert_eq!(turns(&one.pair.far).len(), 0, "{place:?}");
        assert!(lock(&one.side.warned).is_empty(), "{place:?}");
    }
}

/// A machine that could not be asked what its fence takes away is asked as the next one starts,
/// and what it says then is told once.
#[tokio::test]
async fn what_a_fence_takes_away_is_said_once_its_machine_can_be_asked() {
    let one = placed(Place::Mirror, written());
    let far = &one.pair.far;
    far.says("targets.check", there(&json!({"terminals": false})));
    // Whether it can fence at all is asked ahead of that, and kept.
    let asked = json!({"session_id": "s", "argv": ["sh"]});
    one.pair.asks("process.run", asked).await.unwrap();
    far.fails(
        "targets.check",
        Failure::new("EnvConnectionError", "it went"),
    );
    let refused = one.starts(json!({})).await;
    assert_eq!(refused.unwrap_err(), "HarnessDropped");
    assert!(lock(&one.side.warned).is_empty());
    for _ in 0..2 {
        one.starts(json!({})).await.unwrap();
    }
    let told = lock(&one.side.warned).clone();
    assert_eq!(told.len(), 1, "{told:?}");
    assert!(told[0].contains("pseudo-terminals"), "{told:?}");
}

/// One that was started with nothing around it after all is killed.
#[tokio::test]
async fn what_turns_out_to_be_held_by_nothing_is_killed() {
    let one = One::of(written(), |_, _| {});
    one.pair.far.unfences();
    let refused = one.starts(json!({})).await;
    assert_eq!(refused.unwrap_err(), "HarnessSandboxed");
    let calls = one.pair.far.calls();
    let killed = calls.iter().filter(|one| one.0 == "turns.signal");
    assert!(killed.into_iter().any(|one| one.1["sig"] == 9), "{calls:?}");
}

/// What Humanize keeps, and what a session may have beside it.
fn paths() -> [(&'static str, bool); 14] {
    [
        ("data/hmz/providers/x/other", false),
        ("data/hmz/providers/x", false),
        ("data/hmz/secrets.json", false),
        ("data/hmz", false),
        ("config/hmz/settings.toml", false),
        ("state/hmz/epics", false),
        ("to-secrets", false),
        ("work/to-accounts/other/home/auth.json", false),
        ("work/../data/hmz/secrets.json", false),
        ("", false),
        ("work/sub", true),
        ("free", true),
        ("free/none/yet", true),
        ("data/hmz/providers/x/own/home", true),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(128))]

    /// REQ-HRNDRV-052: nothing a driver names has a session reach what Humanize keeps, by any name
    /// and beside anything else, and nothing is started where it would.
    #[test]
    fn req_hrndrv_052_no_call_reaches_what_humanize_keeps(
        named in proptest::collection::vec((0_usize..14, 0_u8..5), 1..4),
    ) {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build();
        runtime.unwrap().block_on(async move {
            let one = One::of(written(), |world, opened| {
                for one in ["free", "work/sub", "config/hmz", "state/hmz"] {
                    std::fs::create_dir_all(world.at(one)).unwrap();
                }
                for one in ["own", "other"] {
                    let at = world.at(&format!("data/hmz/providers/x/{one}/home"));
                    std::fs::create_dir_all(at).unwrap();
                }
                std::fs::write(world.places.secrets_json(), "{}").unwrap();
                symlink(world.places.secrets_json(), world.at("to-secrets")).unwrap();
                let accounts = world.at("data/hmz/providers/x");
                symlink(&accounts, world.at("work/to-accounts")).unwrap();
                opened.account = Some(account(json!({
                    "name": "own", "directory": format!("{accounts}/own"),
                })));
            });
            let mut asked = json!({"needs": {"read": [], "write": []}, "answered": []});
            let mut scoped = Vec::new();
            let mut is_free = [true; 2];
            for (which, how) in named {
                let (path, may) = paths()[which];
                let at = one.at(path);
                let at = at.trim_end_matches('/').to_owned();
                let free = one.at("free");
                is_free[usize::from(how == 4)] &= may;
                match how {
                    0 => asked["needs"]["read"].as_array_mut().unwrap().push(at.into()),
                    1 => asked["needs"]["write"].as_array_mut().unwrap().push(at.into()),
                    2 => asked["answered"].as_array_mut().unwrap().push(json!([free, at])),
                    3 => asked["answered"].as_array_mut().unwrap().push(json!([at, free])),
                    _ => scoped.push((format!("n{which}"), at)),
                }
            }
            let said = one.starts(asked.clone()).await;
            let started = turns(&one.pair.far).len();
            if is_free[0] {
                prop_assert!(said.is_ok(), "{said:?} of {asked}");
            } else {
                prop_assert_eq!(said.unwrap_err(), "HarnessSandboxed", "{}", asked);
                prop_assert_eq!(started, 0);
            }
            let opens = json!({"session_id": "s", "scoped": scoped});
            let said = one.pair.asks("home.open", opens).await;
            if is_free[1] {
                prop_assert!(said.is_ok(), "{said:?} of {scoped:?}");
            } else {
                prop_assert_eq!(said.unwrap_err(), "HarnessSandboxed", "{:?}", scoped);
            }
            Ok(())
        })?;
    }
}

/// REQ-HRNDRV-052: neither does a session that works in the user's own home, where all of that is.
#[tokio::test]
async fn req_hrndrv_052_a_workspace_that_holds_what_humanize_keeps_gives_none_of_it() {
    let one = One::of(written(), |world, opened| {
        opened.placement.workdir = world.at("");
        std::fs::write(world.places.secrets_json(), "{}").unwrap();
    });
    let sock = format!("{}/daemon.sock", one.at("run/hmz"));
    for named in [one.at("data/hmz/secrets.json"), one.at("data"), sock] {
        for of in ["read", "write"] {
            let refused = one.starts(json!({"needs": {of: [named.clone()]}})).await;
            assert_eq!(refused.unwrap_err(), "HarnessSandboxed", "{named}");
        }
    }
    assert_eq!(turns(&one.pair.far).len(), 0);
}

pub(super) fn account(also: Value) -> Account {
    let mut said = json!({"name": "a", "cli": "x"});
    let also = also.as_object().unwrap().clone();
    said.as_object_mut().unwrap().extend(also);
    serde_json::from_value(said).unwrap()
}

/// REQ-DAEMON-102: a program has the variables and the files of its session's account; with no
/// account, what is there. No token of the daemon's is among them, nor may the call say another
/// account.
#[tokio::test]
async fn req_daemon_102_a_program_is_signed_in_as_its_session_is() {
    let keyed = json!({"X_KEY": "theirs", "OTHER": "kept"});
    let own = |opened: &mut Opened| {
        let vars = opened.placement.harness.as_mut().unwrap();
        let vars = vars.env_vars.as_mut().unwrap();
        for (name, value) in keyed.as_object().unwrap() {
            vars.insert(name.clone(), value.as_str().map(str::to_owned));
        }
    };
    let none = One::of(written(), |_, opened| own(opened));
    let turn = none.starts(json!({})).await.unwrap();
    assert_eq!(turn["env"]["X_KEY"], "theirs");
    assert_eq!(turn["cred"], Value::Null);
    let theirs = json!({"account": {"name": "b", "cli": "x"}});
    assert_eq!(none.starts(theirs).await.unwrap_err(), "InvalidParams");

    let one = One::of(written(), |world, opened| {
        let at = world.at("data/hmz/providers/x/a");
        std::fs::create_dir_all(format!("{at}/home")).unwrap();
        std::fs::write(format!("{at}/home/auth.json"), "{}").unwrap();
        let said = json!({"env": {"X_TOKEN": "ours"}, "directory": at});
        opened.account = Some(account(said));
    });
    let turn = one.starts(json!({"env": {"MORE": "1"}})).await.unwrap();
    assert_eq!(turn["env"]["X_TOKEN"], "ours");
    assert_eq!(turn["env"]["MORE"], "1");
    assert_eq!(turn["env"]["HMZ_FLOW_CALLBACK"], Value::Null);
    let at = one.at("data/hmz/providers/x/a/home/auth.json");
    let maps = turn["cred"]["map"].as_array().unwrap();
    assert!(maps.iter().any(|one| one[1] == json!(at)), "{maps:?}");
}

/// Two sessions of a harness have a home each, which holds what
/// was written for its own CLI and nothing of the other's, and neither is told of the other's.
#[tokio::test]
async fn two_sessions_at_once_have_a_home_each() {
    let (one, two) = (Arc::new(Side::in_turn()), Arc::new(Side::in_turn()));
    let pair = pair(json!({}), &[("one", &one), ("two", &two)], echoes);
    let mut homes = Vec::new();
    for id in ["one", "two"] {
        let opened = pair.asks("home.open", json!({"session_id": id})).await;
        let opened = opened.unwrap();
        let text = format!("of {id}");
        let files = json!({"home": opened["home"], "files": [{"path": "c.toml", "text": text}]});
        pair.asks("home.write", files).await.unwrap();
        homes.push(opened);
    }
    assert_ne!(homes[0]["at"], homes[1]["at"]);
    let other = json!({"session_id": "one", "argv": ["sh"], "home": homes[1]["home"]});
    let refused = pair.asks("process.start", other).await;
    assert_eq!(refused.unwrap_err(), "NotFound");
    for (id, home) in ["one", "two"].iter().zip(&homes) {
        let asked = json!({"session_id": id, "argv": ["sh"], "home": home["home"]});
        pair.asks("process.start", asked).await.unwrap();
        let turn = turns(&pair.far).pop().unwrap();
        assert_eq!(turn["home"]["at"], home["at"]);
        let held = base64::Engine::encode(
            &base64::engine::general_purpose::STANDARD,
            format!("of {id}"),
        );
        assert_eq!(turn["home"]["files"], json!([["c.toml", held]]));
    }
    // None of it was written to the CLI's real home.
    let real = one.composer.get().unwrap().0.at("home/.x/c.toml");
    assert!(!Path::new(&real).exists());
}

/// What a permission keeps from being read is answered null, and is in no copy.
#[tokio::test]
async fn a_home_shows_nothing_that_may_not_be_read() {
    let kept = |world: &World| {
        std::fs::write(world.at("home/.x/config.toml"), "secret").unwrap();
        std::fs::write(world.at("home/.x/open.toml"), "open").unwrap();
        std::fs::create_dir(world.at("home/.x/all")).unwrap();
        symlink("../config.toml", world.at("home/.x/all/linked")).unwrap();
        symlink("config.toml", world.at("home/.x/named.toml")).unwrap();
    };
    let world = World::new(acme());
    let denied = world.at("home/.x/config.toml");
    kept(&world);
    let permission = json!({
        "preset": "workspace-write", "network": true,
        "granular": [{"path": denied, "access": "none"}],
    });
    let composer = world.composes(permission, |_| {});
    let side = Arc::new(Side::in_turn());
    assert!(side.composer.set((world, composer)).is_ok());
    let one = One {
        pair: pair(acme(), &[("s", &side)], echoes),
        side,
    };
    let reads = [
        "config.toml",
        "named.toml",
        "all/linked",
        "open.toml",
        "none.toml",
    ];
    let asked = json!({"session_id": "s", "reads": reads});
    let home = one.pair.asks("home.open", asked).await.unwrap();
    let files = &home["files"];
    for never in ["config.toml", "named.toml", "all/linked", "none.toml"] {
        assert!(files.as_object().unwrap().contains_key(never), "{never}");
        assert_eq!(files[never], Value::Null, "{never}");
    }
    assert_eq!(files["open.toml"], "open");

    let copies = json!([{"path": "named.toml"}, {"path": "all"}, {"path": "open.toml"}]);
    let asked = json!({"home": home["home"], "copies": copies});
    one.pair.asks("home.write", asked).await.unwrap();
    let turn = one.starts(json!({"home": home["home"]})).await.unwrap();
    // The controller copies nothing that this fence does not let be read.
    assert!(listed(&policy(&turn), "deny").contains(&one.at("home/.x/config.toml")));
    assert_eq!(turn["home"]["at"], home["at"]);
}

/// A directory that is to be there is made in the user's home where the permission lets one be
/// written there, and one that it does not is left out with no error.
#[tokio::test]
async fn a_home_makes_no_directory_its_permission_keeps() {
    let one = One::of(written(), |world, opened| {
        let held = json!([
            {"path": world.at("home/.x"), "access": "write"},
            {"path": world.at("home/.x/kept"), "access": "read"},
        ]);
        opened.permission.granular = serde_json::from_value(held).unwrap();
    });
    let asked = json!({"session_id": "s"});
    let home = one.pair.asks("home.open", asked).await.unwrap();
    let makes = json!(["kept", "kept/deep", "open", "open/deep"]);
    let asked = json!({"home": home["home"], "makes": makes});
    one.pair.asks("home.write", asked).await.unwrap();
    assert!(Path::new(&one.at("home/.x/open/deep")).is_dir());
    assert!(!Path::new(&one.at("home/.x/kept")).exists());
}

/// What is said of the work of a CLI is where that is on its machine, which the directory it is
/// given here may not say; and to one that runs there, where its programs are.
#[tokio::test]
async fn a_program_is_told_where_its_work_is_over_there() {
    for place in [Place::Mirror, Place::There] {
        let one = One::of(free(), |_, opened| {
            elsewhere(opened, "ssh://box", place);
            opened.put.far.remote_path = Some("~/work".to_owned());
            opened.put.far.target_paths = vec!["/opt/bin".to_owned(), "/opt/b in".to_owned()];
        });
        let cog = one.starts(json!({})).await.unwrap()["cog"].take();
        assert_eq!(cog["target"], "ssh://box", "{place:?}");
        assert_eq!(cog["remote-path"], "~/work", "{place:?}");
        let paths = match place {
            Place::There => json!(["/opt/bin", "/opt/b in"]),
            _ => Value::Null,
        };
        assert_eq!(cog["target-path"], paths, "{place:?}");
        // And where in its workspace it works.
        let workspace = one.at("work");
        assert_eq!(cog["workspace"], json!(workspace), "{place:?}");
        for within in ["", "/deep/er"] {
            let asked = json!({"cwd": format!("{workspace}{within}")});
            let cog = one.starts(asked).await.unwrap()["cog"].take();
            let chdir = json!(format!("{workspace}{within}"));
            assert_eq!(cog["chdir"], chdir, "{place:?}");
            assert_eq!(cog["workspace"], json!(workspace), "{place:?}");
        }
        let asked = json!({"cwd": one.at("beside")});
        let why = one.starts(asked).await.unwrap_err();
        assert_eq!(why, "InvalidParams", "{place:?}");
    }
}

/// Closing a session ends its programs and takes its homes away, and those of
/// another go on; the end of the driver's process does it for all.
#[tokio::test]
async fn nothing_is_left_of_a_session() {
    let (one, two) = (Arc::new(Side::in_turn()), Arc::new(Side::in_turn()));
    let pair = pair(json!({}), &[("one", &one), ("two", &two)], echoes);
    let mut had = Vec::new();
    for id in ["one", "two"] {
        let home = pair
            .asks("home.open", json!({"session_id": id}))
            .await
            .unwrap();
        let asked = json!({"session_id": id, "argv": ["sh"], "home": home["home"]});
        let program = pair.asks("process.start", asked).await.unwrap();
        had.push((program["process"].clone(), home["home"].clone()));
    }
    let alone = pair.asks("home.open", json!({"session_id": "one"})).await;
    alone.unwrap();

    pair.owning.programs.leaves("one").await;
    assert_eq!(pair.far.called("homes.close"), 2);
    let looks = |id: &Value| pair.asks("process.look", json!({"process": id}));
    assert_eq!(looks(&had[0].0).await.unwrap_err(), "NotFound");
    looks(&had[1].0).await.unwrap();
    for method in ["process.start", "home.open"] {
        let mut asked = json!({"session_id": "one"});
        if method == "process.start" {
            asked["argv"] = json!(["sh"]);
        }
        let refused = pair.asks(method, asked).await;
        assert_eq!(refused.unwrap_err(), "NotFound", "{method}");
    }

    pair.goes().await;
    assert_eq!(pair.far.called("homes.close"), 3);
}

/// One that starts while its session is closed is not left either.
#[tokio::test]
async fn what_starts_as_its_session_closes_is_ended() {
    let one = One::of(written(), |_, _| {});
    let kept = one.pair.far.keeps("turns.start");
    let asked = json!({"session_id": "s", "argv": ["sh"]});
    let starts = one.pair.asks("process.start", asked);
    let closes = async {
        waited("the program", || one.pair.far.called("turns.start") == 1).await;
        one.pair.owning.programs.leaves("s").await;
        kept.add_permits(1);
    };
    let (said, ()) = tokio::join!(starts, closes);
    assert_eq!(said.unwrap_err(), "Cancelled");
    waited("its end", || one.pair.far.called("turns.signal") > 0).await;
}

/// A file of the work is read as the CLI may read it, null where there is none.
#[tokio::test]
async fn a_file_of_the_work_is_read_as_its_cli_may() {
    let world = World::new(acme());
    std::fs::write(world.at("work/a.json"), "here").unwrap();
    std::fs::write(world.at("work/.env"), "secret").unwrap();
    symlink(".env", world.at("work/linked")).unwrap();
    let directory = world.at("work/b.json");
    let permission = json!({
        "preset": "workspace-write", "network": true,
        "granular": [{"path": "./.env", "access": "none"}],
    });
    let composer = world.composes(permission, |_| {});
    let side = Arc::new(Side::in_turn());
    assert!(side.composer.set((world, composer)).is_ok());
    let pair = pair(acme(), &[("s", &side)], echoes);
    let reads = |path: &str| pair.asks("work.read", json!({"session_id": "s", "path": path}));
    let bytes = |said: Value| {
        use base64::Engine;
        let said = said["data"].as_str().unwrap().to_owned();
        base64::engine::general_purpose::STANDARD
            .decode(said)
            .unwrap()
    };
    assert_eq!(bytes(reads("a.json").await.unwrap()), b"here");
    assert_eq!(reads("none").await.unwrap()["data"], Value::Null);
    for never in [".env", "linked", "../work/.env"] {
        assert_eq!(
            reads(never).await.unwrap_err(),
            "HarnessSandboxed",
            "{never}"
        );
    }
    // What is there and is no file is not as if nothing was there.
    std::fs::create_dir(directory).unwrap();
    assert_eq!(reads("b.json").await.unwrap_err(), "InvalidParams");
}

/// One of a project elsewhere is what that machine holds, and is refused where
/// that is out of reach.
#[tokio::test]
async fn a_file_of_work_elsewhere_is_read_there() {
    let side = Arc::new(Side::in_turn());
    let world = World::new(acme());
    let composer = world.composes(free(), |opened| {
        elsewhere(opened, "ssh://box", Place::There);
    });
    assert!(side.composer.set((world, composer)).is_ok());
    let pair = pair(acme(), &[("s", &side)], |asks| match asks.method.as_str() {
        "exec.start" => Does::ends(0, "there"),
        _ => Does::Echoes,
    });
    let asked = json!({"session_id": "s", "path": ".claude/settings.json"});
    let said = pair.asks("work.read", asked.clone()).await.unwrap();
    assert_eq!(said["data"], "dGhlcmU=");

    for method in ["anchors.open", "exec.start", "targets.check"] {
        let why = || Failure {
            code: Some(crate::wire::fault::code::UNAVAILABLE),
            ..Failure::new("ConnectionLost", "no route to it")
        };
        (0..8).for_each(|_| pair.far.fails(method, why()));
    }
    let refused = pair.asks("work.read", asked).await;
    assert_eq!(refused.unwrap_err(), "HarnessDropped");
}

/// REQ-HRNDRV-052: a file of Humanize's own is none of a session's under another name that it has
/// in the work or in the home of the CLI; and every other file with two names is read.
#[tokio::test]
async fn req_hrndrv_052_what_humanize_keeps_is_read_under_no_other_name() {
    for permission in [written(), free()] {
        let one = One::of(permission, |world, _| {
            std::fs::create_dir_all(world.at("config/hmz")).unwrap();
            for (kept, name) in [
                ("config/hmz/settings.toml", "settings"),
                ("data/hmz/secrets.json", "secrets"),
                ("work/own", "other"),
            ] {
                std::fs::write(world.at(kept), "held").unwrap();
                for at in ["work", "home/.x"] {
                    std::fs::hard_link(world.at(kept), world.at(&format!("{at}/{name}"))).unwrap();
                }
            }
        });
        let reads = async |name: &str| {
            let asked = json!({"session_id": "s", "path": name});
            one.pair.asks("work.read", asked).await
        };
        for name in ["settings", "secrets"] {
            assert_eq!(reads(name).await.unwrap_err(), "HarnessSandboxed", "{name}");
        }
        assert_eq!(reads("other").await.unwrap()["data"], "aGVsZA==");
        let asked = json!({"session_id": "s", "reads": ["settings", "secrets", "other"]});
        let home = one.pair.asks("home.open", asked).await.unwrap();
        let files = json!({"settings": null, "secrets": null, "other": "held"});
        assert_eq!(home["files"], files);
    }
}

/// What a session held to these rules besides is answered for each of these paths of its world: what
/// it is refused as, or what the file holds.
#[cfg(target_os = "macos")]
async fn read_in_case(
    rules: &[(&str, &str)],
    files: &[&str],
    asked: &[&'static str],
) -> Vec<(&'static str, String)> {
    let one = One::of(written(), |world, opened| {
        for file in files {
            let at = std::path::PathBuf::from(world.at(file));
            std::fs::create_dir_all(at.parent().unwrap()).unwrap();
            std::fs::write(at, "held").unwrap();
        }
        let rules = rules.iter().map(|(path, access)| {
            let path = match path.strip_prefix('/') {
                _ if path.starts_with('.') => (*path).to_owned(),
                // By the volume it is on.
                Some(path) => format!("{VOLUME}{}", world.at(path)),
                None => world.at(path),
            };
            json!({"path": path, "access": access})
        });
        opened.permission.granular = serde_json::from_value(rules.collect()).unwrap();
    });
    let mut found = Vec::new();
    for name in asked {
        let at = one.at(name);
        // The volume has it under this name.
        assert_eq!(std::fs::read_to_string(&at).unwrap(), "held", "{name}");
        let said = one
            .pair
            .asks("work.read", json!({"session_id": "s", "path": at}));
        let said = said
            .await
            .map(|said| said["data"].as_str().unwrap().to_owned());
        found.push((*name, said.unwrap_or_else(|why| why)));
    }
    found
}

/// REQ-HRNDRV-052: what Humanize keeps is refused in whatever case it is named: a file that is a
/// store itself, and one in the directory of a store.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn req_hrndrv_052_what_humanize_keeps_is_read_in_no_other_case() {
    let files = ["data/hmz/secrets.json", "data/hmz/epics/one/record"];
    let asked = [
        "data/hmz/secrets.json",
        "DATA/HMZ/Secrets.JSON",
        "data/hmz/SECRETS.json",
        "data/HMZ/Epics/one/record",
    ];
    let found = read_in_case(&[], &files, &asked).await;
    assert_eq!(found, asked.map(|one| (one, "HarnessSandboxed".to_owned())));
}

/// REQ-HRNDRV-052: and by whatever path it is asked for.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn req_hrndrv_052_what_humanize_keeps_is_read_by_no_other_path() {
    let files = ["data/hmz/secrets.json", "data/hmz/epics/one/record"];
    let one = One::of(written(), |world, _| {
        for file in files {
            let at = std::path::PathBuf::from(world.at(file));
            std::fs::create_dir_all(at.parent().unwrap()).unwrap();
            std::fs::write(at, "held").unwrap();
        }
    });
    for file in files {
        for name in others(&one.at(file)) {
            assert_eq!(std::fs::read_to_string(&name).unwrap(), "held", "{file}");
            let asked = json!({"session_id": "s", "path": name});
            let said = one.pair.asks("work.read", asked).await;
            assert_eq!(said, Err("HarnessSandboxed".to_owned()), "{file}");
        }
    }
}

/// openrpc.json, `work.read`: a file that a rule keeps is refused in whatever case it, or the rule,
/// is named.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn a_file_a_rule_keeps_is_read_in_no_other_case() {
    let files = ["work/.env", "work/own/deep/key", "work/caf\u{e9}"];
    let asked = [
        "work/.env",
        "work/.ENV",
        "WORK/.env",
        "work/own/deep/key",
        "work/OWN/deep/key",
        "work/own/Deep/KEY",
        "work/caf\u{e9}",
        "work/cafe\u{301}",
    ];
    let want = asked.map(|one| (one, "HarnessSandboxed".to_owned()));
    for rules in [
        ["./.env", "./own", "./caf\u{e9}"],
        ["./.Env", "./OWN", "./cafe\u{301}"],
        ["WORK/.env", "WORK/own", "WORK/caf\u{e9}"],
    ] {
        let found = read_in_case(&rules.map(|one| (one, "none")), &files, &asked).await;
        assert_eq!(found, want, "{rules:?}");
    }
}

/// openrpc.json, `work.read`: one that the session may read is read in whatever case it is named,
/// beneath what a rule keeps too.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn a_file_of_the_work_is_read_in_any_case() {
    let files = ["work/a.json", "work/own/open/b", "work/caf\u{e9}"];
    let asked = [
        "work/a.json",
        "work/A.json",
        "WORK/a.json",
        "work/OWN/open/b",
        "work/own/Open/B",
        "work/cafe\u{301}",
    ];
    for rules in [["./own", "./own/open"], ["./Own", "./own/OPEN"]] {
        let rules = [(rules[0], "none"), (rules[1], "read")];
        let found = read_in_case(&rules, &files, &asked).await;
        assert_eq!(
            found,
            asked.map(|one| (one, "aGVsZA==".to_owned())),
            "{rules:?}"
        );
    }
}

/// openrpc.json, `work.read`: of two rules the narrower decides, whatever each is spelled as, and
/// the later where both are of one path.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn the_narrower_rule_decides_in_any_case() {
    let files = ["home/own/a", "home/own/shut/key", "home/own/shut/open/b"];
    let refused = "HarnessSandboxed";
    let held = "aGVsZA==";
    for (rules, want) in [
        (
            vec![
                ("home", "none"),
                ("home/Own", "read"),
                ("home/own/SHUT", "none"),
            ],
            [held, refused, refused],
        ),
        (
            vec![("home/OWN/shut", "none"), ("home/own/Shut/Open", "read")],
            [held, refused, held],
        ),
        (
            vec![("home/own/shut", "none"), ("home/own/SHUT", "write")],
            [held, held, held],
        ),
        (
            vec![("home/own/shut", "none"), ("home/own/SHUT", "read")],
            [held, held, held],
        ),
        (
            vec![("home/own/SHUT", "write"), ("home/own/shut", "none")],
            [held, refused, refused],
        ),
    ] {
        let want: Vec<_> = files.into_iter().zip(want.map(str::to_owned)).collect();
        let found = read_in_case(&rules, &files, &files).await;
        assert_eq!(found, want, "{rules:?}");
    }
}

/// openrpc.json, `work.read`: rules of which each is spelled otherwise say what the same ones say
/// spelled as on disk.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn rules_spelled_otherwise_give_what_they_give_as_on_disk() {
    let files = ["home/own/a", "home/own/shut/key", "home/own/shut/open/b"];
    let shut = ["home/own/shut", "home/OWN/Shut", "/home/own/shut"];
    let open = [
        "home/own/shut/open",
        "home/own/SHUT/Open",
        "/home/own/shut/open",
    ];
    for (upper, lower) in [
        ("none", "read"),
        ("none", "write"),
        ("read", "none"),
        ("write", "none"),
    ] {
        for is_lower_last in [true, false] {
            let mut want = None;
            for (shut, open) in shut.iter().flat_map(|shut| open.map(|open| (*shut, open))) {
                let mut rules = vec![(shut, upper), (open, lower)];
                if !is_lower_last {
                    rules.reverse();
                }
                let found = read_in_case(&rules, &files, &files).await;
                let want = want.get_or_insert_with(|| found.clone());
                assert_eq!(found, *want, "{rules:?}");
            }
        }
    }
}

/// What a Mac has anything in its user's home as besides, by the volume that it is on.
#[cfg(target_os = "macos")]
const VOLUME: &str = "/System/Volumes/Data";

/// The names a Mac has for what is at a path besides that one: by its volume, by its number, and by
/// that of the directory it is in.
#[cfg(target_os = "macos")]
fn others(at: &str) -> [String; 3] {
    use std::os::unix::fs::MetadataExt;

    let numbered = |at: &Path| {
        let seen = std::fs::metadata(at).unwrap();
        format!("/.vol/{}/{}", seen.dev(), seen.ino())
    };
    let at = Path::new(at);
    let (parent, name) = (at.parent().unwrap(), at.file_name().unwrap());
    let beside = format!("{}/{}", numbered(parent), name.to_str().unwrap());
    [format!("{VOLUME}{}", at.display()), numbered(at), beside]
}

/// openrpc.json, `work.read`: a file that a rule keeps is refused by whatever path it is asked for,
/// and by whatever path the rule names it.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn a_file_a_rule_keeps_is_read_by_no_other_path() {
    use std::os::unix::fs::PermissionsExt;

    let mut found = Vec::new();
    for by in ["", VOLUME] {
        let one = One::of(written(), |world, opened| {
            std::fs::write(world.at("work/.env"), "held").unwrap();
            std::fs::create_dir(world.at("home/.x/kept")).unwrap();
            std::fs::write(world.at("home/.x/config.toml"), "held").unwrap();
            let rules = json!([
                {"path": format!("{by}{}", world.at("work/.env")), "access": "none"},
                {"path": format!("{by}{}", world.at("home/.x")), "access": "write"},
                {"path": format!("{by}{}", world.at("home/.x/config.toml")), "access": "none"},
                {"path": format!("{by}{}", world.at("home/.x/kept")), "access": "read"},
            ]);
            opened.permission.granular = serde_json::from_value(rules).unwrap();
        });
        let plain = one.at("work/.env");
        let names = others(&plain);
        for (how, name) in ["plain", "volume", "number", "beside"]
            .into_iter()
            .zip([plain].into_iter().chain(names))
        {
            assert_eq!(std::fs::read_to_string(&name).unwrap(), "held", "{how}");
            let asked = json!({"session_id": "s", "path": name});
            let said = one.pair.asks("work.read", asked).await;
            found.push((by, how, said.is_ok()));
        }
        // By the number of a directory that nobody may look into, nothing says what it is.
        let closed = std::path::PathBuf::from(one.at("work/closed"));
        let opens = |mode| std::fs::set_permissions(&closed, std::fs::Permissions::from_mode(mode));
        std::fs::create_dir(&closed).unwrap();
        let [_, number, _] = others(closed.to_str().unwrap());
        opens(0o000).unwrap();
        let asked = json!({"session_id": "s", "path": format!("{number}/a")});
        let said = one.pair.asks("work.read", asked).await;
        opens(0o700).unwrap();
        assert_eq!(said, Err("HarnessSandboxed".to_owned()));
        let asked = json!({"session_id": "s", "reads": ["config.toml"]});
        let home = one.pair.asks("home.open", asked).await.unwrap();
        found.push((by, "reads", !home["files"]["config.toml"].is_null()));
        let asked = json!({"home": home["home"], "makes": ["kept/one"]});
        one.pair.asks("home.write", asked).await.unwrap();
        found.push((by, "makes", Path::new(&one.at("home/.x/kept/one")).exists()));
    }
    let want =
        |by| ["plain", "volume", "number", "beside", "reads", "makes"].map(|how| (by, how, false));
    assert_eq!(found, [want(""), want(VOLUME)].concat());
}

/// openrpc.json, `work.read`: a rule that says a directory by its number holds what is in it, where
/// that may be gone through and not listed too.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn a_rule_by_a_number_holds_a_directory_that_is_not_listed() {
    use std::os::unix::fs::PermissionsExt;

    for by_number in [false, true] {
        let one = One::of(written(), |world, opened| {
            let drop = world.at("work/drop");
            std::fs::create_dir(&drop).unwrap();
            std::fs::write(world.at("work/drop/a"), "held").unwrap();
            std::fs::write(world.at("work/beside"), "held").unwrap();
            std::fs::set_permissions(&drop, std::fs::Permissions::from_mode(0o311)).unwrap();
            let [_, number, _] = others(&drop);
            let rule = if by_number {
                number
            } else {
                drop.to_uppercase()
            };
            opened.permission.granular =
                serde_json::from_value(json!([{"path": rule, "access": "none"}])).unwrap();
        });
        let drop = one.at("work/drop");
        let [volume, number, beside] = others(&drop);
        for at in [drop.clone(), volume, number, beside] {
            let asked = json!({"session_id": "s", "path": format!("{at}/a")});
            let said = one.pair.asks("work.read", asked).await;
            assert_eq!(said, Err("HarnessSandboxed".to_owned()), "{by_number}");
        }
        // And that alone: what is beside it is read by each of its names.
        let beside = one.at("work/beside");
        for at in others(&beside).into_iter().chain([beside]) {
            let asked = json!({"session_id": "s", "path": at});
            let said = one.pair.asks("work.read", asked).await.unwrap();
            assert_eq!(said["data"], "aGVsZA==", "{by_number}");
        }
        std::fs::set_permissions(&drop, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
}

/// REQ-HRNDRV-052: nothing that a program needs, or is answered from, names what Humanize keeps by
/// another name; nor by a link, in a directory that is said by its number.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn req_hrndrv_052_nothing_needed_names_what_humanize_keeps_by_another_name() {
    let one = One::of(written(), |world, _| {
        std::fs::create_dir_all(world.at("data/hmz")).unwrap();
        std::fs::write(world.at("data/hmz/secrets.json"), "held").unwrap();
        std::fs::write(world.at("work/free"), "held").unwrap();
        symlink("../data/hmz/secrets.json", world.at("work/link")).unwrap();
    });
    let kept = one.at("data/hmz/secrets.json");
    let [_, number, _] = others(&one.at("work"));
    let mut names = others(&kept).to_vec();
    names.extend([kept.to_uppercase(), format!("{number}/link")]);
    for name in names {
        for needs in [
            json!({"needs": {"read": [name], "write": []}}),
            json!({"needs": {"read": [], "write": [name]}}),
            json!({"answered": [[name, one.at("work/free")]]}),
        ] {
            let said = one.starts(needs.clone()).await.unwrap_err();
            assert_eq!(said, "HarnessSandboxed", "{needs}");
        }
    }
    let free = json!({"needs": {"read": [one.at("work/FREE")], "write": []}});
    one.starts(free).await.unwrap();
}

/// openrpc.json, `home.open`: the same of what a driver asks for of a home, and of the directories
/// it has made in the user's.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn a_home_is_judged_in_any_case() {
    let mut found = Vec::new();
    for (denied, kept) in [("config.toml", "kept"), ("CONFIG.toml", "KEPT")] {
        let one = One::of(written(), |world, opened| {
            std::fs::write(world.at("home/.x/config.toml"), "secret").unwrap();
            std::fs::write(world.at("home/.x/open.toml"), "open").unwrap();
            std::fs::create_dir(world.at("home/.x/kept")).unwrap();
            let held = json!([
                {"path": world.at("home/.x"), "access": "write"},
                {"path": world.at(&format!("home/.x/{kept}")), "access": "read"},
                {"path": world.at(&format!("home/.x/{denied}")), "access": "none"},
                {"path": world.at("home/.x/Unmade"), "access": "read"},
            ]);
            opened.permission.granular = serde_json::from_value(held).unwrap();
        });
        for name in ["config.toml", "Config.toml", "open.toml", "OPEN.toml"] {
            let asked = json!({"session_id": "s", "reads": [name]});
            let said = one.pair.asks("home.open", asked).await;
            let said = said.map_or_else(Value::from, |said| said["files"][name].clone());
            found.push((denied, name, said));
        }
        let home = one.pair.asks("home.open", json!({"session_id": "s"}));
        let home = home.await.unwrap();
        for name in ["kept/one", "Kept/two", "unmade/one", "other/one"] {
            let asked = json!({"home": home["home"], "makes": [name]});
            one.pair.asks("home.write", asked).await.unwrap();
            let is_made = Path::new(&one.at(&format!("home/.x/{name}"))).is_dir();
            found.push((denied, name, is_made.into()));
        }
    }
    let want = |denied| {
        [
            (denied, "config.toml", Value::Null),
            (denied, "Config.toml", Value::Null),
            (denied, "open.toml", "open".into()),
            (denied, "OPEN.toml", "open".into()),
            (denied, "kept/one", false.into()),
            (denied, "Kept/two", false.into()),
            (denied, "unmade/one", false.into()),
            (denied, "other/one", true.into()),
        ]
    };
    assert_eq!(found, [want("config.toml"), want("CONFIG.toml")].concat());
}

/// A program that is not there is said not to be installed, and what one names no
/// session for runs on this machine.
#[tokio::test]
async fn a_program_is_started_where_its_session_is_placed() {
    let one = One::of(written(), |_, _| {});
    let turn = one.starts(json!({})).await.unwrap();
    assert_eq!(turn["cwd"], one.at("work"));
    assert_eq!(turn["cog"], Value::Null);
    let missing = json!({"argv": ["no-such-program"]});
    assert_eq!(
        one.starts(missing).await.unwrap_err(),
        "HarnessNotInstalled"
    );

    let there = One::of(free(), |_, opened| {
        elsewhere(opened, "ssh://box", Place::There);
    });
    let turn = there.starts(json!({})).await.unwrap();
    assert_eq!(turn["cog"]["target"], "ssh://box");
    assert_eq!(turn["cog"]["native"], true);
    let _ = started(&there.pair, "s").await;
}

/// What the placement of a session has its CLI be started with, None for a variable it is to be
/// started without.
fn sets(opened: &mut Opened, name: &str, value: Option<&str>) {
    let harness = opened.placement.harness.as_mut().unwrap();
    let all = harness.env_vars.get_or_insert_default();
    all.insert(name.to_owned(), value.map(str::to_owned));
}

/// REQ-HRNDRV-050: a variable that a flow sets opens no host to a session without a
/// network, as one of its account does.
#[tokio::test]
async fn req_hrndrv_050_a_variable_of_a_flow_opens_no_host() {
    let offline = json!({"preset": "workspace-write", "network": false});
    let routed = |opened: &mut Opened| {
        let mut profile = (*opened.profile).clone();
        profile.endpoint = Some("X_BASE_URL".to_owned());
        opened.profile = Arc::new(profile);
    };
    let flow = One::of(offline.clone(), |_, opened| {
        routed(opened);
        sets(opened, "X_BASE_URL", Some("https://flow.test/v1"));
    });
    let turn = flow.starts(json!({})).await.unwrap();
    assert_eq!(turn["env"]["X_BASE_URL"], "https://flow.test/v1");
    let hosts = listed(&policy(&turn), "hosts");
    assert!(
        !hosts.iter().any(|one| one.contains("flow.test")),
        "{hosts:?}"
    );

    let own = One::of(offline, |_, opened| {
        routed(opened);
        let env = json!({"X_BASE_URL": "https://account.test/v1"});
        opened.account = Some(account(json!({ "env": env })));
    });
    let turn = own.starts(json!({})).await.unwrap();
    let hosts = listed(&policy(&turn), "hosts");
    assert!(
        hosts.iter().any(|one| one.contains("account.test")),
        "{hosts:?}"
    );
}

/// REQ-DAEMON-102: on another machine too, what its placement takes away is not there, and what it
/// sets is not taken away with what the account hushes.
#[tokio::test]
async fn req_daemon_102_a_placement_has_its_say_on_another_machine() {
    for is_signed_in in [false, true] {
        let one = One::of(written(), |_, opened| {
            elsewhere(opened, "ssh://box", Place::There);
            sets(opened, "X_GONE", None);
            sets(opened, "X_KEY", Some("the flow's"));
            if is_signed_in {
                opened.account = Some(account(json!({"env": {"X_TOKEN": "ours"}})));
            }
        });
        let turn = one.starts(json!({})).await.unwrap();
        assert_eq!(listed(&turn["cog"], "hush"), ["X_GONE"], "{is_signed_in}");
    }
}

/// A home is made for no program that the CLI's own sandbox holds where the
/// permission keeps something of the user's from it, as nothing would judge what is copied.
#[tokio::test]
async fn a_native_program_has_no_home_of_what_is_kept_from_it() {
    let chosen: &Value = Box::leak(Box::new(json!({"sandbox": {"native": ["x"]}})));
    for (access, said) in [("none", Err("HarnessSandboxed")), ("write", Ok(()))] {
        let one = One::of(written(), |world, opened| {
            opened.settings = chosen;
            let path = world.at("home/.x/config.toml");
            std::fs::write(&path, "theirs").unwrap();
            let own = json!([{"path": path, "access": access}]);
            opened.permission.granular = serde_json::from_value(own).unwrap();
        });
        let home = one.pair.asks("home.open", json!({"session_id": "s"})).await;
        let home = home.unwrap()["home"].clone();
        let ran = one.starts(json!({"native": true, "home": home})).await;
        assert_eq!(ran.map(drop), said.map_err(str::to_owned), "{access}");
        // With none, that sandbox is chosen as before.
        assert!(one.starts(json!({"native": true})).await.is_ok());
    }
}

/// Nor where the permission keeps it beneath what it keeps besides.
#[cfg(not(target_os = "macos"))]
#[tokio::test]
async fn a_native_program_has_no_home_of_what_is_kept_twice_from_it() {
    has_no_home_of_what_is_kept_twice().await;
}

/// The same on a Mac, by what the system says of each path.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn a_native_program_has_no_home_of_what_is_kept_twice_from_it_on_a_mac() {
    has_no_home_of_what_is_kept_twice().await;
}

async fn has_no_home_of_what_is_kept_twice() {
    let chosen: &Value = Box::leak(Box::new(json!({"sandbox": {"native": ["x"]}})));
    for (is_kept, said) in [(true, Err("HarnessSandboxed")), (false, Ok(()))] {
        let one = One::of(written(), |world, opened| {
            opened.settings = chosen;
            std::fs::write(world.at("home/.x/config.toml"), "theirs").unwrap();
            let mut kept = vec![json!({"path": world.at("home"), "access": "none"})];
            if is_kept {
                kept.push(json!({"path": world.at("home/.x/config.toml"), "access": "none"}));
            }
            opened.permission.granular = serde_json::from_value(json!(kept)).unwrap();
        });
        let home = one.pair.asks("home.open", json!({"session_id": "s"})).await;
        let home = home.unwrap()["home"].clone();
        let ran = one.starts(json!({"native": true, "home": home})).await;
        assert_eq!(ran.map(drop), said.map_err(str::to_owned), "{is_kept}");
    }
}

/// Nor where the permission says that otherwise than as on disk.
#[cfg(target_os = "macos")]
#[tokio::test]
async fn a_native_program_has_no_home_of_what_is_kept_from_it_in_any_case() {
    let chosen: &Value = Box::leak(Box::new(json!({"sandbox": {"native": ["x"]}})));
    for (by, name) in [("", "HOME/.X/config.toml"), (VOLUME, "home/.x/config.toml")] {
        let one = One::of(written(), |world, opened| {
            opened.settings = chosen;
            std::fs::write(world.at("home/.x/config.toml"), "theirs").unwrap();
            let own = json!([{"path": format!("{by}{}", world.at(name)), "access": "none"}]);
            opened.permission.granular = serde_json::from_value(own).unwrap();
        });
        let home = one.pair.asks("home.open", json!({"session_id": "s"})).await;
        let home = home.unwrap()["home"].clone();
        let ran = one.starts(json!({"native": true, "home": home})).await;
        let refused = Err("HarnessSandboxed".to_owned());
        assert_eq!(ran.map(drop), refused, "{name}");
    }
}

/// One that works at `/` of another machine is let go only where its rules come to
/// nothing there, whoever its user is.
#[tokio::test]
async fn a_session_at_the_root_elsewhere_is_held() {
    let rules = |all: &[(&str, &str)]| {
        let all = all
            .iter()
            .map(|(path, access)| json!({"path": path, "access": access}));
        json!({"preset": "read-only", "network": true, "granular": Vec::from_iter(all)})
    };
    for (permission, is_held) in [
        (rules(&[("~", "write")]), true),
        (rules(&[(".", "write")]), false),
        (rules(&[(".", "write"), ("~/.ssh", "none")]), true),
    ] {
        let one = One::of(permission.clone(), |_, opened| {
            opened.placement.workdir = "/".to_owned();
            elsewhere(opened, "ssh://box", Place::There);
        });
        let turn = one.starts(json!({})).await.unwrap();
        assert_eq!(turn["cog"]["fence"].is_string(), is_held, "{permission}");
    }
}

/// What a CLI is made of on another machine is kept by its name there, whatever this one would take
/// for that: a rule on the same in another case is of another directory, as is a sign-in in one.
#[cfg(not(target_os = "macos"))]
#[test]
fn a_program_of_another_machine_is_kept_by_its_name_there() {
    use crate::harness::composing::judged::told::{Disk, put};

    let _told = put(Disk::new("/".into(), Some(true)));
    keeps_a_program_by_its_name_there();
}

/// The same on a Mac, which would take the two for one by itself.
#[cfg(target_os = "macos")]
#[test]
fn a_program_of_another_machine_is_kept_by_its_name_there_on_a_mac() {
    keeps_a_program_by_its_name_there();
}

fn keeps_a_program_by_its_name_there() {
    let world = World::new(json!({"creds": ["~/.X/auth.json"]}));
    let home = Machine::known().home.unwrap();
    let said = |name: &str| home.join(name).to_str().unwrap().to_owned();
    let own = Own {
        state: vec![home.join(".x")],
        anywhere: vec![home.join(".x/packages"), home.join(".more/packages")],
        ..Own::default()
    };
    let needs = Needs {
        write: Some(vec![said(".more")]),
        ..Needs::default()
    };
    for (rules, is_kept) in [(["~/.X", "~/.More"], true), (["~/.x", "~/.more"], false)] {
        let ruled = rules.map(|path| json!({"path": path, "access": "write"}));
        let permission = json!({
            "preset": "workspace-write", "network": true, "granular": ruled,
        });
        let composer = world.composes(permission, |opened| {
            elsewhere(opened, "ssh://box", Place::There);
        });
        let wants = Wants {
            needs: &needs,
            answered: &[],
            installed: None,
            native: false,
        };
        let fence = composer.draws(&own, &wants, None).unwrap().unwrap();
        for name in [".x/packages", ".more/packages"] {
            let is = fence.keep.contains(&said(name));
            assert_eq!(is, is_kept, "{name} by {rules:?}: {:?}", fence.keep);
        }
        let creds = said(".X/auth.json");
        assert!(fence.write.contains(&creds), "{:?}", fence.write);
    }
}
