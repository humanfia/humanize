//! The repositories the refs of a flowverse name: what git is told of the user's sign-ins there.

use std::collections::BTreeMap;

use serde_json::{Value, json};

use super::{
    ANSWERS, BY_SSH, EVERY, GITHUB, HOMES, Home, Host, NEVER, NOWHERE, SETTINGS, VERSE, WHOSE,
    commits, driver, flow, git, is_led, put, refers, runnable, waits, wrong,
};

/// REQ-DAEMON-053 and `effects.yaml`, `env.read`: each git that is started for what a ref of a
/// fetched flowverse names is told what one for a skill is: as that is listed, installed, and asked
/// for its tags as the daemon starts.
#[test]
fn req_daemon_053_a_git_for_what_a_ref_names_is_told_by_its_host() {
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
        ("company", "https://acme.ghe.com", true),
        ("parent", "https://ghe.com", false),
        ("key", "ssh://git@github.com", false),
        ("like", "ssh://git@github.com.example", false),
        ("login", "ssh://github.com@host.example", false),
    ];
    let verse = home.at("verse");
    put(&verse.join("hmz.toml"), VERSE);
    for (name, host, _) in hosts {
        for (kind, of, at) in [("flow", "", ""), ("env-driver", "-driver", "@v1.0.0")] {
            let id = format!("{name}{of}");
            let there = home.at("srv").join(&id);
            match kind {
                "flow" => flow(&there, &id, &[]),
                _ => driver(&there, &id),
            }
            commits(&there);
            git(&there, &["tag", "v1.0.0"]);
            let url = format!("git+{host}{}{at}", there.display());
            refers(&verse.join(&id), kind, &url);
        }
    }
    commits(&verse);
    let (daemon, mut client) = home.starts();
    let url = format!("git+ssh://git@host.example{}", verse.display());
    // Of what is asked of its repository, or of the checkout there is of it.
    let checks = |name: &str, host: &str, is_github: bool, asks: &[&str], is_alone: bool| {
        let told = home.told();
        let there = format!("/srv/{name}");
        let at = home.at("srv").join(name).display().to_string();
        let is_of = |asked: &str| asked.contains(&there) || is_alone && asked.contains("/pinned/");
        let all: Vec<_> = told.iter().filter(|one| is_of(&one.asked)).collect();
        for ask in asks {
            let is_asked = all.iter().any(|one| one.asked.contains(ask));
            assert!(is_asked, "git was not asked to{ask}of {name}");
        }
        for one in all {
            let github: &[&str] = if is_github { &GITHUB } else { &[] };
            let wrong = wrong(one, &home.given, &[&EVERY, &HOMES, github]);
            assert_eq!(wrong, [""; 0], "git {}", one.asked);
            let asked = &one.asked;
            assert!(asked.starts_with("-c core.askPass= "), "git {asked}");
            assert!(is_led(one, host, &at, is_github), "git {asked}");
        }
    };
    client.does("flowverses.add", json!({ "url": url, "name": "named" }));
    home.told();
    for (name, host, is_github) in hosts {
        // Asked for its tags again, as whatever is listed is.
        client.does("flowverses.fetch", json!({ "name": "named" }));
        client.does("flowverses.get", json!({ "name": "named" }));
        checks(name, host, is_github, &[" ls-remote "], false);
    }
    for (name, host, is_github) in hosts {
        let flow = format!("@named/{name}");
        client.does("flowverses.install", json!({ "flow": flow }));
        let asks = [" clone ", " checkout "];
        checks(name, host, is_github, &asks, true);
        let source = format!("@named/{name}-driver");
        client.does("envdrivers.install", json!({ "source": source }));
        checks(&format!("{name}-driver"), host, is_github, &asks, true);
    }
    drop((daemon, client));
    home.told();
    let (_daemon, _client) = home.starts();
    // Each that is written whole: a git still writes what it was told under another name.
    let logged = home.at("told");
    let whole = || -> Vec<String> {
        let all = std::fs::read_dir(&logged).unwrap().flatten();
        let all = all.filter(|one| one.file_name().as_encoded_bytes().starts_with(b"told"));
        all.map(|one| std::fs::read_to_string(one.path()).unwrap())
            .collect()
    };
    for (name, _, is_github) in hosts {
        // Those left for the next are looked through again.
        let there = format!("/srv/{name}");
        waits("it is not asked as the daemon starts", &|| {
            let mut all = whole().into_iter();
            all.any(|one| one.lines().next().unwrap_or("").contains(&there))
        });
        for said in whole() {
            let (asked, told) = said.split_once('\n').unwrap();
            if !asked.split_whitespace().any(|one| one.ends_with(&there)) {
                continue;
            }
            assert!(asked.starts_with("asked -c core.askPass= "), "{asked}");
            let has = |name: &str| {
                told.lines()
                    .any(|line| line.starts_with(&format!("{name}=")))
            };
            assert_eq!(GITHUB.map(has), [is_github; 2], "{asked}");
            assert!(!ANSWERS.iter().any(|name| has(name)), "{asked}");
            assert!(!has("GIT_CONFIG_COUNT"), "{asked}");
        }
    }
}

/// Two hosts, one of them of a flowverse `team` whose refs name a flow and a driver of the other,
/// at a tag that is asked for and at one that is named; and what sends each host's name to it.
pub fn hosts(home: &Home) -> (Host, Host, String) {
    let theirs = |name: &str| home.at("elsewhere").join(name);
    let team = home.at("srv/team");
    put(&team.join("hmz.toml"), VERSE);
    for (id, at) in [("tagged", ""), ("named", "@v1.0.0")] {
        for (of, id) in [("flow", id.to_owned()), ("env-driver", format!("{id}-env"))] {
            match of {
                "flow" => flow(&theirs(&id), &id, &[]),
                _ => driver(&theirs(&id), &id),
            }
            commits(&theirs(&id));
            git(&theirs(&id), &["tag", "v1.0.0"]);
            let url = format!("git+https://elsewhere.example/{id}{at}");
            refers(&team.join(&id), of, &url);
        }
    }
    commits(&team);
    let (of_team, other) = (Host::of(home), Host::under(home, "elsewhere"));
    let stands = [
        NOWHERE,
        &of_team.stands_for("team.example"),
        &other.stands_for("elsewhere.example"),
    ];
    let stands = stands.concat();
    (of_team, other, stands)
}

/// What is said of a repository somebody else named that could not be fetched, where the variables
/// say of a user as [`req_daemon_053_a_host_a_ref_names_gets_no_password`] has them.
pub const WITHHELD: &str = "; as somebody else than you named it, git was not given GIT_ASKPASS, \
                            SSH_ASKPASS and GIT_CONFIG_COUNT: a sign-in for it takes a credential \
                            helper set up for its host";

const IDS: [&str; 2] = ["tagged", "named"];

/// REQ-DAEMON-053 (The host of a flowverse's ref): what answers any question gets the flowverse and
/// is not asked for the host that only its author chose, which gets no token; what cannot be read
/// for that is told of. The refs of a directory of the user's own are the user's (REQ-DAEMON-052).
#[test]
fn req_daemon_053_a_host_a_ref_names_gets_no_password() {
    for is_configured in [false, true] {
        let mut home = Home::new();
        let (team, other, stands) = hosts(&home);
        let says = home.at("says");
        runnable(&says, "#!/bin/sh\necho token\n");
        let says = says.display().to_string();
        let asks = format!("[core]\n\taskPass = {says}\n");
        let asks = if is_configured { asks.as_str() } else { "" };
        put(
            &home.env.config.join("git/config"),
            &format!("{stands}{asks}"),
        );
        home.given = [team.trusted()].into();
        if !is_configured {
            for name in ["GIT_ASKPASS", "SSH_ASKPASS"] {
                home.given.insert(name.into(), says.clone());
            }
            for (name, value) in SETTINGS {
                home.given.insert(name.into(), value.into());
            }
        }
        let (daemon, mut client) = home.starts();
        let url = "git+https://team.example/team";
        client.does("flowverses.add", json!({ "url": url, "name": "team" }));
        assert!(!team.heard().is_empty(), "the flowverse is signed in to");
        let listed = client.does("flowverses.get", json!({ "name": "team" }));
        let skipped = listed["skipped"].as_array().unwrap();
        for id in ["tagged", "tagged-env"] {
            let of = |one: &&Value| {
                let why = one["why"].as_str().unwrap();
                why.contains(&format!("elsewhere.example/{id}:"))
            };
            let why = skipped.iter().find(of);
            let why = why.unwrap_or_else(|| panic!("{id}: {listed}"));
            let why = why["why"].as_str().unwrap();
            assert!(why.contains("could not read Username"), "{why}");
            assert_eq!(why.ends_with(WITHHELD), !is_configured, "{why}");
        }
        for id in IDS {
            let flow = json!({ "flow": format!("@team/{id}") });
            let source = json!({ "source": format!("@team/{id}-env") });
            for (method, params) in [("flowverses.install", flow), ("envdrivers.install", source)] {
                let said = client.call(method, params);
                assert_eq!(said["error"]["code"], 400, "{said}");
                let why = said["error"]["message"].as_str().unwrap();
                let of = why.split_once("https://elsewhere.example/");
                assert!(of.is_some_and(|(_, of)| of.starts_with(id)), "{why}");
                assert!(why.contains("could not read Username"), "{why}");
                assert_eq!(why.contains("lists no"), id == "tagged", "{why}");
                assert_eq!(why.ends_with(WITHHELD), !is_configured, "{why}");
            }
        }
        drop((daemon, client));
        let (signs, asked) = other.hears();
        assert_eq!(signs, [""; 0]);
        assert!(!asked.is_empty());
        let (_daemon, mut client) = home.starts();
        waits("it is not asked as the daemon starts", &|| {
            let (signs, asked) = other.hears();
            assert_eq!(signs, [""; 0]);
            !asked.is_empty()
        });
        // The same by who named it: in a directory of their own, and by its own URL.
        let mine = home.at("srv/team").display().to_string();
        client.does("flowverses.add", json!({ "url": mine, "name": "mine" }));
        for id in IDS {
            let flow = format!("@mine/{id}");
            client.does("flowverses.install", json!({ "flow": flow }));
        }
        let source = "git+https://elsewhere.example/named-env";
        client.does("envdrivers.install", json!({ "source": source }));
        assert!(!other.heard().is_empty());
    }
}

/// REQ-DAEMON-053 (A private flow behind a ref): what a helper of the user's keeps for a host signs
/// in to it for a ref too, and so does GitHub's token where that has the repository.
#[test]
fn req_daemon_053_a_private_flow_behind_a_ref_is_installed_by_a_saved_sign_in() {
    let mut home = Home::new();
    let (team, _other, stands) = hosts(&home);
    let helper = home.at("helper");
    runnable(&helper, "#!/bin/sh\necho username=x\necho password=token\n");
    let helps = format!("[credential]\n\thelper = {}\n", helper.display());
    put(
        &home.env.config.join("git/config"),
        &format!("{stands}{helps}"),
    );
    home.given = BTreeMap::from([team.trusted()]);
    let (_daemon, mut client) = home.starts();
    let url = "git+https://team.example/team";
    client.does("flowverses.add", json!({ "url": url, "name": "team" }));
    for id in IDS {
        let flow = format!("@team/{id}");
        client.does("flowverses.install", json!({ "flow": flow }));
        let at = home.env.data.join("hmz/flowverses/team/installed").join(id);
        assert!(at.join("hmz.toml").is_file(), "{id}");
        let source = format!("@team/{id}-env");
        client.does("envdrivers.install", json!({ "source": source }));
    }
}
