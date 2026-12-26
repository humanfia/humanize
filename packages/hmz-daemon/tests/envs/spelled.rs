//! What an `-e` may name, held to what its driver takes before anything of it is asked.

use std::fs;

use hmz_daemon::seam::reach::Envs;
use serde_json::{Value, json};

use crate::home::{Home, need, soon};

/// Has a driver take no machine but a saved one.
fn bares(home: &Home, id: &str, address: Option<&str>) {
    let manifest = home.installs(id).join("hmz.toml");
    let said = fs::read_to_string(&manifest).unwrap();
    let said = said.replace("here-default = true", "here-default = false");
    let taken = address.map_or(String::new(), |one| format!("address = {one:?}"));
    let said = said.replace("address = \"[a-z]+\"", &taken);
    fs::write(&manifest, said).unwrap();
}

/// Each refusal is worded as the one of `hmz run -e`.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_its_driver_does_not_take_is_refused() {
    let home = Home::new("[runtimes.double.a]\n[runtimes.bare.a]\n");
    bares(&home, "bare", None);
    bares(&home, "host", Some("[a-z]+(?::[0-9]+)?"));
    let work = home.work();
    let w = work.display();
    let unnamed = "/<workdir> may be left off only for a runtime saved with one";
    let unnamed = format!("expected <role>=<driver>[@<provider>][/<workdir>]; {unnamed}");
    let no_address = "bare takes no machine nobody saved; bare@<name> names a bare runtime saved \
                      on the runtimes page of /settings";
    let nothing = "has nothing on this machine; name a runtime saved for it: write";
    let host = "for one not saved";

    for (spec, why) in [
        (
            format!("local@gpubox{w}"),
            format!("local takes no provider; write env=local{w}"),
        ),
        (
            format!("local@[me@host]{w}"),
            format!("local takes no provider; write env=local{w}"),
        ),
        (
            format!("double@{w}"),
            format!("an @ is written only before a provider; write env=double{w}"),
        ),
        (
            format!("double@no[rth{w}"),
            "expected <role>=<driver>[@<provider>][/<workdir>]".to_owned(),
        ),
        ("local".to_owned(), unnamed.clone()),
        ("double".to_owned(), unnamed.clone()),
        ("double@a".to_owned(), unnamed.clone()),
        ("double@[north]".to_owned(), unnamed.clone()),
        (
            format!("double@[-x]{w}"),
            "'-x' is not an address double takes in brackets".to_owned(),
        ),
        (
            format!("host@[box:x]{w}"),
            "'box:x' is not an address host takes in brackets".to_owned(),
        ),
        (format!("bare@[box]{w}"), no_address.to_owned()),
        (
            format!("bare{w}"),
            format!("bare {nothing} env=bare@<name>{w}"),
        ),
        (
            "host".to_owned(),
            format!(
                "host {nothing} env=host@<name>/<workdir>, or host@[<address>]/<workdir> {host}"
            ),
        ),
    ] {
        let refused = home.refuses(&spec).await;

        assert_eq!(refused.code, Some(400), "{spec}: {refused}");
        assert_eq!(refused.message, format!("-e 'env={spec}': {why}"));
    }
    for id in ["double", "bare", "host"] {
        assert_eq!(home.heard_by(id), [] as [Value; 0]);
    }
}

/// The first `@` of a directory's name is no machine's.
#[tokio::test(flavor = "multi_thread")]
async fn a_directory_may_have_an_at_sign_in_its_name() {
    let home = Home::new("");
    let repo = home.work().join("repo@v2");
    fs::create_dir(&repo).unwrap();

    for driver in ["local", "double", "double@[north]"] {
        let spec = format!("{driver}{}", repo.display());
        let env = soon(home.envs.open(&spec)).await.unwrap();

        assert_eq!(env.workdir(), repo.to_str().unwrap());
    }
}

/// The pattern is Python's, and not every one of those is one here.
#[tokio::test(flavor = "multi_thread")]
async fn an_address_no_pattern_here_can_hold_is_for_the_driver_to_judge() {
    let home = Home::new("");
    let manifest = home.driver("double").join("hmz.toml");
    let said = fs::read_to_string(&manifest).unwrap();
    fs::write(&manifest, said.replace("[a-z]+", "(?!-)[a-z]+")).unwrap();

    let env = soon(home.envs.open(&home.spec("[north]"))).await.unwrap();

    assert_eq!(env.provider(), "[north]");
    assert_eq!(home.heard("env.address"), [json!({"address": "north"})]);
}

#[tokio::test(flavor = "multi_thread")]
async fn a_workdir_left_off_is_the_one_its_machine_was_saved_with() {
    let home = Home::new("");
    let work = home.work();
    let saved = format!("[runtimes.double.a]\nworkdir = {work:?}\n");
    fs::write(home.places.settings_toml(), saved).unwrap();

    let env = soon(home.envs.open("double@a")).await.unwrap();

    assert_eq!(env.workdir(), work.to_str().unwrap());
    let there = format!("double@[ north ]{}", work.display());
    let env = soon(home.envs.open(&there)).await.unwrap();
    assert_eq!(env.provider(), "[north]");
    assert_eq!(home.heard("env.address"), [json!({"address": "north"})]);
}

/// One that cannot be read is not opened, rather than opened without what it falls back to. No
/// machine falls back to the one this runs on.
#[tokio::test(flavor = "multi_thread")]
async fn a_machine_that_cannot_be_read_is_not_opened() {
    for wrong in [
        "fallback = [\"local:x\"]",
        "fallback = [\"double:b\", \"double:b\"]",
        "fallback = [\"double:a\"]",
        "fallback = [\"double\"]",
        "workdir = \"beside\"",
    ] {
        let refuses = "does = \"refuse\"\nkind = \"ResourceUnmet\"\nwhy = \"none is left\"";
        let saved = format!("[runtimes.double.a]\n{refuses}\n{wrong}\n[runtimes.double.b]\n");
        let home = Home::new(&saved);

        let (spec, worker) = (home.spec("a"), need("worker"));
        let opened = soon(home.envs.open_for(&spec, &worker, &|_, _| ())).await;

        let why = opened.err().expect("it is refused");
        let said = format!(
            "the double runtime 'a' cannot be read; fix or remove it: runtimes.double.a in {}",
            home.places.settings_toml().display()
        );
        assert_eq!((why.kind.as_str(), why.message), ("EnvUnavailable", said));
        assert_eq!(home.heard("env.open"), [] as [Value; 0], "{wrong}");
    }
}

/// As one does that somebody is in the middle of editing.
#[tokio::test(flavor = "multi_thread")]
async fn settings_that_cannot_be_read_save_no_machine_and_keep_nothing_from_being_opened() {
    let home = Home::new("[runtimes.double.a\n");
    let work = home.work();

    for driver in ["local", "double", "double@[north]"] {
        let spec = format!("{driver}{}", work.display());
        let env = soon(home.envs.open(&spec)).await.unwrap();

        assert_eq!(env.workdir(), work.to_str().unwrap());
    }
    let why = home.refuses(&home.spec("a")).await;
    assert_eq!(why.code, Some(400));
}
