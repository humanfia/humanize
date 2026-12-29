//! Black-box tests of the drivers there are: listed, installed, removed, and asked what they are in
//! processes of their own.

mod common;

use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::pythons::script;
use common::{DaemonGuard, IsolatedEnv, RpcClient, double};

/// Which Python the interpreter of these tests says it is.
const PYTHON: &str = "3.12.7";

/// A home with an interpreter that is a double, and a daemon in it.
struct Home {
    daemon: Option<DaemonGuard>,
    env: IsolatedEnv,
}

impl Home {
    fn new() -> Self {
        let mut home = Self::silent();
        // Where Humanize's own drivers are, and what hosts one of format 0.
        let own = home.at("own");
        let said = json!({
            "hmz.flows": own.join("flows"),
            "hmz.drivers": own.join("drivers"),
            "hmz.harnessdrivers": own.join("harnessdrivers"),
            "hmz.envdrivers": own.join("envdrivers"),
            "version": PYTHON,
            "implementation": "cpython",
            "platform": "linux-x86_64",
        });
        put(&home.at("answers.json"), &said.to_string());
        let says = format!(
            "case \"$1\" in\n\
             -*Pc) echo \"$1 ${{PYTHONDONTWRITEBYTECODE-unset}}\" >> '{}'; cat '{}' ;;\n\
             *) exec python3 '{}' ;;\nesac\n",
            home.at("asked").display(),
            home.at("answers.json").display(),
            double("driver").join("driver.py").display()
        );
        script(&home.at("python"), &says);
        home.starts();
        home
    }

    /// One with no daemon yet, and no Python.
    fn silent() -> Self {
        let env = IsolatedEnv::new();
        Self { daemon: None, env }
    }

    fn starts(&mut self) {
        let mut command = self.env.cmd();
        command
            .env("HMZ_PYTHON", self.at("python"))
            .env("HMZ_TEST_HEARD", self.at("heard"))
            .env_remove("PYTHONDONTWRITEBYTECODE");
        let child = command.arg("run").stdout(Stdio::null()).spawn().unwrap();
        let daemon = self.daemon.insert(DaemonGuard(child));
        daemon.comes_up(&self.env.sock());
    }

    fn at(&self, name: &str) -> PathBuf {
        self.env.tmp.path().canonicalize().unwrap().join(name)
    }

    /// A place of the data directory.
    fn data(&self, name: &str) -> PathBuf {
        self.at("data/hmz").join(name)
    }

    fn client(&self) -> RpcClient {
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        client
    }

    /// Every message the drivers heard, `<the directory of the package> <method>`.
    fn heard(&self) -> Vec<String> {
        let said = std::fs::read_to_string(self.at("heard")).unwrap_or_default();
        said.lines().map(str::to_owned).collect()
    }
}

fn put(at: &Path, text: &str) {
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, text).unwrap();
}

/// The package of a driver: `kind` `env` or `harness`, and what its manifest says after its name.
fn package(at: &Path, kind: &str, id: &str, format: &str, rest: &str) {
    let text = format!(
        "format = \"{format}\"\ntype = \"{kind}-driver\"\nid = \"{id}\"\nname = \"The {id}\"\n{rest}\n"
    );
    put(&at.join("hmz.toml"), &text);
}

/// One of format 1, whose process is the double.
fn own(at: &Path, kind: &str, id: &str, rest: &str) {
    let program = double("driver").join("driver.py");
    let rest = format!(
        "{rest}\n[exec]\ncommand = [\"python3\", \"{}\"]",
        program.display()
    );
    package(at, kind, id, "1", &rest);
}

const OBJECT: &str = "driver.object = \"the_driver:Driver\"";

fn ids(said: &Value) -> Vec<&str> {
    let all = said.as_array().unwrap().iter();
    all.map(|one| one["id"].as_str().unwrap()).collect()
}

fn whys(said: &Value) -> Vec<&str> {
    let all = said["skipped"].as_array().unwrap().iter();
    all.map(|one| one["why"].as_str().unwrap()).collect()
}

fn refused(said: &Value, code: i64, why: &str) {
    assert_eq!(said["error"]["code"], code, "{said}");
    let message = said["error"]["message"].as_str().unwrap();
    assert!(message.contains(why), "{message}");
}

/// REQ-DAEMON-016 (Listing a format 1 driver): every field of both kinds, from the manifest.
#[test]
fn req_daemon_016_a_driver_is_listed_with_all_its_package_says() {
    let home = Home::new();
    let mut client = home.client();
    let env = home.at("env");
    let more = "description = \"About it\"\nurl = \"git+https://me:key@x.test/r@v1#d\"\n\
                [driver]\nenv-mixins = [\"cpu\", \"gpu\"]\npool = \"compute\"\nhere-default = true";
    own(&env, "env", "one", more);
    let said = client.does("envdrivers.install", json!({ "source": env }));
    let at = home.data("envdrivers/one");
    let expected = json!({
        "id": "one", "name": "The one", "description": "About it", "origin": "user", "verse": "",
        "at": at, "object": "", "env_mixins": ["cpu", "gpu"], "pool": "compute",
        "here_default": true, "dependencies": [], "requires_python": "",
        "url": "git+https://***@x.test/r@v1#d",
        "installed": { "version": "current", "commit": "", "url": env, "path": "" },
        "site": "", "ready": true,
    });
    assert_eq!(said["said"], "installed one current");
    assert_eq!(said["touched"], expected);
    assert_eq!(said["env_drivers"], json!([expected]));

    // Told to whoever asks, so without what it was signed in with.
    let record = home.data("envdrivers/one/.installed.json");
    let kept = std::fs::read_to_string(&record).unwrap();
    let mut kept: Value = serde_json::from_str(&kept).unwrap();
    kept["url"] = json!("https://me:key@x.test/r");
    put(&record, &kept.to_string());
    let said = client.does("envdrivers.list", json!({}));
    assert_eq!(
        said["env_drivers"][0]["installed"]["url"],
        "https://***@x.test/r"
    );

    let harness = home.at("harness");
    let more = "url = \"https://me:key@x.test/h.zip\"\n[driver]\naliases = [\"deux\"]\n\
                agent-mixins = [\"fork\"]\nenvironment = false";
    own(&harness, "harness", "two", more);
    let said = client.does("harnessdrivers.install", json!({ "source": harness }));
    let expected = json!({
        "id": "two", "name": "The two", "description": "", "origin": "user", "verse": "",
        "at": home.data("harnessdrivers/two"), "object": "", "aliases": ["deux"],
        "agent_mixins": ["fork"], "reflective": ["mcp"], "environment": false,
        "dependencies": [], "requires_python": "", "url": "https://***@x.test/h.zip",
        "installed": { "version": "current", "commit": "", "url": harness, "path": "" },
        "site": "", "ready": true, "loads": true, "error": "",
    });
    assert_eq!(said["said"], "installed two");
    assert_eq!(said["touched"], expected);
    assert_eq!(said["harness_drivers"], json!([expected]));
    let mut expected = expected;
    expected["shadowed"] = json!([]);
    for name in ["two", "deux"] {
        assert_eq!(
            client.does("harnessdrivers.get", json!({ "id": name })),
            expected
        );
    }
    let record = home.data("harnessdrivers/two/.installed.json");
    let kept = std::fs::read_to_string(&record).unwrap();
    let mut kept: Value = serde_json::from_str(&kept).unwrap();
    kept["url"] = json!("https://me:key@x.test/r");
    put(&record, &kept.to_string());
    let said = client.does("harnessdrivers.get", json!({ "id": "two" }));
    assert_eq!(said["installed"]["url"], "https://***@x.test/r");
    refused(
        &client.call("harnessdrivers.get", json!({ "id": "three" })),
        404,
        "There is no harness driver three.",
    );
}

/// REQ-ENVDRV-009, REQ-DAEMON-042: what a format 0 driver depends on is installed by its host
/// before it is put in place, where `envdrivers.list` says.
#[test]
fn req_envdrv_009_dependencies_are_installed_before_the_driver() {
    let home = Home::new();
    let mut client = home.client();
    let from = home.at("from");
    let rest = format!("dependencies = [\"e2b>=1.5\"]\nrequires-python = \">=3.11\"\n{OBJECT}");
    package(&from, "env", "one", "0", &rest);
    let refuses = r#"{"driver.prepare": {"refuse": ["EnvUnavailable", "it takes uv"]}}"#;
    put(&from.join("says.json"), refuses);
    let said = client.call("envdrivers.install", json!({ "source": from }));
    refused(&said, 400, "it takes uv");
    let place = home.data("envdrivers");
    assert_eq!(place.read_dir().unwrap().count(), 0);

    std::fs::remove_file(from.join("says.json")).unwrap();
    let said = client.does("envdrivers.install", json!({ "source": from }));
    let one = &said["touched"];
    assert_eq!(
        (&one["object"], &one["ready"]),
        (&json!("the_driver:Driver"), &json!(true))
    );
    assert_eq!(
        (&one["dependencies"], &one["requires_python"]),
        (&json!(["e2b>=1.5"]), &json!(">=3.11"))
    );
    let site = one["site"].as_str().unwrap();
    let under = home.at("cache/hmz/envdrivers/one");
    assert!(site.starts_with(under.to_str().unwrap()), "{site}");
    assert!(site.ends_with("/site") && Path::new(site).is_dir());
    assert_eq!(home.heard().last().unwrap(), "one driver.prepare");

    // The same requirements are there already for another package that names them.
    std::fs::remove_dir_all(site).unwrap();
    let said = client.does("envdrivers.list", json!({}));
    assert_eq!(said["env_drivers"][0]["ready"], false);
}

/// REQ-DAEMON-042, REQ-DAEMON-046: a failed install leaves what was there before, and nothing
/// beside it: one whose setup fails, or leaves a link in a driver, among them.
#[test]
fn req_daemon_042_a_failed_install_leaves_what_was_there() {
    let home = Home::new();
    let mut client = home.client();
    let from = home.at("from");
    own(&from, "env", "one", "");
    put(&from.join("version"), "1");
    client.does("envdrivers.install", json!({ "source": from }));
    let at = home.data("envdrivers/one");
    let is = || std::fs::read_to_string(at.join("version")).unwrap();
    put(&from.join("version"), "2");
    let mut fails = |why: &str| {
        let said = client.call("envdrivers.install", json!({ "source": from }));
        refused(&said, 400, why);
        assert_eq!(is(), "1");
        assert_eq!(at.parent().unwrap().read_dir().unwrap().count(), 1);
    };
    symlink("/etc/hosts", from.join("link")).unwrap();
    fails("driver contains a symbolic link: ");
    std::fs::remove_file(from.join("link")).unwrap();
    own(&from, "env", "one", "exec.setup = [\"false\"]");
    fails("holds no env driver: ");
    let setup = "format = \"1\"\ntype = \"env-driver\"\nid = \"one\"\nname = \"One\"\n\
                 [exec]\ncommand = [\"x\"]\nsetup = [\"sh\", \"-c\", \"echo no >&2; exit 1\"]\n";
    put(&from.join("hmz.toml"), setup);
    fails("one could not be set up by sh: no");
    put(
        &from.join("hmz.toml"),
        &setup.replace("echo no >&2; exit 1", "ln -s x y"),
    );
    fails("driver contains a symbolic link: ");
    package(
        &from,
        "env",
        "one",
        "0",
        &format!("requires-python = \"<3\"\n{OBJECT}"),
    );
    fails(&format!(
        "one runs on Python <3, and Humanize runs on {PYTHON}"
    ));

    let setup = setup.replace("echo no >&2; exit 1", "echo set > made");
    put(&from.join("hmz.toml"), &setup);
    client.does("envdrivers.install", json!({ "source": from }));
    assert_eq!(is(), "2");
    assert_eq!(std::fs::read_to_string(at.join("made")).unwrap(), "set\n");
}

/// REQ-DAEMON-042: a daemon that dies halfway through an install leaves the driver there was, whole.
#[test]
fn req_daemon_042_a_daemon_killed_mid_install_leaves_what_was_there() {
    let mut home = Home::new();
    let from = home.at("from");
    own(&from, "env", "one", "");
    put(&from.join("version"), "1");
    let mut client = home.client();
    client.does("envdrivers.install", json!({ "source": from }));
    let was = client.does("envdrivers.list", json!({}));
    let at = home.data("envdrivers/one");

    put(&from.join("version"), "2");
    let started = home.at("started");
    let setup = format!(
        "exec.setup = [\"sh\", \"-c\", \"echo $$ > {0}.new; mv {0}.new {0}; exec sleep 60\"]",
        started.display()
    );
    let own = "exec.command = [\"x\"]";
    package(&from, "env", "one", "1", &format!("{own}\n{setup}"));
    let asked = json!({
        "jsonrpc": "2.0", "id": 99, "method": "envdrivers.install", "params": { "source": from },
    });
    client.send_raw(&asked.to_string());
    let until = Instant::now() + Duration::from_secs(20);
    while !started.exists() {
        assert!(Instant::now() < until, "it was never set up");
        std::thread::sleep(Duration::from_millis(10));
    }
    home.daemon.as_mut().unwrap().kill();
    let left: i32 = std::fs::read_to_string(&started)
        .unwrap()
        .trim()
        .parse()
        .unwrap();
    // SAFETY: a plain system call, on what this test started.
    unsafe { libc::kill(left, libc::SIGKILL) };
    let version = || std::fs::read_to_string(at.join("version")).unwrap();
    assert_eq!(version(), "1");

    home.starts();
    let mut client = home.client();
    let said = client.does("envdrivers.list", json!({}));
    assert_eq!(
        (&said["env_drivers"], &said["skipped"]),
        (&was["env_drivers"], &json!([]))
    );
    put(
        &from.join("hmz.toml"),
        &std::fs::read_to_string(at.join("hmz.toml")).unwrap(),
    );
    client.does("envdrivers.install", json!({ "source": from }));
    assert_eq!(version(), "2");
}

/// REQ-DAEMON-042: a data directory that is itself a link somewhere is as good as any.
#[test]
fn req_daemon_042_the_data_directory_may_be_a_link() {
    let home = Home::new();
    let mut client = home.client();
    let (data, moved) = (home.at("data/hmz"), home.at("moved"));
    std::fs::create_dir_all(&data).unwrap();
    std::fs::rename(&data, &moved).unwrap();
    symlink(&moved, &data).unwrap();
    own(&home.at("from"), "env", "one", "");
    let said = client.does("envdrivers.install", json!({ "source": home.at("from") }));
    assert_eq!(ids(&said["env_drivers"]), ["one"]);
    assert!(moved.join("envdrivers/one/hmz.toml").is_file());
    let said = client.does("envdrivers.remove", json!({ "id": "one" }));
    assert_eq!(said["removed"], true);
}

/// REQ-DAEMON-042: what is no driver is passed over with why, however it is named. On Linux alone:
/// the file system of a Mac holds no name that is not text.
#[cfg(target_os = "linux")]
#[test]
fn req_daemon_042_a_name_that_is_no_text_is_listed() {
    use std::os::unix::ffi::OsStrExt;
    let home = Home::new();
    let place = home.data("envdrivers");
    std::fs::create_dir_all(&place).unwrap();
    let name = std::ffi::OsStr::from_bytes(b"caf\xe9.zip");
    std::fs::write(place.join(name), "no archive").unwrap();
    let said = home.client().does("envdrivers.list", json!({}));
    let at = said["skipped"][0]["at"].as_str().unwrap();
    assert!(at.ends_with("/caf\u{fffd}.zip"), "{at}");
}

/// REQ-ENVDRV-002, REQ-HRNDRV-002: a manifest that is not as its schema states is refused before
/// any process is started.
#[test]
fn req_envdrv_002_req_hrndrv_002_a_bad_manifest_starts_nothing() {
    let home = Home::new();
    let mut client = home.client();
    for kind in ["env", "harness"] {
        let from = home.at(kind);
        let place = home.data(&format!("{kind}drivers"));
        for (id, format, rest) in [
            ("Bad", "0", OBJECT),
            ("one", "2", OBJECT),
            ("one", "0", "[driver]"),
            ("one", "0", "driver.object = \"no object\""),
            ("one", "1", "[exec]\ncommand = []"),
            ("one", "1", "[exec]\ncommand = [\"x\"]\nmore = 1"),
            (
                "one",
                "0",
                &format!("dependencies = [\"x @ file:///x\"]\n{OBJECT}"),
            ),
        ] {
            package(&from, kind, id, format, rest);
            let method = format!("{kind}drivers.install");
            refused(
                &client.call(&method, json!({ "source": from })),
                400,
                "holds no ",
            );
            // Put there by hand, it is passed over with why.
            std::fs::create_dir_all(&place).unwrap();
            std::fs::rename(&from, place.join("by-hand")).unwrap();
            let said = client.does(&format!("{kind}drivers.list"), json!({}));
            assert_eq!(whys(&said).len(), 1, "{said}");
            std::fs::remove_dir_all(place.join("by-hand")).unwrap();
        }
    }
    assert_eq!(home.heard(), Vec::<String>::new());
}

/// REQ-DAEMON-016 (Drivers found in a workspace), INV-ENVDRV-001, INV-HRNDRV-001, INV-DAEMON-007:
/// a driver nobody installed is told by its manifest, and nothing of it is run.
#[test]
fn inv_envdrv_001_inv_hrndrv_001_inv_daemon_007_a_workspaces_drivers_never_run() {
    let home = Home::new();
    let mut client = home.client();
    let workspace = home.at("workspace");
    for kind in ["env", "harness"] {
        let sources = workspace.join(format!(".hmz/{kind}drivers"));
        let at = sources.join("it's one");
        own(&at, kind, "one", "");
        put(&at.join("the_driver.py"), "raise SystemExit");
        put(&sources.join("two/hmz.toml"), "nonsense");
        let with = |more: Value| {
            let mut said = json!({ "workspace": workspace });
            said.as_object_mut()
                .unwrap()
                .extend(more.as_object().unwrap().clone());
            said
        };
        let said = client.does(&format!("{kind}drivers.list"), with(json!({})));
        let hint = format!(
            "one runs only from an installed copy. Install or refresh it with hmz driver {kind} \
             install '{}'",
            at.to_str().unwrap().replace('\'', "'\"'\"'")
        );
        assert_eq!(said[format!("{kind}_drivers")], json!([]));
        assert_eq!(whys(&said)[1], hint);
        assert_eq!(said["skipped"][1]["at"], json!(at));
        assert_eq!(whys(&said).len(), 2);
        let got = client.call(&format!("{kind}drivers.get"), with(json!({ "id": "one" })));
        refused(&got, 404, &hint);
        let gone = client.call(
            &format!("{kind}drivers.remove"),
            with(json!({ "id": "one" })),
        );
        refused(
            &gone,
            400,
            "one has no installed copy to remove. Project sources stay in place.",
        );
        assert!(at.is_dir());
        // Of no workspace that is named, it is none.
        let said = client.does(&format!("{kind}drivers.list"), json!({}));
        assert_eq!(said["skipped"], json!([]));
    }
    assert_eq!(home.heard(), Vec::<String>::new());
}

/// REQ-DAEMON-016 (Listing harness drivers): one that cannot be used says why, and the others are
/// listed all the same, each by a process of its own.
#[test]
fn req_daemon_016_a_harness_that_will_not_load_says_why() {
    let home = Home::new();
    let mut client = home.client();
    let place = home.data("harnessdrivers");
    own(
        &place.join("good"),
        "harness",
        "good",
        "driver.aliases = [\"fine\"]",
    );
    package(&place.join("raises"), "harness", "raises", "0", OBJECT);
    let why = "the harness driver raises cannot be loaded: ValueError: no";
    let says = json!({ "driver.info": { "refuse": ["HarnessUnrecoverable", why] } });
    put(&place.join("raises/says.json"), &says.to_string());
    own(&place.join("dies"), "harness", "dies", "");
    put(
        &place.join("dies/says.json"),
        r#"{"driver.info": {"die": 3}}"#,
    );
    let absent = "[exec]\ncommand = [\"/nowhere/at-all\"]";
    package(&place.join("absent"), "harness", "absent", "1", absent);
    own(&place.join("wrong"), "harness", "wrong", "");
    let says = json!({ "driver.info": { "answer": { "profile": {} } } });
    put(&place.join("wrong/says.json"), &says.to_string());
    let signed = "y @ https://me:hun@ter@h.example/y-1-py3-none-any.whl";
    let needs = format!("dependencies = [\"x>1\", \"{signed}\"]\n{OBJECT}");
    package(&place.join("needs"), "harness", "needs", "0", &needs);

    let said = client.does("harnessdrivers.list", json!({}));
    let all = &said["harness_drivers"];
    assert_eq!(
        ids(all),
        ["absent", "dies", "good", "needs", "raises", "wrong"]
    );
    let error = |at: usize| {
        assert_eq!(all[at]["loads"], json!(at == 2));
        all[at]["error"].as_str().unwrap()
    };
    assert!(
        error(0).starts_with("The driver absent cannot be started: "),
        "{}",
        error(0)
    );
    assert_eq!(
        error(1),
        "The driver process of dies is gone: exit status: 3."
    );
    assert_eq!(error(2), "");
    let shown = "y @ https://***@h.example/y-1-py3-none-any.whl";
    let needed = format!("needs depends on x>1, {shown}, which are not installed");
    assert!(error(3).contains(&needed), "{}", error(3));
    assert_eq!(all[3]["dependencies"], json!(["x>1", signed]));
    assert_eq!(
        (&all[3]["ready"], &all[2]["ready"]),
        (&json!(false), &json!(true))
    );
    // Where they would be, which is nowhere for one that names none.
    let site = |at: usize| all[at]["site"].as_str().unwrap();
    assert!(
        site(3).starts_with('/') && site(2).is_empty(),
        "{}",
        site(3)
    );
    assert_eq!(error(4), why);
    assert!(error(5).starts_with("The driver's driver.info is not as its contract states: "));

    // A new process for the next call, of one that is there now; none for what is known.
    std::fs::remove_file(place.join("dies/says.json")).unwrap();
    let said = client.does("harnessdrivers.get", json!({ "id": "dies" }));
    assert_eq!((&said["loads"], &said["error"]), (&json!(true), &json!("")));
    client.does("harnessdrivers.get", json!({ "id": "fine" }));
    let heard = home.heard();
    let count = |what: &str| heard.iter().filter(|one| *one == what).count();
    // Once more before it is said not to load, which a process that died does not say yet.
    assert_eq!(count("dies driver.hello"), 3);
    assert_eq!(
        (count("good driver.hello"), count("good driver.info")),
        (1, 1)
    );
    // Asked again of the process there is.
    assert_eq!(count("raises driver.hello"), 1);
}

/// REQ-DAEMON-016: a package put in place of another is asked in a process of its own.
#[test]
fn req_daemon_016_an_installed_driver_is_started_anew() {
    let home = Home::new();
    let mut client = home.client();
    let from = home.at("from");
    own(&from, "harness", "one", "");
    client.does("harnessdrivers.install", json!({ "source": from }));
    let says = r#"{"driver.info": {"refuse": ["HarnessUnrecoverable", "not any more"]}}"#;
    put(&from.join("says.json"), says);
    let said = client.does("harnessdrivers.install", json!({ "source": from }));
    assert_eq!(said["touched"]["error"], "not any more");
    let gone = client.does("harnessdrivers.remove", json!({ "id": "one" }));
    assert_eq!(
        (&gone["said"], &gone["removed"]),
        (&json!("removed one"), &json!(true))
    );
    assert_eq!(gone["harness_drivers"], json!([]));
    let gone = client.does("harnessdrivers.remove", json!({ "id": "one" }));
    assert_eq!(
        (&gone["said"], &gone["removed"]),
        (&json!("one was not installed"), &json!(false))
    );
}

/// Effects, `process`: the Python is asked what it has without leaving a file of it, by its
/// arguments and by no variable of a name nobody declared.
#[test]
fn the_python_is_asked_without_a_trace() {
    let home = Home::new();
    home.client().call("envdrivers.list", json!({}));
    let asked = std::fs::read_to_string(home.at("asked")).unwrap();
    assert!(asked.lines().all(|one| one == "-BPc unset"), "{asked}");
}

/// REQ-DAEMON-018 (No usable interpreter, A driver for another Python).
#[test]
fn req_daemon_018_drivers_are_listed_whatever_python_there_is() {
    let home = Home::new();
    let place = home.data("envdrivers");
    let rest = format!("requires-python = \">=4\"\n{OBJECT}");
    package(&place.join("later"), "env", "later", "0", &rest);
    let said = home.client().does("envdrivers.list", json!({}));
    assert_eq!(said["env_drivers"], json!([]));
    assert_eq!(
        whys(&said),
        [format!(
            "later runs on Python >=4, and Humanize runs on {PYTHON}"
        )]
    );

    let mut home = Home::silent();
    let place = home.data("harnessdrivers");
    package(&place.join("one"), "harness", "one", "0", OBJECT);
    own(&place.join("two"), "harness", "two", "");
    home.starts();
    let said = home.client().does("harnessdrivers.list", json!({}));
    let all = &said["harness_drivers"];
    assert_eq!(
        (&all[0]["loads"], &all[1]["loads"]),
        (&json!(false), &json!(true))
    );
    let error = all[0]["error"].as_str().unwrap();
    assert!(
        error.contains(home.at("python").to_str().unwrap()),
        "{error}"
    );
    assert_eq!(
        (&all[0]["site"], &all[0]["ready"]),
        (&json!(""), &json!(true))
    );
}

/// REQ-DAEMON-016: of one id the nearest driver answers, and those it hides are said apart.
#[test]
fn req_daemon_016_the_nearest_driver_answers() {
    let home = Home::new();
    let mut client = home.client();
    let mine = home.data("harnessdrivers");
    let theirs = home.data("flowverses/theirs/harnessdrivers");
    let shipped = home.at("own/harnessdrivers/builtin");
    package(
        &shipped.join("one"),
        "harness",
        "one",
        "0",
        "[driver]\nobject = \"a.b:C\"\naliases = [\"un\"]",
    );
    own(&theirs.join("one"), "harness", "one", "");
    own(&mine.join("a"), "harness", "one", "");
    own(&mine.join("b"), "harness", "one", "");
    own(
        &mine.join("c"),
        "harness",
        "other",
        "driver.aliases = [\"two\"]",
    );
    own(&theirs.join("two"), "harness", "two", "");
    let said = client.does("harnessdrivers.list", json!({}));
    let origins = |all: &Value| -> Vec<(String, String)> {
        let all = all.as_array().unwrap().iter();
        let text = |one: &Value| one.as_str().unwrap().to_owned();
        all.map(|one| (text(&one["id"]), text(&one["origin"])))
            .collect()
    };
    let of = |id: &str, origin: &str| (id.to_owned(), origin.to_owned());
    assert_eq!(
        origins(&said["harness_drivers"]),
        [of("one", "user"), of("other", "user")]
    );
    assert_eq!(
        origins(&said["shadowed"]),
        [of("one", "flowverse"), of("one", "builtin")]
    );
    let first = format!(
        "{} is a harness called one already",
        mine.join("a").display()
    );
    assert_eq!(
        whys(&said),
        [first.as_str(), "a name of two is other's already"]
    );
    let said = client.does("harnessdrivers.get", json!({ "id": "one" }));
    assert_eq!(said["shadowed"][0]["verse"], "theirs");
    let kept = client.call("harnessdrivers.remove", json!({ "id": "one" }));
    let why = format!(
        "one is put in {} by hand, not installed: it cannot be removed here",
        mine.join("a").display()
    );
    refused(&kept, 400, &why);
    // What a flowverse brings goes with it alone.
    own(&theirs.join("three"), "harness", "three", "");
    let kept = client.does("harnessdrivers.remove", json!({ "id": "three" }));
    assert_eq!(kept["removed"], false);
    assert!(theirs.join("three/hmz.toml").is_file());

    package(
        &home.at("own/envdrivers/builtin/x"),
        "env",
        "x",
        "0",
        OBJECT,
    );
    let kept = client.call("envdrivers.remove", json!({ "id": "x" }));
    refused(
        &kept,
        400,
        "x is built into Humanize, not installed: it cannot be removed here",
    );
    // Reached through a link, what is there may be anybody's.
    own(&home.at("elsewhere"), "env", "linked", "");
    std::fs::create_dir_all(home.data("envdrivers")).unwrap();
    symlink(home.at("elsewhere"), home.data("envdrivers/linked")).unwrap();
    let holding = home.data("envdrivers/holding");
    own(&holding, "env", "holding", "");
    symlink(home.at("elsewhere"), holding.join("link")).unwrap();
    let said = client.does("envdrivers.list", json!({}));
    assert_eq!(ids(&said["env_drivers"]), ["x"]);
    let whys = whys(&said);
    let holds = format!(
        "driver contains a symbolic link: {}",
        holding.join("link").display()
    );
    let why = format!(
        "{} is reached through a symbolic link",
        home.data("envdrivers/linked").display()
    );
    assert_eq!(whys, [holds, why]);
}

fn git(at: &Path, all: &[&str]) {
    let done = Command::new("git")
        .args([
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@t.test",
            "-c",
            "commit.gpgsign=false",
        ])
        .args(all)
        .current_dir(at)
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_SYSTEM", "/dev/null")
        .output()
        .unwrap();
    assert!(
        done.status.success(),
        "{all:?}: {}",
        String::from_utf8_lossy(&done.stderr)
    );
}

/// REQ-DAEMON-042: a driver whose package a flowverse holds itself is installed out of it, at the
/// one version it has there, and no flow is listed by its id.
#[test]
fn req_daemon_042_a_driver_a_flowverse_holds_is_taken_from_it() {
    let home = Home::new();
    let mut client = home.client();
    let verse = home.at("verse");
    put(
        &verse.join("hmz.toml"),
        "format = \"0\"\ntype = \"flowverse\"\nname = \"Theirs\"\nflows = \"flows\"\n",
    );
    own(&verse.join("flows/envdrivers/one"), "env", "one", "");
    put(&verse.join("flows/envdrivers/one/kept"), "theirs");
    client.does("flowverses.add", json!({ "url": verse, "name": "theirs" }));
    let said = client.does("envdrivers.install", json!({ "source": "@theirs/one" }));
    assert_eq!(said["said"], "installed @theirs/one current");
    let at = home.data("flowverses/theirs/envdrivers/one");
    let one = &said["touched"];
    assert_eq!(
        (&one["origin"], &one["verse"], &one["at"]),
        (&json!("flowverse"), &json!("theirs"), &json!(at))
    );
    let kept = &one["installed"];
    assert_eq!(
        (&kept["version"], &kept["path"]),
        (&json!("current"), &json!("flows/envdrivers/one"))
    );
    assert_eq!(std::fs::read_to_string(at.join("kept")).unwrap(), "theirs");
    let said = client.does("flowverses.get", json!({ "name": "theirs" }));
    assert_eq!(said["flows"], json!([]));
    refused(
        &client.call("flowverses.install", json!({ "flow": "@theirs/one" })),
        400,
        "lists no flow called one",
    );
}

/// REQ-DAEMON-042: a driver is installed out of a repository, an archive, a ref to one, and a
/// flowverse, and each copy says where it came from.
#[test]
fn req_daemon_042_a_driver_comes_from_wherever_it_is_said_to_be() {
    let home = Home::new();
    let mut client = home.client();
    let repository = home.at("repository");
    own(&repository.join("drivers/one"), "env", "one", "");
    git(&repository, &["init", "--quiet", "--initial-branch=main"]);
    git(&repository, &["add", "--all"]);
    git(&repository, &["commit", "--quiet", "-m", "x"]);
    git(&repository, &["tag", "one-v1.0.0"]);
    let mut installs = |source: &str, version: &str| {
        let given = json!({ "source": source, "version": version });
        client.call("envdrivers.install", given)
    };
    let url = format!("git+file://{}@main#drivers/one", repository.display());
    let said = installs(&url, "");
    let kept = &said["result"]["touched"]["installed"];
    assert_eq!(
        (&kept["url"], kept["commit"].as_str().unwrap().len()),
        (&json!(url), 40)
    );

    // What a run of it left there is no part of it.
    put(&repository.join("drivers/one/__pycache__/x.pyc"), "");
    let archive = home.at("one.tar.gz");
    let packed = Command::new("tar")
        .args([
            "-czf",
            archive.to_str().unwrap(),
            "-C",
            repository.join("drivers").to_str().unwrap(),
            "one",
        ])
        .status();
    assert!(packed.unwrap().success());
    let said = installs(archive.to_str().unwrap(), "");
    assert_eq!(
        said["result"]["touched"]["installed"]["url"],
        json!(archive)
    );
    let copy = home.data("envdrivers/one");
    assert!(copy.join("hmz.toml").is_file() && !copy.join("__pycache__").exists());

    let pointing = home.at("pointing");
    let to =
        format!("format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"env-driver\"\nurl = \"{url}\"\n");
    put(&pointing.join("hmz.toml"), &to);
    let said = installs(pointing.to_str().unwrap(), "");
    assert_eq!(
        said["result"]["touched"]["installed"]["url"],
        json!(pointing)
    );

    // Out of a flowverse, at a version it lists, beside what was installed of it.
    let verse = home.at("verse");
    put(
        &verse.join("hmz.toml"),
        "format = \"0\"\ntype = \"flowverse\"\nname = \"Theirs\"\nflows = \".\"\n",
    );
    let url = format!("git+file://{}#drivers/one", repository.display());
    let to =
        format!("format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"env-driver\"\nurl = \"{url}\"\n");
    put(&verse.join("one/hmz.toml"), &to);
    let named = json!({ "url": verse, "name": "theirs" });
    home.client().does("flowverses.add", named);
    let said = installs("@theirs/one", "one-v1.0.0");
    assert_eq!(said["result"]["said"], "installed @theirs/one one-v1.0.0");
    let one = &said["result"]["touched"];
    assert_eq!(
        (&one["origin"], &one["verse"], &one["at"]),
        (
            &json!("flowverse"),
            &json!("theirs"),
            &json!(home.data("flowverses/theirs/envdrivers/one"))
        )
    );
    assert_eq!(
        (&one["installed"]["version"], &one["installed"]["path"]),
        (&json!("one-v1.0.0"), &json!("drivers/one"))
    );

    for (source, version, why) in [
        ("@theirs/one", "v9", "theirs lists no version v9 of one"),
        ("@theirs/none", "", "theirs lists no env driver called none"),
        ("@none/one", "", "no flowverse called 'none'"),
        ("@theirs", "", "'@theirs' is not @<flowverse>/<driver>"),
        (
            verse.to_str().unwrap(),
            "",
            "holds no env driver: its hmz.toml is a flowverse",
        ),
        (
            verse.to_str().unwrap(),
            "v1",
            "a version is named only for a driver a flowverse lists",
        ),
        ("ftp://x.test/one", "", "is not git+<url>"),
        ("/nowhere", "", "is neither a directory nor an archive"),
    ] {
        refused(&installs(source, version), 400, why);
    }
    let said = client.call("harnessdrivers.install", json!({ "source": "@theirs/one" }));
    refused(
        &said,
        400,
        "@theirs/one: flowverses do not list harnesses; install one by its path or URL",
    );

    // The user's copy goes first, though it runs here no more, then the flowverse's.
    let later = format!("requires-python = \"<3\"\n{OBJECT}");
    package(&copy, "env", "one", "0", &later);
    let listed = client.does("envdrivers.list", json!({}));
    assert_eq!(
        whys(&listed),
        [format!(
            "one runs on Python <3, and Humanize runs on {PYTHON}"
        )]
    );
    assert_eq!(listed["env_drivers"][0]["verse"], "theirs");
    for (id, removed) in [
        ("one", true),
        ("@theirs/one", true),
        ("one", false),
        ("@theirs/one", false),
    ] {
        let said = client.does("envdrivers.remove", json!({ "id": id }));
        assert_eq!(said["removed"], removed, "{id}");
    }
}

/// REQ-DAEMON-042: a driver of either kind is installed at the branch its source names, whatever else
/// has a name that ends so, and refused where the repository has no ref of that name.
#[test]
fn req_daemon_042_a_driver_is_installed_at_the_ref_its_source_names() {
    let home = Home::new();
    let mut client = home.client();
    for kind in ["env", "harness"] {
        let repository = home.at(kind);
        own(&repository, kind, "one", "");
        put(&repository.join("version"), "main");
        git(&repository, &["init", "--quiet", "--initial-branch=main"]);
        git(&repository, &["add", "--all"]);
        git(&repository, &["commit", "--quiet", "-m", "x"]);
        git(&repository, &["tag", "x"]);
        git(&repository, &["checkout", "--quiet", "-b", "tags/x"]);
        put(&repository.join("version"), "branch");
        git(&repository, &["commit", "--quiet", "--all", "-m", "y"]);
        git(&repository, &["checkout", "--quiet", "main"]);
        let mut installs = |of: &str| {
            let source = format!("git+file://{}@{of}", repository.display());
            let method = format!("{kind}drivers.install");
            client.call(&method, json!({ "source": source }))
        };
        let copy = home.data(&format!("{kind}drivers/one"));
        for of in ["origin/main", "origin/tags/x", "main~0", "@"] {
            let why = format!("@{of} could not be fetched: there is no such ref");
            refused(&installs(of), 400, &why);
            assert!(!copy.exists(), "{of}");
        }
        for (of, version) in [("tags/x", "branch"), ("refs/tags/x", "main")] {
            let said = installs(of);
            assert!(said.get("result").is_some(), "{said}");
            let is = std::fs::read_to_string(copy.join("version")).unwrap();
            assert_eq!(is, version, "{of}");
        }
    }
}

/// REQ-DAEMON-047: a driver of a repository nothing protects on its way here is refused by the
/// scheme that names it, with nothing asked of its host and nothing installed.
#[test]
fn req_daemon_047_a_driver_over_a_connection_nothing_protects_is_refused() {
    let home = Home::new();
    let host = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    host.set_nonblocking(true).unwrap();
    let at = host.local_addr().unwrap();
    let mut client = home.client();
    for scheme in ["http", "git"] {
        let source = format!("git+{scheme}://me:key@{at}/driver");
        for method in ["envdrivers.install", "harnessdrivers.install"] {
            let said = client.call(method, json!({ "source": source }));
            let why = format!(
                "'git+{scheme}://***@{at}/driver': git+{scheme} is refused, as nothing protects \
                 it on the way: git+https, git+ssh or git+file"
            );
            refused(&said, 400, &why);
        }
        let said = client.call("flowverses.add", json!({ "url": source, "name": "x" }));
        refused(&said, 400, &format!("git+{scheme} is refused"));
    }
    let nobody = host.accept().unwrap_err().kind();
    assert_eq!(nobody, std::io::ErrorKind::WouldBlock);
    let said = client.does("envdrivers.list", json!({}));
    assert_eq!(ids(&said["env_drivers"]), [""; 0]);
}

/// REQ-DAEMON-047 (Over ssh with a key an agent holds): git reaches a host as the user does, with
/// the agent, the proxies and the certificates of the user's own, and is told nothing else.
#[test]
fn req_daemon_047_a_driver_is_installed_over_ssh_by_a_key_an_agent_holds() {
    const TOLD: [&str; 7] = [
        "SSH_AUTH_SOCK",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    ];
    let mut home = Home::silent();
    let repository = home.at("repository");
    own(&repository, "env", "one", "");
    git(&repository, &["init", "--quiet", "--initial-branch=main"]);
    git(&repository, &["add", "--all"]);
    git(&repository, &["commit", "--quiet", "-m", "x"]);
    // The host is this one, which lets in whoever has the agent.
    let says = format!(
        "env > '{}'\n[ \"$SSH_AUTH_SOCK\" = /of/SSH_AUTH_SOCK ] || exit 255\n\
         for asked; do :; done\nexec sh -c \"$asked\"\n",
        home.at("told").display()
    );
    script(&home.at("ssh"), &says);
    let mut command = home.env.cmd();
    command
        .env_remove("GIT_SSH")
        .env("GIT_SSH_COMMAND", home.at("ssh"))
        .env("OF_THE_USERS_OWN", "x");
    for name in TOLD {
        command.env(name, format!("/of/{name}"));
    }
    let child = command.arg("run").stdout(Stdio::null()).spawn().unwrap();
    let daemon = home.daemon.insert(DaemonGuard(child));
    daemon.comes_up(&home.env.sock());
    let url = format!("git+ssh://host.example{}", repository.display());
    let mut client = home.client();
    let said = client.does("envdrivers.install", json!({ "source": url }));
    assert_eq!(said["touched"]["installed"]["url"], json!(url));
    let told = std::fs::read_to_string(home.at("told")).unwrap();
    for name in TOLD {
        let said = format!("{name}=/of/{name}");
        assert!(told.lines().any(|one| one == said), "{name}: {told}");
    }
    assert!(!told.contains("OF_THE_USERS_OWN"), "{told}");
}

/// Where each harness that can be used finds its user's skills, and each CLI somebody added.
#[test]
fn harnesses_say_where_their_users_skills_are() {
    let mut home = Home::new();
    home.daemon.take();
    let place = home.data("harnessdrivers");
    own(&place.join("late"), "harness", "late", "");
    own(
        &place.join("early"),
        "harness",
        "early",
        "driver.aliases = [\"soon\"]\ndriver.order = 1",
    );
    own(&place.join("dies"), "harness", "dies", "");
    put(
        &place.join("dies/says.json"),
        r#"{"driver.info": {"die": 1}}"#,
    );
    let settled =
        "[clis]\nmine = [\"mine\", \"--acp\"]\nsoon = [\"x\"]\ndies = [\"x\"]\nbad = \"x\"\n";
    put(&home.env.settings_toml(), settled);
    put(&home.at(".local/bin/late"), "");
    let runs = std::fs::Permissions::from_mode(0o755);
    std::fs::set_permissions(home.at(".local/bin/late"), runs).unwrap();
    home.starts();
    let said = home.client().does("harnesses.skills", json!({}));
    let root = home.env.tmp.path();
    let folders = |id: &str| {
        json!([
            root.join(format!(".{id}/skills")),
            home.env.config.join(id).join("skills"),
            root.join(".agents/skills"),
        ])
    };
    assert_eq!(
        said["harnesses"],
        json!([
            { "harness": "early", "aliases": ["early", "soon"], "installed": false, "folders": folders("early") },
            { "harness": "late", "aliases": ["late"], "installed": true, "folders": folders("late") },
            { "harness": "mine", "aliases": ["mine"], "installed": false, "folders": [] },
        ])
    );
}

/// REQ-DAEMON-016, REQ-DAEMON-042: nothing is installed or removed while anything is going.
#[test]
fn drivers_change_once_nothing_is_going() {
    let mut home = Home::new();
    let mut client = home.client();
    client.does(
        "harnessdrivers.install",
        json!({ "source": double("harness") }),
    );
    let given =
        json!({ "workspace": home.at("workspace"), "agent": "double/m:high", "task": "wait" });
    client.does("chat.start", given);
    let until = Instant::now() + Duration::from_secs(20);
    loop {
        let said = client.call("harnessdrivers.remove", json!({ "id": "none" }));
        if said.get("error").is_some() {
            refused(
                &said,
                409,
                "An epic is running: harness drivers change once none is.",
            );
            break;
        }
        assert!(Instant::now() < until, "the chat never went");
        std::thread::sleep(Duration::from_millis(20));
    }
    for (method, given, why) in [
        (
            "harnessdrivers.install",
            json!({ "source": "/x" }),
            "harness drivers change",
        ),
        (
            "envdrivers.install",
            json!({ "source": "/x" }),
            "env drivers change",
        ),
        (
            "envdrivers.remove",
            json!({ "id": "x" }),
            "env drivers change",
        ),
    ] {
        refused(&client.call(method, given), 409, why);
    }
    // A chat runs no flow.
    let said = client.does("flowverses.uninstall", json!({ "flow": "none" }));
    assert_eq!(said["said"], "none was not installed");
    let hosts = home.env.runtime().join("hmz/hosts");
    for one in std::fs::read_dir(hosts).unwrap().flatten() {
        let said = std::fs::read(one.path()).unwrap_or_default();
        let said: Value = serde_json::from_slice(&said).unwrap_or_default();
        if let Some(pid) = said["pid"].as_i64().filter(|pid| *pid > 1) {
            let pid = nix::unistd::Pid::from_raw(pid as i32);
            let _ = nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL);
        }
    }
    home.daemon.take();
}

/// REQ-DAEMON-016: a harness whose nearest package will not load is what the next package of its id
/// says it is, whatever the settings add under that name; one that only waits for its dependencies
/// is not given up for another.
#[test]
fn req_daemon_016_the_next_package_answers_where_the_nearest_will_not_load() {
    let mut home = Home::new();
    home.daemon.take();
    let mine = home.data("harnessdrivers");
    let theirs = home.data("flowverses/theirs/harnessdrivers");
    let last = home.data("flowverses/zeta/harnessdrivers");
    let dies = r#"{"driver.info": {"die": 1}}"#;
    own(
        &mine.join("one"),
        "harness",
        "one",
        "driver.aliases = [\"gone\"]",
    );
    put(&mine.join("one/says.json"), dies);
    own(&theirs.join("one"), "harness", "one", "");
    put(&theirs.join("one/says.json"), dies);
    own(
        &last.join("one"),
        "harness",
        "one",
        "driver.aliases = [\"uno\"]",
    );
    let wants = format!("dependencies = [\"six\"]\n{OBJECT}");
    package(&mine.join("two"), "harness", "two", "0", &wants);
    own(&theirs.join("two"), "harness", "two", "");
    put(
        &home.env.settings_toml(),
        "[clis]\none = [\"x\"]\ngone = [\"x\"]\ntwo = [\"x\"]\n",
    );
    home.starts();
    let mut client = home.client();
    let said = client.does("harnesses.skills", json!({}));
    let said: Vec<(&str, &Value)> = said["harnesses"]
        .as_array()
        .unwrap()
        .iter()
        .map(|one| (one["harness"].as_str().unwrap(), &one["aliases"]))
        .collect();
    assert_eq!(
        said,
        [("one", &json!(["one", "uno"])), ("gone", &json!(["gone"]))]
    );
    // Listed, each still says of itself whether it loads.
    let said = client.does("harnessdrivers.get", json!({ "id": "one" }));
    let loads = |one: &Value| one["loads"].as_bool().unwrap();
    assert_eq!(
        (
            loads(&said),
            loads(&said["shadowed"][0]),
            loads(&said["shadowed"][1])
        ),
        (false, false, true)
    );
}

/// REQ-DAEMON-022: what installs the dependencies of an install given up is told so, and let take
/// away what it had so far.
#[test]
fn req_daemon_022_a_prepare_given_up_leaves_nothing() {
    let home = Home::new();
    let (from, half) = (home.at("from"), home.at("half"));
    let wants = format!("dependencies = [\"six\"]\n{OBJECT}");
    package(&from, "env", "one", "0", &wants);
    let says = json!({ "driver.prepare": { "half": half } });
    put(&from.join("says.json"), &says.to_string());
    let mut client = home.client();
    let asked = json!({
        "jsonrpc": "2.0", "id": 99, "method": "envdrivers.install", "params": { "source": from },
    });
    client.send_raw(&asked.to_string());
    let until = Instant::now() + Duration::from_secs(20);
    while !half.exists() {
        assert!(Instant::now() < until, "nothing was prepared");
        std::thread::sleep(Duration::from_millis(10));
    }
    let cancel = json!({ "jsonrpc": "2.0", "method": "session.cancel", "params": { "id": 99 } });
    client.send_raw(&cancel.to_string());
    let said = client.read_json();
    assert_eq!(
        (&said["id"], &said["error"]["code"]),
        (&json!(99), &json!(-32800)),
        "{said}"
    );
    assert!(!half.exists(), "it was cut short");
    assert_eq!(home.data("envdrivers").read_dir().unwrap().count(), 0);
}

/// The id of the driver below: `paths.list` asks an env driver of this name alone.
fn slow(kind: &str) -> &'static str {
    if kind == "env" { "ssh" } else { "slow" }
}

/// A driver of the user's whose process, once its input ended, goes on for `lasting` and then
/// leaves the file `ended`; `says` is what it does when it is asked something.
fn lingers(home: &Home, kind: &str, says: &Value, lasting: &str) -> PathBuf {
    put(
        &home.env.settings_toml(),
        "prices = \"\"\nreleases = \"\"\n[machines.ssh.box]\n",
    );
    let at = home.data(&format!("{kind}drivers/{}", slow(kind)));
    let program = double("driver").join("driver.py");
    let script = format!(
        "trap '' TERM; echo $$ > {0}/pid; python3 {1}; {lasting}; touch {0}/ended",
        at.display(),
        program.display()
    );
    let command = json!(["sh", "-c", script]);
    let rest = format!("[exec]\ncommand = {command}");
    package(&at, kind, slow(kind), "1", &rest);
    put(&at.join("says.json"), &says.to_string());
    at
}

/// Has something asked of that driver, and waits until it is where `there` says.
fn asks(home: &Home, client: &mut RpcClient, kind: &str, there: &Path) {
    let (method, params) = match kind {
        "env" => ("paths.list", json!({ "env": "ssh@box", "at": "/x" })),
        _ => ("harnessdrivers.get", json!({ "id": "slow" })),
    };
    let asked = json!({ "jsonrpc": "2.0", "id": 77, "method": method, "params": params });
    client.send_raw(&asked.to_string());
    let until = Instant::now() + Duration::from_secs(20);
    while !there.exists() {
        assert!(
            Instant::now() < until,
            "it was never asked: {:?}",
            home.heard()
        );
        std::thread::sleep(Duration::from_millis(10));
    }
}

/// Has the daemon stop, and says how long that took.
fn stops(home: &mut Home) -> Duration {
    let daemon = home.daemon.as_mut().unwrap();
    let since = Instant::now();
    // SAFETY: a plain system call, on the daemon this test started.
    unsafe { libc::kill(daemon.0.id() as i32, libc::SIGTERM) };
    assert_eq!(daemon.ends().code(), Some(0));
    since.elapsed()
}

/// REQ-DAEMON-016 (Listing harness drivers): the process of a driver that was only asked what it is
/// ends soon after, though the client that asked is still there, and what it said is answered on.
#[test]
fn req_daemon_016_a_driver_only_asked_what_it_is_is_soon_let_go() {
    let home = Home::new();
    let at = lingers(&home, "harness", &json!({}), "true");
    let mut client = home.client();
    let said = client.does("harnessdrivers.list", json!({}));
    assert_eq!(said["harness_drivers"][0]["loads"], true, "{said}");
    let until = Instant::now() + Duration::from_secs(20);
    while !at.join("ended").exists() {
        assert!(Instant::now() < until, "its process is kept");
        std::thread::sleep(Duration::from_millis(20));
    }
    assert_eq!(client.does("harnessdrivers.list", json!({})), said);
    let heard = home.heard();
    let hellos = heard.iter().filter(|one| *one == "slow driver.hello");
    assert_eq!(hellos.count(), 1, "{heard:?}");
}

/// REQ-DAEMON-016: a driver the daemon asked something is waited for as the daemon stops, whether
/// or not it was answering still.
#[test]
fn req_daemon_016_a_driver_is_waited_for_as_the_daemon_stops() {
    let mut left = Vec::new();
    for (kind, method) in [("harness", "driver.info"), ("env", "env.open")] {
        let mut home = Home::new();
        let half = home.at("half");
        let at = lingers(
            &home,
            kind,
            &json!({ method: { "half": half, "yields": true } }),
            "sleep 1",
        );
        asks(&home, &mut home.client(), kind, &half);
        stops(&mut home);
        if !at.join("ended").exists() {
            left.push(kind);
        }
    }
    let mut home = Home::new();
    let at = lingers(&home, "harness", &json!({}), "sleep 1");
    home.client()
        .does("harnessdrivers.get", json!({ "id": "slow" }));
    stops(&mut home);
    if !at.join("ended").exists() {
        left.push("one nobody asks anything");
    }
    assert_eq!(left, [""; 0], "not waited for");
}

/// REQ-ENVDRV-020: one that takes longer does not keep the daemon there for ever, and an env
/// driver goes on taking down what it opened.
#[test]
fn req_envdrv_020_a_driver_that_takes_longer_keeps_no_daemon() {
    for (kind, method) in [("harness", "driver.info"), ("env", "env.open")] {
        let mut home = Home::new();
        let half = home.at("half");
        let at = lingers(
            &home,
            kind,
            &json!({ method: { "half": half, "yields": true } }),
            "sleep 12",
        );
        asks(&home, &mut home.client(), kind, &half);
        let took = stops(&mut home);
        assert!(took < Duration::from_secs(10), "{kind}: {took:?}");
        let pid = std::fs::read_to_string(at.join("pid")).unwrap();
        let pid: i32 = pid.trim().parse().unwrap();
        if kind == "env" {
            let until = Instant::now() + Duration::from_secs(30);
            while !at.join("ended").exists() {
                assert!(Instant::now() < until, "it was ended");
                std::thread::sleep(Duration::from_millis(20));
            }
        }
        // SAFETY: a plain system call, on the group of what this test had started.
        unsafe { libc::killpg(pid, libc::SIGKILL) };
    }
}
