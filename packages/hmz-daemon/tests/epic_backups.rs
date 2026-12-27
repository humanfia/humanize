//! Black-box tests of an epic backed up as it runs, from `epic.start` to what its targets hold:
//! its flow, its agent and the repositories are doubles, and all between is what a user has.

mod common;
mod written;

use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::time::{Duration, Instant};

use serde_json::{Value, json};

use common::{RpcClient, double};
use written::{Home, lines};

fn git(at: &Path, asked: &[&str]) -> String {
    let said = Command::new("git").arg("-C").arg(at).args(asked).output();
    let said = said.unwrap();
    let why = String::from_utf8_lossy(&said.stderr);
    assert!(said.status.success(), "{why}");
    String::from_utf8(said.stdout).unwrap()
}

fn waits<T>(what: &str, most: u64, mut found: impl FnMut() -> Option<T>) -> T {
    let until = Instant::now() + Duration::from_secs(most);
    loop {
        if let Some(found) = found() {
            return found;
        }
        assert!(Instant::now() < until, "waited for {what}");
        std::thread::sleep(Duration::from_millis(20));
    }
}

/// A home with the doubles, a daemon in it, and somebody attached to its workspace's host.
struct Backed {
    home: Home,
    client: RpcClient,
    sub: Value,
}

impl Backed {
    /// One with a target to each name, under its policies as settings spell them. The
    /// repository of one whose name begins with `lost` is not there.
    fn new(targets: &[(&str, &str)]) -> Self {
        let home = Home::new();
        let holds = |from: &str, to: PathBuf| {
            std::fs::create_dir_all(&to).unwrap();
            for one in std::fs::read_dir(double(from)).unwrap().flatten() {
                if one.path().is_file() {
                    std::fs::copy(one.path(), to.join(one.file_name())).unwrap();
                }
            }
        };
        holds("harness", home.env.data.join("hmz/harnessdrivers/double"));
        holds("epic", home.env.workspace.join("steps"));
        // One that says its CLI holds the agent to its permission without being probed.
        let driver = home
            .env
            .data
            .join("hmz/harnessdrivers/double/harness_driver.py");
        let said = std::fs::read_to_string(&driver).unwrap();
        let held = said.replace("\"It was not asked.\"", "\"\"");
        assert_ne!(held, said);
        std::fs::write(&driver, held).unwrap();
        let mut said = "scan_harnesses = false\n".to_owned();
        for (name, policies) in targets {
            let at = home.env.tmp.path().join(format!("{name}.git"));
            if !name.starts_with("lost") {
                std::fs::create_dir(&at).unwrap();
                git(&at, &["init", "--quiet", "--bare", "--initial-branch=main"]);
            }
            let at = at.display();
            said += &format!(
                "[[backup.targets]]\nname = \"{name}\"\nurl = \"{at}\"\n\
                 policies = [{policies}]\nevery = 1\n"
            );
        }
        home.settings(&said);
        let home = home.started();
        let mut client = home.client();
        let sub = client.does("epic.attach", json!({"workspace": home.workspace()}))["sub"].clone();
        Self { home, client, sub }
    }

    fn at(&self, name: &str) -> PathBuf {
        self.home.env.tmp.path().join(name)
    }

    /// Starts an epic that takes some steps, to be backed up to some targets, and answers where
    /// its record is once it has one.
    fn starts(&mut self, steps: &Value, targets: &[&str]) -> PathBuf {
        let given = json!({
            "sub": self.sub, "flow": "./steps", "task": steps.to_string(), "backup": targets,
            "agents": {"worker": "double/m:high"}, "budget": {"duration": 600},
        });
        self.client.does("epic.start", given);
        let kept = self.home.kept(&self.home.workspace());
        waits("its record", 60, || {
            let mut held = std::fs::read_dir(&kept).ok()?.flatten();
            held.find_map(|one| Some(one.path().join("epic.jsonl")).filter(|one| one.exists()))
        })
    }

    /// Makes the file a step waits for, or a repository held up.
    fn goes(&self, name: &str) {
        std::fs::write(self.at(name), "").unwrap();
    }

    /// Has a repository take no push until there is a file `<name>-go`, there being one
    /// `<name>-asked` once one was asked for, and one `<name>-more` once what that hook started
    /// runs beside it.
    fn holds_up(&self, name: &str) {
        let hook = self.at(&format!("{name}.git/hooks/pre-receive"));
        std::fs::create_dir_all(hook.parent().unwrap()).unwrap();
        let (asked, go) = (
            self.at(&format!("{name}-asked")),
            self.at(&format!("{name}-go")),
        );
        // Named by where it is, which is how it is told from what other tests run.
        let said = format!(
            "#!/bin/sh\nwaits='touch \"$0\"; while [ -e \"$0\" ] && [ ! -e \"$1\" ]; do sleep 0.05; done'\n\
             /bin/sh -c \"$waits\" {more} {go} &\nexec /bin/sh -c \"$waits\" {asked} {go}\n",
            more = self.at(&format!("{name}-more")).display(),
            asked = asked.display(),
            go = go.display()
        );
        std::fs::write(&hook, said).unwrap();
        std::fs::set_permissions(&hook, std::fs::Permissions::from_mode(0o755)).unwrap();
    }

    /// Has a repository take no push at all: once there is a file `<name>-breed`, its hook starts
    /// one program after another, each of which runs on.
    fn breeds(&self, name: &str) {
        let hook = self.at(&format!("{name}.git/hooks/pre-receive"));
        std::fs::create_dir_all(hook.parent().unwrap()).unwrap();
        let of = |what: &str| self.at(&format!("{name}-{what}")).display().to_string();
        // So many at most that a machine bears them, if nothing ever ends them.
        let said = format!(
            "#!/bin/sh\nmkfifo {fifo}\ntouch {asked}\nwhile [ ! -e {breed} ]; do sleep 0.05; done\n\
             n=0\nwhile [ $n -lt 3000 ]; do\n  cat {fifo} &\n  n=$((n + 1))\n  \
             [ $n -lt 20 ] || touch {more}\n  sleep 0.004\ndone\nexec cat {fifo}\n",
            fifo = of("fifo"),
            asked = of("asked"),
            breed = of("breed"),
            more = of("more"),
        );
        std::fs::write(&hook, said).unwrap();
        std::fs::set_permissions(&hook, std::fs::Permissions::from_mode(0o755)).unwrap();
    }

    /// The commits a repository holds, the first first.
    fn commits(&self, name: &str) -> Vec<String> {
        let at = self.at(&format!("{name}.git"));
        // One nothing was pushed to has no branch.
        if git(&at, &["branch", "--list", "main"]).is_empty() {
            return Vec::new();
        }
        let said = git(&at, &["log", "--reverse", "--format=%s", "main"]);
        said.lines().map(str::to_owned).collect()
    }

    /// Every process at work on backups to a target, by its pid: the git in its clone, and what
    /// that git started, the hook that holds it up among it.
    fn at_work(&self, name: &str) -> Vec<i32> {
        let pid = |one: &String| one.split_whitespace().next()?.parse().ok();
        self.working(name).iter().filter_map(pid).collect()
    }

    /// The same, a line of `ps` each: its pid, its parent's, its group's, its state and what it runs.
    fn working(&self, name: &str) -> Vec<String> {
        let home = self.home.env.tmp.path().display().to_string();
        let of = [format!("hmz/backup/{name}"), format!("{home}/{name}")];
        let said = Command::new("ps")
            .args(["-eo", "pid,ppid,pgid,stat,args"])
            .output();
        let said = String::from_utf8_lossy(&said.unwrap().stdout).into_owned();
        let its = |one: &&str| one.contains(&home) && of.iter().any(|of| one.contains(of));
        said.lines().filter(its).map(str::to_owned).collect()
    }

    fn state(&mut self) -> String {
        let said = self.client.does("epic.status", json!({"sub": self.sub}));
        said["state"].as_str().unwrap().to_owned()
    }

    /// Ends the runner, which goes once nothing is left to back up.
    fn stops(&mut self) {
        let given = json!({"workspace": self.home.workspace()});
        self.client.does("hosts.stop", given);
        waits("its runner to go", 60, || (!self.is_held()).then_some(()));
    }

    /// Whether the runner is there, as its record says.
    fn is_held(&self) -> bool {
        self.runner()["state"] == "running"
    }

    fn runner(&self) -> Value {
        let hosts = self.home.env.runtime().join("hmz/hosts");
        let mut held = std::fs::read_dir(hosts).into_iter().flatten().flatten();
        let at = held.find(|one| one.path().extension().is_some_and(|kind| kind == "json"));
        let said = at.and_then(|one| std::fs::read_to_string(one.path()).ok());
        said.map_or(Value::Null, |one| {
            serde_json::from_str(&one).unwrap_or_default()
        })
    }
}

impl Drop for Backed {
    fn drop(&mut self) {
        // Its runner outlives its daemon: it is ended with the test.
        if let Some(pid) = self.runner()["pid"].as_i64().filter(|pid| *pid > 1) {
            let pid = nix::unistd::Pid::from_raw(pid as i32);
            let _ = nix::sys::signal::killpg(pid, nix::sys::signal::Signal::SIGKILL);
        }
        // So is what a backup held up left behind, which would go on for good.
        for pid in self.at_work("slow") {
            let pid = nix::unistd::Pid::from_raw(pid);
            let _ = nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGKILL);
        }
    }
}

/// Where each backup went, for what, and whether it worked, in the order the record says it.
fn backed(record: &Path) -> Vec<(String, String, bool)> {
    let text = |one: &Value, name: &str| one[name].as_str().unwrap().to_owned();
    let said = lines(record).into_iter();
    let said = said.filter(|one| one["event"] == "backed");
    said.map(|one| (text(&one, "to"), text(&one, "why"), one["ok"] == true))
        .collect()
}

fn went(to: &str, why: &str, ok: bool) -> (String, String, bool) {
    (to.to_owned(), why.to_owned(), ok)
}

/// Where a line of the record is that says how the epic ended, once there is one.
fn ended(record: &Path) -> Value {
    waits("its end", 60, || {
        let mut said = lines(record).into_iter();
        said.find(|one| one["event"] == "ended")
    })
}

/// REQ-DAEMON-037: an epic goes to each of its targets as that target's policies say: as a
/// session closes, every so often as it runs, and once it has ended and its record says so.
#[test]
fn an_epic_is_backed_up_as_it_runs() {
    let mut on = Backed::new(&[
        ("each", "\"session\""),
        ("often", "\"interval\""),
        ("last", "\"end\""),
        ("hand", ""),
        ("other", "\"session\", \"interval\", \"end\""),
    ]);
    let go = on.at("go");
    let steps = json!(["session", {"wait": go}]);
    let record = on.starts(&steps, &["each", "often", "last", "hand"]);
    let now = || {
        waits("a backup", 90, || {
            Some(backed(&record)).filter(|one| !one.is_empty())
        })
    };
    assert_eq!(now(), [went("each", "session", true)]);
    let two = waits("another", 90, || {
        Some(backed(&record)).filter(|one| one.len() > 1)
    });
    assert_eq!(two[1..], [went("often", "interval", true)]);
    assert_eq!(on.state(), "running");
    on.goes("go");
    assert_eq!(ended(&record)["how"], "done");
    let all = waits("the last", 60, || {
        Some(backed(&record)).filter(|one| one.len() > 2)
    });
    assert_eq!(all[2..], [went("last", "end", true)]);

    let name = record.parent().unwrap().file_name().unwrap();
    let name = name.to_str().unwrap();
    let one = |why: &str| vec![format!("Back up epic {name} ({why})")];
    assert_eq!(on.commits("each"), one("session"));
    assert_eq!(on.commits("often"), one("interval"));
    assert_eq!(on.commits("last"), one("end"));
    assert_eq!(on.commits("hand"), [""; 0], "nobody asked for it by hand");
    assert_eq!(on.commits("other"), [""; 0], "it was not to go there");
    // What is pushed at its end says how it ended.
    let files = git(
        &on.at("last.git"),
        &["ls-tree", "-r", "--name-only", "main"],
    );
    let at = files.lines().find(|one| one.ends_with("/epic.jsonl"));
    let at = at.unwrap_or_else(|| panic!("{files}"));
    assert!(at.ends_with(&format!("/{name}/epic.jsonl")), "{at}");
    let said = git(&on.at("last.git"), &["show", &format!("main:{at}")]);
    assert!(said.contains(r#""event": "ended""#), "{said}");
    on.stops();
    assert_eq!(backed(&record).len(), 3, "backed up after it ended");
}

/// REQ-DAEMON-037: a target that cannot be reached is said so of each backup there, and is no
/// business of the epic's end nor of another target.
#[test]
fn a_backup_that_fails_is_no_fault_of_the_epic() {
    let policies = "\"session\", \"end\"";
    let mut on = Backed::new(&[("lost", policies), ("own", "\"end\"")]);
    let go = on.at("go");
    let record = on.starts(&json!(["session", {"wait": go}]), &["lost", "own"]);
    let first = waits("a backup", 60, || {
        Some(backed(&record)).filter(|one| !one.is_empty())
    });
    assert_eq!(first, [went("lost", "session", false)]);
    on.goes("go");
    assert_eq!(ended(&record)["how"], "done");
    let mut last = waits("the others", 60, || {
        Some(backed(&record)).filter(|one| one.len() > 2)
    });
    last[1..].sort();
    assert_eq!(
        last[1..],
        [went("lost", "end", false), went("own", "end", true)]
    );
    let said = lines(&record);
    let mut said = said.iter().filter(|one| one["to"] == "lost");
    assert!(said.all(|one| !one["error"].as_str().unwrap().is_empty()));
    assert_eq!(on.commits("own").len(), 1);
    on.stops();
}

/// REQ-DAEMON-037: an epic stopped, or forced to end, while a backup of it is held up ends as it
/// is told to, and is backed up once more for its end, which its runner waits for before it goes.
fn ends_while_one_is_queued(by: &str) {
    let mut on = Backed::new(&[("slow", "\"session\", \"end\"")]);
    on.holds_up("slow");
    let (first, never) = (on.at("first"), on.at("never"));
    let steps = json!(["session", {"wait": first}, "session", {"wait": never}]);
    let record = on.starts(&steps, &["slow"]);
    waits("a push", 60, || on.at("slow-asked").exists().then_some(()));
    // A second closes while the first is being pushed, and is queued behind it.
    on.goes("first");
    waits("another session", 60, || {
        let said = on
            .home
            .env
            .data
            .join("hmz/harnessdrivers/double/heard.jsonl");
        let said = lines(&said).into_iter();
        let closed = said.filter(|one| one["method"] == "session.close");
        (closed.count() > 1).then_some(())
    });
    on.client.does(by, json!({"sub": on.sub}));
    assert_eq!(ended(&record)["how"], "stopped");
    assert_eq!(backed(&record), [], "the first is still held up");
    let given = json!({"workspace": on.home.workspace()});
    on.client.does("hosts.stop", given);
    std::thread::sleep(Duration::from_secs(1));
    assert!(on.is_held(), "it went with a backup of its epic queued");
    on.goes("slow-go");
    waits("its runner to go", 60, || (!on.is_held()).then_some(()));
    // One waiting carries all there has been since, so the second session goes with the end.
    assert_eq!(
        backed(&record),
        [went("slow", "session", true), went("slow", "end", true)]
    );
    assert_eq!(on.commits("slow").len(), 2);
}

#[test]
fn an_epic_stopped_while_a_backup_is_queued_is_backed_up() {
    ends_while_one_is_queued("epic.stop");
}

#[test]
fn an_epic_forced_while_a_backup_is_queued_is_backed_up() {
    ends_while_one_is_queued("epic.force");
}

/// REQ-DAEMON-037, REQ-DAEMON-050 (A hook that never ends): a backup its runner cannot wait for any
/// longer is said to have failed, as is the one behind it, and nothing of it is left at work:
/// neither the hook that held it up nor what that started.
#[test]
fn a_backup_that_never_ends_is_said_to_have_failed() {
    let mut on = Backed::new(&[("slow", "\"session\", \"end\"")]);
    on.holds_up("slow");
    let go = on.at("go");
    let record = on.starts(&json!(["session", {"wait": go}]), &["slow"]);
    waits("a push", 60, || on.at("slow-asked").exists().then_some(()));
    waits("what the hook starts", 60, || {
        on.at("slow-more").exists().then_some(())
    });
    on.goes("go");
    assert_eq!(ended(&record)["how"], "done");
    on.stops();
    assert_eq!(
        backed(&record),
        [went("slow", "session", false), went("slow", "end", false)]
    );
    let said = lines(&record);
    let mut said = said.iter().filter(|one| one["event"] == "backed");
    assert!(said.all(|one| !one["error"].as_str().unwrap().is_empty()));
    assert_eq!(on.at_work("slow"), [0; 0], "it left something at work");
}

/// REQ-DAEMON-050 (A hook that starts one program after another): none of them is running once the
/// backup was given up, however many it was about to start.
#[test]
fn a_backup_given_up_leaves_none_of_what_its_hook_goes_on_starting() {
    let mut on = Backed::new(&[("slow", "\"session\"")]);
    on.breeds("slow");
    let go = on.at("go");
    let record = on.starts(&json!(["session", {"wait": go}]), &["slow"]);
    waits("a push", 60, || on.at("slow-asked").exists().then_some(()));
    on.goes("go");
    assert_eq!(ended(&record)["how"], "done");
    on.goes("slow-breed");
    waits("what the hook starts", 60, || {
        on.at("slow-more").exists().then_some(())
    });
    assert!(on.at_work("slow").len() > 20, "it starts none");
    on.stops();
    assert_eq!(backed(&record), [went("slow", "session", false)]);
    assert_eq!(on.at_work("slow"), [0; 0], "it left something at work");
}

/// REQ-DAEMON-026: a runner killed as it backs an epic up leaves nothing at work in a clone
/// that nobody holds any longer.
#[test]
fn a_runner_killed_leaves_no_backup_at_work() {
    let mut on = Backed::new(&[("slow", "\"session\"")]);
    on.holds_up("slow");
    let never = on.at("never");
    on.starts(&json!(["session", {"wait": never}]), &["slow"]);
    waits("a push", 60, || on.at("slow-asked").exists().then_some(()));
    assert!(on.at_work("slow").len() > 1, "a git and what holds it up");
    let pid = nix::unistd::Pid::from_raw(on.runner()["pid"].as_i64().unwrap() as i32);
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGKILL).unwrap();
    waits("its git to go", 30, || {
        on.at_work("slow").is_empty().then_some(())
    });
}

/// REQ-DAEMON-026: nor does one killed as it gave a backup up, once it had stopped what its hook
/// started and before it killed that.
#[test]
fn a_runner_killed_leaves_nothing_of_a_backup_stopped() {
    let mut on = Backed::new(&[("slow", "\"session\"")]);
    on.breeds("slow");
    let never = on.at("never");
    on.starts(&json!(["session", {"wait": never}]), &["slow"]);
    waits("a push", 60, || on.at("slow-asked").exists().then_some(()));
    on.goes("slow-breed");
    waits("what the hook starts", 60, || {
        on.at("slow-more").exists().then_some(())
    });
    for pid in on.at_work("slow") {
        let pid = nix::unistd::Pid::from_raw(pid);
        let _ = nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGSTOP);
    }
    assert!(on.at_work("slow").len() > 20, "they are there, stopped");
    let pid = nix::unistd::Pid::from_raw(on.runner()["pid"].as_i64().unwrap() as i32);
    nix::sys::signal::kill(pid, nix::sys::signal::Signal::SIGKILL).unwrap();
    let until = Instant::now() + Duration::from_secs(30);
    let mut left = on.working("slow");
    while !left.is_empty() && Instant::now() < until {
        std::thread::sleep(Duration::from_millis(20));
        left = on.working("slow");
    }
    let some = left.iter().take(8).cloned().collect::<Vec<_>>().join("\n");
    assert!(
        left.is_empty(),
        "{} it stopped are there:\n{some}",
        left.len()
    );
}
