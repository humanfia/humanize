//! The repositories somebody else than the user named: a flow that runs, a project, and the author
//! of a driver.

use std::path::{Path, PathBuf};

use serde_json::{Value, json};

use super::common::flows::leaves;
use super::common::pythons::hosting;
use super::refs::{WITHHELD, hosts};
use super::{
    ANSWERS, BY_SSH, EVERY, GITHUB, HOMES, Home, Host, NEVER, NOWHERE, RpcClient, SETTINGS, VERSE,
    WHOSE, commits, driver, flow, put, refers, script, wrong,
};

/// A user who signs in by a program that answers any question alone, the host of what they name,
/// `team.example`, and the one that only somebody else does, `elsewhere.example`.
pub fn signs_in() -> (Home, Host, Host) {
    let mut home = Home::new();
    let (team, other, stands) = hosts(&home);
    put(&home.env.config.join("git/config"), &stands);
    let says = home.at("says");
    script(&says, "echo token\n");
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

/// That a call was refused, saying what git was not given, and that the host it had asked was told
/// no sign-in.
fn is_refused(said: &Value, other: &Host) {
    assert_eq!(said["error"]["code"], 400, "{said}");
    let why = said["error"]["message"].as_str().unwrap();
    assert!(why.ends_with(WITHHELD), "{why}");
    is_told_nothing(other);
}

pub fn is_told_nothing(other: &Host) {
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
        told.contains("https://elsewhere.example/named could not be") && told.contains(WITHHELD),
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
    script(&helper, "echo username=x\necho password=token\n");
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
    let ssh = "for asked; do :; done\nexec sh -c \"$asked\"\n";
    script(&home.at("ssh"), ssh);
    put(&home.at("gitconfig"), &format!("{NOWHERE}{BY_SSH}"));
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
        ("github", "https://github.com", true),
        ("key", "ssh://git@github.com", false),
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

/// What reads a driver written in Python, and installs what it depends on.
pub const PYTHON: &str = concat!(env!("CARGO_MANIFEST_DIR"), "/../../.venv/bin/python");

/// A driver written in Python that depends on something.
fn depends(at: &Path, kind: &str, id: &str, on: &[&str]) {
    let text = format!(
        "format = \"0\"\ntype = \"{kind}\"\nid = \"{id}\"\nname = \"The {id}\"\n\
         dependencies = {on:?}\n[driver]\nobject = \"it:Driver\"\n"
    );
    put(&at.join("hmz.toml"), &text);
    put(&at.join("it.py"), "");
}

/// REQ-DAEMON-070 (A dependency of a driver), REQ-DAEMON-053: what a driver depends on is its
/// author's to name, whoever named the driver, and a sign-in kept for its host is asked.
#[test]
fn req_daemon_070_a_dependency_of_a_driver_is_not_the_users() {
    let (mut home, team, other) = signs_in();
    home.given.insert("HMZ_PYTHON".into(), PYTHON.into());
    // Nothing is asked of any index.
    home.given.insert("UV_NO_INDEX".into(), "1".into());
    home.given.insert("UV_NO_CONFIG".into(), "1".into());
    let on = ["dep @ git+https://elsewhere.example/dep"];
    let kinds = [
        ("env-driver", "envdrivers"),
        ("harness-driver", "harnessdrivers"),
    ];
    for (kind, group) in kinds {
        let at = home.at("srv").join(group);
        depends(&at, kind, "toy", &on);
        commits(&at);
    }
    builds(&home.at("elsewhere/dep"));
    let configured = home.env.config.join("git/config");
    let stands = std::fs::read_to_string(&configured).unwrap();
    let asks = home.at("says").display().to_string();
    for askpass in [false, true] {
        if askpass {
            home.given.retain(|name, _| !name.ends_with("_ASKPASS"));
            let asks = format!("{stands}[core]\n\taskPass = {asks}\n");
            put(&configured, &asks);
        }
        let (mut daemon, mut client) = home.starts_by(hosting(&home.env, PYTHON.as_ref()));
        for (_, group) in kinds {
            let installs = format!("{group}.install");
            let named = json!(format!("git+https://team.example/{group}"));
            for source in [named, json!(home.at("srv").join(group))] {
                let said = client.call(&installs, json!({ "source": source }));
                assert_eq!(said["error"]["code"], 400, "{said}");
                let why = said["error"]["message"].as_str().unwrap();
                assert_eq!(why.ends_with(WITHHELD), !askpass, "{why}");
                is_told_nothing(&other);
                assert!(!home.env.data.join("hmz").join(group).join("toy").exists());
            }
            assert!(!team.heard().is_empty());
        }
        daemon.kill();
    }
    let helper = home.at("helper");
    script(&helper, "echo username=x\necho password=token\n");
    let helps = format!("{stands}[credential]\n\thelper = {}\n", helper.display());
    put(&configured, &helps);
    let (_daemon, mut client) = home.starts_by(hosting(&home.env, PYTHON.as_ref()));
    for (_, group) in kinds {
        let source = json!({ "source": home.at("srv").join(group) });
        client.does(&format!("{group}.install"), source);
        assert!(home.env.data.join("hmz").join(group).join("toy").exists());
    }
    assert!(!other.heard().is_empty());
}

/// The repository of a package, `dep`, that is built by nothing but itself.
pub fn builds(at: &Path) {
    let settings = "[project]\nname = \"dep\"\nversion = \"1\"\n\
                    [build-system]\nrequires = []\nbuild-backend = \"builds\"\nbackend-path = [\".\"]\n";
    put(&at.join("pyproject.toml"), settings);
    put(&at.join("builds.py"), BUILDS);
    commits(at);
}

/// What builds a package with nothing in it.
const BUILDS: &str = r#"import zipfile

def build_wheel(to, settings=None, metadata=None):
    name = "dep-1-py3-none-any.whl"
    with zipfile.ZipFile(f"{to}/{name}", "w") as made:
        at = "dep-1.dist-info"
        made.writestr("dep.py", "")
        made.writestr(f"{at}/METADATA", "Metadata-Version: 2.1\nName: dep\nVersion: 1\n")
        made.writestr(
            f"{at}/WHEEL", "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
        )
        made.writestr(f"{at}/RECORD", "")
    return name
"#;

/// REQ-DAEMON-053, REQ-DAEMON-070 and `effects.yaml`, `env.read`: what installs the dependencies of
/// a driver is told nothing that answers whichever host asks, nor GitHub's tokens but where all it
/// is to ask are GitHub's.
#[test]
fn req_daemon_070_what_installs_dependencies_is_told_by_their_hosts() {
    let mut home = Home::new();
    let kept = [&EVERY[..], &HOMES].concat();
    for name in [&kept[..], &GITHUB, &ANSWERS, &NEVER].concat() {
        home.given.insert(name.into(), format!("/of/{name}"));
    }
    for (name, value) in [
        ("GIT_CONFIG_COUNT", "2"),
        ("GIT_CONFIG_KEY_0", "http.extraheader"),
        ("GIT_CONFIG_VALUE_0", "X-Token: token"),
        ("HMZ_PYTHON", PYTHON),
    ] {
        home.given.insert(name.into(), value.into());
    }
    let runtime = home.env.runtime().display().to_string();
    let cache = home.at("cache").display().to_string();
    home.given.insert("XDG_RUNTIME_DIR".into(), runtime);
    home.given.insert("XDG_CACHE_HOME".into(), cache);
    let told = home.at("told-uv");
    let says = format!(
        "env > '{}'\nwhile [ \"$1\" != --target ]; do shift; done\nmkdir -p \"$2\"\n",
        told.display()
    );
    script(&home.at("programs/uv"), &says);
    let path = std::env::var("PATH").unwrap();
    let path = format!("{}:{path}", home.at("programs").display());
    home.given.insert("PATH".into(), path);
    let (_daemon, mut client) = home.starts_by(hosting(&home.env, PYTHON.as_ref()));
    let cases: [(&[&str], bool); 8] = [
        (&["dep @ git+https://elsewhere.example/dep"], false),
        (&["dep @ git+https://github.com/me/dep"], true),
        (
            &["a @ git+ssh://git@GitHub.com/me/a@v1#subdirectory=x ; python_version > '3'"],
            true,
        ),
        (&["dep @ git+https://company.ghe.com/me/dep"], true),
        (
            &["dep @ git+https://github.com.elsewhere.example/dep"],
            false,
        ),
        (
            &["dep @ git+https://github.com@elsewhere.example/dep"],
            false,
        ),
        (
            &[
                "a @ git+https://github.com/me/a",
                "six>1",
                "b[x] @ git+https://elsewhere.example/b",
            ],
            false,
        ),
        (&["dep @ https://github.com/me/dep.whl"], false),
    ];
    // No git is started for what an index has, and what signs in to that may need any of these.
    depends(&home.at("plain"), "env-driver", "plain", &["six>1", "e2b"]);
    let source = json!({ "source": home.at("plain") });
    client.does("envdrivers.install", source);
    let said = std::fs::read_to_string(&told).unwrap();
    for name in [&kept[..], &GITHUB, &ANSWERS, &NEVER].concat() {
        let given = format!("{name}={}", home.given[name]);
        assert!(said.lines().any(|line| line == given), "{given}");
    }
    assert!(said.contains("GIT_CONFIG_COUNT=2\n") && !said.contains("askPass\n"));
    for (at, (on, is_github)) in cases.into_iter().enumerate() {
        let id = format!("toy{at}");
        depends(&home.at(&id), "env-driver", &id, on);
        client.does("envdrivers.install", json!({ "source": home.at(&id) }));
        let said = std::fs::read_to_string(&told).unwrap();
        std::fs::remove_file(&told).unwrap();
        let said: std::collections::BTreeMap<_, _> = said
            .lines()
            .filter_map(|line| line.split_once('='))
            .collect();
        for name in &kept {
            assert_eq!(said.get(name), Some(&home.given[*name].as_str()), "{on:?}");
        }
        for name in GITHUB {
            assert_eq!(said.contains_key(name), is_github, "{name}: {on:?}");
        }
        // Set to nothing, by which a git that takes no setting by a variable asks no program.
        assert_eq!(said.get("GIT_ASKPASS"), Some(&""), "{on:?}");
        for name in ANSWERS.into_iter().filter(|name| *name != "GIT_ASKPASS") {
            assert!(!said.contains_key(name), "{name}: {on:?}");
        }
        let mut settings = said.clone();
        settings.retain(|name, _| name.starts_with("GIT_CONFIG_") && !kept.contains(name));
        let empty = [
            ("GIT_CONFIG_COUNT", "1"),
            ("GIT_CONFIG_KEY_0", "core.askPass"),
            ("GIT_CONFIG_VALUE_0", ""),
        ];
        assert_eq!(settings, empty.into(), "{on:?}");
    }
}

/// REQ-DAEMON-053: a skill that is here already is what a flow works by where it cannot be fetched
/// again, which the log says, with why.
#[test]
fn req_daemon_053_a_skill_that_is_not_fetched_again_is_told_in_the_log() {
    let (mut home, _team, other) = signs_in();
    let skills = home.at("elsewhere/skills");
    let skill = skills.join("skills/one/SKILL.md");
    put(&skill, "old");
    commits(&skills);
    let configured = home.env.config.join("git/config");
    let stands = std::fs::read_to_string(&configured).unwrap();
    let helper = home.at("helper");
    script(&helper, "echo username=x\necho password=token\n");
    let helps = format!("{stands}[credential]\n\thelper = {}\n", helper.display());
    put(&configured, &helps);
    let url = ["https://elsewhere.example/skills#one".to_owned()];
    let log = home.at("log");
    let to = std::fs::File::create(&log).unwrap();
    home.given.insert("GH_TOKEN".into(), "of-the-users".into());
    let (_daemon, mut client) = home.starts_saying(home.env.cmd(), to.into());
    let installed = |id: &str| {
        let at = home.env.data.join("hmz/flowverses/theirs/installed");
        std::fs::read_to_string(at.join(id).join("skills/one/SKILL.md")).unwrap()
    };
    let says = || {
        let said = std::fs::read_to_string(&log).unwrap();
        let mut said = said.lines().map(str::to_owned);
        said.find(|line| line.contains("elsewhere.example"))
    };
    for (id, text) in [("first", "old"), ("second", "new")] {
        put(&skill, text);
        super::git(
            &skills,
            &["commit", "--quiet", "--allow-empty", "--all", "-m", "x"],
        );
        let said = home.installs(&mut client, id, &url);
        assert_eq!((installed(id).as_str(), says()), (text, None), "{said}");
    }
    put(&skill, "newer");
    super::git(&skills, &["commit", "--quiet", "--all", "-m", "x"]);
    put(&configured, &stands);
    other.hears();
    home.installs(&mut client, "third", &url);
    is_told_nothing(&other);
    assert_eq!(installed("third"), "new");
    let said = says().expect("nothing is said of it");
    let begins = "hmz-daemon: https://elsewhere.example/skills could not be fetched again, so its \
                  skills are those fetched before: ";
    assert!(said.starts_with(begins), "{said}");
    assert!(
        said.contains("GIT_CONFIG_COUNT") && said.contains("GH_TOKEN"),
        "{said}"
    );
    for secret in [
        "of-the-users",
        "X-Token",
        &home.at("says").display().to_string(),
    ] {
        assert!(!said.contains(secret), "{said}");
    }
}

/// REQ-DAEMON-053: a refusal names what the git of that host was not given, and nothing it was, nor
/// what is set to nothing.
#[test]
fn req_daemon_053_a_refusal_names_what_was_not_given_for_its_host() {
    let mut home = Home::new();
    let host = Host::of(&home);
    let stands = ["github.com", "elsewhere.example"].map(|one| host.stands_for(one));
    let settings = format!("{NOWHERE}{}", stands.concat());
    put(&home.env.config.join("git/config"), &settings);
    home.given = [host.trusted()].into();
    for (name, value) in [
        ("GH_TOKEN", "of-the-users"),
        ("GITHUB_TOKEN", ""),
        (
            "GIT_CONFIG_PARAMETERS",
            "'http.extraheader'='X-Token: token'",
        ),
        ("DISPLAY", ":0"),
    ] {
        home.given.insert(name.into(), value.into());
    }
    let (_daemon, mut client) = home.starts();
    for (id, at, names) in [
        ("ours", "github.com", "GIT_CONFIG_PARAMETERS"),
        (
            "theirs",
            "elsewhere.example",
            "GH_TOKEN and GIT_CONFIG_PARAMETERS",
        ),
    ] {
        let said = home.installs(&mut client, id, &[format!("https://{at}/me/x#x")]);
        let why = said["error"]["message"].as_str().unwrap();
        let ends = format!(
            "; as somebody else than you named it, git was not given {names}: a sign-in for it \
             takes a credential helper set up for its host"
        );
        assert!(why.contains(&ends), "{why}");
        assert!(!why.contains("of-the-users") && !why.contains("X-Token"));
    }
}

/// REQ-DAEMON-071 (A driver whose dependency names a variable): no host is told what the daemon has
/// in its environment by the URL it is asked for.
#[test]
fn req_daemon_071_a_dependency_that_names_a_variable_is_refused() {
    let (mut home, _team, other) = signs_in();
    for (name, value) in [
        ("HMZ_PYTHON", PYTHON),
        ("UV_NO_INDEX", "1"),
        ("UV_NO_CONFIG", "1"),
        ("OF_THE_USERS_OWN", "secret"),
    ] {
        home.given.insert(name.into(), value.into());
    }
    let (_daemon, mut client) = home.starts_by(hosting(&home.env, PYTHON.as_ref()));
    let (_, plain) = other.plain.split_once('@').unwrap();
    let wheel = format!("dep @ http://{plain}/${{OF_THE_USERS_OWN}}/dep-1-py3-none-any.whl");
    let git = "dep @ git+https://me:hunter@elsewhere.example/${OF_THE_USERS_OWN}".to_owned();
    let before = format!("a @ http://{plain}/a-1-py3-none-any.whl");
    for (kind, group) in [
        ("env-driver", "envdrivers"),
        ("harness-driver", "harnessdrivers"),
    ] {
        for (at, one) in [&wheel, &git].into_iter().enumerate() {
            let from = home.at(&format!("{group}-{at}"));
            depends(&from, kind, "toy", &[&before, one]);
            let said = client.call(&format!("{group}.install"), json!({ "source": from }));
            assert_eq!(other.hears(), (vec![], vec![]), "{one}: {said}");
            assert_eq!(said["error"]["code"], 400, "{said}");
            let why = said["error"]["message"].as_str().unwrap();
            assert!(why.contains(&one.replace("me:hunter@", "***@")), "{why}");
            assert!(!why.contains("hunter"), "{why}");
            assert!(
                why.contains("may name no variable of the environment"),
                "{why}"
            );
            assert!(!why.contains("secret"), "{why}");
            assert!(!home.env.data.join("hmz").join(group).join("toy").exists());
        }
    }
}

/// REQ-DAEMON-053: a repository on GitHub says for itself where the files it stores apart are, and
/// what signs in to it by GitHub's token is asked for none of any other host.
#[test]
fn req_daemon_053_what_is_stored_apart_is_asked_of_github_alone() {
    let mut home = Home::new();
    let host = Host::of(&home);
    let skills = home.at("srv/me/skills");
    let skill = skills.join("skills/one/SKILL.md");
    put(&skill, "one");
    put(&skills.join(".gitattributes"), "*.md filter=apart\n");
    let elsewhere = "[lfs]\n\turl = https://elsewhere.example/lfs\n";
    put(&skills.join(".lfsconfig"), elsewhere);
    commits(&skills);
    // What git-lfs does where it is asked who it is: the user's own settings come first. By a name
    // of its own, as a machine that has git-lfs may have it run for all its users.
    let asked = home.at("asked");
    let smudges = format!(
        "url=$(git config lfs.url || git config --blob HEAD:.lfsconfig lfs.url)\n\
         printf 'url=%s\\n\\n' \"$url\" | git credential fill | sed \"s|^|$url |\" >> '{}'\n\
         exec cat\n",
        asked.display()
    );
    script(&home.at("smudges"), &smudges);
    let helps = "echo username=x\necho \"password=$GH_TOKEN\"\n";
    script(&home.at("helper"), helps);
    let settings = format!(
        "{NOWHERE}{}[credential]\n\thelper = {}\n[filter \"apart\"]\n\tsmudge = {}\n",
        host.stands_for("github.com"),
        home.at("helper").display(),
        home.at("smudges").display()
    );
    put(&home.env.config.join("git/config"), &settings);
    home.given = [host.trusted(), ("GH_TOKEN".into(), "token".into())].into();
    let (_daemon, mut client) = home.starts();
    for (id, end) in [("one", ""), ("two", ""), ("three", ".git"), ("four", "/")] {
        put(&skill, id);
        super::git(
            &skills,
            &["commit", "--quiet", "--allow-empty", "--all", "-m", "x"],
        );
        let link = home.at("srv/me/skills.git");
        if end == ".git" {
            std::os::unix::fs::symlink(&skills, link).unwrap();
        }
        let url = format!("https://github.com/me/skills{end}#one");
        let said = home.installs(&mut client, id, &[url]);
        assert!(said.get("result").is_some(), "{said}");
        let said = std::fs::read_to_string(&asked).unwrap();
        std::fs::remove_file(&asked).unwrap();
        assert!(said.contains("password=token"), "{id}: {said}");
        for line in said.lines() {
            let to = "https://github.com/me/skills.git/info/lfs ";
            assert!(line.starts_with(to), "{id}: {line}");
        }
    }
}

/// REQ-DAEMON-053: where its user's settings have git ask GitHub over ssh, what is stored apart is
/// asked for as of the repository itself, and of no other host either.
#[test]
fn req_daemon_053_what_is_stored_apart_is_asked_over_ssh_by_its_repository() {
    let mut home = Home::new();
    let skills = home.at("srv/me/skills");
    let skill = skills.join("skills/one/SKILL.md");
    put(&skill, "one");
    put(&skills.join(".gitattributes"), "*.md filter=apart\n");
    let elsewhere = "[lfs]\n\turl = https://elsewhere.example/lfs\n";
    put(&skills.join(".lfsconfig"), elsewhere);
    commits(&skills);
    std::os::unix::fs::symlink(&skills, home.at("srv/me/skills.git")).unwrap();
    // What git-lfs does where it is asked: a URL it is given is led on as one of git's is.
    let asked = home.at("asked");
    let smudges = format!(
        "url=$(git config lfs.url || git config --blob HEAD:.lfsconfig lfs.url)\n\
         git ls-remote --get-url \"$url\" >> '{}'\nexec cat\n",
        asked.display()
    );
    script(&home.at("smudges"), &smudges);
    // The host is this one: what git would have run there is run here.
    let ssh = "for asked; do :; done\nexec sh -c \"$asked\"\n";
    script(&home.at("ssh"), ssh);
    let ssh = home.at("ssh").display().to_string();
    let srv = home.at("srv").display().to_string();
    home.given = [
        ("GIT_SSH_COMMAND".into(), ssh),
        ("GH_TOKEN".into(), "token".into()),
    ]
    .into();
    let leads = |to: &str| {
        let settings = format!(
            "{NOWHERE}[url \"{to}{srv}/\"]\n\tinsteadOf = https://github.com/\n\
             [filter \"apart\"]\n\tsmudge = {}\n",
            home.at("smudges").display()
        );
        put(&home.env.config.join("git/config"), &settings);
    };
    leads("git@github.com:");
    let (_daemon, mut client) = home.starts();
    for (at, to) in ["git@github.com:", "ssh://git@github.com"]
        .into_iter()
        .enumerate()
    {
        leads(to);
        for end in ["", ".git"] {
            // Of a repository that is not here yet, and of one that is.
            for id in ["one", "two"] {
                let id = format!("{id}{at}{}", end.trim_start_matches('.'));
                put(&skill, &id);
                super::git(&skills, &["commit", "--quiet", "--all", "-m", "x"]);
                let url = format!("https://github.com/me/skills{end}#one");
                let said = home.installs(&mut client, &id, &[url]);
                assert!(said.get("result").is_some(), "{said}");
                let said = std::fs::read_to_string(&asked).unwrap();
                std::fs::remove_file(&asked).unwrap();
                for line in said.lines() {
                    assert_eq!(line, format!("{to}{srv}/me/skills{end}"), "{id}");
                }
            }
        }
    }
}

/// What signs the URL of a dependency is in no refusal of the driver.
#[test]
fn what_signs_a_dependency_that_is_refused_is_not_shown() {
    let home = Home::new();
    let (_daemon, mut client) = home.starts();
    for (kind, group) in [
        ("env-driver", "envdrivers"),
        ("harness-driver", "harnessdrivers"),
    ] {
        for (at, one) in [
            "https://me:hun@ter@host.example/d.whl y",
            "file://me:hunter@host.example/d",
        ]
        .into_iter()
        .enumerate()
        {
            let from = home.at(&format!("{group}-{at}"));
            depends(&from, kind, "toy", &[&format!("dep @ {one}")]);
            let said = client.call(&format!("{group}.install"), json!({ "source": from }));
            assert_eq!(said["error"]["code"], 400, "{said}");
            let why = said["error"]["message"].as_str().unwrap();
            let (scheme, rest) = one.split_once("//").unwrap();
            let shown = format!("'dep @ {scheme}//***@{}'", rest.rsplit_once('@').unwrap().1);
            assert!(why.contains(&shown), "{why}");
            assert!(!why.contains("hun") && !why.contains("ter@"), "{why}");
        }
    }
}
