//! Black-box tests of the repositories git is started for: what it is told of this machine's
//! sign-ins by who named the repository, and those it is not started for at all.

mod common;
#[path = "repositories/depends.rs"]
mod depends;
#[path = "repositories/ids.rs"]
mod ids;
#[path = "repositories/mirrors.rs"]
mod mirrors;
#[path = "repositories/others.rs"]
mod others;
#[path = "repositories/refs.rs"]
mod refs;
mod written;

use std::cell::Cell;
use std::collections::BTreeMap;
use std::io::{BufRead, BufReader, Write};
use std::net::TcpListener;
use std::os::unix::fs::PermissionsExt;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::flows::{leaves, tasked};
use common::pythons::script;
use common::{DaemonGuard, IsolatedEnv, RpcClient, double};

/// What every git is told that reaches a repository, whoever named it.
const EVERY: [&str; 18] = [
    "SSH_AUTH_SOCK",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "GIT_SSL_CAINFO",
    "GIT_CONFIG_SYSTEM",
    "DBUS_SESSION_BUS_ADDRESS",
    "GNUPGHOME",
    "PASSWORD_STORE_DIR",
    "GH_CONFIG_DIR",
    "GIT_SSH",
];
/// The same, of those that are set to something that is there.
const HOMES: [&str; 4] = [
    "XDG_RUNTIME_DIR",
    "XDG_CACHE_HOME",
    "GIT_CONFIG_GLOBAL",
    "GIT_SSH_COMMAND",
];
/// What only GitHub is told.
const GITHUB: [&str; 2] = ["GH_TOKEN", "GITHUB_TOKEN"];
/// What answers whatever host asks: told for what the user named, and for no skill of a flow.
const ANSWERS: [&str; 7] = [
    "GH_ENTERPRISE_TOKEN",
    "GITHUB_ENTERPRISE_TOKEN",
    "GIT_ASKPASS",
    "SSH_ASKPASS",
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "XAUTHORITY",
];
/// Settings of git's own, of which there is said to be one.
const SETTINGS: [(&str, &str); 3] = [
    ("GIT_CONFIG_COUNT", "1"),
    ("GIT_CONFIG_KEY_0", "http.extraheader"),
    ("GIT_CONFIG_VALUE_0", "X-Token: token"),
];
/// Whose the commits of a backup are.
const WHOSE: [&str; 4] = [
    "GIT_AUTHOR_NAME",
    "GIT_AUTHOR_EMAIL",
    "GIT_COMMITTER_NAME",
    "GIT_COMMITTER_EMAIL",
];
/// What no git is told.
const NEVER: [&str; 12] = [
    "OF_THE_USERS_OWN",
    "AWS_SECRET_ACCESS_KEY",
    "OPENAI_API_KEY",
    "GH_HOST",
    "GCM_CREDENTIAL_STORE",
    "GIT_LFS_SKIP_SMUDGE",
    "GIT_CONFIG_KEY_1",
    "GIT_CONFIG_VALUE_1",
    "GIT_CONFIG_KEY_",
    "GIT_CONFIG_PARAMETERS",
    "GIT_DIR",
    "GIT_WORK_TREE",
];

const VERSE: &str = "format = \"0\"\ntype = \"flowverse\"\nname = \"Theirs\"\nflows = \".\"\n";

/// Humanize's own flowverse, which a daemon fetches as it starts, is nowhere. And no helper of the
/// machine's own is asked: that of a Mac is the keychain, which may wait for somebody to unlock it.
const NOWHERE: &str = "[credential]\n\thelper =\n\
                       [url \"file:///nowhere/\"]\n\tinsteadOf = https://github.com/humanfia/\n";

/// GitHub's own hosts over https, asked over ssh: with no more than that of a test's own, none can
/// be asked over https.
const BY_SSH: &str = "[url \"ssh://git@github.com/\"]\n\tinsteadOf = https://github.com/\n\
                      [url \"ssh://git@acme.ghe.com:22/\"]\n\tinsteadOf = https://acme.ghe.com/\n\
                      [url \"ssh://git@ghe.com/\"]\n\tinsteadOf = https://ghe.com/\n";

fn put(at: &Path, text: &str) {
    std::fs::create_dir_all(at.parent().unwrap()).unwrap();
    std::fs::write(at, text).unwrap();
}

fn git(at: &Path, all: &[&str]) {
    let done = Command::new("git")
        .args(["-c", "user.name=t", "-c", "user.email=t@t.test"])
        .args(["-c", "commit.gpgsign=false"])
        .args(all)
        .current_dir(at)
        .env("GIT_CONFIG_GLOBAL", "/dev/null")
        .env("GIT_CONFIG_SYSTEM", "/dev/null")
        .output()
        .unwrap();
    let why = String::from_utf8_lossy(&done.stderr);
    assert!(done.status.success(), "{all:?}: {why}");
}

fn commits(at: &Path) {
    git(at, &["init", "--quiet", "--initial-branch=main"]);
    git(at, &["add", "--all"]);
    git(at, &["commit", "--quiet", "-m", "x"]);
}

/// A flow whose one role names skills.
fn flow(at: &Path, id: &str, skills: &[String]) {
    let text = format!(
        "format = \"0\"\ntype = \"flow\"\nid = \"{id}\"\nname = \"The {id}\"\n\
         [entries.main]\nfunction = \"__init__:main\"\n"
    );
    put(&at.join("hmz.toml"), &text);
    let named = serde_json::to_string(skills).unwrap();
    let text =
        format!("from hmz.flows import Agent\n\n\nclass Worker(Agent):\n    skills = {named}\n");
    put(&at.join("roles.py"), &text);
}

/// What one git was asked, and told.
struct Told {
    asked: String,
    told: BTreeMap<String, String>,
}

struct Home {
    env: IsolatedEnv,
    given: BTreeMap<String, String>,
}

impl Home {
    fn new() -> Self {
        Self {
            env: IsolatedEnv::new(),
            given: BTreeMap::new(),
        }
    }

    fn at(&self, name: &str) -> PathBuf {
        self.env.tmp.path().canonicalize().unwrap().join(name)
    }

    /// A repository that holds a skill of its own name.
    fn skills(&self, name: &str) -> PathBuf {
        let at = self.at(name);
        let skill = at.file_name().unwrap();
        put(&at.join("skills").join(skill).join("SKILL.md"), name);
        commits(&at);
        at
    }

    /// Has each git leave what it was asked and told in a file of its own.
    fn listens(&mut self) {
        let path = std::env::var("PATH").unwrap();
        std::fs::create_dir_all(self.at("told")).unwrap();
        let says = format!(
            "(echo \"asked $*\"; env) > '{0}/.told'$$\nmv '{0}/.told'$$ '{0}/told'$$\n\
             PATH='{path}'\nexec git \"$@\"\n",
            self.at("told").display()
        );
        script(&self.at("programs/git"), &says);
        let programs = self.at("programs");
        let path = format!("{}:{path}", programs.display());
        self.given.insert("PATH".into(), path);
    }

    fn starts(&self) -> (DaemonGuard, RpcClient) {
        self.starts_by(self.env.cmd())
    }

    /// The same, with nothing else given, and what it logs in a file made new.
    fn starts_logging(&self, log: &Path) -> (DaemonGuard, RpcClient) {
        let to = std::fs::File::create(log).unwrap();
        let daemon = self.env.spawn_logging(self.env.cmd(), to.into());
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        (daemon, client)
    }

    /// The clone of the one flowverse of a name.
    fn clone_of(&self, name: &str) -> PathBuf {
        let clones = self.env.data.join("hmz/flowverses").join(name);
        let mut all = clones.join("clones").read_dir().unwrap();
        all.next().unwrap().unwrap().path()
    }

    fn starts_by(&self, command: Command) -> (DaemonGuard, RpcClient) {
        self.starts_saying(command, Stdio::null())
    }

    fn starts_saying(&self, mut command: Command, log: Stdio) -> (DaemonGuard, RpcClient) {
        for name in [&GITHUB[..], &ANSWERS, &WHOSE, &EVERY].concat() {
            command.env_remove(name);
        }
        command.envs(&self.given);
        let daemon = self.env.spawn_logging(command, log);
        let mut client = RpcClient::connect(&self.env.sock());
        assert!(client.hello().get("result").is_some());
        (daemon, client)
    }

    /// What each git was told since this was last asked, but for those of Humanize's flowverse.
    fn told(&self) -> Vec<Told> {
        let mut all = Vec::new();
        for one in std::fs::read_dir(self.at("told")).unwrap() {
            let one = one.unwrap().path();
            if !one
                .file_name()
                .unwrap()
                .to_str()
                .unwrap()
                .starts_with("told")
            {
                continue;
            }
            let said = std::fs::read_to_string(&one).unwrap();
            std::fs::remove_file(&one).unwrap();
            let (asked, told) = said.split_once('\n').unwrap();
            let told = told.lines().filter_map(|line| line.split_once('='));
            let told = told.map(|(name, value)| (name.to_owned(), value.to_owned()));
            if !asked.contains("humanfia/flowverse") {
                all.push(Told {
                    asked: asked["asked ".len()..].to_owned(),
                    told: told.collect(),
                });
            }
        }
        all
    }

    /// Asks for a flow of a flowverse in a directory to be installed, whose one role names skills.
    fn installs(&self, client: &mut RpcClient, id: &str, skills: &[String]) -> Value {
        let verse = self.at("theirs");
        if !verse.exists() {
            put(&verse.join("hmz.toml"), VERSE);
            client.does("flowverses.add", json!({ "url": verse }));
        }
        flow(&verse.join(id), id, skills);
        let flow = format!("@theirs/{id}");
        client.call("flowverses.install", json!({ "flow": flow }))
    }

    /// Runs an epic of a flow that is not installed, whose one role names skills, to its end.
    fn runs(&self, client: &mut RpcClient, skills: &[String]) -> Value {
        self.hears(client, skills).pop().unwrap()
    }

    /// The same, and answers all that is told of it.
    fn hears(&self, client: &mut RpcClient, skills: &[String]) -> Vec<Value> {
        let workspace = self.env.workspace.to_string_lossy().into_owned();
        let sub = client.does("epic.attach", json!({ "workspace": workspace }))["sub"].clone();
        let start = tasked(&self.env, &sub, "return");
        let at = self.env.workspace.join("tasked/spec.json");
        let mut spec: Value = serde_json::from_slice(&std::fs::read(&at).unwrap()).unwrap();
        spec["agents"][0]["skills"] = json!(skills);
        std::fs::write(at, spec.to_string()).unwrap();
        client.does("epic.start", start);
        let until = Instant::now() + Duration::from_secs(30);
        let mut told = Vec::<Value>::new();
        while told.last().is_none_or(|one| one["type"] != "ended") {
            assert!(Instant::now() < until, "it does not end: {told:?}");
            let message = client.next().map(|said| said["params"]["message"].clone());
            told.extend(message);
        }
        leaves(&self.env, client);
        told
    }
}

/// Whether a git is told where the large files of a repository are, which is of GitHub's alone: with
/// [`BY_SSH`] the repository itself, as nothing below it is one over ssh. That a git is asked where
/// its user's settings lead a URL is told to no host.
fn is_led(one: &Told, host: &str, at: &str, is_github: bool) -> bool {
    let asked = &one.asked;
    if asked.contains(" --get-url ") {
        return is_github && !asked.contains("lfs.url");
    }
    let host = match host {
        "https://acme.ghe.com" => "ssh://git@acme.ghe.com:22",
        _ => "ssh://git@github.com",
    };
    let led = format!(" -c lfs.url={host}{at} ");
    asked.contains(&led) == is_github && asked.contains("lfs.url") == is_github
}

/// What a git was told that is not what it should be, or was not.
fn wrong(one: &Told, given: &BTreeMap<String, String>, may: &[&[&str]]) -> Vec<String> {
    let may = may.concat();
    // The daemon adds to its own.
    let given = given.iter().filter(|(name, _)| *name != "PATH");
    let is_wrong = |(name, value): &(&String, &String)| match may.contains(&name.as_str()) {
        true => one.told.get(*name) != Some(value),
        false => one.told.contains_key(*name),
    };
    let wrong = given.filter(is_wrong);
    wrong.map(|(name, _)| name.clone()).collect()
}

/// `effects.yaml`, `env.read`, REQ-DAEMON-052 and REQ-DAEMON-053: each git is told
/// every variable by which it reaches a host and finds a sign-in of the user's; but for a skill a
/// flow names, nothing that answers whatever host asks, and GitHub's tokens where GitHub is asked.
#[test]
fn a_git_is_told_by_who_named_its_repository() {
    let mut home = Home::new();
    home.listens();
    let settings = SETTINGS.map(|(name, _)| name);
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
    let set = |name: &str, at: &Path| (name.to_owned(), at.display().to_string());
    home.given.extend([
        set("GIT_SSH_COMMAND", &home.at("ssh")),
        set("GIT_CONFIG_GLOBAL", &home.at("gitconfig")),
        set("XDG_CACHE_HOME", &home.at("cache")),
        set("XDG_RUNTIME_DIR", home.env.runtime()),
    ]);
    let (_daemon, mut client) = home.starts();

    // What the user names is told all of it, and so is what looks at a clone of it.
    let named = home.at("named");
    put(&named.join("hmz.toml"), VERSE);
    flow(&named.join("x"), "x", &[]);
    commits(&named);
    let url = format!("git+ssh://git@host.example{}", named.display());
    client.does("flowverses.add", json!({ "url": url, "name": "named" }));
    client.does("flowverses.fetch", json!({ "name": "named" }));
    client.does("flowverses.install", json!({ "flow": "@named/x" }));
    let told = home.told();
    for asked in ["clone --depth", " fetch "] {
        assert!(told.iter().any(|one| one.asked.contains(asked)), "{asked}");
    }
    for one in told {
        let wrong = wrong(
            &one,
            &home.given,
            &[&EVERY, &HOMES, &GITHUB, &ANSWERS, &settings],
        );
        assert_eq!(wrong, [""; 0], "git {}", one.asked);
    }

    // What the author of a flow names is told by its host.
    let hosts = [
        ("skills-elsewhere", "ssh://git@host.example", false),
        ("skills-github", "https://github.com", true),
        ("skills-company", "https://acme.ghe.com", true),
        ("skills-parent", "https://ghe.com", false),
        // What signs in to these is a key, and what is stored apart may be at any host.
        ("skills-key", "ssh://git@github.com", false),
        ("skills-port", "ssh://git@acme.ghe.com:22", false),
        ("skills-short", "git@GitHub.com:", false),
        ("skills-like", "ssh://git@github.com.example", false),
        ("skills-ghe", "ssh://git@notghe.com", false),
        ("skills-login", "ssh://github.com@host.example", false),
        ("skills-file", "file://", false),
        ("skills-path", "", false),
    ];
    let checks = |of: &str, asks: &[&str]| {
        let told = home.told();
        for (name, host, is_github) in hosts {
            let name = format!("{of}{name}");
            let at = home.at(&name).display().to_string();
            let all = told.iter().filter(|one| one.asked.contains(&name));
            let all: Vec<_> = all.collect();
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
        }
    };
    let urls = |of: &str| {
        let one = |(name, host, _): (&str, &str, bool)| {
            let name = format!("{of}{name}");
            format!("{host}{}#{name}", home.skills(&name).display())
        };
        hosts.map(one).to_vec()
    };
    // Those of a repository not here yet, and then.
    let asks: [(&str, &[&str]); 2] = [("one", &[" clone "]), ("two", &[" fetch ", " reset "])];
    let skills = urls("installed-");
    for (id, asks) in asks {
        let said = home.installs(&mut client, id, &skills);
        assert!(said.get("result").is_some(), "{said}");
        checks("installed-", asks);
    }
    // The same as a flow that is not installed starts.
    let skills = urls("started-");
    for (_, asks) in asks {
        let ended = home.runs(&mut client, &skills);
        assert_eq!(ended["how"], "done", "{ended}");
        checks("started-", asks);
    }
}

/// A proxy named in small letters alone is asked.
#[test]
fn a_proxy_in_small_letters_is_asked() {
    let mut home = Home::new();
    let proxy = TcpListener::bind("127.0.0.1:0").unwrap();
    let at = proxy.local_addr().unwrap();
    home.given
        .insert("https_proxy".into(), format!("http://{at}"));
    home.given.insert("no_proxy".into(), "none.example".into());
    let asked = std::thread::spawn(move || {
        let (mut one, _) = proxy.accept().unwrap();
        let mut line = String::new();
        BufReader::new(&one).read_line(&mut line).unwrap();
        let _ = one.write_all(b"HTTP/1.1 502 Bad Gateway\r\nContent-Length: 0\r\n\r\n");
        line
    });
    let (_daemon, mut client) = home.starts();
    let url = "git+https://host.example/verse";
    let said = client.call("flowverses.add", json!({ "url": url }));
    assert_eq!(said["error"]["code"], 400, "{said}");
    let asked = asked.join().unwrap();
    assert!(asked.starts_with("CONNECT host.example:443 "), "{asked}");
}

/// The double of a host of repositories, which lets in whoever says the password `token`.
struct Host {
    process: Child,
    /// Where it is over https.
    at: String,
    /// Where it is over http and over git's own protocol, with what lets in whoever comes.
    plain: String,
    own: String,
    /// Where the certificate it proves itself by is.
    certificate: PathBuf,
    /// Each sign-in it was sent.
    heard: PathBuf,
    /// How many bytes of that were read. It writes on meanwhile, so nothing is taken out of there.
    read: Cell<usize>,
}

impl Drop for Host {
    fn drop(&mut self) {
        let _ = self.process.kill();
        let _ = self.process.wait();
    }
}

impl Host {
    /// One that has every repository under `srv`.
    fn of(home: &Home) -> Self {
        Self::under(home, "srv")
    }

    /// One that has every repository under a directory. All of one home prove themselves by one
    /// certificate.
    fn under(home: &Home, root: &str) -> Self {
        let heard = home.at(&format!("heard-by-{root}"));
        let [root, certificate, key] = [root, "cert", "key"].map(|at| home.at(at));
        if !certificate.exists() {
            let made = Command::new("openssl")
                .args([
                    "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                ])
                .args(["-subj", "/CN=127.0.0.1", "-addext"])
                .args(["subjectAltName=IP:127.0.0.1", "-out"])
                .args([certificate.as_os_str(), "-keyout".as_ref(), key.as_os_str()])
                .output()
                .unwrap();
            assert!(made.status.success(), "{made:?}");
        }
        std::fs::write(&heard, "").unwrap();
        let mut process = Command::new("python3")
            .arg(double("repositories").join("host.py"))
            .args([&root, &certificate, &key, &heard])
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let mut said = String::new();
        let mut says = BufReader::new(process.stdout.take().unwrap());
        says.read_line(&mut said).unwrap();
        let ports: Vec<&str> = said.split_whitespace().collect();
        let [secure, plain, own] = ports[..] else {
            panic!("{said}");
        };
        Self {
            at: format!("https://127.0.0.1:{secure}"),
            plain: format!("http://token:token@127.0.0.1:{plain}"),
            own: format!("git://127.0.0.1:{own}"),
            process,
            certificate,
            heard,
            read: Cell::new(0),
        }
    }

    /// Has git ask it what is asked of another host.
    fn stands_for(&self, host: &str) -> String {
        sends(&self.at, host)
    }

    /// Has git trust it, by a variable of its own alone.
    fn trusted(&self) -> (String, String) {
        let at = self.certificate.display();
        ("GIT_SSL_CAINFO".to_owned(), at.to_string())
    }

    /// Each sign-in it was sent since what it heard was last asked.
    fn heard(&self) -> Vec<String> {
        self.hears().0
    }

    /// The same, and what it was asked for: `<scheme> <path>`.
    fn hears(&self) -> (Vec<String>, Vec<String>) {
        let all = std::fs::read_to_string(&self.heard).unwrap();
        // The last may be half written.
        let whole = all.rfind('\n').map_or(0, |at| at + 1);
        let said = &all[self.read.replace(whole)..whole];
        let (mut signs, mut asked) = (Vec::new(), Vec::new());
        for line in said.lines() {
            match line.strip_prefix("asked ") {
                Some(what) => asked.push(what.to_owned()),
                None => signs.push(line.to_owned()),
            }
        }
        (signs, asked)
    }
}

/// A user's settings that have git ask at another address what is asked of a host over https.
fn sends(to: &str, host: &str) -> String {
    format!("[url \"{to}/\"]\n\tinsteadOf = https://{host}/\n")
}

/// A ref to something by its URL.
fn refers(at: &Path, of: &str, url: &str) {
    let to = format!("format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"{of}\"\nurl = \"{url}\"\n");
    put(&at.join("hmz.toml"), &to);
}

/// An env driver that is never started.
fn driver(at: &Path, id: &str) {
    let text = format!(
        "format = \"1\"\ntype = \"env-driver\"\nid = \"{id}\"\nname = \"The {id}\"\n\
         [exec]\ncommand = [\"x\"]\n"
    );
    put(&at.join("hmz.toml"), &text);
}

/// REQ-DAEMON-053 (A server that asks for a password): nothing the user has that answers any
/// question answers a host that only a flow names, while it does one the user named.
#[test]
fn req_daemon_053_a_server_a_flow_names_gets_no_password() {
    let mut home = Home::new();
    home.skills("srv/skills");
    let verse = home.at("srv/verse");
    put(&verse.join("hmz.toml"), VERSE);
    commits(&verse);
    let host = Host::of(&home);
    std::fs::create_dir(home.at("asked")).unwrap();
    // Whatever it is asked, it says the same.
    let says = |name: &str| {
        let marks = home.at("asked").join(name);
        let says = format!("echo x >> '{}'\necho token\n", marks.display());
        script(&home.at(name), &says);
        home.at(name).display().to_string()
    };
    let configured = says("configured");
    let given = [
        ("GIT_ASKPASS", says("given")),
        ("SSH_ASKPASS", says("of-ssh")),
        ("GH_TOKEN", "token".into()),
        ("GITHUB_TOKEN", "token".into()),
        ("GH_ENTERPRISE_TOKEN", "token".into()),
        ("GITHUB_ENTERPRISE_TOKEN", "token".into()),
    ];
    let set = SETTINGS.map(|(name, value)| (name, value.to_owned()));
    let stands = format!("{NOWHERE}{}", host.stands_for("elsewhere.example"));
    let url = "https://elsewhere.example/skills#skills".to_owned();
    let skills = std::slice::from_ref(&url);
    put(
        &home.env.config.join("git/config"),
        &format!("{stands}[core]\n\taskPass = {configured}\n"),
    );
    // By all of them, by the next that is asked where the first is not set, and by git's own
    // settings alone.
    let all = [&given[..], &set].concat();
    for (at, given) in [&all[..], &all[1..], &[]].into_iter().enumerate() {
        let given = given
            .iter()
            .map(|(name, value)| ((*name).to_owned(), value.clone()));
        home.given = given.chain([host.trusted()]).collect();
        let (mut daemon, mut client) = home.starts();
        let said = home.installs(&mut client, &format!("x{at}"), skills);
        assert_eq!(said["error"]["code"], 400, "{at}: {said}");
        let ended = home.runs(&mut client, skills);
        assert_ne!(ended["how"], "done", "{at}: {ended}");
        assert_eq!(host.heard(), [""; 0], "{at}");
        let asked = std::fs::read_dir(home.at("asked")).unwrap().count();
        assert_eq!(asked, 0, "{at}: a program was asked for a password");

        let named = "git+https://elsewhere.example/verse";
        client.does("flowverses.add", json!({ "url": named, "name": "named" }));
        let heard = host.heard();
        assert!(heard.contains(&"Basic dG9rZW46dG9rZW4=".to_owned()), "{at}");
        assert_eq!(heard.contains(&"token".to_owned()), at < 2);
        client.does("flowverses.remove", json!({ "name": "named" }));
        std::fs::remove_dir_all(home.at("asked")).unwrap();
        std::fs::create_dir(home.at("asked")).unwrap();
        daemon.kill();
    }
}

/// REQ-DAEMON-053 (A private repository on GitHub): a helper that signs in by GitHub's token does
/// so for a skill on GitHub, and has none to give anybody else.
#[test]
fn req_daemon_053_a_private_skill_on_github_is_fetched_by_its_token() {
    for name in ["GH_TOKEN", "GH_ENTERPRISE_TOKEN"] {
        let mut home = Home::new();
        home.skills("srv/me/private");
        let host = Host::of(&home);
        let says = "echo username=x\n\
                    echo \"password=$GH_TOKEN$GH_ENTERPRISE_TOKEN\"\n";
        script(&home.at("helper"), says);
        let settings = format!(
            "{NOWHERE}{}{}[credential]\n\thelper = {}\n",
            host.stands_for("github.com"),
            host.stands_for("github.company.example"),
            home.at("helper").display()
        );
        put(&home.env.config.join("git/config"), &settings);
        home.given = BTreeMap::from([(name.to_owned(), "token".to_owned()), host.trusted()]);
        let (_daemon, mut client) = home.starts();
        let theirs = ["https://github.company.example/me/private#private".to_owned()];
        let said = home.installs(&mut client, "theirs", &theirs);
        assert_eq!(said["error"]["code"], 400, "{name}: {said}");
        let is_told = |host: &Host| host.heard().contains(&"Basic eDp0b2tlbg==".to_owned());
        assert!(!is_told(&host), "another host was told {name}");
        let ours = ["https://github.com/me/private#private".to_owned()];
        let said = home.installs(&mut client, "ours", &ours);
        let installed = home.env.data.join("hmz/flowverses/theirs/installed/ours");
        let is_there = installed.join("skills/private/SKILL.md").is_file();
        let is_githubs = name == "GH_TOKEN";
        assert_eq!(
            (is_there, is_told(&host)),
            (is_githubs, is_githubs),
            "{said}"
        );
        if is_githubs {
            assert_eq!(home.runs(&mut client, &ours)["how"], "done");
        }
    }
}

/// REQ-DAEMON-047 (A skill over plain http): a flow that names a skill by a scheme nothing protects
/// is neither installed nor started, and no git is started for it.
#[test]
fn req_daemon_047_a_skill_over_a_connection_nothing_protects_is_refused() {
    let mut home = Home::new();
    home.listens();
    let host = TcpListener::bind("127.0.0.1:0").unwrap();
    host.set_nonblocking(true).unwrap();
    let at = host.local_addr().unwrap();
    let (_daemon, mut client) = home.starts();
    let mark = home.at("mark");
    let all = [
        (format!("http://me:key@{at}/skills#one"), "http"),
        (format!("HTTP://{at}/skills"), "http"),
        (format!("git://{at}/skills#one"), "git"),
        (format!("ftp://{at}/skills#one"), "ftp"),
        (format!("git+https://{at}/skills#one"), "git+https"),
        (format!("https::http://{at}/skills#one"), "https::"),
        (format!("ext::touch {}#one", mark.display()), "ext::"),
    ];
    for (number, (url, scheme)) in all.into_iter().enumerate() {
        let skills = [url];
        let refused =
            format!("{scheme} is refused, as nothing protects it on the way: https, ssh or file");
        let said = home.installs(&mut client, &format!("x{number}"), &skills);
        assert_eq!(said["error"]["code"], 400, "{said}");
        let why = said["error"]["message"].as_str().unwrap();
        assert!(why.contains(&refused) && !why.contains("me:key"), "{why}");
        let ended = home.runs(&mut client, &skills);
        // What the double of a flow does not repeat is why; `flow::skills` holds that.
        assert_eq!(ended["how"], "failed", "{ended}");
        assert!(!ended.to_string().contains("me:key"), "{ended}");
        for one in home.told() {
            let is_fetching = ["clone", "fetch"].map(|ask| one.asked.contains(ask));
            assert_eq!(is_fetching, [false; 2], "git {}", one.asked);
        }
    }
    let nobody = host.accept().unwrap_err().kind();
    assert_eq!(nobody, std::io::ErrorKind::WouldBlock);
    assert!(!mark.exists());
}

/// REQ-DAEMON-047 (A skill over plain http): the skills a role type sets are fetched as the flow is
/// installed, or refused then; what the flow's parameters call so is no skill of a role,
/// and what a role sets by the name before is told in the log, with the name to write.
#[test]
fn req_daemon_047_the_skills_of_roles_alone_are_fetched_as_a_flow_is_installed() {
    let home = Home::new();
    let url = |name: &str| {
        let at = home.skills(&format!("srv/{name}"));
        let skill = at.file_name().unwrap().to_str().unwrap();
        format!("file://{}#{skill}", at.display())
    };
    let [one, two, three, other] = ["one", "two", "three", "others/one"].map(url);
    let whole = one.strip_suffix("#one").unwrap().to_owned();
    let log = home.at("log");
    let to = std::fs::File::create(&log).unwrap();
    let (_daemon, mut client) = home.starts_saying(home.env.cmd(), to.into());
    // The flowverse is added with the first flow of it.
    home.installs(&mut client, "first", &[]);
    let mut installs = |id: &str, source: &str| {
        put(&home.at("theirs").join(id).join("__init__.py"), source);
        home.installs(&mut client, id, &[])
    };
    let head = "from typing import ClassVar\nfrom hmz.flows import Agent, FlowParams\n";
    let all = [
        (
            "plain",
            format!("class A(Agent):\n    skills = ('{one}',)\n"),
            vec![(&one, "one")],
        ),
        (
            "typed",
            format!(
                "class A(Agent):\n    skills: ClassVar[tuple[str, ...]] = (\n        '{one}',\n    )\n"
            ),
            vec![(&one, "one")],
        ),
        (
            "before",
            format!("class A(Agent):\n    _skills = ('{one}',)\n    _permission = None\n"),
            vec![],
        ),
        (
            "inherited",
            format!(
                "class Base:\n    skills = ('{one}',)\nclass A(Base, Agent):\n    pass\n\
                 class B(A):\n    skills = ('{two}',)\n\
                 class C(Agent):\n    skills = ('{three}',)\n"
            ),
            vec![(&one, "one"), (&two, "two"), (&three, "three")],
        ),
        (
            "shared",
            format!(
                "class A(Agent):\n    skills = ('{whole}',)\n\
                 class B(Agent):\n    skills = ('{one}', '{other}')\n"
            ),
            // The flow has room for one of a name: that of another repository is fetched as it runs.
            vec![(&whole, "one"), (&one, "one")],
        ),
        (
            "params",
            "class Params(FlowParams):\n    skills: str = 'http://host.example/skills#one'\n\
             class More(Params):\n    skills: str = 'http://host.example/skills#two'\n"
                .to_owned(),
            vec![],
        ),
    ];
    for (id, source, urls) in all {
        let said = installs(id, &format!("{head}{source}"));
        let brought = urls
            .iter()
            .map(|(url, name)| ((*url).clone(), json!([name])));
        let expected = Value::Object(brought.collect());
        assert_eq!(
            said["result"]["touched"][0]["skills"], expected,
            "{id}: {said}"
        );
        let at = home.env.data.join("hmz/flowverses/theirs/installed");
        for (url, name) in &urls {
            let card = at.join(id).join("skills").join(name).join("SKILL.md");
            let says = std::fs::read_to_string(card).unwrap();
            assert_eq!(says, format!("srv/{name}"), "{id}: {url}");
        }
    }
    let told = std::fs::read_to_string(&log).unwrap();
    let told: Vec<&str> = told.lines().filter(|line| line.contains("read:")).collect();
    let says = |old: &str, new: &str| {
        format!(
            "hmz-daemon: @theirs/before current: '__init__.py' sets {old}, which is no longer \
             read: name it {new}"
        )
    };
    let expected = [says("_skills", "skills"), says("_permission", "permission")];
    assert_eq!(told, expected);
    let source = "class A(Agent):\n    skills = ('http://host.example/skills#one',)\n";
    let said = installs("refused", &format!("{head}{source}"));
    assert_eq!(said["error"]["code"], 400, "{said}");
    let why = said["error"]["message"].as_str().unwrap();
    assert!(why.contains("http is refused"), "{why}");
}

/// Every file at or under a path that says something and that others of this machine may read: they
/// go into no directory that is not open to them.
fn shown_to_others(at: &Path, says: &str) -> Vec<PathBuf> {
    let opens = |one: &walkdir::DirEntry| {
        let needs = if one.file_type().is_dir() {
            0o011
        } else {
            0o044
        };
        one.path().symlink_metadata().unwrap().permissions().mode() & needs != 0
    };
    let all = walkdir::WalkDir::new(at).into_iter().filter_entry(opens);
    let files = all.flatten().filter(|one| one.file_type().is_file());
    let holds = |at: &PathBuf| {
        let held = std::fs::read(at).unwrap();
        held.windows(says.len()).any(|one| one == says.as_bytes())
    };
    files
        .map(walkdir::DirEntry::into_path)
        .filter(holds)
        .collect()
}

/// `effects.yaml`, `filesystem.write`: how a user signs in to a repository, which its URL may say,
/// is kept where nobody else of this machine reads it, in a home others may look into: of a
/// flowverse, of what it refers to, of a skill a flow names and of a driver. What an earlier release
/// left open is closed once it is fetched or installed again.
#[test]
fn what_signs_a_url_is_read_by_nobody_else() {
    const SECRET: &str = "s3cret-token";
    let home = Home::new();
    let signed = format!("https://user:{SECRET}@private.example/");
    let here = format!("file://{}/", home.at("srv").display());
    let sends = format!("[url \"{here}\"]\n\tinsteadOf = {signed}\n");
    put(
        &home.env.config.join("git/config"),
        &format!("{NOWHERE}{sends}"),
    );
    home.skills("srv/skills");
    let skill = format!("{signed}skills#skills");
    let (verse, pinned) = (home.at("srv/verse"), home.at("srv/y"));
    flow(&pinned, "y", &[skill]);
    commits(&pinned);
    git(&pinned, &["tag", "v1.0.0"]);
    let driver = home.at("srv/one");
    self::driver(&driver, "one");
    commits(&driver);
    git(&driver, &["tag", "v1.0.0"]);
    put(&verse.join("hmz.toml"), VERSE);
    refers(&verse.join("y"), "flow", &format!("git+{signed}y"));
    refers(
        &verse.join("one"),
        "env-driver",
        &format!("git+{signed}one"),
    );
    commits(&verse);

    let homes = ["config", "data", "state", "cache"].map(|one| home.at(one).join("hmz"));
    for at in &homes {
        std::fs::create_dir_all(at).unwrap();
        std::fs::set_permissions(at, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    let mut command = home.env.cmd();
    // SAFETY: one async-signal-safe call between the fork and the exec.
    unsafe {
        command.pre_exec(|| {
            libc::umask(0o022);
            Ok(())
        });
    }
    let (_daemon, mut client) = home.starts_by(command);
    let is_hidden = |after: &str| {
        let all = homes.iter().flat_map(|at| shown_to_others(at, SECRET));
        let shown: Vec<_> = all.collect();
        assert!(shown.is_empty(), "after {after}: {shown:?}");
    };
    let url = format!("git+{signed}verse");
    client.does("flowverses.add", json!({ "url": url, "name": "named" }));
    is_hidden("it was added");
    let listed = client.does("flowverses.get", json!({ "name": "named" }));
    assert!(listed.to_string().contains("v1.0.0"), "{listed}");
    is_hidden("it was listed");
    client.does("flowverses.install", json!({ "flow": "@named/y" }));
    is_hidden("a flow of it was installed");

    for source in [format!("git+{signed}one"), "@named/one".to_owned()] {
        client.does("envdrivers.install", json!({ "source": source }));
        is_hidden("a driver was installed");
    }

    let opens = |at: &Path| {
        std::fs::set_permissions(at, std::fs::Permissions::from_mode(0o755)).unwrap();
        assert!(!shown_to_others(at, SECRET).is_empty());
    };
    let kept = home.env.data.join("hmz/flowverses/named");
    let installed = kept.join("installed/y");
    opens(&installed);
    client.does("flowverses.install", json!({ "flow": "@named/y" }));
    is_hidden("the flow was installed again");
    for at in [
        home.clone_of("named"),
        installed,
        kept.join("envdrivers/one"),
    ] {
        opens(&at);
    }
    client.does("flowverses.fetch", json!({ "name": "named" }));
    is_hidden("it was fetched again");
}

/// `effects.yaml`, `subprocess`: git runs no hook for what is fetched, though
/// the user's git looks for hooks among the files of the repository it is in.
#[test]
fn no_hook_a_fetched_repository_holds_is_run() {
    let home = Home::new();
    let ran = home.at("ran");
    let hooks = [
        "post-checkout",
        "post-index-change",
        "reference-transaction",
        "post-merge",
        "fsmonitor",
    ];
    let holds = |at: &Path| {
        for name in hooks {
            let says = format!("echo {name} >> '{}'\n", ran.display());
            script(&at.join(".hooks").join(name), &says);
        }
        commits(at);
    };
    let (verse, pinned) = (home.at("verse"), home.at("y"));
    put(&verse.join("hmz.toml"), VERSE);
    flow(&verse.join("x"), "x", &[]);
    flow(&pinned, "y", &[]);
    let url = format!("git+file://{}@main", pinned.display());
    refers(&verse.join("y"), "flow", &url);
    let skills = home.at("skills");
    put(&skills.join("skills/one/SKILL.md"), "one");
    for at in [&verse, &pinned, &skills] {
        holds(at);
    }
    let settings = home.env.config.join("git/config");
    let looks = "[core]\n\thooksPath = .hooks\n\tfsmonitor = .hooks/fsmonitor\n";
    put(&settings, &format!("{NOWHERE}{looks}"));

    // The user's own git runs them.
    let done = Command::new("git")
        .args(["clone", "--quiet"])
        .args([&skills, &home.at("mine")])
        .env("GIT_CONFIG_GLOBAL", &settings)
        .output()
        .unwrap();
    assert!(done.status.success(), "{done:?}");
    let theirs = std::fs::read_to_string(&ran).unwrap();
    assert!(theirs.contains("post-checkout"), "{theirs}");
    std::fs::remove_file(&ran).unwrap();

    let (_daemon, mut client) = home.starts();
    let is_run = |after: &str| {
        let ran = std::fs::read_to_string(&ran).unwrap_or_default();
        assert_eq!(ran, "", "after {after}");
    };
    let named = json!({ "name": "named" });
    let url = format!("git+file://{}", verse.display());
    client.does("flowverses.add", json!({ "url": url, "name": "named" }));
    is_run("a flowverse was added");
    let skill = [format!("file://{}#one", skills.display())];
    // Not here yet, and then with something new.
    for round in ["one", "two"] {
        client.does("flowverses.fetch", named.clone());
        is_run("a flowverse was fetched");
        for id in ["x", "y"] {
            let flow = format!("@named/{id}");
            client.does("flowverses.install", json!({ "flow": flow }));
            is_run("a flow was installed");
        }
        let said = home.installs(&mut client, round, &skill);
        assert!(said.get("result").is_some(), "{said}");
        is_run("a skill was installed");
        assert_eq!(home.runs(&mut client, &skill)["how"], "done");
        is_run("a skill was brought");
        for at in [&verse, &pinned, &skills] {
            put(&at.join("new"), round);
            commits(at);
        }
    }
}

/// Waits until something is so.
fn waits(what: &str, is_so: &dyn Fn() -> bool) {
    let until = Instant::now() + Duration::from_secs(20);
    while !is_so() {
        assert!(Instant::now() < until, "{what}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// The commit a repository is at.
fn head(at: &Path) -> String {
    let mut asks = Command::new("git");
    let done = asks.arg("-C").arg(at).args(["rev-parse", "HEAD"]).output();
    String::from_utf8(done.unwrap().stdout).unwrap()
}

/// REQ-DAEMON-045: a flowverse nobody edited is fetched as the daemon
/// starts, also after a start that could not reach it, for a user whose git keeps no log. One that
/// somebody committed to is left to them, and that is logged.
#[test]
fn req_daemon_045_a_flowverse_is_fetched_again_after_a_start_that_did_not_reach_it() {
    let home = Home::new();
    let settings = home.env.config.join("git/config");
    let keeps_none = "[core]\n\tlogAllRefUpdates = false\n";
    put(&settings, &format!("{NOWHERE}{keeps_none}"));
    let (verse, away) = (home.at("srv/verse"), home.at("away"));
    let offers = |text: &str| {
        put(&verse.join("hmz.toml"), &format!("{VERSE}# {text}\n"));
        commits(&verse);
    };
    offers("one");
    let log = home.at("log");
    let starts = || home.starts_logging(&log);
    let (daemon, mut client) = starts();
    let url = format!("git+file://{}", verse.display());
    let added = client.does("flowverses.add", json!({ "url": url, "name": "named" }));
    let is_edited = |said: &Value| {
        let mut all = said["verses"].as_array().unwrap().iter();
        all.find(|one| one["name"] == "named").unwrap()["edited"] == true
    };
    assert!(!is_edited(&added));
    drop(daemon);
    let clone = &home.clone_of("named");
    let is_there = || head(clone) == head(&verse);

    offers("two");
    let (daemon, _) = starts();
    waits("it is not fetched as the daemon starts", &is_there);
    drop(daemon);

    std::fs::rename(&verse, &away).unwrap();
    let (daemon, _) = starts();
    let fetched = clone.join(".git/FETCH_HEAD");
    waits("it is not looked for", &|| {
        std::fs::read(&fetched).unwrap().is_empty()
    });
    drop(daemon);
    std::fs::rename(&away, &verse).unwrap();

    offers("three");
    let (daemon, _) = starts();
    waits("it is never fetched again", &is_there);
    drop(daemon);

    put(&clone.join("mine"), "mine");
    commits(clone);
    let own = head(clone);
    offers("four");
    let (_daemon, _) = starts();
    let told = || std::fs::read_to_string(&log).unwrap();
    waits("nothing is said of it", &|| {
        told().contains("named is not fetched")
    });
    assert_eq!(head(clone), own);
}

/// A home with a flowverse of a repository, `srv/verse`, fetched while a daemon was there.
fn with_a_flowverse() -> (Home, PathBuf) {
    let home = Home::new();
    put(&home.env.config.join("git/config"), NOWHERE);
    let verse = home.at("srv/verse");
    put(&verse.join("hmz.toml"), VERSE);
    put(&verse.join(".gitignore"), "*.own\n");
    commits(&verse);
    let (_daemon, mut client) = home.starts();
    let url = format!("git+file://{}", verse.display());
    client.does("flowverses.add", json!({ "url": url, "name": "named" }));
    (home, verse)
}

/// REQ-DAEMON-045 (A flowverse somebody edited): a file somebody added to one is as they left it
/// once the daemon has started, though its repository has one there by now, and that is logged. One
/// that its repository ignores keeps nothing else from being fetched.
#[test]
fn req_daemon_045_a_file_somebody_added_to_a_flowverse_stays() {
    let (home, verse) = with_a_flowverse();
    let (clone, log) = (home.clone_of("named"), home.at("log"));
    let reads = |at: &Path| std::fs::read_to_string(at).unwrap_or_default();
    let is_there = || head(&clone) == head(&verse);
    let offers = |name: &str| {
        put(&verse.join(name), "theirs");
        git(&verse, &["add", "--force", name]);
        git(&verse, &["commit", "--quiet", "-m", "x"]);
    };
    for (name, says) in [
        ("mine/hmz.toml", "named is not fetched"),
        ("mine.own", "named was not fetched"),
    ] {
        put(&clone.join(name), "mine");
        if name.ends_with(".own") {
            offers("another");
            let (_daemon, _) = home.starts_logging(&log);
            waits("one that is ignored keeps all away", &is_there);
        }
        offers(name);
        let (_daemon, mut client) = home.starts_logging(&log);
        waits("nothing is said of it", &|| reads(&log).contains(says));
        assert_eq!(reads(&clone.join(name)), "mine");
        assert!(!is_there());
        // Whoever asks for it has what its repository says.
        client.does("flowverses.fetch", json!({ "name": "named" }));
        assert_eq!(reads(&clone.join(name)), "theirs");
    }
}

/// REQ-DAEMON-045: a flowverse in which a git was killed is fetched again as the daemon starts, and
/// where it is asked for, once no git can hold what that one left locked; while one may, that is
/// logged.
#[test]
fn req_daemon_045_a_lock_left_in_a_flowverse_is_got_over() {
    let (home, verse) = with_a_flowverse();
    let (clone, log) = (home.clone_of("named"), home.at("log"));
    let is_there = || head(&clone) == head(&verse);
    for name in ["shallow.lock", "index.lock"] {
        let at = clone.join(".git").join(name);
        for is_asked in [false, true] {
            put(&verse.join("new"), &format!("{name} {is_asked}"));
            commits(&verse);
            let lock = std::fs::File::create(&at).unwrap();
            let (daemon, mut client) = home.starts_logging(&log);
            waits("nothing is said of it", &|| {
                let said = std::fs::read_to_string(&log).unwrap();
                said.contains("named was not fetched") && said.contains(name)
            });
            assert!(at.exists() && !is_there(), "{name}");
            let old = std::time::SystemTime::now() - Duration::from_secs(2 * 3600);
            lock.set_modified(old).unwrap();
            if is_asked {
                client.does("flowverses.fetch", json!({ "name": "named" }));
                assert!(is_there(), "{name}");
            } else {
                drop((daemon, client));
                let (_daemon, _) = home.starts_logging(&log);
                waits("it is never fetched again", &is_there);
            }
            assert!(!at.exists(), "{name}");
        }
    }
}
