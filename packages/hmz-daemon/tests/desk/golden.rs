//! Trees made at random and asked about, against what the desk written in Python answered of
//! the same ones: `golden.json`, which `oracle.py` writes.

use std::path::{Path, PathBuf};

use base64::{Engine, engine::general_purpose::STANDARD};
use serde_json::{Value, json};

use crate::machine::Machine;
use crate::running::{Client, going};
use crate::{TOOLS, bare};

const GOLDEN: &str = include_str!("golden.json");

/// What the programs a tree is made and asked with are given, as `oracle.py` gives them.
const ENVIRONMENT: &[(&str, &str)] = &[
    ("GIT_CONFIG_GLOBAL", "/dev/null"),
    ("GIT_CONFIG_NOSYSTEM", "1"),
    ("GIT_AUTHOR_DATE", "2026-01-02T03:04:05Z"),
    ("GIT_COMMITTER_DATE", "2026-01-02T03:04:05Z"),
    ("LC_ALL", "C.UTF-8"),
];

/// Does one step a tree is made by, as `oracle.py` did. One that cannot be done is not.
fn made(root: &Path, step: &[&str]) {
    if step[0] == "git" {
        let mut git = std::process::Command::new("git");
        git.args(&step[1..]).current_dir(root);
        git.envs(ENVIRONMENT.iter().copied()).output().unwrap();
        return;
    }
    let at = root.join(step[1]);
    let above = |at: &Path| std::fs::create_dir_all(at.parent().unwrap());
    let _ = match step[0] {
        "put" => above(&at).and_then(|()| std::fs::write(&at, STANDARD.decode(step[2]).unwrap())),
        "remove" => std::fs::remove_file(&at),
        "move" => {
            let to = root.join(step[2]);
            if to.symlink_metadata().is_ok() {
                return;
            }
            above(&to).and_then(|()| std::fs::rename(&at, to))
        }
        _ => std::os::unix::fs::symlink(step[2], &at),
    };
}

/// An answer as any machine gives it: when a file changed is left out.
fn plain(said: Value, root: &str) -> Value {
    match said {
        Value::Object(said) => {
            let is_dir = said.get("kind") == Some(&json!("dir"));
            let kept = said
                .into_iter()
                .filter(|(key, _)| key != "mtime" && !(is_dir && key == "size"));
            kept.map(|(key, value)| (key, plain(value, root))).collect()
        }
        Value::Array(some) => some.into_iter().map(|one| plain(one, root)).collect(),
        Value::String(text) => json!(zoned(&text).replace(root, "<held>")),
        said => said,
    }
}

/// A date of no offset as a new Git writes it, where an older one, as that of a Mac is, writes the
/// offset out.
pub fn zoned(date: &str) -> String {
    match date.strip_suffix("+00:00") {
        Some(at) if at.contains('T') => format!("{at}Z"),
        _ => date.to_owned(),
    }
}

/// What a tool lists is in the order a directory happens to be in, in either.
fn ordered(answer: &mut Value) {
    for key in ["paths", "matches"] {
        if let Some(some) = answer.get_mut(key).and_then(Value::as_array_mut) {
            some.sort_by_key(ToString::to_string);
        }
    }
}

async fn asked(client: &Client, method: &str, said: Value) -> Value {
    match method.strip_prefix("hosts.env.") {
        Some(does) => client.outside(does, said).await,
        None => client.asked(method, client.here(said)).await,
    }
}

#[tokio::test(flavor = "multi_thread")]
async fn random_trees_are_answered_of_as_they_were() {
    let golden: Vec<Value> = serde_json::from_str(GOLDEN).unwrap();
    let mut wrong = Vec::new();
    for tree in golden.iter().filter(|one| one.get("seed").is_some()) {
        let held = tempfile::tempdir().unwrap();
        let held: PathBuf = held.path().canonicalize().unwrap().join("held");
        let root = held.join("tree");
        for one in [root.clone(), held.join("home")] {
            std::fs::create_dir_all(one).unwrap();
        }
        for step in tree["steps"].as_array().unwrap() {
            let step: Vec<&str> = step
                .as_array()
                .unwrap()
                .iter()
                .map(|one| one.as_str().unwrap())
                .collect();
            made(&root, &step);
        }
        let mut machine: Machine = bare(&root, &held.join("tools"), TOOLS);
        let given = ENVIRONMENT
            .iter()
            .map(|(name, value)| ((*name).to_owned(), (*value).to_owned()));
        machine.env.extend(given);
        machine.home = held.join("home");
        let (_doing, client) = going(machine).await;
        for one in tree["asks"].as_array().unwrap() {
            let method = one[0].as_str().unwrap();
            let mut answer = asked(&client, method, one[1].clone()).await;
            let wanted = &one[2];
            let was_done = answer["ok"] == true;
            answer.as_object_mut().unwrap().shift_remove("ok");
            ordered(&mut answer);
            let mut answer = plain(answer, held.to_str().unwrap());
            let mut wanted = wanted.clone();
            if wanted.is_object() {
                ordered(&mut wanted);
            }
            let same = match &wanted {
                Value::Null => !was_done,
                Value::String(why) => !was_done && answer["why"] == *why,
                wanted => was_done && answer == *wanted,
            };
            if !same {
                answer["ok"] = json!(was_done);
                wrong.push(format!(
                    "{}: {} {}\n  is  {answer}\n  was {wanted}",
                    tree["seed"], method, one[1]
                ));
            }
        }
    }
    assert!(
        wrong.is_empty(),
        "{} differ\n{}",
        wrong.len(),
        wrong[..wrong.len().min(30)].join("\n")
    );
}
