use std::collections::BTreeSet;
use std::fs;
use std::os::unix::fs::symlink;
use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Value, json};

use super::*;
use crate::coganchor::fake::{Does, FakeController};
use crate::seam::env::{Command, Entry, EnvDriver, Hardware, Placement, Pty, Ran};
use crate::seam::spot::Spot;
use crate::wire::harness::{Runs, Whither};

fn launchers() -> Vec<Launcher> {
    [
        (
            ".claude/settings.json",
            vec!["hooks.*.*.hooks.*", "env", "enabledPlugins.*"],
        ),
        (".mcp.json", vec!["mcpServers.*.command"]),
        (".acme/hooks.json", vec![]),
        (".acme/plugins/", vec![]),
    ]
    .into_iter()
    .map(|(path, keys)| Launcher {
        path: path.to_owned(),
        keys: (!keys.is_empty()).then(|| keys.into_iter().map(str::to_owned).collect()),
        ..Launcher::default()
    })
    .collect()
}

const HOOK: &str =
    r#"{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "x"}]}]}}"#;
const SERVER: &str = r#"{"mcpServers": {"x": {"command": "sh"}}}"#;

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

/// REQ-DAEMON-168: what a tool keeps beside the code of a directory is not counted: its version
/// control, bytecode, dependencies and environments. What is left of it still is.
#[tokio::test]
async fn req_daemon_168_what_tools_keep_in_a_directory_is_not_counted() {
    let (_made, repo) = repository();
    let plugins = Path::new(&repo).join(".acme/plugins");
    write(&plugins.join("skill/run.py"), "1");
    write(&plugins.join("skill/.git/index"), "a");
    let held = trusting(&look(&repo).await);
    write(&plugins.join("skill/.git/index"), "b");
    write(&plugins.join("skill/__pycache__/run.cpython-312.pyc"), "c");
    write(&plugins.join("skill/run.pyc"), "d");
    for kept in [".hg", ".svn", "node_modules", ".venv", "venv"] {
        write(&plugins.join("skill").join(kept).join("x"), "e");
    }
    assert_eq!(look(&repo).await.untrusted(&held, ""), [""; 0]);
    write(&plugins.join("skill/run.py"), "2");
    assert_eq!(look(&repo).await.untrusted(&held, ""), [".acme/plugins/"]);

    // However much they hold.
    let modules = plugins.join("skill/node_modules");
    for one in 0..=MOST {
        write(&modules.join(format!("{one}.js")), "f");
    }
    write(&modules.join("big.js"), &"g".repeat(LARGEST + 1));
    let looked = look(&repo).await;
    assert_eq!(looked.untrustable(), [""; 0]);
    assert_eq!(looked.said(), [".acme/plugins/"]);
}

/// REQ-DAEMON-168: what bears the name of what a tool keeps and is none is counted: each entry of
/// the directory named, a file of that name, and a directory named as bytecode is.
#[tokio::test]
async fn req_daemon_168_what_only_bears_a_kept_name_is_counted() {
    let (_made, repo) = repository();
    let plugins = Path::new(&repo).join(".acme/plugins");
    write(&plugins.join("venv/deploy.md"), "1");
    let looked = look(&repo).await;
    assert_eq!(looked.untrusted(&json!({}), ""), [".acme/plugins/"]);
    let held = trusting(&looked);
    write(&plugins.join("venv/deploy.md"), "2");
    assert_eq!(look(&repo).await.untrusted(&held, ""), [".acme/plugins/"]);
    write(&plugins.join("node_modules"), "3");
    let held = trusting(&look(&repo).await);
    write(&plugins.join("node_modules"), "4");
    assert_eq!(look(&repo).await.untrusted(&held, ""), [".acme/plugins/"]);
    write(&plugins.join("skill/.venv"), "5");
    let held = trusting(&look(&repo).await);
    write(&plugins.join("skill/.venv"), "6");
    assert_eq!(look(&repo).await.untrusted(&held, ""), [".acme/plugins/"]);
    write(&plugins.join("skill/run.pyc/x"), "7");
    let held = trusting(&look(&repo).await);
    write(&plugins.join("skill/run.pyc/x"), "8");
    assert_eq!(look(&repo).await.untrusted(&held, ""), [".acme/plugins/"]);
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
        ..Launcher::default()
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

/// REQ-DAEMON-168: a directory in no repository is trusted alone, and the files of each directory
/// above it are counted up to the machine's root, as a CLI reads them there; the home's own never.
#[tokio::test]
async fn req_daemon_168_no_repository_is_looked_at_up_to_the_root() {
    let made = tempfile::tempdir().unwrap();
    let above = made.path().canonicalize().unwrap();
    let home = above.join("home");
    let work = home.join("work/deep");
    write(&home.join(".claude/settings.json"), HOOK);
    write(&home.join("work/.claude/settings.json"), HOOK);
    write(&above.join(".mcp.json"), SERVER);
    fs::create_dir_all(&work).unwrap();
    let at = |path: &Path| path.to_string_lossy().into_owned();
    let bounds = Bounds {
        home: Some(at(&home)),
        top: Some(at(&above)),
        ..Bounds::default()
    };
    let looked = looked_in(&work, &bounds).await;
    assert_eq!(looked.root, at(&work));
    assert_eq!(
        looked.said(),
        [
            format!("{}/.mcp.json: mcpServers.*.command", at(&above)),
            format!(
                "{}/.claude/settings.json: hooks.*.*.hooks.*",
                at(&home.join("work"))
            ),
        ]
    );
    let looked = looked_in(&home, &bounds).await;
    let said = format!("{}/.mcp.json: mcpServers.*.command", at(&above));
    assert_eq!(
        (looked.root.clone(), looked.said()),
        (at(&home), vec![said])
    );
    let looked = looked_in(&home.join("work"), &bounds).await;
    assert!(
        looked
            .said()
            .contains(&".claude/settings.json: hooks.*.*.hooks.*".to_owned())
    );
}

/// REQ-DAEMON-168: a home that is a repository is one, its own files left out; a `.git` that git
/// would not take is passed over for the repository around it, or where there is none, each
/// directory above it is counted.
#[tokio::test]
async fn req_daemon_168_a_home_may_be_a_repository() {
    let made = tempfile::tempdir().unwrap();
    let above = made.path().canonicalize().unwrap();
    let home = above.join("home");
    write(&home.join(".claude/settings.json"), HOOK);
    write(&home.join("work/.claude/settings.json"), HOOK);
    write(&above.join(".mcp.json"), SERVER);
    fs::create_dir_all(home.join(".git")).unwrap();
    fs::create_dir_all(home.join("work/deep")).unwrap();
    let at = |path: &Path| path.to_string_lossy().into_owned();
    let bounds = Bounds {
        home: Some(at(&home)),
        top: Some(at(&above)),
        ..Bounds::default()
    };
    let looked = looked_in(&home.join("work/deep"), &bounds).await;
    assert_eq!(
        (looked.root.clone(), looked.said()),
        (
            at(&home),
            vec!["work/.claude/settings.json: hooks.*.*.hooks.*".to_owned()]
        )
    );

    write(&home.join("work/.git"), "not a repository\n");
    let looked = looked_in(&home.join("work/deep"), &bounds).await;
    assert_eq!(
        (looked.root.clone(), looked.said()),
        (
            at(&home),
            vec!["work/.claude/settings.json: hooks.*.*.hooks.*".to_owned()]
        )
    );
    fs::remove_dir_all(home.join(".git")).unwrap();
    let looked = looked_in(&home.join("work/deep"), &bounds).await;
    assert_eq!(
        (looked.root.clone(), looked.said()),
        (
            at(&home.join("work/deep")),
            vec![
                format!("{}/.mcp.json: mcpServers.*.command", at(&above)),
                format!(
                    "{}/.claude/settings.json: hooks.*.*.hooks.*",
                    at(&home.join("work"))
                ),
            ]
        )
    );
}

/// This machine, with a file system mounted in a repository: each path asked of it.
#[derive(Default)]
struct Mounted(std::sync::Mutex<Vec<String>>);

#[async_trait::async_trait]
impl Looks for Mounted {
    async fn is(&self, path: &str) -> Result<Is, Failure> {
        self.0.lock().unwrap().push(path.to_owned());
        Here.is(path).await
    }
    async fn list(&self, path: &str, most: usize) -> Result<Vec<(String, Is)>, Failure> {
        self.0.lock().unwrap().push(path.to_owned());
        Here.list(path, most).await
    }
    async fn read(&self, path: &str, most: usize) -> Result<Vec<u8>, Failure> {
        self.0.lock().unwrap().push(path.to_owned());
        Here.read(path, most).await
    }
}

/// REQ-DAEMON-168: a repository is found across a file system mounted in it, and nothing above
/// its root is looked at.
#[tokio::test]
async fn req_daemon_168_a_repository_is_found_across_a_mount() {
    let (made, repo) = repository();
    let above = made.path().canonicalize().unwrap();
    let mount = Path::new(&repo).join("mnt");
    write(&mount.join("deep/.claude/settings.json"), HOOK);
    write(&Path::new(&repo).join(".acme/hooks.json"), "{}");
    write(&above.join(".mcp.json"), SERVER);
    let bounds = Bounds {
        top: Some(above.to_string_lossy().into_owned()),
        ..Bounds::default()
    };
    let start = mount.join("deep").to_string_lossy().into_owned();
    let mounted = Mounted::default();
    let looked = looked(&mounted, &start, &bounds, &launchers())
        .await
        .unwrap();
    assert_eq!(looked.root, repo);
    assert_eq!(
        looked.said(),
        [
            ".acme/hooks.json",
            "mnt/deep/.claude/settings.json: hooks.*.*.hooks.*",
        ]
    );
    let asked = mounted.0.lock().unwrap().clone();
    assert!(!asked.is_empty());
    let above: Vec<&String> = asked
        .iter()
        .filter(|one| !paths::is_under(one, &repo))
        .collect();
    assert_eq!(above, Vec::<&String>::new());
}

/// REQ-DAEMON-168: a `.git` that git would not take, in a repository that it does, is passed
/// over for that repository, and nothing above its root is counted.
#[tokio::test]
async fn req_daemon_168_a_stale_worktree_in_a_repository_is_of_that_repository() {
    let (made, repo) = repository();
    let above = made.path().canonicalize().unwrap();
    let tree = Path::new(&repo).join("tree");
    let gone = Path::new(&repo).join(".git/worktrees/tree");
    write(&tree.join(".git"), &format!("gitdir: {}\n", gone.display()));
    write(&tree.join(".acme/hooks.json"), "{}");
    write(&above.join(".mcp.json"), SERVER);
    let bounds = Bounds {
        top: Some(above.to_string_lossy().into_owned()),
        ..Bounds::default()
    };
    let looked = looked_in(&tree, &bounds).await;
    assert_eq!(
        (looked.root.as_str(), looked.said()),
        (repo.as_str(), vec!["tree/.acme/hooks.json".to_owned()])
    );
}

/// REQ-DAEMON-168: in a directory of commands, which a CLI reads however deep, only version
/// control and bytecode are left out.
#[tokio::test]
async fn req_daemon_168_a_directory_of_commands_is_counted_but_for_version_control() {
    let (_made, repo) = repository();
    let commands = [Launcher {
        path: ".acme/commands/".to_owned(),
        ..Launcher::default()
    }];
    let bounds = Bounds::default();
    let look = || looked(&Here, &repo, &bounds, &commands);
    let at = Path::new(&repo).join(".acme/commands");
    write(&at.join("ops/.git/index"), "a");
    write(&at.join("ops/__pycache__/x.pyc"), "b");
    let held = trusting(&look().await.unwrap());
    write(&at.join("ops/.git/index"), "c");
    write(&at.join("ops/__pycache__/x.pyc"), "d");
    assert_eq!(look().await.unwrap().untrusted(&held, ""), [""; 0]);
    for kept in ["venv", ".venv", "node_modules"] {
        write(&at.join("ops").join(kept).join("deploy.toml"), "e");
        let looked = look().await.unwrap();
        assert_eq!(looked.untrusted(&held, ""), [".acme/commands/"], "{kept}");
        fs::remove_dir_all(at.join("ops").join(kept)).unwrap();
    }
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
    let tree_at = tree.to_string_lossy().into_owned();

    // Where the checkout does not name it back, it is a repository of its own.
    assert_eq!(look(&tree_at).await.root, tree_at);
    write(
        &gitdir.join("gitdir"),
        &format!("{}/other/.git\n", made.path().display()),
    );
    assert_eq!(look(&tree_at).await.root, tree_at);
    write(
        &gitdir.join("gitdir"),
        &format!("{}\n", tree.join(".git").display()),
    );
    let looked = look(&tree_at).await;
    assert_eq!(looked.root, repo);
    assert_eq!(looked.untrusted(&held, ""), [""; 0]);

    // A submodule is a repository of its own, whose files above it are those of its checkout.
    let module = Path::new(&repo).join("module");
    let gitdir = Path::new(&repo).join(".git/modules/module");
    write(&gitdir.join("HEAD"), "ref: refs/heads/main\n");
    write(&module.join(".git"), "gitdir: ../.git/modules/module\n");
    write(&module.join(".acme/hooks.json"), "{}");
    let module = module.to_string_lossy();
    let looked = look(&module).await;
    assert_eq!(
        (looked.root.as_str(), looked.said()),
        (&*module, vec![".acme/hooks.json".to_owned()])
    );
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
    let controller: Arc<dyn crate::seam::reach::Controller> = far.clone();
    let settings = tempfile::tempdir().unwrap();
    let kept = settings.path().join("settings.toml");
    let launching = launchers();
    let asks = || {
        refuses(
            Some(&controller),
            "acme",
            &launching,
            (&placement, &runs, None),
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

    // One that cannot be read is no question of trust.
    far.fails("fs.stat", Failure::new("EnvConnectionError", "box is gone"));
    let why = asks().await.unwrap_err();
    assert_eq!(why.kind, "HarnessDropped");
    assert!(why.message.contains("could not be read") && why.message.contains("box is gone"));
}

/// REQ-DAEMON-168: once a repository git takes is found, nothing above its root is counted, on
/// another machine, whose file systems are not known, as on this one; a `.git` that git would not
/// take is no repository.
#[tokio::test]
async fn req_daemon_168_nothing_above_a_repository_is_counted() {
    let far = FakeController::new(|_| Does::ends(1, ""));
    far.makes("/srv/repo/.git");
    far.puts("/srv/.mcp.json", SERVER.as_bytes());
    let controller: Arc<dyn crate::seam::reach::Controller> = far.clone();
    let anchor = {
        let session = controller.open().await.unwrap();
        let anchor =
            crate::coganchor::anchor::Anchor::open(&session, "ssh://box", &[("/", "/")], None);
        anchor.await.unwrap()
    };
    let (there, bounds) = (Far(&anchor), Bounds::default());
    let seen = looked(&there, "/srv/repo", &bounds, &launchers())
        .await
        .unwrap();
    assert_eq!((seen.root.as_str(), seen.said()), ("/srv/repo", vec![]));

    far.puts("/srv/other/.git", b"gitdir: /nowhere\n");
    let seen = looked(&there, "/srv/other", &bounds, &launchers())
        .await
        .unwrap();
    let said = vec!["/srv/.mcp.json: mcpServers.*.command".to_owned()];
    assert_eq!((seen.root.as_str(), seen.said()), ("/srv/other", said));
}

fn here_session(workdir: &str) -> (Spot, Runs) {
    let runs: Runs = serde_json::from_value(json!({
        "where": "here", "cwd": workdir, "home": null, "kept": null, "given": null,
        "unpacked": null, "skills": null, "answers": false, "fenced": true, "native": false,
        "tools": ["tools"], "hook": ["hook"],
    }))
    .unwrap();
    let placement: Spot = serde_json::from_value(json!({
        "driver": "local", "provider": "", "workdir": workdir,
    }))
    .unwrap();
    (placement, runs)
}

/// REQ-DAEMON-168: a repository without such files is let be, and its files are never asked for
/// where the harness names none.
#[tokio::test]
async fn req_daemon_168_a_project_without_such_files_is_let_be() {
    let (_made, repo) = repository();
    write(&Path::new(&repo).join("README.md"), "hello");
    let settings = Path::new(&repo).join("none.toml");
    let (placement, runs) = here_session(&repo);
    let at = (&placement, &runs, None);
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

/// REQ-DAEMON-168: a session whose CLI runs apart from its work is asked no trust, whichever
/// machine either is on.
#[tokio::test]
async fn req_daemon_168_a_cli_apart_from_its_work_is_asked_no_trust_of_it() {
    let (_made, repo) = repository();
    write(&Path::new(&repo).join(".acme/hooks.json"), "{}");
    let settings = Path::new(&repo).join("none.toml");
    let (placement, mut runs) = here_session(&repo);
    refuses(
        None,
        "acme",
        &launchers(),
        (&placement, &runs, None),
        &settings,
    )
    .await
    .unwrap_err();
    runs.whither = Whither::Apart;
    refuses(
        None,
        "acme",
        &launchers(),
        (&placement, &runs, None),
        &settings,
    )
    .await
    .unwrap();
    let (placement, mut runs) = far_session("/work/repo");
    runs.whither = Whither::Here;
    refuses(
        None,
        "acme",
        &launchers(),
        (&placement, &runs, None),
        &settings,
    )
    .await
    .unwrap();
}

/// REQ-DAEMON-168: all that holds a setting named by a `*` is trusted with it: a server's
/// arguments, its environment and its name, and which plugin is turned on.
#[tokio::test]
async fn req_daemon_168_all_that_holds_a_named_setting_is_trusted() {
    let (_made, repo) = repository();
    let mcp = Path::new(&repo).join(".mcp.json");
    let settings = Path::new(&repo).join(".claude/settings.json");
    write(
        &mcp,
        r#"{"mcpServers": {"x": {"command": "sh", "args": ["a"]}}}"#,
    );
    write(&settings, r#"{"enabledPlugins": {"a@m": true}}"#);
    let held = trusting(&look(&repo).await);
    assert_eq!(look(&repo).await.untrusted(&held, ""), [""; 0]);
    for changed in [
        r#"{"mcpServers": {"x": {"command": "sh", "args": ["b"]}}}"#,
        r#"{"mcpServers": {"x": {"command": "sh", "args": ["a"], "env": {"A": "1"}}}}"#,
        r#"{"mcpServers": {"y": {"command": "sh", "args": ["a"]}}}"#,
    ] {
        write(&mcp, changed);
        let said = look(&repo).await.untrusted(&held, "");
        assert_eq!(said, [".mcp.json: mcpServers.*.command"], "{changed}");
    }
    // What holds none of them is not.
    let more = r#"{"mcpServers": {"x": {"command": "sh", "args": ["a"]}}, "other": 1}"#;
    write(&mcp, more);
    assert_eq!(look(&repo).await.untrusted(&held, ""), [""; 0]);
    write(&settings, r#"{"enabledPlugins": {"b@m": true}}"#);
    assert_eq!(
        look(&repo).await.untrusted(&held, ""),
        [".claude/settings.json: enabledPlugins.*"]
    );
}

/// REQ-DAEMON-168: a refusal names each file and setting, those that cannot be trusted and the
/// others, each character of control by its code, and the folder to trust as a shell takes it.
#[tokio::test]
async fn req_daemon_168_a_refusal_names_them_all_plainly() {
    let made = tempfile::tempdir().unwrap();
    let repo = made.path().canonicalize().unwrap().join("my 'repo'");
    fs::create_dir_all(repo.join(".git")).unwrap();
    let inside = repo.join("in\u{1b}[31mside\u{85}");
    write(&inside.join(".mcp.json"), SERVER);
    let start = inside.to_string_lossy().into_owned();
    let settings = made.path().join("none.toml");
    let (placement, runs) = here_session(&start);
    let at = (&placement, &runs, None);
    let why = refuses(None, "acme", &launchers(), at, &settings)
        .await
        .unwrap_err();
    let message = &why.message;
    assert!(!message.contains(['\u{1b}', '\u{85}']), "{message}");
    let server = r"in\x1b[31mside\x85/.mcp.json: mcpServers.*.command";
    assert!(
        message.contains(&format!("({server}). Trust them with `hmz env trust $'")),
        "{message}"
    );
    assert!(message.ends_with(&format!("`hmz env trust {}`.", quoted(&start))));

    write(&repo.join(".acme/hooks.json"), "{}");
    fs::create_dir_all(repo.join(".acme")).unwrap();
    symlink(made.path(), repo.join(".acme/plugins")).unwrap();
    let why = refuses(None, "acme", &launchers(), at, &settings)
        .await
        .unwrap_err();
    let said = format!(
        "cannot be trusted as they are (.acme/plugins/ (a link out of the repository)), and these \
         are not trusted as they are now (.acme/hooks.json; {server})."
    );
    assert!(why.message.ends_with(&said), "{why}");
}

/// A folder is suggested to be trusted as a shell takes it back.
#[test]
fn a_folder_is_quoted_as_a_shell_takes_it() {
    assert_eq!(quoted("/work/a-b_c.d/x@y:1"), "/work/a-b_c.d/x@y:1");
    assert_eq!(quoted("/my 'repo'"), r"'/my '\''repo'\'''");
    assert_eq!(quoted("/a`$(b)"), "'/a`$(b)'");
    assert_eq!(quoted("/a\u{1b}\\'\u{85}"), r"$'/a\x1b\\\'\u0085'");
    assert_eq!(shown("/a\u{1b}\u{7f}\u{85}\n"), r"/a\x1b\x7f\x85\x0a");
    // Nor what turns the direction of text, or shows as nothing.
    assert_eq!(shown("/a\u{202e}b\u{200b}"), r"/a\u202eb\u200b");
    assert_eq!(quoted("/a\u{202e}b"), r"$'/a\u202eb'");
}

/// REQ-DAEMON-168: no more is read of a project in one look than is read, nor listed of a
/// directory than is counted.
#[tokio::test]
async fn req_daemon_168_no_more_is_read_than_a_look_reads() {
    let (_made, repo) = repository();
    let plugins = Path::new(&repo).join(".acme/plugins");
    for one in 0..5 {
        write(&plugins.join(format!("{one}.js")), "12345");
    }
    let place = Place {
        dir: repo.clone(),
        bound: repo.clone(),
    };
    let walk = Walk {
        places: Vec::new(),
        top: repo.clone(),
        root: repo.clone(),
        named: None,
    };
    let launcher = &launchers()[3];
    let mut left = 24;
    let found = one(&Here, &place, &walk, launcher, &mut left)
        .await
        .unwrap();
    let over = ".acme/plugins/ (too large to be trusted)".to_owned();
    assert_eq!(found, [(over, String::new())]);
    let mut left = 25;
    let found = one(&Here, &place, &walk, launcher, &mut left)
        .await
        .unwrap();
    assert_eq!((found[0].0.as_str(), left), (".acme/plugins/", 0));
    let listed = Here.list(&plugins.to_string_lossy(), 2).await.unwrap();
    assert_eq!(listed.len(), 3);
}

/// REQ-DAEMON-168: a file of another machine is read there no larger than is read.
#[tokio::test]
async fn req_daemon_168_a_file_of_another_machine_is_read_no_larger() {
    let made = tempfile::tempdir().unwrap();
    let dir = made.path().canonicalize().unwrap();
    write(&dir.join("big"), "0123456789");
    let places = crate::places::Places::under(&dir.join("hmz"));
    let owner = crate::wire::env::Owner {
        pid: std::process::id().into(),
        started: crate::store::secrets::utc_stamp(),
        run: None,
    };
    let envs = crate::envs::Environments::new(places, owner, None);
    let spec = crate::flow_names::given::place("local", "", &dir.to_string_lossy());
    let (env, _, _) = envs.looked_at(&spec).await.unwrap();
    let on = OnMachine(env.clone());
    let big = dir.join("big").to_string_lossy().into_owned();
    assert_eq!(on.read(&big, 10).await.unwrap().len(), 10);
    let why = on.read(&big, 9).await.unwrap_err();
    env.close().await;
    envs.close().await;
    assert_eq!(why.kind, looks::TOO_LARGE);
}

/// A machine that runs what it is asked to, and answers nothing else: no file of it is read
/// whole, nor asked about.
struct Shell;

fn unserved<T>() -> Result<T, Failure> {
    Err(Failure::new("EnvError", "This double does not do that."))
}

#[async_trait::async_trait]
impl EnvDriver for Shell {
    fn driver(&self) -> &str {
        "ssh"
    }
    fn provider(&self) -> &str {
        ""
    }
    fn workdir(&self) -> &str {
        "/"
    }
    fn spelled(&self) -> String {
        "ssh@/".to_owned()
    }
    fn capabilities(&self) -> BTreeSet<String> {
        BTreeSet::new()
    }
    fn hardware(&self) -> Hardware {
        Hardware::default()
    }
    fn available(&self) -> bool {
        true
    }
    fn placement(&self) -> Placement {
        crate::seam::fake::placed("/")
    }
    async fn exec(
        &self,
        command: Command,
        _: Option<Duration>,
        _: &[(String, Option<String>)],
    ) -> Result<Ran, Failure> {
        let Command::Argv(argv) = command else {
            return unserved();
        };
        let ran = std::process::Command::new(&argv[0])
            .args(&argv[1..])
            .output()
            .unwrap();
        Ok(Ran {
            status: ran.status.code().unwrap_or(1),
            stdout: String::from_utf8_lossy(&ran.stdout).into_owned(),
            stderr: String::from_utf8_lossy(&ran.stderr).into_owned(),
        })
    }
    async fn read(&self, _: &str) -> Result<Vec<u8>, Failure> {
        unserved()
    }
    async fn write(&self, _: &str, _: &[u8]) -> Result<(), Failure> {
        unserved()
    }
    async fn list(&self, _: &str) -> Result<Vec<Entry>, Failure> {
        unserved()
    }
    async fn stat(&self, _: &str) -> Result<Entry, Failure> {
        unserved()
    }
    async fn mkdir(&self, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn rename(&self, _: &str, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn remove(&self, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn pty(&self, _: Option<Vec<String>>, _: u16, _: u16) -> Result<Arc<dyn Pty>, Failure> {
        unserved()
    }
    async fn subdir(&self, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        unserved()
    }
    async fn worktree(
        &self,
        _: Option<&str>,
        _: Option<&str>,
    ) -> Result<Arc<dyn EnvDriver>, Failure> {
        unserved()
    }
    async fn temp_clone(&self, _: &str, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        unserved()
    }
    async fn destroy_temp_clone(&self, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn scratch(&self, _: &str) -> Result<Arc<dyn EnvDriver>, Failure> {
        unserved()
    }
    async fn destroy_scratch(&self, _: &str) -> Result<(), Failure> {
        unserved()
    }
    async fn snapshot(&self, _: Option<&str>) -> Result<String, Failure> {
        unserved()
    }
    async fn rewind(&self, _: &str, _: bool) -> Result<(), Failure> {
        unserved()
    }
    async fn snapshots(&self) -> Result<Vec<String>, Failure> {
        unserved()
    }
    async fn released(&self) {}
    async fn close(&self) {}
}

/// REQ-DAEMON-168: a file of another machine is read there no further than one past what is read,
/// whatever it says it holds; what is no file is not read.
#[tokio::test]
async fn req_daemon_168_a_file_of_another_machine_is_read_no_further() {
    let made = tempfile::tempdir().unwrap();
    let dir = made.path().canonicalize().unwrap();
    let bytes: Vec<u8> = (0..=255).collect();
    fs::write(dir.join("all"), &bytes).unwrap();
    let on = OnMachine(std::sync::Arc::new(Shell));
    let all = dir.join("all").to_string_lossy().into_owned();
    assert_eq!(on.read(&all, 256).await.unwrap(), bytes);
    assert_eq!(on.read(&all, 255).await.unwrap_err().kind, looks::TOO_LARGE);
    assert_eq!(on.read(&all, 0).await.unwrap_err().kind, looks::TOO_LARGE);
    fs::write(dir.join("none"), "").unwrap();
    let none = dir.join("none").to_string_lossy().into_owned();
    assert_eq!(on.read(&none, 0).await.unwrap(), b"");
    assert!(on.read(&dir.to_string_lossy(), 10).await.is_err());
    symlink(dir.join("all"), dir.join("link")).unwrap();
    assert!(
        on.read(&dir.join("link").to_string_lossy(), 256)
            .await
            .is_err()
    );
    assert!(
        on.read(&dir.join("gone").to_string_lossy(), 10)
            .await
            .is_err()
    );
}

/// REQ-DAEMON-168: on another machine the work is looked at as on this one: up to the machine's
/// root where it is in no repository, its user's home left out.
#[tokio::test]
async fn req_daemon_168_another_machine_is_looked_at_as_this_one() {
    let far = FakeController::new(|_| Does::ends(1, ""));
    far.makes("/home/u/work/deep");
    far.puts("/home/u/.claude/settings.json", HOOK.as_bytes());
    far.puts("/home/u/work/.mcp.json", SERVER.as_bytes());
    let (placement, runs) = far_session("~/work/deep");
    let controller: Arc<dyn crate::seam::reach::Controller> = far.clone();
    let settings = tempfile::tempdir().unwrap();
    let kept = settings.path().join("settings.toml");
    let at = (&placement, &runs, Some("/home/u"));
    let why = refuses(Some(&controller), "acme", &launchers(), at, &kept)
        .await
        .unwrap_err();
    assert!(
        why.message.contains(
            "in /home/u/work/deep on ssh@box: these project settings of /home/u/work/deep are \
             not trusted as they are now (/home/u/work/.mcp.json: mcpServers.*.command)."
        ),
        "{why}"
    );
}
