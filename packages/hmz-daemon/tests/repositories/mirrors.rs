//! Repositories that are asked for elsewhere than where they are named: where the user's own git
//! configuration has git ask, and where a server would have it ask.

use std::process::Command;
use std::time::{Duration, Instant};

use serde_json::json;

use super::{
    Home, Host, NOWHERE, VERSE, commits, driver, flow, git, put, refers, script, sends, written,
};

/// A git that asks whoever it can, and takes whatever a server would have it fetch besides.
const LAX: &str = "[protocol]\n\tallow = always\n[protocol \"http\"]\n\tallow = always\n\
                   [http]\n\tfollowRedirects = true\n[transfer]\n\tbundleURI = true\n\
                   [fetch]\n\turiProtocols = http,https\n";

/// Leads whatever is asked of GitHub to nobody, where no longer address of it is led elsewhere.
const NOBODY: &str = "[url \"https://127.0.0.1:1/\"]\n\tinsteadOf = https://github.com/\n";

/// These settings, said of the repositories alone that are under a home: for all else GitHub is nobody.
fn within(home: &Home, settings: &str) -> String {
    let apart = home.at("within");
    put(&apart, settings);
    let root = home.env.tmp.path().canonicalize().unwrap();
    let is_there = format!("[includeIf \"gitdir:{}/\"]", root.display());
    format!("{NOBODY}{is_there}\n\tpath = {}\n", apart.display())
}

/// A git that cannot sign in where it may ask by http but not be sent on by it, as one with an older
/// libcurl cannot; given by its `PATH`.
fn older(home: &Home, plain: &str) -> (String, String) {
    let path = std::env::var("PATH").unwrap();
    let says = format!(
        "PATH='{path}'\ncase \" $* \" in\n\
         *' protocol.http.allow=user '*' protocol.http.allow=always '*) ;;\n*' protocol.http.allow=user '*)\n\
         for one; do case $one in https://github.com/*) at=${{one#https://github.com/}}/ ;; esac; done\n\
         echo \"fatal: Authentication failed for 'http://{plain}/$at'\" >&2; exit 128 ;;\n\
         esac\nexec git \"$@\"\n"
    );
    script(&home.at("programs/git"), &says);
    let path = format!("{}:{path}", home.at("programs").display());
    ("PATH".to_owned(), path)
}

/// The repositories of one host, `me` on it: a flowverse with a ref to a flow and to a driver, those
/// two, and one with a skill.
fn repositories(home: &Home, host: &str) {
    let of = |name: &str| home.at("srv/me").join(name);
    put(&of("flows").join("hmz.toml"), VERSE);
    for (name, kind) in [("one", "flow"), ("two", "env-driver")] {
        let url = format!("git+https://{host}/me/{name}");
        refers(&of("flows").join(name), kind, &url);
    }
    flow(&of("one"), "one", &[]);
    driver(&of("two"), "two");
    for name in ["flows", "one", "two"] {
        commits(&of(name));
        git(&of(name), &["tag", "v1.0.0"]);
    }
    home.skills("srv/me/skills");
}

/// Has a user's git read these settings.
fn configures(home: &Home, settings: &str) {
    let at = home.env.config.join("git/config");
    put(&at, &format!("{NOWHERE}{settings}"));
}

/// REQ-DAEMON-058 (A mirror over plain http, A skill behind the mirror): whatever is named by a host
/// is fetched from where the user's git asks for that host, by whichever scheme, and again from
/// there; and that host is not asked.
#[test]
fn req_daemon_058_what_is_named_is_fetched_from_the_users_mirror() {
    for scheme in ["http", "git", "helper", "https"] {
        let mut home = Home::new();
        repositories(&home, "github.com");
        let host = Host::of(&home);
        // As the helpers of git's are that sign in to a host of their own.
        let helps = "exec git remote-http \"$1\" \"$2\"\n";
        script(&home.at("programs/git-remote-mirror"), helps);
        let path = std::env::var("PATH").unwrap();
        let path = format!("{}:{path}", home.at("programs").display());
        home.given = [("PATH".to_owned(), path), host.trusted()].into();
        let (mirror, asks) = match scheme {
            "http" => (host.plain.clone(), "http "),
            "git" => (host.own.clone(), "git"),
            "helper" => (format!("mirror::{}", host.plain), "http "),
            _ => (host.at.replace("//", "//token:token@"), "https "),
        };
        configures(&home, &sends(&mirror, "github.com"));
        let (_daemon, mut client) = home.starts();
        let is_asked = |what: &str| {
            let (_, asked) = host.hears();
            let is_there = |one: &String| one.starts_with(asks);
            let is_so = !asked.is_empty() && asked.iter().all(is_there);
            assert!(is_so, "{scheme}: {what}: {asked:?}");
        };
        let url = "git+https://github.com/me/flows";
        client.does("flowverses.add", json!({ "url": url, "name": "mine" }));
        is_asked("a flowverse");
        client.does("flowverses.fetch", json!({ "name": "mine" }));
        is_asked("a flowverse again");
        client.does("flowverses.install", json!({ "flow": "@mine/one" }));
        is_asked("a flow");
        for source in ["@mine/two", "git+https://github.com/me/two@v1.0.0"] {
            client.does("envdrivers.install", json!({ "source": source }));
        }
        is_asked("a driver");
        let skills = ["https://github.com/me/skills#skills".to_owned()];
        for id in ["x", "y"] {
            let said = home.installs(&mut client, id, &skills);
            assert!(said.get("result").is_some(), "{scheme}: {said}");
            let installed = home.env.data.join("hmz/flowverses/theirs/installed");
            let card = installed.join(id).join("skills/skills/SKILL.md");
            assert!(card.is_file(), "{scheme}: {id}");
            is_asked("a skill");
        }
        assert_eq!(home.runs(&mut client, &skills)["how"], "done", "{scheme}");
        is_asked("a skill as an epic starts");
    }
}

/// REQ-DAEMON-058 (A mirror over plain http): one that its URL signs in to is asked also by a git whose
/// libcurl, as that of Ubuntu 22.04, takes its own second request, with the sign-in, for one it was sent
/// on to; and what such a mirror does send git on to is not asked, whatever its user allows of it.
#[test]
fn req_daemon_058_a_mirror_its_url_signs_in_to_is_asked_by_an_older_git() {
    for is_within in [false, true] {
        let mut home = Home::new();
        repositories(&home, "github.com");
        let host = Host::of(&home);
        let (_, plain) = host.plain.split_once('@').unwrap();
        home.given = [older(&home, plain)].into();
        let follows = ["", "token@"].map(|user| {
            let at = format!("http://{user}{plain}/moved/me/flows");
            format!("[http \"{at}\"]\n\tfollowRedirects = true\n")
        });
        let follows = follows.concat();
        let sent = ["me", "moved"]
            .map(|of| sends(&format!("{}/{of}", host.plain), &format!("github.com/{of}")));
        let sent = sent.concat();
        let all = format!("{LAX}{follows}{sent}");
        if is_within {
            configures(&home, &within(&home, &all));
        } else {
            configures(&home, &all);
        }
        let (_daemon, mut client) = home.starts();
        let url = "git+https://github.com/me/flows";
        client.does("flowverses.add", json!({ "url": url, "name": "mine" }));
        client.does("flowverses.fetch", json!({ "name": "mine" }));
        let skills = |path: &str| [format!("https://github.com/{path}me/skills#skills")];
        // What is asked where there is no repository, git asks by no such settings.
        if !is_within {
            client.does("flowverses.install", json!({ "flow": "@mine/one" }));
            client.does("envdrivers.install", json!({ "source": "@mine/two" }));
            let said = home.installs(&mut client, "x", &skills(""));
            assert!(said.get("result").is_some(), "{said}");
        }
        host.hears();

        let moved = "git+https://github.com/moved/me/flows";
        let said = client.call("flowverses.add", json!({ "url": moved, "name": "no" }));
        assert_eq!(said["error"]["code"], 400, "{said}");
        if !is_within {
            let said = home.installs(&mut client, "y", &skills("moved/"));
            assert_eq!(said["error"]["code"], 400, "{said}");
        }
        let (_, asked) = host.hears();
        assert!(!asked.is_empty());
        assert!(
            asked.iter().all(|one| one.contains(" /moved/")),
            "{asked:?}"
        );
    }
}

/// REQ-DAEMON-059: nor by `effects.yaml` is what a mirror sends an older git on to asked, where git
/// heeds none of its settings for one address: that is so where a `%` in the password stands for itself.
#[test]
fn req_daemon_059_a_mirror_sends_no_older_git_on_whatever_its_password() {
    for password in ["token", "50%", "a%zz"] {
        let mut home = Home::new();
        repositories(&home, "github.com");
        let host = Host::of(&home);
        let (_, plain) = host.plain.split_once('@').unwrap();
        home.given = [older(&home, plain)].into();
        let mirror = format!("http://token:{password}@{plain}");
        configures(&home, &format!("{LAX}{}", sends(&mirror, "github.com")));
        let (_daemon, mut client) = home.starts();
        let url = "git+https://github.com/moved/me/flows";
        let said = client.call("flowverses.add", json!({ "url": url, "name": "no" }));
        assert_eq!(said["error"]["code"], 400, "{password}: {said}");
        let (_, asked) = host.hears();
        let is_there = |one: &String| one.contains(" /moved/");
        let is_so = !asked.is_empty() && asked.iter().all(is_there);
        assert!(is_so, "{password}: {asked:?}");
    }
}

/// REQ-DAEMON-058: a sign-in that a helper kept for a mirror lets git in; and where it is refused, that
/// is what is said: git has the helper forget it, and would find none if it were asked again.
#[test]
fn req_daemon_058_a_mirror_is_signed_in_to_by_what_a_helper_kept() {
    for (user, password) in [
        ("", "token"),
        ("token@", "token"),
        ("", "stale"),
        ("token@", "stale"),
    ] {
        let home = Home::new();
        repositories(&home, "example.com");
        let host = Host::of(&home);
        let (_, plain) = host.plain.split_once('@').unwrap();
        let kept = home.at("kept");
        put(&kept, &format!("http://token:{password}@{plain}\n"));
        let helper = format!("store --file={}", kept.display());
        let sent = sends(&format!("http://{user}{plain}"), "example.com");
        let settings = format!("{sent}[credential]\n\thelper = {helper}\n");
        configures(&home, &settings);
        let (_daemon, mut client) = home.starts();
        let url = "git+https://example.com/me/flows";
        let said = client.call("flowverses.add", json!({ "url": url, "name": "mine" }));
        if password == "token" {
            assert!(said.get("result").is_some(), "{user}: {said}");
            continue;
        }
        let why = said["error"]["message"].as_str().unwrap();
        assert!(why.contains("Authentication failed for"), "{user}: {why}");
        // `token:stale`, which is sent once.
        let mut sent = host.heard();
        sent.retain(|one| one == "Basic dG9rZW46c3RhbGU=");
        assert_eq!(sent.len(), 1, "{user}");
    }
}

/// REQ-DAEMON-058: a mirror that its URL signs in to by a password that is wrong is asked once more at
/// most, by a git told nothing more to sign in by; and what git says of it is said, without that.
#[test]
fn req_daemon_058_a_mirror_that_lets_nobody_in_is_asked_once_more_at_most() {
    let mut home = Home::new();
    repositories(&home, "example.com");
    let host = Host::of(&home);
    let (_, plain) = host.plain.split_once('@').unwrap();
    let path = std::env::var("PATH").unwrap();
    let calls = home.at("calls");
    std::fs::create_dir(&calls).unwrap();
    let says = format!(
        "case \" $* \" in *' --get-url '*|*' config '*) ;; *//example.com/*)\n\
         {{ echo \" $* \"; env | grep -v '^_=' | sort; }} >'{0}'/$(($(ls '{0}' | wc -l))) ;;\n\
         esac\nPATH='{path}' exec git \"$@\"\n",
        calls.display()
    );
    script(&home.at("programs/git"), &says);
    let path = format!("{}:{path}", home.at("programs").display());
    let given = [
        ("PATH", path.as_str()),
        ("GITHUB_TOKEN", "one"),
        ("GIT_ASKPASS", "/none"),
    ];
    home.given = given.map(|(a, b)| (a.to_owned(), b.to_owned())).into();
    let wrong = host.plain.replace("token:token", "token:mistaken");
    configures(&home, &sends(&wrong, "example.com"));
    let (_daemon, mut client) = home.starts();
    for named in ["flows", "skills"] {
        let said = if named == "flows" {
            let url = "git+https://example.com/me/flows";
            client.call("flowverses.add", json!({ "url": url, "name": "mine" }))
        } else {
            let skills = ["https://example.com/me/skills#skills".to_owned()];
            home.installs(&mut client, "x", &skills)
        };
        assert_eq!(said["error"]["code"], 400, "{said}");
        let why = said["error"]["message"].as_str().unwrap();
        let failed = format!("fatal: Authentication failed for 'http://{plain}/me/{named}");
        assert!(why.contains(&failed), "{why}");
        assert!(!said.to_string().contains("mistaken"), "{said}");
        let asked: Vec<_> = (0..)
            .map_while(|one| std::fs::read_to_string(calls.join(one.to_string())).ok())
            .filter(|one| one.contains(&format!("/me/{named}")))
            .collect();
        let [_, first, again] = &asked[..] else {
            panic!("{asked:#?}");
        };
        let stays = format!("http.http://token@{plain}/me/{named}/.followRedirects=false");
        let more =
            format!(" -c protocol.http.allow=always -c http.followRedirects=false -c {stays}");
        assert!(again.contains(&more), "{again}");
        assert_eq!(&again.replace(&more, ""), first);
    }
}

/// REQ-DAEMON-058: the user's git configuration is all that their git reads: the system's, their
/// own, what either includes and on what condition, and what variables say. The last are not for
/// what somebody else names (REQ-DAEMON-053).
#[test]
fn req_daemon_058_a_mirror_is_known_wherever_git_is_configured() {
    let places = [
        "config",
        "home",
        "included",
        "within",
        "global",
        "system",
        "variables",
    ];
    let mut read = Vec::new();
    for place in places {
        let mut home = Home::new();
        repositories(&home, "github.com");
        let host = Host::of(&home);
        // Nobody is asked where no mirror is known of.
        let sent = sends(&format!("{}/me", host.plain), "github.com/me");
        let apart = home.at("apart");
        put(&apart, &format!("{NOWHERE}{NOBODY}{sent}"));
        let configures = |settings: &str| configures(&home, &format!("{NOBODY}{settings}"));
        configures("");
        let at = apart.display().to_string();
        let given = |name: &str, value: &str| (name.to_owned(), value.to_owned());
        match place {
            "config" => configures(&sent),
            "home" => {
                put(&home.at("user/.gitconfig"), &sent);
                let user = home.at("user").display().to_string();
                home.given.insert("HOME".into(), user);
            }
            "included" => configures(&format!("[include]\n\tpath = {at}\n")),
            "within" => {
                let root = home.env.tmp.path().canonicalize().unwrap();
                let within = format!("[includeIf \"gitdir:{}/\"]\n", root.display());
                configures(&format!("{within}\tpath = {at}\n"));
            }
            "global" => home.given.extend([given("GIT_CONFIG_GLOBAL", &at)]),
            "system" => home.given.extend([given("GIT_CONFIG_SYSTEM", &at)]),
            _ => home.given.extend([
                given("GIT_CONFIG_COUNT", "1"),
                given(
                    "GIT_CONFIG_KEY_0",
                    &format!("url.{}/me/.insteadOf", host.plain),
                ),
                given("GIT_CONFIG_VALUE_0", "https://github.com/me/"),
            ]),
        }
        // Where the user's own git asks: an older one knows nothing of some of these.
        let mut clones = Command::new("git");
        clones.args(["clone", "--quiet", "https://github.com/me/flows"]);
        clones.arg(home.at("probe")).env("GIT_TERMINAL_PROMPT", "0");
        clones.env("XDG_CONFIG_HOME", &home.env.config);
        clones.env("HOME", home.env.tmp.path()).envs(&home.given);
        let cloned = clones.output().unwrap();
        if host.hears().1.is_empty() {
            assert!(!cloned.status.success(), "{place}: {cloned:?}");
            continue;
        }
        read.push(place);
        let (_daemon, mut client) = home.starts();
        let url = "git+https://github.com/me/flows";
        let said = client.call("flowverses.add", json!({ "url": url, "name": "mine" }));
        assert!(said.get("result").is_some(), "{place}: {said}");
        client.does("flowverses.fetch", json!({ "name": "mine" }));
        let (_, asked) = host.hears();
        let is_there = |one: &String| one.starts_with("http /me/flows");
        assert!(asked.iter().any(is_there), "{place}: {asked:?}");
        // Variables say it for what the user names alone.
        let skills = ["https://github.com/me/skills#skills".to_owned()];
        let said = home.installs(&mut client, "x", &skills);
        let is_theirs = place != "variables";
        assert_eq!(said.get("result").is_some(), is_theirs, "{place}: {said}");
        let (_, asked) = host.hears();
        assert_eq!(!asked.is_empty(), is_theirs, "{place}: {asked:?}");
    }
    println!("asked where {read:?} say");
    assert!(read.starts_with(&places[..4]), "{read:?}");
}

/// REQ-DAEMON-058: a scheme the user's own git is never to ask by is not asked by, though that git
/// is told of an address of it.
#[test]
fn req_daemon_058_a_mirror_the_users_git_refuses_is_not_asked() {
    let http = "[protocol \"http\"]\n\tallow = never\n";
    let all = "[protocol]\n\tallow = NEVER\n[protocol \"https\"]\n\tallow = always\n";
    for (never, said_of) in [
        (http, "all"),
        (all, "all"),
        (http, "a place"),
        (http, "a remote"),
    ] {
        let home = Home::new();
        repositories(&home, "github.com");
        let host = Host::of(&home);
        let sent = sends(&format!("{}/me", host.plain), "github.com/me");
        match said_of {
            "all" => configures(&home, &format!("{never}{sent}")),
            "a place" => configures(&home, &within(&home, &format!("{never}{sent}"))),
            _ => {
                let apart = home.at("never");
                put(&apart, never);
                let is_of = "[includeIf \"hasconfig:remote.*.url:https://github.com/**\"]";
                let never = format!("{is_of}\n\tpath = {}\n", apart.display());
                configures(&home, &format!("{NOBODY}{sent}{never}"));
                // An older git knows of no such condition, and asks.
                let mut clones = Command::new("git");
                clones.args(["clone", "--quiet", "https://github.com/me/flows"]);
                clones.arg(home.at("probe")).env("GIT_TERMINAL_PROMPT", "0");
                clones.env("XDG_CONFIG_HOME", &home.env.config);
                clones.env("HOME", home.env.tmp.path());
                if clones.output().unwrap().status.success() {
                    println!("this git knows no settings by a remote");
                    continue;
                }
                assert_eq!(host.hears().1, [""; 0]);
            }
        }
        let (_daemon, mut client) = home.starts();
        let url = "git+https://github.com/me/flows";
        let said = client.call("flowverses.add", json!({ "url": url, "name": "mine" }));
        assert_eq!(said["error"]["code"], 400, "{never}: {said}");
        let why = said["error"]["message"].as_str().unwrap();
        assert!(why.contains("'http' not allowed"), "{never}: {why}");
        assert_eq!(host.hears().1, [""; 0], "{never}");
    }
}

/// REQ-DAEMON-058: where the user's git only pushes to another address, or asks there for another
/// host, what is fetched is asked of the host that is named.
#[test]
fn req_daemon_058_a_mirror_that_is_pushed_to_is_not_asked() {
    let mut home = Home::new();
    let host = Host::of(&home);
    let named = host.at.replace("https://", "");
    repositories(&home, &named);
    let pushes = sends(&host.plain, &named).replace("insteadOf", "pushInsteadOf");
    let others = sends(&host.plain, "github.com");
    let signs = home.at("signs");
    script(&signs, "echo username=x\necho password=token\n");
    let signs = format!("[credential]\n\thelper = {}\n", signs.display());
    configures(&home, &format!("{pushes}{others}{signs}"));
    home.given = [host.trusted()].into();
    let (_daemon, mut client) = home.starts();
    let url = format!("git+{}/me/flows", host.at);
    client.does("flowverses.add", json!({ "url": url, "name": "mine" }));
    client.does("flowverses.install", json!({ "flow": "@mine/one" }));
    let skills = [format!("{}/me/skills#skills", host.at)];
    let said = home.installs(&mut client, "x", &skills);
    assert!(said.get("result").is_some(), "{said}");
    let (_, asked) = host.hears();
    let is_secure = |one: &String| one.starts_with("https ");
    assert!(
        !asked.is_empty() && asked.iter().all(is_secure),
        "{asked:?}"
    );
}

/// REQ-DAEMON-059 (A server that sends git on to plain http): nothing is asked over http that a
/// server asked over https sends git on to, whoever named it and whatever the user's git allows; nor,
/// by `effects.yaml`, what the user's own mirror sends it on to.
#[test]
fn req_daemon_059_nothing_is_fetched_over_http_by_a_redirect() {
    let variables = [
        ("GIT_CONFIG_COUNT", "1"),
        ("GIT_CONFIG_KEY_0", "protocol.http.allow"),
        ("GIT_CONFIG_VALUE_0", "always"),
    ];
    let variables = variables.map(|(name, value)| (name.to_owned(), value.to_owned()));
    for (settings, is_mirrored) in [("", false), (LAX, false), (LAX, true)] {
        let mut home = Home::new();
        let host = Host::of(&home);
        let named = "example.com";
        repositories(&home, &format!("{named}/moved"));
        let mirror = if is_mirrored { &host.plain } else { &host.at };
        let mirror = mirror.replace("//127", "//token:token@127");
        // The flowverse whose refs are sent on is where it is said to be.
        let is_there = format!("{mirror}/me/flows");
        let of_flows = format!("[url \"{is_there}\"]\n\tinsteadOf = https://{named}/me/flows\n");
        let sent = sends(&mirror, named);
        configures(&home, &format!("{settings}{sent}{of_flows}"));
        home.given = [host.trusted()].into();
        if !settings.is_empty() {
            home.given.extend(variables.clone());
        }
        let (_daemon, mut client) = home.starts();
        let what = format!("{is_mirrored} {settings:?}");
        let url = |of: &str| format!("git+https://{named}/{of}");
        client.does(
            "flowverses.add",
            json!({ "url": url("me/flows"), "name": "mine" }),
        );
        let asks = [
            (
                "flowverses.add",
                json!({ "url": url("moved/me/flows"), "name": "no" }),
            ),
            ("flowverses.install", json!({ "flow": "@mine/one" })),
            ("envdrivers.install", json!({ "source": "@mine/two" })),
            (
                "envdrivers.install",
                json!({ "source": url("moved/me/two") }),
            ),
        ];
        for (method, params) in asks {
            let said = client.call(method, params);
            assert_eq!(said["error"]["code"], 400, "{what}: {said}");
        }
        let skills = [format!("https://{named}/moved/me/skills#skills")];
        let said = home.installs(&mut client, "x", &skills);
        assert_eq!(said["error"]["code"], 400, "{what}: {said}");
        let (_, asked) = host.hears();
        let (moved, all): (Vec<_>, Vec<_>) = asked.iter().partition(|one| one.contains(" /moved/"));
        assert!(!moved.is_empty(), "{what}: {asked:?}");
        let is_sent_on = |one: &&&String| match is_mirrored {
            true => !one.contains("/me/flows"),
            false => one.starts_with("http "),
        };
        let sent_on: Vec<_> = all.iter().filter(is_sent_on).collect();
        assert!(sent_on.is_empty(), "{what}: {sent_on:?}");
    }
}

/// REQ-DAEMON-059: nor is a backup fetched or pushed over http that a server asked over https sends git
/// on to, whatever the user's git allows; while a target is backed up to over https, and, by
/// REQ-DAEMON-074 (A mirror of the user's own), over http where the user's own git leads there.
#[test]
fn req_daemon_059_no_backup_goes_over_http_by_a_redirect() {
    const EPIC: &str = "20260102T000000.000Z-aaaaaa";
    let variables = [
        ("GIT_CONFIG_COUNT", "1"),
        ("GIT_CONFIG_KEY_0", "protocol.http.allow"),
        ("GIT_CONFIG_VALUE_0", "always"),
    ];
    let variables = variables.map(|(name, value)| (name.to_owned(), value.to_owned()));
    for (settings, led) in [
        ("", "sent on"),
        (LAX, "sent on"),
        ("", "sent on by git's helper"),
        ("", "sent on as it pushes"),
        (LAX, "sent on as it pushes"),
        ("", "over https"),
        ("", "to a mirror"),
        (LAX, "to a mirror"),
    ] {
        let of_epics = written::Home::new();
        let epic = of_epics.epic(EPIC);
        let mut home = Home {
            env: of_epics.env,
            given: Default::default(),
        };
        let kept = home.at("srv/me/kept");
        std::fs::create_dir_all(&kept).unwrap();
        git(&kept, &["init", "--quiet", "--bare"]);
        git(&kept, &["config", "http.receivepack", "true"]);
        let host = Host::of(&home);
        let secure = host.at.replace("//", "//token:token@");
        let sent = match led {
            "sent on" => sends(&format!("{secure}/moved"), "example.com"),
            "sent on by git's helper" => sends(&format!("https::{secure}/moved"), "example.com"),
            // What it holds is fetched on this machine.
            "sent on as it pushes" => {
                let there = sends(&home.at("srv").display().to_string(), "example.com");
                let pushes = sends(&format!("{secure}/moved"), "example.com");
                there + &pushes.replace("insteadOf", "pushInsteadOf")
            }
            "over https" => sends(&secure, "example.com"),
            _ => sends(&host.plain, "example.com"),
        };
        configures(&home, &format!("{settings}{sent}"));
        home.given = [host.trusted()].into();
        if !settings.is_empty() {
            home.given.extend(variables.clone());
        }
        let target = "[[backup.targets]]\nname = \"own\"\nurl = \"https://example.com/me/kept\"\n";
        put(&home.env.settings_toml(), target);
        let (_daemon, mut client) = home.starts();
        client.does("runs.backup", json!({ "name": EPIC, "to": ["own"] }));
        let until = Instant::now() + Duration::from_secs(60);
        let went = loop {
            let mut went = epic.record();
            went.retain(|one| one["event"] == "backed");
            if let Some(went) = went.pop() {
                break went;
            }
            assert!(Instant::now() < until, "{led}: nothing is backed up");
            std::thread::sleep(Duration::from_millis(20));
        };
        let (_, asked) = host.hears();
        let what = format!("{led} {settings:?}: {went} {asked:?}");
        let is_sent_on = led.starts_with("sent on");
        assert_eq!(went["ok"], !is_sent_on, "{what}");
        let by = if led == "to a mirror" {
            "http "
        } else {
            "https "
        };
        assert!(!asked.is_empty(), "{what}");
        assert!(asked.iter().all(|one| one.starts_with(by)), "{what}");
        if is_sent_on {
            let why = went["error"].as_str().unwrap();
            assert!(why.contains("Protocol \"http\""), "{what}");
        }
    }
}

/// REQ-DAEMON-059: nor is a part of a repository, where a server has git fetch it from elsewhere: by
/// a bundle or a pack that it names the address of, to a git that takes them.
#[test]
fn req_daemon_059_no_part_of_a_repository_is_fetched_over_http_as_a_server_says() {
    for (part, is_mirrored) in [
        ("bundle", false),
        ("bundle", true),
        ("pack", false),
        ("pack", true),
    ] {
        let mut home = Home::new();
        repositories(&home, "example.com");
        let host = Host::of(&home);
        let at = home.at("srv/me/flows");
        let elsewhere = format!("{}/elsewhere", host.plain);
        let mut asks = Command::new("git");
        let holds = asks.arg("-C").arg(&at).args(["rev-parse", "HEAD:hmz.toml"]);
        let holds = String::from_utf8(holds.output().unwrap().stdout).unwrap();
        let pack = format!("{} {} {elsewhere}", holds.trim(), "0".repeat(40));
        let offers: &[(&str, &str)] = match part {
            "bundle" => &[
                ("uploadpack.advertiseBundleURIs", "true"),
                ("bundle.version", "1"),
                ("bundle.mode", "all"),
                ("bundle.one.uri", &elsewhere),
            ],
            _ => &[
                ("uploadpack.allowSidebandAll", "true"),
                ("uploadpack.blobPackfileUri", &pack),
            ],
        };
        for (name, value) in offers {
            git(&at, &["config", name, value]);
        }
        let mirror = if is_mirrored { &host.plain } else { &host.at };
        let mirror = mirror.replace("//127", "//token:token@127");
        configures(&home, &format!("{LAX}{}", sends(&mirror, "example.com")));
        home.given = [host.trusted()].into();
        let (_daemon, mut client) = home.starts();
        let url = "git+https://example.com/me/flows";
        let said = client.call("flowverses.add", json!({ "url": url, "name": "mine" }));
        let (_, asked) = host.hears();
        let what = format!("{part} {is_mirrored}: {asked:?} {said}");
        assert!(!asked.is_empty(), "{what}");
        assert!(
            !asked.iter().any(|one| one.contains("/elsewhere")),
            "{what}"
        );
        if is_mirrored {
            assert!(said.get("result").is_some(), "{what}");
        }
    }
}
