//! Partial clones, shown and changed with nothing fetched from the server they name, by a git that
//! can be told so and by one that cannot.

use std::path::Path;

use serde_json::{Value, json};

use crate::common::partial::{Partial, is_told_to_fetch_nothing, older};
use crate::common::pythons::script;
use crate::machine::Machine;
use crate::running::going;
use crate::{TOOLS, bare, bytes, put};

/// What is asked of a machine that has a partial clone, besides.
const MORE: &[&str] = &["awk", "sort"];

fn machines(root: &Path) -> [(Partial, Machine); 2] {
    ["newer", "older"].map(|name| {
        let beside = root.join(name);
        std::fs::create_dir_all(&beside).unwrap();
        let clone = Partial::new(&beside.join("work"), &beside);
        let tools: Vec<&str> = TOOLS.iter().chain(MORE).copied().collect();
        let tools: Vec<&str> = tools.into_iter().filter(|one| *one != "git").collect();
        let at = beside.join("tools");
        let machine = if name == "older" {
            older(&at);
            bare(&clone.at, &at, &tools)
        } else {
            let tools: Vec<&str> = tools.into_iter().chain(["git"]).collect();
            bare(&clone.at, &at, &tools)
        };
        (clone, machine)
    })
}

/// REQ-DAEMON-060: whatever a client asks of it.
#[tokio::test]
async fn nothing_is_fetched_to_show_or_change_a_partial_clone() {
    let root = tempfile::tempdir().unwrap();
    for (clone, machine) in machines(root.path()) {
        // An index of files the clone left out.
        clone.git(&["read-tree", &clone.first]);
        let (_doing, client) = going(machine).await;
        let said = client.asks("env.git.status", json!({})).await;
        let states: Vec<String> = said["files"]
            .as_array()
            .unwrap()
            .iter()
            .map(|one| {
                [&one["index"], &one["path"]]
                    .map(|one| one.as_str().unwrap())
                    .concat()
            })
            .collect();
        for one in ["Ma", "Ab", "Dc", "?c"] {
            assert!(states.iter().any(|state| state == one), "{one}: {said}");
        }
        let said = client.asks("env.git.log", json!({})).await;
        assert_eq!(said["commits"].as_array().unwrap().len(), 3);

        let why = |what: &str, how: &str| {
            format!(
                "this partial clone is without what {what}, and nothing is fetched to show it: \
                 `{how}`, run there, fetches it"
            )
        };
        for (staged, how) in [(false, "git diff"), (true, "git diff --cached")] {
            let said = json!({"path": "a", "staged": staged});
            let refused = client.refused("env.git.diff", said).await;
            assert_eq!(refused, why("a is in the index", how));
        }
        let gone = json!({"path": "c", "staged": true});
        let said = client.asks("env.git.diff", gone).await;
        assert_eq!(
            bytes(&said["old"])
                .iter()
                .filter(|one| **one == b'\n')
                .count(),
            201
        );
        assert_eq!(said["new"], Value::Null);
        let said = client.asks("env.git.diff", json!({"path": "nope"})).await;
        assert_eq!((&said["old"], &said["new"]), (&Value::Null, &Value::Null));

        put(&clone.at, "a", "mine\n");
        let paths = json!({"paths": ["a", "b"]});
        let refused = client.refused("env.git.discard", paths.clone()).await;
        assert_eq!(
            refused,
            "this partial clone is without what a, b were in the index, and nothing is fetched to \
             put them back: `git diff`, run there, fetches it"
        );
        assert_eq!(clone.reads("a"), "mine\n");
        clone.git(&["update-index", "--assume-unchanged", "a"]);
        let named = json!({"paths": ["a"]});
        let refused = client.refused("env.git.discard", named).await;
        assert!(refused.contains("is without what a were in"), "{refused}");
        assert_eq!(clone.reads("a"), "mine\n");
        clone.git(&["update-index", "--no-assume-unchanged", "a"]);
        // Nor is anything lost of one it is told to leave out of the worktree. `b`, which it is told
        // so of too, is not there and stays away.
        clone.git(&["update-index", "--skip-worktree", "a", "b"]);
        put(&clone.at, "d", "mine\n");
        let whole = json!({"paths": ["."]});
        let refused = client.refused("env.git.discard", whole).await;
        assert!(refused.contains("is without what a were in"), "{refused}");
        assert!(refused.contains("`git show :FILE`"), "{refused}");
        assert_eq!(clone.reads("a") + &clone.reads("d"), "mine\nmine\n");
        let gone = json!({"paths": ["b", "d"]});
        client.asks("env.git.discard", gone).await;
        assert!(!clone.at.join("b").exists() && !clone.at.join("d").exists());
        clone.git(&["update-index", "--no-skip-worktree", "a", "b"]);
        let refused = client
            .refused("env.git.commit", json!({"message": "four"}))
            .await;
        assert!(refused.contains("could not fetch"), "{refused}");
        assert_eq!(clone.git(&["rev-parse", "HEAD~2"]).trim(), clone.first);

        client
            .asks("env.git.unstage", json!({"paths": ["a", "b", "c"]}))
            .await;
        assert_eq!(clone.git(&["diff", "--cached", "--name-only"]), "");
        client
            .asks("env.git.discard", json!({"paths": ["a"]}))
            .await;
        assert_eq!(clone.reads("a").lines().count(), 102);
        let said = client.asks("env.find", json!({"query": "a"})).await;
        assert!(said.to_string().contains("\"a\""), "{said}");
        client.asks("env.search", json!({"query": "101"})).await;
        assert_eq!((clone.left_out(), clone.is_asked()), (3, false));
    }
}

/// What a commit's hooks reach is theirs to say, wherever git can be told to fetch nothing itself.
#[tokio::test]
async fn the_hooks_of_a_commit_reach_what_they_did() {
    let root = tempfile::tempdir().unwrap();
    let machines = machines(root.path());
    let newer = if is_told_to_fetch_nothing() {
        "any"
    } else {
        ""
    };
    for ((clone, machine), expected) in machines.into_iter().zip([newer, ""]) {
        script(
            &clone.at.join(".git/hooks/pre-commit"),
            "printf %s \"${GIT_ALLOW_PROTOCOL-any}\" >.git/reached",
        );
        let (_doing, client) = going(machine).await;
        let commits = async |message: &str| {
            put(&clone.at, "a", message);
            client.asks("env.git.stage", json!({"paths": ["a"]})).await;
            client
                .asks("env.git.commit", json!({"message": message}))
                .await;
            clone.reads(".git/reached")
        };
        assert_eq!(commits("four").await, expected);
        assert!(!clone.is_asked());
        // One that is no partial clone has nothing to fetch.
        clone.git(&["config", "--remove-section", "remote.origin"]);
        let _ = std::process::Command::new("git")
            .args(["config", "--unset", "extensions.partialclone"])
            .current_dir(&clone.at)
            .status();
        assert_eq!(commits("five").await, "any");
    }
}
