//! Repositories read and changed, and rewound where nobody works.

use std::sync::Arc;
use std::time::Duration;

use hmz_daemon::seam::env::{EnvDriver, Ran};
use serde_json::{Value, json};
use tokio::sync::Notify;

use crate::common::pythons::script;
use crate::golden::zoned;
use crate::machine::Machine;
use crate::running::{Client, going};
use crate::searching::{TR_OF_CHARACTERS, stands_in};
use crate::{TOOLS, b64, bare, bytes, git, hostile, put, repository};

/// Where a link leads is told whole, be it no UTF-8.
#[tokio::test]
async fn a_link_that_leads_to_any_bytes_is_told_whole() {
    use std::os::unix::{ffi::OsStrExt, fs::symlink};
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    repository(&work);
    symlink("before", work.join("link")).unwrap();
    git(&work, &["add", "-A"]);
    git(&work, &["commit", "-q", "-m", "first"]);
    std::fs::remove_file(work.join("link")).unwrap();
    let to = b"caf\xe9/there";
    symlink(std::ffi::OsStr::from_bytes(to), work.join("link")).unwrap();
    let tools = root.path().join("tools");
    let machine = bare(&work, &tools, TOOLS);
    stands_in(&tools, "tr", TR_OF_CHARACTERS);
    let (_doing, client) = going(machine).await;
    let said = client.asks("env.git.diff", json!({"path": "link"})).await;
    assert_eq!(
        said,
        json!({"old": b64("before"), "new": b64(to), "binary": false})
    );
}

#[tokio::test]
async fn a_repository_is_read_and_changed() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    repository(work);
    for name in [
        "changed", "staged", "old name", "gone", "both", "[id].tsx", "i.tsx",
    ] {
        put(work, name, format!("{name}\n"));
    }
    git(work, &["add", "-A"]);
    git(work, &["commit", "-q", "-m", "first"]);
    git(work, &["checkout", "-q", "-b", "theirs"]);
    put(work, "both", "theirs\n");
    git(work, &["commit", "-qam", "theirs"]);
    git(work, &["checkout", "-q", "main"]);
    put(work, "both", "ours\n");
    git(work, &["commit", "-qam", "ours"]);
    git(work, &["merge", "-q", "theirs"]);
    put(work, "changed", "changed again\n");
    put(work, "staged", "staged again\n");
    git(work, &["add", "staged"]);
    git(work, &["mv", "old name", "new name"]);
    std::fs::remove_file(work.join("gone")).unwrap();
    put(work, "fresh/file", "\u{fffd}\n");
    put(work, "sub/x", "");
    let (doing, client) = going(Machine::at(work)).await;
    let status = async || client.asks("env.git.status", json!({})).await;
    let states = async || -> Vec<String> {
        let said = status().await;
        let files = said["files"].as_array().unwrap().iter();
        files
            .map(|one| {
                [&one["index"], &one["worktree"], &one["path"]]
                    .map(|one| one.as_str().unwrap())
                    .concat()
            })
            .collect()
    };
    let said = status().await;
    assert_eq!(
        said["root"],
        git(work, &["rev-parse", "--show-toplevel"]).trim()
    );
    assert_eq!(
        (&said["branch"], &said["upstream"]),
        (&json!("main"), &Value::Null)
    );
    assert_eq!(said["head"], git(work, &["rev-parse", "HEAD"]).trim());
    let file = |path: &str| {
        said["files"]
            .as_array()
            .unwrap()
            .iter()
            .find(|one| one["path"] == path)
            .unwrap()
            .clone()
    };
    assert_eq!(
        file("both"),
        json!({"path": "both", "index": "U", "worktree": "U", "state": "conflict"})
    );
    assert_eq!(
        file("new name"),
        json!({"path": "new name", "index": "R", "worktree": ".", "state": "changed", "orig": "old name"})
    );
    assert_eq!(file("fresh/file")["state"], "untracked");
    assert_eq!(
        (&file("gone")["index"], &file("gone")["worktree"]),
        (&json!("."), &json!("D"))
    );

    let diff = async |path: &str, staged: bool| {
        let said = client
            .asks("env.git.diff", json!({"path": path, "staged": staged}))
            .await;
        let side = |one: &Value| {
            one.as_str()
                .map(|_| String::from_utf8_lossy(&bytes(one)).into_owned())
        };
        (
            side(&said["old"]),
            side(&said["new"]),
            said["binary"] == true,
        )
    };
    let text = |one: &str| Some(one.to_owned());
    assert_eq!(
        diff("changed", false).await,
        (text("changed\n"), text("changed again\n"), false)
    );
    assert_eq!(
        diff("staged", true).await,
        (text("staged\n"), text("staged again\n"), false)
    );
    assert_eq!(
        diff("new name", true).await,
        (text("old name\n"), text("old name\n"), false)
    );
    assert_eq!(diff("fresh/file", false).await.0, None);
    assert_eq!(diff("gone", false).await, (text("gone\n"), None, false));
    let (ours, conflicted, _) = diff("both", false).await;
    assert_eq!(ours, text("ours\n"));
    assert!(conflicted.unwrap().contains("<<<<<<<"));
    put(work, "picture", b"\x89PNG\0\x01");
    assert!(diff("picture", false).await.2);
    std::fs::File::create(work.join("huge"))
        .unwrap()
        .set_len((8 << 20) + 1)
        .unwrap();
    assert_eq!(diff("huge", false).await, (None, None, true));
    std::fs::remove_file(work.join("huge")).unwrap();
    std::os::unix::fs::symlink("changed", work.join("link")).unwrap();
    assert_eq!(diff("link", false).await.1, text("changed"));

    // A path is a file's name, never a pattern.
    put(work, "[id].tsx", "x\n");
    put(work, "i.tsx", "x\n");
    client
        .asks(
            "env.git.stage",
            json!({"paths": ["[id].tsx", "gone", "both"]}),
        )
        .await;
    let now = states().await;
    for one in ["M.[id].tsx", ".Mi.tsx", "D.gone"] {
        assert!(now.iter().any(|said| said == one), "{one} in {now:?}");
    }
    let used = client.told(|one| one["what"] == "staged").await;
    assert!(used.get("path").is_none());
    client
        .asks("env.git.unstage", json!({"paths": ["[id].tsx"]}))
        .await;
    assert_eq!(
        client.told(|one| one["what"] == "unstaged").await["path"],
        "[id].tsx"
    );
    assert!(states().await.contains(&".M[id].tsx".to_owned()));
    client
        .asks(
            "env.git.discard",
            json!({"paths": ["[id].tsx", "changed", "fresh"]}),
        )
        .await;
    let now = states().await;
    assert!(
        !now.iter()
            .any(|one| one.contains("[id]") || one.contains("changed") || one.contains("fresh")),
        "{now:?}"
    );
    assert_eq!(std::fs::read(work.join("i.tsx")).unwrap(), b"x\n");
    assert!(!work.join("fresh").exists());
    client.told(|one| one["what"] == "discarded").await;

    let head = client
        .asks("env.git.commit", json!({"message": "second\n\nbody"}))
        .await["head"]
        .clone();
    assert_eq!(head, git(work, &["rev-parse", "HEAD"]).trim());
    let amended = client
        .asks(
            "env.git.commit",
            json!({"message": "-m better", "amend": true}),
        )
        .await;
    assert_ne!(amended["head"], head);
    client.told(|one| one["what"] == "committed").await;
    let log = client.asks("env.git.log", json!({"limit": 2})).await;
    let commits = log["commits"].as_array().unwrap();
    assert_eq!(commits.len(), 2);
    assert_eq!(
        (&commits[0]["hash"], &commits[0]["subject"]),
        (&amended["head"], &json!("-m better"))
    );
    assert_eq!(
        (
            &commits[0]["author"],
            commits[0]["parents"].as_array().unwrap().len()
        ),
        (&json!("Ada"), 2)
    );
    let date = zoned(commits[1]["date"].as_str().unwrap());
    assert_eq!(
        (&commits[1]["subject"], date.as_str()),
        (&json!("ours"), "2026-01-02T03:04:05Z")
    );
    let no = client
        .refused("env.git.commit", json!({"message": "nothing"}))
        .await;
    assert!(
        no.contains("nothing added to commit") || no.contains("no changes added"),
        "{no}"
    );
    let no = client
        .refused("env.git.commit", json!({"message": " \n"}))
        .await;
    assert_eq!(no, "a commit needs a message");
    let no = client
        .refused("env.git.stage", json!({"paths": ["nope"]}))
        .await;
    assert!(no.contains("nope"), "{no}");
    for paths in [json!([]), json!([""]), json!([1])] {
        let no = client
            .refused("env.git.stage", json!({ "paths": paths }))
            .await;
        assert_eq!(no, "paths are a list of paths");
    }
    // Nothing is locked for looking, nothing typed is read as code, and only what
    // `effects.yaml` allows is exported.
    let allowed = include_str!("../../../../protocol/daemon/effects.yaml");
    for argv in doing.machine(0).ran.lock().unwrap().iter() {
        assert_eq!(argv[..2], ["/bin/sh", "-c"]);
        assert!(argv[2].contains("--no-optional-locks"));
        let named = argv[2].split(|one: char| !(one.is_ascii_uppercase() || one == '_'));
        for name in named.filter(|one| one.starts_with("GIT_")) {
            assert!(
                allowed
                    .lines()
                    .any(|line| line.split('#').next().unwrap().trim() == format!("- {name}")),
                "{name} is not allowed"
            );
        }
    }
}

#[tokio::test]
async fn a_repository_with_no_commit_and_a_directory_in_none_are_read() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let (_doing, client) = going(Machine::at(&work)).await;
    for (method, said) in [
        ("env.git.status", json!({})),
        ("env.git.log", json!({})),
        ("env.git.diff", json!({"path": "a"})),
        ("env.git.commit", json!({"message": "m"})),
    ] {
        let no = client.refused(method, said).await;
        assert_eq!(no, "repo: this environment has no git.");
    }
    git(&work, &["init", "-q", "-b", "trunk"]);
    put(&work, "a", "a\n");
    client.asks("env.git.stage", json!({"paths": ["a"]})).await;
    let said = client.asks("env.git.status", json!({})).await;
    assert_eq!(
        (&said["branch"], &said["head"]),
        (&json!("trunk"), &Value::Null)
    );
    assert_eq!(
        client.asks("env.git.log", json!({})).await["commits"],
        json!([])
    );
    let said = client
        .asks("env.git.diff", json!({"path": "a", "staged": true}))
        .await;
    assert_eq!(
        said,
        json!({"old": null, "new": b64("a\n"), "binary": false})
    );
    client
        .asks("env.git.unstage", json!({"paths": ["a"]}))
        .await;
    let said = client.asks("env.git.status", json!({})).await;
    assert_eq!(said["files"][0]["state"], "untracked");
    // Though it was written to since it was staged, which git would have nobody lose.
    client.asks("env.git.stage", json!({"paths": ["a"]})).await;
    put(&work, "a", "more\n");
    client
        .asks("env.git.unstage", json!({"paths": ["a"]}))
        .await;
    let said = client.asks("env.git.status", json!({})).await;
    assert_eq!(said["files"][0]["state"], "untracked");
    assert_eq!(std::fs::read_to_string(work.join("a")).unwrap(), "more\n");
}

/// Looking at a repository starts no program its settings name, whoever wrote them: they may be an
/// agent's, and who looks is not. A clean filter is the one that status does start, since what
/// large file storage keeps would else be said to be changed.
#[tokio::test]
async fn looking_at_a_repository_runs_nothing_of_it() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    repository(&work);
    put(&work, "a", "a needle\n");
    put(&work, "b", "one\n");
    put(&work, ".gitattributes", "* diff=x\n");
    git(&work, &["add", "."]);
    git(&work, &["commit", "-qm", "some"]);
    let mark = hostile(&work, root.path());
    put(&work, "a", "another needle\n");
    git(&work, &["-c", "core.fsmonitor=false", "add", "a"]);
    put(&work, "b", "two\n");
    let ran = || std::fs::read_to_string(&mark).unwrap_or_default();
    std::fs::remove_file(&mark).ok();
    for machine in [
        Machine::at(&work),
        bare(&work, &root.path().join("tools"), TOOLS),
    ] {
        let (_doing, client) = going(machine).await;
        let said = client.asks("env.git.status", json!({})).await;
        assert_eq!(said["files"].as_array().unwrap().len(), 2, "{said}");
        assert_eq!(ran(), "", "status");
        for staged in [false, true] {
            let said = json!({"path": if staged { "a" } else { "b" }, "staged": staged});
            let said = client.asks("env.git.diff", said).await;
            assert_ne!(said["old"], said["new"]);
            assert_eq!(ran(), "", "diff, staged {staged}");
        }
        let said = client.asks("env.git.log", json!({})).await;
        assert_eq!(said["commits"][0]["subject"], "signed", "{said}");
        assert_eq!(ran(), "", "log");
        client.asks("env.find", json!({})).await;
        assert_eq!(ran(), "", "find");
        for glob in ["", "a"] {
            let said = json!({"query": "needle", "glob": glob});
            client.asks("env.search", said).await;
            assert_eq!(ran(), "", "search in {glob:?}");
        }
    }
}

/// REQ-DAEMON-034: nothing is rewound under an agent whose turn is open there.
#[tokio::test]
async fn req_daemon_034_nothing_is_rewound_under_a_working_agent() {
    let root = tempfile::tempdir().unwrap();
    let elsewhere = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let said = client.asks("env.git.snapshots", json!({})).await;
    assert_eq!(said["snapshots"], json!(["refs/hmz/snapshots/a"]));
    let rewinds = json!({"ref": "refs/hmz/snapshots/a"});
    let far = doing.opens("reader", &Machine::at(elsewhere.path()));
    let near = doing.opens("builder", &Machine::at(root.path()));
    doing.says(&far, "begins");
    client.asks("env.git.rewind", rewinds.clone()).await;
    doing.says(&near, "begins");
    let refused = client
        .asked("env.git.rewind", client.here(rewinds.clone()))
        .await;
    assert_eq!(refused["why"], "builder is working here; stop it first");
    assert_eq!(refused.get("code").unwrap_or(&json!(409)), 409);
    assert_eq!(doing.machine(0).rewound.lock().unwrap().len(), 1);
    doing.says(&near, "ends");
    client.asks("env.git.rewind", rewinds).await;
    assert_eq!(
        *doing.machine(0).rewound.lock().unwrap(),
        ["refs/hmz/snapshots/a"; 2]
    );
    client.told(|one| one["what"] == "rewound").await;
    let no = client
        .refused("env.git.rewind", json!({"ref": "nope"}))
        .await;
    assert_eq!(no, "could not rewind it: git knows no commit nope");
    let no = client.refused("env.git.rewind", json!({"ref": ""})).await;
    assert_eq!(no, "what to rewind to is said");
}

/// A path is a file's name, never a pattern: what it would match beside it is let be.
#[tokio::test]
async fn a_path_is_the_name_of_one_file() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    repository(work);
    let every = ["*", "[id].tsx", "i.tsx", "other"];
    let writes = |text: &str| every.map(|name| put(work, name, text));
    writes("kept\n");
    git(work, &["add", "-A"]);
    git(work, &["commit", "-qm", "first"]);
    writes("changed\n");
    let (_doing, client) = going(Machine::at(work)).await;
    let staged = || git(work, &["diff", "--cached", "--name-only"]);
    let does = async |what: &str, path: &str| {
        let said = json!({"paths": [path]});
        client.asks(&format!("env.git.{what}"), said).await;
    };
    git(work, &["add", "-A"]);
    does("unstage", "[id].tsx").await;
    assert_eq!(staged(), "*\ni.tsx\nother\n");
    does("unstage", "*").await;
    assert_eq!(staged(), "i.tsx\nother\n");
    git(work, &["reset", "-q"]);
    does("discard", "*").await;
    let held = every.map(|name| std::fs::read_to_string(work.join(name)).unwrap());
    assert_eq!(held, ["kept\n", "changed\n", "changed\n", "changed\n"]);
}

/// Of a directory, what is tracked is put back as the index has it, and what git knows nothing of
/// is removed; but nothing git ignores, and nothing beside it.
#[tokio::test]
async fn a_directory_discarded_is_put_back_and_cleared_of_what_is_new() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    repository(work);
    put(work, ".gitignore", "*.env\n");
    for name in ["dir/changed", "dir/deep/gone", "dir/staged", "beside"] {
        put(work, name, "kept\n");
    }
    git(work, &["add", "-A"]);
    git(work, &["commit", "-qm", "first"]);
    put(work, "dir/staged", "staged\n");
    git(work, &["add", "dir/staged"]);
    for name in ["dir/changed", "dir/staged", "beside"] {
        put(work, name, "lost\n");
    }
    std::fs::remove_dir_all(work.join("dir/deep")).unwrap();
    for name in ["dir/fresh/deep/x", "dir/new", "dir/my.env", "dirt/new"] {
        put(work, name, "mine\n");
    }
    let (_doing, client) = going(Machine::at(work)).await;
    client
        .asks("env.git.discard", json!({"paths": ["dir"]}))
        .await;
    let held = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
    for (name, holds) in [
        ("dir/changed", "kept\n"),
        ("dir/deep/gone", "kept\n"),
        ("dir/staged", "staged\n"),
        ("dir/my.env", "mine\n"),
        ("dirt/new", "mine\n"),
        ("beside", "lost\n"),
    ] {
        assert_eq!(held(name), holds, "{name}");
    }
    assert!(!work.join("dir/fresh").exists() && !work.join("dir/new").exists());
}

/// What is in a directory in place of a file is unstaged with that file, though git, told both, says
/// that it knows one of them alone.
#[tokio::test]
async fn a_directory_where_a_file_was_is_unstaged_with_that_file() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    repository(work);
    put(work, "file", "was\n");
    put(work, "dir/one", "was\n");
    git(work, &["add", "-A"]);
    git(work, &["commit", "-qm", "first"]);
    std::fs::remove_file(work.join("file")).unwrap();
    std::fs::remove_dir_all(work.join("dir")).unwrap();
    put(work, "file/one", "now\n");
    put(work, "dir", "now\n");
    git(work, &["add", "-A"]);
    let (_doing, client) = going(Machine::at(work)).await;
    let every = ["file", "file/one", "dir", "dir/one"];
    let paths = json!({ "paths": every });
    client.asks("env.git.unstage", paths).await;
    assert_eq!(git(work, &["diff", "--cached", "--name-only"]), "");
    let paths = json!({"paths": ["file", "nowhere"]});
    let no = client.refused("env.git.unstage", paths).await;
    assert!(no.contains("nowhere"), "{no}");
}

/// Two commit at once, and each commit says what was said for it: git writes that down in one
/// file of the repository, whoever is at work.
#[tokio::test(flavor = "multi_thread")]
async fn two_commits_at_once_each_say_their_own() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    repository(work);
    put(work, "file", "one\n");
    git(work, &["add", "-A"]);
    git(work, &["commit", "-qm", "first"]);
    script(&work.join(".git/hooks/commit-msg"), "sleep 0.5");
    put(work, "file", "two\n");
    git(work, &["add", "-A"]);
    let (_doing, alice) = going(Machine::at(work)).await;
    let bob = alice.beside("bob");
    let (one, two) = tokio::join!(
        alice.asks("env.git.commit", json!({"message": "alice's"})),
        async {
            tokio::time::sleep(Duration::from_millis(200)).await;
            let said = json!({"message": "bob's", "amend": true});
            bob.asks("env.git.commit", said).await
        },
    );
    for (of, said) in [(one, "alice's\n"), (two, "bob's\n")] {
        let head = of["head"].as_str().unwrap();
        assert_eq!(git(work, &["log", "-1", "--format=%s", head]), said);
    }
}

/// What stands where the directory of a file to put back was is lost to nobody who did not name it,
/// and a repository of its own is not said to be gone where git leaves it.
#[tokio::test]
async fn a_discard_removes_nothing_it_does_not_name_and_says_what_it_leaves() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    repository(&work);
    for name in ["dir/one", "dir/two", "linked/one", "gone/one", "other"] {
        put(&work, name, "kept\n");
    }
    git(&work, &["add", "-A"]);
    git(&work, &["commit", "-qm", "first"]);
    for name in ["dir", "linked", "gone"] {
        std::fs::remove_dir_all(work.join(name)).unwrap();
    }
    put(&work, "dir", "mine\n");
    // Staged as gone, which somebody may take back as this is discarded.
    put(&work, "gone", "mine\n");
    git(&work, &["rm", "-q", "--cached", "gone/one"]);
    put(&work, "other", "lost\n");
    std::os::unix::fs::symlink("/", work.join("linked")).unwrap();
    let (_doing, client) = going(Machine::at(&work)).await;
    let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
    for (path, way) in [
        ("dir/one", "dir"),
        ("linked/one", "linked"),
        ("gone/one", "gone"),
    ] {
        let paths = json!({"paths": ["other", path]});
        let no = client.refused("env.git.discard", paths).await;
        assert!(
            no.contains(&format!("{way} is in the way of {path}")),
            "{no}"
        );
    }
    assert_eq!(
        (holds("dir"), holds("other")),
        ("mine\n".into(), "lost\n".into())
    );
    assert!(work.join("linked").is_symlink());
    // Named as well, in whichever order, it goes.
    let paths = json!({"paths": ["dir/one", "dir", "linked", "linked/one"]});
    client.asks("env.git.discard", paths).await;
    for name in ["dir/one", "dir/two", "linked/one"] {
        assert_eq!(holds(name), "kept\n", "{name}");
    }

    put(&work, "new/file", "mine\n");
    std::fs::create_dir_all(work.join("new/theirs")).unwrap();
    git(&work.join("new/theirs"), &["init", "-q"]);
    put(&work, "new/theirs/file", "theirs\n");
    let paths = json!({"paths": ["new"]});
    let no = client.refused("env.git.discard", paths).await;
    assert!(no.contains("new/theirs/"), "{no}");
    assert_eq!(holds("new/theirs/file"), "theirs\n");
    // Named beside a file in it, git would say nothing of it.
    let paths = json!({"paths": ["new/theirs", "new/theirs/file"]});
    let no = client.refused("env.git.discard", paths).await;
    assert!(no.contains("new/theirs/"), "{no}");
    assert_eq!(holds("new/theirs/file"), "theirs\n");
    assert!(!work.join("new/file").exists());
    // What it did is told all the same.
    client
        .told(|one| one["what"] == "discarded" && one["path"] == "new")
        .await;
}

/// Git removes a directory whole that stands where a file it puts back was, with what it ignores
/// there, and a repository with all its commits.
#[tokio::test]
async fn a_discard_loses_nothing_in_a_directory_where_a_file_was() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    repository(&work);
    put(&work, ".gitignore", "*.log\n");
    let was = ["file", "odd", "in/file", "vendor", "deep", "other"];
    for name in was {
        put(&work, name, "kept\n");
    }
    git(&work, &["add", "-A"]);
    git(&work, &["commit", "-qm", "first"]);
    for name in &was[..5] {
        std::fs::remove_file(work.join(name)).unwrap();
    }
    let mine = [
        "file/new",
        "file/a.log",
        "odd/new\nline",
        "in/file/new",
        "in/file/a.log",
        "vendor/a.log",
        "deep/er/new",
        "other",
    ];
    for name in mine {
        put(&work, name, "mine\n");
    }
    for name in ["vendor", "deep/er"] {
        git(&work.join(name), &["init", "-q"]);
    }
    let (_doing, client) = going(Machine::at(&work)).await;
    let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
    for (paths, lost) in [
        (json!(["other", "file"]), "file/"),
        (json!(["other", "file", "file/new"]), "file/a.log"),
        (json!(["other", "in"]), "in/file/a.log"),
        (json!(["other", "odd"]), "odd/new"),
        (json!(["other", "vendor", "vendor/a.log"]), "vendor"),
        (json!(["other", "deep", "deep/er"]), "deep/er"),
    ] {
        let paths = json!({ "paths": paths });
        let no = client.refused("env.git.discard", paths).await;
        assert!(no.contains(lost) && no.contains("would be lost"), "{no}");
    }
    for name in mine {
        assert_eq!(holds(name), "mine\n", "{name}");
    }
    assert!(work.join("vendor/.git/HEAD").exists() && work.join("deep/er/.git/HEAD").exists());
    // Named as well, or in a directory that is, it goes.
    std::fs::remove_file(work.join("in/file/a.log")).unwrap();
    let paths = [
        "file",
        "file/new",
        "file/a.log",
        "odd",
        "odd/new\nline",
        "in",
    ];
    let paths = json!({ "paths": paths });
    client.asks("env.git.discard", paths).await;
    for name in &was[..3] {
        assert_eq!(holds(name), "kept\n", "{name}");
    }
}

/// Each `/bin/sh` there may be, with the tools beside it, as a machine of its own; but for those
/// that are not on this one.
fn of_each_shell(work: &std::path::Path, tools: &std::path::Path) -> Vec<Machine> {
    let mut machines = Vec::new();
    for shell in [
        &["/bin/sh"][..],
        &["dash"],
        &["bash", "--posix"],
        &["busybox", "sh"],
    ] {
        let there = std::process::Command::new(shell[0])
            .args(&shell[1..])
            .args(["-c", ":"])
            .status();
        if !there.is_ok_and(|one| one.success()) {
            continue;
        }
        let tools = tools.join(machines.len().to_string());
        std::fs::create_dir(&tools).unwrap();
        stands_in(&tools, "sh", &format!("exec {} \"$@\"", shell.join(" ")));
        for tool in ["find", "xargs"].iter().filter(|_| shell[0] == "busybox") {
            stands_in(&tools, tool, &format!("exec busybox {tool} \"$@\""));
        }
        let mut machine = Machine::at(work);
        let path = std::env::var("PATH").unwrap();
        machine.env = vec![("PATH".to_owned(), format!("{}:{path}", tools.display()))];
        machine.shell = shell.iter().map(|&one| one.to_owned()).collect();
        machines.push(machine);
    }
    machines
}

/// However a path is said, and whatever is said beside it, in every shell.
#[tokio::test]
async fn a_discard_looks_at_each_path_however_it_is_said() {
    let root = tempfile::tempdir().unwrap();
    let root = root.path().canonicalize().unwrap();
    let work = root.join("work");
    std::fs::create_dir(&work).unwrap();
    repository(&work);
    let was = [r"b\c", "file", "dir/one", "way/one", "more/one", "late/x"];
    for name in was {
        put(&work, name, "kept\n");
    }
    git(&work, &["add", "-A"]);
    git(&work, &["commit", "-qm", "first"]);
    let whole = |name: &str| work.join(name).to_str().unwrap().to_owned();
    for machine in of_each_shell(&work, &root) {
        let shell = machine.shell.join(" ");
        git(&work, &["checkout", "-qf", "."]);
        git(&work, &["clean", "-qfdx"]);
        for name in &was[..3] {
            std::fs::remove_file(work.join(name)).unwrap();
        }
        for name in ["way", "more"] {
            std::fs::remove_dir_all(work.join(name)).unwrap();
            put(&work, name, "mine\n");
        }
        for name in [r"b\c/new", "file/new", "dir/one/new", "late/secret.env"] {
            put(&work, name, "mine\n");
        }
        put(&work, "late/.gitignore", "*.env\n");
        git(&work.join("file"), &["init", "-q"]);
        let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
        let (_doing, client) = going(machine).await;
        for (paths, why) in [
            (
                vec!["file".to_owned(), "../z".to_owned()],
                "'../z' is outside repository",
            ),
            (
                vec!["file".to_owned(), "/z".to_owned()],
                "'/z' is outside repository",
            ),
            (vec![whole("file")], "the repository file would be lost"),
            (vec![whole("way/one")], "way is in the way of way/one"),
            (
                vec!["./more//x/../one/".to_owned()],
                "more is in the way of more/one",
            ),
            (
                vec![r"b\c".to_owned()],
                r"b\c is a directory now, and b\c/new would be lost",
            ),
            (vec![".".to_owned()], "the repository file would be lost"),
        ] {
            let said = json!({ "paths": paths });
            let no = client.refused("env.git.discard", said).await;
            assert!(no.contains(why), "{shell}: {paths:?}: {no}");
        }
        for name in [r"b\c/new", "file/new", "dir/one/new", "way", "more"] {
            assert_eq!(holds(name), "mine\n", "{shell}: {name}");
        }
        assert!(work.join("file/.git/HEAD").exists(), "{shell}");
        // What is ignored as this is asked stays, though what ignores it goes.
        let paths = json!({"paths": ["./dir", "late/", whole("way"), "way/one"]});
        client.asks("env.git.discard", paths).await;
        for name in ["dir/one", "way/one"] {
            assert_eq!(holds(name), "kept\n", "{shell}: {name}");
        }
        assert_eq!(holds("late/secret.env"), "mine\n", "{shell}");
        std::fs::remove_dir_all(work.join("file")).unwrap();
        client
            .asks("env.git.discard", json!({"paths": ["."]}))
            .await;
        assert_eq!(holds(r"b\c") + &holds("file"), "kept\nkept\n", "{shell}");
    }
}

/// A list git does not give whole is none to go by.
#[tokio::test]
async fn a_discard_goes_by_no_list_that_git_did_not_end() {
    let root = tempfile::tempdir().unwrap();
    let (work, tools) = (root.path().join("work"), root.path().join("tools"));
    std::fs::create_dir(&work).unwrap();
    std::fs::create_dir(&tools).unwrap();
    repository(&work);
    put(&work, "file", "kept\n");
    git(&work, &["add", "-A"]);
    git(&work, &["commit", "-qm", "first"]);
    std::fs::remove_file(work.join("file")).unwrap();
    put(&work, "file/new", "mine\n");
    let path = std::env::var("PATH").unwrap();
    let mut machine = Machine::at(&work);
    machine.env = vec![("PATH".to_owned(), format!("{}:{path}", tools.display()))];
    let (_doing, client) = going(machine).await;
    let named = json!({"paths": ["file", "file/new"]});
    for fails in ["-s", "status", "-o", "-i"] {
        let script = format!(
            "for one do [ \"$one\" != {fails} ] || exit 1; done\nPATH='{path}'; exec git \"$@\""
        );
        stands_in(&tools, "git", &script);
        client.refused("env.git.discard", named.clone()).await;
        let held = std::fs::read_to_string(work.join("file/new")).unwrap();
        assert_eq!(held, "mine\n", "{fails}");
    }
    std::fs::remove_file(tools.join("git")).unwrap();
    client.asks("env.git.discard", named).await;
    assert_eq!(
        std::fs::read_to_string(work.join("file")).unwrap(),
        "kept\n"
    );
}

/// Thousands of files where one was, each named, as the panel names them all.
#[tokio::test]
async fn a_discard_of_thousands_of_files_is_done_in_time() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    repository(work);
    put(work, "vendor", "kept\n");
    git(work, &["add", "-A"]);
    git(work, &["commit", "-qm", "first"]);
    std::fs::remove_file(work.join("vendor")).unwrap();
    let mut paths = vec!["vendor".to_owned()];
    for n in 0..5000 {
        paths.push(format!("vendor/{}/{n}", n % 7));
        put(work, paths.last().unwrap(), "mine\n");
    }
    let machine = Machine::at(work);
    let (_doing, client) = going(machine).await;
    let since = std::time::Instant::now();
    client
        .asks("env.git.discard", json!({ "paths": paths }))
        .await;
    assert!(
        since.elapsed() < Duration::from_secs(20),
        "{:?}",
        since.elapsed()
    );
    assert_eq!(
        std::fs::read_to_string(work.join("vendor")).unwrap(),
        "kept\n"
    );
}

/// A repository staged where a file was is let be, though somebody unstages it as the discard runs,
/// upon which git would put the file back in its place.
#[tokio::test(flavor = "multi_thread")]
async fn a_discard_and_an_unstage_at_once_come_one_after_the_other() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    repository(work);
    put(work, ".gitattributes", "slow filter=slow\n");
    put(work, "slow", "kept\n");
    put(work, "vendor", "was\n");
    git(work, &["add", "-A"]);
    git(work, &["commit", "-qm", "first"]);
    git(work, &["config", "filter.slow.smudge", "sleep 1; cat"]);
    std::fs::remove_file(work.join("vendor")).unwrap();
    put(work, "vendor/file", "theirs\n");
    let vendor = work.join("vendor");
    repository(&vendor);
    git(&vendor, &["add", "-A"]);
    git(&vendor, &["commit", "-qm", "theirs"]);
    git(work, &["add", "vendor"]);
    put(work, "slow", "lost\n");
    let (_doing, alice) = going(Machine::at(work)).await;
    let bob = alice.beside("bob");
    tokio::join!(
        alice.asks("env.git.discard", json!({"paths": ["slow", "vendor"]})),
        async {
            tokio::time::sleep(Duration::from_millis(500)).await;
            let said = json!({"paths": ["vendor"]});
            bob.asks("env.git.unstage", said).await
        },
    );
    let held = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
    assert_eq!(held("slow"), "kept\n");
    assert_eq!(held("vendor/file"), "theirs\n");
    assert!(vendor.join(".git/HEAD").exists());
}

/// A repository of these files, all committed, be they ignored or not.
fn committed(work: &std::path::Path, files: &[(&str, &str)]) {
    std::fs::create_dir_all(work).unwrap();
    repository(work);
    for (name, holds) in files {
        put(work, name, holds);
    }
    git(work, &["add", "-Af"]);
    git(work, &["commit", "-qm", "first"]);
}

/// A file that is tracked no more, in directories git ignores, is nothing to discard: git itself
/// fails where it is asked of that path alone what it ignores there, and names directories.
#[tokio::test]
async fn a_discard_within_what_is_ignored_does_nothing() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    committed(work, &[(".gitignore", "/d\n"), ("d/e/z", "theirs\n")]);
    git(work, &["rm", "-q", "--cached", "d/e/z"]);
    let (_doing, client) = going(Machine::at(work)).await;
    for path in ["d/e/z", "d/e/gone", "d/e"] {
        let paths = json!({"paths": [path]});
        client.asks("env.git.discard", paths).await;
    }
    let held = std::fs::read_to_string(work.join("d/e/z")).unwrap();
    assert_eq!(held, "theirs\n");
}

/// What git ignores stays, be it by the rules there were as a discard was asked for or by those it
/// puts back.
#[tokio::test]
async fn a_discard_takes_nothing_ignored_before_it_or_after() {
    let root = tempfile::tempdir().unwrap();
    for (n, (at, now, paths)) in [
        (".gitignore", None, &["."][..]),
        (".gitignore", Some("node_modules/\n"), &["."]),
        (
            ".gitignore",
            None,
            &[".gitignore", "web/.env", "web/new", "web/file"],
        ),
        ("web/.gitignore", None, &["web"]),
        ("web/.gitignore", Some("*.key\n!.env\n"), &["web"]),
        ("web/.gitignore", Some("*.env\nnew\nfresh/\n"), &["web"]),
    ]
    .into_iter()
    .enumerate()
    {
        let work = root.path().join(n.to_string());
        let rules = "node_modules/\n.env\n*.key\n";
        committed(&work, &[(at, rules), ("web/file", "kept\n")]);
        for name in [
            "web/.env",
            "web/a.key",
            "web/node_modules/a/b",
            "web/new",
            "web/fresh/new",
        ] {
            put(&work, name, "mine\n");
        }
        put(&work, "web/file", "lost\n");
        match now {
            Some(now) => drop(put(&work, at, now)),
            None => std::fs::remove_file(work.join(at)).unwrap(),
        }
        let (_doing, client) = going(Machine::at(&work)).await;
        client
            .asks("env.git.discard", json!({ "paths": paths }))
            .await;
        let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
        for name in ["web/.env", "web/a.key", "web/node_modules/a/b"] {
            assert!(
                work.join(name).exists(),
                "{name} is gone: {at} {now:?} {paths:?}"
            );
        }
        assert_eq!(
            (holds(at).as_str(), holds("web/file").as_str()),
            (rules, "kept\n")
        );
        // New, but for what was ignored as this was asked.
        let ignored = now.is_some_and(|now| now.contains("new"));
        assert_eq!(
            work.join("web/new").exists(),
            ignored,
            "{at} {now:?} {paths:?}"
        );
    }
}

/// However many files are new beside one that is to stay, each of them goes.
#[tokio::test]
async fn a_discard_beside_what_stays_takes_all_that_is_new() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    committed(work, &[(".gitignore", "*.env\n")]);
    std::fs::remove_file(work.join(".gitignore")).unwrap();
    put(work, "new/a.env", "mine\n");
    for n in 0..5000 {
        put(work, &format!("new/{}/of-many-{n}", n % 7), "new\n");
    }
    let (_doing, client) = going(Machine::at(work)).await;
    let paths = json!({"paths": ["."]});
    client.asks("env.git.discard", paths).await;
    assert_eq!(git(work, &["status", "--porcelain"]), "");
    let holds = std::fs::read_to_string(work.join("new/a.env")).unwrap();
    assert_eq!(holds, "mine\n");
}

/// What is ignored and stands where a directory was is lost to nobody who did not name it, and so
/// is what was ignored until its rules went.
#[tokio::test]
async fn a_discard_takes_nothing_ignored_out_of_its_way() {
    let root = tempfile::tempdir().unwrap();
    for (n, is_ruled) in [true, false].into_iter().enumerate() {
        let work = root.path().join(n.to_string());
        let files = [
            (".gitignore", "build\n*.env\n"),
            ("build/x", "kept\n"),
            ("a/build/x", "kept\n"),
            ("link/build/x", "kept\n"),
            ("file", "kept\n"),
            ("other", "kept\n"),
        ];
        committed(&work, &files);
        for name in ["build", "a/build", "link/build"] {
            std::fs::remove_dir_all(work.join(name)).unwrap();
        }
        put(&work, "build", "mine\n");
        put(&work, "a/build", "mine\n");
        std::os::unix::fs::symlink("/", work.join("link/build")).unwrap();
        std::fs::remove_file(work.join("file")).unwrap();
        put(&work, "file/a.env", "mine\n");
        put(&work, "other", "lost\n");
        if !is_ruled {
            std::fs::remove_file(work.join(".gitignore")).unwrap();
        }
        let (_doing, client) = going(Machine::at(&work)).await;
        let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
        for (path, lost) in [
            ("a", "a/build is in the way"),
            ("link", "link/build is in the way"),
            (".", "would be lost"),
        ] {
            let paths = json!({"paths": [path, "other", ".gitignore"]});
            let no = client.refused("env.git.discard", paths).await;
            assert!(no.contains(lost), "{path}: {no}");
        }
        assert_eq!(holds("build") + &holds("a/build"), "mine\nmine\n");
        assert_eq!(holds("file/a.env") + &holds("other"), "mine\nlost\n");
        assert!(work.join("link/build").is_symlink());
        let paths = json!({"paths": [".", "build", "a/build", "link/build", "file/a.env"]});
        client.asks("env.git.discard", paths).await;
        for (name, was) in files {
            assert_eq!(holds(name), was, "{name}");
        }
    }
}

/// Rules that were written anew as they were are no other rules, for which more would be refused.
#[tokio::test]
async fn a_discard_takes_rules_that_are_the_same_for_the_same() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    committed(work, &[(".gitignore", "*.env\n"), ("file", "kept\n")]);
    std::fs::remove_file(work.join(".gitignore")).unwrap();
    put(work, ".gitignore", "*.env\n");
    std::fs::remove_file(work.join("file")).unwrap();
    put(work, "file/new", "mine\n");
    let (_doing, client) = going(Machine::at(work)).await;
    let paths = json!({"paths": ["."]});
    client.asks("env.git.discard", paths).await;
    let holds = std::fs::read_to_string(work.join("file")).unwrap();
    assert_eq!(holds, "kept\n");
}

/// What `git status` shows as changed is put back, be it the same to git once it is cleaned.
#[tokio::test]
async fn a_discard_puts_back_the_ends_of_lines_and_what_a_filter_changes() {
    let root = tempfile::tempdir().unwrap();
    let filter = [("filter.no.clean", "tr -d x"), ("filter.no.smudge", "cat")];
    for (n, (rules, config, was, now)) in [
        ("*.bat text eol=crlf\n", &[][..], "a\r\nb\r\n", "a\nb\n"),
        ("", &[("core.autocrlf", "true")], "a\r\nb\r\n", "a\nb\n"),
        ("", &[("core.autocrlf", "input")], "a\nb\n", "a\r\nb\r\n"),
        ("*.bat filter=no\n", &filter, "ab\n", "abxx\n"),
        ("*.bat ident\n", &[], "ab $Id$\n", "ab $Id: of another $\n"),
    ]
    .into_iter()
    .enumerate()
    {
        for by in ["run.bat", "."] {
            let work = root.path().join(format!("{n}{}", by.len()));
            std::fs::create_dir(&work).unwrap();
            repository(&work);
            for (name, value) in config {
                git(&work, &["config", name, value]);
            }
            put(&work, ".gitattributes", rules);
            put(&work, "run.bat", was);
            git(&work, &["add", "-A"]);
            git(&work, &["commit", "-qm", "first"]);
            std::fs::remove_file(work.join("run.bat")).unwrap();
            git(&work, &["checkout", "-q", "--", "run.bat"]);
            let was = std::fs::read(work.join("run.bat")).unwrap();
            put(&work, "run.bat", now);
            let (_doing, client) = going(Machine::at(&work)).await;
            client.asks("env.git.discard", json!({"paths": [by]})).await;
            assert_eq!(
                std::fs::read(work.join("run.bat")).unwrap(),
                was,
                "{n} {by}"
            );
            assert_eq!(git(&work, &["status", "--porcelain"]), "", "{n} {by}");
        }
    }
}

/// A machine with git may have no xargs.
#[tokio::test]
async fn a_discard_needs_no_xargs() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    committed(
        &work,
        &[
            ("file", "kept\n"),
            ("other", "kept\n"),
            ("new\nline", "kept\n"),
        ],
    );
    put(&work, "file", "lost\n");
    for name in ["other", "new\nline"] {
        std::fs::remove_file(work.join(name)).unwrap();
        put(&work, &format!("{name}/new"), "mine\n");
    }
    let tools: Vec<&str> = TOOLS
        .iter()
        .copied()
        .filter(|one| *one != "xargs")
        .collect();
    let machine = bare(&work, &root.path().join("tools"), &tools);
    let (_doing, client) = going(machine).await;
    let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
    client
        .asks("env.git.discard", json!({"paths": ["file"]}))
        .await;
    assert_eq!(holds("file"), "kept\n");
    for name in ["other", "new\nline"] {
        let paths = json!({"paths": [name]});
        let no = client.refused("env.git.discard", paths).await;
        assert!(no.contains(&format!("{name} is a directory now")), "{no}");
        let within = format!("{name}/new");
        assert_eq!(holds(&within), "mine\n");
        client
            .asks("env.git.discard", json!({"paths": [name, within]}))
            .await;
        assert_eq!(holds(name), "kept\n");
    }
    std::fs::remove_file(work.join("other")).unwrap();
    std::fs::create_dir(work.join("other")).unwrap();
    repository(&work.join("other"));
    git(
        &work.join("other"),
        &["commit", "-q", "--allow-empty", "-m", "theirs"],
    );
    let paths = json!({"paths": ["."]});
    let no = client.refused("env.git.discard", paths).await;
    assert!(no.contains("the repository other would be lost"), "{no}");
    assert!(work.join("other/.git/HEAD").exists());
}

/// A discard is told of where something was put back, and not where git would put back nothing.
#[tokio::test]
async fn a_discard_that_did_nothing_is_not_told() {
    let root = tempfile::tempdir().unwrap();
    let path = std::env::var("PATH").unwrap();
    let halfway = "for one do [ \"$one\" != restore ] || \
                   { git checkout -q -- one; echo 'stopped halfway' >&2; exit 1; }; done";
    // Git removes a file before it asks what filters it, which may fail.
    let filtered = "true";
    for (n, (does, why)) in [
        ("", "index.lock"),
        (halfway, "stopped halfway"),
        (filtered, "smudge filter"),
    ]
    .into_iter()
    .enumerate()
    {
        let root = root.path().join(n.to_string());
        let (work, tools) = (root.join("work"), root.join("tools"));
        std::fs::create_dir_all(&tools).unwrap();
        committed(&work, &[("one", "kept\n"), ("two", "kept\n")]);
        for name in ["one", "two"] {
            put(&work, name, "lost\n");
        }
        if does.is_empty() {
            put(&work, ".git/index.lock", "");
        }
        if does == filtered {
            put(&work, ".git/info/attributes", "one filter=fails\n");
            git(&work, &["config", "filter.fails.required", "true"]);
            git(&work, &["config", "filter.fails.clean", "cat"]);
            git(&work, &["config", "filter.fails.smudge", "false"]);
        }
        let mut machine = Machine::at(&work);
        machine.env = vec![("PATH".to_owned(), format!("{}:{path}", tools.display()))];
        stands_in(
            &tools,
            "git",
            &format!("PATH='{path}'; {does}\nexec git \"$@\""),
        );
        let (_doing, client) = going(machine).await;
        let no = client
            .refused("env.git.discard", json!({"paths": ["."]}))
            .await;
        assert!(no.contains(why), "{no}");
        let one = std::fs::read_to_string(work.join("one")).ok();
        let left = match does {
            "" => Some("lost\n"),
            _ if does == halfway => Some("kept\n"),
            _ => None,
        };
        assert_eq!(one.as_deref(), left, "{why}");
        // Whatever was told of it is heard before the answer to what is asked next.
        client.asks("env.git.status", json!({})).await;
        let is_told = client.heard().iter().any(|one| one["what"] == "discarded");
        assert_eq!(is_told, !does.is_empty(), "{why}");
    }
}

/// A repository that is tracked as one keeps what is in it, whatever the settings are, and a discard
/// that leaves it as the panel goes on showing it says so, once the rest is done.
#[tokio::test]
async fn a_discard_leaves_a_submodule_to_itself_and_says_so() {
    let root = tempfile::tempdir().unwrap();
    for (n, (has_xargs, recurses)) in [(true, "false"), (true, "true"), (false, "true")]
        .into_iter()
        .enumerate()
    {
        let work = root.path().join(n.to_string());
        let names = ["d/added", "d/edited", "d/moved", "d/gone", "d/same"];
        with_submodules(root.path(), &work, &names);
        git(&work, &["config", "submodule.recurse", recurses]);
        let tools = TOOLS.iter().copied();
        let tools: Vec<&str> = tools.filter(|one| has_xargs || *one != "xargs").collect();
        let machine = bare(&work, &root.path().join(format!("tools{n}")), &tools);
        let (_doing, client) = going(machine).await;
        let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
        let is_told = || {
            client
                .heard()
                .iter()
                .filter(|one| one["what"] == "discarded")
                .count()
        };

        put(&work, "d/added/new", "theirs\n");
        put(&work, "d/edited/file", "theirs\n");
        let second = ["commit", "-q", "--allow-empty", "-m", "second"];
        git(&work.join("d/moved"), &second);
        // Nothing can be done of these, so nothing is told.
        for name in ["d/added", "d/edited", "d/moved"] {
            let no = client
                .refused("env.git.discard", json!({"paths": [name]}))
                .await;
            assert!(no.contains("of its own") && no.ends_with(name), "{no}");
        }
        client.asks("env.git.status", json!({})).await;
        assert_eq!(is_told(), 0);

        put(&work, "d/x", "lost\n");
        std::fs::remove_dir_all(work.join("d/gone")).unwrap();
        let no = client
            .refused("env.git.discard", json!({"paths": ["d"]}))
            .await;
        assert!(
            no.ends_with("of its own: d/added, d/edited, d/moved"),
            "{no}"
        );
        assert_eq!(holds("d/x"), "kept\n");
        assert_eq!(holds("d/added/new"), "theirs\n");
        assert_eq!(holds("d/edited/file"), "theirs\n");
        assert!(work.join("d/gone").is_dir());
        let said = client.asks("env.git.status", json!({})).await;
        let files = said["files"].as_array().unwrap();
        let shown: Vec<&Value> = files.iter().map(|one| &one["path"]).collect();
        assert_eq!(shown, ["d/added", "d/edited", "d/moved"]);
        assert_eq!(is_told(), 1);
        client
            .asks("env.git.discard", json!({"paths": ["d/same"]}))
            .await;
    }
}

/// A repository with a file and, tracked as repositories of their own, these.
fn with_submodules(root: &std::path::Path, work: &std::path::Path, names: &[&str]) {
    let theirs = root.join("theirs");
    if !theirs.exists() {
        committed(&theirs, &[("file", "first\n")]);
    }
    committed(work, &[("d/x", "kept\n")]);
    for name in names {
        let adds = ["-c", "protocol.file.allow=always", "submodule", "add", "-q"];
        git(
            work,
            &[&adds[..], &["--", theirs.to_str().unwrap(), name]].concat(),
        );
    }
    git(work, &["commit", "-qm", "with them"]);
}

/// Where git cannot read a submodule, a discard of the directory it is in does nothing at all.
#[tokio::test]
async fn a_discard_beside_a_submodule_git_cannot_read_does_nothing() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    with_submodules(root.path(), &work, &["d/sub"]);
    put(&work, "d/sub/.git", "gitdir: /nowhere\n");
    put(&work, "d/x", "lost\n");
    put(&work, "d/new", "mine\n");
    let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
    let (_doing, client) = going(Machine::at(&work)).await;
    let no = client
        .refused("env.git.discard", json!({"paths": ["d"]}))
        .await;
    // By which name it is said, and how, is each git's own.
    assert!(no.contains("fatal: ") && no.contains("repository"), "{no}");
    assert_eq!(
        (holds("d/x"), holds("d/new")),
        ("lost\n".into(), "mine\n".into())
    );
    client.refused("env.git.status", json!({})).await;
    assert!(!client.heard().iter().any(|one| one["what"] == "discarded"));
    // It is in nobody's way where it is not in what is named.
    let paths = json!({"paths": ["d/x", "d/new"]});
    client.asks("env.git.discard", paths).await;
    assert_eq!(holds("d/x"), "kept\n");
    assert!(!work.join("d/new").exists());
}

/// A submodule that git is told to say nothing of is not answered for as if it had been discarded
/// where it is named itself; and a directory it is in is discarded without it, as git shows it.
#[tokio::test]
async fn a_discard_says_that_it_leaves_a_submodule_git_is_told_to_ignore() {
    let root = tempfile::tempdir().unwrap();
    for has_xargs in [true, false] {
        let work = root.path().join(format!("work{has_xargs}"));
        with_submodules(
            root.path(),
            &work,
            &[
                "d/ignored",
                "d/edited",
                "d/assumed",
                "d/skipped",
                "d/both",
                "d/gone",
            ],
        );
        let second = ["commit", "-q", "--allow-empty", "-m", "second"];
        for name in ["d/ignored", "d/assumed", "d/skipped", "d/both"] {
            git(&work.join(name), &second);
        }
        put(&work, "d/edited/file", "theirs\n");
        git(&work, &["config", "submodule.d/ignored.ignore", "all"]);
        git(&work, &["config", "submodule.d/edited.ignore", "dirty"]);
        for name in ["d/assumed", "d/both", "d/gone"] {
            git(&work, &["update-index", "--assume-unchanged", name]);
        }
        for name in ["d/skipped", "d/both"] {
            git(&work, &["update-index", "--skip-worktree", name]);
        }
        let tools = TOOLS.iter().copied();
        let tools: Vec<&str> = tools.filter(|one| has_xargs || *one != "xargs").collect();
        let machine = bare(
            &work,
            &root.path().join(format!("tools{has_xargs}")),
            &tools,
        );
        let (_doing, client) = going(machine).await;
        for name in ["d/ignored", "d/edited", "d/assumed", "d/skipped", "d/both"] {
            let no = client
                .refused("env.git.discard", json!({"paths": [name]}))
                .await;
            assert!(no.ends_with(&format!("of its own: {name}")), "{no}");
        }
        client.asks("env.git.status", json!({})).await;
        assert!(!client.heard().iter().any(|one| one["what"] == "discarded"));

        put(&work, "d/x", "lost\n");
        client
            .asks("env.git.discard", json!({"paths": ["d"]}))
            .await;
        assert_eq!(std::fs::read_to_string(work.join("d/x")).unwrap(), "kept\n");
        // The directory of one that is gone is put back.
        std::fs::remove_dir_all(work.join("d/gone")).unwrap();
        client
            .asks("env.git.discard", json!({"paths": ["d/gone"]}))
            .await;
        assert!(work.join("d/gone").is_dir());
    }
}

/// What is within another repository, tracked as one or not, stays, and a discard that names it is
/// refused by the name of that repository once the rest is done.
#[tokio::test]
async fn a_discard_answers_for_nothing_within_another_repository() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    with_submodules(root.path(), &work, &["d/sub", "d/empty"]);
    git(&work, &["submodule", "--quiet", "deinit", "-f", "d/empty"]);
    for name in ["d/nest", "d/nest/inner"] {
        committed(&work.join(name), &[("deep/file", "theirs\n")]);
    }
    // No repository, whatever its name says.
    std::fs::create_dir_all(work.join("d/none/.git")).unwrap();
    let within = [
        ("d/sub/file", "d/sub"),
        ("d/sub/new", "d/sub"),
        ("d/empty/new", "d/empty"),
        ("d/nest/deep/file", "d/nest"),
        ("d/nest/inner/deep/file", "d/nest"),
    ];
    for (name, _) in within {
        put(&work, name, "theirs too\n");
    }
    let (_doing, client) = going(Machine::at(&work)).await;
    for (name, of) in within {
        let no = client
            .refused("env.git.discard", json!({"paths": [name]}))
            .await;
        assert!(no.ends_with(&format!("of its own: {of}")), "{no}");
    }
    client.asks("env.git.status", json!({})).await;
    assert!(!client.heard().iter().any(|one| one["what"] == "discarded"));

    put(&work, "d/x", "lost\n");
    let no = client
        .refused(
            "env.git.discard",
            json!({"paths": ["d/x", "d/sub/file", "d/sub/new"]}),
        )
        .await;
    assert!(no.ends_with("of its own: d/sub"), "{no}");
    assert_eq!(std::fs::read_to_string(work.join("d/x")).unwrap(), "kept\n");
    for (name, _) in within {
        let held = std::fs::read_to_string(work.join(name)).unwrap();
        assert_eq!(held, "theirs too\n", "{name}");
    }
    put(&work, "d/none/file", "mine\n");
    for path in ["d/none/file", "d/none/gone", "d/x"] {
        client
            .asks("env.git.discard", json!({"paths": [path]}))
            .await;
    }
    assert!(!work.join("d/none/file").exists());
}

/// A name that is no UTF-8 cannot be said to its machine: a discard that would have to is refused by
/// that name before anything is done, and any other takes the file as git does.
#[cfg(not(target_os = "macos"))]
#[tokio::test]
async fn a_discard_answers_for_no_name_it_cannot_say() {
    use std::os::unix::ffi::OsStrExt;
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    let odd = work.join(std::ffi::OsStr::from_bytes(b"caf\xe9"));
    committed(work, &[(".gitignore", "*.z\n"), ("file", "kept\n")]);
    std::fs::write(&odd, "kept\n").unwrap();
    git(work, &["add", "-A"]);
    git(work, &["commit", "-qm", "second"]);
    let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
    let (_doing, client) = going(Machine::at(work)).await;
    let refuses = async |paths: &[&str]| {
        let paths = json!({ "paths": paths });
        let no = client.refused("env.git.discard", paths).await;
        assert!(no.contains("caf\u{fffd}") && no.contains("UTF-8"), "{no}");
    };

    put(work, "file", "lost\n");
    std::fs::write(&odd, "lost\n").unwrap();
    refuses(&["file", "caf\u{fffd}"]).await;
    assert_eq!(
        (holds("file").as_str(), std::fs::read(&odd).unwrap()),
        ("lost\n", b"lost\n".to_vec())
    );
    client
        .asks("env.git.discard", json!({"paths": ["."]}))
        .await;
    assert_eq!(
        (holds("file").as_str(), std::fs::read(&odd).unwrap()),
        ("kept\n", b"kept\n".to_vec())
    );

    put(work, "file", "lost\n");
    std::fs::remove_file(&odd).unwrap();
    std::fs::create_dir(&odd).unwrap();
    std::fs::write(odd.join("new"), "mine\n").unwrap();
    refuses(&["."]).await;
    assert_eq!(holds("file"), "lost\n");
    std::fs::remove_dir_all(&odd).unwrap();
    client
        .asks("env.git.discard", json!({"paths": ["."]}))
        .await;

    // Each new file is named to git where one beside it is to stay.
    put(work, "file", "lost\n");
    put(work, ".gitignore", "*.q\n");
    put(work, "new/k.q", "mine\n");
    let new = work
        .join("new")
        .join(std::ffi::OsStr::from_bytes(b"caf\xe9"));
    std::fs::write(&new, "mine\n").unwrap();
    refuses(&["."]).await;
    assert_eq!(holds("file") + &holds(".gitignore"), "lost\n*.q\n");
    assert!(new.exists());
    client
        .asks("env.git.discard", json!({"paths": [".gitignore"]}))
        .await;
    client
        .asks("env.git.discard", json!({"paths": ["."]}))
        .await;
    assert!(!new.exists() && !work.join("new/k.q").exists());
}

/// An absolute path leads there through whatever links it goes, as it does for git; but what it
/// names itself is no link to follow.
#[tokio::test]
async fn a_discard_follows_the_links_an_absolute_path_goes_through() {
    let root = tempfile::tempdir().unwrap();
    let root = root.path().canonicalize().unwrap();
    let work = root.join("real/work");
    committed(&work, &[("dir/one", "kept\n"), ("two", "kept\n")]);
    std::os::unix::fs::symlink(&work, root.join("alias")).unwrap();
    std::os::unix::fs::symlink(root.join("real"), root.join("above")).unwrap();
    std::os::unix::fs::symlink("/", work.join("link")).unwrap();
    let (_doing, client) = going(Machine::at(&work)).await;
    for name in [
        "alias/dir/one",
        "above/work/dir/one",
        "alias/link",
        "above/work/dir/../two",
    ] {
        put(&work, "dir/one", "lost\n");
        put(&work, "two", "lost\n");
        let paths = json!({"paths": [root.join(name).to_str().unwrap()]});
        client.asks("env.git.discard", paths).await;
        let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
        let kept = if name.ends_with("one") {
            "dir/one"
        } else {
            "two"
        };
        assert_eq!(holds(kept) == "kept\n", name != "alias/link", "{name}");
    }
    assert!(!work.join("link").is_symlink());
    for name in ["alias", "nowhere/two", "real/two"] {
        let paths = json!({"paths": [root.join(name).to_str().unwrap()]});
        let no = client.refused("env.git.discard", paths).await;
        assert!(no.contains("is outside repository"), "{name}: {no}");
    }
}

/// A file git is told to take for unchanged is put back where it is named, or a directory it is in.
#[tokio::test]
async fn a_discard_puts_back_what_is_assumed_to_be_unchanged() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    committed(work, &[("dir/one", "kept\n"), ("two", "kept\n")]);
    git(
        work,
        &["update-index", "--assume-unchanged", "dir/one", "two"],
    );
    put(work, "dir/one", "lost\n");
    put(work, "two", "lost\n");
    let (_doing, client) = going(Machine::at(work)).await;
    let paths = json!({"paths": ["dir", "two"]});
    client.asks("env.git.discard", paths).await;
    for name in ["dir/one", "two"] {
        assert_eq!(
            std::fs::read_to_string(work.join(name)).unwrap(),
            "kept\n",
            "{name}"
        );
    }
    // So is a repository that is tracked as one, of which git makes the directory.
    let head = git(work, &["rev-parse", "HEAD"]);
    let entry = format!("160000,{},theirs", head.trim());
    git(work, &["update-index", "--add", "--cacheinfo", &entry]);
    git(work, &["update-index", "--assume-unchanged", "theirs"]);
    put(work, "theirs", "lost\n");
    let paths = json!({"paths": ["theirs"]});
    client.asks("env.git.discard", paths).await;
    assert!(work.join("theirs").is_dir());
}

/// A file git is told to leave out of the worktree is put back all the same where it is there and is
/// named, or a directory it is in; and git is told of it what it was.
#[tokio::test]
async fn a_discard_puts_back_what_git_is_told_to_skip() {
    let root = tempfile::tempdir().unwrap();
    let was = [
        "dir/one",
        "dir/both",
        "dir/new\nline",
        "dir/link",
        "dir/gone",
        "dir/stands",
        "two",
        "other/one",
    ];
    for has_xargs in [true, false] {
        let root = root.path().join(has_xargs.to_string());
        let work = root.join("work");
        committed(&work, &was.map(|name| (name, "kept\n")));
        git(&work, &["update-index", "--assume-unchanged", "dir/both"]);
        let skips = ["update-index", "--skip-worktree"];
        git(&work, &[&skips[..], &was].concat());
        let marks = git(&work, &["ls-files", "-v"]);
        for name in was {
            put(&work, name, "lost\n");
        }
        for name in ["dir/link", "dir/gone", "dir/stands"] {
            std::fs::remove_file(work.join(name)).unwrap();
        }
        std::os::unix::fs::symlink("nowhere", work.join("dir/link")).unwrap();
        put(&work, "dir/stands/new", "mine\n");
        let tools = TOOLS.iter().copied();
        let tools: Vec<&str> = tools.filter(|one| has_xargs || *one != "xargs").collect();
        let (_doing, client) = going(bare(&work, &root.join("tools"), &tools)).await;
        let holds = |name: &str| std::fs::read_to_string(work.join(name)).ok();

        let paths = json!({"paths": ["two"]});
        client.asks("env.git.discard", paths).await;
        assert_eq!(holds("two").as_deref(), Some("kept\n"));
        assert_eq!(holds("dir/one").as_deref(), Some("lost\n"));
        client.told(|one| one["what"] == "discarded").await;

        let paths = json!({"paths": ["dir"]});
        client.asks("env.git.discard", paths).await;
        for name in &was[..4] {
            assert_eq!(holds(name).as_deref(), Some("kept\n"), "{name}");
        }
        assert!(!work.join("dir/link").is_symlink());
        // What is not there stays away, be there a directory in its place or not.
        for name in ["dir/gone", "dir/stands"] {
            assert!(!work.join(name).is_file(), "{name}");
        }
        assert_eq!(holds("other/one").as_deref(), Some("lost\n"));
        assert_eq!(git(&work, &["ls-files", "-v"]), marks);
    }
}

/// A discard of such files that ends early is told where some may have been put back, and not where
/// git did not begin.
#[tokio::test]
async fn a_discard_of_what_git_is_told_to_skip_that_ends_early_is_told() {
    let root = tempfile::tempdir().unwrap();
    for (is_locked, one, why) in [(true, "lost\n", "index.lock"), (false, "kept\n", "smudge")] {
        let work = root.path().join(is_locked.to_string());
        committed(&work, &[("one", "kept\n"), ("two", "kept\n")]);
        git(&work, &["update-index", "--skip-worktree", "one", "two"]);
        for name in ["one", "two"] {
            put(&work, name, "lost\n");
        }
        if is_locked {
            put(&work, ".git/index.lock", "");
        }
        put(&work, ".git/info/attributes", "two filter=fails\n");
        git(&work, &["config", "filter.fails.required", "true"]);
        git(&work, &["config", "filter.fails.clean", "cat"]);
        git(&work, &["config", "filter.fails.smudge", "false"]);
        let (_doing, client) = going(Machine::at(&work)).await;
        let paths = json!({"paths": ["."]});
        let no = client.refused("env.git.discard", paths).await;
        assert!(no.contains(why), "{no}");
        let holds = std::fs::read_to_string(work.join("one")).unwrap();
        assert_eq!(holds, one, "{why}");
        // Whatever was told of it is heard before the answer to what is asked next.
        client.asks("env.git.status", json!({})).await;
        let is_told = client.heard().iter().any(|one| one["what"] == "discarded");
        assert_eq!(is_told, !is_locked, "{why}");
    }
}

/// A sparse checkout gains no file by a discard of all of it, not even one that a link leads to
/// another of. Of a file that is there though it is left out, git forgets that but where it is told
/// to expect such files.
#[tokio::test]
async fn a_discard_does_not_fill_a_sparse_checkout() {
    let root = tempfile::tempdir().unwrap();
    for expects in [false, true] {
        let root = root.path().join(expects.to_string());
        let (work, beside) = (root.join("work"), root.join("beside"));
        let mut files = vec![(".gitignore", "/ignored\n")];
        let names = ["in/one", "out/one", "out/two", "linked/one", "ignored/one"];
        files.extend(names.map(|name| (name, "kept\n")));
        committed(&work, &files);
        let only = ["/in/", "/.gitignore"];
        let set = ["sparse-checkout", "set", "--no-cone"];
        git(&work, &[&set[..], &only].concat());
        let expected = expects.to_string();
        let name = "sparse.expectFilesOutsideOfPatterns";
        git(&work, &["config", name, &expected]);
        put(&beside, "one", "theirs\n");
        for name in ["linked", "ignored"].iter().filter(|_| expects) {
            std::os::unix::fs::symlink(&beside, work.join(name)).unwrap();
        }
        put(&work, "in/one", "lost\n");
        put(&work, "out/one", "lost\n");
        let (_doing, client) = going(Machine::at(&work)).await;
        let paths = json!({"paths": ["."]});
        client.asks("env.git.discard", paths).await;
        let holds = |at: &std::path::Path| std::fs::read_to_string(at).unwrap();
        for name in ["in/one", "out/one"] {
            assert_eq!(holds(&work.join(name)), "kept\n", "{expects}: {name}");
        }
        assert!(!work.join("out/two").exists(), "{expects}");
        let linked = work.join("linked");
        assert!(!linked.is_symlink() && !linked.exists(), "{expects}");
        // What git ignores stays.
        assert_eq!(work.join("ignored").is_symlink(), expects);
        assert_eq!(holds(&beside.join("one")), "theirs\n");
    }
}

/// Where git will not remove what is new, or say what that is, what is changed is put back all the
/// same, and told.
#[tokio::test]
async fn a_discard_that_ends_early_is_told() {
    let root = tempfile::tempdir().unwrap();
    let path = std::env::var("PATH").unwrap();
    for (n, fails) in [
        "[ \"$one\" != clean ]",
        "[ \"$one\" != restore ] || : >../back; [ \"$one\" != -o ] || [ ! -e ../back ]",
    ]
    .into_iter()
    .enumerate()
    {
        let root = root.path().join(n.to_string());
        let (work, tools) = (root.join("work"), root.join("tools"));
        std::fs::create_dir_all(&tools).unwrap();
        committed(&work, &[("file", "kept\n")]);
        put(&work, "file", "lost\n");
        put(&work, "new", "mine\n");
        let mut machine = Machine::at(&work);
        machine.env = vec![("PATH".to_owned(), format!("{}:{path}", tools.display()))];
        let script = format!(
            "for one do {{ {fails}; }} || {{ echo 'will not' >&2; exit 1; }}; done\n\
             PATH='{path}'; exec git \"$@\""
        );
        stands_in(
            &tools,
            "git",
            &script.replace("../back", root.join("back").to_str().unwrap()),
        );
        let (_doing, client) = going(machine).await;
        let paths = json!({"paths": ["."]});
        let no = client.refused("env.git.discard", paths).await;
        assert!(no.contains("will not"), "{no}");
        let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
        assert_eq!(holds("file") + &holds("new"), "kept\nmine\n", "{fails}");
        client.told(|one| one["what"] == "discarded").await;
    }
}

/// A file in conflict is nothing git puts back, so nothing at all is done.
#[tokio::test]
async fn a_discard_with_a_file_in_conflict_does_nothing() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path();
    committed(work, &[("both", "was\n"), ("file", "kept\n")]);
    let entry = git(work, &["ls-files", "-s", "both"]);
    let hash = entry.split_whitespace().nth(1).unwrap().to_owned();
    git(work, &["rm", "-q", "--cached", "both"]);
    let theirs = put(work, ".git/entry", format!("100644 {hash} 2\tboth\n"));
    let fed = std::process::Command::new("git")
        .args(["update-index", "--index-info"])
        .stdin(std::fs::File::open(&theirs).unwrap())
        .current_dir(work)
        .status();
    assert!(fed.unwrap().success());
    put(work, "file", "lost\n");
    put(work, "new", "mine\n");
    let (_doing, client) = going(Machine::at(work)).await;
    for paths in [&["."][..], &["file", "both"], &["new", "both"]] {
        let no = client
            .refused("env.git.discard", json!({ "paths": paths }))
            .await;
        assert!(no.contains("path 'both' is unmerged"), "{no}");
        let holds = |name: &str| std::fs::read_to_string(work.join(name)).unwrap();
        assert_eq!(holds("file") + &holds("new"), "lost\nmine\n", "{paths:?}");
    }
    assert!(!client.heard().iter().any(|one| one["type"] == "env_used"));
}

#[tokio::test]
async fn a_status_says_how_far_a_branch_is_from_its_upstream() {
    let root = tempfile::tempdir().unwrap();
    let (theirs, ours) = (root.path().join("theirs"), root.path().join("ours"));
    std::fs::create_dir(&theirs).unwrap();
    repository(&theirs);
    let commits = |at: &std::path::Path, whose: &str, n: usize| {
        for _ in 0..n {
            git(at, &["commit", "-q", "--allow-empty", "-m", whose]);
        }
    };
    commits(&theirs, "first", 1);
    git(root.path(), &["clone", "-q", "theirs", "ours"]);
    commits(&theirs, "theirs", 3);
    commits(&ours, "ours", 2);
    git(&ours, &["fetch", "-q"]);
    let (_doing, client) = going(Machine::at(&ours)).await;
    let said = client.asks("env.git.status", json!({})).await;
    assert_eq!(
        (&said["upstream"], &said["ahead"], &said["behind"]),
        (&json!("origin/main"), &json!(2), &json!(3))
    );
    // Of no branch, there is none to be ahead of.
    git(&ours, &["checkout", "-q", "--detach"]);
    let said = client.asks("env.git.status", json!({})).await;
    assert_eq!(
        (&said["branch"], &said["upstream"]),
        (&Value::Null, &Value::Null)
    );
    assert_eq!(said["head"], git(&ours, &["rev-parse", "HEAD"]).trim());
}

/// Asks for a rewind of the first environment, beside whom the daemon says to work elsewhere.
async fn rewinds(client: &Client, working: Value) -> Result<(), String> {
    let said = json!({"ref": "refs/hmz/snapshots/a", "working": working});
    let said = client.asked("env.git.rewind", client.here(said)).await;
    match said["ok"] == true {
        true => Ok(()),
        false => Err(said["why"].as_str().unwrap().to_owned()),
    }
}

fn works_here(role: &str) -> Result<(), String> {
    Err(format!("{role} is working here; stop it first"))
}

/// REQ-DAEMON-034: a session works where its turn does now, not where it was opened.
#[tokio::test]
async fn req_daemon_034_a_session_works_where_it_was_moved_to() {
    let (root, elsewhere) = (tempfile::tempdir().unwrap(), tempfile::tempdir().unwrap());
    let (here, there) = (Machine::at(root.path()), Machine::at(elsewhere.path()));
    let (doing, client) = going(Machine::at(root.path())).await;
    let builder = doing.opens("builder", &there);
    builder.relocate(here.placement()).await.unwrap();
    doing.says(&builder, "begins");
    assert_eq!(rewinds(&client, json!([])).await, works_here("builder"));
    doing.says(&builder, "ends");
    builder.relocate(there.placement()).await.unwrap();
    doing.says(&builder, "begins");
    assert_eq!(rewinds(&client, json!([])).await, Ok(()));
}

/// REQ-DAEMON-034: a turn anywhere in what is put back is one working there, whichever host has
/// it, and one in another worktree of the repository is not.
#[tokio::test]
async fn req_daemon_034_a_working_tree_is_one_place() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    repository(&work);
    put(&work, "sub/deep/x", "x\n");
    put(&work, ".gitignore", "ignored\n");
    git(&work, &["add", "-A"]);
    git(&work, &["commit", "-qm", "first"]);
    let trees = [
        "../beside",
        ".hmz/own",
        "ignored/tree",
        "nested",
        "sub/.hmz/own",
        "nested/.hmz/own",
        "other/.hmz/own",
        "nested/ignored/tree",
        "nested/deep/ignored",
        "ignored/tree/own",
        "sub/.hmz/own/ignored",
    ];
    for (n, at) in trees.iter().enumerate() {
        git(
            &work,
            &["worktree", "add", "-q", "-b", &format!("b{n}"), at],
        );
    }
    std::os::unix::fs::symlink(&work, root.path().join("link")).unwrap();
    let (doing, client) = going(Machine::at(&work.join("sub"))).await;
    for (at, is_here) in [
        ("work/sub", true),
        ("work", true),
        ("work/sub/deep", true),
        ("work/ignored", true),
        ("link", true),
        ("link/sub/deep/../..", true),
        ("work/gone", true),
        // Cleaning takes away a repository nothing has it leave be.
        ("work/nested", true),
        ("work/nested/.hmz/own", true),
        // Nor does what is ignored in it save it.
        ("work/nested/ignored/tree", true),
        ("work/nested/deep/ignored", true),
        // REQ-DAEMON-065: every `.hmz/` is left be, that of another workspace too.
        ("work/other/.hmz/own", false),
        ("work/.hmz/own/sub", false),
        ("work/sub/.hmz/own", false),
        ("work/ignored/tree", false),
        ("work/ignored/tree/own", false),
        ("work/sub/.hmz/own/ignored", false),
        ("beside", false),
        ("beside/sub", false),
        ("", false),
        ("work2", false),
    ] {
        let expected = if is_here { works_here("one") } else { Ok(()) };
        let at = root.path().join(at);
        let far = json!([{"of": "e1", "role": "one", "workdir": at}]);
        assert_eq!(rewinds(&client, far).await, expected, "{at:?}, elsewhere");
        let session = doing.opens("one", &Machine::at(&at));
        doing.says(&session, "begins");
        assert_eq!(rewinds(&client, json!([])).await, expected, "{at:?}");
        doing.says(&session, "ends");
    }
}

/// REQ-DAEMON-034: one that is of no repository, or under a home, is told from others too.
#[tokio::test]
async fn req_daemon_034_a_place_is_told_under_a_home() {
    let home = tempfile::tempdir().unwrap();
    for at in ["work/sub", "other"] {
        std::fs::create_dir_all(home.path().join(at)).unwrap();
    }
    let (_doing, client) = going(Machine::homely(home.path(), "work")).await;
    for (at, is_here) in [("~/work/sub", true), ("~/other", false), ("~", false)] {
        let expected = if is_here { works_here("one") } else { Ok(()) };
        let far = json!([{"of": "e1", "role": "one", "workdir": at}]);
        assert_eq!(rewinds(&client, far).await, expected, "{at}");
    }
}

/// REQ-DAEMON-034: where it cannot be told who works there, nothing is rewound.
#[tokio::test]
async fn req_daemon_034_nothing_is_rewound_where_it_cannot_be_told() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let failed = Ran {
        status: 1,
        stdout: String::new(),
        stderr: "it is lost\n".to_owned(),
    };
    *doing.machine(0).answers.lock().unwrap() = Some(failed);
    let far = json!([{"of": "e1", "role": "one", "workdir": "/elsewhere"}]);
    let why = "whether one is working here cannot be told, so nothing is rewound: it is lost";
    assert_eq!(rewinds(&client, far).await, Err(why.to_owned()));
    assert!(rewinds(&client, json!("nobody")).await.is_err());
    assert!(doing.machine(0).rewound.lock().unwrap().is_empty());
}

/// REQ-DAEMON-034: a turn asked for while the files are put back begins once they are.
#[tokio::test]
async fn req_daemon_034_a_turn_begins_once_the_rewind_is_done() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let session = doing.opens("builder", &Machine::at(root.path()));
    let waits: Arc<(Notify, Notify)> = Arc::default();
    *doing.machine(0).rewinds.lock().unwrap() = Some(waits.clone());
    let begins = async {
        waits.0.notified().await;
        let mut begins = std::pin::pin!(doing.may_begin(&session));
        let early = tokio::time::timeout(Duration::from_millis(100), &mut begins).await;
        assert!(early.is_err(), "it began under the rewind");
        waits.1.notify_one();
        begins.await;
        assert_eq!(doing.machine(0).rewound.lock().unwrap().len(), 1);
    };
    let (rewound, ()) = tokio::join!(rewinds(&client, json!([])), begins);
    assert_eq!(rewound, Ok(()));
    // From then on it is one working there, before it has said a word.
    assert_eq!(rewinds(&client, json!([])).await, works_here("builder"));
}

/// REQ-DAEMON-034: a rewind that outlasts what it is given is killed, and what it writes till it is
/// dead is written over nobody's work: no turn begins, and whoever asked is not answered, before.
#[tokio::test(start_paused = true)]
async fn req_daemon_034_a_turn_begins_once_a_rewind_given_up_is_dead() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let session = doing.opens("builder", &Machine::at(root.path()));
    let waits: Arc<(Notify, Notify)> = Arc::default();
    *doing.machine(0).rewinds.lock().unwrap() = Some(waits.clone());
    let answered = std::cell::Cell::new(false);
    let rewound = async {
        let said = rewinds(&client, json!([])).await;
        answered.set(true);
        said
    };
    let begins = async {
        waits.0.notified().await;
        let mut begins = std::pin::pin!(doing.may_begin(&session));
        let early = tokio::time::timeout(Duration::from_secs(130), &mut begins).await;
        assert!(early.is_err(), "it began as the rewind wrote still");
        assert!(*doing.machine(0).dies.borrow(), "it was not given up");
        assert!(!answered.get(), "it was answered as the rewind wrote still");
        doing.machine(0).dies.send_replace(false);
        begins.await;
    };
    let (rewound, ()) = tokio::join!(rewound, begins);
    let why = "repo: the environment did not answer in time";
    assert_eq!(rewound, Err(why.to_owned()));
}

/// REQ-DAEMON-034: it is waited for as well where its environment was let go of meanwhile.
#[tokio::test(start_paused = true)]
async fn req_daemon_034_a_turn_begins_once_a_rewind_let_go_of_is_dead() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let session = doing.opens("builder", &Machine::at(root.path()));
    let machine = doing.machine(0);
    let waits: Arc<(Notify, Notify)> = Arc::default();
    *machine.rewinds.lock().unwrap() = Some(waits.clone());
    let answered = std::cell::Cell::new(false);
    let rewound = async {
        let said = rewinds(&client, json!([])).await;
        answered.set(true);
        said
    };
    let begins = async {
        waits.0.notified().await;
        doing.drops(0);
        let mut begins = std::pin::pin!(doing.may_begin(&session));
        let early = tokio::time::timeout(Duration::from_secs(10), &mut begins).await;
        assert!(early.is_err(), "it began as the rewind wrote still");
        assert!(*machine.dies.borrow(), "it was not given up");
        assert!(!answered.get(), "it was answered as the rewind wrote still");
        machine.dies.send_replace(false);
        begins.await;
    };
    let (rewound, ()) = tokio::join!(rewound, begins);
    assert_eq!(rewound, Err("That environment has closed.".to_owned()));
}
