//! The local environment held to what the Python one did, over random trees.
//!
//! What was done and what it came to is `tests/differential/envs/trees.jsonl`, which `record.py`
//! beside it writes and says the shape of.

use std::fs::{self, FileType, Permissions};
use std::os::unix::fs::{PermissionsExt, symlink};
use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use hmz_daemon::envs::Environments;
use hmz_daemon::places::Places;
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::env::{Command, Entry, EntryKind, EnvDriver};
use hmz_daemon::seam::reach::Envs;
use hmz_daemon::wire::env::Owner;
use regex::Regex;
use serde_json::{Value, json};

/// What was said, with the case's directory and whatever is random taken out of it.
struct Settles {
    base: String,
    /// The directory it is in.
    above: String,
    when: Regex,
    hex: Regex,
    /// What git says of no repository where a file system ends above the directory.
    mount: Regex,
}

impl Settles {
    fn said(&self, said: &str) -> String {
        let said = said.replace(&self.base, "$B").replace(&self.above, "$P");
        let said = self.when.replace_all(&said, "<when>");
        let said = self.hex.replace_all(&said, "<hex>");
        let nowhere = "(or any of the parent directories): .git";
        self.mount.replace_all(&said, nowhere).into_owned()
    }

    fn value(&self, said: &Value) -> Value {
        match said {
            Value::String(said) => Value::String(self.said(said)),
            Value::Array(said) => said.iter().map(|one| self.value(one)).collect(),
            Value::Object(said) => {
                let said = said
                    .iter()
                    .map(|(name, one)| (name.clone(), self.value(one)));
                Value::Object(said.collect())
            }
            said => said.clone(),
        }
    }
}

fn latin1(said: &str) -> Vec<u8> {
    said.chars().map(|one| one as u32 as u8).collect()
}

fn from_latin1(held: &[u8]) -> String {
    held.iter().map(|one| char::from(*one)).collect()
}

fn text(said: &Value) -> &str {
    said.as_str()
        .unwrap_or_else(|| panic!("a string, not {said}"))
}

fn plants(base: &Path, tree: &Value) {
    for name in ["home", "state"] {
        fs::create_dir_all(base.join(name)).unwrap();
    }
    let mut modes = Vec::new();
    for entry in tree.as_array().unwrap() {
        let (at, held) = (base.join(text(&entry[0])), text(&entry[2]));
        match text(&entry[1]) {
            "dir" => fs::create_dir(&at).unwrap(),
            "link" => {
                symlink(held.replace("$B", base.to_str().unwrap()), &at).unwrap();
                continue;
            }
            _ => fs::write(&at, latin1(held)).unwrap(),
        }
        modes.push((at, entry[3].as_u64().unwrap() as u32));
    }
    for (at, mode) in modes.into_iter().rev() {
        fs::set_permissions(at, Permissions::from_mode(mode)).unwrap();
    }
}

/// Every path there is, but what git keeps. All of it is left writable.
fn standing(at: &Path, settles: &Settles, found: &mut Vec<Value>) {
    let mut held: Vec<_> = fs::read_dir(at).unwrap().map(Result::unwrap).collect();
    held.sort_by_key(|one| one.file_name().into_string().unwrap());
    for one in held {
        let (at, name) = (one.path(), one.file_name());
        let named = settles.said(at.to_str().unwrap());
        let named = named.strip_prefix("$B/").unwrap();
        let there = at.symlink_metadata().unwrap();
        let mode = there.permissions().mode() & 0o7777;
        let kind: FileType = there.file_type();
        if name == ".git" {
            found.push(json!([named, "git", "", 0]));
        } else if kind.is_symlink() {
            let target = fs::read_link(&at).unwrap();
            let target = settles.said(target.to_str().unwrap());
            found.push(json!([named, "link", target, 0]));
        } else if kind.is_dir() {
            found.push(json!([named, "dir", "", mode]));
            fs::set_permissions(&at, Permissions::from_mode(0o700)).unwrap();
            standing(&at, settles, found);
        } else {
            fs::set_permissions(&at, Permissions::from_mode(0o600)).unwrap();
            let held = from_latin1(&fs::read(&at).unwrap());
            found.push(json!([named, "file", held, mode]));
        }
    }
}

fn entry(one: Entry) -> Value {
    let size = match one.kind {
        EntryKind::File => one.size,
        _ => 0,
    };
    json!([one.name, one.kind.as_str(), size, one.target])
}

struct Doing {
    base: String,
    envs: Vec<Arc<dyn EnvDriver>>,
    snapshots: Vec<String>,
}

impl Doing {
    fn full(&self, said: &Value) -> Option<String> {
        let mut said = said.as_str()?.replace("$B", &self.base);
        for number in 0..3 {
            let kept = self.snapshots.get(number).map(String::as_str);
            said = said.replace(&format!("$S{number}"), kept.unwrap_or("refs/hmz/none"));
        }
        Some(said)
    }

    async fn does(&mut self, step: &[Value]) -> Result<Value, Failure> {
        let env = self.envs[step[0].as_u64().unwrap() as usize].clone();
        let verb = text(&step[1]);
        let given = |at: usize| step.get(at).and_then(|one| self.full(one));
        let first = given(2);
        let named = first.as_deref().unwrap_or_default();
        let made = match verb {
            "read" => return Ok(json!(from_latin1(&env.read(named).await?))),
            "write" => {
                env.write(named, &latin1(text(&step[3]))).await?;
                return Ok(Value::Null);
            }
            "list" => return Ok(env.list(named).await?.into_iter().map(entry).collect()),
            "stat" => return Ok(json!([entry(env.stat(named).await?)])),
            "mkdir" => return env.mkdir(named).await.map(|()| Value::Null),
            "rename" => {
                let to = given(3).unwrap();
                return env.rename(named, &to).await.map(|()| Value::Null);
            }
            "remove" => return env.remove(named).await.map(|()| Value::Null),
            "rewind" => return env.rewind(named, true).await.map(|()| Value::Null),
            "destroy_temp_clone" => {
                return env.destroy_temp_clone(named).await.map(|()| Value::Null);
            }
            "destroy_scratch" => return env.destroy_scratch(named).await.map(|()| Value::Null),
            "exec" => {
                let command = match &step[2] {
                    Value::String(script) => Command::Script(script.clone()),
                    argv => Command::Argv(serde_json::from_value(argv.clone()).unwrap()),
                };
                let ran = env
                    .exec(command, Some(Duration::from_secs(60)), &[])
                    .await?;
                return Ok(json!([ran.status, ran.stdout, ran.stderr]));
            }
            "snapshot" => {
                let kept = env.snapshot(first.as_deref()).await?;
                self.snapshots.push(kept.clone());
                return Ok(json!(kept));
            }
            "snapshots" => return Ok(json!(env.snapshots().await?)),
            "subdir" => env.subdir(named).await?,
            "scratch" => env.scratch(named).await?,
            "temp_clone" => env.temp_clone(named, &given(3).unwrap()).await?,
            "worktree" => env.worktree(first.as_deref(), given(3).as_deref()).await?,
            verb => panic!("no step is {verb}"),
        };
        let workdir = json!(made.workdir());
        self.envs.push(made);
        Ok(workdir)
    }
}

/// What a case comes to here: what each step did, and what is left.
async fn does(base: &Path, case: &Value) -> (Vec<Value>, Vec<Value>) {
    let settles = Settles {
        base: base.to_str().unwrap().to_owned(),
        above: base.parent().unwrap().to_str().unwrap().to_owned(),
        when: Regex::new(r"\d{8}T\d{4,6}(?:\.\d{6}Z-[0-9a-f]{4})?").unwrap(),
        hex: Regex::new(r"\b[0-9a-f]{7,40}\b").unwrap(),
        mount: Regex::new(r"\(or any parent up to mount point [^)]*\)\s+Stopping at[^)]*\)\.")
            .unwrap(),
    };
    plants(base, &case["tree"]);
    let owner = Owner {
        pid: std::process::id().into(),
        started: "0".to_owned(),
        run: None,
    };
    // The machine's directory is none of this user's own, which another program may look at.
    let own = tempfile::tempdir().unwrap();
    let places = Places {
        machine: own.path().to_owned(),
        ..Places::resolve().unwrap()
    };
    let envs = Environments::new(places, owner, None);
    let mut doing = Doing {
        base: settles.base.clone(),
        envs: vec![envs.local(&base.join("w")).await.unwrap()],
        snapshots: Vec::new(),
    };
    let mut told = Vec::new();
    for step in case["steps"].as_array().unwrap() {
        let step = step.as_array().unwrap();
        if step[0].as_u64().unwrap() as usize >= doing.envs.len() {
            told.push(json!("no such environment"));
            continue;
        }
        let came = match doing.does(step).await {
            Ok(came) => json!({"ok": came}),
            Err(why) => json!({"error": [why.kind, why.message]}),
        };
        told.push(settles.value(&came));
    }
    doing.envs[0].close().await;
    envs.close().await;
    let mut left = Vec::new();
    standing(base, &settles, &mut left);
    (told, left)
}

/// What was recorded on Linux, as this system says it: a `..` is no name to move, which Linux says
/// is busy and macOS is no argument.
fn here(then: &Value) -> Value {
    let said = then["error"][1].as_str().unwrap_or_default();
    if cfg!(target_os = "linux") || !said.contains("/.. to ") {
        return then.clone();
    }
    let said = said.replace("Device or resource busy", "Invalid argument");
    json!({"error": [then["error"][0], said]})
}

/// The `env.*` calls of `protocol/flow/openrpc.json`, and REQ-FLOW-019 for what they refuse with.
#[test]
fn the_local_environment_does_to_random_trees_what_the_python_one_did() {
    // Every file there is, so that more may be recorded beside the ones kept.
    let beside = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/differential/envs");
    let recorded = fs::read_dir(beside).unwrap().map(|one| one.unwrap().path());
    let recorded = recorded.filter(|one| one.extension().is_some_and(|one| one == "jsonl"));
    let recorded: Vec<_> = recorded
        .map(|one| fs::read_to_string(one).unwrap())
        .collect();
    assert!(!recorded.is_empty());
    // One directory for every case, in turn: it holds the home, which is this process's.
    let held = tempfile::TempDir::new().unwrap();
    let base = held.path().canonicalize().unwrap().join("envs-case");
    let (home, state) = (base.join("home"), base.join("state"));
    let set = [
        ("PATH", "/usr/bin:/bin"),
        ("LANG", "C.UTF-8"),
        ("HOME", home.to_str().unwrap()),
        ("XDG_STATE_HOME", state.to_str().unwrap()),
        ("GIT_CONFIG_NOSYSTEM", "1"),
        ("GIT_AUTHOR_DATE", "2020-01-01T00:00:00Z"),
        ("GIT_COMMITTER_DATE", "2020-01-01T00:00:00Z"),
    ];
    for (name, value) in set {
        // SAFETY: nothing else runs in this process yet.
        unsafe { std::env::set_var(name, value) };
    }
    nix::sys::stat::umask(nix::sys::stat::Mode::from_bits_truncate(0o022));
    let runtime = tokio::runtime::Runtime::new().unwrap();
    let mut differs = Vec::new();
    let cases = recorded.iter().flat_map(|one| one.lines().enumerate());
    for (number, line) in cases {
        if number == 0 {
            // Each was recorded in a directory of its own, which a case may write beside itself in.
            for one in fs::read_dir(base.parent().unwrap()).unwrap() {
                let one = one.unwrap().path();
                fs::remove_dir_all(&one)
                    .or_else(|_| fs::remove_file(&one))
                    .unwrap();
            }
        }
        let case: Value = serde_json::from_str(line).unwrap();
        fs::create_dir(&base).unwrap();
        let (told, left) = runtime.block_on(does(&base, &case));
        fs::remove_dir_all(&base).unwrap();
        let then: Vec<Value> = case["told"].as_array().unwrap().iter().map(here).collect();
        for (at, (now, then)) in told.iter().zip(&then).enumerate() {
            if now != then {
                let step = &case["steps"][at];
                differs.push(format!("{number}: {step}\n  then {then}\n  now  {now}"));
            }
        }
        for (one, of, word) in [
            (&left, case["left"].as_array().unwrap(), "is there now"),
            (case["left"].as_array().unwrap(), &left, "was there then"),
        ] {
            let missing = one.iter().filter(|each| !of.contains(each));
            differs.extend(missing.map(|each| format!("{number}: {each} {word}")));
        }
    }
    assert!(
        differs.is_empty(),
        "{}:\n{}",
        differs.len(),
        differs.join("\n")
    );
}
