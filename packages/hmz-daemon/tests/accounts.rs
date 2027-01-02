//! Black-box tests of `accounts.*`, over harness drivers that answer what they are written to.

mod common;

use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::drivers::{Driver, daemon, settings};
use common::pythons::script;
use common::{DaemonGuard, IsolatedEnv, RpcClient};

const KEY: &str = "sk-a-secret-nobody-reads";

/// A home whose drivers are `one`, of every way in there is, and `two`, which reads the same key.
struct Home {
    daemon: Option<DaemonGuard>,
    env: IsolatedEnv,
    one: Driver,
    two: Driver,
}

impl Home {
    fn new() -> Self {
        Self::with("")
    }

    fn with(said: &str) -> Self {
        let env = IsolatedEnv::new();
        settings(&env, said);
        let ways = json!([
            {"name": "key", "about": "a key",
             "asks": [{"env": "OPENAI_API_KEY", "about": "the key", "secret": true}]},
            {"name": "gateway", "about": "a gateway",
             "asks": [
                {"env": "OPENAI_API_KEY", "about": "the key", "secret": true},
                {"env": "OPENAI_BASE_URL", "about": "where it is", "fixed": "https://one.example"}],
             "sets": [["ONE_GATEWAY", "1"]], "args": ["--at", "{OPENAI_BASE_URL}"]},
            {"name": "sign-in", "about": "its own sign-in", "argv": ["one", "login"]},
            {"name": "paste", "about": "a key it is read", "argv": ["one", "login", "--with-key"],
             "asks": [{"env": "ONE_PASTED", "about": "the key", "secret": true, "keep": false},
                      {"env": "ONE_REGION", "about": "where"}],
             "stdin": "ONE_PASTED"},
        ]);
        let one = json!({
            "profile": {"ways": ways},
            "accounts": {"local": "its own", "unaccounted": "none here"},
        });
        let one = Driver::install(&env, "one", 10, &["first"], one);
        let two = json!({
            "profile": {
                "ways": [{"name": "token", "about": "a token",
                          "asks": [{"env": "OPENAI_API_KEY", "about": "it", "secret": true}]}],
                "ambient": ["OPENAI_API_BASE"],
            },
            "accounts": {"ways": "own"},
        });
        let two = Driver::install(&env, "two", 5, &[], two);
        Self {
            daemon: Some(daemon(&env)),
            env,
            one,
            two,
        }
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    fn restarts(&mut self) {
        self.daemon.take();
        self.daemon = Some(daemon(&self.env));
    }

    fn kept(&self, cli: &str, name: &str) -> PathBuf {
        self.env.data.join("hmz/providers").join(cli).join(name)
    }

    fn written(&self, cli: &str, name: &str) -> String {
        std::fs::read_to_string(self.kept(cli, name).join("provider.json")).unwrap()
    }
}

fn mode(at: &Path) -> u32 {
    at.metadata().unwrap().permissions().mode() & 0o777
}

fn account<'a>(listed: &'a Value, cli: &str, name: &str) -> &'a Value {
    let mut all = listed["accounts"].as_array().unwrap().iter();
    all.find(|one| one["cli"] == cli && one["name"] == name)
        .unwrap_or_else(|| panic!("no {cli}@{name} in {listed}"))
}

fn makes(client: &mut RpcClient, name: &str) -> Value {
    let answers = json!({"OPENAI_API_KEY": KEY});
    let asked = json!({"cli": "one", "name": name, "way": "key", "answers": answers});
    client.does("accounts.create", asked)
}

fn refused(client: &mut RpcClient, method: &str, params: Value, code: i64, why: &str) {
    let said = client.call(method, params);
    assert_eq!(said["error"]["code"], code, "{said}");
    assert_eq!(said["error"]["message"], why);
}

/// The session a driver is asked to open for a turn of this agent.
fn opened(home: &Home, client: &mut RpcClient, agent: &str) -> Value {
    let before = home.one.asked("session.open").len();
    let workspace = json!({"workspace": home.env.workspace});
    let mut given = workspace.clone();
    (given["agent"], given["task"]) = (json!(agent), json!("go"));
    client.does("chat.start", given);
    let until = Instant::now() + Duration::from_secs(30);
    let opened = loop {
        if let Some(one) = home.one.asked("session.open").get(before) {
            break one.clone();
        }
        assert!(Instant::now() < until, "no session was opened");
        std::thread::sleep(Duration::from_millis(20));
    };
    client.call("hosts.stop", workspace);
    opened
}

/// REQ-DAEMON-040: kept in a directory only its owner reads, for every later daemon, and named by
/// its variables alone.
#[test]
fn an_account_is_kept_for_every_later_daemon() {
    let mut home = Home::new();
    let mut client = home.client();
    let listed = makes(&mut client, "work");
    assert!(!listed.to_string().contains(KEY));
    let one = account(&listed, "one", "work");
    assert_eq!(one["sets"], json!(["OPENAI_API_KEY"]));
    assert_eq!(
        (&one["way"], &one["usable"], &one["asked"]),
        (&json!("key"), &json!(true), &json!(""))
    );
    let at = home.kept("one", "work");
    for one in [
        &at,
        at.parent().unwrap(),
        at.parent().unwrap().parent().unwrap(),
    ] {
        assert_eq!(mode(one), 0o700, "{}", one.display());
    }
    assert_eq!(mode(&at.join("provider.json")), 0o600);
    let made = one["made"].as_str().unwrap();
    let whole = format!(
        "{{\n  \"cli\": \"one\",\n  \"name\": \"work\",\n  \"way\": \"key\",\n  \"env\": {{\n    \
         \"OPENAI_API_KEY\": \"{KEY}\"\n  }},\n  \"args\": [],\n  \"made\": \"{made}\"\n}}\n"
    );
    assert_eq!(home.written("one", "work"), whole);

    home.restarts();
    let mut client = home.client();
    let again = client.does("accounts.list", json!({}));
    assert_eq!(
        account(&again, "one", "work"),
        account(&listed, "one", "work")
    );

    // And a turn is had as it.
    let opened = opened(&home, &mut client, "one@work/m");
    let as_whom = &opened["agent"]["account"];
    assert_eq!(as_whom["name"], "work", "{opened}");
    assert_eq!(as_whom["env"]["OPENAI_API_KEY"], KEY);
    assert_eq!(as_whom["directory"], json!(at));
}

/// `accounts.list`: the machine's own last of each CLI that has others, and how each is made.
#[test]
fn accounts_are_listed_by_cli_with_every_way_in() {
    let home = Home::with("[clis.mine]\ncommand = [\"mine\", \"--acp\"]\n");
    let mut client = home.client();
    let none = client.does("accounts.list", json!({}));
    assert_eq!(none["accounts"], json!([]));
    let clis: Vec<_> = none["backends"].as_array().unwrap().iter().collect();
    let named: Vec<_> = clis
        .iter()
        .map(|one| one["cli"].as_str().unwrap())
        .collect();
    let ours: Vec<_> = named
        .iter()
        .filter(|one| ["one", "two", "mine"].contains(one))
        .collect();
    assert_eq!(ours, [&"two", &"one", &"mine"]);
    let of = |cli: &str| *clis.iter().find(|one| one["cli"] == cli).unwrap();
    assert_eq!(
        of("one")["accounting"],
        json!({"local": "its own", "unaccounted": "none here"})
    );
    let ways = |cli: &str| -> Vec<(String, bool)> {
        let all = of(cli)["ways"].as_array().unwrap().iter();
        all.map(|one| {
            (
                one["name"].as_str().unwrap().into(),
                one["terminal"] == true,
            )
        })
        .collect()
    };
    let said = [
        ("key", false),
        ("gateway", false),
        ("sign-in", true),
        ("paste", true),
        ("env", false),
    ];
    assert_eq!(ways("one"), said.map(|(name, own)| (name.to_owned(), own)));
    assert_eq!(ways("two"), [("token".to_owned(), false)]);
    assert_eq!(ways("mine"), [("env".to_owned(), false)]);
    let asks = &of("one")["ways"][1]["asks"][1];
    let whole = json!({"env": "OPENAI_BASE_URL", "about": "where it is", "secret": false,
                       "fixed": "https://one.example"});
    assert_eq!(asks, &whole);

    makes(&mut client, "b");
    let listed = makes(&mut client, "a");
    let named: Vec<_> = listed["accounts"].as_array().unwrap().iter().collect();
    let named: Vec<_> = named
        .iter()
        .map(|one| one["name"].as_str().unwrap())
        .collect();
    assert_eq!(named, ["a", "b", ""]);
    let own = account(&listed, "one", "");
    assert_eq!((&own["way"], &own["serves"]), (&json!(""), &json!([])));
    assert_eq!(account(&listed, "one", "a")["serves"], json!(["two"]));
}

/// REQ-DAEMON-040: a name that is taken leaves the first as it was.
#[test]
fn a_name_that_is_taken_is_a_conflict() {
    let home = Home::new();
    let mut client = home.client();
    makes(&mut client, "work");
    let was = home.written("one", "work");
    let answers = json!({"OPENAI_API_KEY": "another"});
    let again = json!({"cli": "one", "name": "work", "way": "key", "answers": answers});
    let taken = "one has an account called work already.";
    refused(&mut client, "accounts.create", again, 409, taken);
    let login = json!({"cli": "one", "name": "work", "way": "sign-in"});
    let taken = "one has an account called work already, made by key.";
    refused(&mut client, "accounts.login", login, 409, taken);
    assert_eq!(home.written("one", "work"), was);
}

/// `accounts.create`: 400 for an unknown or terminal way, an unanswered variable, an invalid name.
#[test]
fn what_makes_no_account_is_refused() {
    let home = Home::new();
    let mut client = home.client();
    let asks = |cli: &str, name: &str, way: &str| json!({"cli": cli, "name": name, "way": way});
    for (asked, why) in [
        (asks("nope", "a", "key"), "nope has no way in called key."),
        (asks("one", "a", "nope"), "one has no way in called nope."),
        (asks("one", "a", "key"), "key still needs OPENAI_API_KEY."),
        (
            asks("one", "a", "sign-in"),
            "sign-in runs one's own sign-in, which needs a terminal: make it from /settings in \
             hmz.",
        ),
        (
            json!({"cli": "one", "name": "../a", "way": "env", "answers": {"A": "b"}}),
            "'../a' is not a valid account name: letters, digits, dot, dash and underscore, \
             starting with a letter or a digit",
        ),
    ] {
        refused(&mut client, "accounts.create", asked, 400, why);
    }
    assert!(!home.env.data.join("hmz/providers").exists());
}

/// REQ-DAEMON-040: a name that is no plain name of a directory is refused, by a sign-in too, before
/// anything of it is written; and one that is is taken.
#[test]
fn a_name_no_account_may_have_is_refused() {
    let home = Home::new();
    let mut client = home.client();
    for name in ["..", ".hidden", "a b", "-x", "a/b", "a\n"] {
        let asked = json!({"cli": "one", "name": name, "way": "env", "answers": {"A": "b"}});
        let login = json!({"cli": "one", "name": name, "way": "sign-in"});
        for (method, asked) in [("accounts.create", asked), ("accounts.login", login)] {
            let said = client.call(method, asked);
            assert_eq!(said["error"]["code"], 400, "{method} {name:?}: {said}");
            let why = said["error"]["message"].as_str().unwrap();
            assert!(why.contains(" is not a valid account name: "), "{why}");
        }
    }
    assert!(!home.env.data.join("hmz/providers").exists());
    for name in ["a.b-c_1", "9"] {
        account(&makes(&mut client, name), "one", name);
    }
    let login = json!({"cli": "one", "name": "8.z", "way": "sign-in"});
    client.does("accounts.login", login);
    account(&client.does("accounts.list", json!({})), "one", "8.z");
}

/// REQ-DAEMON-040: one of variables of somebody's own keeps those it had when another is given, and
/// so does one whose file says no way.
#[test]
fn an_account_of_any_variables_keeps_those_it_had() {
    let home = Home::new();
    let mut client = home.client();
    let had = json!({"OPENAI_API_BASE": "1", "OPENAI_API_KEY": "2"});
    let asked = json!({"cli": "one", "name": "own", "way": "env", "answers": had});
    client.does("accounts.create", asked);
    let at = home.kept("one", "bare");
    std::fs::create_dir(&at).unwrap();
    let bare = json!({"cli": "one", "name": "bare", "env": had}).to_string();
    std::fs::write(at.join("provider.json"), bare).unwrap();
    for name in ["own", "bare"] {
        let copied = json!({"cli": "one", "name": name, "into": "two"});
        account(&client.does("accounts.copy", copied), "two", name);
        let answers = json!({"NOBODY_ASKS": "3", "OPENAI_API_KEY": "4"});
        let asked = json!({"cli": "one", "name": name, "answers": answers});
        let listed = client.does("accounts.correct", asked);
        let one = account(&listed, "one", name);
        let sets = json!(["NOBODY_ASKS", "OPENAI_API_BASE", "OPENAI_API_KEY"]);
        assert_eq!((&one["way"], &one["sets"]), (&json!("env"), &sets));
        let written: Value = serde_json::from_str(&home.written("one", name)).unwrap();
        let env = json!({"OPENAI_API_BASE": "1", "OPENAI_API_KEY": "4", "NOBODY_ASKS": "3"});
        assert_eq!((&written["env"], &written["args"]), (&env, &json!([])));
    }
    // One left empty is not one of them.
    let some = json!({"OPENAI_API_KEY": "1", "OPENAI_API_BASE": ""});
    let asked = json!({"cli": "one", "name": "some", "way": "env", "answers": some});
    let listed = client.does("accounts.create", asked);
    let sets = json!(["OPENAI_API_KEY"]);
    assert_eq!(account(&listed, "one", "some")["sets"], sets);
}

/// Accounts are not kept in the settings, and need none that can be read.
#[test]
fn accounts_are_there_whatever_the_settings_are() {
    let home = Home::new();
    let mut client = home.client();
    std::fs::write(home.env.settings_toml(), "nous = [").unwrap();
    let listed = makes(&mut client, "work");
    account(&listed, "one", "work");
    let models = json!([{"name": "m", "efforts": ["high"]}]);
    home.one.says("models.json", &json!({"work": models}));
    client.does("accounts.models", json!({"cli": "one", "name": "work"}));
    let asked = json!({"cli": "one", "way": "key"});
    assert_eq!(
        client.does("accounts.preview", asked)["serves"],
        json!(["two"])
    );
    client.does(
        "accounts.login",
        json!({"cli": "one", "name": "me", "way": "sign-in"}),
    );
    let answers = json!({"OPENAI_API_KEY": "sk-new"});
    client.does(
        "accounts.correct",
        json!({"cli": "one", "name": "work", "answers": answers}),
    );
    client.does(
        "accounts.copy",
        json!({"cli": "one", "name": "work", "into": "two"}),
    );
    client.does("accounts.remove", json!({"cli": "one", "name": "work"}));
    let listed = client.does("accounts.list", json!({}));
    account(&listed, "two", "work");
    let settings = std::fs::read_to_string(home.env.settings_toml()).unwrap();
    assert_eq!(settings, "nous = [");
}

/// A sign-in that cannot be begun makes no account, and changes none.
#[test]
fn a_sign_in_that_cannot_begin_leaves_no_account() {
    let env = IsolatedEnv::new();
    settings(&env, "");
    let ways = json!([
        {"name": "sign-in", "about": "", "argv": ["one", "login"],
         "asks": [{"env": "ONE_REGION", "about": "where", "fixed": "here"}]},
        {"name": "key", "about": "", "asks": [{"env": "KEY", "about": ""}]},
    ]);
    // Its first `=/` would be taken for the end of the path that is answered.
    let also = json!({"profile": {"ways": ways, "creds": ["odd=/auth.json"]}});
    Driver::install(&env, "one", 1, &[], also);
    let _daemon = daemon(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let mut fails = |region: &str| {
        let answers = json!({"ONE_REGION": region});
        let asked = json!({"cli": "one", "name": "me", "way": "sign-in", "answers": answers});
        let said = client.call("accounts.login", asked);
        assert_eq!(said["error"]["code"], 400, "{said}");
        client.does("accounts.list", json!({}))["accounts"].clone()
    };
    assert_eq!(fails(""), json!([]));
    let at = env.data.join("hmz/providers/one/me");
    assert!(!at.exists());

    // One that was there, made while it could begin, is as it was.
    std::fs::create_dir_all(&at).unwrap();
    let was = json!({"way": "sign-in", "env": {"ONE_REGION": "here"}}).to_string();
    std::fs::write(at.join("provider.json"), &was).unwrap();
    assert_eq!(fails("there").as_array().unwrap().len(), 2);
    assert_eq!(
        std::fs::read_to_string(at.join("provider.json")).unwrap(),
        was
    );
}

/// A way's fixed answers, what it always sets and what it adds to the command line are written.
#[test]
fn an_account_holds_what_its_way_says() {
    let home = Home::new();
    let mut client = home.client();
    let answers = json!({"OPENAI_API_KEY": KEY, "OPENAI_BASE_URL": ""});
    let asked = json!({"cli": "first", "name": "g", "way": "gateway", "answers": answers});
    let listed = client.does("accounts.create", asked);
    let sets = json!(["ONE_GATEWAY", "OPENAI_API_KEY", "OPENAI_BASE_URL"]);
    assert_eq!(account(&listed, "one", "g")["sets"], sets);
    let written: Value = serde_json::from_str(&home.written("one", "g")).unwrap();
    assert_eq!(written["args"], json!(["--at", "https://one.example"]));
    assert_eq!(written["env"]["ONE_GATEWAY"], "1");

    // Corrected, what is unanswered stays and what the command line says follows.
    let answers = json!({"OPENAI_BASE_URL": "https://two.example", "OPENAI_API_KEY": ""});
    let asked = json!({"cli": "one", "name": "g", "answers": answers});
    let listed = client.does("accounts.correct", asked);
    assert!(!listed.to_string().contains(KEY));
    let written: Value = serde_json::from_str(&home.written("one", "g")).unwrap();
    assert_eq!(written["args"], json!(["--at", "https://two.example"]));
    assert_eq!(written["env"]["OPENAI_API_KEY"], KEY);
    // A turn as it is given what is written.
    let session = opened(&home, &mut client, "one@g/m");
    let as_whom = &session["agent"]["account"];
    assert_eq!(as_whom["args"], json!(["--at", "https://two.example"]));
    assert_eq!(as_whom["env"]["ONE_GATEWAY"], "1");
    let asked = json!({"cli": "one", "name": "g", "answers": {"Z": "1", "A": "1"}});
    let why = "gateway asks nothing called A, Z.";
    refused(&mut client, "accounts.correct", asked, 400, why);
    for (name, called) in [("x", "x"), ("", "of this machine")] {
        let asked = json!({"cli": "one", "name": name});
        let why = format!("one has no account called {called} to correct.");
        refused(&mut client, "accounts.correct", asked, 404, &why);
    }
}

/// `accounts.correct` where the driver was updated since: the new one is asked at once, an answer
/// no way keeps is not written, and what a way no longer offered added stays.
#[test]
fn an_account_is_corrected_as_the_driver_now_says() {
    let home = Home::new();
    let mut client = home.client();
    let answers = json!({"OPENAI_API_KEY": KEY});
    let asked = json!({"cli": "one", "name": "g", "way": "gateway", "answers": answers});
    client.does("accounts.create", asked);

    let ways = json!([{"name": "once", "about": "a key, and a code asked for each time", "asks": [
        {"env": "OPENAI_API_KEY", "about": "the key", "secret": true},
        {"env": "ONE_CODE", "about": "the code", "secret": true, "keep": false}]}]);
    let info = json!({"profile": {"ways": ways}});
    let one = Driver::install(&home.env, "one", 10, &["first"], info);
    let listed = client.does("accounts.list", json!({}));
    let mut backends = listed["backends"].as_array().unwrap().iter();
    let shown = backends.find(|shown| shown["cli"] == "one").unwrap();
    assert_eq!(shown["ways"][0]["name"], "once");
    let begun = one.asked("driver.hello");
    assert_eq!(
        begun.len(),
        2,
        "the process of the old package answers no more"
    );

    let asked = json!({"cli": "one", "name": "g", "answers": {"OPENAI_API_KEY": "sk-new"}});
    client.does("accounts.correct", asked);
    let written: Value = serde_json::from_str(&home.written("one", "g")).unwrap();
    assert_eq!(written["env"]["OPENAI_API_KEY"], "sk-new");
    assert_eq!(written["args"], json!(["--at", "https://one.example"]));

    let answers = json!({"OPENAI_API_KEY": KEY, "ONE_CODE": "1234"});
    let asked = json!({"cli": "one", "name": "o", "way": "once", "answers": answers});
    client.does("accounts.create", asked);
    let asked = json!({"cli": "one", "name": "o", "answers": {"ONE_CODE": "5678"}});
    let listed = client.does("accounts.correct", asked);
    assert_eq!(
        account(&listed, "one", "o")["sets"],
        json!(["OPENAI_API_KEY"])
    );
    assert!(!home.written("one", "o").contains("5678"));
}

/// `accounts.login`: the account made, and the command its CLI's own sign-in is.
#[test]
fn a_sign_in_is_handed_back_to_run_at_a_terminal() {
    let home = Home::new();
    let mut client = home.client();
    let asked = json!({"cli": "one", "name": "me", "way": "sign-in"});
    let said = client.does("accounts.login", asked.clone());
    let cwd = home.kept("one", "me");
    let whole = json!({"argv": ["one", "login"], "env": {}, "cwd": cwd});
    assert_eq!(said, whole);
    let was = home.written("one", "me");
    assert_eq!(
        client.does("accounts.login", asked),
        whole,
        "it is signed in again"
    );
    assert_eq!(home.written("one", "me"), was);
    let correct = json!({"cli": "one", "name": "me"});
    let why = "me runs one's own sign-in, which needs a terminal: sign in again from /settings \
               in hmz.";
    refused(&mut client, "accounts.correct", correct, 400, why);

    // What the command reads is handed over beside it, never on its line nor in the account.
    let answers = json!({"ONE_PASTED": KEY, "ONE_REGION": "here"});
    let asked = json!({"cli": "one", "name": "p", "way": "paste", "answers": answers});
    let said = client.does("accounts.login", asked);
    let fed = "printf \"%s\\n\" \"$ONE_PASTED\" | { unset ONE_PASTED; exec \"$@\"; }";
    let argv = json!(["/bin/sh", "-c", fed, "sh", "one", "login", "--with-key"]);
    assert_eq!(said["argv"], argv);
    assert_eq!(
        said["env"],
        json!({"ONE_REGION": "here", "ONE_PASTED": KEY})
    );
    assert!(!home.written("one", "p").contains(KEY));
    let listed = client.does("accounts.list", json!({}));
    assert_eq!(account(&listed, "one", "p")["sets"], json!(["ONE_REGION"]));

    let mut number = json!({"cli": "one", "name": "q", "way": "paste"});
    number["answers"] = json!({"ONE_PASTED": 1, "ONE_REGION": "here"});
    let why = "Say each answer as text.";
    refused(&mut client, "accounts.login", number, 400, why);
    let asks = |name: &str, way: &str| json!({"cli": "one", "name": name, "way": way});
    for (asked, why) in [
        (asks("", "sign-in"), "Name the account of one to sign in."),
        (asks("q", "nope"), "one has no way in called nope."),
        (
            asks("q", "paste"),
            "paste still needs ONE_PASTED, ONE_REGION.",
        ),
        (
            asks("q", "key"),
            "key runs no command of its own: make it with accounts.create.",
        ),
    ] {
        refused(&mut client, "accounts.login", asked, 400, why);
    }
}

/// Its credentials land in the account's own directory: the command answers those paths there.
#[test]
fn a_sign_in_writes_into_the_account() {
    let env = IsolatedEnv::new();
    let coganchor = env.tmp.path().join("coganchor");
    script(&coganchor, "exit 1");
    settings(
        &env,
        &format!("coganchor = {:?}\n", coganchor.display().to_string()),
    );
    let ways = json!([{"name": "sign-in", "about": "", "argv": ["one", "login", "{HOW}"],
                       "asks": [{"env": "HOW", "about": "", "fixed": "device"}]}]);
    let creds = json!(["auth.json", "~/.one.json", "config/one/token"]);
    let also = json!({"profile": {"ways": ways, "creds": creds}});
    Driver::install(&env, "one", 1, &[], also);
    // No interpreter is asked for.
    let _daemon = daemon(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();

    let asked = json!({"cli": "one", "name": "me", "way": "sign-in"});
    let said = client.does("accounts.login", asked);
    let argv: Vec<String> = serde_json::from_value(said["argv"].clone()).unwrap();
    let kept = env.data.join("hmz/providers/one/me");
    let home = env.tmp.path();
    let pairs = [
        (env.config.join("one/token"), "config/one/token"),
        (home.join(".one/auth.json"), "home/auth.json"),
        (home.join(".one.json"), "user/.one.json"),
    ];
    let mut map: Vec<_> = pairs
        .iter()
        .map(|(at, under)| {
            (
                at.display().to_string(),
                kept.join(under).display().to_string(),
            )
        })
        .collect();
    map.sort_by_key(|one| std::cmp::Reverse(one.0.len()));
    let maps = map
        .iter()
        .flat_map(|(at, to)| ["--map".to_owned(), format!("{at}={to}")]);
    let whole = [
        vec![
            coganchor.display().to_string(),
            "internal".to_owned(),
            "plain".to_owned(),
        ],
        maps.collect(),
        ["--", "one", "login", "device"].map(str::to_owned).to_vec(),
    ];
    assert_eq!(argv, whole.concat());
    for one in ["home", "user", "config/one"] {
        assert_eq!(mode(&kept.join(one)), 0o700, "{one}");
    }
}

/// One whose sign-in is, or is in, a link that a session on it left is not signed in again: the new
/// one would be written into the account that leads to.
/// However the directory of all accounts is named.
#[test]
fn a_sign_in_is_not_written_through_a_link() {
    for named in ["data", "state/../data"] {
        not_written_through_a_link(named);
    }
}

fn not_written_through_a_link(data: &str) {
    let mut env = IsolatedEnv::new();
    env.data = env.tmp.path().join(data);
    let coganchor = env.tmp.path().join("coganchor");
    script(&coganchor, "exit 1");
    settings(
        &env,
        &format!("coganchor = {:?}\n", coganchor.display().to_string()),
    );
    let ways = json!([{"name": "sign-in", "about": "", "argv": ["one", "login"]}]);
    let also = json!({"profile": {"ways": ways, "creds": ["auth.json"]}});
    Driver::install(&env, "one", 1, &[], also);
    let _daemon = daemon(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let accounts = env.data.join("hmz/providers/one");
    let theirs = accounts.join("personal/home");
    std::fs::create_dir_all(&theirs).unwrap();
    std::fs::write(theirs.join("auth.json"), "theirs").unwrap();
    let asked = json!({"cli": "one", "name": "work", "way": "sign-in"});
    client.does("accounts.login", asked.clone());
    let home = accounts.join("work/home");
    for (at, to) in [
        (home.join("auth.json"), "../../personal/home/auth.json"),
        (home.clone(), "../personal/home"),
    ] {
        std::os::unix::fs::symlink(to, &at).unwrap();
        let said = client.call("accounts.login", asked.clone());
        assert_eq!(said["error"]["code"], 400, "{said}");
        let why = said["error"]["message"].as_str().unwrap();
        let linked = "data/hmz/providers/one/work/home/auth.json";
        let linked = env.tmp.path().join(linked).display().to_string();
        assert!(why.contains(&linked), "{why}");
        std::fs::remove_file(&at).unwrap();
        client.does("accounts.login", asked.clone());
        std::fs::remove_dir(&home).unwrap();
    }
    assert_eq!(
        std::fs::read_to_string(theirs.join("auth.json")).unwrap(),
        "theirs"
    );
}

/// An account is found by its name, which leads to no other place; and that of this machine only
/// where its CLI is.
#[test]
fn an_account_is_found_by_its_name_alone() {
    let home = Home::new();
    let mut client = home.client();
    makes(&mut client, "work");
    let elsewhere = home.env.data.join("hmz/providers/x");
    std::fs::create_dir(&elsewhere).unwrap();
    let kept = home.written("one", "work");
    std::fs::write(elsewhere.join("provider.json"), &kept).unwrap();
    for name in ["../x", "./work", "work/", "../one/work"] {
        for (method, more) in [
            ("accounts.copy", json!({"into": "two"})),
            (
                "accounts.correct",
                json!({"answers": {"OPENAI_API_KEY": "k"}}),
            ),
            ("accounts.models", json!({})),
            ("accounts.remove", json!({})),
        ] {
            let mut asked = json!({"cli": "one", "name": name});
            let asked_of = asked.as_object_mut().unwrap();
            asked_of.extend(more.as_object().unwrap().clone());
            let said = client.call(method, asked);
            let code = said["error"]["code"].as_i64();
            assert!(matches!(code, Some(400 | 404)), "{method} {name}: {said}");
        }
    }
    // Of an agent an account ends at the first slash, and the rest is its model.
    for name in ["../x", "./work", "../one/work", ".."] {
        let asked = json!({
            "agent": format!("one@{name}/m"), "task": "go", "workspace": home.env.workspace,
        });
        let said = client.call("chat.start", asked);
        assert!(said.get("error").is_some(), "{name}: {said}");
    }
    assert_eq!(home.written("one", "work"), kept);
    let beside = std::fs::read_to_string(elsewhere.join("provider.json"));
    assert_eq!(beside.unwrap(), kept);
    assert!(!home.env.data.join("hmz/providers/two").exists());
    assert!(home.one.asked("session.open").is_empty());

    let asked = json!({"cli": "nobody", "name": ""});
    let said = client.call("accounts.models", asked);
    assert!(said.get("error").is_some(), "{said}");
}

/// `accounts.remove`: gone with its credentials and what it was said to run.
#[test]
fn an_account_removed_is_gone_whole() {
    let home = Home::new();
    let mut client = home.client();
    makes(&mut client, "work");
    let models = json!([{"name": "m", "efforts": ["high"]}]);
    home.one.says("models.json", &json!({"work": models}));
    client.does("accounts.models", json!({"cli": "one", "name": "work"}));
    let catalogue = home.env.runtime().join("hmz/models/one/work.json");
    assert!(catalogue.is_file());
    let listed = client.does("accounts.remove", json!({"cli": "one", "name": "work"}));
    assert_eq!(listed["accounts"], json!([]));
    assert!(!home.kept("one", "work").exists() && !catalogue.exists());
    let gone = json!({"cli": "one", "name": "work"});
    let why = "one has no account called work.";
    refused(&mut client, "accounts.remove", gone, 404, why);
    let own = json!({"cli": "one", "name": ""});
    let why = "'' is not a valid account name: letters, digits, dot, dash and underscore, \
               starting with a letter or a digit";
    refused(&mut client, "accounts.remove", own, 400, why);
}

/// One removed while its CLI is asked what it runs leaves nothing for the next of its name.
#[test]
fn an_account_removed_while_it_is_asked_stays_gone() {
    let home = Home::new();
    let mut client = home.client();
    makes(&mut client, "work");
    let models = json!([{"name": "m", "efforts": ["high"]}]);
    home.one.says("models.json", &json!({"work": models}));
    let waits = home.one.0.join("work.wait");
    std::fs::write(&waits, "").unwrap();
    let ask = json!({"cli": "one", "name": "work"});
    std::thread::scope(|scope| {
        let asking = scope.spawn(|| home.client().does("accounts.models", ask.clone()));
        while home.one.asked("models.list").is_empty() {
            std::thread::sleep(std::time::Duration::from_millis(5));
        }
        // Not by a call, whose answer would wait for the driver too.
        std::fs::remove_dir_all(home.kept("one", "work")).unwrap();
        std::fs::remove_file(&waits).unwrap();
        assert_eq!(asking.join().unwrap()["accounts"], json!([]));
    });
    assert!(!home.env.runtime().join("hmz/models/one/work.json").exists());
}

/// `accounts.models`: asked of the driver as the account, and kept.
#[test]
fn a_cli_is_asked_what_it_runs_as_an_account() {
    let mut home = Home::new();
    let mut client = home.client();
    makes(&mut client, "work");
    let models = json!([
        {"name": "big", "efforts": ["high", "low"], "swarms": true},
        {"name": "small", "efforts": ["low"]},
        {"name": "big", "efforts": []},
    ]);
    home.one
        .says("models.json", &json!({"work": models, "": models}));
    let ask = json!({"cli": "one", "name": "work"});
    let listed = client.does("accounts.models", ask.clone());
    assert_eq!(
        account(&listed, "one", "work")["models"],
        json!(["big", "small"])
    );
    assert_eq!(account(&listed, "one", "")["models"], json!([]));
    let asked = home.one.asked("models.list");
    assert_eq!(asked[0]["account"]["env"]["OPENAI_API_KEY"], KEY);
    assert_eq!(
        asked[0]["account"]["directory"],
        json!(home.kept("one", "work"))
    );
    assert_ne!(asked[0]["kept"], true);
    let when = account(&listed, "one", "work")["asked"].clone();
    let at = home.env.runtime().join("hmz/models/one/work.json");
    let written: Value = serde_json::from_str(&std::fs::read_to_string(at).unwrap()).unwrap();
    let kept = json!({"asked": when, "models": [
        {"name": "big", "efforts": ["high", "low"], "swarms": true},
        {"name": "small", "efforts": ["low"], "swarms": false},
    ]});
    assert_eq!(written, kept);

    // An endpoint that does not answer leaves what is kept.
    home.one.says("models.json", &json!({"work": null}));
    let listed = client.does("accounts.models", ask.clone());
    assert_eq!(
        account(&listed, "one", "work")["models"],
        json!(["big", "small"])
    );
    assert_eq!(home.one.asked("models.list")[1]["kept"], true);

    // Why it would not say, without what the account holds.
    let why = format!("{KEY} is refused");
    home.one.says(
        "models.json",
        &json!({"work": why, "": "It is not signed in."}),
    );
    let said = client.call("accounts.models", ask);
    assert_eq!(said["error"]["code"], 502, "{said}");
    let why = said["error"]["message"].as_str().unwrap();
    assert!(why.starts_with("one would not say what it runs: ") && !why.contains(KEY));
    let own = json!({"cli": "one", "name": ""});
    let why = "one would not say what it runs: It is not signed in.";
    refused(&mut client, "accounts.models", own, 502, why);
    let nobody = json!({"cli": "one", "name": "x"});
    let why = "one has no account called x.";
    refused(&mut client, "accounts.models", nobody, 404, why);

    home.restarts();
    let listed = home.client().does("accounts.list", json!({}));
    assert_eq!(
        account(&listed, "one", "work")["models"],
        json!(["big", "small"])
    );
}

/// `accounts.preview` and `accounts.copy`: `opencode` and `mimo` go to an exported OpenAI address
/// with OpenAI's own models and API alone, so an account of one is not for them, whichever name it
/// has. A key without an address is, and every other CLI that reads the address is offered both.
#[test]
fn an_openai_address_is_not_offered_to_opencode_or_mimo() {
    let env = IsolatedEnv::new();
    settings(&env, "");
    let reads = json!({"ambient": ["OPENAI_API_KEY", "OPENAI_BASE_URL"]});
    let _all = ["one", "two", "opencode", "mimo"]
        .map(|name| Driver::install(&env, name, 5, &[], json!({"profile": reads})));
    let _daemon = daemon(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let mut offered = |names: Value| {
        let asked = json!({"cli": "one", "way": "env", "names": names});
        let said = client.does("accounts.preview", asked)["serves"].clone();
        let mut clis: Vec<String> = serde_json::from_value(said).unwrap();
        clis.sort();
        clis
    };
    assert_eq!(
        offered(json!(["OPENAI_API_KEY"])),
        ["mimo", "opencode", "two"]
    );
    for address in ["OPENAI_BASE_URL", "OPENAI_API_BASE"] {
        assert_eq!(offered(json!(["OPENAI_API_KEY", address])), ["two"]);
    }

    let answers = json!({"OPENAI_API_KEY": KEY, "OPENAI_BASE_URL": "https://plan.example"});
    let asked = json!({"cli": "one", "name": "plan", "way": "env", "answers": answers});
    client.does("accounts.create", asked);
    let copy = |into: &str| json!({"cli": "one", "name": "plan", "into": into});
    client.does("accounts.copy", copy("two"));
    for into in ["opencode", "mimo"] {
        let why = format!("one/plan cannot be used with {into}");
        refused(&mut client, "accounts.copy", copy(into), 400, &why);
        let kept = env.data.join("hmz/providers").join(into);
        assert!(!kept.join("plan").exists(), "{into}");
    }
}

/// A CLI whose driver cannot list its models is asked nothing.
#[test]
fn a_cli_that_cannot_be_asked_says_so() {
    let env = IsolatedEnv::new();
    settings(&env, "[clis]\nmine = [\"mine\"]\n");
    let two = Driver::install(&env, "two", 1, &[], json!({"models": null}));
    let _daemon = daemon(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    for cli in ["two", "mine"] {
        let asked = json!({"cli": cli, "name": ""});
        let why = format!(
            "{cli} would not say what it runs: {cli} has no way of being asked what it runs"
        );
        refused(&mut client, "accounts.models", asked, 502, &why);
    }
    assert!(two.asked("models.list").is_empty());
}

/// `accounts.preview` and `accounts.copy`: the same credential under each CLI's own names.
#[test]
fn an_account_is_copied_where_its_variables_are_read() {
    let home = Home::new();
    let mut client = home.client();
    let asked = json!({"cli": "one", "way": "key"});
    assert_eq!(
        client.does("accounts.preview", asked)["serves"],
        json!(["two"])
    );
    for (names, serves) in [
        (json!(["OPENAI_BASE_URL"]), json!(["two"])),
        (json!(["OPENAI_BASE_URL", "OTHER"]), json!([])),
        (json!([]), json!([])),
    ] {
        let asked = json!({"cli": "one", "way": "env", "names": names});
        assert_eq!(client.does("accounts.preview", asked)["serves"], serves);
    }
    let asked = json!({"cli": "one", "way": "nope"});
    let why = "one has no way in called nope.";
    refused(&mut client, "accounts.preview", asked, 400, why);
    assert!(!home.env.data.join("hmz/providers").exists());

    makes(&mut client, "work");
    let copy = |name: &str, into: &str| json!({"cli": "one", "name": name, "into": into});
    let listed = client.does("accounts.copy", copy("work", "two"));
    assert_eq!(account(&listed, "two", "work")["way"], "token");
    let answers = json!({"OPENAI_BASE_URL": "https://a.example", "OPENAI_API_KEY": KEY});
    let made = json!({"cli": "one", "name": "g", "way": "env", "answers": answers});
    client.does("accounts.create", made);
    let listed = client.does("accounts.copy", copy("g", "two"));
    let sets = json!(["OPENAI_API_BASE", "OPENAI_API_KEY"]);
    assert_eq!(account(&listed, "two", "g")["sets"], sets);
    assert_eq!(account(&listed, "two", "g")["way"], "env");

    let answers = json!({"OTHER": "x"});
    let made = json!({"cli": "one", "name": "o", "way": "env", "answers": answers});
    client.does("accounts.create", made);
    let why = "one/o cannot be used with two";
    refused(&mut client, "accounts.copy", copy("o", "two"), 400, why);
    let why = "one has no account called x.";
    refused(&mut client, "accounts.copy", copy("x", "two"), 404, why);
}

/// The accounts of two CLIs with a gateway each, of which the second says so on its line.
fn gates() -> (IsolatedEnv, DaemonGuard, RpcClient) {
    let env = IsolatedEnv::new();
    settings(&env, "");
    let asks = json!([{"env": "GATE_KEY", "about": "", "secret": true},
                      {"env": "GATE_URL", "about": ""}]);
    let ways = json!([{"name": "gateway", "about": "", "asks": asks,
                       "args": ["--at", "{GATE_URL}/{OTHER}"]}]);
    Driver::install(&env, "from", 2, &[], json!({"profile": {"ways": ways}}));
    let ways = json!([
        {"name": "own", "about": "", "asks": [{"env": "OWN_KEY", "about": ""}],
         "args": ["--own"]},
        {"name": "gate", "about": "", "asks": asks, "args": ["--auth-type", "gate"]},
    ]);
    Driver::install(&env, "into", 1, &[], json!({"profile": {"ways": ways}}));
    let daemon = daemon(&env);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let answers = json!({"GATE_KEY": KEY, "GATE_URL": "https://a.example"});
    let made = json!({"cli": "from", "name": "work", "way": "gateway", "answers": answers});
    client.does("accounts.create", made);
    (env, daemon, client)
}

fn saved(env: &IsolatedEnv, cli: &str, name: &str) -> Value {
    let at = env.data.join("hmz/providers").join(cli).join(name);
    let said = std::fs::read_to_string(at.join("provider.json")).unwrap();
    serde_json::from_str(&said).unwrap()
}

/// `accounts.copy` over an account of that name: it is the copied one alone from then on, by the
/// way of its own CLI that is made of the same, with what that adds to the command line.
#[test]
fn an_account_copied_over_another_takes_its_place_whole() {
    let (env, _daemon, mut client) = gates();
    let own = json!({"cli": "into", "name": "work", "way": "own", "answers": {"OWN_KEY": "1"}});
    client.does("accounts.create", own);
    assert_eq!(saved(&env, "into", "work")["args"], json!(["--own"]));
    let copy = json!({"cli": "from", "name": "work", "into": "into"});
    client.does("accounts.copy", copy);
    let copied = saved(&env, "into", "work");
    assert_eq!(copied["way"], "gate");
    assert_eq!(copied["args"], json!(["--auth-type", "gate"]));
    let whole = json!({"GATE_KEY": KEY, "GATE_URL": "https://a.example"});
    assert_eq!(copied["env"], whole);
}

/// What a way writes in braces that none of its questions answers is of the CLI's own, and is left.
#[test]
fn what_no_question_answers_is_written_as_it_is() {
    let (env, _daemon, _client) = gates();
    let args = json!(["--at", "https://a.example/{OTHER}"]);
    assert_eq!(saved(&env, "from", "work")["args"], args);
}

/// What the sign-in of a CLI left in the account is there still once its answers are corrected, or
/// it is signed in again with others.
#[test]
fn an_account_written_again_keeps_its_sign_in() {
    let home = Home::new();
    let mut client = home.client();
    makes(&mut client, "work");
    let pastes = |region: &str| {
        let answers = json!({"ONE_PASTED": KEY, "ONE_REGION": region});
        json!({"cli": "one", "name": "me", "way": "paste", "answers": answers})
    };
    client.does("accounts.login", pastes("here"));
    let signed: Vec<_> = ["work", "me"]
        .iter()
        .map(|name| home.kept("one", name).join("home/auth.json"))
        .collect();
    for at in &signed {
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        std::fs::write(at, "signed in").unwrap();
    }
    let answers = json!({"OPENAI_API_KEY": "sk-new"});
    let asked = json!({"cli": "one", "name": "work", "answers": answers});
    client.does("accounts.correct", asked);
    client.does("accounts.login", pastes("there"));
    assert!(home.written("one", "work").contains("sk-new"));
    assert!(home.written("one", "me").contains("there"));
    for at in &signed {
        assert_eq!(std::fs::read_to_string(at).unwrap(), "signed in");
    }
}

/// A directory with nothing readable in it is no account, nor is one of no CLI there is or of a
/// name none may have; one that reads in part is, as far as it does; and none of them is in the way
/// of another.
#[test]
fn what_is_no_account_hides_none() {
    let home = Home::new();
    let mut client = home.client();
    makes(&mut client, "work");
    let puts = |cli: &str, name: &str, said: &str| {
        let at = home.kept(cli, name);
        std::fs::create_dir_all(&at).unwrap();
        std::fs::write(at.join("provider.json"), said).unwrap();
    };
    for (name, said) in [
        ("broken", "not json"),
        ("list", r#"["env"]"#),
        ("text", r#""env""#),
    ] {
        puts("one", name, said);
    }
    let whole = home.written("one", "work");
    puts("nobody", "work", &whole);
    puts("one", ".named", &whole);
    let odd = json!({"cli": "two", "name": "other", "env": ["A"], "args": "--a", "fallback": 1});
    puts("one", "odd", &odd.to_string());

    let listed = client.does("accounts.list", json!({}));
    let named: Vec<_> = listed["accounts"].as_array().unwrap().iter().collect();
    let named: Vec<_> = named
        .iter()
        .map(|one| (one["cli"].as_str().unwrap(), one["name"].as_str().unwrap()))
        .collect();
    assert_eq!(named, [("one", "odd"), ("one", "work"), ("one", "")]);
    assert_eq!(account(&listed, "one", "odd")["sets"], json!([]));
    let models = json!([{"name": "m", "efforts": ["high"]}]);
    home.one.says("models.json", &json!({"odd": models}));
    client.does("accounts.models", json!({"cli": "one", "name": "odd"}));
    let given = home.one.asked("models.list");
    let given = &given.last().unwrap()["account"];
    assert_eq!(
        (&given["name"], &given["cli"]),
        (&json!("odd"), &json!("one"))
    );
    assert_eq!((&given["env"], &given["args"]), (&json!({}), &json!([])));
}

/// An account no turn runs under is still listed, and one whose driver is broken too.
#[test]
fn an_account_that_cannot_be_used_is_still_listed() {
    let mut home = Home::new();
    let mut client = home.client();
    home.one.says("unusable.json", &json!(["work"]));
    makes(&mut client, "ok");
    let listed = makes(&mut client, "work");
    assert_eq!(account(&listed, "one", "work")["usable"], false);
    assert_eq!(account(&listed, "one", "ok")["usable"], true);
    std::fs::remove_file(home.one.0.join("info.json")).unwrap();
    home.restarts();
    let listed = home.client().does("accounts.list", json!({}));
    // Its driver says nothing against it.
    assert_eq!(account(&listed, "one", "ok")["usable"], true);
    let clis = listed["backends"].as_array().unwrap();
    assert!(clis.iter().all(|one| one["cli"] != "one"));
    assert!(home.two.asked("account.check").is_empty());
}
