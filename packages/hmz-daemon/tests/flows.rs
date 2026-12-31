//! `flows.*`: the flows of a workspace, over the socket where this daemon alone answers, and
//! with doubles in place of what loads a flow and what knows the agents and epics.

mod common;

use std::collections::BTreeSet;
use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::{Path, PathBuf};
use std::process::Command;
use std::sync::{Arc, Mutex};

use async_trait::async_trait;
use common::drivers::{self, Driver};
use common::pythons::script;
use common::{IsolatedEnv, RpcClient, contract, double};
use hmz_daemon::catalog::Catalog;
use hmz_daemon::epic::Making;
use hmz_daemon::flow_names::finding::Finding;
use hmz_daemon::flow_names::known::Here;
use hmz_daemon::flow_names::serving::{Admission, Installed, Serving, Start, Whose};
use hmz_daemon::placement::{Nous, read_flow_env};
use hmz_daemon::places::Places;
use hmz_daemon::rpc::{RpcError, RpcResult};
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::flow::{Declares, Found, NamedBy};
use hmz_daemon::seam::record::{Ending, EpicBegins, Records};
use hmz_daemon::wire::flow::{EnvRole, FlowSpec, Mode};
use serde_json::{Map, Value, json};

fn writes(at: &Path, text: &str) {
    fs::create_dir_all(at.parent().unwrap()).unwrap();
    fs::write(at, text).unwrap();
}

/// Puts a flow in a directory: its entry points by key, each with its line.
fn flow(at: &Path, id: &str, entries: &[(&str, &str)]) {
    let mut said = format!(
        "format = \"0\"\ntype = \"flow\"\nid = \"{id}\"\nname = \"{id}\"\ndescription = \"all of {id}\"\n"
    );
    for (key, about) in entries {
        said +=
            &format!("[entries.{key}]\nfunction = \"__init__:{key}\"\ndescription = \"{about}\"\n");
    }
    writes(&at.join("hmz.toml"), &said);
    writes(&at.join("__init__.py"), "# never run here\n");
}

fn called(client: &mut RpcClient, method: &str, params: Value) -> Result<Value, (i64, String)> {
    let answer = client.call(method, params);
    if let Some(result) = answer.get("result") {
        return Ok(result.clone());
    }
    let error = &answer["error"];
    let message = error["message"].as_str().unwrap().to_owned();
    Err((error["code"].as_i64().unwrap(), message))
}

/// A home with flows in every place there is, and a client of a daemon in it.
struct Home {
    env: IsolatedEnv,
    data: PathBuf,
    own: PathBuf,
}

impl Home {
    fn new() -> Self {
        let env = IsolatedEnv::new();
        let data = env.data.join("hmz");
        let own = env.workspace.join(".hmz/flows");
        flow(
            &data.join("flowverses/official/installed/goal"),
            "goal",
            &[("main", "")],
        );
        flow(
            &data.join("flowverses/theirs/installed/review"),
            "review",
            &[("main", "reads it")],
        );
        flow(&data.join("flows/deep/er/goal"), "goal", &[("main", "")]);
        flow(
            &own.join("many"),
            "many",
            &[("plan", "plans"), ("do", "does")],
        );
        flow(&own.join("goal"), "goal", &[("main", "")]);
        Self { env, data, own }
    }

    fn workspace(&self) -> &str {
        self.env.workspace.to_str().unwrap()
    }

    fn places(&self) -> Places {
        let root = self.env.tmp.path();
        let at = |name: &str| root.join(name).join("hmz");
        Places {
            config: at("config"),
            data: at("data"),
            state: at("state"),
            cache: at("cache"),
            machine: at("runtime"),
        }
    }

    /// Installs Humanize's own env drivers, and one of somebody's.
    fn installs_envs(&self) {
        let own = Path::new(env!("CARGO_MANIFEST_DIR")).join("../hmz-drivers");
        let installed = self.data.join("envdrivers");
        for one in fs::read_dir(own).unwrap().flatten() {
            let manifest = fs::read_to_string(one.path().join("hmz.toml")).unwrap_or_default();
            if manifest.contains("type = \"env-driver\"") {
                let to = installed.join(one.file_name()).join("hmz.toml");
                writes(&to, &manifest);
                if one.file_name() == "ssh" {
                    let theirs = manifest.replace("id = \"ssh\"", "id = \"another\"");
                    assert_ne!(theirs, manifest);
                    writes(&installed.join("another/hmz.toml"), &theirs);
                }
            }
        }
    }
}

/// REQ-DAEMON-001: every flow on offer is listed by the name it is run by, none of them loaded.
#[test]
fn flows_on_offer_are_listed_where_they_are_from() {
    let home = Home::new();
    writes(&home.own.join("broken/hmz.toml"), "type = \"flow");
    flow(&home.own.join("zz/again"), "goal", &[("main", "")]);
    writes(
        &home.own.join("odd/hmz.toml"),
        "format = \"0\"\ntype = \"flowverse\"\nname = \"x\"\nflows = \".\"\n",
    );
    writes(
        &home.own.join("bad/hmz.toml"),
        "format = \"0\"\ntype = \"flow\"\nid = \"Bad\"\n[entries.main]\n",
    );
    flow(&home.own.join("_hidden"), "hidden", &[("main", "")]);
    flow(&home.own.join("many/inner"), "inner", &[("main", "")]);
    writes(
        &home.env.settings_toml(),
        &format!(
            "[workspaces.\"{}\"]\nflow = \"@local/many:do\"\n\
             [workspaces.\"{}\"]\nflow = \"@user/goal\"\n",
            home.workspace(),
            home.env.tmp.path().canonicalize().unwrap().display()
        ),
    );
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let said = called(
        &mut client,
        "flows.list",
        json!({"workspace": home.workspace()}),
    )
    .unwrap();
    let one = |whose, name, about| json!({"whose": whose, "name": name, "about": about});
    assert_eq!(
        said["flows"],
        json!([
            one("official", "goal", "all of goal"),
            one("theirs", "@theirs/review", "reads it"),
            one("local", "@local/goal", "all of goal"),
            one("local", "@local/many:do", "does"),
            one("local", "@local/many:plan", "plans"),
            one("user", "@user/goal", "all of goal"),
        ])
    );
    assert_eq!(
        (&said["flow"], &said["running"]),
        (&json!("@local/many:do"), &json!([]))
    );
    let whys: Vec<(&str, &str)> = said["skipped"]
        .as_array()
        .unwrap()
        .iter()
        .map(|one| {
            assert_eq!(one["whose"], "local");
            let at = one["at"]
                .as_str()
                .unwrap()
                .strip_prefix(home.own.to_str().unwrap())
                .unwrap();
            (at, one["why"].as_str().unwrap())
        })
        .collect();
    assert_eq!(
        whys[0],
        (
            "/bad",
            "hmz.toml (flow): name: Field required; id: 'Bad' is not a flow id: [a-z][a-z0-9_-]*; entries.main.function: Field required"
        )
    );
    assert!(
        whys[1].0 == "/broken" && whys[1].1.starts_with("hmz.toml is not TOML: "),
        "{whys:?}"
    );
    assert_eq!(
        whys[2],
        (
            "/odd",
            "a flowverse is not taken here, only flow, a ref to a flow, a ref to a flowverse"
        )
    );
    let first = format!("{}/goal is a flow called goal already", home.own.display());
    assert_eq!(whys[3], ("/zz/again", first.as_str()));
    // With no workspace named, nobody's project flows are on offer, and the one remembered is that
    // of the home.
    let said = called(&mut client, "flows.list", json!({})).unwrap();
    let whose: Vec<&str> = said["flows"]
        .as_array()
        .unwrap()
        .iter()
        .map(|one| one["whose"].as_str().unwrap())
        .collect();
    assert_eq!(whose, ["official", "theirs", "user"]);
    assert_eq!(
        (&said["skipped"], &said["flow"]),
        (&json!([]), &json!("@user/goal"))
    );
    let gone = home.env.tmp.path().join("gone");
    let said = called(&mut client, "flows.list", json!({"workspace": gone})).unwrap();
    assert_eq!(said["flows"].as_array().unwrap().len(), 3);
    assert!(!gone.exists());
}

/// REQ-DAEMON-001: one that is not on offer is told of by what would explain it.
#[test]
fn a_flow_not_on_offer_is_refused_by_what_explains_it() {
    let home = Home::new();
    flow(&home.own.join("only"), "only", &[("main", "")]);
    fs::create_dir_all(home.env.workspace.join("a/b")).unwrap();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let official = "the official flowverse has not been fetched yet -- fetch it from /flow";
    for (name, why) in [
        ("@local/many", "@local/many has 2 entry points, do, plan; name one as @local/many:<key>.".to_owned()),
        ("only", "only is not a flow on offer here -- The separate workspace flow is @local/only.".to_owned()),
        ("only:main", "only:main is not a flow on offer here -- The separate workspace flow is @local/only:main.".to_owned()),
        ("local/only", "local/only is not a flow on offer here.".to_owned()),
        ("nope", format!("nope is not a flow on offer here -- {official}")),
        ("a", "a is not a flow on offer here -- a path starts with ./, / or ~, as ./a does".to_owned()),
        ("@theirs/nope", "@theirs/nope is not a flow on offer here.".to_owned()),
        ("@nobody/nope", "@nobody/nope is not a flow on offer here.".to_owned()),
        ("./.hmz/flows/only", "./.hmz/flows/only is not a flow on offer here.".to_owned()),
        ("git+https://x.example/y", "git+https://x.example/y is not a flow on offer here.".to_owned()),
    ] {
        let asked = json!({"workspace": home.workspace(), "name": name});
        assert_eq!(called(&mut client, "flows.get", asked), Err((404, why.clone())));
        let asked = json!({"workspace": home.workspace(), "flow": name});
        assert_eq!(called(&mut client, "flows.params", asked), Err((404, why)));
    }
    // The workspace's own are not on offer to whoever names no workspace, nor hinted at.
    let (_, why) = called(&mut client, "flows.get", json!({"name": "@local/only"})).unwrap_err();
    assert_eq!(why, "@local/only is not a flow on offer here.");
}

/// REQ-DAEMON-001: a flow is copied whole among the workspace's own, once.
#[test]
fn a_flow_is_forked_whole_and_once() {
    let home = Home::new();
    let theirs = home.data.join("flowverses/theirs/installed/review");
    writes(&theirs.join("skills/a/SKILL.md"), "how");
    writes(&theirs.join(".installed.json"), "{}");
    writes(&theirs.join("__pycache__/x.pyc"), "");
    std::os::unix::fs::symlink("skills/a/SKILL.md", theirs.join("link.md")).unwrap();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let mut fork = |flow: &str| {
        called(
            &mut client,
            "flows.fork",
            json!({"workspace": home.workspace(), "flow": flow}),
        )
    };
    let at = home.own.join("review");
    let said = format!("copied @theirs/review:main to {}", at.display());
    assert_eq!(
        fork("@theirs/review:main"),
        Ok(json!({"said": said, "at": at, "name": "@local/review:main"}))
    );
    assert_eq!(
        fs::read_to_string(at.join("skills/a/SKILL.md")).unwrap(),
        "how"
    );
    assert!(fs::symlink_metadata(at.join("link.md")).unwrap().is_file());
    assert!(!at.join(".installed.json").exists() && !at.join("__pycache__").exists());
    let left = fs::read_dir(&home.own)
        .unwrap()
        .flatten()
        .filter(|one| one.file_name().to_string_lossy().starts_with('.'));
    assert_eq!(left.count(), 0, "nothing half copied is left");
    let why = format!(
        "there is already a flow of your own called review, at {}",
        at.display()
    );
    assert_eq!(fork("@theirs/review"), Err((400, why)));
    fs::create_dir_all(home.own.join("goal2")).unwrap();
    flow(&home.data.join("flows/goal2"), "goal2", &[("main", "")]);
    let why = format!(
        "there is already a flow of your own at {}",
        home.own.join("goal2").display()
    );
    assert_eq!(fork("goal2"), Err((400, why)));
    assert_eq!(
        fork("nope"),
        Err((400, "there is no flow called nope to copy".into()))
    );
    let gone = json!({"workspace": home.env.tmp.path().join("gone"), "flow": "goal"});
    assert_eq!(called(&mut client, "flows.fork", gone).unwrap_err().0, 404);
}

/// REQ-DAEMON-001: a copy that cannot be made leaves nothing of itself.
#[test]
fn a_fork_that_fails_leaves_nothing() {
    let home = Home::new();
    let theirs = home.data.join("flowverses/theirs/installed/review");
    std::os::unix::fs::symlink(&theirs, theirs.join("loop")).unwrap();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let asked = json!({"workspace": home.workspace(), "flow": "@theirs/review"});
    assert_eq!(called(&mut client, "flows.fork", asked).unwrap_err().0, 400);
    let mut left: Vec<_> = fs::read_dir(&home.own)
        .unwrap()
        .flatten()
        .map(|one| one.file_name())
        .collect();
    left.sort();
    assert_eq!(left, ["goal", "many"]);
}

/// REQ-DAEMON-001: a link within a flow is copied as what it leads to, and one out of the flow and
/// of the workspace is refused, whatever it is a link to: a fork reads what is in those two alone.
#[test]
fn a_fork_reads_nothing_out_of_the_flow() {
    use std::os::unix::fs::symlink;
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let secrets = home.env.tmp.path().join("secrets");
    writes(&secrets.join("key"), "secret");
    let theirs = home.data.join("flowverses/theirs/installed");
    let mut fork = |name: &str, links: &[(&str, &Path)]| {
        let at = theirs.join(name);
        flow(&at, name, &[("main", "")]);
        writes(&at.join("skills/a/SKILL.md"), "how");
        for (link, to) in links {
            symlink(to, at.join(link)).unwrap();
        }
        let asked = json!({"workspace": home.workspace(), "flow": format!("@theirs/{name}")});
        called(&mut client, "flows.fork", asked)
    };
    let within = [
        ("file.md", Path::new("skills/a/SKILL.md")),
        ("skills/again", Path::new("a")),
    ];
    fork("within", &within).unwrap();
    for copied in ["file.md", "skills/again/SKILL.md"] {
        let at = home.own.join("within").join(copied);
        assert_eq!(fs::read_to_string(&at).unwrap(), "how");
        assert!(!fs::symlink_metadata(&at).unwrap().is_symlink());
    }
    let (file, sideways) = (secrets.join("key"), Path::new("../../review/hmz.toml"));
    for (name, link, to) in [
        ("file", "note.md", file.as_path()),
        ("directory", "aws", secrets.as_path()),
        ("deep", "skills/a/key", file.as_path()),
        ("sideways", "skills/theirs", sideways),
    ] {
        let (code, why) = fork(name, &[(link, to)]).unwrap_err();
        assert_eq!(code, 400);
        assert!(
            why.ends_with(&format!("/{name}/{link} is a link out of the flow")),
            "{why}"
        );
        assert!(!home.own.join(name).exists());
    }
}

/// effects.yaml, `{workspace}/**`: a link of any flow into the workspace is copied as what it leads
/// to, so that the copy shares nothing with it. A workspace that may be entered and not listed is
/// one all the same, and of no matter to a flow that has no such link.
#[test]
fn a_fork_copies_what_a_flow_links_to_in_the_workspace() {
    use std::os::unix::fs::{PermissionsExt, symlink};
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let workspace = &home.env.workspace;
    writes(&workspace.join("docs/note.md"), "theirs");
    let modes = |mode| fs::set_permissions(workspace, fs::Permissions::from_mode(mode));
    for (name, mode) in [("open", 0o700), ("closed", 0o300)] {
        for links in [false, true] {
            let name = format!("{name}-{links}");
            let at = home.data.join("flowverses/theirs/installed").join(&name);
            flow(&at, &name, &[("main", "")]);
            if links {
                symlink(workspace.join("docs/note.md"), at.join("note.md")).unwrap();
                symlink(workspace.join("docs"), at.join("docs")).unwrap();
            }
            let asked = json!({"workspace": home.workspace(), "flow": format!("@theirs/{name}")});
            modes(mode).unwrap();
            let forked = called(&mut client, "flows.fork", asked);
            modes(0o700).unwrap();
            forked.unwrap();
            for copied in ["note.md", "docs/note.md"].iter().filter(|_| links) {
                let copied = home.own.join(&name).join(copied);
                assert_eq!(fs::read_to_string(&copied).unwrap(), "theirs");
                fs::write(&copied, "mine").unwrap();
            }
            assert!(!home.own.join(&name).join("docs").is_symlink());
        }
    }
    let theirs = fs::read_to_string(workspace.join("docs/note.md")).unwrap();
    assert_eq!(theirs, "theirs");
}

/// REQ-DAEMON-001: the links a virtual environment has to its interpreter are kept as they are,
/// and nothing they lead to is read. A flow that holds one is held to its own links as any is.
#[test]
fn a_flow_with_an_environment_in_it_is_forked() {
    use std::os::unix::fs::symlink;
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let secret = home.env.tmp.path().join("secrets/key");
    writes(&secret, "secret");
    let theirs = home.data.join("flowverses/theirs/installed");
    let mut fork = |name: &str, link: Option<&str>| {
        let at = theirs.join(name);
        flow(&at, name, &[("main", "")]);
        writes(&at.join(".venv/lib/python/x.py"), "x");
        fs::create_dir(at.join(".venv/bin")).unwrap();
        symlink(&secret, at.join(".venv/bin/python")).unwrap();
        symlink("python", at.join(".venv/bin/python3")).unwrap();
        symlink("nowhere", at.join(".venv/bin/gone")).unwrap();
        symlink("lib", at.join(".venv/lib64")).unwrap();
        if name == "feigned" {
            symlink(at.join("hmz.toml"), at.join(".venv/pyvenv.cfg")).unwrap();
        } else {
            writes(&at.join(".venv/pyvenv.cfg"), "home = /usr/bin\n");
        }
        if let Some(link) = link {
            symlink(&secret, at.join(link)).unwrap();
        }
        let asked = json!({"workspace": home.workspace(), "flow": format!("@theirs/{name}")});
        called(&mut client, "flows.fork", asked)
    };
    fork("whole", None).unwrap();
    let copied = home.own.join("whole/.venv");
    for (link, to) in [
        ("bin/python", secret.as_path()),
        ("bin/python3", Path::new("python")),
        ("bin/gone", Path::new("nowhere")),
        ("lib64", Path::new("lib")),
    ] {
        assert_eq!(fs::read_link(copied.join(link)).unwrap(), to);
    }
    let kept = fs::read_to_string(copied.join("lib/python/x.py")).unwrap();
    assert_eq!(kept, "x");
    for (name, link, refused) in [
        ("beside", Some("note.md"), "note.md"),
        // What makes an environment of a directory is a file of its own.
        ("feigned", None, ".venv/bin/"),
    ] {
        let (code, why) = fork(name, link).unwrap_err();
        assert_eq!(code, 400);
        assert!(why.contains(&format!("/{name}/{refused}")), "{why}");
        assert!(!home.own.join(name).exists());
    }
}

/// INV-DAEMON-001; effects.yaml, filesystem: a fork reads the flow and the workspace alone. A link
/// out of both is refused, but for one among the programs of an environment, which stays a link:
/// an environment exempts none of its other links, nor of the flow's.
#[test]
fn a_fork_keeps_no_link_out_of_the_flow_but_to_programs() {
    use std::os::unix::fs::symlink;
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let secret = home.env.tmp.path().join("secrets/key");
    writes(&secret, "secret");
    let theirs = home.data.join("flowverses/theirs/installed");
    let mut fork = |name: &str, env: &str, link: Option<&str>| {
        let at = theirs.join(name);
        flow(&at, name, &[("main", "")]);
        writes(&at.join("skills/a/SKILL.md"), "how");
        writes(&at.join(env).join("pyvenv.cfg"), "home = /usr/bin\n");
        writes(&at.join(env).join("lib/x.py"), "x");
        fs::create_dir(at.join(env).join("bin")).unwrap();
        symlink(&secret, at.join(env).join("bin/python")).unwrap();
        if let Some(link) = link {
            symlink(&secret, at.join(link)).unwrap();
        }
        let asked = json!({"workspace": home.workspace(), "flow": format!("@theirs/{name}")});
        called(&mut client, "flows.fork", asked)
    };
    for (name, env) in [("rooted", ""), ("nested", ".venv")] {
        fork(name, env, None).unwrap();
        let kept = fs::read_link(home.own.join(name).join(env).join("bin/python"));
        assert_eq!(kept.unwrap(), secret);
    }
    fs::create_dir_all(theirs.join("package/.venv/lib/site-packages")).unwrap();
    for (name, env, link) in [
        ("asset", "", "note.md"),
        ("skill", "", "skills/a/key"),
        ("skilled", "skills/a", "skills/a/key"),
        ("library", "", "lib/key"),
        ("libraries", ".venv", ".venv/lib/key"),
        ("package", ".venv", ".venv/lib/site-packages/x.py"),
        ("noted", ".venv", ".venv/note.md"),
        ("binned", ".venv", "skills/bin"),
    ] {
        let (code, why) = fork(name, env, Some(link)).unwrap_err();
        assert_eq!(code, 400);
        let said = format!("/{name}/{link} is a link out of the flow");
        assert!(why.ends_with(&said), "{why}");
        assert!(!home.own.join(name).exists());
    }
}

/// REQ-DAEMON-001: a fork shares nothing with what it is a copy of: a link of an environment is
/// kept only where it leads to the same in the copy. And an environment is one however it is
/// come to.
#[test]
fn a_forked_environment_leads_nowhere_into_the_original() {
    use std::os::unix::fs::symlink;
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let root = home.env.tmp.path().canonicalize().unwrap();
    let python = root.join("pythons/python");
    writes(&python, "python");
    let at = root.join("workspace/tools/one");
    assert!(at.starts_with(home.env.workspace.canonicalize().unwrap()));
    flow(&at, "one", &[("main", "")]);
    writes(&at.join("src/mine.py"), "mine");
    let beside = root.join("workspace/theirs");
    writes(&beside.join("mod.py"), "theirs");
    fs::create_dir_all(at.join(".venv/lib/python3/site-packages")).unwrap();
    let venv = at.join(".venv");
    writes(&venv.join("pyvenv.cfg"), "home = /usr/bin\n");
    writes(&venv.join("lib/x.py"), "x");
    fs::create_dir(venv.join("bin")).unwrap();
    for (link, to) in [
        (".venv/lib64", venv.join("lib")),
        (".venv/lib/mine", at.join("src")),
        (".venv/lib/again.py", "x.py".into()),
        (".venv/lib/round", "../../../one/src".into()),
        (".venv/bin/python", python.clone()),
        (".venv/bin/python3", "python".into()),
        (".venv/bin/python3.12", venv.join("bin/python")),
        (".venv/bin/pypy", "../../../../../pythons/python".into()),
        (".venv/bin/x.py", "../lib/x.py".into()),
        ("bin", ".venv/bin".into()),
        // To what the environment has a link to itself.
        ("python", ".venv/bin/python".into()),
        ("src/python", "../python".into()),
        ("runs", venv.join("bin/python")),
        (".venv/lib/python", "../bin/python".into()),
        (".venv/bin/tools", root.join("pythons")),
        ("src/tool", "../.venv/bin/tools/python".into()),
        // Out of the flow and in the workspace.
        (
            ".venv/lib/python3/site-packages/theirs",
            "../../../../../../theirs".into(),
        ),
        (
            "src/mod.py",
            "../.venv/lib/python3/site-packages/theirs/mod.py".into(),
        ),
        // To what is never copied.
        (".venv/lib/y.pyc", "__pycache__/y.pyc".into()),
    ] {
        symlink(to, at.join(link)).unwrap();
    }
    writes(&venv.join("lib/__pycache__/y.pyc"), "y");
    let asked = json!({"workspace": home.workspace(), "flow": "./tools/one"});
    called(&mut client, "flows.fork", asked).unwrap();
    let copied = home.own.join("one");
    let kept = |link: &str| fs::read_link(copied.join(link)).ok();
    for (link, to) in [
        (".venv/lib64", None),
        (".venv/lib/mine", None),
        (".venv/lib/again.py", Some("x.py".into())),
        (".venv/lib/round", None),
        (".venv/bin/python", Some(python.clone())),
        (".venv/bin/python3", Some("python".into())),
        (".venv/bin/python3.12", Some(python.clone())),
        (".venv/bin/pypy", Some(python.clone())),
        (".venv/bin/x.py", Some("../lib/x.py".into())),
        ("bin", None),
        ("bin/python", Some(python.clone())),
        ("bin/python3", Some("python".into())),
        ("bin/x.py", None),
        ("python", Some(".venv/bin/python".into())),
        ("src/python", Some("../python".into())),
        ("runs", Some(python.clone())),
        (".venv/lib/python", Some("../bin/python".into())),
        (".venv/bin/tools", Some(root.join("pythons"))),
        ("src/tool", Some("../.venv/bin/tools/python".into())),
        (".venv/lib/python3/site-packages/theirs", None),
        ("src/mod.py", None),
        (".venv/lib/y.pyc", None),
    ] {
        assert_eq!(kept(link), to, "{link}");
    }
    fs::remove_dir_all(&at).unwrap();
    fs::remove_dir_all(&beside).unwrap();
    for (file, said) in [
        (".venv/lib64/x.py", "x"),
        (".venv/lib64/mine/mine.py", "mine"),
        (".venv/lib/mine/mine.py", "mine"),
        (".venv/lib/round/mine.py", "mine"),
        (".venv/bin/python3.12", "python"),
        (".venv/bin/pypy", "python"),
        ("bin/python3", "python"),
        ("bin/x.py", "x"),
        ("python", "python"),
        ("src/python", "python"),
        ("runs", "python"),
        (".venv/lib/python", "python"),
        ("src/tool", "python"),
        (".venv/lib/python3/site-packages/theirs/mod.py", "theirs"),
        ("src/mod.py", "theirs"),
        (".venv/lib/y.pyc", "y"),
    ] {
        let found = fs::read_to_string(copied.join(file));
        assert_eq!(found.ok().as_deref(), Some(said), "{file}");
    }
}

/// REQ-DAEMON-001: a link of an environment to what is not there is kept where it would lead to the
/// same from the copy, and refused where that is the original or another place.
#[test]
fn a_fork_keeps_no_link_to_what_is_not_in_the_original() {
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let root = home.env.tmp.path().canonicalize().unwrap();
    let theirs = home.data.canonicalize().unwrap();
    let theirs = theirs.join("flowverses/theirs/installed");
    let of = |name: &str, to: &str| theirs.join(name).join(to);
    for (name, to, is_kept) in [
        ("near", "../lib/gone".into(), true),
        ("out", root.join("pythons/gone"), true),
        ("original", of("original", "py/bin/python3"), false),
        ("there", of("there", ".venv/bin/gone"), false),
        ("climbing", "../../../pythons/gone".into(), false),
    ] {
        let at = theirs.join(name);
        flow(&at, name, &[("main", "")]);
        writes(&at.join(".venv/pyvenv.cfg"), "home = /usr/bin\n");
        fs::create_dir(at.join(".venv/bin")).unwrap();
        std::os::unix::fs::symlink(&to, at.join(".venv/bin/python")).unwrap();
        let asked = json!({"workspace": home.workspace(), "flow": format!("@theirs/{name}")});
        let forked = called(&mut client, "flows.fork", asked);
        if is_kept {
            forked.unwrap();
            let kept = fs::read_link(home.own.join(name).join(".venv/bin/python"));
            assert_eq!(kept.unwrap(), to);
        } else {
            let (code, why) = forked.unwrap_err();
            assert_eq!(code, 400, "{why}");
            let said = format!("/{name}/.venv/bin/python leads nowhere: ");
            assert!(why.contains(&said), "{why}");
        }
    }
}

/// Whether a file under a directory says `secret`.
fn is_told(at: &Path) -> bool {
    let Ok(all) = fs::read_dir(at) else {
        return fs::read_to_string(at).unwrap() == "secret";
    };
    all.flatten().any(|one| is_told(&one.path()))
}

/// REQ-DAEMON-001: nothing that turns into a link while a flow is copied is read through: a file
/// of it, a directory, one on the way to where a link of it leads, nor the flow's own directory.
#[test]
fn what_is_swapped_for_a_link_is_not_read_by_a_fork() {
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let root = home.env.tmp.path();
    let secrets = root.join("secrets");
    writes(&secrets.join("a.md"), "secret");
    let review = home.env.workspace.join("tools/review");
    flow(&review, "review", &[("main", "")]);
    for file in ["note.md", "skills/a.md", "deep/er/a.md"] {
        writes(&review.join(file), "how");
    }
    std::os::unix::fs::symlink("deep/er/a.md", review.join("led.md")).unwrap();
    let (link, away) = (root.join("link"), root.join("away"));
    for (swapped, to) in [
        ("note.md", secrets.join("a.md")),
        ("skills", secrets.clone()),
        ("deep/er", secrets.clone()),
        ("", secrets.clone()),
    ] {
        let mut at = review.join(swapped);
        if swapped.is_empty() {
            at.clone_from(&review);
            // Looked through between the flow being found and its being copied.
            for one in 0..40 {
                let id = format!("other{one}");
                flow(&home.own.join(&id), &id, &[("main", "")]);
            }
        }
        let (forked, told) = std::thread::scope(|scope| {
            let forking = scope.spawn(|| {
                let asked = json!({"workspace": home.workspace(), "flow": "./tools/review"});
                let (mut forked, mut told) = (0, 0);
                for _ in 0..60 {
                    if called(&mut client, "flows.fork", asked.clone()).is_ok() {
                        let copied = home.own.join("review");
                        forked += 1;
                        told += usize::from(is_told(&copied));
                        fs::remove_dir_all(copied).unwrap();
                    }
                }
                (forked, told)
            });
            while !forking.is_finished() {
                std::os::unix::fs::symlink(&to, &link).unwrap();
                fs::rename(&at, &away).unwrap();
                fs::rename(&link, &at).unwrap();
                fs::remove_file(&at).unwrap();
                fs::rename(&away, &at).unwrap();
                std::thread::sleep(std::time::Duration::from_micros(500));
            }
            forking.join().unwrap()
        });
        assert!(forked > 0, "{swapped:?} was never there to copy");
        assert_eq!(told, 0, "{swapped:?}, of {forked}");
    }
}

/// REQ-DAEMON-001: a flow whose directory holds the workspace's own flows is copied without the
/// copy being made of it.
#[test]
fn a_workspace_that_is_a_flow_is_forked_into_itself_once() {
    let home = Home::new();
    flow(&home.env.workspace, "whole", &[("main", "")]);
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let asked = json!({"workspace": home.workspace(), "flow": "."});
    let said = called(&mut client, "flows.fork", asked).unwrap();
    assert_eq!(said["name"], "@local/whole");
    let copied = home.own.join("whole/.hmz/flows");
    let mut held: Vec<_> = fs::read_dir(copied)
        .unwrap()
        .flatten()
        .map(|one| one.file_name())
        .collect();
    held.sort();
    assert_eq!(held, ["goal", "many"]);
}

/// REQ-FLOW-002, REQ-FLOW-012: a manifest its schema refuses is passed over, and a ref of either
/// format is taken.
#[test]
fn manifests_are_held_to_their_schemas() {
    let home = Home::new();
    let own = &home.own;
    let base = "type = \"flow\"\nid = \"x\"\n";
    let python = "format = \"0\"\nname = \"X\"\n[entries.main]\nfunction = \"a:b\"\n";
    let exec = "format = \"1\"\n[exec]\ncommand = [\"x\"]\n";
    let pointed = "type = \"ref\"\n[ref]\nof = \"flowverse\"\n";
    let odd = "is not git+<url>[@<ref>][#<dir>], an https:// archive";
    let git = "git+https://k:s@h/r@";
    for (name, text, why) in [
        (
            "a",
            format!("url = \"http://x/y\"\n{base}{python}"),
            format!("url: 'http://x/y' {odd}"),
        ),
        (
            "b",
            format!("url = \"./here\"\n{base}{python}"),
            format!("url: './here' {odd}"),
        ),
        (
            "c",
            format!("url = \"{git}\"\n{base}{python}"),
            "url: 'git+https://***@h/r@' has an @ with no ref after it".into(),
        ),
        (
            "d",
            format!("name = \"\"\n{base}{exec}"),
            "name: String should have at least 1 character".into(),
        ),
        (
            "e",
            format!("{base}{exec}shell = true\n"),
            "exec.shell: Extra inputs are not permitted".into(),
        ),
        (
            "f",
            format!("{base}{exec}setup = []\n"),
            "exec.setup: Tuple should have at least 1 item after validation, not 0".into(),
        ),
        (
            "g",
            format!("format = \"0\"\n{pointed}url = \"\"\n"),
            "ref.url: a url is empty".into(),
        ),
        (
            "h",
            format!("format = \"1\"\n{pointed}url = \"http://h/verse.zip\"\n"),
            format!("ref.url: 'http://h/verse.zip' {odd}, or a path"),
        ),
        (
            "i",
            format!("format = \"0\"\n{pointed}url = \"git+ftp://h/r\"\n"),
            "ref.url: 'git+ftp://h/r': 'ftp://h/r' is not a URL git can fetch".into(),
        ),
        (
            "j",
            format!("format = \"0\"\n{pointed}url = \"https://h/verse\"\n"),
            "ref.url: 'https://h/verse' is not an archive: .zip, .tar, .tar.gz, .tgz, .tar.xz"
                .into(),
        ),
        (
            "k",
            format!("url = \"http://example.com\"\n{base}{python}"),
            format!("url: 'http://example.com' {odd}"),
        ),
        (
            "l",
            format!("url = \"git+https://me:TOKEN@h\u{2100}.example/o/r\"\n{base}{python}"),
            "url: netloc '***@h\u{2100}.example' contains invalid characters under NFKC normalization"
                .into(),
        ),
        // Signed in by a key with a `?` that was not escaped, which ends a host.
        (
            "m",
            format!("url = \"git+https://me\u{2100}:TO?KEN@h\u{2100}.example/o\"\n{base}{python}"),
            "url: netloc '***@h\u{2100}.example' contains invalid characters under NFKC normalization"
                .into(),
        ),
        (
            "team0",
            format!("format = \"0\"\n{pointed}url = \"../verse\"\n"),
            String::new(),
        ),
        (
            "team1",
            format!("format = \"1\"\n{pointed}url = \"https://h/verse%2ezip\"\n"),
            String::new(),
        ),
    ] {
        writes(&own.join(name).join("hmz.toml"), &text);
        let _daemon = home.env.spawn_foreground();
        let mut client = RpcClient::connect(&home.env.sock());
        client.hello();
        let asked = json!({"workspace": home.workspace()});
        let said = called(&mut client, "flows.list", asked).unwrap();
        let skipped = said["skipped"].as_array().unwrap();
        let ours = skipped
            .iter()
            .find(|one| one["at"] == json!(own.join(name)));
        let kind = if text.contains("\"ref\"") {
            "ref"
        } else {
            "flow"
        };
        if why.is_empty() {
            assert_eq!(ours, None, "{name}");
            let asked = json!({"workspace": home.workspace(), "name": format!("@{name}/x")});
            let (_, said) = called(&mut client, "flows.get", asked).unwrap_err();
            let hint = format!("the {name} flowverse has not been fetched yet");
            assert!(said.contains(&hint), "{said}");
        } else {
            let expected = format!("hmz.toml ({kind}): {why}");
            assert_eq!(ours.unwrap()["why"], json!(expected), "{name}");
        }
        fs::remove_dir_all(own.join(name)).unwrap();
    }
}

/// REQ-DAEMON-001: a repository's name is refused without what is signed into it.
#[test]
fn a_refusal_strikes_what_is_signed_into_a_repository() {
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    for named in [
        "git+https://me:TOKEN@h.example/o/r#my flow",
        "git+https://me:p@TOKEN@h.example/o/r",
        "git+ftp://me:TOKEN@h.example/o/r",
        "git+https://me:TOKEN@h.example/",
    ] {
        let mut ask = |method: &str, name: &str| {
            let asked = json!({"workspace": home.workspace(), name: named});
            called(&mut client, method, asked).unwrap_err().1
        };
        for why in [ask("flows.get", "name"), ask("flows.fork", "flow")] {
            assert!(why.contains("***@h.example/"), "{why}");
            assert!(!why.contains("TOKEN"), "{why}");
        }
    }
}

/// REQ-DAEMON-001: where a workspace's `.hmz` is an earlier installation's home, a copy is the
/// user's.
#[test]
fn a_fork_beside_an_earlier_home_is_the_users() {
    let home = Home::new();
    let root = home.env.tmp.path();
    fs::create_dir_all(root.join(".hmz/chats")).unwrap();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let asked = json!({"workspace": root, "flow": "@theirs/review"});
    let said = called(&mut client, "flows.fork", asked).unwrap();
    assert_eq!(said["name"], "@user/review");
    assert_eq!(said["at"], json!(home.data.join("flows/review")));
}

/// REQ-DAEMON-001: `-a` and `-e` are read over the drivers this machine has.
#[test]
fn agents_and_environments_are_parsed() {
    let home = Home::new();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let theirs = home.env.workspace.join(".hmz/harnessdrivers/double");
    fs::create_dir_all(&theirs).unwrap();
    fs::copy(double("harness").join("hmz.toml"), theirs.join("hmz.toml")).unwrap();
    let mut parse = |agents: Value, envs: Value| {
        let asked = json!({"workspace": home.workspace(), "agents": agents, "envs": envs});
        called(&mut client, "flows.parse", asked)
    };
    let (code, why) = parse(json!(["coder=double/m"]), json!([])).unwrap_err();
    assert_eq!(code, 400);
    let install = format!(
        "double runs only from an installed copy. Install or refresh it with hmz driver harness install {}",
        theirs.display()
    );
    assert!(why.ends_with(&install), "{why}");
    client.does(
        "harnessdrivers.install",
        json!({"source": double("harness")}),
    );
    let mut parse = |agents: Value| {
        let asked = json!({"workspace": home.workspace(), "agents": agents});
        called(&mut client, "flows.parse", asked)
    };
    let said = parse(json!(["coder=double@work/m/x:high, other=double/y"])).unwrap();
    let one = |role, provider, model, effort| {
        json!({"role": role, "harness": "double", "provider": provider, "model": model,
               "effort": effort, "cli": "double", "nous": ""})
    };
    let read = [
        one("coder", "work", "m/x", "high"),
        one("other", "", "y", ""),
    ];
    assert_eq!(said, json!({"agents": read, "envs": []}));
    // A virtual nous is the agent its first turn is taken by, and keeps its name.
    let smart = json!({"name": "smart", "graph": ["double@work/m:high", "double/y"]});
    client.does("nous.set", smart);
    let mut parse = |agents: Value| {
        let asked = json!({"workspace": home.workspace(), "agents": agents});
        called(&mut client, "flows.parse", asked)
    };
    let mut first = one("coder", "work", "m", "high");
    first["nous"] = json!("smart");
    let said = parse(json!(["coder=smart"])).unwrap();
    assert_eq!(said["agents"], json!([first]));
    for (agents, holds) in [
        (json!(["coder=nobody/x"]), "nobody"),
        (json!(["coder"]), "coder"),
    ] {
        let (code, why) = parse(agents).unwrap_err();
        assert!(code == 400 && why.contains(holds), "{why}");
    }
}

/// REQ-DAEMON-010: what a check is given is held to its shape before any flow is looked for.
#[test]
fn a_check_is_refused_for_what_it_is_given() {
    let home = Home::new();
    home.installs_envs();
    let _daemon = home.env.spawn_foreground();
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let mut check = |said: Value| {
        let mut asked = json!({"workspace": home.workspace(), "flow": "goal"});
        asked
            .as_object_mut()
            .unwrap()
            .extend(said.as_object().unwrap().clone());
        called(&mut client, "flows.check", asked)
    };
    let (code, why) = check(json!({"flow_env": "://invalid"})).unwrap_err();
    assert_eq!(code, 400, "{why}");
    let two = json!({"flow_env": "local/srv,gpu=local/data"});
    let why = "flow_env 'local/srv,gpu=local/data': names 2 environments, not one";
    assert_eq!(check(two), Err((400, why.to_owned())));
    let gone = home.env.tmp.path().join("gone");
    let why = format!("There is no directory {}.", gone.display());
    assert_eq!(check(json!({"workspace": gone})), Err((404, why)));
    assert!(!gone.exists());
    let named = "git+https://x.example/y#z";
    let why = format!("{named} is fetched from another machine; check it once fetched.");
    assert_eq!(check(json!({"flow": named})), Err((400, why)));
    let hint = "the official flowverse has not been fetched yet -- fetch it from /flow";
    let none = format!("nope: no flow is called 'nope' -- {hint}");
    assert_eq!(check(json!({"flow": "nope"})), Err((400, none.clone())));
    // A workspace that is not there is made only where it is one of no folder, which whoever
    // cleans this machine may take.
    let folderless = home.env.state.join("hmz/nofolder/gone");
    for gone in [home.env.tmp.path().join("gone"), folderless.join("in")] {
        let why = format!("There is no directory {}.", gone.display());
        let said = check(json!({"workspace": gone, "flow": "nope"}));
        assert_eq!(said, Err((404, why)));
        assert!(!gone.exists());
    }
    let said = check(json!({"workspace": folderless, "flow": "nope"}));
    assert_eq!(said, Err((400, none)));
    let made = fs::metadata(&folderless).unwrap();
    assert_eq!(made.permissions().mode() & 0o7777, 0o700);
}

/// Flows that declare what the test says, by where they are.
struct Declared {
    spec: FlowSpec,
    asked: Mutex<Vec<Found>>,
}

#[async_trait]
impl Declares for Declared {
    async fn describe(&self, flow: &Found) -> Result<FlowSpec, Failure> {
        self.asked.lock().unwrap().push(flow.clone());
        if flow.entry == "breaks" {
            return Err(Failure::new("FlowDefinitionError", "it will not import"));
        }
        Ok(self.spec.clone())
    }

    async fn params(
        &self,
        _flow: &Found,
        given: Map<String, Value>,
    ) -> Result<Map<String, Value>, Failure> {
        let errors = |path: Value| json!([{"path": path, "message": "Input should be less"}]);
        let refused = |path| Failure::new("ParamsError", "2 of them").with("errors", errors(path));
        match given.get("rounds").and_then(Value::as_i64) {
            Some(9) => Err(refused(json!(["rounds", 0]))),
            Some(8) => Err(refused(json!([]))),
            Some(7) => Err(Failure::new("FlowDefinitionError", "it is broken")),
            _ => Ok(Map::from_iter([("rounds".into(), json!(3))])),
        }
    }
}

struct Clis;

#[async_trait]
impl Installed for Clis {
    async fn clis(&self, workspace: &Path) -> Vec<(String, Nous)> {
        assert!(workspace.ends_with("workspace"), "{}", workspace.display());
        let one = |name: &str, reflective: &[Mode]| {
            let nous = Nous {
                spec: name.into(),
                harness: name.into(),
                reflective: reflective.to_vec(),
                ..Nous::default()
            };
            (name.to_owned(), nous)
        };
        vec![
            one("codex", &[Mode::Mcp]),
            one("claude", &[Mode::Mcp, Mode::Cli]),
            one("agy", &[]),
        ]
    }

    async fn backends(&self, _workspace: &Path) -> Map<String, Value> {
        let said = json!({"clis": {}, "installable": {}, "adding": {}, "swarms": []});
        said.as_object().unwrap().clone()
    }
}

struct Admits(Mutex<Vec<Start>>);

#[async_trait]
impl Admission for Admits {
    async fn check(&self, start: Start) -> Result<Map<String, Value>, RpcError> {
        self.0.lock().unwrap().push(start);
        let said = json!({"names": {"coder": "x"}, "budget": {}, "backup": [], "unreadable": "",
            "strict_cost_caps": {"on": false, "by": "default", "accounted": false}, "holders": {}});
        Ok(said.as_object().unwrap().clone())
    }
}

fn spec() -> FlowSpec {
    let role = |name: &str, more: Value| {
        let mut said = json!({"name": name, "required": true, "multiple": false, "outworlder": false,
            "capabilities": [], "skills": [], "tools": [],
            "permission": {"preset": "read-only", "network": true, "granular": []}});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    let env = |name: &str, more: Value| {
        let mut said = json!({"name": name, "required": true, "local": false, "capabilities": []});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    let tool = json!([{"name": "ask", "about": "", "mode": "cli"}]);
    serde_json::from_value(json!({
        "ref": "goal:main", "name": "goal", "description": "says the function",
        "hidden": false, "resumable": true, "at": "/x", "params": {"type": "object"},
        "agents": [
            role("coder", json!({"skills": ["a"]})),
            role("shell", json!({"required": false, "tools": tool})),
            role("panel", json!({"required": false, "multiple": true, "harness": "claude"})),
            role("boss", json!({"outworlder": true})),
        ],
        "envs": [
            env("home", json!({"local": true})),
            env("gpu", json!({"capabilities": ["ShellEnvMixin", "GPUEnvMixin", "GitEnvMixin",
                "CPUEnvMixin"], "driver": "ssh",
                "amounts": {"gpu_count": 2, "gpu_memory": 8, "cpu_count": 4, "memory": 16}, "image": "x"})),
        ],
        "pools": [{"name": "many", "required": false, "env": env("many", json!({})),
            "max": {"cpu_count": 2}, "total": {"memory": 64}}],
    }))
    .unwrap()
}

/// The flows of a home, as a daemon with everything in place serves them.
struct Served {
    home: Home,
    serving: Serving,
    declared: Arc<Declared>,
    admits: Arc<Admits>,
}

impl Served {
    fn new() -> Self {
        let home = Home::new();
        let places = home.places();
        let asked = Mutex::default();
        let declared = Arc::new(Declared {
            spec: spec(),
            asked,
        });
        let admits = Arc::new(Admits(Mutex::default()));
        let loads = declared.clone();
        let serving = Serving {
            flows: Arc::new(Finding::new(&places)),
            places,
            declares: Arc::new(move |_| loads.clone()),
            installed: Arc::new(Clis),
        };
        Self {
            home,
            serving,
            declared,
            admits,
        }
    }

    fn whose(&self) -> Whose {
        Whose {
            workspace: self.home.env.workspace.clone(),
            own: true,
        }
    }

    async fn sets(&self, said: Value) -> RpcResult {
        let said = said.as_object().unwrap();
        answers(
            "flows.setup",
            self.serving.setup(&self.home.env.workspace, said).await,
        )
    }

    /// Has an epic of a flow stop with its progress saved, and gives its name.
    fn saves(&self, flow: &str) -> String {
        let begins = EpicBegins {
            flow: flow.to_owned(),
            git_ref: flow.to_owned(),
            workspace: self.home.env.workspace.clone(),
            params: json!({}),
            resumable: true,
            ..EpicBegins::default()
        };
        let epic = Making(self.home.places()).epic(begins).unwrap();
        let header = json!({"t": "journal", "v": 1});
        let call = json!({"t": "call", "id": 1, "parent": 0, "digest": "d", "seq": 0, "ref": flow});
        writes(
            &epic.path().join("resume.jsonl"),
            &format!("{header}\n{call}\n"),
        );
        epic.end(Ending::Stopped).unwrap();
        epic.path()
            .file_name()
            .unwrap()
            .to_str()
            .unwrap()
            .to_owned()
    }

    /// Installs the stand-in driver, so that `-a` has a CLI to name.
    fn installs(&self) {
        let at = self.home.data.join("harnessdrivers/double");
        fs::create_dir_all(&at).unwrap();
        fs::copy(double("harness").join("hmz.toml"), at.join("hmz.toml")).unwrap();
    }
}

/// An answer held to the contract of its method.
fn answers(method: &str, said: RpcResult) -> RpcResult {
    let answer = match &said {
        Ok(result) => json!({"result": result}),
        Err(why) => json!({"error": {"code": why.code, "message": why.message}}),
    };
    contract::answered(method, &answer);
    said
}

fn why(said: RpcResult) -> (i64, String) {
    let why = said.unwrap_err();
    (why.code, why.message)
}

/// REQ-DAEMON-014: what a flow declares is asked of its worker, and answered role by role.
#[tokio::test]
async fn a_flow_is_answered_as_it_declares_itself() {
    let served = Served::new();
    let epic = served.saves("goal:main");
    let said = served.serving.got(served.whose(), "goal").await;
    let said = answers("flows.get", said).unwrap();
    let asked = served.declared.asked.lock().unwrap()[0].clone();
    assert_eq!(
        asked.at,
        served.home.data.join("flows/deep/er/goal"),
        "the user's comes first"
    );
    assert_eq!(
        (asked.entry.as_str(), asked.named.as_str()),
        ("main", "@user/goal")
    );
    assert_eq!(
        (&said["name"], &said["ref"]),
        (&json!("goal"), &json!("goal:main"))
    );
    assert_eq!(
        said["description"], "all of goal",
        "its hmz.toml's over its function's"
    );
    assert_eq!(
        (&said["resumes"], &said["resumed"]),
        (&json!(true), &json!(epic))
    );
    let agent = |name: &str, more: Value| {
        let mut said = json!({"name": name, "required": true, "auto": false, "harness": "",
            "permission": {"preset": "read-only", "network": true, "granular": []},
            "skills": [], "clis": ["agy", "claude", "codex"], "multiple": false});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    assert_eq!(
        said["agents"],
        json!([
            agent("coder", json!({"skills": ["a"]})),
            agent("shell", json!({"required": false, "clis": ["claude"]})),
            agent(
                "panel",
                json!({"required": false, "multiple": true, "harness": "claude", "clis": ["claude"]})
            ),
            agent("boss", json!({"auto": true})),
        ])
    );
    let env = |name: &str, more: Value| {
        let mut said = json!({"name": name, "required": true, "auto": false, "cpu": 0, "memory": 0,
            "gpu": 0, "gpu_memory": 0, "capabilities": [], "image": "", "driver": "", "pool": false});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    assert_eq!(
        said["envs"],
        // What a role asks of its machine is in its amounts, and not among what it may do there.
        json!([
            env("home", json!({"auto": true})),
            env(
                "gpu",
                json!({"cpu": 4, "memory": 16, "gpu": 2, "gpu_memory": 8, "image": "x",
                "driver": "ssh", "capabilities": ["GitEnvMixin", "ShellEnvMixin"]})
            ),
            env(
                "many",
                json!({"required": false, "pool": true, "max_cpu": 2, "total_cpu": null,
                "max_memory": null, "total_memory": 64, "max_gpu": null, "total_gpu": null,
                "max_gpu_memory": null})
            ),
        ])
    );
    assert_eq!(
        said["remembered"],
        json!({"agents": {}, "envs": {}, "params": {}, "budget": {}, "profile_flow": false,
            "profile_environment": false, "backup": null})
    );
    // One whose hmz.toml says nothing about it is described as its function is.
    writes(
        &served.home.own.join("terse/hmz.toml"),
        "format = \"0\"\ntype = \"flow\"\nid = \"terse\"\nname = \"terse\"\n\
         [entries.main]\nfunction = \"__init__:main\"\n",
    );
    let terse = served.serving.got(served.whose(), "@local/terse").await;
    let said = answers("flows.get", terse).unwrap();
    assert_eq!(said["description"], "says the function");
    flow(&served.home.own.join("bad"), "bad", &[("breaks", "")]);
    let broken = served.serving.got(served.whose(), "@local/bad").await;
    let said = "@local/bad cannot be set up: it will not import".to_owned();
    assert_eq!(why(answers("flows.get", broken)), (404, said));
}

/// REQ-DAEMON-001: one of several entry points is named by its key, and the only one there is may
/// be, whoever the flow is from and whether or not its name says so.
#[tokio::test]
async fn an_entry_point_is_named_where_there_are_several() {
    let served = Served::new();
    let two = [("x", ""), ("y", "")];
    let data = &served.home.data;
    flow(&data.join("flows/mine"), "mine", &two);
    flow(&data.join("flowverses/theirs/installed/both"), "both", &two);
    for (name, entry) in [
        ("mine:x", "x"),
        ("@user/mine:y", "y"),
        ("both:y", "y"),
        ("@theirs/both:x", "x"),
        ("goal:main", "main"),
        ("review:main", "main"),
        ("@theirs/review:main", "main"),
    ] {
        let said = served.serving.got(served.whose(), name).await;
        answers("flows.get", said).unwrap();
        let asked = served.declared.asked.lock().unwrap().pop().unwrap();
        assert_eq!(asked.entry, entry, "{name}");
    }
    for name in ["mine", "@user/mine", "both", "@theirs/both"] {
        let said = served.serving.got(served.whose(), name).await;
        let refused = format!("{name} has 2 entry points, x, y; name one as {name}:<key>.");
        assert_eq!(why(answers("flows.get", said)), (404, refused));
    }
}

/// openrpc.json `flows.get`: a bare name is the user's flow of it, or else the one installed, answering to
/// its one entry point's key as well; one of several is refused with them all.
#[tokio::test]
async fn a_bare_name_comes_to_an_entry_point_or_is_told_of_them() {
    let served = Served::new();
    let data = &served.home.data;
    let several = [("y", ""), ("x", "")];
    flow(&data.join("flows/multi"), "multi", &several);
    let official = data.join("flowverses/official/installed");
    flow(&official.join("lone"), "lone", &[("main", "")]);
    flow(&official.join("pair"), "pair", &several);
    for name in ["multi", "pair"] {
        let got = served.serving.got(served.whose(), name).await;
        let said = format!("{name} has 2 entry points, x, y; name one as {name}:<key>.");
        assert_eq!(why(got), (404, said));
    }
    for (name, at, entry) in [
        ("multi:x", data.join("flows/multi"), "x"),
        ("pair:y", official.join("pair"), "y"),
        ("goal:main", data.join("flows/deep/er/goal"), "main"),
        ("lone", official.join("lone"), "main"),
        ("lone:main", official.join("lone"), "main"),
    ] {
        let said = served.serving.got(served.whose(), name).await.unwrap();
        assert_eq!(said["name"], name);
        let asked = served.declared.asked.lock().unwrap().pop().unwrap();
        assert_eq!((asked.at, asked.entry.as_str()), (at, entry), "{name}");
    }
}

/// Packs the flow of an id, in a directory of its name, into a `.tar.gz`.
fn packed(at: &Path, id: &str) {
    let from = tempfile::tempdir().unwrap();
    flow(from.path(), id, &[("main", "")]);
    fs::create_dir_all(at.parent().unwrap()).unwrap();
    let into = flate2::write::GzEncoder::new(
        fs::File::create(at).unwrap(),
        flate2::Compression::default(),
    );
    let mut made = tar::Builder::new(into);
    made.append_dir_all(id, from.path()).unwrap();
    made.into_inner().unwrap().finish().unwrap();
}

/// REQ-DAEMON-014: a flow kept as an archive is on offer by its id and found by its path, and is
/// opened to be run; what only has the name of one is no flow.
#[tokio::test]
async fn a_flow_kept_as_an_archive_is_opened() {
    let served = Served::new();
    let (mine, here) = (served.home.data.join("flows"), &served.home.env.workspace);
    packed(&mine.join("kept.tar.gz"), "boxed");
    packed(&here.join("near.tar.gz"), "near");
    for junk in [mine.join("junk.tar.gz"), here.join("junk.tar.gz")] {
        writes(&junk, "not one");
    }
    let offered = served.serving.listed(served.whose()).await;
    let has = |one: &Value, name: &str| one["name"] == name;
    let flows = offered["flows"].as_array().unwrap();
    assert!(flows.iter().any(|one| has(one, "@user/boxed")), "{flows:?}");
    let skipped = offered["skipped"].as_array().unwrap();
    let junk = json!(mine.join("junk.tar.gz"));
    assert!(skipped.iter().any(|one| one["at"] == junk), "{skipped:?}");
    for (named, id) in [("boxed", "boxed"), ("./near.tar.gz", "near")] {
        let found = served.finds(named, None).await.unwrap();
        let text = fs::read_to_string(found.at.join("hmz.toml")).unwrap();
        assert!(text.contains(&format!("id = \"{id}\"")), "{text}");
        assert!(found.at.join("__init__.py").is_file());
        assert_eq!(found.entry, "main");
    }
    let (kind, why) = served.finds("./junk.tar.gz", None).await.unwrap_err();
    assert_eq!(kind, "FlowNotFound");
    assert_eq!(why, "./junk.tar.gz: there is no flow at ./junk.tar.gz");
}

/// REQ-DAEMON-014: an archive whose headers say more of a file than any file has said of it is told
/// of where flows are listed, and the others are on offer.
#[tokio::test]
async fn an_archive_that_says_too_much_is_skipped() {
    let served = Served::new();
    let mine = served.home.data.join("flows");
    packed(&mine.join("kept.tar.gz"), "boxed");
    let at = mine.join("long.tar.gz");
    let into =
        flate2::write::GzEncoder::new(fs::File::create(&at).unwrap(), flate2::Compression::fast());
    let mut made = tar::Builder::new(into);
    let mut head = tar::Header::new_gnu();
    head.set_size(1);
    let name = "a/".repeat(1 << 20);
    made.append_data(&mut head, name, &b"x"[..]).unwrap();
    made.into_inner().unwrap().finish().unwrap();

    let offered = served.serving.listed(served.whose()).await;
    let flows = offered["flows"].as_array().unwrap();
    let kept = flows.iter().any(|one| one["name"] == "@user/boxed");
    assert!(kept, "{flows:?}");
    let skipped = offered["skipped"].as_array().unwrap();
    let told = skipped.iter().find(|one| one["at"] == json!(at));
    let why = "more is said of a member than of any file";
    assert!(
        told.is_some_and(|one| one.to_string().contains(why)),
        "{skipped:?}"
    );
}

/// REQ-DAEMON-014: params are read by the flow's own class, the first one refused said.
#[tokio::test]
async fn params_are_read_through_the_flow() {
    let served = Served::new();
    let read = async |rounds: i64| {
        let given = Map::from_iter([("rounds".to_owned(), json!(rounds))]);
        let said = served.serving.params(served.whose(), "goal", given).await;
        answers("flows.params", said)
    };
    assert_eq!(read(1).await.unwrap(), json!({"params": {"rounds": 3}}));
    assert_eq!(
        why(read(9).await),
        (400, "rounds.0: Input should be less".into())
    );
    assert_eq!(why(read(8).await), (400, "Input should be less".into()));
    assert_eq!(
        why(read(7).await),
        (404, "goal cannot be set up: it is broken".into())
    );
}

/// REQ-DAEMON-001: a set-up is written down as it is read back, and refused whole.
#[tokio::test]
async fn a_flow_is_set_up_and_remembered() {
    let served = Served::new();
    served.installs();
    flow(
        &served.home.data.join("flows/chat"),
        "chat",
        &[("main", "")],
    );
    let at = served.home.env.settings_toml();
    writes(
        &at,
        "# mine\n[backup]\ntargets = [{name = \"far\", url = \"u\"}, {name = \"-\", url = \"u\"}]\n\
         [nous.smart]\ngraph = [\"double/m\"]\n[nous.fast]\ntries = 2\n[nous.odd]\ngraph = 3\n\
         [nous.one]\ngraph = \"other\"\n[nous.other]\ngraph = \"one\"\n\
         [workspaces.\"/before\".flows.goal.envs]\nwork = \"local@/srv\"\n",
    );
    let good = |more: Value| {
        let mut said = json!({"flow": "@user/goal", "agents": {"coder": "double/m:high"},
            "budget": {"duration": 5400, "cost": 2}});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    let before = fs::read(&at).unwrap();
    for (said, code, message) in [
        (
            json!({"flow": "nope"}),
            404,
            "nope is not a flow on offer here -- the official flowverse has not been fetched yet -- fetch it from /flow",
        ),
        // Only by the very name it is offered by.
        (
            json!({"flow": "@user/goal:main"}),
            404,
            "@user/goal:main is not a flow on offer here.",
        ),
        (
            json!({"agents": {}}),
            400,
            "@user/goal needs an agent for coder.",
        ),
        (
            json!({"agents": {"coder": "nobody"}}),
            400,
            "coder is not given an agent as -a spells one: nobody.",
        ),
        // Nor is a virtual nous that starts nowhere: with no graph, a broken one, one come round.
        (
            json!({"agents": {"coder": "fast"}}),
            400,
            "coder is not given an agent as -a spells one: fast.",
        ),
        (
            json!({"agents": {"coder": "odd"}}),
            400,
            "coder is not given an agent as -a spells one: odd.",
        ),
        (
            json!({"agents": {"coder": "one"}}),
            400,
            "coder is not given an agent as -a spells one: one.",
        ),
        (
            json!({"agents": {"coder": ["double/m"]}}),
            400,
            "coder accepts a single agent, not a list.",
        ),
        (
            json!({"budget": {}}),
            400,
            "@user/goal needs at least one limit on what it may spend.",
        ),
        // One of the name a chat goes by is a flow like another.
        (
            json!({"flow": "@user/chat", "budget": {}}),
            400,
            "@user/chat needs at least one limit on what it may spend.",
        ),
        // Neither says how much may be spent.
        (
            json!({"budget": {"cost": null, "graceful": false}}),
            400,
            "@user/goal needs at least one limit on what it may spend.",
        ),
        (
            json!({"backup": ["far", "-", "x"]}),
            400,
            "There is no backup target named -, x.",
        ),
    ] {
        let said = good(said);
        let refused = why(served.sets(said).await);
        assert_eq!(refused, (code, message.to_owned()));
    }
    assert_eq!(fs::read(&at).unwrap(), before, "nothing refused is written");
    let more = json!({"agents": {"coder": "double/m:high", "panel": ["double/a", "double@w/b"]},
        "envs": {"gpu": "ssh@lab/srv"}, "params": {"rounds": 3}, "profile_flow": true,
        "backup": ["far", "far"]});
    let said = served.sets(good(more)).await.unwrap();
    let kept = json!({
        "agents": {"coder": "double/m:high", "panel": ["double/a:auto", "double@w/b:auto"]},
        "envs": {"gpu": "ssh@lab/srv"}, "params": {"rounds": 3},
        "budget": {"graceful": true, "duration": "PT1H30M", "cost": 2},
        "profile_flow": true, "profile_environment": false, "backup": ["far"]});
    assert_eq!(said["remembered"], kept);
    let whole = fs::read_to_string(&at).unwrap();
    assert!(
        whole.contains("work = \"local@/srv\"") && whole.contains("spelling = 2"),
        "{whole}"
    );
    // What a set-up does not name of these is left as it was; the rest is what it says.
    let said = served.sets(good(json!({}))).await.unwrap();
    assert_eq!(said["remembered"]["envs"], kept["envs"]);
    assert_eq!(said["remembered"]["backup"], kept["backup"]);
    assert_eq!(said["remembered"]["profile_flow"], false);
    let listed = served.serving.listed(served.whose()).await;
    assert_eq!(listed["flow"], "@user/goal");
    // A virtual nous is kept by its name alone.
    let more = json!({"agents": {"coder": "smart"}});
    let said = served.sets(good(more)).await.unwrap();
    assert_eq!(said["remembered"]["agents"], json!({"coder": "smart"}));
}

/// settings.schema.json: "applies one change to the file as it then is": what a file holds and no
/// answer has room for stays through a set-up, and a date where a table goes is no table.
#[tokio::test]
async fn a_set_up_keeps_what_no_answer_has_room_for() {
    let served = Served::new();
    served.installs();
    let at = served.home.env.settings_toml();
    let good = |params: Value| {
        json!({"flow": "@user/goal", "agents": {"coder": "double/m:high"},
            "budget": {"cost": 2}, "params": params})
    };
    writes(&at, "workspaces = 1979-05-27\n");
    served.sets(good(json!({"seed": 7}))).await.unwrap();
    let kept = fs::read_to_string(&at).unwrap();
    assert!(kept.contains("seed = 7\n"), "{kept}");
    let target = "[[backup.targets]]\nname = \"far\"\nurl = \"u\"\nevery = 9223372036854775808\n";
    let kept = kept.replace("seed = 7\n", "seed = 18446744073709551616\n");
    writes(&at, &format!("{kept}\n{target}"));
    let params = json!({"seed": "18446744073709551616", "next": u64::MAX, "n": 1});
    let mut sent = good(params.clone());
    sent["backup"] = json!(["far"]);
    let said = served.sets(sent).await.unwrap();
    assert_eq!(said["remembered"]["params"], params);
    assert_eq!(said["remembered"]["backup"], json!(["far"]));
    let kept = fs::read_to_string(&at).unwrap();
    for line in [
        "seed = 18446744073709551616\n",
        "next = 18446744073709551615\n",
    ] {
        assert!(kept.contains(line), "{kept}");
    }
}

/// REQ-DAEMON-001: a flow a flowverse lists and nobody installed is told of before the
/// workspace's own of that name, as Python tells it (`flows-not-installed` of the goldens).
#[tokio::test]
async fn a_missing_install_is_told_of_first() {
    let served = Served::new();
    let catalog = served.home.env.tmp.path().join("catalog");
    writes(
        &catalog.join("hmz.toml"),
        "format = \"0\"\ntype = \"flowverse\"\nname = \"Team\"\nflows = \".\"\n",
    );
    flow(&catalog.join("sized"), "sized", &[("main", "")]);
    let team = "format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"flowverse\"\nurl = ";
    let team = format!("{team}\"{}\"\n", catalog.display());
    writes(&served.home.own.join("team/hmz.toml"), &team);
    flow(&served.home.own.join("sized"), "sized", &[("main", "")]);
    let missing = "not installed -- install it from /flow (flowverse team)";
    for (name, reason) in [
        (
            "sized",
            format!("{missing}. The separate workspace flow is @local/sized."),
        ),
        ("@team/sized", missing.to_owned()),
    ] {
        let expected = format!("{name} is not a flow on offer here -- {reason}");
        let got = served.serving.got(served.whose(), name).await;
        assert_eq!(why(got), (404, expected.clone()));
        let said = json!({"flow": name, "budget": {"cost": 1}});
        assert_eq!(why(served.sets(said).await), (404, expected));
    }
}

/// REQ-DAEMON-001: a clone of the URL a flowverse had before is none of the one it has now, and
/// lists nothing for it.
#[tokio::test]
async fn a_clone_of_another_url_is_not_the_flowverses() {
    let served = Served::new();
    let upstream = |name: &str| {
        let at = served.home.env.tmp.path().join(name);
        let text = "format = \"0\"\ntype = \"flowverse\"\nname = \"Team\"\nflows = \".\"\n";
        writes(&at.join("hmz.toml"), text);
        flow(&at.join("sized"), "sized", &[("main", "")]);
        git(&at, &["init", "--quiet"]);
        git(&at, &["add", "--all"]);
        git(&at, &["commit", "--quiet", "--message", "x"]);
        format!("git+file://{}", at.display())
    };
    let (was, now) = (upstream("was"), upstream("now"));
    let points = |url: &str| {
        let text = "format = \"0\"\ntype = \"ref\"\n[ref]\nof = \"flowverse\"\nurl = ";
        writes(
            &served.home.own.join("team/hmz.toml"),
            &format!("{text}\"{url}\"\n"),
        );
    };
    let asked = async || why(served.serving.got(served.whose(), "@team/sized").await).1;
    let unfetched = "@team/sized is not a flow on offer here -- the team flowverse has not been \
                     fetched yet -- fetch it from /flow";
    points(&was);
    assert_eq!(asked().await, unfetched);
    let catalog = Catalog::new(&served.serving.places, Some(served.whose().workspace));
    catalog.fetch("team").unwrap();
    let listed = "@team/sized is not a flow on offer here -- not installed -- install it from \
                  /flow (flowverse team)";
    assert_eq!(asked().await, listed);
    points(&now);
    assert_eq!(asked().await, unfetched);
}

/// REQ-DAEMON-024: settings that cannot be read are neither written over nor taken for written.
#[tokio::test]
async fn a_set_up_is_refused_over_broken_settings() {
    let served = Served::new();
    served.installs();
    let at = served.home.env.settings_toml();
    writes(&at, "[broken\n");
    let said =
        json!({"flow": "@user/goal", "agents": {"coder": "double/m"}, "budget": {"cost": 1}});
    let (_, message) = why(served.sets(said).await);
    assert!(message.contains(at.to_str().unwrap()), "{message}");
    assert_eq!(fs::read_to_string(&at).unwrap(), "[broken\n");
}

/// REQ-DAEMON-010: a check hands everything given to what admits a start, and answers with it.
#[tokio::test]
async fn a_check_is_admitted_and_answered() {
    let served = Served::new();
    let said =
        json!({"flow": "goal", "flow_env": null, "agents": {"coder": "double/m"}, "resume": true});
    let workspace = &served.home.env.workspace;
    let checked = served
        .serving
        .checked(workspace, said.as_object().unwrap(), &*served.admits)
        .await;
    let checked = answers("flows.check", checked).unwrap();
    assert_eq!(
        (&checked["flow"], &checked["ref"]),
        (&json!("goal"), &json!("goal:main"))
    );
    assert_eq!(checked["declared"]["ref"], "goal:main");
    assert_eq!(checked["names"], json!({"coder": "x"}));
    let start = served.admits.0.lock().unwrap().remove(0);
    assert_eq!((&start.workspace, json!(start.said)), (workspace, said));
    for (said, message) in [
        (
            json!({"agents": {"coder": 1}}),
            "agents is each role's spec, as text.",
        ),
        (
            json!({"envs": {"gpu": ["a"]}}),
            "envs is each role's spec, as text.",
        ),
        (json!({"flow_env": 3}), "flow_env must be a string."),
        (
            json!({"flow": " git+https://me:key@x.example/y"}),
            " git+https://***@x.example/y is fetched from another machine; check it once fetched.",
        ),
        (
            json!({"backup": "far"}),
            "backup is a list of backup target names.",
        ),
    ] {
        let refused = served
            .serving
            .checked(workspace, said.as_object().unwrap(), &*served.admits)
            .await;
        assert_eq!(why(refused), (400, message.to_owned()));
    }
}

/// Goes on once what is asked beside it was asked too.
struct Beside(tokio::sync::Barrier);

impl Beside {
    async fn meets(&self) {
        let met = tokio::time::timeout(std::time::Duration::from_secs(10), self.0.wait()).await;
        met.expect("the other is asked meanwhile");
    }
}

#[async_trait]
impl Installed for Beside {
    async fn clis(&self, workspace: &Path) -> Vec<(String, Nous)> {
        self.meets().await;
        Clis.clis(workspace).await
    }

    async fn backends(&self, workspace: &Path) -> Map<String, Value> {
        Clis.backends(workspace).await
    }
}

#[async_trait]
impl Admission for Beside {
    async fn check(&self, start: Start) -> Result<Map<String, Value>, RpcError> {
        self.meets().await;
        Admits(Mutex::default()).check(start).await
    }
}

/// The drivers a check asks and those that say what may be given are asked at the same time.
#[tokio::test]
async fn a_check_asks_for_what_may_be_given_meanwhile() {
    let mut served = Served::new();
    let beside = Arc::new(Beside(tokio::sync::Barrier::new(2)));
    served.serving.installed = beside.clone();
    let workspace = &served.home.env.workspace;
    let said = json!({"flow": "goal", "agents": {"coder": "double/m"}});
    let checked = served.serving;
    let checked = checked.checked(workspace, said.as_object().unwrap(), &*beside);
    let checked = answers("flows.check", checked.await).unwrap();
    assert_eq!(checked["names"], json!({"coder": "x"}));
    assert_eq!(checked["declared"]["name"], "goal");
}

/// REQ-DAEMON-011: a `flow_env` on another driver than the flow is typed as is refused.
#[tokio::test]
async fn a_flow_env_on_another_driver_is_refused() {
    let mut served = Served::new();
    let saved = "[machines.docker.box]\nendpoint = \"local\"\n";
    writes(&served.home.env.settings_toml(), saved);
    served.home.installs_envs();
    let mut typed = spec();
    typed.flow_env = Some(EnvRole {
        driver: Some("docker".into()),
        ..typed.envs[0].clone()
    });
    let typed = Arc::new(Declared {
        spec: typed,
        asked: Mutex::default(),
    });
    served.serving.declares = Arc::new(move |_| typed.clone());
    let workspace = served.home.env.workspace.clone();
    let check = async |given: &str| {
        let said = json!({"flow": "goal", "flow_env": given});
        served
            .serving
            .checked(&workspace, said.as_object().unwrap(), &*served.admits)
            .await
    };
    let expected =
        "goal: flow_env is typed as docker's own, and cannot be given a local environment";
    assert_eq!(why(check("local/srv").await), (400, expected.to_owned()));
    check("docker@box/srv").await.unwrap();
    check("").await.unwrap();
}

/// REQ-DAEMON-010: an environment is `<driver>[@<machine>][/<workdir>]`, so an `@` after the first
/// `/` is the workdir's own and names no machine.
#[test]
fn an_at_sign_in_a_workdir_names_no_machine() {
    let home = Home::new();
    home.installs_envs();
    writes(
        &home.env.settings_toml(),
        "[machines.ssh.lab]\nhost = \"lab.example\"\n",
    );
    let known = Here::new(&home.places(), &home.env.workspace);
    let read = |given: &str| {
        let read = read_flow_env(&known, given).unwrap().unwrap();
        (read.driver, read.provider, read.workdir)
    };
    let as_said = |driver: &str, name: &str, workdir: &str| {
        (driver.to_owned(), name.to_owned(), workdir.to_owned())
    };
    assert_eq!(read("local/srv/a@b"), as_said("local", "", "/srv/a@b"));
    assert_eq!(read("local/@lab/x"), as_said("local", "", "/@lab/x"));
    assert_eq!(read("ssh@lab/srv/a@b"), as_said("ssh", "lab", "/srv/a@b"));
    assert_eq!(
        read("ssh@[me@far.example]/~/a@b"),
        as_said("ssh", "[me@far.example]", "~/a@b")
    );
    let why = read_flow_env(&known, "ssh/srv/a@lab").unwrap_err();
    assert!(why.contains("ssh has nothing on this machine"), "{why}");
}

/// REQ-DAEMON-001: the env drivers there are, Humanize's own in the order they are told of.
#[tokio::test]
async fn environments_are_listed_with_what_was_added_last() {
    let served = Served::new();
    served.home.installs_envs();
    let answer = served.serving.backends(&served.home.env.workspace).await;
    assert_eq!(
        answers("flows.backends", answer).unwrap()["envs"],
        json!([
            "local",
            "ssh",
            "docker",
            "swarm",
            "apple-container",
            "slurm",
            "another"
        ])
    );
}

/// Has a flow declare what it is said to by a worker of its own, `doubles/flow`.
fn works(at: &Path, spec: &Value) {
    let text = "format = \"1\"\ntype = \"flow\"\nid = \"worked\"\nname = \"worked\"\n\
                description = \"works by itself\"\n\
                [exec]\ncommand = [\"python3\", \"flow_worker.py\"]\n\
                [entries.main]\nfunction = \"worked:main\"\n";
    writes(&at.join("hmz.toml"), text);
    let worker = double("flow").join("flow_worker.py");
    fs::copy(worker, at.join("flow_worker.py")).unwrap();
    writes(&at.join("spec.json"), &spec.to_string());
}

/// REQ-DAEMON-001: each CLI here is told of with its accounts, one that lacks what its driver
/// needs with the way to add it, and one that is not here with that alone.
#[test]
fn coding_agents_are_told_of_with_their_accounts() {
    let home = Home::new();
    drivers::settings(
        &home.env,
        "[clis]\nmine = [\"sh\", \"-c\", \"true\"]\nlost = [\"/nonexistent/lost\"]\n\
         empty = []\nbare = { command = [] }\n",
    );
    let install = |id: &str, order, also| Driver::install(&home.env, id, order, &[], also);
    let ways = json!([{"name": "key", "about": "a key",
        "asks": [{"env": "WHOLE_KEY", "about": "the key", "secret": true}]}]);
    let whole = json!({"profile": {"swarms": true, "ways": ways}, "models": {"advisory": ["big"]}});
    let whole = install("whole", 1, whole);
    let half = json!({"models": {"advisory": ["some"]}, "profile": {"swarms": true}});
    fs::write(install("half", 2, half).0.join("missing"), "").unwrap();
    let gone = json!({"install": {"programless": false}, "profile": {"swarms": true}});
    install("no-such-program", 3, gone);
    let bare = json!({"install": null});
    install("sh", 4, bare);
    // One whose driver cannot be used is no coding agent of this machine.
    install("broken", 5, json!({"profile": {"name": "another"}}));
    let _daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let made = json!({"cli": "whole", "name": "work", "way": "key", "answers": {"WHOLE_KEY": "x"}});
    called(&mut client, "accounts.create", made).unwrap();
    let asked = json!({"workspace": home.workspace()});
    let said = called(&mut client, "flows.backends", asked).unwrap();
    let models = |name: &str, efforts: &[&str]| json!([{"name": name, "efforts": efforts}]);
    let account = |name: &str, models: Value| json!({"name": name, "models": models, "asked": ""});
    let every = ["high", "low"];
    let work = account("work", models("big", &every));
    let own = account("", models("big", &every));
    assert_eq!(
        said["clis"],
        json!({
            "whole": {"accounts": [own, work], "ready": true},
            "sh": {"accounts": [account("", json!([]))], "ready": true},
            "mine": {
                "accounts": [account("", models("as configured", &["as configured"]))],
                "ready": true,
            },
        })
    );
    assert_eq!(said["installable"], json!({"half": models("some", &every)}));
    let ids = ["whole", "half", "no-such-program", "sh", "mine", "lost"];
    let adding = ids.map(|id| {
        (
            id.to_owned(),
            json!(format!("install {id}, then reopen Humanize")),
        )
    });
    let mut adding = Map::from_iter(adding);
    // What a driver lacks that the daemon installs itself is said as the driver does.
    adding.insert("half".to_owned(), json!("it"));
    assert_eq!(said["adding"], Value::Object(adding));
    // One whose driver lacks something could work in swarms as well once it is added.
    assert_eq!(said["swarms"], json!(["whole", "half"]));
    // Whether one may be chosen by nobody is asked of the very workspace.
    let at = home.env.workspace.canonicalize().unwrap();
    let asked = whole.asked("install.check").pop();
    assert_eq!(asked, Some(json!({"workspace": at})));
    // And of the home where none is named.
    called(&mut client, "flows.backends", json!({})).unwrap();
    let at = home.env.tmp.path().canonicalize().unwrap();
    let asked = whole.asked("install.check").pop();
    assert_eq!(asked, Some(json!({"workspace": at})));
}

/// REQ-DAEMON-014: a flow is loaded by a worker of its own, whichever language it is written in,
/// and each role answered with the CLIs here that serve it.
#[test]
fn a_flow_is_loaded_by_the_worker_it_brings() {
    let home = Home::new();
    drivers::settings(&home.env, "");
    for (order, id) in [(1, "one"), (2, "other")] {
        Driver::install(&home.env, id, order, &[], json!({}));
    }
    let at = home.own.join("worked");
    let mut spec = json!(spec());
    spec["ref"] = json!("worked:main");
    spec["agents"][2]["harness"] = json!("other");
    works(&at, &spec);
    writes(&at.join("params.json"), "{\"rounds\": 3}");
    let _daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let there = |more: Value| {
        let mut said = json!({"workspace": home.workspace()});
        said.as_object_mut()
            .unwrap()
            .extend(more.as_object().unwrap().clone());
        said
    };
    let said = called(
        &mut client,
        "flows.get",
        there(json!({"name": "@local/worked"})),
    )
    .unwrap();
    assert_eq!(
        (&said["ref"], &said["resumes"]),
        (&json!("worked:main"), &json!(false))
    );
    let clis = said["agents"].as_array().unwrap().iter();
    let clis: Vec<&Value> = clis.map(|one| &one["clis"]).collect();
    let both = json!(["one", "other"]);
    assert_eq!(clis, [&both, &both, &json!(["other"]), &both]);
    let heard = fs::read_to_string(at.join("heard.jsonl")).unwrap();
    let heard: Value = serde_json::from_str(heard.lines().next().unwrap()).unwrap();
    assert_eq!(heard["params"], json!({"at": at, "entry": "main"}));

    let asked = |given: Value| there(json!({"flow": "@local/worked", "params": given}));
    let said = called(&mut client, "flows.params", asked(json!({"title": "x"})));
    assert_eq!(said, Ok(json!({"params": {"rounds": 3, "title": "x"}})));
    writes(
        &at.join("params.json"),
        "{\"refused\": [{\"path\": [\"rounds\"], \"message\": \"is to be less\"}]}",
    );
    let said = called(&mut client, "flows.params", asked(json!({})));
    assert_eq!(said, Err((400, "rounds: is to be less".into())));
    fs::remove_file(at.join("flow_worker.py")).unwrap();
    let (code, why) = called(&mut client, "flows.params", asked(json!({}))).unwrap_err();
    assert_eq!(code, 404);
    assert!(why.starts_with("@local/worked cannot be set up: "), "{why}");
}

/// The processes a worker of `doubles/flow` kept the pids of.
fn kept(at: &Path, name: &str) -> Vec<i32> {
    let said = fs::read_to_string(at.join(name)).unwrap_or_default();
    said.lines().map(|one| one.parse().unwrap()).collect()
}

/// Waits until this many were kept, and then until none of them runs any more.
fn all_go(at: &Path, name: &str, many: usize) {
    let until = std::time::Instant::now() + std::time::Duration::from_secs(40);
    // SAFETY: nothing is sent to it.
    let runs = |pid: &i32| unsafe { libc::kill(*pid, 0) == 0 };
    while kept(at, name).len() != many || kept(at, name).iter().any(runs) {
        let there = kept(at, name);
        assert!(std::time::Instant::now() < until, "{name}: {there:?}");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

/// A flow whose worker is that of `doubles/flow`, which finds these files beside it.
fn worked(home: &Home, marks: &[&str]) -> PathBuf {
    drivers::settings(&home.env, "");
    Driver::install(&home.env, "one", 1, &[], json!({}));
    let at = home.own.join("worked");
    let mut spec = json!(spec());
    spec["ref"] = json!("worked:main");
    spec["agents"] = json!([spec["agents"][0]]);
    (spec["envs"], spec["pools"]) = (json!([]), json!([]));
    works(&at, &spec);
    writes(&at.join("params.json"), "{\"rounds\": 3}");
    for mark in marks {
        writes(&at.join(mark), "");
    }
    at
}

/// REQ-DAEMON-014: as the daemon stops, the worker of a question is told to stop, and ended with
/// all it started where it is still there 20 s after.
#[test]
fn a_question_that_hangs_ends_with_the_daemon() {
    let home = Home::new();
    let at = worked(&home, &["starts", "hangs"]);
    let mut daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let asked = json!({"workspace": home.workspace(), "name": "@local/worked"});
    let asked = json!({"jsonrpc": "2.0", "id": 9, "method": "flows.get", "params": asked});
    client.send_raw(&asked.to_string());
    let until = std::time::Instant::now() + std::time::Duration::from_secs(40);
    while kept(&at, "workers").is_empty() {
        assert!(std::time::Instant::now() < until, "no worker was started");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
    let began = std::time::Instant::now();
    stops(&mut daemon);
    assert!(began.elapsed().as_secs() >= 19, "it was not given its time");
    assert_eq!(
        (kept(&at, "workers").len(), kept(&at, "children").len()),
        (1, 1)
    );
    all_go(&at, "workers", 1);
    all_go(&at, "children", 1);
}

/// Has a daemon stop, and waits until it did.
fn stops(daemon: &mut common::DaemonGuard) {
    // SAFETY: the daemon is this test's own, and was not waited for.
    unsafe { libc::kill(daemon.0.id() as i32, libc::SIGTERM) };
    assert!(daemon.0.wait().unwrap().success());
}

/// REQ-DAEMON-014: a question is answered once its worker said, though that is slow to go, and
/// the daemon stops at once where no worker is left. What one that went by itself left running is
/// let be.
#[test]
fn a_question_is_answered_before_its_worker_goes() {
    let home = Home::new();
    let at = worked(&home, &["starts"]);
    let asked = json!({"workspace": home.workspace(), "name": "@local/worked"});
    let gets = || {
        let daemon = drivers::daemon(&home.env);
        let mut client = RpcClient::connect(&home.env.sock());
        client.hello();
        called(&mut client, "flows.get", asked.clone()).unwrap();
        daemon
    };
    let mut daemon = gets();
    all_go(&at, "workers", 1);
    let began = std::time::Instant::now();
    stops(&mut daemon);
    assert!(began.elapsed().as_secs() < 15);
    writes(&at.join("lingers"), "");
    // The client waits for five seconds.
    let mut daemon = gets();
    stops(&mut daemon);
    all_go(&at, "workers", 2);
    let [left, ended] = kept(&at, "children")[..] else {
        panic!("each worker started one");
    };
    // SAFETY: the first is this test's own to end.
    assert_eq!(unsafe { libc::kill(left, libc::SIGKILL) }, 0);
    // One that was ended is there until whoever takes in orphans has waited for it.
    let until = std::time::Instant::now() + std::time::Duration::from_secs(10);
    // SAFETY: nothing is sent to it.
    while unsafe { libc::kill(ended, 0) } == 0 {
        assert!(std::time::Instant::now() < until, "it was left running");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

/// A daemon that goes on by itself, ended where a test is over before it.
struct Detached<'a>(&'a IsolatedEnv);

impl Detached<'_> {
    fn pid(&self) -> Option<i32> {
        let record = fs::read_to_string(self.0.daemon_json()).ok()?;
        let record: Value = serde_json::from_str(&record).ok()?;
        record["pid"].as_i64()?.try_into().ok()
    }
}

impl Drop for Detached<'_> {
    fn drop(&mut self) {
        // One that still starts is there in a moment.
        let mut waits = if std::thread::panicking() { 100 } else { 0 };
        while self.pid().is_none() && waits > 0 {
            std::thread::sleep(std::time::Duration::from_millis(20));
            waits -= 1;
        }
        if let Some(pid) = self.pid().filter(|pid| *pid > 1) {
            // SAFETY: a daemon that is gone took its record away, and this test started it.
            unsafe { libc::kill(pid, libc::SIGTERM) };
        }
    }
}

/// REQ-DAEMON-027: a worker slow to go keeps the daemon there, which serves whoever comes
/// meanwhile, and goes once the worker did.
#[test]
fn a_worker_slow_to_go_keeps_the_daemon_serving() {
    let home = Home::new();
    let at = worked(&home, &["lingers"]);
    drivers::settings(&home.env, "prices = \"\"\nreleases = \"\"\n");
    let mut command = home.env.cmd();
    command
        .arg("daemon")
        .env("HMZ_PYTHON", "/nonexistent/python3");
    let detached = Detached(&home.env);
    assert!(command.status().unwrap().success());
    // One that goes on by itself is there a while after what started it is gone.
    let until = std::time::Instant::now() + std::time::Duration::from_secs(20);
    while detached.pid().is_none() {
        assert!(std::time::Instant::now() < until, "no daemon came");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
    let client = || {
        let mut client = RpcClient::connect(&home.env.sock());
        client.hello();
        client
    };
    let first = detached.pid();
    let asked = json!({"workspace": home.workspace(), "name": "@local/worked"});
    called(&mut client(), "flows.get", asked).unwrap();
    // The client left, longer ago than a daemon stays for nobody.
    std::thread::sleep(std::time::Duration::from_secs(5));
    called(&mut client(), "hosts.list", json!({})).unwrap();
    assert_eq!(detached.pid(), first);
    all_go(&at, "workers", 1);
    let until = std::time::Instant::now() + std::time::Duration::from_secs(10);
    while home.env.daemon_json().exists() {
        assert!(std::time::Instant::now() < until, "the daemon stayed");
        std::thread::sleep(std::time::Duration::from_millis(20));
    }
}

/// REQ-DAEMON-014: the code of a flow is run once for a call, whatever is asked of it.
#[test]
fn a_call_starts_one_worker() {
    let home = Home::new();
    let at = worked(&home, &[]);
    let _daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let there = json!({"workspace": home.workspace(), "flow": "@local/worked",
        "agents": {"coder": "one/m"}, "budget": {"duration": 60}, "params": {}});
    let params = json!({"workspace": home.workspace(), "flow": "@local/worked", "params": {}});
    called(&mut client, "flows.params", params).unwrap();
    assert_eq!(kept(&at, "workers").len(), 1);
    called(&mut client, "flows.check", there.clone()).unwrap();
    assert_eq!(kept(&at, "workers").len(), 2);
    let refused = "{\"refused\": [{\"path\": [\"rounds\"], \"message\": \"is to be less\"}]}";
    writes(&at.join("params.json"), refused);
    // What the params are refused for is said after what is wrong with the agents.
    let mut wrong = there.clone();
    wrong["agents"] = json!({"nobody": "one/m"});
    let (code, why) = called(&mut client, "flows.check", wrong).unwrap_err();
    assert!(code == 400 && why.contains("nobody"), "{why}");
    let refused = called(&mut client, "flows.check", there).unwrap_err();
    assert_eq!(refused, (400, "The params are refused.".to_owned()));
    assert_eq!(kept(&at, "workers").len(), 4);
}

/// REQ-DAEMON-011, REQ-DAEMON-013: a CLI somebody added is given to a role under its own name, and is what the
/// protocol it speaks is to a role that asks for that.
#[test]
fn a_check_takes_a_cli_somebody_added() {
    let home = Home::new();
    let at = worked(&home, &[]);
    drivers::settings(&home.env, "[clis]\nmine = [\"mine\", \"--acp\"]\n");
    let acp = Driver::install(&home.env, "acp", 2, &[], json!({}));
    let spec = fs::read_to_string(at.join("spec.json")).unwrap();
    let mut spec: Value = serde_json::from_str(&spec).unwrap();
    let mut typed = spec["agents"][0].clone();
    typed["name"] = json!("typed");
    typed["harness"] = json!("acp");
    spec["agents"].as_array_mut().unwrap().push(typed);
    writes(&at.join("spec.json"), &spec.to_string());
    let _daemon = drivers::daemon(&home.env);
    let mut client = RpcClient::connect(&home.env.sock());
    client.hello();
    let mut checks = |typed: &str| {
        let agents = json!({"coder": "mine/m", "typed": typed});
        let asked = json!({"workspace": home.workspace(), "flow": "@local/worked",
            "agents": agents, "budget": {"duration": 60}, "params": {}});
        called(&mut client, "flows.check", asked)
    };
    checks("mine/m").unwrap();
    let asked = acp.asked("agent.check");
    // What is refused of one is said of its role.
    let names = asked.iter().map(|one| one["agent"]["name"].as_str());
    assert_eq!(
        names.collect::<BTreeSet<_>>(),
        [Some("coder"), Some("typed")].into()
    );
    for one in asked {
        let agent = &one["agent"];
        let command = json!(["mine", "--acp"]);
        assert_eq!(
            (&agent["harness"], &agent["command"]),
            (&json!("mine"), &command)
        );
    }
    let (code, why) = checks("one/m").unwrap_err();
    assert!(
        code == 400 && why.contains("'typed' requires acp, but got one"),
        "{why}"
    );
    let (code, why) = checks("nope/m").unwrap_err();
    assert!(code == 400 && why.contains("unknown CLI 'nope'"), "{why}");
    let (code, why) = checks("mine@work/m").unwrap_err();
    assert!(
        code == 400 && why.contains("'typed' names no mine account called 'work'"),
        "{why}"
    );
}

/// Runs git in a repository of the test's own.
fn git(at: &Path, said: &[&str]) {
    let mut command = Command::new("git");
    command.arg("-C").arg(at).args(said);
    for (name, value) in [
        ("GIT_CONFIG_GLOBAL", "/dev/null"),
        ("GIT_CONFIG_SYSTEM", "/dev/null"),
        ("GIT_AUTHOR_NAME", "x"),
        ("GIT_AUTHOR_EMAIL", "x@example"),
        ("GIT_COMMITTER_NAME", "x"),
        ("GIT_COMMITTER_EMAIL", "x@example"),
    ] {
        command.env(name, value);
    }
    let done = command.output().unwrap();
    assert!(
        done.status.success(),
        "{}",
        String::from_utf8_lossy(&done.stderr)
    );
}

impl Served {
    async fn finds(&self, named: &str, from: Option<&Path>) -> Result<Found, (String, String)> {
        let by = match from {
            None => NamedBy::User,
            Some(_) => NamedBy::Flow(from),
        };
        let found = &self.serving.flows;
        let found = found.find(&self.home.env.workspace, named, by).await;
        found.map_err(|why| (why.kind, why.message))
    }
}

/// REQ-DAEMON-014: a ref comes to one flow, read from where it is asked.
#[tokio::test]
async fn a_ref_comes_to_a_flow() {
    let served = Served::new();
    let (data, own) = (&served.home.data, &served.home.own);
    flow(
        &data.join("flowverses/theirs/installed/helper"),
        "helper",
        &[("main", "")],
    );
    flow(
        &data.join("flowverses/theirs/installed/goal"),
        "goal",
        &[("main", "")],
    );
    let theirs = data.join("flowverses/theirs/installed");
    let review = theirs.join("review");
    let user = data.join("flows/deep/er/goal");
    // Of nobody's place, and further down in one than its flows are.
    let nowhere = served.home.env.tmp.path().join("nowhere");
    let deeper = theirs.join("alice/kernel");
    for (at, id) in [
        (nowhere.join("asks"), "asks"),
        (nowhere.join("goal"), "goal"),
        (deeper.clone(), "kernel"),
    ] {
        flow(&at, id, &[("main", "")]);
    }
    let asks = nowhere.join("asks");
    let beside = nowhere.join("goal").canonicalize().unwrap();
    let whole = own.join("goal").canonicalize().unwrap();
    let whole = whole.to_str().unwrap();
    for (named, from, at, called) in [
        (whole, None, own.join("goal"), whole),
        (
            "goal",
            Some(&asks),
            beside.clone(),
            beside.to_str().unwrap(),
        ),
        (
            "helper",
            Some(&asks),
            theirs.join("helper"),
            "@theirs/helper",
        ),
        ("goal", Some(&deeper), theirs.join("goal"), "@theirs/goal"),
        // One installed comes to a workspace's by its whole name alone.
        (
            "@local/many:do",
            Some(&review),
            own.join("many"),
            "@local/many:do",
        ),
        // A person's bare name is their own flow, or one installed out of any flowverse.
        ("goal", None, user.clone(), "@user/goal"),
        ("helper", None, theirs.join("helper"), "@theirs/helper"),
        ("@local/goal:main", None, own.join("goal"), "@local/goal"),
        ("@local/many:do", None, own.join("many"), "@local/many:do"),
        // A flow's is of the place it is in, ahead of any other.
        ("goal", Some(&review), theirs.join("goal"), "@theirs/goal"),
        (
            "goal",
            Some(&own.join("many")),
            own.join("goal"),
            "@local/goal",
        ),
        (
            "review",
            Some(&own.join("many")),
            review.clone(),
            "@theirs/review",
        ),
        (
            ":plan",
            Some(&own.join("many")),
            own.join("many"),
            own.join("many:plan").to_str().unwrap(),
        ),
        (
            "./.hmz/flows/goal",
            None,
            own.join("goal"),
            own.join("goal").to_str().unwrap(),
        ),
    ] {
        let found = served
            .finds(named, from.map(PathBuf::as_path))
            .await
            .unwrap();
        assert_eq!(
            found.at,
            at.canonicalize().unwrap(),
            "{named} from {from:?}"
        );
        assert_eq!(found.named, called);
    }
    let own = own.to_str().unwrap();
    writes(
        &served.home.own.join("off/hmz.toml"),
        "format = \"0\"\ntype = \"flowverse\"\nname = \"x\"\nflows = \".\"\n",
    );
    for (named, kind, message) in [
        ("", "FlowRefError", "'' is not a flow ref".to_owned()),
        (
            ":plan",
            "FlowRefError",
            "':plan' is relative to the flow asking, and no flow is asking".to_owned(),
        ),
        (
            "local/goal",
            "FlowNotFound",
            "local/goal: a flow of local is called @local/goal now".to_owned(),
        ),
        (
            "@local/many",
            "FlowNotFound",
            "@local/many: many has 2 entry points, do, plan; name one as many:<key>".to_owned(),
        ),
        (
            "@local/many:x",
            "FlowNotFound",
            "@local/many:x: many has no entry point 'x'; it has do, plan".to_owned(),
        ),
        (
            "many",
            "FlowNotFound",
            "many: no flow is called 'many' -- The separate workspace flow is @local/many."
                .to_owned(),
        ),
        (
            "./x",
            "FlowNotFound",
            "./x: there is no flow at ./x".to_owned(),
        ),
        (
            "@nowhere/x",
            "FlowNotFound",
            "@nowhere/x: no flow is called '@nowhere/x'".to_owned(),
        ),
        (
            "./.hmz",
            "FlowDefinitionError",
            format!("{} has no hmz.toml", own.strip_suffix("/flows").unwrap()),
        ),
        (
            "./.hmz/flows/off",
            "FlowDefinitionError",
            format!("{own}/off: its hmz.toml is a flowverse, not a flow"),
        ),
    ] {
        assert_eq!(
            served.finds(named, None).await.unwrap_err(),
            (kind.to_owned(), message)
        );
    }
    assert_eq!(
        served.finds("many", Some(&review)).await.unwrap_err(),
        (
            "FlowNotFound".to_owned(),
            "many: no flow is called 'many' -- The separate workspace flow is @local/many."
                .to_owned()
        )
    );
    // One in an archive is named by where that is, and what is no archive holds none.
    let packed = served.home.env.workspace.join("packed.tar.gz");
    let into = flate2::write::GzEncoder::new(
        fs::File::create(&packed).unwrap(),
        flate2::Compression::fast(),
    );
    let mut into = tar::Builder::new(into);
    into.append_dir_all("top", served.home.own.join("many"))
        .unwrap();
    into.into_inner().unwrap().finish().unwrap();
    let found = served.finds("./packed.tar.gz:do", None).await.unwrap();
    let text = |at: &Path| fs::read_to_string(at.join("hmz.toml")).unwrap();
    assert_eq!(
        (found.entry.as_str(), text(&found.at)),
        ("do", text(&served.home.own.join("many")))
    );
    writes(&served.home.env.workspace.join("junk.tar.gz"), "no archive");
    assert_eq!(
        served.finds("./junk.tar.gz", None).await.unwrap_err(),
        (
            "FlowNotFound".to_owned(),
            "./junk.tar.gz: there is no flow at ./junk.tar.gz".to_owned()
        )
    );
    let offered = served
        .serving
        .flows
        .offered(&served.home.env.workspace)
        .await;
    assert!(offered.contains(&("@local/many:do".into(), "does".into())));
}

/// REQ-DAEMON-014: a flow of a repository is fetched at the commit its rev stands at, once.
#[tokio::test]
async fn a_flow_of_a_repository_is_pinned() {
    let served = Served::new();
    let repository = served.home.env.tmp.path().join("repository");
    flow(&repository.join("sub"), "far", &[("main", "one")]);
    git(&repository, &["init", "-q", "-b", "main"]);
    git(&repository, &["add", "."]);
    git(&repository, &["commit", "-qm", "one"]);
    git(&repository, &["tag", "-am", "it", "v1"]);
    let url = format!("git+file://{}", repository.display());
    let first = served.finds(&format!("{url}#sub"), None).await.unwrap();
    assert_eq!(
        (first.entry.as_str(), first.named.clone()),
        ("main", format!("{url}#sub"))
    );
    assert!(
        first.at.starts_with(
            served
                .home
                .env
                .runtime()
                .canonicalize()
                .unwrap()
                .join("hmz/pinned")
        )
    );
    flow(
        &repository.join("sub"),
        "far",
        &[("main", "two"), ("more", "")],
    );
    git(&repository, &["commit", "-qam", "two"]);
    // A branch is where it stands now, a tag where it stood.
    let now = served
        .finds(&format!("{url}#sub:more"), None)
        .await
        .unwrap();
    assert_ne!(now.at, first.at);
    let tagged = served
        .finds(&format!("{url}@v1#sub:main"), None)
        .await
        .unwrap();
    assert_eq!(tagged.at, first.at);
    // A commit named whole asks nothing of its repository.
    let sha = first
        .at
        .parent()
        .unwrap()
        .file_name()
        .unwrap()
        .to_str()
        .unwrap()
        .to_owned();
    // What installs a flow of it finds the same checkout.
    let machine = served.home.env.runtime().canonicalize().unwrap();
    let theirs = format!("file://{}", repository.display());
    let kept = hmz_daemon::catalog::git::kept(&machine.join("hmz/pinned"), &theirs, &sha);
    assert_eq!(kept.as_deref(), first.at.parent());
    fs::remove_dir_all(&repository).unwrap();
    let pinned = format!("{url}@{sha}#sub");
    let again = served.finds(&pinned, None).await.unwrap();
    assert_eq!(again.at, first.at);
    let (kind, message) = served.finds(&format!("{url}#sub"), None).await.unwrap_err();
    let start = format!("file://{} could not be reached: ", repository.display());
    assert!(
        kind == "FlowNotFound" && message.starts_with(&start),
        "{message}"
    );
    let (_, message) = served
        .finds(&format!("{url}@{sha}#nowhere"), None)
        .await
        .unwrap_err();
    let end = "has no flow in nowhere, which holds no hmz.toml";
    assert!(message.ends_with(end), "{message}");
    let whole = served.finds(&format!("{url}@{sha}"), None).await;
    let (kind, message) = whole.unwrap_err();
    let end = "has no flow in its root, which holds no hmz.toml";
    assert!(
        kind == "FlowNotFound" && message.ends_with(end),
        "{message}"
    );
}

/// REQ-DAEMON-014: two asking for a flow of one repository at once make one clone between them.
#[tokio::test]
async fn one_clone_is_made_for_two_at_once() {
    // Run again by itself with a `git` before the real one that says what it was asked.
    const NAME: &str = "one_clone_is_made_for_two_at_once";
    let Some(log) = std::env::var_os("GIT_ASKED") else {
        let root = tempfile::tempdir().unwrap();
        let path = std::env::var("PATH").unwrap();
        let git = root.path().join("git");
        let asked = root.path().join("asked");
        // It is told nothing but where git and what git needs is.
        let said = format!(
            "echo \" $* \" >> '{}'\nPATH=\"${{PATH#*:}}\" exec git \"$@\"\n",
            asked.display()
        );
        script(&git, &said);
        let done = Command::new(std::env::current_exe().unwrap())
            .args(["--exact", NAME])
            .env("PATH", format!("{}:{path}", root.path().display()))
            .env("GIT_ASKED", asked)
            .output()
            .unwrap();
        let said = String::from_utf8_lossy(&done.stdout);
        assert!(done.status.success() && said.contains("1 passed"), "{said}");
        return;
    };
    let served = Served::new();
    let repository = served.home.env.tmp.path().join("repository");
    flow(&repository, "far", &[("main", "")]);
    git(&repository, &["init", "-q", "-b", "main"]);
    git(&repository, &["add", "."]);
    git(&repository, &["commit", "-qm", "one"]);
    let named = format!("git+file://{}", repository.display());
    let (one, other) = tokio::join!(served.finds(&named, None), served.finds(&named, None));
    assert_eq!(one.unwrap().at, other.unwrap().at);
    let asked = fs::read_to_string(log).unwrap();
    let clones = asked.lines().filter(|one| one.contains(" clone ")).count();
    assert_eq!(clones, 1, "{asked}");
}

/// REQ-DAEMON-047: a flow of a repository nothing protects on its way here is refused by the
/// scheme that names it, and nothing is asked of its host.
#[tokio::test]
async fn req_daemon_047_a_flow_over_a_connection_nothing_protects_is_refused() {
    let served = Served::new();
    let host = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
    host.set_nonblocking(true).unwrap();
    let at = host.local_addr().unwrap();
    for (scheme, as_read) in [("http", "http"), ("git", "git"), ("HTTP", "http")] {
        let named = format!("git+{scheme}://me:key@{at}/r@v1#sub");
        let refused = format!(
            "'git+{scheme}://***@{at}/r@v1#sub': git+{as_read} is refused, as nothing protects \
             it on the way: git+https, git+ssh or git+file"
        );
        let found = served.finds(&named, None).await.unwrap_err();
        assert_eq!(found, ("FlowRefError".to_owned(), refused.clone()));
        let workspace = &served.home.env.workspace;
        let said = json!({ "flow": named });
        let checked = served
            .serving
            .checked(workspace, said.as_object().unwrap(), &*served.admits)
            .await;
        assert_eq!(why(checked), (400, refused));
    }
    let nobody = host.accept().unwrap_err().kind();
    assert_eq!(nobody, std::io::ErrorKind::WouldBlock);
}

/// REQ-DAEMON-047: a flow of a repository over ssh is fetched with what the user's own git would
/// reach it by: the agent that holds the key, the proxies, and the certificates that are trusted.
#[tokio::test]
async fn req_daemon_047_a_named_flow_is_fetched_as_the_user_reaches_it() {
    // Run again by itself, as what this process is told is what is asked about.
    const NAME: &str = "req_daemon_047_a_named_flow_is_fetched_as_the_user_reaches_it";
    const TOLD: [&str; 7] = [
        "SSH_AUTH_SOCK",
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    ];
    let Some(told) = std::env::var_os("SSH_TOLD") else {
        let root = tempfile::tempdir().unwrap();
        let (ssh, told) = (root.path().join("ssh"), root.path().join("told"));
        // The host is this one: what git would have run there is run here.
        let said = format!(
            "env > '{}'\nfor asked; do :; done\nexec sh -c \"$asked\"\n",
            told.display()
        );
        script(&ssh, &said);
        let mut again = Command::new(std::env::current_exe().unwrap());
        again.args(["--exact", NAME]).env("SSH_TOLD", &told);
        again.env("GIT_SSH_COMMAND", &ssh);
        again.env("OF_THE_USERS_OWN", "x");
        for name in TOLD {
            again.env(name, format!("/of/{name}"));
        }
        let done = again.output().unwrap();
        let said = String::from_utf8_lossy(&done.stdout);
        assert!(done.status.success() && said.contains("1 passed"), "{said}");
        return;
    };
    let served = Served::new();
    let repository = served.home.env.tmp.path().join("repository");
    flow(&repository, "far", &[("main", "")]);
    git(&repository, &["init", "-q", "-b", "main"]);
    git(&repository, &["add", "."]);
    git(&repository, &["commit", "-qm", "one"]);
    let named = format!("git+ssh://git@host.example{}", repository.display());
    let found = served.finds(&named, None).await.unwrap();
    assert_eq!(found.entry, "main");
    let told = fs::read_to_string(told).unwrap();
    let told: Vec<&str> = told.lines().collect();
    let missing: Vec<&str> = TOLD
        .into_iter()
        .filter(|name| !told.contains(&format!("{name}=/of/{name}").as_str()))
        .collect();
    assert!(missing.is_empty(), "{missing:?}");
    assert!(!told.iter().any(|one| one.starts_with("OF_THE_USERS_OWN")));
}

/// REQ-DAEMON-014: why a repository over ssh is not fetched is said without what signs in to it,
/// though ssh names where it was going by no URL.
#[tokio::test]
async fn req_daemon_014_what_ssh_says_is_shown_without_what_signs_in() {
    // Run again by itself, as which ssh there is is told by the environment.
    const NAME: &str = "req_daemon_014_what_ssh_says_is_shown_without_what_signs_in";
    if std::env::var_os("SSH_REFUSES").is_none() {
        let root = tempfile::tempdir().unwrap();
        let ssh = root.path().join("ssh");
        let says = "for one; do case $one in *@*) echo \"$one: Permission denied.\" >&2;; esac; \
                    done\nexit 255\n";
        script(&ssh, says);
        let mut again = Command::new(std::env::current_exe().unwrap());
        again.args(["--exact", NAME]).env("SSH_REFUSES", "x");
        again.env("GIT_SSH_COMMAND", &ssh);
        let done = again.output().unwrap();
        let said = String::from_utf8_lossy(&done.stdout);
        assert!(done.status.success() && said.contains("1 passed"), "{said}");
        return;
    }
    let served = Served::new();
    let commit = format!("@{}", "a".repeat(40));
    for (signed, rev, is) in [
        ("me:TOKEN", "", "reached"),
        ("me:TOKEN", &commit, "fetched"),
        ("me:p%40TOKEN", "", "reached"),
        ("me%40o.test:TOKEN", "", "reached"),
        ("me%40o.test:TOKEN", &commit, "fetched"),
        (":TOKEN", "", "reached"),
        ("me:TOKEN%20TOKEN", "", "reached"),
        ("me%40o.test:TOKEN%20TOKEN", "", "reached"),
    ] {
        let named = format!("git+ssh://{signed}@h.test/r{rev}");
        let (kind, message) = served.finds(&named, None).await.unwrap_err();
        let start = format!("ssh://***@h.test/r{rev} could not be {is}: ***@h.test: Permission");
        assert!(
            kind == "FlowNotFound" && message.starts_with(&start) && !message.contains("TOKEN"),
            "{message}"
        );
    }
    // A `/` in it ends the host there.
    let named = "git+ssh://me%40o.test:TOKEN%2Fx@h.test/r";
    let (_, message) = served.finds(named, None).await.unwrap_err();
    assert!(
        message.contains("***: Permission") && !message.contains("TOKEN"),
        "{message}"
    );
}

/// REQ-DAEMON-014: a ref that is none is refused without what signs its URL in.
#[tokio::test]
async fn req_daemon_014_a_ref_written_wrong_is_shown_without_what_signs_in() {
    let served = Served::new();
    for said in [
        "git+ftp://me:TOKEN@h.test/r",
        "git+https://me:TOKEN@h.test/",
        "git+https://me:TOKEN@h.test/r#..",
        "git+https://me:TOKEN#x@h.test/r",
        "git+ftp://me:TOKEN#x@h.test/r",
        "git+https://me:TOKEN/x@h.test/r",
        "git+https://me:x/TOKEN@h.test/r",
    ] {
        let (_, message) = served.finds(said, None).await.unwrap_err();
        assert!(
            message.contains("***@h.test") && !message.contains("TOKEN"),
            "{message}"
        );
    }
}

/// REQ-DAEMON-014: a commit says what a flow of it is, so a link out of its checkout is no flow.
#[tokio::test]
async fn a_link_out_of_a_checkout_is_no_flow_of_it() {
    use std::os::unix::fs::symlink;
    let served = Served::new();
    let root = served.home.env.tmp.path();
    let (repository, outside) = (root.join("repository"), root.join("outside"));
    flow(&outside, "out", &[("main", "")]);
    flow(&repository.join("real"), "far", &[("main", "")]);
    symlink("real", repository.join("within")).unwrap();
    symlink(&outside, repository.join("out")).unwrap();
    fs::create_dir(repository.join("half")).unwrap();
    symlink(outside.join("hmz.toml"), repository.join("half/hmz.toml")).unwrap();
    git(&repository, &["init", "-q", "-b", "main"]);
    git(&repository, &["add", "."]);
    git(&repository, &["commit", "-qm", "one"]);
    let url = format!("git+file://{}", repository.display());
    let found = served.finds(&format!("{url}#within"), None).await.unwrap();
    assert!(found.at.ends_with("within"));
    for place in ["out", "half"] {
        let refused = served.finds(&format!("{url}#{place}"), None).await;
        let (kind, message) = refused.unwrap_err();
        let end = format!("has no flow in {place}, which holds no hmz.toml");
        assert!(
            kind == "FlowNotFound" && message.ends_with(&end),
            "{message}"
        );
    }
}

/// REQ-DAEMON-014: a rev is the branch or tag of that very name, not one whose name ends in it,
/// and a tag that is an object of its own is fetched but once.
#[tokio::test]
async fn a_rev_is_named_whole() {
    let served = Served::new();
    let repository = served.home.env.tmp.path().join("repository");
    flow(&repository, "far", &[("main", "")]);
    git(&repository, &["init", "-q", "-b", "main"]);
    git(&repository, &["add", "."]);
    git(&repository, &["commit", "-qm", "one"]);
    git(&repository, &["tag", "-am", "it", "v1"]);
    git(&repository, &["checkout", "-qb", "a/main"]);
    flow(&repository, "other", &[("main", "")]);
    git(&repository, &["commit", "-qam", "two"]);
    git(&repository, &["tag", "-am", "it", "a/v1"]);
    let url = format!("git+file://{}", repository.display());
    let at = async |rev: &str| served.finds(&format!("{url}@{rev}"), None).await;
    let is_far = |found: &Found| {
        let said = fs::read_to_string(found.at.join("hmz.toml")).unwrap();
        said.contains("id = \"far\"")
    };
    for (rev, far) in [
        ("main", true),
        ("a/main", false),
        ("refs/heads/main", true),
        ("heads/main", true),
        ("v1", true),
        ("a/v1", false),
    ] {
        assert_eq!(is_far(&at(rev).await.unwrap()), far, "{rev}");
    }
    // Another clone would be made beside the one there is.
    let tagged = at("v1").await.unwrap().at;
    let changed = || {
        let kept = fs::metadata(tagged.parent().unwrap()).unwrap();
        kept.modified().unwrap()
    };
    let before = changed();
    assert_eq!(at("v1").await.unwrap().at, tagged);
    assert_eq!(changed(), before);
}

/// A repository on the branch `trunk`, and what makes a ref of it at a commit no other is at.
fn referred(at: &Path) -> impl Fn(&str) -> String {
    flow(at, "far", &[("main", "")]);
    git(at, &["init", "-q", "-b", "trunk"]);
    git(at, &["add", "."]);
    git(at, &["commit", "-qm", "first"]);
    move |name| {
        git(at, &["checkout", "-q", "--detach", "trunk"]);
        git(at, &["commit", "-q", "--allow-empty", "-m", name]);
        let made = fs::read_to_string(at.join(".git/HEAD")).unwrap();
        let made = made.trim().to_owned();
        git(at, &["update-ref", name, &made]);
        git(at, &["checkout", "-q", "trunk"]);
        made
    }
}

/// REQ-DAEMON-014: a rev is a branch of the repository's before a tag, and a tag before any other
/// ref of that name; what a repository that is a clone keeps of its remote comes last. A commit may
/// be written short, unless a branch has that name.
#[tokio::test]
async fn a_rev_is_a_branch_before_any_other_ref() {
    let served = Served::new();
    let repository = served.home.env.tmp.path().join("repository");
    let refers = referred(&repository);
    let mut meant = Vec::new();
    for (rev, all) in [
        ("both", &["refs/heads/both", "refs/tags/both"][..]),
        ("tags/x", &["refs/heads/tags/x", "refs/tags/x"]),
        ("stash", &["refs/heads/stash", "refs/stash"]),
        ("tags/y", &["refs/tags/y"]),
        ("refs/tags/x", &["refs/tags/x"]),
        ("notes/z", &["refs/notes/z", "refs/remotes/notes/z"]),
        ("origin/main", &["refs/remotes/origin/main"]),
        ("up/main", &["refs/tags/up/main", "refs/remotes/up/main"]),
    ] {
        let made: Vec<String> = all.iter().map(|name| refers(name)).collect();
        // A clone has what the branches and the tags lead to, and nothing else.
        let kept = format!("kept-{}", meant.len());
        git(&repository, &["branch", &kept, &made[0]]);
        meant.push((rev.to_owned(), made[0].clone()));
    }
    // One that `origin/main` is in a clone of it.
    let main = refers("refs/heads/main");
    meant.push((main[..12].to_owned(), main.clone()));
    let short = meant[0].1[..12].to_owned();
    meant.push((short.clone(), refers(&format!("refs/heads/{short}"))));

    let url = format!("git+file://{}", repository.display());
    for (rev, commit) in meant {
        let found = served.finds(&format!("{url}@{rev}"), None).await.unwrap();
        assert!(found.at.ends_with(&commit), "{rev}: {:?}", found.at);
    }
}

/// REQ-DAEMON-014: a rev that is no ref or commit of the repository is none, whatever a clone of it
/// would make of the name, and nothing is cloned to find out.
#[tokio::test]
async fn a_rev_the_repository_has_not_is_refused() {
    let served = Served::new();
    let repository = served.home.env.tmp.path().join("repository");
    let refers = referred(&repository);
    let main = refers("refs/heads/main");
    git(&repository, &["tag", "v1", "trunk"]);
    git(&repository, &["tag", "-a", "-m", "x", "v2", "trunk"]);
    let described = format!("v1-1-g{}", &main[..12]);
    let url = format!("git+file://{}", repository.display());
    let shown = format!("file://{}", repository.display());
    for rev in [
        "origin/main",
        "origin",
        "remotes/origin/main",
        "refs/remotes/origin/main",
        "trunk~0",
        "v1^0",
        "v2^{}",
        "refs/tags/v2^{}",
        "@",
        &described,
    ] {
        let found = served.finds(&format!("{url}@{rev}"), None).await;
        let why = format!("{shown}@{rev} could not be fetched: there is no such ref");
        assert_eq!(
            found.map(|found| found.at),
            Err(("FlowNotFound".to_owned(), why))
        );
    }
    let pinned = served.home.env.runtime().join("hmz/pinned");
    let kept = walkdir::WalkDir::new(pinned).into_iter().flatten();
    let kept: Vec<_> = kept.filter(|one| one.file_name() == ".git").collect();
    assert!(kept.is_empty(), "{kept:?}");
}

/// REQ-DAEMON-014: what is in the way of a checkout is neither run nor removed, and the clone made
/// for it is gone.
#[tokio::test]
async fn what_is_in_the_way_of_a_checkout_is_not_taken_for_one() {
    let served = Served::new();
    let repository = served.home.env.tmp.path().join("repository");
    flow(&repository, "far", &[("main", "")]);
    git(&repository, &["init", "-q", "-b", "main"]);
    git(&repository, &["add", "."]);
    git(&repository, &["commit", "-qm", "one"]);
    let named = format!("git+file://{}", repository.display());
    let at = served.finds(&named, None).await.unwrap().at;
    fs::remove_dir_all(at.join(".git")).unwrap();
    let (kind, message) = served.finds(&named, None).await.unwrap_err();
    assert!(
        kind == "FlowNotFound" && message.contains(" could not be fetched: [Errno "),
        "{message}"
    );
    let to: PathBuf = at.components().collect();
    assert!(
        message.ends_with(&format!(" -> '{}'", to.display())),
        "{message}"
    );
    let kept = fs::read_dir(at.parent().unwrap()).unwrap().flatten();
    let kept: Vec<PathBuf> = kept.map(|one| one.path()).collect();
    assert_eq!(kept, std::slice::from_ref(&at));
    assert!(at.join("hmz.toml").exists());
}

/// REQ-DAEMON-014: a checkout there is nowhere to keep says what the system said of it.
#[tokio::test]
async fn a_checkout_there_is_nowhere_to_keep_says_why() {
    let served = Served::new();
    let machine = served.home.env.runtime().join("hmz");
    fs::remove_dir_all(&machine).ok();
    std::os::unix::fs::symlink("/nowhere/at/all", &machine).unwrap();
    let (_, message) = served
        .finds("git+file:///nowhere/x", None)
        .await
        .unwrap_err();
    assert_eq!(
        message,
        format!(
            "file:///nowhere/x could not be fetched: {} is not a directory only this user can \
             write; remove it",
            machine.display()
        )
    );
}

/// REQ-DAEMON-014: a checkout is taken from no directory another user could have written.
#[tokio::test]
async fn a_checkout_somebody_could_have_planted_is_refused() {
    let served = Served::new();
    let machine = served.home.env.runtime().join("hmz");
    fs::create_dir_all(&machine).unwrap();
    fs::set_permissions(&machine, fs::Permissions::from_mode(0o777)).unwrap();
    let named = format!("git+https://me:key@x.example/y@{}", "a".repeat(40));
    let (kind, message) = served.finds(&named, None).await.unwrap_err();
    assert_eq!(kind, "FlowNotFound");
    assert!(
        message.ends_with("is not a directory only this user can write; remove it")
            && message.starts_with("https://***@x.example/y@aaaa"),
        "{message}"
    );
    let named = "git+file://me:key@localhost/nowhere".to_owned();
    fs::set_permissions(&machine, fs::Permissions::from_mode(0o700)).unwrap();
    let (_, message) = served.finds(&named, None).await.unwrap_err();
    assert!(!message.contains("key"), "{message}");
}

/// REQ-DAEMON-014: a rev is never an option of git's.
#[tokio::test]
async fn a_rev_is_no_option() {
    let served = Served::new();
    let mark = served.home.env.tmp.path().join("mark");
    let named = format!("git+file:///nowhere@--upload-pack=touch {}", mark.display());
    let (kind, message) = served.finds(&named, None).await.unwrap_err();
    assert_eq!(kind, "FlowNotFound", "{message}");
    assert!(
        message.ends_with("could not be fetched: there is no such ref"),
        "{message}"
    );
    assert!(!mark.exists());
}
