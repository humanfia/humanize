//! `machines.*`, over an env driver in a process of its own.

mod common;

use std::os::unix::fs::PermissionsExt;

use common::{DaemonGuard, IsolatedEnv, RpcClient, contract, double};
use proptest::prelude::*;
use serde_json::{Value, json};

struct Lab {
    env: IsolatedEnv,
    _daemon: DaemonGuard,
    client: RpcClient,
}

/// A daemon over a settings file, with the double as its `ssh` driver.
fn lab(settings: &str) -> Lab {
    let env = IsolatedEnv::new();
    env.env_driver("ssh");
    std::fs::create_dir_all(env.config.join("hmz")).unwrap();
    std::fs::write(env.settings_toml(), settings).unwrap();
    let daemon = env.spawn_foreground();
    let mut client = RpcClient::connect(&env.sock());
    assert!(client.hello().get("result").is_some());
    Lab {
        env,
        _daemon: daemon,
        client,
    }
}

impl Lab {
    fn refused(&mut self, method: &str, params: Value) -> (i64, String) {
        let said = self.client.call(method, params);
        let error = &said["error"];
        (
            error["code"].as_i64().unwrap_or_else(|| panic!("{said}")),
            error["message"].as_str().unwrap().to_owned(),
        )
    }

    fn kept(&self) -> String {
        contract::kept(&self.env.settings_toml());
        std::fs::read_to_string(self.env.settings_toml()).unwrap()
    }
}

fn names(said: &Value, under: &str) -> Vec<String> {
    let all = said[under].as_array().unwrap().iter();
    all.map(|one| {
        let word = |key: &str| one[key].as_str().unwrap().to_owned();
        format!("{}:{}", word("driver"), word("name"))
    })
    .collect()
}

const HAND: &str = "\
# Written by hand.
language = \"en\"   # and kept

[machines.ssh.lab]
host = \"lab.example\"  # the lab
";

/// A machine is kept as its driver's settings beside Humanize's
/// own, and everything else of the file as somebody wrote it.
#[test]
fn a_machine_is_kept_and_answered() {
    let mut lab = lab(HAND);
    let mode = std::fs::Permissions::from_mode(0o640);
    std::fs::set_permissions(lab.env.settings_toml(), mode).unwrap();
    let set = lab.client.does(
        "machines.set",
        json!({ "driver": "ssh", "name": "gpu-box", "config": { "host": "h", "port": 1 } }),
    );
    let made = json!({
        "driver": "ssh", "name": "gpu-box", "config": { "host": "h", "port": 1 },
        "workdir": "", "fallback": [], "auto": false,
    });
    assert_eq!(set["machines"][0], made);
    assert_eq!(names(&set, "machines"), ["ssh:gpu-box", "ssh:lab"]);
    let written = "\
# Written by hand.
language = \"en\"   # and kept
spelling = 2

[machines.ssh.lab]
host = \"lab.example\"  # the lab

[machines.ssh.gpu-box]
host = \"h\"
port = 1
fallback = []
";
    assert_eq!(lab.kept(), written);
    let mode = std::fs::metadata(lab.env.settings_toml()).unwrap();
    assert_eq!(mode.permissions().mode() & 0o777, 0o640);

    lab.client.does(
        "machines.set",
        json!({
            "driver": "ssh", "name": "auto", "config": { "host": "h" }, "auto": true,
            "workdir": "~/w", "fallback": ["ssh:lab", "docker:box"],
        }),
    );
    let tail = "\
[machines.ssh.auto]
host = \"h\"
workdir = \"~/w\"
fallback = [\"ssh:lab\", \"docker:box\"]
auto = true
";
    assert!(lab.kept().ends_with(tail), "{}", lab.kept());
    let listed = lab.client.does("machines.list", json!({}));
    assert_eq!(listed["machines"][0]["auto"], json!(true));
    assert_eq!(listed["machines"][0]["workdir"], json!("~/w"));
    let local = &listed["local"];
    let system = local["system"].as_str().unwrap();
    assert!(["Linux", "Darwin"].contains(&system), "{local}");
    assert!(local["memory"].as_u64().unwrap() > 1 << 20, "{local}");
    assert!(local["cpus"].as_u64().unwrap() > 0, "{local}");
    let host = local["host"].as_str().unwrap();
    assert!(!host.is_empty(), "{local}");
    // Listed always, and no machine to take out.
    let own = json!({ "driver": "local", "name": host });
    assert_eq!(lab.refused("machines.remove", own).0, 404);
}

/// What stands where the machines go and is no table of them gives way to the first that is saved,
/// and nothing else of the file does.
#[test]
fn a_machine_is_saved_over_what_is_no_table() {
    let mut lab = lab("# Written by hand.\nlanguage = \"en\"   # and kept\nmachines = \"junk\"\n");
    let asked = json!({ "driver": "ssh", "name": "box", "config": { "host": "h" } });
    let set = lab.client.does("machines.set", asked);
    assert_eq!(names(&set, "machines"), ["ssh:box"]);
    let kept = lab.kept();
    let was = "# Written by hand.\nlanguage = \"en\"   # and kept\n";
    assert!(kept.starts_with(was), "{kept}");
    assert!(!kept.contains("junk"), "{kept}");
}

/// What of the settings reads as no machine is left where it is and out of the list, and the
/// machines beside it are in it.
#[test]
fn what_is_no_machine_hides_none() {
    let hand = "\
[machines]
docker = \"text\"

[machines.local.here]

[machines.ssh]
listed = [1]

[machines.ssh.lab]
host = \"h\"

[machines.ssh.off]
host = \"h\"
workdir = \"relative\"

[machines.ssh.-bad]
host = \"h\"

[machines.slurm.queue]
";
    let mut lab = lab(hand);
    let listed = lab.client.does("machines.list", json!({}));
    assert_eq!(names(&listed, "machines"), ["slurm:queue", "ssh:lab"]);
    let kept = std::fs::read_to_string(lab.env.settings_toml()).unwrap();
    assert_eq!(kept, hand);
}

/// `harness` and `affinity` are what an older Humanize kept of a machine of its own
/// drivers, and are settings like any other of a driver somebody added.
#[test]
fn a_machine_keeps_what_its_own_driver_calls_harness() {
    let hand = "\
[machines.ssh.lab]
host = \"h\"
harness = \"x\"
affinity = \"y\"

[machines.toy.box]
host = \"h\"
harness = \"x\"
affinity = \"y\"
";
    let mut lab = lab(hand);
    let toy = lab.env.env_driver("toy").join("env_driver.py");
    let program = std::fs::read_to_string(&toy).unwrap();
    let fields = program.replace("\"made\"}", "\"made\", \"harness\", \"affinity\"}");
    assert_ne!(fields, program);
    std::fs::write(&toy, fields).unwrap();
    let config = json!({ "host": "h", "harness": "x", "affinity": "y" });
    let listed = lab.client.does("machines.list", json!({}));
    assert_eq!(names(&listed, "machines"), ["ssh:lab", "toy:box"]);
    assert_eq!(listed["machines"][0]["config"], json!({ "host": "h" }));
    assert_eq!(listed["machines"][1]["config"], config);
    let sent = json!({
        "driver": "toy", "name": "box", "config": config, "workdir": "~", "replace": true,
    });
    let set = lab.client.does("machines.set", sent);
    assert_eq!(set["machines"][1]["config"], config);
    assert_eq!(set["machines"][1]["workdir"], "~");
    let kept = lab.kept();
    let toy = kept.split("[machines.toy.box]").nth(1).unwrap();
    for line in [
        "harness = \"x\"\n",
        "affinity = \"y\"\n",
        "workdir = \"~\"\n",
    ] {
        assert!(toy.contains(line), "{line:?} is not in {kept}");
    }
}

/// What an older Humanize wrote of a machine reads as it stands, lists and all, and whoever saves
/// that machine again writes no more of where a harness of it ran.
#[test]
fn a_machine_written_before_reads_as_it_stands() {
    let hand = "\
[machines.docker.box]
image = \"ubuntu:24.04\"
gpus = [\"0\"]
made = \"imported\"

[machines.ssh.lab]
host = \"h\"
harness = \"auto\"
affinity = [\"self\", \"local\"]

[machines.ssh.none]
host = \"n\"
affinity = []
";
    let mut lab = lab(hand);
    let listed = lab.client.does("machines.list", json!({}));
    let configs = listed["machines"].as_array().unwrap().iter();
    let configs: Vec<_> = configs.map(|one| one["config"].clone()).collect();
    let docker = json!({ "image": "ubuntu:24.04", "gpus": ["0"], "made": "imported" });
    assert_eq!(
        configs,
        [docker, json!({ "host": "h" }), json!({ "host": "n" })]
    );
    // Looking at it writes nothing.
    assert_eq!(lab.kept(), hand);

    for (name, host) in [("lab", "h"), ("none", "n")] {
        let config = json!({ "host": host });
        let sent = json!({ "driver": "ssh", "name": name, "config": config, "replace": true });
        lab.client.does("machines.set", sent);
    }
    let kept = lab.kept();
    for gone in ["harness", "affinity"] {
        assert!(!kept.contains(gone), "{kept}");
    }
    assert!(
        kept.contains("gpus = [\"0\"]\nmade = \"imported\"\n"),
        "{kept}"
    );
}

/// `python` and `via` say nothing any more to Humanize's own slurm driver, and a machine holding
/// them is shown without them; they are settings like any other of a driver somebody added in its
/// place.
#[test]
fn a_slurm_machine_is_shown_without_what_says_nothing_any_more() {
    let hand = "\
[machines.slurm.hpc]
partition = \"gpu\"
python = \"/usr/bin/python3\"
via = \"tcp\"
fallback = [\"ssh:lab\"]

[machines.ssh.lab]
host = \"h\"
python = \"/p\"
via = \"v\"
";
    let mut lab = lab(hand);
    let listed = lab.client.does("machines.list", json!({}));
    assert_eq!(names(&listed, "machines"), ["slurm:hpc", "ssh:lab"]);
    let (hpc, other) = (&listed["machines"][0], &listed["machines"][1]);
    assert_eq!(hpc["config"], json!({ "partition": "gpu" }));
    assert_eq!(hpc["fallback"], json!(["ssh:lab"]));
    let whole = json!({ "host": "h", "python": "/p", "via": "v" });
    assert_eq!(other["config"], whole);
    // Looking at it writes nothing.
    assert_eq!(lab.kept(), hand);

    let theirs = lab.env.env_driver("slurm").join("env_driver.py");
    let program = std::fs::read_to_string(&theirs).unwrap();
    let fields = program.replace("\"made\"}", "\"made\", \"python\", \"via\"}");
    assert_ne!(fields, program);
    std::fs::write(&theirs, fields).unwrap();
    let config = json!({ "host": "h", "python": "/p", "via": "v" });
    let sent = json!({ "driver": "slurm", "name": "hpc", "config": config, "replace": true });
    let set = lab.client.does("machines.set", sent);
    assert_eq!(set["machines"][0]["config"], config);
    let kept = lab.kept();
    let hpc = kept.split("[machines.slurm.hpc]").nth(1).unwrap();
    let hpc = hpc.split("\n[").next().unwrap();
    assert!(hpc.contains("python = \"/p\"\nvia = \"v\"\n"), "{kept}");
}

/// What is no machine is refused, saying why, and nothing is written.
#[test]
fn what_is_no_machine_is_refused() {
    let mut lab = lab(HAND);
    for (said, code, why) in [
        (
            json!({ "name": "lab", "config": { "host": "x" } }),
            409,
            "ssh runtime 'lab' already exists",
        ),
        (
            json!({ "driver": "none" }),
            400,
            "there is no env driver none",
        ),
        (
            json!({ "driver": "local" }),
            400,
            "x: local has no runtimes",
        ),
        (
            json!({ "driver": "No" }),
            400,
            "'No' is not an env driver id",
        ),
        (
            json!({ "config": {} }),
            400,
            "the runtime x cannot be read: host: Field required",
        ),
        (
            json!({ "config": { "host": "h", "auto": true } }),
            400,
            "say auto beside the config, not in it",
        ),
        (
            json!({ "fallback": ["ssh:x"] }),
            400,
            "x: a runtime cannot fall back to itself",
        ),
        (
            json!({ "fallback": ["ssh:a", "ssh:a"] }),
            400,
            "x: fallback ssh:a is named twice",
        ),
        (
            json!({ "fallback": ["local:a"] }),
            400,
            "x: fallback 'local:a' names local, which has no runtimes: the machine hmz runs on is never fallen back to",
        ),
        (
            json!({ "fallback": ["a"] }),
            400,
            "x: fallback 'a' must be <driver>:<name>, the driver an env driver's id, as ssh, docker, swarm, apple-container, slurm are",
        ),
        (
            json!({ "workdir": "here" }),
            400,
            "the workdir 'here' must be absolute or under ~/",
        ),
        (
            json!({ "workdir": "~x" }),
            400,
            "the workdir '~x' must be absolute or under ~/",
        ),
        (
            json!({ "workdir": "/a\"b" }),
            400,
            "the workdir '/a\"b' cannot contain newlines or quotes",
        ),
        (
            json!({ "name": "-x" }),
            400,
            "invalid runtime name '-x': must start with a letter or digit and contain only letters, digits, dots, dashes, and underscores",
        ),
    ] {
        let mut params = json!({ "driver": "ssh", "name": "x", "config": { "host": "h" } });
        for (key, value) in said.as_object().unwrap() {
            params[key] = value.clone();
        }
        assert_eq!(
            lab.refused("machines.set", params.clone()),
            (code, why.to_owned()),
            "{params}"
        );
        assert_eq!(lab.kept(), HAND);
    }
    let replaced = lab.client.does(
        "machines.set",
        json!({ "driver": "ssh", "name": "lab", "config": { "host": "x" }, "replace": true }),
    );
    assert_eq!(replaced["machines"][0]["config"], json!({ "host": "x" }));
}

/// openrpc.json `machines.set`: "what is left out is the Config's default", and so is a config
/// itself: a machine is replaced by what is said of it now, and keeps nothing it had.
#[test]
fn a_machine_replaced_keeps_no_setting() {
    let mut lab = lab(HAND);
    let easy = lab.env.env_driver("easy").join("env_driver.py");
    let program = std::fs::read_to_string(&easy).unwrap();
    let program = program.replace("if not config.get(\"host\"):", "if False:");
    std::fs::write(&easy, program).unwrap();
    let mut one = json!({ "driver": "easy", "name": "x", "config": { "host": "h" } });
    let made = lab.client.does("machines.set", one.clone());
    assert_eq!(made["machines"][0]["config"], json!({ "host": "h" }));
    one.as_object_mut().unwrap().remove("config");
    one["replace"] = json!(true);
    let replaced = lab.client.does("machines.set", one);
    assert_eq!(replaced["machines"][0]["config"], json!({}));
    assert!(!lab.kept().contains("host = \"h\""), "{}", lab.kept());
}

/// A machine sent back as it was shown is the one there was, whatever its numbers.
#[test]
fn a_machine_sent_back_keeps_its_numbers() {
    let hand = "\
[machines.ssh.lab]
host = \"lab.example\"

[machines.ssh.lab.options]
most = 18446744073709551616 # kept
next = 9223372036854775808 # so is this
";
    let mut lab = lab(hand);
    let shown = lab.client.does("machines.list", json!({}))["machines"][0].clone();
    let mut sent = json!({ "driver": "ssh", "name": "lab", "config": shown["config"] });
    sent["workdir"] = json!("/srv");
    sent["replace"] = json!(true);
    let said = lab.client.does("machines.set", sent);
    assert_eq!(said["machines"][0]["config"], shown["config"]);
    let kept = std::fs::read_to_string(lab.env.settings_toml()).unwrap();
    for line in hand.lines() {
        assert!(kept.contains(line), "{line:?} is lost: {kept}");
    }
}

/// The table `runtimes`, where earlier releases kept machines, as one of them or a hand wrote it.
const EARLIER: &str = "\
[runtimes.ssh.lab]  # the lab
host = \"Infinity\"
port    = 22
affinity = \"there\"
fallback = [\"ssh:gpu\"] # and then

  # Kept for later.
[runtimes.docker.box]
endpoint = 'ssh:lab'
since = 1979-05-27

[runtimes.gone]
odd = inf

";

/// settings.schema.json: the table `runtimes` names no machine to
/// any method, and stays byte for byte what it was through every write.
#[test]
fn the_table_runtimes_is_kept_and_never_read() {
    let mut lab = lab(&format!("{EARLIER}[machines.ssh.gpu]\nhost = \"g\"\n"));
    let listed = lab.client.does("machines.list", json!({}));
    assert_eq!(names(&listed, "machines"), ["ssh:gpu"]);
    let same = json!({ "driver": "ssh", "name": "lab" });
    let why = "There is no ssh machine called lab.".to_owned();
    for method in ["machines.remove", "machines.check"] {
        assert_eq!(lab.refused(method, same.clone()).0, 404, "{method}");
    }
    assert_eq!(lab.refused("machines.remove", same.clone()), (404, why));

    // Of the same name, with no `replace`: there is none to be in its way.
    let host = |name: &str| json!({ "driver": "ssh", "name": name, "config": { "host": "new" } });
    let set = lab.client.does("machines.set", host("lab"));
    assert_eq!(names(&set, "machines"), ["ssh:gpu", "ssh:lab"]);
    assert_eq!(set["machines"][1]["config"], json!({ "host": "new" }));
    assert!(lab.kept().contains(EARLIER), "{}", lab.kept());
    lab.client.does("settings.set", json!({ "details": true }));
    assert!(lab.kept().contains(EARLIER), "{}", lab.kept());
    let left = lab.client.does("machines.remove", same);
    assert_eq!(names(&left, "machines"), ["ssh:gpu"]);
    assert!(lab.kept().contains(EARLIER), "{}", lab.kept());
}

/// A whole number past 64 bits is refused, never saved as the float nearest to it.
#[test]
fn a_number_past_64_bits_is_refused() {
    let mut lab = lab(HAND);
    let sent = r#"{"jsonrpc":"2.0","id":77,"method":"machines.set","params":{"driver":"ssh","name":"n","config":{"host":"h","options":{"n":18446744073709551616}}}}"#;
    lab.client.send_raw(sent);
    let said = lab.client.read_json();
    assert_eq!(said["error"]["code"], json!(400), "{said}");
    assert_eq!(
        std::fs::read_to_string(lab.env.settings_toml()).unwrap(),
        HAND
    );
}

/// What is saved is what was sent, a float to its last digit.
#[test]
fn a_float_is_kept_to_its_last_digit() {
    let mut lab = lab(HAND);
    let sent = r#"{"jsonrpc":"2.0","id":77,"method":"machines.set","params":{"driver":"ssh","name":"n","config":{"host":"h","options":{"n":9.034667692057475}}}}"#;
    lab.client.send_raw(sent);
    // As text: a reader that rounds would round both alike.
    let said = lab.client.read_text();
    assert!(said.contains("9.034667692057475"), "{said}");
    let kept = std::fs::read_to_string(lab.env.settings_toml()).unwrap();
    assert!(kept.contains("9.034667692057475"), "{kept}");
}

/// Of many who save a machine of one name at once, one does.
#[test]
fn a_name_is_taken_once() {
    let lab = lab(HAND);
    let sock = lab.env.sock();
    let saves = &|n: usize| {
        let mut client = RpcClient::connect(&sock);
        client.hello();
        let host = json!({ "host": format!("h{n}") });
        let said = json!({ "driver": "ssh", "name": "box", "config": host });
        let said = client.call("machines.set", said);
        said["error"]["code"].as_i64()
    };
    let codes: Vec<_> = std::thread::scope(|scope| {
        let all: Vec<_> = (0..6).map(|n| scope.spawn(move || saves(n))).collect();
        all.into_iter().map(|one| one.join().unwrap()).collect()
    });
    let refused = codes.iter().filter(|one| **one == Some(409)).count();
    assert_eq!(refused, 5, "{codes:?}");
    assert!(codes.contains(&None), "{codes:?}");
}

/// Removing answers what is left, and refuses one there is none of.
#[test]
fn a_machine_is_removed() {
    let mut lab = lab(HAND);
    let why = lab.refused(
        "machines.remove",
        json!({ "driver": "ssh", "name": "missing" }),
    );
    assert_eq!(why, (404, "There is no ssh machine called missing.".into()));
    let left = lab
        .client
        .does("machines.remove", json!({ "driver": "ssh", "name": "lab" }));
    assert_eq!(left["machines"], json!([]));
    let kept = "# Written by hand.\nlanguage = \"en\"   # and kept\nspelling = 2\n\n";
    assert_eq!(lab.kept(), kept);
}

/// openrpc.json: machines are asked of by `machines.*` alone. What `runtimes.*` said and changed
/// before 5.0.0 is no method any more, declared or not.
#[test]
fn there_is_no_method_of_the_name_machines_went_by() {
    let mut lab = lab(HAND);
    let declared = lab.client.does("rpc.discover", json!({}));
    let declared = declared["methods"].as_array().unwrap().iter();
    let mut names = declared.map(|one| one["name"].as_str().unwrap());
    assert!(names.all(|one| !one.starts_with("runtimes.")));
    let saved = json!({ "driver": "ssh", "name": "lab" });
    for (method, params) in [
        ("runtimes.list", json!({})),
        ("runtimes.drivers", json!({})),
        (
            "runtimes.set",
            json!({ "driver": "ssh", "name": "lab", "config": {}, "replace": true }),
        ),
        ("runtimes.remove", saved.clone()),
        ("runtimes.check", saved),
        ("runtimes.discover", json!({ "driver": "ssh" })),
    ] {
        let none = format!("There is no method {method}.");
        assert_eq!(lab.refused(method, params), (-32601, none));
    }
    assert_eq!(lab.kept(), HAND);
}

/// settings.schema.json (`spelling`): a write that saves a machine leaves the environments there
/// are as they stand, in a file that does not say how they are written too.
#[test]
fn an_environment_stays_as_it_is_as_a_machine_is_saved() {
    let hand = "\
[machines.ssh.lab]
host = \"h\"

[workspaces.\"/work\".flows.ralph.envs]
box = \"ssh@gpu/x\"
far = \"ssh@lab/x\"
";
    let mut lab = lab(hand);
    let gpu = json!({ "driver": "ssh", "name": "gpu", "config": { "host": "gpu.example" } });
    lab.client.does("machines.set", gpu);
    let kept = lab.kept();
    assert!(kept.contains("[machines.ssh.gpu]"), "{kept}");
    assert!(
        kept.contains("box = \"ssh@gpu/x\"\nfar = \"ssh@lab/x\""),
        "{kept}"
    );
}

/// A check says what the machine has, or why it was not reached, never failing.
#[test]
fn a_machine_is_checked() {
    let hand = "[machines.ssh.offline]\nhost = \"offline.example\"\n\n[machines.gone.box]\n";
    let mut lab = lab(hand);
    let nothing = json!({
        "reached": false, "said": "", "home": "", "cpus": 0.0, "memory": 0, "gpus": [],
        "usable": null, "gpu_memory": 0, "runtimes": [], "version": "", "short": [], "nodes": [],
    });
    let whole = json!({
        "reached": true, "said": "", "home": "/home/lab", "cpus": 8.0, "memory": 1024,
        "gpus": ["0", "1"], "usable": null, "gpu_memory": 512, "runtimes": ["runc"],
        "version": "9.9", "short": [], "nodes": [],
    });
    let with = |of: &Value, more: Value| {
        let mut said = of.clone();
        for (key, value) in more.as_object().unwrap() {
            said[key] = value.clone();
        }
        said
    };
    for (config, expected) in [
        (
            None,
            with(
                &nothing,
                json!({ "said": "offline.example does not answer" }),
            ),
        ),
        (Some("h"), whole.clone()),
        (Some("curious"), whole.clone()),
        (
            Some("short"),
            with(
                &whole,
                json!({ "said": "too small", "short": ["64 CPUs, and it has 8"] }),
            ),
        ),
        (
            Some("full"),
            with(
                &whole,
                json!({ "gpus": ["3", "5"], "usable": ["5"], "nodes": ["a", "b"] }),
            ),
        ),
        (
            Some("small"),
            with(
                &whole,
                json!({
                    "said": "it has 8 CPUs", "home": "", "runtimes": [], "version": "",
                    "short": ["it has 8 CPUs"],
                }),
            ),
        ),
        (
            Some("terse"),
            with(
                &whole,
                json!({ "home": "", "runtimes": [], "version": "", "short": ["it is not usable"] }),
            ),
        ),
        (
            Some("mute"),
            with(&nothing, json!({ "said": "it is not usable" })),
        ),
        (
            Some("broken"),
            with(&nothing, json!({ "said": "broken broke" })),
        ),
    ] {
        let mut params = json!({ "driver": "ssh", "name": "offline" });
        if let Some(host) = config {
            params["config"] = json!({ "host": host });
        }
        let said = lab.client.does("machines.check", params);
        assert_eq!(said, expected, "{config:?}");
    }
    let gone = with(&nothing, json!({ "said": "there is no env driver gone" }));
    let gone_box = json!({ "driver": "gone", "name": "box" });
    assert_eq!(lab.client.does("machines.check", gone_box), gone);
    // What is described is refused as a save of it is, and neither kept nor told what is
    // Humanize's own.
    let sent = |config: Value| json!({ "driver": "ssh", "name": "offline", "config": config });
    for (config, why) in [
        (json!({ "host": "h", "nope": 1 }), "nope: Extra inputs"),
        (
            json!({ "host": "h", "driver": "ssh", "name": "x", "workdir": "/w", "fallback": [] }),
            "say driver, fallback, name, workdir beside the config, not in it",
        ),
    ] {
        for method in ["machines.check", "machines.set"] {
            let (code, said) = lab.refused(method, sent(config.clone()));
            assert_eq!(code, 400, "{said}");
            assert!(said.contains(why), "{said}");
        }
    }
    let mut whole = sent(json!({ "host": "asked" }));
    whole["workdir"] = json!("~");
    whole["fallback"] = json!(["ssh:other"]);
    lab.client.does("machines.check", whole);
    assert_eq!(lab.kept(), hand);
    let heard = lab.env.data.join("hmz/envdrivers/ssh/heard.jsonl");
    let heard = std::fs::read_to_string(heard).unwrap();
    let asked = heard
        .lines()
        .map(|one| serde_json::from_str::<Value>(one).unwrap());
    let mut asked = asked.filter(|one| one["method"] == "env.check");
    let last = asked.next_back().unwrap()["params"]["config"].clone();
    assert_eq!(last, json!({ "host": "asked", "name": "offline" }));
    let why = lab.refused("machines.check", json!({ "driver": "ssh", "name": "none" }));
    assert_eq!(why, (404, "There is no ssh machine called none.".into()));
}

/// What a driver finds is offered as it would be saved, saying what is.
#[test]
fn machines_are_discovered() {
    let mut lab = lab(HAND);
    let found = lab
        .client
        .does("machines.discover", json!({ "driver": "ssh" }));
    let expected = json!({ "found": [
        { "name": "lab", "config": { "host": "lab.example", "made": "imported" }, "saved": true },
        { "name": "new", "config": { "host": "new.example" }, "saved": false },
    ] });
    assert_eq!(found, expected);
    let none = json!({ "driver": "ssh", "source": "none" });
    assert_eq!(
        lab.client.does("machines.discover", none),
        json!({ "found": [] })
    );
    // One that says it looks for none is not asked to.
    let shy = lab.env.env_driver("shy");
    let program = std::fs::read_to_string(shy.join("env_driver.py")).unwrap();
    let program = program.replace("[\"discover\", \"address\"]", "[\"address\"]");
    std::fs::write(shy.join("env_driver.py"), program).unwrap();
    let looked = lab
        .client
        .does("machines.discover", json!({ "driver": "shy" }));
    assert_eq!(looked, json!({ "found": [] }));
    let heard = std::fs::read_to_string(shy.join("heard.jsonl")).unwrap();
    assert!(!heard.contains("env.discover"), "{heard}");
    let broken = json!({ "driver": "ssh", "source": "broken" });
    let why = "The ssh driver could not look: no such file";
    assert_eq!(lab.refused("machines.discover", broken), (503, why.into()));
    let why = "The nope driver could not look: there is no env driver nope";
    let nope = json!({ "driver": "nope" });
    assert_eq!(lab.refused("machines.discover", nope), (503, why.into()));
}

/// A driver that is only a source of the workspace is none that is used, which is
/// said with how it is installed.
#[test]
fn a_driver_not_installed_says_how_it_is() {
    let mut lab = lab("[machines.mine.box]\n");
    let sources = lab.env.workspace.join(".hmz/envdrivers");
    std::fs::create_dir_all(&sources).unwrap();
    let source = sources.join("mine");
    std::fs::rename(lab.env.env_driver("mine"), &source).unwrap();
    let why = format!(
        "mine runs only from an installed copy. Install or refresh it with hmz driver env install \
         {}",
        source.canonicalize().unwrap().display()
    );
    let none = "there is no env driver mine";
    let box_ = json!({ "driver": "mine", "name": "box" });
    let here = json!({ "driver": "mine", "name": "box", "workspace": lab.env.workspace });
    assert_eq!(lab.client.does("machines.check", box_)["said"], none);
    let said = lab.client.does("machines.check", here.clone());
    assert_eq!(said["said"], why);
    let mut described = here.clone();
    described["config"] = json!({});
    assert_eq!(lab.refused("machines.set", described), (400, why.clone()));
    let looked = format!("The mine driver could not look: {why}");
    let here = json!({ "driver": "mine", "workspace": lab.env.workspace });
    assert_eq!(lab.refused("machines.discover", here), (503, looked));
}

/// Every driver is described, one that cannot be started saying why.
#[test]
fn drivers_are_described() {
    let mut lab = lab("");
    let broken = lab.env.env_driver("broken");
    std::fs::write(broken.join("env_driver.py"), "raise SystemExit(3)\n").unwrap();
    let plain = lab.env.env_driver("plain").join("env_driver.py");
    let program = std::fs::read_to_string(&plain).unwrap();
    let program = program.replace("[\"discover\", \"address\"]", "[]");
    std::fs::write(plain, program).unwrap();
    let said = lab.client.does("machines.drivers", json!({}));
    let all = said["env_drivers"].as_array().unwrap();
    let ssh = all.iter().find(|one| one["id"] == "ssh").unwrap();
    assert_eq!(ssh["schema"]["required"], json!(["host"]));
    let mut ssh = ssh.clone();
    ssh.as_object_mut().unwrap().remove("schema");
    let expected = json!({
        "id": "ssh", "name": "Double",
        "description": "Machines that are as their settings say, for tests.",
        "source": "user", "env_mixins": ["gpu"], "pool": "compute", "here_default": false,
        "discovers": true, "addresses": true, "error": "",
    });
    assert_eq!(ssh, expected);
    let broken = all.iter().find(|one| one["id"] == "broken").unwrap();
    assert_eq!(broken["schema"], Value::Null);
    let why = broken["error"].as_str().unwrap();
    assert!(why.contains("exit status: 3"), "{broken}");
    let plain = all.iter().find(|one| one["id"] == "plain").unwrap();
    assert_eq!(plain["error"], "");
    // One that neither looks for machines nor takes an address, and one nobody can ask.
    for one in [plain, broken] {
        for can in ["discovers", "addresses"] {
            assert_eq!(one[can], json!(false), "{can}: {one}");
        }
    }
    assert!(all.iter().all(|one| one["id"] != "local"));
}

/// What a driver said it is is answered on without another process
/// of it, until a file of its package is another; one that could not say is asked at every call.
#[test]
fn an_env_driver_is_asked_once_what_it_is() {
    let env = IsolatedEnv::new();
    let (at, asked) = (
        env.data.join("hmz/envdrivers/toy"),
        env.tmp.path().join("heard"),
    );
    std::fs::create_dir_all(&at).unwrap();
    let manifest = format!(
        "format = \"1\"\ntype = \"env-driver\"\nid = \"toy\"\nname = \"Toy\"\n\
         [exec]\ncommand = [\"python3\", {}]\n",
        json!(double("driver").join("driver.py"))
    );
    std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    let says = |said: &Value| std::fs::write(at.join("says.json"), said.to_string()).unwrap();
    says(&json!({}));
    let mut command = env.cmd();
    command.env("HMZ_TEST_HEARD", &asked);
    let _daemon = env.spawns(command);
    let mut client = RpcClient::connect(&env.sock());
    client.hello();
    let mut toy = || {
        let said = client.does("machines.drivers", json!({}));
        let all = said["env_drivers"].as_array().unwrap();
        let toy = all.iter().find(|one| one["id"] == "toy").unwrap();
        let heard = std::fs::read_to_string(&asked).unwrap();
        let hellos = heard.lines().filter(|one| *one == "toy driver.hello");
        (toy.clone(), hellos.count())
    };

    let (first, hellos) = toy();
    assert_eq!((&first["error"], hellos), (&json!(""), 1), "{first}");
    assert_eq!(toy(), (first.clone(), 1));

    let schema = json!({ "type": "object", "properties": { "host": { "type": "string" } } });
    let info = json!({ "id": "toy", "config_schema": schema, "capabilities": ["discover"] });
    says(&json!({ "driver.info": { "answer": info } }));
    for _ in 0..2 {
        let (edited, hellos) = toy();
        assert_eq!((&edited["schema"], hellos), (&schema, 2), "{edited}");
        assert_eq!(edited["discovers"], true);
    }

    says(&json!({ "driver.info": { "refuse": ["EnvUnavailable", "Not now."] } }));
    for asked in [3, 4] {
        let (refused, hellos) = toy();
        assert_eq!((&refused["schema"], hellos), (&Value::Null, asked));
        assert_eq!(refused["error"], "Not now.");
    }
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 128, failure_persistence: None, ..ProptestConfig::default() })]

    /// Only a machine whose `auto` is `true` is ever answered as opted in.
    #[test]
    fn only_true_opts_a_machine_in(
        kept in proptest::collection::vec(0..7usize, 1..6),
    ) {
        thread_local! {
            static LAB: std::cell::RefCell<Lab> = std::cell::RefCell::new(lab(""));
        }
        let values = ["", "auto = true", "auto = false", "auto = 1", "auto = \"true\"", "auto = [true]", "auto = 1.0"];
        let mut text = String::new();
        for (at, auto) in kept.iter().enumerate() {
            text += &format!("[machines.ssh.m{at}]\nhost = \"h\"\n{}\n", values[*auto]);
        }
        LAB.with_borrow_mut(|lab| {
            std::fs::write(lab.env.settings_toml(), &text).unwrap();
            let listed = lab.client.does("machines.list", json!({}));
            let listed = listed["machines"].as_array().unwrap();
            prop_assert_eq!(listed.len(), kept.len());
            for (at, auto) in kept.iter().enumerate() {
                prop_assert_eq!(&listed[at]["auto"], &json!(*auto == 1), "{}", text);
            }
            Ok(())
        })?;
    }
}
