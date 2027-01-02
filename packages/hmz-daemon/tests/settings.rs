//! `settings.*`: what is answered of `settings.toml`, and what a change leaves of it.

mod common;

use std::os::unix::fs::PermissionsExt;
use std::time::Duration;

use common::{DaemonGuard, IsolatedEnv, RpcClient, contract, double};
use hmz_daemon::store::settings::read_settings_json;
use serde_json::{Value, json};

struct Home {
    env: IsolatedEnv,
    _daemon: DaemonGuard,
    client: RpcClient,
    /// The workspace, every link followed.
    here: String,
}

fn home(settings: &str) -> Home {
    home_with(Some(settings))
}

/// A daemon over these settings, or over a home nobody has set anything in.
fn home_with(settings: Option<&str>) -> Home {
    let env = IsolatedEnv::new();
    // Harnesses called `claude`, and `acp`, which drives a CLI somebody added: nothing but their
    // manifests is read.
    let manifest = std::fs::read_to_string(double("harness").join("hmz.toml")).unwrap();
    for id in ["claude", "acp"] {
        let harness = env.data.join("hmz/harnessdrivers").join(id);
        std::fs::create_dir_all(&harness).unwrap();
        let named = manifest.replace("id = \"double\"", &format!("id = \"{id}\""));
        // An alias is one harness's.
        let named = named.replace("\"dbl\"", "");
        std::fs::write(harness.join("hmz.toml"), named).unwrap();
    }
    let here = env.workspace.canonicalize().unwrap();
    let here = here.to_string_lossy().into_owned();
    match settings {
        Some(settings) => {
            std::fs::write(env.settings_toml(), settings.replace("$HERE", &here)).unwrap();
        }
        None => std::fs::remove_dir_all(env.config.join("hmz")).unwrap(),
    }
    let daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    Home {
        env,
        _daemon: daemon,
        client,
        here,
    }
}

impl Home {
    fn does(&mut self, method: &str, params: Value) -> Value {
        let said = self.client.does(method, params);
        if method != "settings.get" {
            contract::kept(&self.env.settings_toml());
        }
        said
    }

    fn refused(&mut self, method: &str, params: Value) -> (i64, String) {
        let said = self.client.call(method, params);
        let error = &said["error"];
        (
            error["code"].as_i64().unwrap_or_else(|| panic!("{said}")),
            error["message"].as_str().unwrap().to_owned(),
        )
    }

    /// The file, the workspace written `$HERE`.
    fn kept(&self) -> String {
        let held = std::fs::read_to_string(self.env.settings_toml()).unwrap();
        held.replace(&self.here, "$HERE")
    }
}

/// What `settings.get` answers of a flow of a workspace with nothing set.
fn by_default(here: &str) -> Value {
    json!({
        "workspace": here, "flow": "", "chat": "", "prefer": "native", "ai_chan": "",
        "details": false, "harness_sessions": false, "every_epic": false, "reports": null,
        "notifications": {
            "kinds": {
                "done": true, "failed": true, "stopped": true, "asked": true, "listening": true
            },
            "system": true,
        },
        "look": { "theme": "", "appearance": "auto", "language": "" },
        "flows": [], "backup": { "targets": [], "defaults": [] },
        "listen": [], "ice_servers": [],
        "remembered": {
            "agents": {}, "envs": {}, "params": {}, "budget": {}, "profile_flow": false,
            "profile_environment": false, "backup": null,
        },
    })
}

/// openrpc.json `settings.get`: with nothing set, every member is what it is by default.
#[test]
fn settings_get_answers_every_member() {
    let mut home = home("");
    let here = home.here.clone();
    let said = home.does("settings.get", json!({ "workspace": here, "flow": "one" }));
    assert_eq!(said, by_default(&here));
    let whole = home.does("settings.get", json!({}));
    let root = home.env.tmp.path().canonicalize().unwrap();
    assert_eq!(whole["workspace"], json!(root.to_string_lossy()));
    assert!(whole.get("remembered").is_none(), "{whole}");
}

/// openrpc.json `settings.get`, `settings.set`: where nothing was ever set, everything is what it
/// is by default and no file is made to say so. The first change makes one, for its owner alone,
/// that holds what was set.
#[test]
fn settings_are_made_by_the_first_change() {
    let mut home = home_with(None);
    let here = home.here.clone();
    let said = home.does("settings.get", json!({ "workspace": here, "flow": "one" }));
    assert_eq!(said, by_default(&here));
    assert!(!home.env.settings_toml().exists());
    home.does("settings.set", json!({ "details": true }));
    assert_eq!(home.kept(), "spelling = 2\ndetails = true\n");
    let mode = std::fs::metadata(home.env.settings_toml()).unwrap();
    assert_eq!(mode.permissions().mode() & 0o7777, 0o600);
}

/// settings.schema.json: the settings are `settings.toml` alone. One in YAML beside it, or where
/// there is none, is neither read nor touched.
#[test]
fn settings_in_yaml_are_left_alone() {
    for toml in [None, Some("every_epic = true\n")] {
        let mut home = home_with(toml);
        let dir = home.env.config.join("hmz");
        std::fs::create_dir_all(&dir).unwrap();
        let yaml = dir.join("settings.yaml");
        std::fs::write(&yaml, "details: true\n").unwrap();
        let said = home.does("settings.get", json!({}));
        assert_eq!(said["details"], json!(false));
        assert_eq!(said["every_epic"], json!(toml.is_some()));
        home.does("settings.set", json!({ "ai_chan": "claude/opus" }));
        assert!(!home.kept().contains("details"), "{}", home.kept());
        assert_eq!(std::fs::read_to_string(&yaml).unwrap(), "details: true\n");
        let all = std::fs::read_dir(&dir).unwrap();
        let all = all.map(|one| one.unwrap().file_name().into_string().unwrap());
        assert_eq!(all.filter(|one| one.contains("yaml")).count(), 1);
    }
}

/// openrpc.json `settings.get`, `settings.set`: a workspace, or what is under it, that is no table
/// says nothing, and what is set takes its place.
#[test]
fn settings_of_a_workspace_are_set_over_what_is_none() {
    let mut home = home("");
    let here = home.here.clone();
    let ask = json!({ "workspace": here, "flow": "./f.py" });
    for held in [
        "workspaces = \"nothing\"",
        "[workspaces]\n\"$HERE\" = \"nothing\"",
        "[workspaces.\"$HERE\"]\nflows = [\"./f.py\"]",
        "[workspaces.\"$HERE\".flows]\n\"./f.py\" = \"x\"",
        "[workspaces.\"$HERE\".flows.\"./f.py\"]\nparams = [1]\nbudget = 2",
    ] {
        let written = held.replace("$HERE", &here);
        std::fs::write(home.env.settings_toml(), written).unwrap();
        let said = home.does("settings.get", ask.clone());
        assert_eq!(
            said["remembered"],
            by_default(&here)["remembered"],
            "{held}"
        );
        let mut set = ask.clone();
        set["remembered"] = json!({ "agents": { "builder": "claude/opus:high" } });
        home.does("settings.set", set);
        let said = home.does("settings.get", ask.clone());
        let mut expected = by_default(&here)["remembered"].clone();
        expected["agents"] = json!({ "builder": "claude/opus:high" });
        assert_eq!(said["remembered"], expected, "{held}");
        assert_eq!(said["flow"], json!("./f.py"), "{held}");
    }
}

/// openrpc.json `settings.set`: what is sent is written, and nothing else of the file is touched.
#[test]
fn settings_set_writes_what_it_is_sent() {
    let mut home =
        home("# Mine.\ndetails = false # quiet\n\n[tui]\nextra = 1\n\n[other]\nkept = [ 1,2 ]\n");
    let here = home.here.clone();
    let said = home.does(
        "settings.set",
        json!({
            "workspace": here, "details": true, "reports": false, "every_epic": true,
            "harness_sessions": true, "prefer": "flow", "ai_chan": "claude/opus:high",
            "listen": ["tcp://127.0.0.1:0", "p2p"],
            "look": { "appearance": "dark" },
            "notifications": { "kinds": { "done": false }, "system": false },
        }),
    );
    assert_eq!(said["details"], json!(true));
    assert_eq!(said["reports"], json!(false));
    assert_eq!(said["prefer"], json!("flow"));
    assert_eq!(said["ai_chan"], json!("claude/opus:high"));
    assert_eq!(
        said["look"],
        json!({ "theme": "", "appearance": "dark", "language": "" })
    );
    assert_eq!(said["notifications"]["kinds"]["done"], json!(false));
    assert_eq!(said["notifications"]["kinds"]["asked"], json!(true));
    let expected = "\
# Mine.
details = true # quiet
spelling = 2
listen = [\"tcp://127.0.0.1:0\", \"p2p\"]
harness_sessions = true
ai_chan = \"claude/opus:high\"
enable_sentry = false
every_epic = true

[tui]
extra = 1
appearance = \"dark\"

[other]
kept = [ 1,2 ]

[notifications]
system = false

[notifications.kinds]
done = false
failed = true
stopped = true
asked = true
listening = true

[chat]
prefer = \"flow\"
";
    assert_eq!(home.kept(), expected);
    let said = home.does("settings.set", json!({ "ai_chan": "" }));
    assert_eq!(said["ai_chan"], json!(""));
}

/// openrpc.json `Look`, `Remembered`: what somebody wrote by hand and is none reads as none, never
/// half of it, and what is answered may be sent back.
#[test]
fn settings_written_by_hand_and_none_read_as_none() {
    let mut home = home(
        "[tui]\ntheme = 3\nappearance = \"sideways\"\nlanguage = \"tlh\"\n\n\
         [workspaces.\"$HERE\".flows.\"./f.py\".agents]\n\
         judge = \"claude/opus:high\"\ncoder = \"claude\"\n",
    );
    let at = json!({ "workspace": home.here, "flow": "./f.py" });
    let said = home.does("settings.get", at);
    let none = json!({ "theme": "", "appearance": "auto", "language": "" });
    assert_eq!(said["look"], none);
    assert_eq!(said["remembered"]["agents"], json!({}));
    let again = home.does("settings.set", json!({ "look": none }));
    assert_eq!(again["look"], none);
}

/// openrpc.json `Settings`, `Remembered`: what is on is what says true, and environments one of
/// which is no text are none of a flow's.
#[test]
fn settings_of_another_type_read_as_off_and_none() {
    let mut home = home(
        "harness_sessions = \"yes\"\nenable_sentry = \"yes\"\n\n[workspaces.\"$HERE\".flows.\"./f.py\".envs]\n\
         near = \"local/x\"\nbox = [\"not\", \"one\"]\n",
    );
    let at = json!({ "workspace": home.here, "flow": "./f.py" });
    let said = home.does("settings.get", at);
    assert_eq!(said["harness_sessions"], json!(false));
    // Neither yes nor no: whoever asks is still to be asked.
    assert_eq!(said["reports"], Value::Null);
    assert_eq!(said["remembered"]["envs"], json!({}));
}

/// openrpc.json `settings.get`, `settings.forget`: the daemon outlives the directory it was started
/// in, and a workspace its own.
#[test]
fn settings_are_read_and_forgotten_where_no_directory_is_left() {
    let env = IsolatedEnv::new();
    let started = env.tmp.path().join("started");
    std::fs::create_dir(&started).unwrap();
    let gone = env.tmp.path().canonicalize().unwrap().join("gone");
    let gone = gone.to_string_lossy();
    let hand = format!("[workspaces.\"{gone}\".chat]\nagent = \"claude/opus:high\"\n");
    std::fs::write(env.settings_toml(), hand).unwrap();
    let mut command = env.cmd();
    command.current_dir(&started);
    let _daemon = env.spawns(command);
    std::fs::remove_dir(&started).unwrap();
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    let at = json!({ "workspace": gone });
    assert_eq!(client.does("settings.get", json!({}))["chat"], "");
    let kept = client.does("settings.get", at.clone());
    assert_eq!(kept["chat"], "claude/opus:high");
    for method in ["accounts.list", "nous.list", "machines.list"] {
        client.does(method, json!({}));
    }
    let forgot = client.does("settings.forget", at);
    assert_eq!(
        (&forgot["forgot"], &forgot["chat"]),
        (&json!(true), &json!(""))
    );
    let kept = std::fs::read_to_string(env.settings_toml()).unwrap();
    assert!(!kept.contains(&*gone), "{kept}");
}

/// openrpc.json `settings.set`: one refused member refuses all of them, and writes nothing.
#[test]
fn settings_set_refuses_whole() {
    let kept = "[[backup.targets]]\nname = \"box\"\nurl = \"https://me:pass@git.example/a\"\n";
    let mut home = home(kept);
    let here = home.here.clone();
    let target = |more: Value| {
        let mut one = json!({ "name": "one", "url": "u" });
        for (key, value) in more.as_object().unwrap() {
            one[key] = value.clone();
        }
        json!({ "backup": { "targets": [one] } })
    };
    let remembered = |said: Value| json!({ "flow": "./f.py", "remembered": said });
    for (said, why) in [
        (
            json!({ "chat": "nope" }),
            "chat is an agent as -a spells one: -a 'assistant=nope': 'nope' is no nous written \
             down",
        ),
        (
            json!({ "ai_chan": "no/" }),
            "no/ is not a nous or an agent spec.",
        ),
        (
            json!({ "notifications": { "system": "no" } }),
            "notifications is {kinds: {<kind>: boolean}, system: boolean}.",
        ),
        (
            json!({ "notifications": { "kinds": { "sneezed": false } } }),
            "notifications is {kinds: {<kind>: boolean}, system: boolean}.",
        ),
        (
            json!({ "notifications": { "kinds": { "done": false }, "sound": true } }),
            "notifications is {kinds: {<kind>: boolean}, system: boolean}.",
        ),
        (
            json!({ "look": { "theme": 3 } }),
            "look is {theme, appearance, language}, each text.",
        ),
        (
            json!({ "listen": ["tcp://a"] }),
            "tcp://a is not a listener.",
        ),
        (
            json!({ "listen": ["tcp://a:70000"] }),
            "tcp://a:70000 is not a listener.",
        ),
        (
            json!({ "listen": ["unix:/x"] }),
            "unix:/x is not a listener.",
        ),
        (
            json!({ "listen": ["ws://h:1"] }),
            "ws://h:1 is not a listener.",
        ),
        (
            json!({ "listen": ["easytier:lab"] }),
            "easytier:lab is not a listener.",
        ),
        (
            json!({ "ice_servers": [{ "urls": "http://x" }] }),
            "ice_servers is a list of {urls, username, credential}.",
        ),
        (
            json!({ "ice_servers": [{ "urls": "turn:x", "credential": true }] }),
            "Type the credential of turn:x whole.",
        ),
        (
            target(json!({ "name": "no name" })),
            "A backup target is named by one short word, not 'no name'.",
        ),
        (
            target(json!({ "url": " " })),
            "Backup target one has no URL.",
        ),
        (
            target(json!({ "policies": ["end", "never"] })),
            "Backup target one has no policy never: there are session, interval, end.",
        ),
        (
            target(json!({ "every": 0 })),
            "Backup target one: every is a whole number of minutes.",
        ),
        (
            json!({ "backup": { "targets": [{ "name": "a", "url": "u" }, { "name": "a", "url": "v" }] } }),
            "Two backup targets are named a.",
        ),
        (
            json!({ "backup": { "targets": [], "defaults": ["x", "y"] } }),
            "No backup target is named x, y.",
        ),
        (
            target(json!({ "url": "https://***@git.example/b" })),
            "Type one's URL whole, signed in again.",
        ),
        (
            json!({ "flow": "./f.py" }),
            "flow and remembered are sent together.",
        ),
        (
            json!({ "flow": "named", "remembered": { "agents": {} } }),
            "\"named\" is no flow reference: write a path (`./DIR`, `../DIR`, `/DIR`, `~/DIR`), \
             an id (`github.com/OWNER/REPO[/DIR][@VERSION]`, `HOST/REPO[//DIR][@VERSION]`), either \
             with `:ENTRY` after it, or `:ENTRY` alone; a flow has no short name now: `hmz flow \
             list` shows the ids of the catalogue.",
        ),
        (
            json!({ "flow": " ", "remembered": { "agents": {} } }),
            "flow names a flow.",
        ),
        (
            remembered(json!({ "agents": { "a": "claude/" } })),
            "a is not given an agent as -a spells one: claude/.",
        ),
        (
            remembered(json!({ "agents": {}, "budget": { "duration": "1h" } })),
            "remembered's budget's duration is in ISO 8601, as PT1H is.",
        ),
        (
            remembered(json!({ "agents": {}, "budget": { "cost": -1 } })),
            "remembered's budget is not one: cost: Input should be greater than or equal to 0.",
        ),
        (
            remembered(json!({ "agents": {}, "backup": ["no name"] })),
            "remembered's backup is a list of backup target names.",
        ),
    ] {
        let mut params = json!({ "workspace": here, "details": true });
        for (key, value) in said.as_object().unwrap() {
            params[key] = value.clone();
        }
        assert_eq!(
            home.refused("settings.set", params.clone()),
            (400, why.to_owned()),
            "{params}"
        );
        assert_eq!(home.kept(), kept);
    }
    for (method, params, code, why) in [
        (
            "settings.get",
            json!({ "flow": "x" }),
            400,
            "A flow is set up in a workspace: say which.".to_owned(),
        ),
        (
            "settings.get",
            json!({ "workspace": "here" }),
            400,
            "Say the workspace as a whole path, not here.".to_owned(),
        ),
        (
            "settings.set",
            json!({ "workspace": "/no/such", "details": true }),
            404,
            "There is no directory /no/such.".to_owned(),
        ),
    ] {
        assert_eq!(home.refused(method, params), (code, why));
    }
}

/// openrpc.json `Backup`, `IceServer`: nothing signed in is answered, and what is sent back as it
/// was answered is kept as it is written.
#[test]
fn settings_strike_credentials() {
    let mut home =
        home("[[backup.targets]]\nname = \"box\"\nurl = \"https://me:pass@git.example/a\"\n");
    let shown = home.does("settings.get", json!({}));
    let target = json!({
        "name": "box", "url": "https://***@git.example/a", "branch": "main", "policies": [],
        "every": 30,
    });
    assert_eq!(
        shown["backup"],
        json!({ "targets": [target], "defaults": [] })
    );
    let mut back = shown["backup"].clone();
    back["defaults"] = json!(["box", "box"]);
    let servers = json!([{ "urls": "turn:t", "username": "u", "credential": "secret" }]);
    let set = home.does(
        "settings.set",
        json!({ "backup": back, "ice_servers": servers }),
    );
    let struck = json!([{ "urls": "turn:t", "username": "u", "credential": true }]);
    assert_eq!(set["ice_servers"], struck);
    assert_eq!(set["backup"]["defaults"], json!(["box"]));
    home.does("settings.set", json!({ "ice_servers": struck }));
    let kept = home.kept();
    assert!(kept.contains("https://me:pass@git.example/a"), "{kept}");
    assert!(kept.contains("credential = \"secret\""), "{kept}");
}

/// openrpc.json `settings.get`: "targets with URLs without credentials", "credential replaced by
/// true". No member of any answer has one, whoever asks.
#[test]
fn settings_show_nothing_signed_in_to_anyone() {
    let planted = "\
listen = [\"tcp://127.0.0.1:1\", \"p2p\"]
token = \"planted-unknown\"

[backup]
defaults = [\"one\"]
password = \"planted-beside\"
[[backup.targets]]
name = \"one\"
url = \"https://me:planted-url@git.example/a\"
token = \"planted-target\"
[[backup.targets]]
name = \"two\"
url = \"https://me:planted@planted-at@git.example/a\"
[[backup.targets]]
name = \"three\"
url = \"https://planted-token@git.example/a@b\"

[[ice_servers]]
urls = [\"turn:t\"]
username = \"me\"
credential = \"planted-turn\"
[[ice_servers]]
urls = \"turn:n\"
credential = 736251

[machines.ssh.lab]
password = \"planted-machine\"
";
    let mut home = home(planted);
    // Past the schema, which a credential written as a number breaks and any write leaves so.
    let local = &mut home.client;
    local.does("secrets.generate", json!({ "name": "phone" }));
    let mut phone = RpcClient::connect(&home.env.ingress_sock());
    phone.send_raw(r#"{"trusted":false,"device":"phone"}"#);
    assert!(phone.hello().get("result").is_some());
    let here = json!({ "workspace": home.here });
    let answers = [
        local.does("settings.get", json!({})),
        local.does("settings.set", json!({ "details": true })),
        local.does("settings.forget", here.clone()),
        phone.does("settings.get", here),
    ];
    for said in answers {
        let text = said.to_string();
        assert!(!text.contains("planted"), "{text}");
        assert!(!text.contains("736251"), "{text}");
        let urls = said["backup"]["targets"].as_array().unwrap().iter();
        let urls: Vec<&str> = urls.map(|one| one["url"].as_str().unwrap()).collect();
        let struck = [
            "https://***@git.example/a",
            "https://***@git.example/a",
            "https://***@git.example/a@b",
        ];
        assert_eq!(urls, struck);
        let servers = json!([
            { "urls": ["turn:t"], "username": "me", "credential": true },
            { "urls": "turn:n", "credential": true },
        ]);
        assert_eq!(said["ice_servers"], servers);
        assert_eq!(said["listen"], json!(["tcp://127.0.0.1:1", "p2p"]));
    }
    assert!(home.kept().contains("planted-turn"));
}

/// settings.schema.json: "keeps every key this schema does not name", and every value JSON has none
/// of, through the writes of every kind there is.
#[test]
fn settings_keep_what_json_cannot_hold() {
    let hand = "\
# Mine.
most = inf # no end
big = 1e400
least = -inf
none = nan
born = 1979-05-27T07:32:00.123-08:00 # a day
day = 1979-05-27
hour = 07:32:00
local = 1979-05-27 07:32:00
hex = 0xFF
long = 1_000_000
spread = [ inf, 1979-05-27, # both
  -inf ]
nans = [nan, 1]
held = { a = inf, b = 07:32:00 }

[unknown.deep] # kept
raw = 'c:\\x'
since = 1979-05-27T07:32:00Z

[[unknown.many]]
cost = +inf
";
    let mut home = home(hand);
    let here = json!({ "workspace": home.here });
    for (method, said) in [
        ("settings.set", json!({ "details": true })),
        ("settings.set", json!({ "details": false, "reports": true })),
        ("workspaces.add", here.clone()),
        ("settings.forget", here),
    ] {
        home.does(method, said);
        let kept = home.kept();
        for line in hand.lines() {
            assert!(kept.contains(line), "{line:?} is lost: {kept}");
        }
    }
}

/// openrpc.json `settings.set`: "reports as enable_sentry": what is answered over the API is what
/// the reporting of failures reads, and nothing is kept under another name.
#[test]
fn settings_turn_reports_on_and_off() {
    let mut home = home("enable_sentry = true\n");
    let at = home.env.settings_toml();
    assert_eq!(home.does("settings.get", json!({}))["reports"], json!(true));
    for on in [false, true, false] {
        let said = home.does("settings.set", json!({ "reports": on }));
        assert_eq!(said["reports"], json!(on));
        let read = read_settings_json(&at).unwrap();
        assert_eq!(read.get("enable_sentry"), Some(&json!(on)));
        assert_eq!(read.get("reports"), None);
    }
}

/// openrpc.json `settings.set`: "A bad value is 400 and nothing is written". So is a whole number
/// past 64 bits, which there is no telling from the float nearest to it, wherever it is sent; a
/// method that states no 400 has -32602 alone to refuse its params with.
#[test]
fn a_number_there_is_no_room_for_is_refused_everywhere() {
    let hand = "# mine\n";
    let mut home = home(hand);
    let here = home.here.clone();
    let set = |big: &str| {
        let set_up = format!(r#"{{"agents":{{}},"params":{{"n":{big}}}}}"#);
        format!(r#""details":true,"workspace":{here:?},"flow":"./f.py","remembered":{set_up}"#)
    };
    let given = r#""flow":"f","agents":{},"params":{"n":-9223372036854775809}"#;
    for (method, code, params) in [
        ("settings.set", 400, set("18446744073709551616")),
        ("settings.set", 400, set("-9223372036854775809")),
        (
            "settings.set",
            400,
            set(r#"[1, {"deep": [18446744073709551616]}]"#),
        ),
        (
            "settings.set",
            400,
            set(r#"{"\"": "\\", "n": -100000000000000000000000}"#),
        ),
        (
            "flows.setup",
            400,
            format!(r#""workspace":{here:?},{given}"#),
        ),
        ("epic.start", 400, format!(r#""sub":"s1",{given}"#)),
    ] {
        let sent =
            format!(r#"{{"jsonrpc":"2.0","id":77,"method":"{method}","params":{{{params}}}}}"#);
        home.client.send_raw(&sent);
        let said = home.client.read_json();
        let why = format!(
            "{method} takes no whole number past -9223372036854775808 or 18446744073709551615."
        );
        assert_eq!(
            said["error"],
            json!({ "code": code, "message": why }),
            "{sent}"
        );
        assert_eq!(home.kept(), hand);
    }
    let params = json!({
        "most": u64::MAX, "over": 1_u64 << 63, "least": i64::MIN, "float": 1e19, "whole": -1e300,
        "text": "18446744073709551616", "deep": [{ "n": u64::MAX }],
    });
    let set_up = json!({ "agents": {}, "params": params });
    let sent = json!({ "workspace": here, "flow": "./f.py", "remembered": set_up });
    let said = home.does("settings.set", sent);
    assert_eq!(said["remembered"]["params"], params);
    assert!(
        home.kept().contains("most = 18446744073709551615\n"),
        "{}",
        home.kept()
    );
}

/// A file the Python daemon wrote can be, whatever the
/// numbers in it, which stay as they are.
#[test]
fn settings_keep_a_number_past_64_bits() {
    let hand = "\
details = true
most = 1e400 # past any float

[workspaces.\"$HERE\"]
flow = \"./f.py\"

[workspaces.\"$HERE\".flows.\"./f.py\".params]
seed = 18446744073709551616 # kept
next = 9223372036854775808
less = -9_223_372_036_854_775_809
hex = 0xFFFF_FFFF_FFFF_FFFF_FF
all = [ 18446744073709551616, 1 ]
said = \"18446744073709551616\"
";
    let mut home = home(hand);
    let here = home.here.clone();
    let asked = json!({ "workspace": here, "flow": "./f.py" });
    let said = home.does("settings.get", asked);
    assert_eq!(said["details"], json!(true));
    let params = &said["remembered"]["params"];
    // A number where JSON has it whole here, or else its digits: never another number.
    assert_eq!(params["next"], json!(9_223_372_036_854_775_808_u64));
    assert_eq!(params["seed"], json!("18446744073709551616"));
    assert_eq!(params["less"], json!("-9223372036854775809"));
    home.does(
        "settings.set",
        json!({ "reports": false, "prefer": "flow" }),
    );
    let kept = home.kept();
    for line in hand.lines() {
        assert!(kept.contains(line), "{line:?} is lost: {kept}");
    }
}

/// openrpc.json `settings.set`: a number no answer has room for is shown as text, and that text
/// sent back is the number that is written, wherever in the set-up it has been moved to.
#[test]
fn settings_keep_a_number_sent_back_as_it_was_shown() {
    let hand = "\
[workspaces.\"$HERE\".flows.\"./f.py\"]
agents = {}

[workspaces.\"$HERE\".flows.\"./f.py\".params]
seed = 18446744073709551616 # kept
next = 9223372036854775808 # so is this
most = -inf # and this
said = \"-9223372036854775809\"
born = 1979-05-27
seeds = [ 1, -9223372036854775809 ]
n = 1
";
    let mut home = home(hand);
    let at = json!({ "workspace": home.here, "flow": "./f.py" });
    let set_up = home.does("settings.get", at.clone())["remembered"].clone();
    let shown = &set_up["params"];
    let big = "18446744073709551616";
    let wide = [&shown["seed"], &shown["most"], &shown["seeds"][1]];
    assert_eq!(
        wide,
        [
            &json!(big),
            &json!("-Infinity"),
            &json!("-9223372036854775809")
        ]
    );
    let mut sets = |params: Value| {
        let set_up = json!({ "agents": {}, "params": params });
        let sent = json!({ "workspace": at["workspace"], "flow": "./f.py", "remembered": set_up });
        let said = home.does("settings.set", sent);
        assert_eq!(said["remembered"]["params"], params);
        home.kept()
    };
    let mut params = shown.clone();
    params["n"] = json!(2);
    let kept = sets(params.clone());
    // Text replaces a date, as any text sent does.
    for line in hand
        .lines()
        .skip(3)
        .filter(|one| !one.starts_with("n =") && !one.starts_with("born"))
    {
        assert!(kept.contains(line), "{line:?} is lost: {kept}");
    }
    assert!(
        kept.contains("n = 2\nborn = \"1979-05-27\"") || kept.contains("born = \"1979-05-27\""),
        "{kept}"
    );
    // Renamed, and moved within a list.
    let moved = json!({
        "again": big, "seeds": ["-9223372036854775809", 0, 9_223_372_036_854_775_808_u64, big],
    });
    let kept = sets(moved);
    assert!(kept.contains("again = 18446744073709551616\n"), "{kept}");
    let seeds = "seeds = [-9223372036854775809, 0, 9223372036854775808, 18446744073709551616]";
    assert!(kept.contains(seeds), "{kept}");
}

/// openrpc.json `settings.set`: what is sent is written: text that was text is no number, though
/// it moves in its list or a number elsewhere in the file is shown so.
#[test]
fn settings_keep_text_that_reads_as_a_number() {
    let hand = "\
[workspaces.\"$HERE\".flows.\"./f.py\"]
agents = {}

[workspaces.\"$HERE\".flows.\"./f.py\".params]
seed = 18446744073709551616
ids = [ \"x\", \"18446744073709551616\" ]

[workspaces.\"/another\".flows.\"./f.py\".params]
most = inf
";
    let mut home = home(hand);
    let big = "18446744073709551616";
    let params = json!({ "seed": big, "ids": [big], "said": "Infinity" });
    let set_up = json!({ "agents": {}, "params": params });
    let sent = json!({ "workspace": home.here, "flow": "./f.py", "remembered": set_up });
    let said = home.does("settings.set", sent);
    assert_eq!(said["remembered"]["params"], params);
    let kept = home.kept();
    for line in [
        "seed = 18446744073709551616\n",
        "ids = [\"18446744073709551616\"]",
        "said = \"Infinity\"",
    ] {
        assert!(kept.contains(line), "{line:?} is not in {kept}");
    }
}

/// openrpc.json `settings.set`: what is sent is written: so is text within the tables or the lists
/// of a list, one of which is taken out, added or moved; and a number moved among them is one still.
#[test]
fn settings_keep_text_that_moves_within_a_list() {
    let hand = "\
[workspaces.\"$HERE\".flows.\"./f.py\"]
agents = {}

[workspaces.\"$HERE\".flows.\"./f.py\".params]
seed = 18446744073709551616
rows = [ { id = \"x\" }, { id = \"18446744073709551616\" } ]
lists = [ [ \"x\" ], [ \"18446744073709551616\" ] ]
mixed = [ { id = \"x\" }, { id = 18446744073709551616 }, { of = \"18446744073709551616\" } ]
";
    let big = "18446744073709551616";
    let text = "\"18446744073709551616\"";
    for (params, lines) in [
        // The first is taken out of each.
        (
            json!({
                "seed": big, "rows": [{ "id": big }], "lists": [[big]],
                "mixed": [{ "id": big }, { "of": big }],
            }),
            [
                format!("rows = [{{id = {text}}}]"),
                format!("lists = [[{text}]]"),
                format!("mixed = [{{id = {big}}}, {{of = {text}}}]"),
            ],
        ),
        // One is put before the others, or they change places.
        (
            json!({
                "seed": big, "rows": [{ "id": 0 }, { "id": "x" }, { "id": big }],
                "lists": [[big], ["x"]],
                "mixed": [{ "of": big }, { "id": big }, { "id": "x" }],
            }),
            [
                format!("rows = [{{id = 0}}, {{id = \"x\"}}, {{id = {text}}}]"),
                format!("lists = [[{text}], [\"x\"]]"),
                format!("mixed = [{{of = {text}}}, {{id = {big}}}, {{id = \"x\"}}]"),
            ],
        ),
        // The one that moved is changed too.
        (
            json!({
                "seed": big, "rows": [{ "id": big, "n": 1 }], "lists": [[big, 1]],
                "mixed": [{ "id": "x" }, { "id": big, "n": 1 }, { "of": big }],
            }),
            [
                format!("rows = [{{id = {text}, n = 1}}]"),
                format!("lists = [[{text}, 1]]"),
                format!("mixed = [{{id = \"x\"}}, {{id = {big}, n = 1}}, {{of = {text}}}]"),
            ],
        ),
    ] {
        let mut home = home(hand);
        let set_up = json!({ "agents": {}, "params": params });
        let sent = json!({ "workspace": home.here, "flow": "./f.py", "remembered": set_up });
        let said = home.does("settings.set", sent);
        assert_eq!(said["remembered"]["params"], params);
        let table: toml::Table = lines.join("\n").replace(big, "7").parse().unwrap();
        let kept = home.kept().replace(big, "7");
        let kept: toml::Table = kept.parse().unwrap();
        let kept = &kept["workspaces"]["$HERE"]["flows"]["./f.py"]["params"];
        assert_eq!(kept["seed"], toml::Value::Integer(7));
        for name in ["rows", "lists", "mixed"] {
            assert_eq!(kept[name], table[name], "{name} of {params}");
        }
    }
}

/// openrpc.json `Backup`: "a backup url equal to the credential-free one answered, keeps what is
/// written", whatever number of minutes stands beside it.
#[test]
fn settings_take_a_target_back_as_it_was_shown() {
    let mut home = home("");
    let target = json!({
        "name": "main", "url": "https://me:tok@git.example/x", "every": 9_223_372_036_854_775_808_u64,
    });
    let sent = json!({ "backup": { "targets": [target], "defaults": ["main"] } });
    let shown = home.does("settings.set", sent)["backup"].clone();
    assert_eq!(shown["targets"][0]["url"], "https://***@git.example/x");
    let again = home.does("settings.set", json!({ "backup": shown }));
    assert_eq!(again["backup"], shown);
    let kept = home.kept();
    for said in [
        "https://me:tok@git.example/x",
        "every = 9223372036854775808",
    ] {
        assert!(kept.contains(said), "{said} is not in {kept}");
    }
}

/// openrpc.json `Backup`: a target written by hand with more minutes than there is a number for is
/// one still, shown with the most there are, and stays as it is written while others are set.
#[test]
fn settings_keep_a_target_of_any_interval() {
    let hand = "\
[backup]
defaults = [ \"main\" ]

[[backup.targets]]
name = \"main\"
url = \"https://me:tok@git.example/x\"
every = 18446744073709551616
";
    let mut home = home(hand);
    let mut backup = home.does("settings.get", json!({}))["backup"].clone();
    assert_eq!(backup["defaults"], json!(["main"]));
    assert_eq!(backup["targets"][0]["every"], json!(u64::MAX));
    let more = json!({ "name": "more", "url": "u" });
    backup["targets"].as_array_mut().unwrap().push(more);
    let said = home.does("settings.set", json!({ "backup": backup }));
    assert_eq!(said["backup"]["targets"][0], backup["targets"][0]);
    assert_eq!(said["backup"]["targets"][1]["name"], json!("more"));
    let kept = home.kept();
    for said in [
        "https://me:tok@git.example/x",
        "every = 18446744073709551616\n",
    ] {
        assert!(kept.contains(said), "{said} is not in {kept}");
    }
    // Another interval that is sent takes its place.
    backup["targets"][0]["every"] = json!(5);
    let said = home.does("settings.set", json!({ "backup": backup }));
    assert_eq!(said["backup"]["targets"][0]["every"], json!(5));
    assert!(home.kept().contains("https://me:tok@git.example/x"));
}

/// openrpc.json `settings.set`: what is sent is written: a float is the one that was sent, to its
/// last digit.
#[test]
fn settings_keep_a_float_to_its_last_digit() {
    // What the daemon that ships asks for itself: `jsonschema`, which these tests alone use, turns
    // it on for the daemon they run, whatever that one asks for.
    let manifest = include_str!("../Cargo.toml");
    let manifest: toml::Value = toml::from_str(manifest).unwrap();
    let features = manifest["dependencies"]["serde_json"]["features"].as_array();
    let is_asked = features.is_some_and(|all| all.contains(&"float_roundtrip".into()));
    assert!(is_asked, "a float is rounded twice as it is read");
    let mut home = home("");
    let here = home.here.clone();
    let params = json!({
        "x": 9.034_667_692_057_475_f64, "deep": [{ "y": 0.123_456_789_012_345_68_f64 }],
    });
    let sent = format!(
        r#"{{"jsonrpc":"2.0","id":77,"method":"settings.set","params":{{"workspace":{here:?},"flow":"./f.py","remembered":{{"agents":{{}},"params":{{"x":9.034667692057475,"deep":[{{"y":0.12345678901234568}}]}}}}}}}}"#
    );
    home.client.send_raw(&sent);
    // As text: a reader that rounds would round both alike.
    let said = home.client.read_text();
    let kept = home.kept();
    for number in ["9.034667692057475", "0.12345678901234568"] {
        assert!(said.contains(number), "{said}");
        assert!(kept.contains(number), "{kept}");
    }
    let said = home.does(
        "settings.get",
        json!({ "workspace": here, "flow": "./f.py" }),
    );
    assert_eq!(said["remembered"]["params"], params);
}

/// openrpc.json `settings.set`: a part of the file that is a date or no number where a table goes
/// is one that says nothing, and what is set takes its place.
#[test]
fn settings_are_set_over_what_is_no_table() {
    let hand = "chat = 1979-05-27\nnotifications = 1979-05-27\ntui = inf\nbackup = inf\n";
    let sent = json!({
        "notifications": { "system": false }, "look": { "theme": "nord" }, "prefer": "flow",
        "backup": { "targets": [{ "name": "a", "url": "u" }], "defaults": ["a"] },
    });
    for hand in [hand, "[notifications]\nkinds = nan\n"] {
        let mut home = home(hand);
        let said = home.does("settings.set", sent.clone());
        assert_eq!(said["notifications"]["system"], json!(false));
        assert_eq!(said["notifications"]["kinds"]["done"], json!(true));
        assert_eq!(said["look"]["theme"], json!("nord"));
        assert_eq!(said["prefer"], json!("flow"));
        assert_eq!(said["backup"]["defaults"], json!(["a"]));
        assert_eq!(said, home.does("settings.get", json!({})));
    }
}

/// settings.schema.json `notifications`, `backup` and a target of it: "unknown keys are kept".
#[test]
fn settings_keep_the_keys_nobody_knows_beside_what_is_set() {
    let hand = "\
[notifications]
system = true
sound = \"bell\" # loud
since = 1979-05-27

[notifications.kinds]
paused = false # new

[backup]
defaults = [\"a\"]
every_day = true

[[backup.targets]]
name = \"a\"
url = \"https://me:pass@h/a\"
note = \"mine\" # whose
born = 07:32:00

[[backup.targets]]
name = \"b\"
url = \"u\"
note = \"gone with it\"
";
    let mut home = home(hand);
    let mut backup = home.does("settings.get", json!({}))["backup"].clone();
    backup["targets"].as_array_mut().unwrap().pop();
    backup["targets"][0]["branch"] = json!("other");
    let notifications = json!({ "system": false, "kinds": { "done": false } });
    home.does(
        "settings.set",
        json!({ "backup": backup, "notifications": notifications }),
    );
    let kept: toml::Value = toml::from_str(&home.kept()).unwrap();
    let is = |at: &toml::Value, said: &str| {
        let at = at
            .as_datetime()
            .map_or_else(|| at.to_string(), ToString::to_string);
        assert_eq!(at, said, "{kept}");
    };
    let told = &kept["notifications"];
    is(&told["system"], "false");
    is(&told["kinds"]["done"], "false");
    is(&told["kinds"]["paused"], "false");
    is(&told["sound"], "\"bell\"");
    is(&told["since"], "1979-05-27");
    let backup = &kept["backup"];
    is(&backup["every_day"], "true");
    assert_eq!(backup["targets"].as_array().unwrap().len(), 1);
    let target = &backup["targets"][0];
    is(&target["branch"], "\"other\"");
    is(&target["url"], "\"https://me:pass@h/a\"");
    is(&target["note"], "\"mine\"");
    is(&target["born"], "07:32:00");
}

/// What this daemon says a date by within itself is nothing a client can say: what is sent is
/// kept as it is sent.
#[test]
fn settings_take_no_value_for_a_date() {
    let mut home = home("");
    let here = home.here.clone();
    let params = json!({ "x": { "\0toml": "hi" }, "y": { "\0toml": "1979-05-27" } });
    let set_up = json!({ "agents": {}, "params": params });
    let sent = json!({ "workspace": here, "flow": "./f.py", "remembered": set_up });
    let said = home.does("settings.set", sent);
    assert_eq!(said["remembered"]["params"], params);
}

/// openrpc.json `settings.set`: "a word no active harness or added CLI answers to being a virtual
/// nous by name": a CLI added under `[clis]` is a harness wherever an agent is said.
#[test]
fn settings_know_the_clis_added() {
    let hand = "[clis.mycli]\ncommand = [\"mycli\", \"--acp\"]\n";
    let mut home = home(hand);
    let here = json!({ "workspace": home.here });
    let mut sent = here.clone();
    sent["chat"] = json!("mycli/m:high");
    sent["ai_chan"] = json!("mycli/m:low");
    let said = home.does("settings.set", sent);
    assert_eq!(said["chat"], json!("mycli/m:high"));
    assert_eq!(said["ai_chan"], json!("mycli/m:low"));
    assert_eq!(
        home.does("settings.get", here.clone())["chat"],
        said["chat"]
    );
    let mut bare = here;
    bare["flow"] = json!("./f.py");
    bare["remembered"] = json!({ "agents": { "a": "mycli" } });
    let why = "a is not given an agent as -a spells one: mycli.";
    assert_eq!(home.refused("settings.set", bare), (400, why.into()));
}

/// settings.schema.json: "applies one change to the file as it then is": forgetting the last
/// workspace, which held nothing, leaves the rest as somebody wrote it.
#[test]
fn settings_are_kept_as_written_when_a_table_empties() {
    let mut home = home("# mine\nlisten = [ \"p2p\" ]  # odd\nspelling = 2\n");
    let here = json!({ "workspace": home.here });
    home.does("workspaces.add", here.clone());
    assert!(home.kept().contains("[workspaces.\"$HERE\"]"));
    home.does("workspaces.forget", here.clone());
    let left = "# mine\nlisten = [ \"p2p\" ]  # odd\nspelling = 2\n";
    assert_eq!(home.kept().trim_end(), left.trim_end());
    home.does("workspaces.add", here.clone());
    let forgot = home.does("settings.forget", here);
    assert_eq!(forgot["forgot"], true);
    assert_eq!(home.kept().trim_end(), left.trim_end());
}

/// settings.schema.json: a writer waits for whoever holds the file's lock, which one that has
/// stopped does for long, and keeps nobody else from being answered.
#[test]
fn a_change_waiting_for_the_settings_keeps_nobody_waiting() {
    let env = IsolatedEnv::new();
    let hand = "[workspaces.\"/gone\"]\nflow = \"x\"\n";
    std::fs::write(env.settings_toml(), hand).unwrap();
    let mut command = env.cmd();
    common::processes::on_one_processor(&mut command);
    let _daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let lock = env.settings_toml().with_file_name(".settings.toml.lock");
    let lock = std::fs::File::create(lock).unwrap();
    lock.lock().unwrap();
    // One that reads no driver's package before it writes: that would have another thread serve.
    let sent =
        r#"{"jsonrpc":"2.0","id":77,"method":"settings.forget","params":{"workspace":"/gone"}}"#;
    client.send_raw(sent);
    std::thread::sleep(Duration::from_millis(300));
    let (served, serves) = std::sync::mpsc::channel();
    let sock = env.sock();
    let other = std::thread::spawn(move || {
        let said = RpcClient::connect(&sock).hello();
        served.send(said.get("result").is_some()).unwrap();
    });
    let served = serves.recv_timeout(Duration::from_secs(10));
    let kept = std::fs::read_to_string(env.settings_toml()).unwrap();
    lock.unlock().unwrap();
    other.join().unwrap();
    assert_eq!(served, Ok(true), "nobody else is served");
    assert_eq!(kept, hand, "it did not wait");
    assert_eq!(client.read_json()["result"]["forgot"], true);
}

/// Whether a process has a file open.
fn has_open(pid: u32, path: &std::path::Path) -> bool {
    if let Ok(held) = std::fs::read_dir(format!("/proc/{pid}/fd")) {
        let mut held = held.filter_map(|one| std::fs::read_link(one.ok()?.path()).ok());
        return held.any(|one| one == path);
    }
    let said = std::process::Command::new("lsof")
        .args(["-a", "-p", &pid.to_string(), "-Fn"])
        .arg(path)
        .output()
        .unwrap();
    let named = format!("n{}", path.display());
    String::from_utf8_lossy(&said.stdout)
        .lines()
        .any(|one| one == named)
}

/// What another program writes while it holds the lock is there still once the
/// daemon has written, which reads the settings only once it has the lock.
#[test]
fn two_programs_that_write_at_once_both_do() {
    let mut home = home("");
    let at = home.env.settings_toml().canonicalize().unwrap();
    let lock = at.with_file_name(".settings.toml.lock");
    let held = std::fs::File::create(&lock).unwrap();
    held.lock().unwrap();
    let pid = home._daemon.0.id();
    let sent = r#"{"jsonrpc":"2.0","id":77,"method":"settings.set","params":{"details":true}}"#;
    home.client.send_raw(sent);
    let until = std::time::Instant::now() + Duration::from_secs(60);
    while !has_open(pid, &lock) {
        assert_eq!(std::fs::read_to_string(&at).unwrap(), "", "it did not wait");
        assert!(
            std::time::Instant::now() < until,
            "it never came to the lock"
        );
        std::thread::sleep(Duration::from_millis(5));
    }
    let aside = at.with_file_name("another");
    std::fs::write(&aside, "theirs = 1\n").unwrap();
    std::fs::rename(&aside, &at).unwrap();
    held.unlock().unwrap();
    assert!(home.client.read_json().get("result").is_some());
    let kept: toml::Table = std::fs::read_to_string(&at).unwrap().parse().unwrap();
    assert_eq!(
        kept.get("theirs").and_then(toml::Value::as_integer),
        Some(1)
    );
    assert_eq!(
        kept.get("details").and_then(toml::Value::as_bool),
        Some(true)
    );
}

/// The first write leaves the settings and their lock, each for this user alone
/// and the lock empty, and nothing else beside them.
#[test]
fn the_first_write_leaves_the_settings_and_their_lock() {
    let mut home = home_with(None);
    let directory = home.env.config.join("hmz");
    let names = || -> Vec<String> {
        let held = std::fs::read_dir(&directory).into_iter().flatten();
        held.map(|one| one.unwrap().file_name().into_string().unwrap())
            .collect()
    };
    let before = names();
    assert!(!before.iter().any(|one| one.contains("settings.toml")));
    home.does("settings.set", json!({ "details": true }));
    let mut left = names();
    left.retain(|one| !before.contains(one));
    left.sort();
    assert_eq!(left, [".settings.toml.lock", "settings.toml"]);
    for name in &left {
        let held = std::fs::metadata(directory.join(name)).unwrap();
        assert_eq!(held.permissions().mode() & 0o7777, 0o600, "{name}");
        assert_eq!(held.len() == 0, name.ends_with(".lock"), "{name}");
    }
}

/// openrpc.json `Remembered`: a flow's setup is kept by its key, what is left out as it was.
#[test]
fn settings_remember_and_forget_a_flow() {
    let mut home = home("[workspaces.\"/other\"]\nflow = \"x\"\n");
    let here = home.here.clone();
    let set = |said: Value| json!({ "workspace": here, "flow": "./f.py", "remembered": said });
    let first = home.does(
        "settings.set",
        set(json!({
            "agents": { "builder": "claude@work/opus:high", "judge": "council" },
            "envs": { "box": "ssh@lab/x" }, "params": { "n": 1, "x": 1.5, "none": null },
            "budget": { "duration": "PT1H", "cost": 2.5 }, "profile_flow": true, "backup": [],
        })),
    );
    assert_eq!(first["flow"], json!("./f.py"));
    assert_eq!(first["flows"], json!(["./f.py"]));
    let remembered = json!({
        "agents": { "builder": "claude@work/opus:high", "judge": "council" },
        "envs": { "box": "ssh@lab/x" }, "params": { "n": 1, "x": 1.5 },
        "budget": { "duration": "PT1H", "cost": 2.5, "graceful": true },
        "profile_flow": true, "profile_environment": false, "backup": [],
    });
    assert_eq!(first["remembered"], remembered);
    let second = home.does(
        "settings.set",
        set(json!({ "agents": { "builder": "claude/opus" } })),
    );
    let mut kept = remembered;
    kept["agents"] = json!({ "builder": "claude/opus:auto" });
    assert_eq!(second["remembered"], kept);
    // What is off is not written: it is what a flow nothing was said of is.
    for on in [true, false] {
        let said = json!({ "agents": {}, "profile_flow": on, "profile_environment": on });
        let said = home.does("settings.set", set(said))["remembered"].clone();
        assert_eq!(
            (&said["profile_flow"], &said["profile_environment"]),
            (&json!(on), &json!(on))
        );
        assert_eq!(home.kept().contains("profile_"), on, "{}", home.kept());
    }
    let gone = home.does("settings.forget", json!({ "workspace": here }));
    assert_eq!(gone["forgot"], json!(true));
    assert_eq!(gone["flow"], json!(""));
    assert_eq!(
        home.kept(),
        "spelling = 2\n\n[workspaces.\"/other\"]\nflow = \"x\"\n\n"
    );
    let again = home.does("settings.forget", json!({ "workspace": here }));
    assert_eq!(again["forgot"], json!(false));
}

/// settings.schema.json (`clis`): a slip of the hand is read as it is meant, and written so by the
/// next change of anything, never by a read. `spelling`: every write sets it to 2, and an
/// environment is read as it stands whatever the file says there.
#[test]
fn slips_are_fixed_by_a_write_and_environments_stay_as_they_are() {
    let old = "\
[clis.mine]
command = [\"mine\"]
host = \"api.example\"

[machines.ssh.lab]
host = \"h\"

[workspaces.\"$HERE\".flows.f.envs]
a = \"ssh@lab/x\"
b = \"ssh@gpu/x\"
c = \"docker@local/x\"
";
    let mut home = home(old);
    let here = home.here.clone();
    let said = home.does("settings.get", json!({ "workspace": here, "flow": "f" }));
    let envs = json!({ "a": "ssh@lab/x", "b": "ssh@gpu/x", "c": "docker@local/x" });
    assert_eq!(said["remembered"]["envs"], envs);
    for method in ["accounts.list", "nous.list"] {
        home.does(method, json!({}));
    }
    assert_eq!(home.kept(), old);
    home.does("settings.set", json!({ "details": true }));
    let kept = home.kept();
    for line in [
        "hosts = [\"api.example\"]",
        "b = \"ssh@gpu/x\"",
        "c = \"docker@local/x\"",
        "spelling = 2",
    ] {
        assert!(kept.contains(line), "{line}: {kept}");
    }
}

/// What is there and cannot be opened is not taken for nothing set.
#[test]
fn settings_that_cannot_be_opened_are_kept() {
    let mut home = home_with(None);
    let here = home.here.clone();
    // Whoever runs the test may be one no mode keeps out.
    std::fs::create_dir_all(home.env.settings_toml()).unwrap();
    let said = home
        .client
        .does("settings.get", json!({ "workspace": here, "flow": "one" }));
    assert_eq!(said, by_default(&here));
    let (_, why) = home.refused("settings.set", json!({ "details": true }));
    assert!(
        why.contains("settings.toml cannot be read: correct or remove it"),
        "{why}"
    );
    assert!(home.env.settings_toml().is_dir());
}

/// Broken settings are read as none, and every change refused naming the file.
#[test]
fn broken_settings_are_kept() {
    let broken = "details = true\n[look\n";
    let mut home = home(broken);
    let here = home.here.clone();
    assert_eq!(
        home.does("settings.get", json!({}))["details"],
        json!(false)
    );
    let flow = json!({ "workspace": here, "flow": "./f", "remembered": { "agents": {} } });
    for (method, params) in [
        ("settings.set", json!({ "details": true })),
        ("settings.set", json!({ "listen": [] })),
        (
            "settings.set",
            json!({ "backup": { "targets": [], "defaults": [] } }),
        ),
        ("settings.set", flow),
        ("settings.forget", json!({ "workspace": here })),
        ("workspaces.add", json!({ "workspace": here })),
        ("workspaces.forget", json!({ "workspace": here })),
    ] {
        let (_, why) = home.refused(method, params.clone());
        assert!(
            why.contains("settings.toml cannot be read: correct or remove it"),
            "{method} {params}: {why}"
        );
        assert_eq!(home.kept(), broken);
    }
    // Nor is one that is no text, or may not be read, taken for one that is not there.
    let at = home.env.settings_toml();
    let may = |mode| {
        std::fs::set_permissions(&at, std::fs::Permissions::from_mode(mode)).unwrap();
    };
    for (kept, mode) in [
        (&b"details = true\n# \xff\n"[..], 0o600),
        (b"details = true\n", 0),
    ] {
        std::fs::write(&at, kept).unwrap();
        may(mode);
        if mode == 0 && std::fs::read(&at).is_ok() {
            eprintln!("not asked: whoever runs this may read anything");
            return;
        }
        let (_, why) = home.refused("settings.set", json!({ "details": false }));
        may(0o600);
        assert!(why.contains("settings.toml cannot be read"), "{why}");
        assert_eq!(std::fs::read(&at).unwrap(), kept);
    }
}
