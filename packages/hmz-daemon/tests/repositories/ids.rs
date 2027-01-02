//! Flows named by an id: fetched by git into the cache of the machine their worker runs on, at one
//! commit, with nothing of the repository's own but its files.

use std::collections::BTreeMap;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use super::{Home, Host, NOWHERE, RpcClient, commits, double, git, leaves, put, script, tasked};

/// The repository every test here names, which its user's settings send to the double of a host.
const REPOSITORY: &str = "git.example/team/flows";

const MANIFEST: &str = "format = \"1\"\ntype = \"flow\"\nid = \"goal\"\nname = \"goal\"\n\
                        [exec]\ncommand = [\"python3\", \"flow_worker.py\"]\n";

/// A format 1 flow in a directory, the double of `doubles/flow`, which keeps its notes elsewhere:
/// with an `[exec].setup` where one is given.
fn goal(at: &Path, setup: Option<&str>) {
    std::fs::create_dir_all(at).unwrap();
    std::fs::copy(
        double("flow").join("flow_worker.py"),
        at.join("flow_worker.py"),
    )
    .unwrap();
    let setup = setup.map_or(String::new(), |argv| format!("setup = {argv}\n"));
    let manifest = format!("{MANIFEST}{setup}[entries.main]\nfunction = \"goal:main\"\n");
    put(&at.join("hmz.toml"), &manifest);
    let spec = json!({
        "ref": "goal:main", "name": "main", "description": "", "hidden": false,
        "resumable": false, "at": ".", "params": {"type": "object"}, "envs": [], "pools": [],
        "agents": [{
            "name": "worker", "required": true, "multiple": false, "outworlder": false,
            "capabilities": [], "skills": [], "tools": [],
            "permission": {"preset": "workspace-write", "network": false, "granular": []},
        }],
    });
    put(&at.join("spec.json"), &spec.to_string());
    put(&at.join("params.json"), "{}");
    put(&at.join("said"), "as committed");
}

fn mode(at: &Path) -> u32 {
    std::fs::symlink_metadata(at).unwrap().permissions().mode()
}

struct Ids {
    home: Home,
    host: Host,
    /// The repository, on the host.
    repository: PathBuf,
}

impl Ids {
    /// A repository of the flow `goal`, tagged `v1`, and a user whose git is sent there for it
    /// and signs in there by a helper.
    fn new() -> Self {
        Self::with(|_| String::new())
    }

    /// The same, with more settings of the user's own.
    fn with(settings: impl FnOnce(&Home) -> String) -> Self {
        let mut home = Home::new();
        let repository = home.at("srv/team/flows");
        goal(&repository.join("goal"), None);
        commits(&repository);
        git(&repository, &["config", "uploadpack.allowFilter", "true"]);
        git(&repository, &["tag", "v1"]);
        let host = Host::of(&home);
        script(&home.at("helper"), "echo username=x\necho password=token\n");
        let user = format!(
            "{NOWHERE}{}[credential]\n\thelper = {}\n{}",
            host.stands_for("git.example"),
            home.at("helper").display(),
            settings(&home),
        );
        put(&home.env.config.join("git/config"), &user);
        let notes = home.at("notes");
        std::fs::create_dir_all(&notes).unwrap();
        let notes = ("FLOW_NOTES".to_owned(), notes.display().to_string());
        home.given = BTreeMap::from([host.trusted(), notes]);
        Self {
            home,
            host,
            repository,
        }
    }

    /// The commit the repository's `main` is at.
    fn head(&self) -> String {
        let done = std::process::Command::new("git")
            .args(["rev-parse", "HEAD"])
            .current_dir(&self.repository)
            .output()
            .unwrap();
        String::from_utf8(done.stdout).unwrap().trim().to_owned()
    }

    /// Commits a change to the flow, and answers the commit.
    fn changes(&self, said: &str) -> String {
        put(&self.repository.join("goal/said"), said);
        git(&self.repository, &["commit", "--quiet", "-am", said]);
        self.head()
    }

    /// Where the checkout of a commit is.
    fn checkout(&self, commit: &str) -> PathBuf {
        let cache = self.home.at("cache/hmz/flows");
        cache.join(REPOSITORY).join("-").join(commit)
    }

    /// What `epic.start` is given for a flow.
    fn start(&self, sub: &Value, flow: &str) -> Value {
        let mut start = tasked(&self.home.env, sub, "return");
        start["flow"] = json!(flow);
        start
    }

    /// `flows.check` of a flow.
    fn checks(&self, client: &mut RpcClient, flow: &str) -> Value {
        let mut asked = self.start(&Value::Null, flow);
        let check = asked.as_object_mut().unwrap();
        check.retain(|name, _| name != "sub" && name != "task");
        check.insert("workspace".into(), json!(self.home.env.workspace));
        client.call("flows.check", asked)
    }

    /// The same, of one that is to be fetched: what it answers in `fetched`.
    fn fetched(&self, client: &mut RpcClient, flow: &str) -> Value {
        let checked = self.checks(client, flow);
        assert!(checked.get("result").is_some(), "{flow}: {checked}");
        let fetched = checked["result"]["fetched"].clone();
        assert_eq!(
            fetched.as_array().map(Vec::len),
            Some(1),
            "{flow}: {checked}"
        );
        fetched[0].clone()
    }

    /// The same, of one that is refused: the error.
    fn refused(&self, client: &mut RpcClient, flow: &str) -> Value {
        let checked = self.checks(client, flow);
        assert!(checked.get("error").is_some(), "{flow}: {checked}");
        checked["error"].clone()
    }

    /// Runs an epic of a flow to its end: what the start answered, and all it was told.
    fn runs(&self, client: &mut RpcClient, flow: &str) -> (Value, Vec<Value>) {
        let workspace = self.home.env.workspace.to_string_lossy().into_owned();
        let sub = client.does("epic.attach", json!({ "workspace": workspace }))["sub"].clone();
        let started = client.does("epic.start", self.start(&sub, flow));
        let until = Instant::now() + Duration::from_secs(60);
        let mut told = Vec::<Value>::new();
        while told.last().is_none_or(|one| one["type"] != "ended") {
            assert!(Instant::now() < until, "it does not end: {told:?}");
            let message = client.next().map(|said| said["params"]["message"].clone());
            told.extend(message);
        }
        leaves(&self.home.env, client);
        (started, told)
    }

    /// What the `began` of each epic recorded says of the commits it used.
    fn recorded(&self) -> Vec<Value> {
        let all = walkdir::WalkDir::new(self.home.env.data.join("hmz/epics")).into_iter();
        let mut commits = Vec::new();
        for one in all.flatten().filter(|one| one.file_name() == "epic.jsonl") {
            let text = std::fs::read_to_string(one.path()).unwrap();
            for line in text.lines() {
                let said: Value = serde_json::from_str(line).unwrap();
                if said["event"] == "began" {
                    commits.push(said["commits"].clone());
                }
            }
        }
        commits
    }
}

/// A flow named by an id is fetched into the cache, where nobody writes it, and run at the commit
/// the epic's record says, which `fetched` and a notice name, and whether its code is new there;
/// a tag whose checkout is there is not asked for again, a branch is, and where it has gone on the
/// commit before is named.
#[test]
fn a_flow_named_by_an_id_runs_at_the_commit_its_record_says() {
    let ids = Ids::new();
    let (_daemon, mut client) = ids.home.starts();
    let first = ids.head();
    let id = format!("{REPOSITORY}//goal@v1");

    let fetched = ids.fetched(&mut client, &id);
    let expected = json!({
        "machine": "this machine", "repository": REPOSITORY, "version": "v1", "commit": first,
        "before": null, "first": true,
    });
    assert_eq!(fetched, expected);
    let checkout = ids.checkout(&first);
    let manifest = checkout.join("goal/hmz.toml");
    assert!(manifest.is_file(), "{checkout:?}");
    assert!(!checkout.join(".git").exists());
    for one in [&checkout, &checkout.join("goal"), &manifest] {
        assert_eq!(mode(one) & 0o222, 0, "{one:?} may be written");
    }
    assert_ne!(ids.host.hears().1, [""; 0]);

    // A tag whose checkout is there: no host is asked.
    let fetched = ids.fetched(&mut client, &id);
    assert_eq!(
        (&fetched["commit"], &fetched["first"]),
        (&json!(first), &json!(false))
    );
    assert_eq!(ids.host.hears().1, [""; 0]);

    let (started, told) = ids.runs(&mut client, &id);
    assert_eq!(started["fetched"][0]["commit"], first, "{started}");
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    let noticed = told.iter().any(|one| one.to_string().contains(&first));
    assert!(noticed, "no notice names the commit: {told:?}");
    let recorded = json!([{"repository": REPOSITORY, "version": "v1", "commit": first}]);
    assert_eq!(ids.recorded(), [recorded]);

    // A branch is asked for in each call, and where it has gone on, the commit before is named.
    let branch = format!("{REPOSITORY}//goal@main");
    let fetched = ids.fetched(&mut client, &branch);
    assert_eq!(
        (&fetched["commit"], &fetched["before"]),
        (&json!(first), &json!(null))
    );
    let second = ids.changes("gone on");
    let fetched = ids.fetched(&mut client, &branch);
    assert_eq!(
        (&fetched["commit"], &fetched["before"]),
        (&json!(second), &json!(first))
    );
    let said = std::fs::read_to_string(ids.checkout(&second).join("goal/said")).unwrap();
    assert_eq!(said, "gone on");
    // Its default branch is the same.
    let fetched = ids.fetched(&mut client, &format!("{REPOSITORY}//goal"));
    assert_eq!(
        (&fetched["commit"], &fetched["version"]),
        (&json!(second), &json!(null))
    );
}

/// A checkout whose files are not those that were put there runs nothing, and is fetched again; so
/// is one that has more.
#[test]
fn a_checkout_that_was_changed_is_fetched_again() {
    let ids = Ids::new();
    let (_daemon, mut client) = ids.home.starts();
    let first = ids.head();
    let id = format!("{REPOSITORY}//goal@v1");
    ids.fetched(&mut client, &id);
    let checkout = ids.checkout(&first);
    let said = checkout.join("goal/said");
    for change in ["changed", "added"] {
        ids.host.hears();
        let goal = checkout.join("goal");
        std::fs::set_permissions(&goal, std::fs::Permissions::from_mode(0o755)).unwrap();
        match change {
            "changed" => {
                std::fs::set_permissions(&said, std::fs::Permissions::from_mode(0o644)).unwrap();
                std::fs::write(&said, "changed").unwrap();
            }
            _ => std::fs::write(goal.join("sitecustomize.py"), "").unwrap(),
        }
        let fetched = ids.fetched(&mut client, &id);
        assert_eq!(fetched["commit"], first);
        assert_ne!(
            ids.host.hears().1,
            [""; 0],
            "{change}: it is not fetched again"
        );
        assert_eq!(std::fs::read_to_string(&said).unwrap(), "as committed");
        assert!(!goal.join("sitecustomize.py").exists(), "{change}");
        assert_eq!(mode(&goal) & 0o222, 0, "{change}");
    }
}

/// REQ-DAEMON-125: a version is a whole commit id, else a tag, else a branch; what is none of these
/// is refused, with the tags that end in it but for those the grammar refuses.
#[test]
fn req_daemon_125_a_version_is_a_commit_then_a_tag_then_a_branch() {
    let ids = Ids::new();
    let first = ids.head();
    git(&ids.repository, &["tag", "goal-v2"]);
    git(&ids.repository, &["tag", "v2"]);
    git(&ids.repository, &["update-ref", "refs/tags/-2", "HEAD"]);
    git(&ids.repository, &["checkout", "--quiet", "-b", "v2-branch"]);
    let second = ids.changes("on a branch");
    git(&ids.repository, &["update-ref", "refs/heads/v2", &second]);
    git(&ids.repository, &["checkout", "--quiet", "main"]);
    git(&ids.repository, &["branch", "--quiet", "-D", "v2-branch"]);
    let (_daemon, mut client) = ids.home.starts();

    let fetched = ids.fetched(&mut client, &format!("{REPOSITORY}//goal@v2"));
    assert_eq!(fetched["commit"], first, "a tag comes before a branch");
    let fetched = ids.fetched(&mut client, &format!("{REPOSITORY}//goal@{second}"));
    assert_eq!(fetched["commit"], second);
    let said = std::fs::read_to_string(ids.checkout(&second).join("goal/said")).unwrap();
    assert_eq!(said, "on a branch");

    let error = ids.refused(&mut client, &format!("{REPOSITORY}//goal@2"));
    assert_eq!(error["code"], 400, "{error}");
    let why = error["message"].as_str().unwrap();
    assert!(why.contains("goal-v2") && why.contains("v2"), "{why}");
    assert!(!why.contains("v1") && !why.contains("-2"), "{why}");
}

/// REQ-DAEMON-140: a commit that no branch or tag of the repository reaches, as one a fork alone
/// has, is refused, and nothing of it is put in the cache.
#[test]
fn req_daemon_140_a_commit_no_branch_or_tag_reaches_is_refused() {
    let ids = Ids::new();
    let at = &ids.repository;
    git(at, &["checkout", "--quiet", "-b", "fork"]);
    let stranger = ids.changes("a stranger's");
    git(at, &["update-ref", "refs/pull/1/head", &stranger]);
    git(at, &["checkout", "--quiet", "main"]);
    git(at, &["branch", "--quiet", "-D", "fork"]);
    git(at, &["config", "uploadpack.allowAnySHA1InWant", "true"]);
    let (_daemon, mut client) = ids.home.starts();
    let error = ids.refused(&mut client, &format!("{REPOSITORY}//goal@{stranger}"));
    assert_eq!(error["code"], 400, "{error}");
    let why = error["message"].as_str().unwrap();
    assert!(
        why.contains(&stranger) && why.contains("no branch or tag"),
        "{why}"
    );
    assert!(!ids.checkout(&stranger).exists());
}

/// REQ-DAEMON-141: fetching a flow runs no hook, no filter and no file watcher of the user's
/// settings for what the repository's files ask, no large-file store among them, and fetches no
/// submodule, though the user's settings have every one fetched.
#[test]
fn req_daemon_141_nothing_a_repository_asks_for_is_run_as_it_is_fetched() {
    const HOOKS: [&str; 4] = [
        "post-checkout",
        "post-merge",
        "reference-transaction",
        "post-index-change",
    ];
    let ids = Ids::with(|home| {
        let mark = home.at("marks");
        std::fs::create_dir_all(&mark).unwrap();
        let marks = |name: &str| {
            let text = format!("touch '{}/{name}'\ncat\n", mark.display());
            script(&home.at(&format!("programs/{name}")), &text);
            home.at(&format!("programs/{name}")).display().to_string()
        };
        let hooks = home.at("hooks");
        for hook in HOOKS {
            script(
                &hooks.join(hook),
                &format!("touch '{}/{hook}'\n", mark.display()),
            );
        }
        format!(
            "[core]\n\thooksPath = {}\n\tfsmonitor = {}\n\
             [filter \"theirs\"]\n\tsmudge = {}\n\tclean = {}\n\tprocess = {}\n\trequired = true\n\
             [filter \"lfs\"]\n\tsmudge = {}\n\tprocess = {}\n\trequired = true\n\
             [submodule]\n\trecurse = true\n\tactive = *\n[fetch]\n\trecurseSubmodules = true\n",
            hooks.display(),
            marks("fsmonitor"),
            marks("smudge"),
            marks("clean"),
            marks("process"),
            marks("lfs-smudge"),
            marks("lfs-process"),
        )
    });
    let mark = ids.home.at("marks");
    let at = &ids.repository;
    put(
        &at.join(".gitattributes"),
        "* filter=theirs\n*.bin filter=lfs\n",
    );
    put(&at.join("goal/large.bin"), "stored elsewhere");
    let other = ids.home.at("srv/team/other");
    goal(&other.join("goal"), None);
    commits(&other);
    let modules = "[submodule \"other\"]\n\tpath = other\n\turl = https://git.example/team/other\n";
    put(&at.join(".gitmodules"), modules);
    git(at, &["add", "--all"]);
    let commit = ids.head();
    git(
        at,
        &[
            "update-index",
            "--add",
            "--cacheinfo",
            &format!("160000,{commit},other"),
        ],
    );
    git(at, &["commit", "--quiet", "-m", "asks"]);
    let (_daemon, mut client) = ids.home.starts();
    let commit = ids.head();
    let id = format!("{REPOSITORY}//goal@main");
    let fetched = ids.fetched(&mut client, &id);
    assert_eq!(fetched["commit"], commit);
    let ran: Vec<_> = std::fs::read_dir(&mark)
        .unwrap()
        .flatten()
        .map(|one| one.file_name())
        .collect();
    assert_eq!(ran, Vec::<std::ffi::OsString>::new(), "these ran");
    let checkout = ids.checkout(&commit);
    let said = std::fs::read_to_string(checkout.join("goal/said")).unwrap();
    assert_eq!(said, "as committed");
    let other = std::fs::read_dir(checkout.join("other")).map_or(0, Iterator::count);
    assert_eq!(other, 0, "a submodule was fetched");
    let (_, asked) = ids.host.hears();
    assert!(
        asked.iter().all(|one| one.contains("/team/flows")),
        "{asked:?}"
    );
    // Once there, it is whole: a tag of it is not asked for again.
    git(at, &["tag", "v3"]);
    ids.fetched(&mut client, &format!("{REPOSITORY}//goal@v3"));
    ids.host.hears();
    ids.fetched(&mut client, &format!("{REPOSITORY}//goal@v3"));
    assert_eq!(ids.host.hears().1, [""; 0]);
}

/// REQ-DAEMON-142: a directory that an id names, or its `hmz.toml`, that leads out of the checkout,
/// links followed, is refused; one that leads within it is not.
#[test]
fn req_daemon_142_a_directory_that_leads_out_is_refused() {
    let ids = Ids::new();
    let at = &ids.repository;
    let (_daemon, mut client) = ids.home.starts();
    // The checkout of another commit is there, beside the one the link is in.
    let first = ids.head();
    ids.fetched(&mut client, &format!("{REPOSITORY}//goal@{first}"));
    std::os::unix::fs::symlink("..", at.join("out")).unwrap();
    std::os::unix::fs::symlink("goal", at.join("within")).unwrap();
    std::fs::create_dir_all(at.join("manifest")).unwrap();
    let there = format!("../../{first}/goal/hmz.toml");
    std::os::unix::fs::symlink(there, at.join("manifest/hmz.toml")).unwrap();
    git(at, &["add", "--all"]);
    git(at, &["commit", "--quiet", "-m", "leads"]);
    for name in ["out", "manifest"] {
        let error = ids.refused(&mut client, &format!("{REPOSITORY}//{name}@main"));
        assert_eq!(error["code"], 400, "{name}: {error}");
        let why = error["message"].as_str().unwrap();
        assert!(why.contains("leads out"), "{name}: {why}");
    }
    let fetched = ids.fetched(&mut client, &format!("{REPOSITORY}//within@main"));
    assert_eq!(fetched["commit"], ids.head());
    // What a file system that folds case takes for the git directory, before any host is asked.
    ids.host.hears();
    for name in [".GIT", "goal/.Git"] {
        let error = ids.refused(&mut client, &format!("{REPOSITORY}//{name}@main"));
        assert_eq!(error["code"], 400, "{name}: {error}");
        let why = error["message"].as_str().unwrap();
        assert!(why.contains("git directory"), "{name}: {why}");
    }
    assert_eq!(ids.host.hears().1, [""; 0]);
}

/// REQ-DAEMON-123 and REQ-DAEMON-141: a host that asks for a sign-in git has not is refused,
/// naming the machine, the repository and why, and GitHub's token is told no other host. Where no
/// helper has a password for it, or none at all, it is refused so too, and no askpass program is
/// asked, of the environment or of the user's settings. A host out of reach is refused saying so,
/// and a port out of range before any host is asked.
#[test]
fn req_daemon_123_a_repository_that_cannot_be_asked_is_refused_saying_why() {
    let mut ids = Ids::with(|home| {
        format!(
            "[url \"https://127.0.0.1:1/\"]\n\tinsteadOf = https://gone.example/\n\
             [core]\n\taskPass = {}\n",
            home.at("askpass").display()
        )
    });
    let asked = ids.home.at("asked");
    let says = format!("touch '{}'\necho token\n", asked.display());
    script(&ids.home.at("askpass"), &says);
    let helper = "echo username=x\necho \"password=$GH_TOKEN\"\n";
    script(&ids.home.at("helper"), helper);
    let askpass = ids.home.at("askpass").display().to_string();
    ids.home.given.insert("GH_TOKEN".into(), "token".into());
    ids.home.given.insert("GIT_ASKPASS".into(), askpass.clone());
    ids.home.given.insert("SSH_ASKPASS".into(), askpass);
    let (_daemon, mut client) = ids.home.starts();

    let error = ids.refused(&mut client, &format!("{REPOSITORY}//goal@v1"));
    assert_eq!(error["code"], 400, "{error}");
    let why = error["message"].as_str().unwrap();
    for part in ["this machine", REPOSITORY, "sign-in"] {
        assert!(why.contains(part), "{part}: {why}");
    }
    assert!(!why.contains("token"), "{why}");
    let heard = ids.host.heard();
    assert!(
        !heard.contains(&"Basic eDp0b2tlbg==".to_owned()),
        "{heard:?}"
    );
    for helper in ["echo username=x\n", "true\n"] {
        script(&ids.home.at("helper"), helper);
        let error = ids.refused(&mut client, &format!("{REPOSITORY}//goal@v1"));
        let why = error["message"].as_str().unwrap();
        assert!(why.contains("asks for a sign-in"), "{helper}: {why}");
        assert!(
            !asked.exists(),
            "{helper}: a program was asked for a password"
        );
    }

    let error = ids.refused(&mut client, "gone.example/team/flows//goal@v1");
    assert_eq!(error["code"], 400, "{error}");
    let why = error["message"].as_str().unwrap();
    assert!(why.contains("could not be reached"), "{why}");

    ids.host.hears();
    let error = ids.refused(&mut client, "git.example:70000/team/flows//goal@v1");
    assert_eq!(error["code"], 400, "{error}");
    let why = error["message"].as_str().unwrap();
    assert!(why.contains("70000 is no port"), "{why}");
    assert_eq!(ids.host.hears(), (vec![], vec![]));
}

/// The `[exec].setup` of a flow named by an id runs once for that flow at that commit, in a copy of
/// the checkout of its own, which its worker then runs in; one that fails refuses the flow with
/// what it said.
#[test]
fn a_setup_runs_once_for_a_commit_in_a_copy_of_its_own() {
    let ids = Ids::new();
    let counted = ids.home.at("set-up");
    let at = &ids.repository;
    for name in ["one", "two"] {
        goal(&at.join(name), Some("[\"sh\", \"made.sh\"]"));
        let made = format!(
            "echo {name} >> '{}'\necho built > built\n",
            counted.display()
        );
        put(&at.join(name).join("made.sh"), &made);
    }
    goal(
        &at.join("broken"),
        Some("[\"sh\", \"-c\", \"echo it is broken >&2; exit 4\"]"),
    );
    git(at, &["add", "--all"]);
    git(at, &["commit", "--quiet", "-m", "setups"]);
    let commit = ids.head();
    let (_daemon, mut client) = ids.home.starts();

    for _ in 0..2 {
        for name in ["one", "two"] {
            let fetched = ids.fetched(&mut client, &format!("{REPOSITORY}//{name}@main"));
            assert_eq!(fetched["commit"], commit);
        }
    }
    let (_, told) = ids.runs(&mut client, &format!("{REPOSITORY}//one@main"));
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    let set_up = std::fs::read_to_string(&counted).unwrap();
    assert_eq!(set_up, "one\ntwo\n");
    let checkout = ids.checkout(&commit);
    assert!(
        !checkout.join("one/built").exists(),
        "the checkout was written"
    );
    let base = checkout.parent().unwrap();
    let mut copies: Vec<PathBuf> = std::fs::read_dir(base)
        .unwrap()
        .flatten()
        .map(|one| one.path())
        .filter(|one| one.is_dir() && one.join("one/hmz.toml").is_file() && *one != checkout)
        .collect();
    copies.sort();
    assert_eq!(copies.len(), 2, "{copies:?}");
    let built: Vec<bool> = ["one", "two"]
        .iter()
        .map(|name| {
            copies
                .iter()
                .any(|copy| copy.join(name).join("built").is_file())
        })
        .collect();
    assert_eq!(built, [true, true]);
    for copy in &copies {
        assert_eq!(mode(copy) & 0o222, 0, "{copy:?} may be written");
    }

    // A copy whose files are not as its setup left them is made, and set up, again.
    let copy = copies
        .iter()
        .find(|one| one.join("one/built").is_file())
        .unwrap();
    for one in [copy, &copy.join("one")] {
        std::fs::set_permissions(one, std::fs::Permissions::from_mode(0o755)).unwrap();
    }
    std::fs::write(copy.join("one/sitecustomize.py"), "").unwrap();
    ids.fetched(&mut client, &format!("{REPOSITORY}//one@main"));
    let set_up = std::fs::read_to_string(&counted).unwrap();
    assert_eq!(set_up, "one\ntwo\none\n");
    assert!(!copy.join("one/sitecustomize.py").exists());
    assert!(copy.join("one/built").is_file());

    let error = ids.refused(&mut client, &format!("{REPOSITORY}//broken@main"));
    assert_eq!(error["code"], 400, "{error}");
    let why = error["message"].as_str().unwrap();
    assert!(why.contains("it is broken"), "{why}");
}

/// REQ-DAEMON-123 (A branch, with the host out of reach): a branch is refused where its host cannot
/// be asked, though a checkout of it is there; a tag whose checkout is there runs, as no host has
/// to be asked for it.
#[test]
fn req_daemon_123_a_branch_whose_host_is_out_of_reach_is_refused() {
    let ids = Ids::new();
    let (_daemon, mut client) = ids.home.starts();
    let first = ids.head();
    for version in ["main", "v1"] {
        ids.fetched(&mut client, &format!("{REPOSITORY}//goal@{version}"));
    }
    let gone =
        format!("{NOWHERE}[url \"https://127.0.0.1:1/\"]\n\tinsteadOf = https://git.example/\n");
    put(&ids.home.env.config.join("git/config"), &gone);
    let error = ids.refused(&mut client, &format!("{REPOSITORY}//goal@main"));
    assert_eq!(error["code"], 400, "{error}");
    let why = error["message"].as_str().unwrap();
    for part in ["this machine", REPOSITORY, "could not be reached"] {
        assert!(why.contains(part), "{part}: {why}");
    }
    let (_, told) = ids.runs(&mut client, &format!("{REPOSITORY}//goal@v1"));
    assert_eq!(told.last().unwrap()["how"], "done", "{told:?}");
    assert!(ids.checkout(&first).is_dir());
}

/// REQ-DAEMON-141: git follows no server that sends it on, to another address over https or to one
/// over plain http, and asks neither.
#[test]
fn req_daemon_141_git_follows_no_server_that_sends_it_on() {
    let ids = Ids::new();
    let more = format!(
        "[url \"{0}/sent/\"]\n\tinsteadOf = https://sent.example/\n\
         [url \"{0}/moved/\"]\n\tinsteadOf = https://moved.example/\n",
        ids.host.at
    );
    let config = ids.home.env.config.join("git/config");
    let all = std::fs::read_to_string(&config).unwrap();
    put(&config, &format!("{all}{more}"));
    let (_daemon, mut client) = ids.home.starts();
    for (host, under) in [("sent.example", "/sent/"), ("moved.example", "/moved/")] {
        ids.host.hears();
        let error = ids.refused(&mut client, &format!("{host}/team/flows//goal@v1"));
        assert_eq!(error["code"], 400, "{host}: {error}");
        let (signs, asked) = ids.host.hears();
        assert_ne!(asked, [""; 0], "{host}: nothing was asked");
        let elsewhere = asked
            .iter()
            .find(|one| !one.starts_with(&format!("https {under}")));
        assert_eq!(elsewhere, None, "{host}: {asked:?}");
        assert_eq!(signs, [""; 0], "{host}");
    }
}

/// A flow that a worker of an epic calls, of the repository and version of the epic's own, is at
/// the commit the epic has, and no host is asked again for it; it is set up where that worker is.
#[test]
fn a_flow_called_in_an_epic_is_at_the_commit_the_epic_has() {
    let ids = Ids::new();
    let counted = ids.home.at("set-up");
    let at = &ids.repository;
    goal(&at.join("callee"), Some("[\"sh\", \"made.sh\"]"));
    let made = format!("echo callee >> '{}'\n", counted.display());
    put(&at.join("callee/made.sh"), &made);
    goal(&at.join("caller"), None);
    put(
        &at.join("caller/calls"),
        &format!("{REPOSITORY}//callee@main"),
    );
    git(at, &["add", "--all"]);
    git(at, &["commit", "--quiet", "-m", "calls"]);
    let (_daemon, mut client) = ids.home.starts();
    // The checkout is there for both: each epic asks where `main` is, and no more.
    ids.fetched(&mut client, &format!("{REPOSITORY}//goal@main"));
    let mut asked = |flow: &str| {
        ids.host.hears();
        let (_, told) = ids.runs(&mut client, &format!("{REPOSITORY}//{flow}@main"));
        assert_eq!(told.last().unwrap()["how"], "done", "{flow}: {told:?}");
        let (_, asked) = ids.host.hears();
        asked
            .iter()
            .filter(|one| one.contains("/info/refs"))
            .count()
    };
    let alone = asked("goal");
    let calling = asked("caller");
    assert_eq!(
        calling, alone,
        "the host was asked again for the flow called"
    );
    assert_eq!(std::fs::read_to_string(&counted).unwrap(), "callee\n");
}
