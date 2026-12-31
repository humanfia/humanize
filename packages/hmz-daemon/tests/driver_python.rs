//! Black-box tests of the Python environment that drivers of format 0 are hosted in: what it is made
//! on and with, what is asked of whom for that, and that it is made once.

mod common;

use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

use serde_json::{Value, json};

use common::pythons::{answer, checked_out, script};
use common::{IsolatedEnv, RpcClient, double};

/// A home with one driver of format 0, and a `PATH` that has nothing but the programs of a test.
struct Home {
    env: IsolatedEnv,
}

impl Home {
    fn new() -> Self {
        let home = Self {
            env: IsolatedEnv::new(),
        };
        let one = home.env.data.join("hmz/harnessdrivers/one");
        std::fs::create_dir_all(&one).unwrap();
        let manifest = "format = \"0\"\ntype = \"harness-driver\"\nid = \"one\"\nname = \"One\"\n\
                        [driver]\nobject = \"the_driver:Driver\"\n";
        std::fs::write(one.join("hmz.toml"), manifest).unwrap();
        std::fs::create_dir(home.at("bin")).unwrap();
        home
    }

    fn at(&self, name: &str) -> PathBuf {
        self.env.tmp.path().canonicalize().unwrap().join(name)
    }

    /// Puts a Python there that says it is of a version, and makes virtual environments. Its own
    /// packages are none of Humanize's.
    fn python(&self, at: &str, version: &str) -> PathBuf {
        let said = answer(&json!({ "version": version, "met": false }));
        let does = format!(
            "case \"$1 $2\" in\n\
             \"-m venv\") {}\nmakes \"$3\" ;;\n\
             *) echo '{said}' ;;\nesac",
            self.makes(at),
        );
        let at = self.at(at);
        script(&at, &does);
        at
    }

    /// Puts an `uv` on `PATH`, which fetches a Python where it is asked for one.
    fn uv(&self) {
        let does = format!(
            "{}\nfor last; do :; done\nif [ \"$1\" = venv ]; then makes \"$last\"; fi",
            self.makes("uv")
        );
        script(&self.at("bin/uv"), &does);
    }

    /// What a program does that makes environments: keeps what it was told, and makes one whose
    /// Python hosts a driver as the double does.
    fn makes(&self, name: &str) -> String {
        let (log, inner) = (self.at("log"), self.at("inner"));
        let asks = r#"import json, os, sys
bin = os.path.dirname(sys.argv[2])
site = os.path.join(bin, "../lib/python3.13/site-packages")
path = [os.path.realpath(site)]
if os.path.exists(os.path.join(site, "hmz.pth")):
    path += open(os.path.join(site, "hmz.pth")).read().splitlines()
print(json.dumps(json.loads(sys.argv[1]) | {"path": path}))"#;
        std::fs::write(self.at("asks.py"), asks).unwrap();
        let path = std::env::var("PATH").unwrap();
        script(
            &inner,
            &format!(
                "export PATH='{path}'\ncase \"$1\" in\n\
                 -m) echo \"inner $*\" >> '{}' ;;\n\
                 -Pm) exec python3 '{}' ;;\n\
                 *) exec python3 '{}' '{}' \"$0\" ;;\nesac",
                log.display(),
                double("driver").join("driver.py").display(),
                self.at("asks.py").display(),
                answer(&json!({})),
            ),
        );
        format!(
            "export PATH='{path}'\n[ \"$1\" = -BPc ] || echo \"{name} $*\" >> '{}'\n\
             makes() {{\nmkdir -p \"$1/bin\" \"$1/lib/python3.13/site-packages\"\n\
             cp -p '{}' \"$1/bin/python\"\n\
             echo 'home = /x' > \"$1/pyvenv.cfg\"\n}}",
            log.display(),
            inner.display(),
        )
    }

    fn command(&self) -> Command {
        let (mut command, _) = checked_out(&self.at("checkout"), &self.env.cmd());
        command
            .env("PATH", self.at("bin"))
            .env_remove("HMZ_PYTHON")
            .env_remove("HMZ_PYTHON_FOUND");
        command
    }

    /// What the driver says of itself to a daemon started so.
    fn drives(&self, command: Command) -> Value {
        let _daemon = self.env.spawns(command);
        let mut client = RpcClient::connect(&self.env.sock());
        client.hello();
        client.does("harnessdrivers.get", json!({ "id": "one" }))
    }

    /// What was asked of each program.
    fn log(&self) -> Vec<String> {
        let said = std::fs::read_to_string(self.at("log")).unwrap_or_default();
        said.lines().map(str::to_owned).collect()
    }

    /// The environments there are, and what else is beside them.
    fn kept(&self) -> Vec<PathBuf> {
        let all = std::fs::read_dir(self.env.data.join("hmz/python"));
        let all = all.into_iter().flatten().flatten();
        all.map(|one| one.path()).collect()
    }

    /// Runs `fetch`, in a daemon's stead.
    fn fetches(&self, mut command: Command) -> Output {
        command.arg("fetch").output().unwrap()
    }
}

/// The part of what was asked that names the packages, and is the same whoever installs them.
const LOCKED: &str = "--require-hashes --only-binary :all: -r";

/// REQ-DAEMON-018 (A machine with uv alone, Made already), REQ-DAEMON-106: `uv` answers the Python,
/// and installs what the lock file has with nothing but what it has the hash of. It is made once.
#[test]
fn req_daemon_018_a_machine_with_uv_alone() {
    let home = Home::new();
    home.uv();
    let said = home.drives(home.command());
    assert_eq!((&said["loads"], &said["error"]), (&json!(true), &json!("")));
    let log = home.log();
    assert_eq!(log.len(), 2, "{log:?}");
    assert!(
        log[0].starts_with("uv venv ") && log[0].contains("--python 3.13 "),
        "{log:?}"
    );
    let lock = home.at("checkout/packages/hmz-drivers/_kit/requirements.lock");
    assert!(log[1].starts_with("uv pip install "), "{log:?}");
    assert!(
        log[1].contains(&format!("{LOCKED} {}", lock.display())),
        "{log:?}"
    );
    let kept = home.kept();
    assert_eq!(kept.len(), 1, "{kept:?}");
    assert!(kept[0].join("bin/python").is_file(), "{kept:?}");

    assert_eq!(home.drives(home.command())["loads"], true);
    assert_eq!(home.log(), log);

    // Of another lock file it is another.
    let command = home.command();
    std::fs::write(&lock, "# more\n").unwrap();
    assert_eq!(home.drives(command)["loads"], true);
    assert_eq!((home.log().len(), home.kept().len()), (4, 2));
}

/// REQ-DAEMON-018 (Made already): one that is made is what drivers are hosted on, whatever a daemon
/// started since finds on its `PATH` to make another with: none, or a Python that is too old.
#[test]
fn req_daemon_018_one_made_already_needs_no_other_python() {
    let home = Home::new();
    home.uv();
    assert_eq!(home.drives(home.command())["loads"], true);
    let kept = home.kept();
    std::fs::remove_file(home.at("bin/uv")).unwrap();
    let said = home.drives(home.command());
    assert_eq!((&said["loads"], &said["error"]), (&json!(true), &json!("")));
    home.python("bin/python3", "3.9.2");
    assert_eq!(home.drives(home.command())["loads"], true);
    assert_eq!(home.kept(), kept);
}

/// REQ-DAEMON-018: an environment that has not all its lock file names is none, though whoever was to
/// install it says that it did.
#[test]
fn req_daemon_018_one_that_lacks_a_package_is_none() {
    let home = Home::new();
    home.uv();
    let command = home.command();
    let asks = std::fs::read_to_string(home.at("asks.py")).unwrap();
    let lacks = asks.replace("{\"path\": path}", "{\"path\": path, \"met\": False}");
    assert_ne!(asks, lacks);
    std::fs::write(home.at("asks.py"), lacks).unwrap();
    let said = home.drives(command);
    let why = said["error"].as_str().unwrap();
    assert!(why.contains("is not all that its lock file names"), "{why}");
    assert!(home.kept().is_empty());
}

/// REQ-DAEMON-088 (A format 1 driver): a program is driven without waiting for any Python, though it
/// hides a driver of Humanize's own that needs one; and so is what only looks for drivers.
#[test]
fn req_daemon_088_a_program_waits_for_no_python() {
    let home = Home::new();
    std::fs::remove_dir_all(home.env.data.join("hmz/harnessdrivers/one")).unwrap();
    let own = home.at("checkout/packages/hmz-drivers/mine");
    let theirs = home.env.data.join("hmz/harnessdrivers/mine");
    let program = double("driver").join("driver.py");
    let exec = format!(
        "[exec]\ncommand = [\"{}\", \"{}\"]\n",
        on_this_path("python3").display(),
        program.display()
    );
    let command = home.command();
    for (at, format, exec) in [(&own, "0", ""), (&theirs, "1", &*exec)] {
        std::fs::create_dir_all(at).unwrap();
        let manifest = format!(
            "format = \"{format}\"\ntype = \"harness-driver\"\nid = \"mine\"\n\
             name = \"Mine\"\nrequires-python = \">=3.13\"\n{exec}[driver]\n"
        );
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
    }
    // It is never done, for as long as this test is there.
    let gate = home.at("gate");
    std::fs::write(&gate, "").unwrap();
    let hangs = format!(
        "export PATH='{}'\nwhile [ -e '{}' ]; do sleep 0.1; done",
        std::env::var("PATH").unwrap(),
        gate.display()
    );
    script(&home.at("bin/uv"), &hangs);
    let _daemon = home.env.spawns(command);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let began = std::time::Instant::now();
    let said = client.does("accounts.list", json!({}));
    assert!(said.is_object(), "{said}");
    assert!(began.elapsed() < std::time::Duration::from_secs(60));
}

/// REQ-DAEMON-018 (A machine without uv), REQ-DAEMON-106: the first `python3` on `PATH` makes it
/// itself, and its `pip` installs the same, from archives alone and by their hashes.
#[test]
fn req_daemon_018_a_machine_without_uv() {
    let home = Home::new();
    home.python("bin/python3", "3.14.1");
    assert_eq!(home.drives(home.command())["loads"], true);
    let log = home.log();
    let made: Vec<_> = log.iter().filter(|one| one.contains("-m ")).collect();
    assert_eq!(made.len(), 2, "{log:?}");
    assert!(made[0].starts_with("bin/python3 -m venv "), "{log:?}");
    assert!(made[1].starts_with("inner -m pip install "), "{log:?}");
    assert!(
        made[1].contains("--no-cache-dir") && made[1].contains(LOCKED),
        "{log:?}"
    );
}

/// REQ-DAEMON-018 (Named by the user): it is made on the one the user names and by nobody else, and
/// nothing is installed into that one.
#[test]
fn req_daemon_018_the_one_named_by_the_user() {
    let home = Home::new();
    home.uv();
    home.python("bin/python3", "3.14.1");
    let named = home.python("named/bin/python3", "3.13.2");
    let mut command = home.command();
    command.env("HMZ_PYTHON", &named);
    assert_eq!(home.drives(command)["loads"], true);
    let log = home.log();
    let of_uv: Vec<_> = log.iter().filter(|one| one.starts_with("uv ")).collect();
    assert_eq!(of_uv.len(), 2, "{log:?}");
    assert!(
        of_uv[0].contains(&format!("--python {}", named.display())),
        "{log:?}"
    );
    assert!(!of_uv[1].contains(&*named.to_string_lossy()), "{log:?}");
    assert!(
        !log.iter().any(|one| one.starts_with("bin/python3 ")),
        "{log:?}"
    );
    let beside = std::fs::read_dir(home.at("named/bin")).unwrap().count();
    assert_eq!(beside, 1);
}

/// REQ-DAEMON-018 (No usable Python): with none on `PATH`, or one that is too old, it says so and
/// serves.
#[test]
fn req_daemon_018_none_that_is_new_enough() {
    let home = Home::new();
    // By a `fetch`: a daemon looks in the directories of the system as well.
    let ran = home.fetches(home.command());
    let why = String::from_utf8_lossy(&ran.stderr);
    assert!(!ran.status.success());
    assert!(why.contains("neither a uv nor a python3 on PATH"), "{why}");
    let old = home.python("bin/python3", "3.12.4");
    let said = home.drives(home.command());
    let why = said["error"].as_str().unwrap();
    assert!(why.contains(&format!("tried {}", old.display())), "{why}");
    assert!(home.kept().is_empty());
}

/// REQ-DAEMON-018 (Two at once): a daemon and another process that make it at the same time have one
/// whole environment, and leave nothing beside it.
#[test]
fn req_daemon_018_two_at_once_have_one() {
    let home = Home::new();
    home.uv();
    // One of them, whichever is first, is long about it.
    let uv = std::fs::read_to_string(home.at("bin/uv")).unwrap();
    std::fs::write(home.at("bin/uv"), format!("{uv}\nsleep 1\n")).unwrap();
    let runs = std::fs::Permissions::from_mode(0o755);
    std::fs::set_permissions(home.at("bin/uv"), runs).unwrap();
    std::thread::scope(|both| {
        both.spawn(|| assert_eq!(home.drives(home.command())["loads"], true));
        // A flow's is no part of it: the drivers' is brought first.
        let own = home.fetches(home.command());
        let why = String::from_utf8_lossy(&own.stderr);
        assert!(!why.contains("drivers are hosted in"), "{why}");
    });
    let kept = home.kept();
    assert_eq!(kept.len(), 1, "{kept:?}");
    assert!(kept[0].join(".hmz-lock").is_file(), "{kept:?}");
}

/// REQ-DAEMON-091 (In a checkout), REQ-DAEMON-089: with a Python that has all of it, a build of a
/// checkout brings nothing, asks nobody for anything, and says where the drivers of the checkout are.
#[test]
fn req_daemon_091_a_fetch_in_a_checkout() {
    let home = Home::new();
    let has = home.at("venv/bin/python3");
    script(
        &has,
        &format!("echo '{}'", answer(&json!({ "hmz.flows": "/x" }))),
    );
    for one in ["git", "uv", "python3", "curl"] {
        script(
            &home.at("bin").join(one),
            &format!("echo {one} >> '{}'", home.at("log").display()),
        );
    }
    let mut command = home.command();
    command.env("HMZ_PYTHON", &has);
    let ran = home.fetches(command);
    let why = String::from_utf8_lossy(&ran.stderr);
    assert!(ran.status.success(), "{why}");
    let own = home.at("checkout/packages/hmz-drivers");
    let said = String::from_utf8(ran.stdout).unwrap();
    assert_eq!(said, format!("{}\n", own.display()));
    assert_eq!(home.log(), Vec::<String>::new());
    assert!(!home.env.data.join("hmz/drivers").exists());
}

/// REQ-DAEMON-089 (A driver edited in the checkout): what a build of a checkout says of a driver is
/// what its manifest there says now, and nobody is asked for one.
#[test]
fn req_daemon_089_a_driver_edited_in_the_checkout() {
    let home = Home::new();
    let git = format!("echo \"$*\" >> '{}'\nexit 1", home.at("git").display());
    script(&home.at("bin/git"), &git);
    let command = home.command();
    let own = home.at("checkout/packages/hmz-drivers/mine");
    let says = |name: &str| {
        std::fs::create_dir_all(&own).unwrap();
        let program = double("driver").join("driver.py");
        let manifest = format!(
            "format = \"1\"\ntype = \"harness-driver\"\nid = \"mine\"\nname = \"{name}\"\n\
             [exec]\ncommand = [\"{}\", \"{}\"]\n[driver]\n",
            on_this_path("python3").display(),
            program.display()
        );
        std::fs::write(own.join("hmz.toml"), manifest).unwrap();
    };
    says("Before");
    let _daemon = home.env.spawns(command);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let mut get = || client.does("harnessdrivers.get", json!({ "id": "mine" }));
    let said = get();
    assert_eq!(
        (&said["name"], &said["origin"]),
        (&json!("Before"), &json!("builtin"))
    );
    says("After");
    assert_eq!(get()["name"], "After");
    let asked = std::fs::read_to_string(home.at("git")).unwrap_or_default();
    assert!(!asked.contains("humanfia/humanize "), "{asked}");
    assert!(!home.env.data.join("hmz/drivers").exists());
}

fn on_this_path(name: &str) -> PathBuf {
    let path = std::env::var_os("PATH").unwrap();
    let mut all = std::env::split_paths(&path).map(|one| one.join(name));
    all.find(|one| Path::new(one).is_file()).unwrap()
}
