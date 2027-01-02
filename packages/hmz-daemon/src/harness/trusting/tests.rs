use std::fs;
use std::os::unix::fs::symlink;
use std::path::Path;

use serde_json::{Value, json};

use super::*;
use crate::coganchor::fake::{Does, FakeController};
use crate::seam::spot::Spot;
use crate::wire::harness::{Runs, Whither};

fn launchers() -> Vec<Launcher> {
    [
        (".claude/settings.json", vec!["hooks.*.*.hooks.*", "env"]),
        (".mcp.json", vec!["mcpServers.*.command"]),
        (".acme/hooks.json", vec![]),
        (".acme/plugins/", vec![]),
    ]
    .into_iter()
    .map(|(path, keys)| Launcher {
        path: path.to_owned(),
        keys: (!keys.is_empty()).then(|| keys.into_iter().map(str::to_owned).collect()),
    })
    .collect()
}

const HOOK: &str =
    r#"{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "x"}]}]}}"#;

fn write(at: &Path, text: &str) {
    fs::create_dir_all(at.parent().unwrap()).unwrap();
    fs::write(at, text).unwrap();
}

/// A repository, and a home beside it that is none of its.
fn repository() -> (tempfile::TempDir, String) {
    let made = tempfile::tempdir().unwrap();
    let repo = made.path().canonicalize().unwrap().join("repo");
    fs::create_dir_all(repo.join(".git")).unwrap();
    (made, repo.to_string_lossy().into_owned())
}

async fn look(start: &str) -> Looked {
    let bounds = Bounds::default();
    looked(&Here, start, &bounds, &launchers()).await.unwrap()
}

fn trusting(looked: &Looked) -> Value {
    let mut settings = json!({});
    trusts(&mut settings, "", looked);
    settings
}

/// REQ-DAEMON-168: each file and setting is named, from the session's directory up to the root.
#[tokio::test]
async fn req_daemon_168_each_file_and_setting_up_to_the_root_is_named() {
    let (_made, repo) = repository();
    let root = Path::new(&repo);
    write(&root.join(".claude/settings.json"), HOOK);
    write(
        &root.join("deep/.mcp.json"),
        r#"{"mcpServers": {"x": {"command": "sh"}}}"#,
    );
    // Settings that start nothing, and a file no launcher names, count for nothing.
    write(
        &root.join("deep/.claude/settings.json"),
        r#"{"permissions": {}}"#,
    );
    write(&root.join("deep/other.json"), HOOK);
    let looked = look(&format!("{repo}/deep")).await;

    assert_eq!(looked.root, repo);
    assert_eq!(
        looked.said(),
        [
            ".claude/settings.json: hooks.*.*.hooks.*",
            "deep/.mcp.json: mcpServers.*.command"
        ]
    );
    assert_eq!(looked.untrusted(&json!({}), "").len(), 2);
}

/// REQ-DAEMON-168: trusted as they are, they are refused again once one of them changes, and a
/// launcher file that comes after is refused alone; one taken away refuses nothing.
#[tokio::test]
async fn req_daemon_168_what_changes_or_comes_after_the_trust_is_refused() {
    let (_made, repo) = repository();
    let root = Path::new(&repo);
    let settings = root.join(".claude/settings.json");
    write(&settings, HOOK);
    write(&root.join(".acme/hooks.json"), "{}");
    let held = trusting(&look(&repo).await);
    assert_eq!(look(&repo).await.untrusted(&held, ""), [""; 0]);
    // Another machine's trust of the same root is none of this one's.
    assert_eq!(look(&repo).await.untrusted(&held, "ssh@box").len(), 2);

    write(
        &root.join(".mcp.json"),
        r#"{"mcpServers": {"x": {"command": "sh"}}}"#,
    );
    assert_eq!(
        look(&repo).await.untrusted(&held, ""),
        [".mcp.json: mcpServers.*.command"]
    );
    fs::remove_file(root.join(".mcp.json")).unwrap();
    fs::remove_file(root.join(".acme/hooks.json")).unwrap();
    assert_eq!(look(&repo).await.untrusted(&held, ""), [""; 0]);

    write(&settings, &HOOK.replace("\"x\"", "\"y\""));
    assert_eq!(
        look(&repo).await.untrusted(&held, ""),
        [".claude/settings.json: hooks.*.*.hooks.*"]
    );
}

/// REQ-DAEMON-168: a link is never followed out of the repository, and what is reached by one
/// cannot be trusted.
#[tokio::test]
async fn req_daemon_168_a_link_out_of_the_repository_is_not_followed() {
    let (made, repo) = repository();
    let outside = made.path().join("outside.json");
    write(&outside, HOOK);
    write(&Path::new(&repo).join(".claude/keep"), "");
    symlink(&outside, Path::new(&repo).join(".claude/settings.json")).unwrap();
    // Nor one on the way to it.
    fs::create_dir_all(made.path().join("elsewhere")).unwrap();
    symlink(
        made.path().join("elsewhere"),
        Path::new(&repo).join(".acme"),
    )
    .unwrap();
    write(&made.path().join("elsewhere/hooks.json"), "{}");

    let looked = look(&repo).await;
    assert_eq!(
        looked.said(),
        [
            ".acme/hooks.json (a link out of the repository)",
            ".acme/plugins/ (a link out of the repository)",
            ".claude/settings.json (a link out of the repository)"
        ]
    );
    let held = trusting(&looked);
    assert_eq!(held, json!({}));
    assert_eq!(looked.untrusted(&held, ""), looked.said());
    assert_eq!(looked.untrustable(), looked.said());
    // One that stays in it is followed.
    fs::remove_file(Path::new(&repo).join(".claude/settings.json")).unwrap();
    write(&Path::new(&repo).join("kept.json"), HOOK);
    symlink(
        "../kept.json",
        Path::new(&repo).join(".claude/settings.json"),
    )
    .unwrap();
    let said = look(&repo).await.said();
    assert!(
        said.contains(&".claude/settings.json: hooks.*.*.hooks.*".to_owned()),
        "{said:?}"
    );
}

/// REQ-DAEMON-168: a directory is read whole, in order, and what its links lead to in the
/// repository with it; one that leads out, or more than is read, cannot be trusted.
#[tokio::test]
async fn req_daemon_168_a_directory_is_told_by_all_it_holds() {
    let (made, repo) = repository();
    let plugins = Path::new(&repo).join(".acme/plugins");
    fs::create_dir_all(&plugins).unwrap();
    assert_eq!(look(&repo).await.said(), [""; 0]);
    write(&plugins.join("b/one.js"), "1");
    write(&plugins.join("a.js"), "2");
    write(&Path::new(&repo).join("src/lib.js"), "3");
    symlink("../../src", plugins.join("along")).unwrap();
    let looked = look(&repo).await;
    assert_eq!(looked.said(), [".acme/plugins/"]);
    assert_eq!(look(&repo).await, looked);
    let held = trusting(&looked);
    assert_eq!(look(&repo).await.untrusted(&held, ""), [""; 0]);
    write(&Path::new(&repo).join("src/lib.js"), "4");
    assert_eq!(look(&repo).await.untrusted(&held, ""), [".acme/plugins/"]);
    let held = trusting(&look(&repo).await);
    write(&plugins.join("b/one.js"), "5");
    assert_eq!(look(&repo).await.untrusted(&held, ""), [".acme/plugins/"]);

    symlink(made.path(), plugins.join("away")).unwrap();
    let looked = look(&repo).await;
    assert_eq!(
        looked.untrustable(),
        [".acme/plugins/ (a link out of the repository)"]
    );
    fs::remove_file(plugins.join("away")).unwrap();
    let deep: std::path::PathBuf = (0..=DEEPEST).map(|one| one.to_string()).collect();
    write(&plugins.join(deep).join("x.js"), "6");
    let looked = look(&repo).await;
    assert_eq!(
        looked.untrustable(),
        [".acme/plugins/ (too large to be trusted)"]
    );
    let held = trusting(&looked);
    assert_eq!(looked.untrusted(&held, ""), looked.untrustable());
}

/// REQ-DAEMON-168: of a file whose settings are named, what those settings say is trusted: another
/// setting of it that changes is not asked about again.
#[tokio::test]
async fn req_daemon_168_what_a_setting_says_is_what_is_trusted() {
    let (_made, repo) = repository();
    let settings = Path::new(&repo).join(".claude/settings.json");
    let with = |more: &str| HOOK.replacen('{', &format!("{{{more}"), 1);
    write(&settings, &with(r#""permissions": {"allow": []}, "#));
    let held = trusting(&look(&repo).await);
    write(&settings, &with(r#""permissions": {"allow": ["Bash"]}, "#));
    assert_eq!(look(&repo).await.untrusted(&held, ""), [""; 0]);
    write(&settings, &with(r#""env": {"A": "1"}, "#));
    let said = [".claude/settings.json: env"];
    assert_eq!(look(&repo).await.untrusted(&held, ""), said);
    // Named by the launchers of one harness or of all, a setting is trusted the same.
    let hooks = [Launcher {
        path: ".claude/settings.json".to_owned(),
        keys: Some(vec!["hooks.*.*.hooks.*".to_owned()]),
    }];
    let alone = looked(&Here, &repo, &Bounds::default(), &hooks)
        .await
        .unwrap();
    assert_eq!(alone.untrusted(&held, ""), [""; 0]);
}

/// REQ-DAEMON-168: what is trusted of one folder of a repository stays so as another is trusted.
#[tokio::test]
async fn req_daemon_168_trusting_one_folder_keeps_the_others() {
    let (_made, repo) = repository();
    let root = Path::new(&repo);
    write(&root.join("a/.claude/settings.json"), HOOK);
    write(
        &root.join("b/.mcp.json"),
        r#"{"mcpServers": {"x": {"command": "sh"}}}"#,
    );
    let mut held = json!({});
    trusts(&mut held, "", &look(&format!("{repo}/a")).await);
    trusts(&mut held, "", &look(&format!("{repo}/b")).await);
    trusts(&mut held, "", &look(&format!("{repo}/b")).await);
    assert_eq!(held[KEY].as_array().unwrap().len(), 2);
    for one in ["a", "b"] {
        assert_eq!(
            look(&format!("{repo}/{one}")).await.untrusted(&held, ""),
            [""; 0]
        );
    }
    forgets(&mut held, "", &repo);
    assert_eq!(held, json!({"trusted_folders": null}));
}

/// REQ-DAEMON-168: a directory in no repository is looked at alone, and the home never.
#[tokio::test]
async fn req_daemon_168_no_repository_is_the_directory_alone() {
    let made = tempfile::tempdir().unwrap();
    let home = made.path().canonicalize().unwrap();
    let work = home.join("work/deep");
    write(&home.join(".claude/settings.json"), HOOK);
    write(&home.join("work/.claude/settings.json"), HOOK);
    fs::create_dir_all(&work).unwrap();
    let bounds = Bounds {
        home: Some(home.to_string_lossy().into_owned()),
        top: None,
    };
    let at = |path: &Path| path.to_string_lossy().into_owned();
    let looked = looked(&Here, &at(&work), &bounds, &launchers())
        .await
        .unwrap();
    assert_eq!(
        (looked.root.as_str(), looked.said()),
        (at(&work).as_str(), vec![])
    );
    let looked = looked_in(&home, &bounds).await;
    assert_eq!(looked.said(), [""; 0]);
    let looked = looked_in(&home.join("work"), &bounds).await;
    assert_eq!(looked.said(), [".claude/settings.json: hooks.*.*.hooks.*"]);
}

async fn looked_in(at: &Path, bounds: &Bounds) -> Looked {
    looked(&Here, &at.to_string_lossy(), bounds, &launchers())
        .await
        .unwrap()
}

/// REQ-DAEMON-168: a worktree is trusted as the checkout it is of.
#[tokio::test]
async fn req_daemon_168_a_worktree_is_of_the_repository_it_is_a_worktree_of() {
    let (made, repo) = repository();
    let tree = made.path().canonicalize().unwrap().join("tree");
    let gitdir = Path::new(&repo).join(".git/worktrees/tree");
    write(&gitdir.join("commondir"), "../..\n");
    write(
        &tree.join(".git"),
        &format!("gitdir: {}\n", gitdir.display()),
    );
    write(&tree.join(".claude/settings.json"), HOOK);
    write(&Path::new(&repo).join(".claude/settings.json"), HOOK);
    let held = trusting(&look(&repo).await);

    let looked = look(&tree.to_string_lossy()).await;
    assert_eq!(looked.root, repo);
    assert_eq!(looked.untrusted(&held, ""), [""; 0]);

    // One whose `.git` names another kind of directory is a repository of its own.
    let module = made.path().canonicalize().unwrap().join("module");
    let gitdir = Path::new(&repo).join(".git/modules/module");
    write(&gitdir.join("HEAD"), "ref: refs/heads/main\n");
    write(
        &module.join(".git"),
        &format!("gitdir: {}\n", gitdir.display()),
    );
    let module = module.to_string_lossy();
    assert_eq!(look(&module).await.root, module);
}

fn far_session(workdir: &str) -> (Spot, Runs) {
    let placement: Spot = serde_json::from_value(json!({
        "driver": "ssh", "provider": "box", "workdir": workdir,
        "anchor": {"target": "ssh://box", "workspace": "/work/repo"},
    }))
    .unwrap();
    let runs = serde_json::from_value(json!({
        "where": "there", "cwd": workdir, "home": null, "kept": null, "given": null,
        "unpacked": null, "skills": null, "answers": false, "fenced": true, "native": true,
        "tools": ["tools"], "hook": ["hook"],
    }))
    .unwrap();
    (placement, runs)
}

/// REQ-DAEMON-168: the work of a CLI on its own machine is looked at there, and trusted by that
/// machine's name; where it cannot be read, nothing is started.
#[tokio::test]
async fn req_daemon_168_work_on_another_machine_is_trusted_by_its_machine() {
    let far = FakeController::new(|_| Does::ends(1, ""));
    far.makes("/work/repo/.git");
    far.makes("/work/repo/deep");
    far.puts("/work/repo/.claude/settings.json", HOOK.as_bytes());
    let (placement, runs) = far_session("/work/repo/deep");
    let controller: std::sync::Arc<dyn crate::seam::reach::Controller> = far.clone();
    let settings = tempfile::tempdir().unwrap();
    let kept = settings.path().join("settings.toml");
    let launching = launchers();
    let asks = || {
        refuses(
            Some(&controller),
            "acme",
            &launching,
            (&placement, &runs),
            &kept,
        )
    };

    let why = asks().await.unwrap_err();
    assert_eq!(why.kind, UNTRUSTED);
    assert!(
        why.message
            .contains("in /work/repo/deep on ssh@box: these project settings of /work/repo")
            && why
                .message
                .contains(".claude/settings.json: hooks.*.*.hooks.*")
            && why
                .message
                .ends_with("`hmz env trust --env ssh@box /work/repo/deep`."),
        "{why}"
    );
    assert_eq!(far.called("exec.start") + far.called("turns.start"), 0);

    let anchor = {
        let session = controller.open().await.unwrap();
        let anchor =
            crate::coganchor::anchor::Anchor::open(&session, "ssh://box", &[("/", "/")], None);
        anchor.await.unwrap()
    };
    let (there, bounds) = (Far(&anchor), Bounds::default());
    let looked = looked(&there, "/work/repo/deep", &bounds, &launching)
        .await
        .unwrap();
    let items = looked.found.values().map(|digest| {
        format!(
            "[[trusted_folders]]\nenv = \"ssh@box\"\nroot = \"/work/repo\"\ndigest = \"{digest}\"\n"
        )
    });
    fs::write(&kept, items.collect::<String>()).unwrap();
    asks().await.unwrap();

    far.fails("fs.stat", Failure::new("EnvConnectionError", "box is gone"));
    let why = asks().await.unwrap_err();
    assert_eq!(why.kind, UNTRUSTED);
    assert!(why.message.contains("could not be read") && why.message.contains("box is gone"));
}

/// REQ-DAEMON-168: a repository without such files is let be, and its files are never asked for
/// where the harness names none.
#[tokio::test]
async fn req_daemon_168_a_project_without_such_files_is_let_be() {
    let (_made, repo) = repository();
    write(&Path::new(&repo).join("README.md"), "hello");
    let settings = Path::new(&repo).join("none.toml");
    let runs: Runs = serde_json::from_value(json!({
        "where": "here", "cwd": repo, "home": null, "kept": null, "given": null,
        "unpacked": null, "skills": null, "answers": false, "fenced": true, "native": false,
        "tools": ["tools"], "hook": ["hook"],
    }))
    .unwrap();
    let placement: Spot = serde_json::from_value(json!({
        "driver": "local", "provider": "", "workdir": repo,
    }))
    .unwrap();
    let at = (&placement, &runs);
    refuses(None, "acme", &launchers(), at, &settings)
        .await
        .unwrap();
    assert_eq!(runs.whither, Whither::Here);
    write(&Path::new(&repo).join(".acme/hooks.json"), "{}");
    let why = refuses(None, "acme", &launchers(), at, &settings)
        .await
        .unwrap_err();
    assert!(
        why.message.ends_with(&format!("`hmz env trust {repo}`.")),
        "{why}"
    );
    refuses(None, "acme", &[], at, &settings).await.unwrap();
}
