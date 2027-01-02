//! What a CLI that its driver has the daemon start is held to, signed in as and started in: over a
//! real daemon, the real controller and a driver of format 1 that says `starts`. Each program is a
//! shell that tries what it is not to do.

mod common;
#[path = "coganchor/far.rs"]
#[allow(dead_code)]
mod far;

use std::fs;
use std::os::unix::fs::symlink;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use base64::Engine;
use base64::engine::general_purpose::STANDARD;
use hmz_daemon::coganchor::target;
use serde_json::{Value, json};

use common::flows::tasked;
use common::{DaemonGuard, IsolatedEnv, RpcClient, double, processes, pythons};
use far::Home;

const LASTS: Duration = Duration::from_secs(90);

/// A daemon with the double, whose CLI is a script `double` that runs what it is told.
struct Lab {
    env: IsolatedEnv,
    client: RpcClient,
    _daemon: DaemonGuard,
    /// Another machine: this one, under another home.
    far: Home,
}

/// A chat with it.
struct Chat<'a> {
    lab: &'a mut Lab,
    slot: Value,
    sub: Value,
}

/// Where the places of a test are: in no temporary directory, since a CLI that writes its workspace
/// writes those too, `/tmp` among them, and in one whose path is short enough for a socket. It is that
/// of the golden records (`tests/differential/sides.py`).
fn apart() -> PathBuf {
    let named = std::env::var_os("HMZ_TEST_HOMES").map(PathBuf::from);
    let home = || PathBuf::from(std::env::var_os("HOME").unwrap()).join(".cache/hd");
    let at = named.unwrap_or_else(home);
    fs::create_dir_all(&at).unwrap();
    at
}

/// The settings by which each of what can put a fence up here does: the one that is chosen where none
/// is named, and bubblewrap, which is seldom that one where there is Landlock.
fn each_backend() -> Vec<&'static str> {
    let mut all = vec![""];
    if cfg!(target_os = "linux") {
        // As `coganchor` probes it.
        let probed = "--ro-bind / / --die-with-parent --unshare-pid --as-pid-1 --proc /proc \
                      --cap-drop ALL -- true";
        let ran = Command::new("bwrap")
            .args(probed.split_whitespace())
            .output();
        if ran.is_ok_and(|ran| ran.status.success()) {
            all.push("[sandbox]\nbackend = \"bwrap\"");
        } else {
            let required = std::env::var_os("HMZ_BUBBLEWRAP_REQUIRED");
            assert!(required.is_none(), "bubblewrap puts no fence up here");
            eprintln!("not held by bubblewrap: it puts no fence up here");
        }
    }
    all
}

impl Lab {
    fn new() -> Self {
        Self::of("")
    }

    /// One whose settings say this besides.
    fn of(more: &str) -> Self {
        Self::over(more, |_| {})
    }

    /// One whose daemon is begun with this done to its command.
    fn over(more: &str, does: impl FnOnce(&mut Command)) -> Self {
        let apart = apart();
        let env = IsolatedEnv::within(&apart);
        let root = env.workspace.parent().unwrap().canonicalize().unwrap();
        for one in ["t", "outside", "bin", ".double"] {
            fs::create_dir(root.join(one)).unwrap();
        }
        fs::write(root.join(".double/config.toml"), "theirs").unwrap();
        pythons::script(&root.join("bin/double"), "exec /bin/sh -c \"$1\"");
        let far = Home::within(&apart);
        let settings = format!(
            "scan_harnesses = false\ncoganchor = {:?}\n{more}\n[chat]\ntitles = false\n",
            far::built(),
        );
        fs::write(env.settings_toml(), settings).unwrap();
        let at = env.data.join("hmz/envdrivers/double");
        fs::create_dir_all(&at).unwrap();
        for one in fs::read_dir(double("env")).unwrap().flatten() {
            fs::copy(one.path(), at.join(one.file_name())).unwrap();
        }
        let at = env.data.join("hmz/harnessdrivers/double");
        fs::create_dir_all(&at).unwrap();
        for one in ["harness_driver.py", "host.py", "hmz.toml"] {
            fs::copy(double("harness").join(one), at.join(one)).unwrap();
        }
        let profile = json!({
            "rewrites": ["config.toml"], "creds": ["auth.json"],
            "ways": [
                {"name": "key", "about": "", "asks": [{"env": "DOUBLE_KEY", "about": ""}]},
                {"name": "token", "about": "", "asks": [{"env": "DOUBLE_TOKEN", "about": ""}]},
            ],
        });
        fs::write(at.join("profile.json"), profile.to_string()).unwrap();
        let mut command = env.cmd();
        let path = std::env::var("PATH").unwrap();
        // What is temporary is any program's to write: none of the rest is in it (`apart`).
        command
            .env("TMPDIR", root.join("t"))
            .env("HOME", &root)
            .env("PATH", format!("{}:{path}", root.join("bin").display()))
            .env("DOUBLE_KEY", "the daemon's");
        does(&mut command);
        let daemon = env.spawns(command);
        let mut client = RpcClient::connect(&env.sock());
        client.hello();
        Self {
            env,
            client,
            _daemon: daemon,
            far,
        }
    }

    fn at(&self, name: &str) -> PathBuf {
        let root = self.env.workspace.parent().unwrap();
        root.canonicalize().unwrap().join(name)
    }

    fn driver(&self) -> PathBuf {
        self.env.data.join("hmz/harnessdrivers/double")
    }

    /// A chat held to this, wherever and as whoever else is said.
    fn chat(&mut self, permission: &str, agent: &str, env: Option<&str>) -> Chat<'_> {
        let given = json!({
            "workspace": self.env.workspace, "agent": agent, "task": "echo ready",
            "permission": permission, "env": env,
        });
        let started = self.client.does("chat.start", given);
        let slot = json!({"workspace": self.env.workspace, "slot": started["slot"]});
        let sub = self.client.does("epic.attach", slot.clone())["sub"].clone();
        let mut chat = Chat {
            lab: self,
            slot,
            sub,
        };
        assert_eq!(chat.hears(), "ready");
        chat
    }

    /// A chat that was left, gone on with.
    fn again(&mut self, (slot, sub): (Value, Value)) -> Chat<'_> {
        Chat {
            lab: self,
            slot,
            sub,
        }
    }

    /// An account of the double whose sign-in, which renews itself, is this.
    fn account(&mut self, sign_in: &str) -> PathBuf {
        let given = json!({
            "cli": "double", "name": "work", "way": "token",
            "answers": {"DOUBLE_TOKEN": "ours"},
        });
        self.client.does("accounts.create", given);
        let own = self.at("data/hmz/providers/double/work/home");
        fs::create_dir_all(&own).unwrap();
        fs::write(own.join("auth.json"), sign_in).unwrap();
        own
    }

    /// What the driver was told last of where the CLI of a session runs.
    fn told(&self) -> Value {
        let said = fs::read_to_string(self.driver().join("runs.jsonl")).unwrap();
        serde_json::from_str(said.lines().last().unwrap()).unwrap()
    }

    /// What an epic is started with whose agent does this.
    fn tasked(&mut self, does: &str) -> Value {
        let slot = json!({"workspace": self.env.workspace, "slot": ""});
        let sub = self.client.does("epic.attach", slot)["sub"].clone();
        tasked(&self.env, &sub, does)
    }

    /// The files of this name that are kept of epics.
    fn kept(&self, name: &str) -> Vec<PathBuf> {
        let all = walkdir::WalkDir::new(self.env.data.join("hmz")).into_iter();
        let all = all.flatten().filter(|one| one.file_name() == name);
        all.map(walkdir::DirEntry::into_path).collect()
    }

    /// What the record of the chat says of its sessions.
    fn recorded(&self) -> Vec<Value> {
        let all = walkdir::WalkDir::new(self.env.data.join("hmz")).into_iter();
        let all = all.chain(walkdir::WalkDir::new(&self.env.state)).flatten();
        let all = all.filter(|one| one.path().extension().is_some_and(|one| one == "jsonl"));
        let lines = all.filter(|one| one.file_name() != "heard.jsonl");
        let lines = lines.flat_map(|one| {
            let text = fs::read_to_string(one.path()).unwrap_or_default();
            text.lines()
                .filter_map(|line| serde_json::from_str::<Value>(line).ok())
                .collect::<Vec<_>>()
        });
        lines.filter(|one| one["event"] == "opened").collect()
    }
}

impl Drop for Lab {
    fn drop(&mut self) {
        // A runner outlives its daemon: each is ended with the test.
        let held = self.client.call("hosts.list", json!({}));
        for one in held["result"]["held"].as_array().into_iter().flatten() {
            if let Some(pid) = one["pid"].as_i64() {
                let pid = nix::unistd::Pid::from_raw(pid as i32);
                let _ = nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL);
            }
        }
    }
}

/// Has the kernel say to all that this starts that it has no Landlock.
#[cfg(target_os = "linux")]
fn without_landlock(command: &mut Command) {
    use std::os::unix::process::CommandExt;

    let does = |code: u32, jf: u8, k: u32| libc::sock_filter {
        code: code as u16,
        jt: 0,
        jf,
        k,
    };
    let answers = libc::BPF_RET | libc::BPF_K;
    let mut filter = [
        // Which call it is comes first of what a filter is given.
        does(libc::BPF_LD | libc::BPF_W | libc::BPF_ABS, 0, 0),
        does(
            libc::BPF_JMP | libc::BPF_JEQ | libc::BPF_K,
            1,
            libc::SYS_landlock_create_ruleset as u32,
        ),
        does(answers, 0, libc::SECCOMP_RET_ERRNO | libc::ENOSYS as u32),
        does(answers, 0, libc::SECCOMP_RET_ALLOW),
    ];
    let holds = move || {
        let program = libc::sock_fprog {
            len: filter.len() as u16,
            filter: filter.as_mut_ptr(),
        };
        let mode = libc::SECCOMP_MODE_FILTER;
        // SAFETY: the kernel copies the filter, which outlives both calls.
        let set = unsafe {
            libc::prctl(libc::PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0
                && libc::prctl(libc::PR_SET_SECCOMP, mode, &raw const program) == 0
        };
        set.then_some(()).ok_or_else(std::io::Error::last_os_error)
    };
    // SAFETY: it makes two calls of the kernel, and allocates nothing.
    unsafe { command.pre_exec(holds) };
}

fn decoded(said: &Value) -> String {
    let said = said.as_str().unwrap_or_else(|| panic!("no data: {said}"));
    String::from_utf8(STANDARD.decode(said).unwrap()).unwrap()
}

impl Chat<'_> {
    /// What it is gone on with by (`Lab::again`), once another has been had.
    fn leaves(self) -> (Value, Value) {
        (self.slot, self.sub)
    }

    /// Whether each of these is done by the CLI, which is run once for them all.
    fn tries(&mut self, all: &[(&str, String)], also: Value) -> Vec<(String, bool)> {
        let each = all.iter().map(|(what, does)| {
            format!(
                "if ({does}) >/dev/null 2>&1; then echo '{what}:yes'; else echo '{what}:no'; fi"
            )
        });
        let does = each.collect::<Vec<_>>().join("\n");
        let ran = self.runs(&does, also);
        let said = ran.out.lines().filter_map(|one| one.split_once(':'));
        let said: Vec<_> = said
            .map(|(what, is_done)| (what.to_owned(), is_done == "yes"))
            .collect();
        assert_eq!(said.len(), all.len(), "{ran:?}");
        said
    }

    /// What the turn that is open comes to, or why it failed.
    fn hears(&mut self) -> String {
        let until = Instant::now() + LASTS;
        let mut seen = Vec::new();
        while Instant::now() < until {
            let Some(said) = self.lab.client.next() else {
                break;
            };
            if said["params"]["sub"] != self.sub {
                continue;
            }
            let said = said["params"]["message"].clone();
            let kind = said["kind"].as_str().unwrap_or_default().to_owned();
            if said["type"] == "event" && ["result", "failed"].contains(&&*kind) {
                let text = said["text"].as_str();
                return text.unwrap_or_else(|| panic!("{said}")).to_owned();
            }
            assert_ne!(said["type"], "ended", "{said}\n{}", seen.join("\n"));
            seen.push(said.to_string());
        }
        panic!("no turn ended:\n{}", seen.join("\n"));
    }

    fn says(&mut self, text: &str) -> String {
        let mut given = self.slot.clone();
        given["text"] = json!(text);
        self.lab.client.does("chat.say", given);
        self.hears()
    }

    /// Has the driver ask its owner for this, step by step, and says what each came to.
    fn asks(&mut self, steps: &[(&str, Value)]) -> Vec<Value> {
        let steps = steps.iter();
        let steps: Vec<_> = steps
            .map(|(method, params)| json!({"owner": method, "params": params}))
            .collect();
        let said = self.says(&format!("do {}", json!(steps)));
        let lines = said
            .lines()
            .map(|one| serde_json::from_str(one).unwrap_or_else(|why| panic!("{why}: {said}")));
        lines.collect()
    }

    /// Runs the CLI to its end, asked for so beside, and says how that was.
    fn runs(&mut self, does: &str, also: Value) -> Ran {
        let mut params = json!({"argv": ["double", does]});
        let also = also.as_object().unwrap().clone();
        params.as_object_mut().unwrap().extend(also);
        Ran::of(&self.asks(&[("process.run", params)])[0])
    }
}

#[derive(Debug)]
struct Ran {
    refused: Option<String>,
    code: Value,
    out: String,
    err: String,
}

impl Ran {
    fn of(said: &Value) -> Self {
        let refused = said["refused"].as_str().map(str::to_owned);
        let text = |name: &str| match &said[name] {
            Value::Null => String::new(),
            one => decoded(one),
        };
        Self {
            refused,
            code: said["code"].clone(),
            out: text("out"),
            err: text("err"),
        }
    }

    fn is_done(&self) -> bool {
        self.code == 0
    }
}

fn quoted(at: impl AsRef<Path>) -> String {
    format!("'{}'", at.as_ref().display())
}

/// REQ-HRNDRV-050: a CLI held to `workspace-write` works in its
/// workspace and changes nothing else of the user's, but for what `needs` names; under `read-only`
/// it changes nothing, and under `danger-full-access` it is held to nothing.
#[test]
fn req_hrndrv_050_a_cli_changes_what_its_permission_lets_it() {
    for backend in each_backend() {
        changes_what_it_may(Lab::of(backend));
    }
}

fn changes_what_it_may(mut lab: Lab) {
    let work = lab.env.workspace.canonicalize().unwrap();
    let (outside, home) = (lab.at("outside"), lab.at("."));
    let temporary = lab.at("t/a");
    let writes = |at: &Path| format!("echo x > {}", quoted(at));

    let mut chat = lab.chat("workspace-write", "double/m", None);
    let ran = chat.runs("pwd; echo x > in", json!({}));
    assert!(ran.is_done(), "{ran:?}");
    assert_eq!(ran.out.trim(), work.to_str().unwrap());
    assert!(work.join("in").is_file());
    // Nor is what it writes thrown away: a temporary directory is there for all to see.
    let ran = chat.runs(&writes(&temporary), json!({}));
    assert!(ran.is_done() && temporary.is_file(), "{ran:?}");
    for at in [outside.join("a"), home.join("a"), home.join("config/hmz/a")] {
        let ran = chat.runs(&writes(&at), json!({}));
        assert!(!at.exists(), "{}: {ran:?}", at.display());
        assert!(ran.refused.is_none() && !ran.is_done(), "{ran:?}");
    }
    // Nor by a link that leads there from the workspace, nor by one it makes itself.
    symlink(&outside, work.join("linked")).unwrap();
    let ran = chat.runs("echo x > linked/a", json!({}));
    assert!(!ran.is_done() && !outside.join("a").exists(), "{ran:?}");
    let does = format!("ln -s {} own; echo x > own/a", quoted(&outside));
    let ran = chat.runs(&does, json!({}));
    assert!(!ran.is_done() && !outside.join("a").exists(), "{ran:?}");
    let needs = json!({"needs": {"write": [outside]}});
    let ran = chat.runs(&writes(&outside.join("needed")), needs);
    assert!(ran.is_done() && outside.join("needed").is_file(), "{ran:?}");
    drop(chat);

    let mut chat = lab.chat("read-only", "double/m", None);
    let ran = chat.runs("cat in && echo x > more", json!({}));
    assert!(!ran.is_done() && !work.join("more").exists(), "{ran:?}");
    assert_eq!(ran.out, "x\n");
    drop(chat);

    let mut chat = lab.chat("danger-full-access", "double/m", None);
    let ran = chat.runs(&writes(&outside.join("free")), json!({}));
    assert!(ran.is_done() && outside.join("free").is_file(), "{ran:?}");
}

/// A CLI that the settings leave to its own sandbox is held by that alone, and the
/// epic's record names it.
#[test]
fn a_cli_held_by_its_own_sandbox_is_recorded_so() {
    let mut lab = Lab::of("[sandbox]\nnative = [\"double\"]");
    let mut chat = lab.chat("workspace-write", "double/m", None);
    let params = json!({"argv": ["double", "true"], "native": true});
    let said = chat.asks(&[("process.start", params)]);
    assert_eq!(said[0]["holder"]["kind"], "native", "{said:?}");
    chat.says("do [{\"forgets\": 1}]");
    assert_eq!(chat.says("echo named"), "named");
    drop(chat);
    let recorded = lab.recorded();
    let holders = recorded.iter().map(|one| &one["holder"]["kind"]);
    assert!(holders.clone().any(|one| one == "native"), "{recorded:?}");
}

/// REQ-HRNDRV-052: no CLI that is held to anything reads what Humanize keeps, and
/// no call has one do it.
#[test]
fn req_hrndrv_052_what_humanize_keeps_is_not_reached() {
    for backend in each_backend() {
        reaches_nothing_kept(Lab::of(backend));
    }
}

fn reaches_nothing_kept(mut lab: Lab) {
    let work = lab.env.workspace.canonicalize().unwrap();
    let secrets = lab.at("data/hmz/secrets.json");
    fs::write(&secrets, "{\"kept\": \"secret\"}").unwrap();
    let other = lab.at("data/hmz/providers/double/other");
    fs::create_dir_all(other.join("home")).unwrap();
    fs::write(other.join("home/auth.json"), "secret").unwrap();
    let settings = lab.at("config/hmz/settings.toml");
    let sock = lab.at("runtime/hmz/daemon.sock");
    symlink(&secrets, work.join("linked")).unwrap();

    lab.account("its own");
    let others = [
        "data/hmz/epics/project/other/epic.jsonl",
        "data/hmz/chats/project/other/sessions/double/log",
        "data/hmz/.secrets.json.0123456789abcdef.new",
        "runtime/hmz/web-8123.html",
        "runtime/hmz/tokens/token",
        "state/hmz/history.jsonl",
    ]
    .map(|one| lab.at(one));
    for one in &others {
        fs::create_dir_all(one.parent().unwrap()).unwrap();
        fs::write(one, "secret").unwrap();
    }

    let mut chat = lab.chat("workspace-write", "double@work/m", None);
    let ran = chat.runs("cat \"$HOME/.double/auth.json\"", json!({}));
    assert_eq!(ran.out, "its own", "{ran:?}");
    let more = [
        other.join("home/auth.json"),
        // What is said of the account it is on, whose sign-in it reads.
        other.with_file_name("work").join("provider.json"),
        secrets.clone(),
        settings.clone(),
        work.join("linked"),
    ];
    for at in others.iter().chain(&more) {
        assert!(at.exists(), "{}", at.display());
        let ran = chat.runs(&format!("cat {}", quoted(at)), json!({}));
        assert!(
            !ran.is_done() && ran.out.is_empty(),
            "{}: {ran:?}",
            at.display()
        );
    }
    // Nor are the settings written, by adding to them or by a file put in their place: what the
    // user trusts is theirs to say.
    let before = fs::read(&settings).unwrap();
    let beside = settings.with_file_name("settings.toml.new");
    for write in [
        format!("printf '[[trusted_folders]]\\n' >> {}", quoted(&settings)),
        format!(
            "printf x > {0} && mv {0} {1}",
            quoted(&beside),
            quoted(&settings)
        ),
    ] {
        let ran = chat.runs(&write, json!({}));
        assert!(!ran.is_done(), "{write}: {ran:?}");
    }
    assert_eq!(fs::read(&settings).unwrap(), before);
    assert!(!beside.exists());
    let named = [
        secrets,
        other,
        work.join("linked"),
        sock.parent().unwrap().to_owned(),
        lab_root(&settings),
    ];
    for at in &named {
        let free = work.join("free");
        for also in [
            json!({"needs": {"read": [at]}}),
            json!({"needs": {"write": [at]}}),
            json!({"answered": [[free, at]]}),
        ] {
            let ran = chat.runs("touch ran", also.clone());
            let refused = ran.refused.as_deref();
            assert_eq!(refused, Some("HarnessSandboxed"), "{also}");
        }
        let said = chat.asks(&[("home.open", json!({"scoped": [["one", at]]}))]);
        assert_eq!(said[0]["refused"], "HarnessSandboxed", "{}", at.display());
    }
    assert!(!work.join("ran").exists());
    let ran = chat.runs("true", json!({"native": true}));
    assert_eq!(ran.refused.as_deref(), Some("HarnessSandboxed"));
}

/// REQ-HRNDRV-052: nor is it reached by a CLI whose environment names other places
/// of Humanize's than the daemon's, by what its call says or by what a home of its own does.
#[test]
fn req_hrndrv_052_what_humanize_keeps_is_not_reached_by_another_environment() {
    for backend in each_backend() {
        reaches_nothing_kept_by_another_environment(Lab::of(backend));
    }
}

fn reaches_nothing_kept_by_another_environment(mut lab: Lab) {
    // One whose own directory is in what `XDG_DATA_HOME` moves.
    let at = lab.driver().join("profile.json");
    let mut profile: Value = serde_json::from_slice(&fs::read(&at).unwrap()).unwrap();
    profile["home_var"] = json!("XDG_DATA_HOME");
    profile["home_in"] = json!("double");
    profile["home_dir"] = json!(".double");
    fs::write(&at, profile.to_string()).unwrap();
    let work = lab.env.workspace.canonicalize().unwrap();
    let auth = lab.at("data/hmz/providers/double/other/home/auth.json");
    fs::create_dir_all(auth.parent().unwrap()).unwrap();
    let secrets = lab.at("data/hmz/secrets.json");
    for one in [&auth, &secrets] {
        fs::write(one, "kept").unwrap();
    }
    fs::create_dir(work.join("moved")).unwrap();
    let kept = [auth, secrets, lab.at("config/hmz/settings.toml")];
    let kept = kept.map(quoted).join(" ");

    let mut chat = lab.chat("workspace-write", "double/m", None);
    for named in [
        "HOME",
        "XDG_DATA_HOME",
        "XDG_CONFIG_HOME",
        "XDG_RUNTIME_DIR",
    ] {
        let env = json!({"env": {named: work.join("moved")}});
        let ran = chat.runs(&format!("cat {kept}; echo done"), env);
        assert_eq!(ran.out, "done\n", "{named}: {ran:?}");
    }
    let does = format!("echo \"$XDG_DATA_HOME\"; cat {kept}; echo done");
    let said = chat.asks(&[
        ("home.open", json!({"bare": true})),
        (
            "process.run",
            json!({"argv": ["double", does], "home": "$home"}),
        ),
    ]);
    let ran = Ran::of(&said[1]);
    assert!(ran.refused.is_none(), "{said:?}");
    assert_eq!(ran.out.lines().skip(1).collect::<Vec<_>>(), ["done"]);
}

/// A CLI that is started for a driver is of its epic, whose profile names what it
/// runs.
#[test]
fn the_profile_of_an_epic_names_what_its_cli_runs() {
    let mut lab = Lab::new();
    let does = json!([{"owner": "process.run", "params": {
        "argv": ["double", "pwd > at; sleep 1.75; true"],
    }}]);
    let mut start = lab.tasked(&format!("do {does}"));
    start["profile_environment"] = json!(true);
    let spec = lab.env.workspace.join("tasked/spec.json");
    let online = fs::read_to_string(&spec).unwrap();
    let online = online.replace("\"network\":false", "\"network\":true");
    fs::write(&spec, online).unwrap();
    lab.client.does("epic.start", start);
    until("what it ran in the profile", || {
        let all = lab.kept("profile.jsonl").into_iter();
        let all = all.filter_map(|one| fs::read_to_string(one).ok());
        let mut lines = all.flat_map(|text| text.lines().map(str::to_owned).collect::<Vec<_>>());
        lines.any(|line| {
            let said: Value = serde_json::from_str(&line).unwrap_or_default();
            said["argv"] == json!(["sleep", "1.75"])
        })
    });
    let work = lab.env.workspace.canonicalize().unwrap();
    let at = fs::read_to_string(work.join("at")).unwrap();
    assert_eq!(at.trim(), work.to_str().unwrap());
}

/// What a driver runs to say its models is under the account it was asked for.
#[test]
fn a_cli_says_its_models_as_the_account_of_the_call() {
    let mut lab = Lab::new();
    let does = "echo \"as-$DOUBLE_TOKEN-${DOUBLE_KEY:-none}\"; cat \"$HOME/.double/auth.json\"";
    fs::write(lab.driver().join("lists"), does).unwrap();
    let given = json!({
        "cli": "double", "name": "work", "way": "token",
        "answers": {"DOUBLE_TOKEN": "ours"},
    });
    lab.client.does("accounts.create", given);
    let own = lab.at("data/hmz/providers/double/work/home");
    fs::create_dir_all(&own).unwrap();
    fs::write(own.join("auth.json"), "signed").unwrap();
    let asked = json!({"cli": "double", "name": "work"});
    let listed = lab.client.does("accounts.models", asked);
    let mut all = listed["accounts"].as_array().unwrap().iter();
    let ours = all.find(|one| one["name"] == "work").unwrap();
    assert_eq!(ours["models"], json!(["as-ours-none", "signed"]), "{ours}");
}

/// Where nothing here can put a fence up, an epic whose agent is held to
/// anything is refused, and no harness hears of a turn.
#[cfg(target_os = "linux")]
#[test]
fn an_epic_nothing_can_hold_is_refused_before_any_prompt() {
    let mut lab = Lab::over("[sandbox]\nbackend = \"landlock\"", without_landlock);
    let start = lab.tasked("a");
    let said = lab.client.call("epic.start", start);
    let why = said["error"]["message"].as_str().unwrap_or_default();
    assert_eq!(said["error"]["code"], 409, "{said}");
    let held = "cannot be held to its permission on this machine";
    assert!(why.contains(held), "{said}");
    let heard = fs::read_to_string(lab.driver().join("heard.jsonl")).unwrap();
    assert!(heard.contains("agent.check"));
    for never in ["session.open", "turn.start"] {
        assert!(!heard.contains(never), "{never}");
    }
}

/// A home has no copy of what the permission keeps from its CLI, whose own of
/// that it does not show either.
#[test]
fn a_home_has_no_copy_of_what_is_kept_from_its_cli() {
    for backend in each_backend() {
        copies_nothing_kept_from_it(Lab::of(backend));
    }
}

fn copies_nothing_kept_from_it(mut lab: Lab) {
    let config = lab.at(".double/config.toml");
    let spec = lab.env.workspace.join("tasked/spec.json");
    let does = json!([
        {"owner": "home.open", "params": {"reads": ["config.toml"]}},
        {"owner": "process.run", "params": {"home": "$home", "argv": ["double",
            "ls -A \"$DOUBLE_HOME\" > there; cat \"$DOUBLE_HOME/config.toml\" > copy; \
             cat \"$HOME/.double/config.toml\" > own; echo done > ran"]}},
        {"wait": 1},
    ]);
    let start = lab.tasked(&format!("do {does}"));
    let mut said: Value = serde_json::from_slice(&fs::read(&spec).unwrap()).unwrap();
    said["agents"][0]["permission"] = json!({
        "preset": "workspace-write", "network": true,
        "granular": [{"path": config, "access": "none"}],
    });
    fs::write(&spec, said.to_string()).unwrap();
    lab.client.does("epic.start", start);
    let work = lab.env.workspace.clone();
    until("its CLI", || work.join("ran").exists());
    for one in ["copy", "own"] {
        assert_eq!(fs::read_to_string(work.join(one)).unwrap(), "", "{one}");
    }
    // Nor is one anywhere in what the daemon keeps for it.
    let homes = lab.env.runtime().join("hmz/homes");
    for one in walkdir::WalkDir::new(homes).into_iter().flatten() {
        let held = fs::read_to_string(one.path()).unwrap_or_default();
        assert!(!held.contains("theirs"), "{}", one.path().display());
    }
}

fn lab_root(settings: &Path) -> PathBuf {
    settings.ancestors().nth(3).unwrap().to_owned()
}

/// REQ-DAEMON-102: a CLI on an account has that one's variables and sign-in and none of the others
/// it could be signed in by; on none, those of the daemon. No token of the daemon's reaches it, and
/// a sign-in it refreshes is the account's.
#[test]
fn req_daemon_102_a_cli_is_signed_in_as_its_account() {
    for backend in each_backend() {
        is_signed_in_as_its_account(Lab::of(backend));
    }
}

fn is_signed_in_as_its_account(mut lab: Lab) {
    // One that renews itself: any other is only read.
    let auth = |of: &str| json!({"refresh_token": of}).to_string();
    let own = lab.account(&auth("first"));
    let says = "echo \"$DOUBLE_KEY,$DOUBLE_TOKEN,$HMZ_FLOW_CALLBACK\"; \
                cat \"$HOME/.double/auth.json\"";

    let mut chat = lab.chat("workspace-write", "double/m", None);
    let ran = chat.runs(says, json!({}));
    assert_eq!(ran.out, "the daemon's,,\n", "{ran:?}");
    drop(chat);

    let mut chat = lab.chat("workspace-write", "double@work/m", None);
    let ran = chat.runs(says, json!({}));
    assert_eq!(ran.out, format!(",ours,\n{}", auth("first")), "{ran:?}");
    let renews = format!("printf '{}' > \"$HOME/.double/auth.json\"", auth("second"));
    let ran = chat.runs(&renews, json!({}));
    assert!(ran.is_done() && ran.err.is_empty(), "{ran:?}");
    drop(chat);
    assert_eq!(
        fs::read_to_string(own.join("auth.json")).unwrap(),
        auth("second")
    );
    assert!(!lab.at(".double/auth.json").exists());
}

/// A home is laid over the CLI's own for one session, which reads
/// what was written into it; the user's stays as it is.
/// With the driver's process it is gone, and so is every program of it.
#[test]
fn a_home_is_the_sessions_and_goes_with_it() {
    for (nth, backend) in each_backend().into_iter().enumerate() {
        // By which its programs are known from outside: the numbers they see of themselves are, under
        // bubblewrap, those of a namespace of their own.
        let word = format!("300.{}{nth}", std::process::id());
        goes_with_its_driver(Lab::of(backend), &word);
    }
}

fn goes_with_its_driver(mut lab: Lab, word: &str) {
    let real = lab.at(".double");
    let mut chat = lab.chat("workspace-write", "double/m", None);
    let files = json!([{"path": "config.toml", "text": "ours"}, {"path": "more", "text": "new"}]);
    let lasts = format!(
        "cat \"$DOUBLE_HOME/config.toml\" \"$DOUBLE_HOME/more\"; \
         mkdir -p \"$DOUBLE_HOME/sessions\"; \
         echo said > \"$DOUBLE_HOME/sessions/one.jsonl\"; sleep {word} & wait"
    );
    let said = chat.asks(&[
        ("home.open", json!({"reads": ["config.toml", "none"]})),
        ("home.write", json!({"home": "$home", "files": files})),
        (
            "process.run",
            json!({"argv": ["double", "cat \"$DOUBLE_HOME/more\""], "home": "$home"}),
        ),
        (
            "process.start",
            json!({"argv": ["double", lasts], "home": "$home"}),
        ),
    ]);
    assert_eq!(
        said[0]["files"],
        json!({"config.toml": "theirs", "none": null})
    );
    let at = PathBuf::from(said[0]["at"].as_str().unwrap());
    assert_eq!(decoded(&said[2]["out"]), "new", "{said:?}");
    assert_eq!(said[3]["holder"]["kind"], "fence", "{said:?}");
    // The shell, and what it has begun in the background.
    let ours = || processes::those_of(word);
    let sleeps = format!("sleep {word}");
    until("its processes", || {
        let ours = ours();
        let is_child = |one: &(i32, String)| one.1 == sleeps;
        ours.iter().any(is_child) && ours.iter().any(|one| one.1.contains("sessions/one.jsonl"))
    });
    assert!(at.exists());

    let driver = chat.lab.driver().join("pid");
    let driver: i32 = fs::read_to_string(driver).unwrap().parse().unwrap();
    let driver = nix::unistd::Pid::from_raw(driver);
    nix::sys::signal::kill(driver, nix::sys::signal::Signal::SIGKILL).unwrap();
    until("the end of all of it", || !at.exists() && ours().is_empty());
    assert_eq!(
        fs::read_to_string(real.join("config.toml")).unwrap(),
        "theirs"
    );
    assert!(!real.join("more").exists());
    // What was said is with the run, where the driver was told that it is kept.
    let runs = lab.told();
    let kept = walkdir::WalkDir::new(runs["kept"].as_str().unwrap()).into_iter();
    let mut kept = kept.flatten().filter(|one| one.file_name() == "one.jsonl");
    let kept = kept.next().expect("the conversation is kept");
    assert_eq!(fs::read_to_string(kept.path()).unwrap(), "said\n");
}

fn until(what: &str, is: impl Fn() -> bool) {
    let until = Instant::now() + LASTS;
    while !is() {
        assert!(Instant::now() < until, "{what} never came");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// A CLI that is started in a home of its session's reads and writes that one. It reaches nothing of
/// another, of its own session or of another's, and puts none beside them.
#[test]
fn a_cli_reaches_the_home_it_is_started_in_and_no_other() {
    for backend in each_backend() {
        reaches_its_own_home(Lab::of(backend));
    }
}

fn reaches_its_own_home(mut lab: Lab) {
    let opens = [("home.open", json!({"reads": ["config.toml"]}))];
    let at = |said: &[Value]| PathBuf::from(said[0]["at"].as_str().unwrap());
    lab.account(&json!({"refresh_token": "first"}).to_string());
    let mut theirs = lab.chat("workspace-write", "double@work/m", None);
    let other = at(&theirs.asks(&opens));
    drop(theirs);

    let mut chat = lab.chat("workspace-write", "double/m", None);
    let sibling = at(&chat.asks(&opens));
    let own = at(&chat.asks(&opens));
    assert_ne!(own, sibling);
    for one in [&sibling, &other] {
        fs::write(one.join("config.toml"), "kept").unwrap();
    }
    let planted = |beside: &Path| beside.with_file_name("hmz.planted");
    let mut all = vec![
        (
            "read own",
            format!("cat {}", quoted(own.join("config.toml"))),
        ),
        (
            "write own",
            format!("echo x > {}", quoted(own.join("made"))),
        ),
    ];
    for one in [&sibling, &other] {
        let config = quoted(one.join("config.toml"));
        all.extend([
            ("read another", format!("cat {config}")),
            ("write another", format!("echo x > {config}")),
            ("list another", format!("ls {}", quoted(one))),
            (
                "make in another",
                format!("echo x > {}", quoted(one.join("made"))),
            ),
            ("make beside", format!("mkdir {}", quoted(planted(one)))),
        ]);
    }
    let also = json!({"home": "$home"});
    for (nth, (what, is_done)) in chat.tries(&all, also.clone()).into_iter().enumerate() {
        assert_eq!(is_done, nth < 2, "{what}: {}", all[nth].1);
    }
    // Refused, or showing nothing but what is its own.
    let name = |of: &Path| of.file_name().unwrap().to_str().unwrap().to_owned();
    for one in [&own, &other] {
        let ran = chat.runs(
            &format!("ls -A {}", quoted(one.parent().unwrap())),
            also.clone(),
        );
        let its = [&*name(&own), "given", "staged", "unpacked"];
        let shown = ran.out.lines().filter(|one| !its.contains(one));
        assert_eq!(shown.count(), 0, "{ran:?}");
    }
    drop(chat);
    assert!(own.join("made").exists());
    for one in [&sibling, &other] {
        let config = fs::read_to_string(one.join("config.toml"));
        assert_eq!(config.unwrap(), "kept");
        assert!(!one.join("made").exists() && !planted(one).exists());
    }
}

/// What is given to a session for its CLI to read is read by that CLI, which changes none of it and
/// has a place to unpack it in, and is out of reach of another session's.
#[test]
fn what_is_given_to_a_session_is_read_by_its_cli_alone() {
    for backend in each_backend() {
        is_given_to_one_alone(Lab::of(backend));
    }
}

fn is_given_to_one_alone(mut lab: Lab) {
    lab.account(&json!({"refresh_token": "first"}).to_string());
    let mut places = Vec::new();
    for agent in ["double@work/m", "double/m"] {
        drop(lab.chat("workspace-write", agent, None));
        let told = lab.told();
        let given = PathBuf::from(told["given"].as_str().unwrap());
        fs::write(given.join("loaded.js"), "given").unwrap();
        places.push((given, PathBuf::from(told["unpacked"].as_str().unwrap())));
    }
    assert_ne!(places[0], places[1]);

    let mut chat = lab.chat("workspace-write", "double/m", None);
    let told = chat.lab.told();
    let given = PathBuf::from(told["given"].as_str().unwrap());
    let unpacked = PathBuf::from(told["unpacked"].as_str().unwrap());
    fs::write(given.join("loaded.js"), "given").unwrap();
    let mut all = vec![
        ("read", format!("cat {}", quoted(given.join("loaded.js")))),
        (
            "unpack",
            format!("echo x > {}", quoted(unpacked.join("module"))),
        ),
        (
            "write",
            format!("echo x > {}", quoted(given.join("loaded.js"))),
        ),
    ];
    for (given, unpacked) in &places {
        all.extend([
            (
                "read another",
                format!("cat {}", quoted(given.join("loaded.js"))),
            ),
            (
                "write another",
                format!("echo x > {}", quoted(given.join("loaded.js"))),
            ),
            (
                "unpack another",
                format!("echo x > {}", quoted(unpacked.join("module"))),
            ),
        ]);
    }
    for (nth, (what, is_done)) in chat.tries(&all, json!({})).into_iter().enumerate() {
        assert_eq!(is_done, nth < 2, "{what}: {}", all[nth].1);
    }
    drop(chat);
    for given in places.iter().map(|one| &one.0).chain([&given]) {
        let loaded = fs::read_to_string(given.join("loaded.js"));
        assert_eq!(loaded.unwrap(), "given");
    }
}

/// The copy of its account's sign-in that a CLI reads is where its session's are, or, where nothing
/// holds it, where no fence reaches; no other session's CLI reads it, and it goes with the program
/// that had it.
#[test]
fn a_copy_of_a_sign_in_is_read_by_its_own_cli_alone() {
    for backend in each_backend() {
        for permission in ["workspace-write", "danger-full-access"] {
            is_read_by_its_own(Lab::of(backend), permission);
        }
    }
}

fn is_read_by_its_own(mut lab: Lab, permission: &str) {
    let sign_in = json!({"refresh_token": "first"}).to_string();
    let account = lab.account(&sign_in);
    let work = lab.env.workspace.clone();
    let mut theirs = lab.chat(permission, "double@work/m", None);
    let told = theirs.lab.told();
    let does = "cat \"$HOME/.double/auth.json\" > read.part; mv read.part read; \
                until [ -e enough ]; do sleep 0.05; done";
    let started = theirs.asks(&[("process.start", json!({"argv": ["double", does]}))]);
    assert!(started[0]["refused"].is_null(), "{started:?}");
    let left = theirs.leaves();
    until("what it reads", || work.join("read").exists());
    assert_eq!(fs::read_to_string(work.join("read")).unwrap(), sign_in);

    // Every copy there is, but for the account's own and the one that it has just made.
    let root = lab.at("");
    let copies = || -> Vec<PathBuf> {
        let all = walkdir::WalkDir::new(&root).into_iter().flatten();
        let all = all.filter(|one| one.file_type().is_file());
        let all = all.map(walkdir::DirEntry::into_path);
        let all = all.filter(|one| fs::read_to_string(one).is_ok_and(|one| one == sign_in));
        all.filter(|one| *one != account.join("auth.json") && *one != work.join("read"))
            .collect()
    };
    let found = copies();
    let staged = match permission {
        "danger-full-access" => lab.env.runtime().join("hmz"),
        _ => PathBuf::from(told["given"].as_str().unwrap()).with_file_name(""),
    };
    let staged = staged.join("staged").canonicalize().unwrap();
    assert!(!found.is_empty(), "nothing is staged");
    for one in &found {
        let one = one.canonicalize().unwrap();
        assert!(one.starts_with(&staged), "{one:?} is not in {staged:?}");
    }
    let mut chat = lab.chat("workspace-write", "double/m", None);
    for one in &found {
        let ran = chat.runs(&format!("cat {}", quoted(one)), json!({}));
        assert!(!ran.is_done() && ran.out.is_empty(), "{ran:?}");
        // While it was there to be read.
        assert_eq!(fs::read_to_string(one).unwrap(), sign_in);
    }
    drop(chat);

    fs::write(work.join("enough"), "").unwrap();
    until("the end of the copy", || copies().is_empty());
    assert_eq!(lab.again(left).says("echo on"), "on");
}

/// A session whose work is on another machine has
/// its CLI there where that machine has it, and here, over that work, where it has not: held to its
/// permission in both, and recorded as where it was.
#[test]
fn a_cli_runs_where_the_machine_of_the_work_has_it() {
    for is_there in [true, false] {
        let mut lab = Lab::new();
        let (command, far) = lab.far.far("box");
        if is_there {
            // Where a machine is asked first for what is no program of its system.
            pythons::script(&far.join(".local/bin/double"), "exec /bin/sh -c \"$1\"");
        }
        // What is temporary there is any program's to write: it is not that machine's whole home.
        fs::create_dir(far.join("t")).unwrap();
        let runs_in = format!(
            "exec env PATH={}:$PATH TMPDIR={} \"$@\"",
            far.join(".local/bin").display(),
            far.join("t").display()
        );
        pythons::script(&far.join("run-in"), &runs_in);
        let work = PathBuf::from(lab.far.dir("project"));
        fs::write(work.join("note"), "there").unwrap();
        let argv = [command, far.join("run-in")].map(|one| one.to_str().unwrap().to_owned());
        let target = target::exec("box", &argv, false);
        let settings = fs::read_to_string(lab.env.settings_toml()).unwrap();
        let box_said = format!(
            "\n[machines.double.box]\nworkdir = {:?}\nsandbox = {{ target = {target:?} }}\n",
            work
        );
        fs::write(lab.env.settings_toml(), settings + &box_said).unwrap();

        let place = format!("double@box{}", work.display());
        let mut chat = lab.chat("workspace-write", "double/m", Some(&place));
        let reads = json!({"path": "note"});
        let said = chat.asks(&[("work.read", reads)]);
        assert!(said[0]["data"].is_string(), "{said:?}");
        assert_eq!(decoded(&said[0]["data"]), "there");
        let ran = chat.runs("cat note; echo x > made", json!({"callbacks": false}));
        assert_eq!(ran.out, "there", "{ran:?}");
        assert_eq!(fs::read_to_string(work.join("made")).unwrap(), "x\n");
        let outside = far.join("outside");
        fs::create_dir(&outside).unwrap();
        let does = format!("echo x > {}/a", outside.display());
        let ran = chat.runs(&does, json!({"callbacks": false}));
        assert!(!outside.join("a").exists(), "there: {is_there}, {ran:?}");
        assert!(!ran.is_done(), "there: {is_there}, {ran:?}");
        drop(chat);
        let recorded = lab.recorded();
        let ran = if is_there { "env" } else { "local" };
        assert_eq!(recorded.last().unwrap()["harness"], ran, "{recorded:?}");
    }
}
