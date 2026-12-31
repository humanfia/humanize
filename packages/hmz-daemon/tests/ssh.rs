//! The ssh driver of Humanize's own end to end: environments over the driver's own process and the
//! real controller, whose `ssh` is a stand-in that runs what it is told under another home here.
//!
//! It runs on the interpreter `HMZ_PYTHON`, or the one of this repository's virtual environment.

mod common;
#[path = "coganchor/far.rs"]
#[allow(dead_code)]
mod far;

use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;

use common::pythons::started_as;
use common::{IsolatedEnv, RpcClient, built, processes};
use far::{Home, PATIENCE};
use hmz_daemon::coganchor::CogAnchorClient;
use hmz_daemon::envs::Environments;
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::env::{Command, EntryKind, EnvDriver};
use hmz_daemon::seam::reach::{Envs, Need};
use hmz_daemon::wire::env::Owner;
use serde_json::json;

/// Reads its options as `ssh` does, writes down what it was run with, and runs the rest here.
/// There is no host `nowhere`.
const SSH: &str = r#"said="$*"
while :; do
  case "$1" in
    -G) reads=yes; shift ;;
    -[BbcDEeFIiJLlmOoPpQRSWw]) shift 2 ;;
    -*) shift ;;
    *) break ;;
  esac
done
host=$1; shift
if [ -n "$reads" ]; then printf 'hostname %s\ncontrolmaster false\n' "$host"; exit 0; fi
echo "$$ $said" >>"$LOG"
case "$host" in
  *nowhere) echo 'ssh: Could not resolve hostname nowhere: Name or service not known' >&2; exit 255 ;;
esac
exec env -i PATH=/usr/bin:/bin HOME="$FAR" TMPDIR="$FAR" XDG_RUNTIME_DIR="$FAR" SHELL=/bin/sh /bin/sh -c "$*" "$FAR""#;

struct Lab {
    home: Home,
    /// Where `ssh` is, and where it says how it was run.
    bin: PathBuf,
    log: PathBuf,
    /// The home of whoever logs in there.
    far: PathBuf,
    python: PathBuf,
}

impl Lab {
    fn new() -> Self {
        let home = Home::new();
        let at = |name: &str| PathBuf::from(home.dir(name));
        let (bin, far) = (at("bin"), at("far"));
        let log = home.root.path().join("ssh.log");
        let said = format!("LOG='{}'\nFAR='{}'\n{SSH}", log.display(), far.display());
        home.script("bin/ssh", &said);
        let program = far::built();
        let path = format!("{}:/usr/bin:/bin", bin.display());
        let own = home.dir("own");
        let runs = format!(
            "exec env -i PATH='{path}' HOME='{own}' TMPDIR='{own}' XDG_RUNTIME_DIR='{own}' {program} \"$@\""
        );
        let program = home.script("coganchor", &runs);
        home.sets(&format!(
            "coganchor = {program:?}\n\
             [runtimes.ssh.box]\nhost = \"box.example\"\nuser = \"me\"\nport = 2222\n\
             path = [\"~/tools\"]\n[runtimes.ssh.box.options]\nConnectTimeout = \"5\"\n\
             [runtimes.ssh.lost]\nhost = \"nowhere\"\n\
             [runtimes.ssh.moves]\nhost = \"nowhere\"\nfallback = [\"ssh:box\"]\n\
             [runtimes.double.odd.sandbox]\ntarget = \"ftp://there\"\nmanaged = false\n",
        ));
        let double = home.places.data.join("envdrivers/double");
        std::fs::create_dir_all(&double).unwrap();
        for one in std::fs::read_dir(common::double("env")).unwrap().flatten() {
            std::fs::copy(one.path(), double.join(one.file_name())).unwrap();
        }
        let beside = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../.venv/bin/python3");
        let python = std::env::var_os("HMZ_PYTHON").map_or(beside, PathBuf::from);
        // A driver of no package is run by the one on `PATH`, which a Mac has too old a one on.
        let runs = format!("exec '{}' \"$@\"", python.display());
        home.script("bin/python3", &runs);
        Self {
            bin,
            log,
            far,
            python,
            home,
        }
    }

    /// The login shell of whoever runs this: a Mac's own would have the system's `ssh` before the
    /// one here. Started for anything but one command, it says what with.
    fn shell(&self) -> String {
        let does = "[ \"$1\" = -ilc ] && exec /bin/sh -c \"$2\"\n\
                    echo \"a shell given $*\"\nexec /bin/sh \"$@\"";
        self.home.script("shell", does).display().to_string()
    }

    /// What everything started here is told of where it is.
    fn variables(&self) -> [(&str, String); 7] {
        let own = self.home.dir("own");
        [
            ("PATH", format!("{}:/usr/bin:/bin", self.bin.display())),
            ("HMZ_PYTHON", self.python.display().to_string()),
            ("PYTHONDONTWRITEBYTECODE", "1".to_owned()),
            ("SHELL", self.shell()),
            ("TMPDIR", own.clone()),
            ("XDG_RUNTIME_DIR", own.clone()),
            ("HOME", own),
        ]
    }

    fn envs(&self) -> Environments {
        let owner = Owner {
            pid: std::process::id().into(),
            started: "2026-01-01T00:00:00Z".to_owned(),
            run: None,
        };
        let places = self.home.places.clone();
        let controller = Arc::new(CogAnchorClient::new(places.clone()));
        Environments::new(places, owner, Some(controller))
    }

    fn logged(&self) -> String {
        std::fs::read_to_string(&self.log).unwrap_or_default()
    }

    /// Ends every connection made to a host so far.
    fn cuts(&self) {
        for line in self.logged().lines() {
            let pid = line.split(' ').next().unwrap().parse().unwrap();
            // Its number may be another's by now.
            if processes::is_of(pid, self.far.to_str().unwrap()) {
                // SAFETY: a plain system call.
                unsafe { libc::kill(pid, libc::SIGKILL) };
            }
        }
    }
}

impl Drop for Lab {
    fn drop(&mut self) {
        // The controller of this home, which else goes on until it has been idle for long enough.
        if let Some(pid) = common::listener(&self.home.places.coganchor_sock()) {
            // SAFETY: a plain system call.
            unsafe { libc::kill(pid as i32, libc::SIGKILL) };
        }
    }
}

async fn within<T>(does: impl Future<Output = T>) -> T {
    let said = tokio::time::timeout(PATIENCE, does).await;
    said.expect("it did not come to an end in time")
}

async fn runs(env: &Arc<dyn EnvDriver>, script: &str) -> (i32, String, String) {
    let ran = env.exec(Command::Script(script.into()), None, &[]);
    let ran = within(ran).await.unwrap();
    (ran.status, ran.stdout, ran.stderr)
}

/// Everything asked of a machine, in a workspace of it.
async fn works(lab: &Lab, env: &Arc<dyn EnvDriver>, work: &Path, target: &str) {
    assert!(env.available());
    assert!(env.hardware().cpus > 0 && env.hardware().memory > 0);
    let anchor = env.placement().wire.anchor.unwrap();
    assert_eq!(anchor.target, target);
    assert_eq!(anchor.workspace.as_deref(), work.to_str());

    let far = lab.far.to_str().unwrap();
    // By no link: that a Mac's `/tmp` is one is left out of where a program is told it is.
    let ran = runs(env, "echo $HOME; pwd -P; echo no >&2; exit 3").await;
    let whole = format!("{far}\n{}\n", work.display());
    assert_eq!(ran, (3, whole, "no\n".to_owned()));
    let argv = Command::Argv(vec!["printenv".into(), "NAMED".into()]);
    let given = [("NAMED".to_owned(), Some("x".to_owned()))];
    assert_eq!(
        within(env.exec(argv, None, &given)).await.unwrap().stdout,
        "x\n"
    );

    let whole = vec![b'x'; (1 << 20) + 5];
    env.write("a/big", &whole).await.unwrap();
    assert!(std::fs::read(work.join("a/big")).unwrap() == whole);
    assert!(env.read("a/big").await.unwrap() == whole);
    env.rename("a/big", "a/moved").await.unwrap();
    let listed = env.list("a").await.unwrap();
    let listed: Vec<_> = listed
        .iter()
        .map(|one| (&*one.name, one.kind, one.size))
        .collect();
    let size = whole.len() as u64;
    assert_eq!(listed, [("moved", EntryKind::File, size)]);
    assert_eq!(env.stat("a/moved").await.unwrap().size, size);
    for path in ["a/none", "none/none"] {
        for why in [
            env.stat(path).await.err(),
            env.list(path).await.err(),
            env.remove(path).await.err(),
        ] {
            assert_eq!(why.unwrap().kind, "EnvFileNotFound", "{path}");
        }
    }
    links(env, work).await;
    env.remove("a").await.unwrap();
    assert_eq!(
        env.read("a/moved").await.unwrap_err().kind,
        "EnvFileNotFound"
    );

    let pty = env.pty(Some(vec!["/bin/sh".into()]), 80, 24).await.unwrap();
    pty.write(b"stty size; exit 4\n").await;
    let mut said = String::new();
    while !said.contains("24 80") {
        let read = within(pty.read()).await;
        assert!(!read.is_empty(), "it ended with {said:?}");
        said.push_str(&String::from_utf8_lossy(&read));
    }
    assert_eq!(within(pty.wait()).await, 4);
    kills(env, work).await;

    assert_eq!(runs(env, "git init -q . && git add -A").await.0, 0);
    env.write("kept", b"one").await.unwrap();
    let kept = env.snapshot(None).await.unwrap();
    env.write("kept", b"two").await.unwrap();
    env.rewind(&kept, true).await.unwrap();
    assert_eq!(env.read("kept").await.unwrap(), b"one");
    let scratch = env.scratch("s").await.unwrap();
    scratch.write("in", b"it").await.unwrap();
    assert!(Path::new(scratch.workdir()).starts_with(&lab.far));
    env.destroy_scratch("s").await.unwrap();
}

/// A link that stays in the workspace is gone through, and one to nothing makes no directory.
async fn links(env: &Arc<dyn EnvDriver>, work: &Path) {
    std::os::unix::fs::symlink("a", work.join("within")).unwrap();
    env.write("within/new", b"in").await.unwrap();
    assert_eq!(std::fs::read(work.join("a/new")).unwrap(), b"in");
    std::os::unix::fs::symlink("nothing", work.join("dangling")).unwrap();
    assert!(env.subdir("dangling").await.is_err());
    assert!(!work.join("nothing").exists());
    for link in ["within", "dangling"] {
        env.remove(link).await.unwrap();
    }
}

/// Killing a terminal kills the program in its foreground, which its shell put in a group of its
/// own.
async fn kills(env: &Arc<dyn EnvDriver>, work: &Path) {
    let bash = ["bash", "--norc", "--noprofile", "-i"].map(str::to_owned);
    let pty = env.pty(Some(bash.to_vec()), 80, 24).await.unwrap();
    pty.write(b"sh -c 'echo $$ >front; exec sleep 600'\n").await;
    let front = work.join("front");
    within(async {
        while !std::fs::read_to_string(&front).is_ok_and(|one| one.ends_with('\n')) {
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    })
    .await;
    within(pty.kill()).await;
    assert_eq!(within(pty.wait()).await, 137);
    ends(&front).await;
    env.remove("front").await.unwrap();
}

/// Waits for the process whose number a file holds to be gone.
async fn ends(pid: &Path) {
    let pid = std::fs::read_to_string(pid)
        .unwrap()
        .trim()
        .parse()
        .unwrap();
    within(async {
        while processes::runs(pid) {
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
    })
    .await;
}

/// A terminal of this machine opened with no program is the login shell of whoever runs this, as
/// one that is logged in to, typed at.
async fn shell(lab: &Lab, envs: &Environments) {
    let at = PathBuf::from(lab.home.dir("here"));
    let env = envs.local(&at).await.unwrap();
    let pty = env.pty(None, 200, 24).await.unwrap();
    pty.write(b"echo \"in $(pwd) is $((40 + 2))\"; exit 5\n")
        .await;
    let mut said = String::new();
    loop {
        let read = within(pty.read()).await;
        if read.is_empty() {
            break;
        }
        said.push_str(&String::from_utf8_lossy(&read));
    }
    assert!(said.contains("a shell given -l\r\n"), "{said}");
    assert!(
        said.contains(&format!("in {} is 42", at.display())),
        "{said}"
    );
    assert_eq!(within(pty.wait()).await, 5);
    within(env.close()).await;
}

/// Its connection gone, what runs there ends with it, and what is asked later goes over another.
async fn loses(lab: &Lab, env: &Arc<dyn EnvDriver>, work: &Path) {
    // Its input ends once its start was answered: cut off before that, it never began for whoever asked.
    let long = Command::Script("cat; echo $$ >began; exec sleep 600".into());
    let cut = async {
        while !std::fs::read_to_string(work.join("began")).is_ok_and(|one| one.ends_with('\n')) {
            tokio::time::sleep(Duration::from_millis(20)).await;
        }
        lab.cuts();
    };
    let (ran, ()) = within(async { tokio::join!(env.exec(long, None, &[]), cut) }).await;
    // What the controller says of a command it lost, as the Python daemon answered it.
    assert_eq!(ran.unwrap().status, 255);
    // Which is found out by an ask, of the workspace or of the machine: the one after it is made
    // over another connection.
    if let Err(why) = within(env.read("kept")).await {
        assert_eq!(why.kind, "EnvConnectionError", "{why}");
    }
    assert_eq!(within(env.read("kept")).await.unwrap(), b"one");
    let echo = || Command::Script("echo back".into());
    if let Err(why) = within(env.exec(echo(), None, &[])).await {
        assert_eq!(why.kind, "EnvConnectionError", "{why}");
    }
    assert_eq!(runs(env, "echo back").await.1, "back\n");
    ends(&work.join("began")).await;
}

async fn refused(envs: &Environments, spec: &str) -> Failure {
    let opened = within(envs.open(spec)).await;
    opened.err().expect("it is refused")
}

async fn environments(lab: &Lab) {
    let envs = lab.envs();
    let work = PathBuf::from(lab.home.dir("far/work"));

    // One saved, under the home of whoever logs in there.
    let env = within(envs.open("ssh@box/~/work")).await.unwrap();
    works(
        lab,
        &env,
        &work,
        "ssh://me@box.example:2222?ConnectTimeout=5",
    )
    .await;
    let anchor = env.placement().wire.anchor.unwrap();
    assert_eq!(anchor.target_paths, Some(vec!["~/tools".to_owned()]));
    assert!(
        lab.logged().contains("ConnectTimeout=5"),
        "{}",
        lab.logged()
    );
    assert!(lab.logged().contains("me@box.example"), "{}", lab.logged());
    loses(lab, &env, &work).await;
    within(env.close()).await;

    // One nobody saved.
    let spec = format!("ssh@[you@other.example:22022]{}", work.display());
    let env = within(envs.open(&spec)).await.unwrap();
    works(lab, &env, &work, "ssh://you@other.example:22022").await;
    assert_eq!(env.spelled(), spec);
    within(env.close()).await;
    // Neither was brought up, so neither is taken down with what is in it.
    assert!(work.join("kept").is_file());

    let why = refused(&envs, "ssh@lost/work").await;
    assert_eq!(why.kind, "EnvUnavailable", "{why}");
    assert!(
        why.message.starts_with("there is no ssh host lost: "),
        "{why}"
    );
    let said = std::sync::Mutex::new(Vec::new());
    let told = |one: String, at: String| said.lock().unwrap().push((one, at));
    let need = Need::default();
    let moved = envs.open_for("ssh@moves/~/work", &need, &told);
    let env = within(moved).await.unwrap();
    assert_eq!(env.provider(), "box");
    let (line, at) = said.lock().unwrap().remove(0);
    assert!(line.ends_with("; using ssh:box"), "{line}");
    assert_eq!(at, "ssh@box/~/work");
    within(env.close()).await;
    // One of a target nothing reads is not reached, and nothing is run for it.
    let ran = lab.logged();
    let why = refused(&envs, "double@odd/work").await;
    assert_eq!(why.kind, "EnvConnectionError", "{why}");
    let told = "could not reach odd over the double driver: ";
    assert!(why.message.starts_with(told), "{why}");
    assert!(why.message.contains("ftp://there"), "{why}");
    assert_eq!(lab.logged(), ran);
    shell(lab, &envs).await;
    let why = refused(&envs, "ssh@[-oProxyCommand=x]/work").await;
    assert_eq!(why.kind, "Refused", "{why}");
    let told = "is not an address ssh takes in brackets";
    assert!(why.message.contains(told), "{why}");
    assert!(!lab.logged().contains("ProxyCommand"), "{}", lab.logged());
    within(envs.close()).await;
}

/// `machines.*` of the daemon, which asks the driver what it finds there.
fn checks(lab: &Lab) {
    let mut env = IsolatedEnv::new();
    // Beneath the lab, which ends the controller started here by the record that is in it.
    assert!(env.tmp.path().starts_with(lab.home.root.path()));
    env.tmp.disable_cleanup(true);
    std::fs::create_dir_all(env.settings_toml().parent().unwrap()).unwrap();
    std::fs::copy(lab.home.places.settings_toml(), env.settings_toml()).unwrap();
    let mut daemon = started_as(built().as_ref(), &env.cmd());
    daemon.arg("run").envs(lab.variables());
    daemon
        .env("HOME", env.tmp.path())
        .env("XDG_RUNTIME_DIR", env.runtime())
        .env("TMPDIR", env.tmp.path());
    let _daemon = common::DaemonGuard(daemon.spawn().unwrap());
    let until = std::time::Instant::now() + PATIENCE;
    while std::os::unix::net::UnixStream::connect(env.sock()).is_err() {
        assert!(
            std::time::Instant::now() < until,
            "the daemon did not come up"
        );
        std::thread::sleep(Duration::from_millis(20));
    }
    let mut client = RpcClient::connect(&env.sock());
    client
        .reader
        .get_ref()
        .set_read_timeout(Some(PATIENCE))
        .unwrap();
    client.hello();
    let there = client.does("machines.check", json!({"driver": "ssh", "name": "box"}));
    assert_eq!(there["reached"], true, "{there}");
    assert!(there["cpus"].as_f64().unwrap() > 0.0, "{there}");
    assert_eq!(there["home"].as_str(), lab.far.to_str());
    // A directory there by its whole path, as a client goes from the home to what is above it.
    let far = lab.far.to_str().unwrap();
    std::fs::create_dir_all(lab.far.join("work/deep")).unwrap();
    for (at, whole, holds) in [
        ("", far, "work"),
        ("~", far, "work"),
        ("~/work", &format!("{far}/work"), "deep"),
    ] {
        let there = client.does("paths.list", json!({"env": "ssh@box", "at": at}));
        assert_eq!(
            (&there["at"], &there["whole"]),
            (&json!(whole), &json!(whole))
        );
        let named = |name| json!({"name": name, "dir": true});
        assert!(
            there["entries"].as_array().unwrap().contains(&named(holds)),
            "{there}"
        );
        let up = Path::new(whole).parent().unwrap().to_str().unwrap();
        assert_eq!(there["up"], up);
        let above = client.does("paths.list", json!({"env": "ssh@box", "at": up}));
        assert_eq!(above["whole"], up);
        let from = Path::new(whole).file_name().unwrap().to_str().unwrap();
        assert!(
            above["entries"].as_array().unwrap().contains(&named(from)),
            "{above}"
        );
    }
    let there = client.does("machines.check", json!({"driver": "ssh", "name": "lost"}));
    assert_eq!(there["reached"], false, "{there}");
    let said = there["said"].as_str().unwrap();
    assert!(said.contains("Could not resolve hostname"), "{there}");
}

/// REQ-ENVDRV-008, REQ-ENVDRV-011 and REQ-COGANCHOR-001: an environment on a host reached over ssh
/// is worked in through the driver and the controller, and `machines.check` asks the same host.
#[test]
fn a_host_reached_over_ssh_is_worked_in() {
    let lab = Lab::new();
    for (name, value) in lab.variables() {
        // SAFETY: nothing else runs in this process yet.
        unsafe { std::env::set_var(name, value) };
    }
    let runtime = tokio::runtime::Runtime::new().unwrap();
    runtime.block_on(environments(&lab));
    checks(&lab);
}
