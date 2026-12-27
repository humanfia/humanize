//! The repositories somebody else than the user named: a flow that runs, a project, and the author
//! of a driver.

use std::path::PathBuf;

use serde_json::{Value, json};

use super::common::flows::leaves;
use super::refs::hosts;
use super::{
    ANSWERS, EVERY, GITHUB, HOMES, Home, Host, NEVER, NOWHERE, RpcClient, SETTINGS, VERSE, WHOSE,
    commits, driver, flow, put, refers, runnable, wrong,
};

/// A user who signs in by a program that answers any question alone, the host of what they name,
/// `team.example`, and the one that only somebody else does, `elsewhere.example`.
fn signs_in() -> (Home, Host, Host) {
    let mut home = Home::new();
    let (team, other, stands) = hosts(&home);
    put(&home.env.config.join("git/config"), &stands);
    let says = home.at("says");
    runnable(&says, "#!/bin/sh\necho token\n");
    home.given = [team.trusted()].into();
    for name in ["GIT_ASKPASS", "SSH_ASKPASS"] {
        home.given.insert(name.into(), says.display().to_string());
    }
    for (name, value) in SETTINGS {
        home.given.insert(name.into(), value.into());
    }
    (home, team, other)
}

/// A project whose `.hmz/flows` names a flowverse.
fn project(home: &Home, name: &str, url: &str) -> PathBuf {
    let at = home.at("project");
    refers(&at.join(".hmz/flows").join(name), "flowverse", url);
    at
}

/// That a call was refused, and that the host it had asked was told no sign-in.
fn is_refused(said: &Value, other: &Host) {
    assert_eq!(said["error"]["code"], 400, "{said}");
    is_told_nothing(other);
}

fn is_told_nothing(other: &Host) {
    let (signs, asked) = other.hears();
    assert_eq!(signs, [""; 0]);
    assert!(!asked.is_empty(), "nothing is asked of it");
}

/// Has the flow that runs call another.
fn calls(home: &Home, client: &mut RpcClient, of: &str) -> Vec<Value> {
    put(&home.env.workspace.join("tasked/calls"), of);
    home.hears(client, &[])
}

/// REQ-DAEMON-070 (A flow that another flow calls), REQ-DAEMON-052: what a flow calls is not signed
/// in to by what answers any question, and the same named by the user is.
#[test]
fn req_daemon_070_a_flow_that_another_calls_is_not_the_users() {
    let (home, _team, other) = signs_in();
    let (_daemon, mut client) = home.starts();
    let url = "git+https://elsewhere.example/named";
    let told = calls(&home, &mut client, url);
    let ended = told.last().unwrap();
    assert_ne!(ended["how"], "done", "{ended}");
    let told = json!(told).to_string();
    assert!(
        told.contains("https://elsewhere.example/named could not be"),
        "{told}"
    );
    is_told_nothing(&other);
    let workspace = &home.env.workspace;
    let sub = client.does("epic.attach", json!({ "workspace": workspace }))["sub"].clone();
    let start = json!({ "sub": sub, "flow": url, "task": "x", "agents": {} });
    client.call("epic.start", start);
    leaves(&home.env, &mut client);
    assert!(!other.heard().is_empty(), "the user names it");
    // Nor once the user has named it.
    let told = calls(&home, &mut client, url);
    assert_ne!(told.last().unwrap()["how"], "done");
    is_told_nothing(&other);
}

/// REQ-DAEMON-070 (A private flow that another flow calls): a helper of the user's signs in to it.
#[test]
fn req_daemon_070_a_private_flow_that_another_calls_runs_by_a_saved_sign_in() {
    let mut home = Home::new();
    let (team, other, stands) = hosts(&home);
    let helper = home.at("helper");
    runnable(&helper, "#!/bin/sh\necho username=x\necho password=token\n");
    let helps = format!("[credential]\n\thelper = {}\n", helper.display());
    let at = home.env.config.join("git/config");
    put(&at, &format!("{stands}{helps}"));
    home.given = [team.trusted()].into();
    let (_daemon, mut client) = home.starts();
    let url = "git+https://elsewhere.example/named";
    let told = calls(&home, &mut client, url);
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    assert!(!other.heard().is_empty());
}

/// REQ-DAEMON-070 (The refs of a flowverse that a project names): one in a directory is no more the
/// user's than the project is.
#[test]
fn req_daemon_070_the_refs_of_a_projects_flowverse_are_not_the_users() {
    let (home, _team, other) = signs_in();
    let (_daemon, mut client) = home.starts();
    let near = home.at("project/near");
    put(&near.join("hmz.toml"), VERSE);
    for (id, at) in [("tagged", ""), ("named", "@v1.0.0")] {
        let url = format!("git+https://elsewhere.example/{id}{at}");
        refers(&near.join(id), "flow", &url);
        let url = format!("git+https://elsewhere.example/{id}-env{at}");
        refers(&near.join(format!("{id}-env")), "env-driver", &url);
    }
    let project = project(&home, "near", "../../../near");
    let listed = json!({ "workspace": project, "name": "near" });
    let listed = client.does("flowverses.get", listed);
    is_told_nothing(&other);
    let skipped = listed["skipped"].to_string();
    for id in ["tagged", "tagged-env"] {
        let why = format!("elsewhere.example/{id}: ");
        assert!(skipped.contains(&why), "{id}: {skipped}");
    }
    let said = json!({ "workspace": project, "flow": "@near/named" });
    is_refused(&client.call("flowverses.install", said), &other);
    let said = json!({ "workspace": project, "flow": "@near/tagged" });
    let said = client.call("flowverses.install", said);
    assert_eq!(said["error"]["code"], 400, "{said}");
    assert_eq!(other.heard(), [""; 0]);
    // The user who names the same is asked.
    let mine = json!({ "url": near, "name": "mine" });
    client.does("flowverses.add", mine);
    client.does("flowverses.install", json!({ "flow": "@mine/named" }));
    assert!(!other.heard().is_empty());
}

/// REQ-DAEMON-070 (A driver behind a ref): the repository the user names is signed in to, and not
/// the one it leads to; what a ref in a directory of theirs leads to is the user's.
#[test]
fn req_daemon_070_a_driver_behind_a_ref_is_not_the_users() {
    let (home, team, other) = signs_in();
    let leads = home.at("srv/driver");
    refers(
        &leads,
        "env-driver",
        "git+https://elsewhere.example/named-env",
    );
    commits(&leads);
    let (_daemon, mut client) = home.starts();
    let source = json!({ "source": "git+https://team.example/driver" });
    let said = client.call("envdrivers.install", source);
    assert!(!team.heard().is_empty());
    is_refused(&said, &other);
    let installed = home.env.data.join("hmz/envdrivers/named-env");
    assert!(!installed.exists());
    client.does("envdrivers.install", json!({ "source": leads }));
    assert!(installed.exists() && !other.heard().is_empty());
}

/// REQ-DAEMON-070 (A flowverse at a URL that a project names, A flowverse that both name).
#[test]
fn req_daemon_070_a_flowverse_at_a_url_a_project_names_is_not_the_users() {
    let (home, _team, other) = signs_in();
    let theirs = home.at("elsewhere/flows");
    put(&theirs.join("hmz.toml"), VERSE);
    commits(&theirs);
    let url = "git+https://elsewhere.example/flows";
    let (_daemon, mut client) = home.starts();
    client.does("flowverses.add", json!({ "url": url, "name": "team" }));
    assert!(!other.heard().is_empty(), "the user names it");
    let project = project(&home, "team", url);
    refers(&project.join(".hmz/flows/near"), "flowverse", url);
    let fetch = |name: &str| json!({ "workspace": project, "name": name });
    is_refused(&client.call("flowverses.fetch", fetch("near")), &other);
    client.does("flowverses.fetch", fetch("team"));
    assert!(!other.heard().is_empty(), "the user names it too");
    // What was fetched for the user is taken on as theirs no more once only the project names it.
    std::fs::remove_dir_all(home.env.data.join("hmz/flows/team")).unwrap();
    is_refused(&client.call("flowverses.fetch", fetch("team")), &other);
}

/// REQ-DAEMON-070 and `effects.yaml`, `env.read`: each git that is started for what somebody else
/// named is told what one for a skill is, by the host.
#[test]
fn req_daemon_070_a_git_for_what_somebody_else_named_is_told_by_its_host() {
    let mut home = Home::new();
    home.listens();
    for name in [&EVERY[..], &GITHUB, &ANSWERS, &WHOSE, &NEVER].concat() {
        home.given.insert(name.into(), format!("/of/{name}"));
    }
    for (name, value) in SETTINGS {
        home.given.insert(name.into(), value.into());
    }
    // The host is this one, whichever is named: what git would have run there is run here.
    let ssh = "#!/bin/sh\nfor asked; do :; done\nexec sh -c \"$asked\"\n";
    runnable(&home.at("ssh"), ssh);
    put(&home.at("gitconfig"), NOWHERE);
    for (name, at) in [
        ("GIT_SSH_COMMAND", home.at("ssh")),
        ("GIT_CONFIG_GLOBAL", home.at("gitconfig")),
        ("XDG_CACHE_HOME", home.at("cache")),
        ("XDG_RUNTIME_DIR", home.env.runtime().to_owned()),
    ] {
        home.given.insert(name.into(), at.display().to_string());
    }
    let hosts = [
        ("elsewhere", "ssh://git@host.example", false),
        ("github", "ssh://git@github.com", true),
    ];
    for (name, ..) in hosts {
        let at = |kind: &str| home.at("srv").join(format!("{name}-{kind}"));
        flow(&at("flow"), &format!("{name}-flow"), &[]);
        driver(&at("env"), &format!("{name}-env"));
        put(&at("verse").join("hmz.toml"), VERSE);
        for kind in ["flow", "env", "verse"] {
            commits(&at(kind));
        }
    }
    let (_daemon, mut client) = home.starts();
    for (name, host, is_github) in hosts {
        let url = |kind: &str| {
            let at = home.at("srv").join(format!("{name}-{kind}"));
            format!("git+{host}{}", at.display())
        };
        let checks = |kind: &str, asks: &[&str]| {
            let there = format!("/srv/{name}-{kind}");
            let is_of = |asked: &str| {
                asked.contains(&there)
                    || [" fetch ", " reset "].iter().any(|one| asked.contains(one))
            };
            let told = home.told();
            let all: Vec<_> = told.iter().filter(|one| is_of(&one.asked)).collect();
            for ask in asks {
                let is_asked = all.iter().any(|one| one.asked.contains(ask));
                assert!(is_asked, "git was not asked to{ask}of {name}-{kind}");
            }
            for one in all {
                let github: &[&str] = if is_github { &GITHUB } else { &[] };
                let wrong = wrong(one, &home.given, &[&EVERY, &HOMES, github]);
                assert_eq!(wrong, [""; 0], "git {}", one.asked);
                let asked = &one.asked;
                assert!(asked.starts_with("-c core.askPass= "), "git {asked}");
            }
        };
        let project = project(&home, name, &url("verse"));
        let fetch = json!({ "workspace": project, "name": name });
        home.told();
        client.does("flowverses.fetch", fetch.clone());
        checks("verse", &[" clone "]);
        client.does("flowverses.fetch", fetch);
        checks("verse", &[" fetch ", " reset "]);
        let leads = home.at("srv").join(format!("{name}-leads"));
        refers(&leads, "env-driver", &url("env"));
        commits(&leads);
        client.does("envdrivers.install", json!({ "source": url("leads") }));
        checks("env", &[" ls-remote ", " clone "]);
        let told = calls(&home, &mut client, &url("flow"));
        assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
        checks("flow", &[" ls-remote ", " clone "]);
    }
}
