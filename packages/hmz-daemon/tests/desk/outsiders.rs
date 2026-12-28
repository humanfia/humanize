//! `hosts.env.*`: a run's environments, for whoever is not attached to it.

use std::sync::Arc;
use std::time::Duration;

use serde_json::{Value, json};

use crate::machine::Machine;
use crate::running::{Doing, going, hosting};
use crate::{MIB, TOOLS, UNCLOSED, bare, put};

fn code(said: &Value) -> (i64, &str) {
    (
        said["code"].as_i64().unwrap(),
        said["why"].as_str().unwrap(),
    )
}

#[tokio::test]
async fn an_epics_environments_are_worked_in_from_outside_it() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let outside = root.path().join("outside");
    put(&outside, "x", "secret");
    for (name, to) in [
        ("out", outside.clone()),
        ("dangles", root.path().join("nowhere")),
    ] {
        std::os::unix::fs::symlink(to, work.join(name)).unwrap();
    }
    let (doing, client) = going(Machine::at(&work)).await;
    doing.holds("docs", "", None, Machine::at(&work));
    doing.shares(0, "code");
    let derived = Machine::at(&work);
    doing.holds("repo", "local@x#subdir(s)", Some("local@x"), derived);
    let box_ = |mut said: Value| {
        said["env"] = json!("repo");
        said
    };
    let asks = async |does: &str, said: Value| client.outside(does, box_(said)).await;

    let listed = client.outside("list", json!({})).await;
    let at = work.to_str().unwrap();
    let env = |name: &str| json!({"name": name, "kind": "local", "workdir": at, "can": ["read", "write", "exec", "grep"]});
    assert_eq!(
        listed["envs"],
        json!([env("repo"), env("docs"), env("code")])
    );

    let wrote = asks(
        "write",
        json!({"path": "notes/a.txt", "text": "héllo\nworld: 1\n"}),
    )
    .await;
    assert_eq!(wrote["size"], 16);
    let read = asks(
        "read",
        json!({"path": "./x/../notes/a.txt", "offset": 1, "length": 1}),
    )
    .await;
    assert_eq!(
        read,
        json!({"ok": true, "text": "\u{fffd}", "size": 16, "eof": false})
    );
    let read = asks(
        "read",
        json!({"path": format!("{at}/notes/a.txt"), "offset": 7}),
    )
    .await;
    assert_eq!(
        (&read["text"], &read["eof"]),
        (&json!("world: 1\n"), &json!(true))
    );
    // A path under a tilde is one in the workdir, not in the home.
    asks("write", json!({"path": "~/b.txt", "text": "in"})).await;
    assert_eq!(std::fs::read(work.join("~/b.txt")).unwrap(), b"in");
    assert_eq!(
        asks("read", json!({"path": "a/../~/b.txt"})).await["text"],
        "in"
    );

    for path in [
        "..",
        "../outside/x",
        "a/../../x",
        "/etc/passwd",
        "out/x",
        "dangles",
        "out/new/deep",
    ] {
        for (does, said) in [
            ("read", json!({"path": path})),
            ("write", json!({"path": path, "text": ""})),
        ] {
            let no = asks(does, said).await;
            assert_eq!(
                code(&no),
                (400, format!("{path} is outside the env repo.").as_str())
            );
        }
    }
    let beside = format!("{at}x");
    assert_eq!(asks("read", json!({"path": beside})).await["code"], 400);
    assert_eq!(std::fs::read(outside.join("x")).unwrap(), b"secret");
    let no = asks("read", json!({"path": "missing"})).await;
    assert_eq!(code(&no), (404, "There is no file missing in repo."));

    let ran = asks(
        "exec",
        json!({"argv": ["sh", "-c", "cat notes/a.txt; echo oops >&2; exit 3"]}),
    )
    .await;
    assert_eq!(
        ran,
        json!({"ok": true, "code": 3, "stdout": "héllo\nworld: 1\n", "stderr": "oops\n"})
    );
    let late = asks(
        "exec",
        json!({"argv": ["sh", "-c", "echo hi; echo oops >&2; sleep 30"], "seconds": 1}),
    )
    .await;
    assert_eq!(
        late,
        json!({"ok": true, "code": null, "stdout": "hi\n", "stderr": "oops\n"})
    );
    let long = asks(
        "exec",
        json!({"argv": ["sh", "-c", "head -c 1048577 /dev/zero | tr '\\0' é; echo z"]}),
    )
    .await;
    let long = long["stdout"].as_str().unwrap();
    assert!(
        long.len() <= MIB + 4 && long.ends_with("z\n"),
        "{}",
        long.len()
    );
    let no = asks("exec", json!({"argv": []})).await;
    assert_eq!(
        code(&no),
        (400, "hosts.env.exec runs a command: give argv.")
    );
    let no = asks("exec", json!({"argv": ["x"], "seconds": 3601})).await;
    assert_eq!(
        code(&no),
        (
            -32602,
            "hosts.env.exec takes seconds as an integer from 1 to 3600."
        )
    );

    let grep = asks("grep", json!({"pattern": "w.r+ld"})).await;
    assert_eq!(
        grep,
        json!({
            "ok": true, "matches": [{"path": "notes/a.txt", "line": 2, "text": "world: 1"}], "more": false,
        })
    );
    put(&work, "many", format!("{}\n", "y".repeat(500)).repeat(3));
    let grep = asks(
        "grep",
        json!({"pattern": "y+", "path": "./many", "limit": 2}),
    )
    .await;
    let line = |n| json!({"path": "many", "line": n, "text": "y".repeat(400)});
    assert_eq!(
        (&grep["matches"], &grep["more"]),
        (&json!([line(1), line(2)]), &json!(true))
    );
    let no = asks("grep", json!({"pattern": "("})).await;
    assert_eq!(no["code"], 400);
    assert!(
        no["why"]
            .as_str()
            .unwrap()
            .to_lowercase()
            .contains(UNCLOSED)
    );
    let no = asks("grep", json!({"pattern": "x", "limit": 0})).await;
    assert_eq!(
        code(&no),
        (
            -32602,
            "hosts.env.grep takes limit as an integer from 1 to 2000."
        )
    );
    let no = client
        .outside("read", json!({"env": "nope", "path": "a"}))
        .await;
    assert_eq!(code(&no), (404, "The epic has no env nope."));

    // Nothing of it is told the epic, and once it has ended there is none.
    assert!(!client.heard().iter().any(|one| one["type"] == "env_used"));
    doing.ends();
    client.told(|one| one["type"] == "ended").await;
    let no = client.outside("list", json!({})).await;
    assert_eq!(code(&no), (409, "no flow is running, so no env is open"));
}

/// An absolute path is in a workdir under the home, or out of it, as its machine says.
#[tokio::test]
async fn a_workdir_under_a_home_is_looked_into_where_it_is() {
    let home = tempfile::tempdir().unwrap();
    put(home.path(), "w/a/b.txt", "in");
    put(home.path(), "wx/c", "beside");
    std::os::unix::fs::symlink("../wx", home.path().join("w/out")).unwrap();
    let (_doing, client) = going(Machine::homely(home.path(), "w")).await;
    let at = home.path().display();
    let reads = async |path: &str| {
        client
            .outside("read", json!({"env": "repo", "path": path}))
            .await
    };
    for path in [
        "a/b.txt",
        &format!("{at}/w/a/b.txt"),
        &format!("{at}/w/a/../a/b.txt"),
    ] {
        assert_eq!(reads(path).await["text"], "in", "{path}");
    }
    for path in [
        &format!("{at}/wx/c"),
        &format!("{at}"),
        &format!("{at}/w/../wx/c"),
        "/etc/passwd",
        "out/c",
        "out/n",
    ] {
        let no = reads(path).await;
        assert_eq!(
            code(&no),
            (400, format!("{path} is outside the env repo.").as_str())
        );
    }
}

/// A path under a tilde is one of the workdir, though the workdir is itself said under one; and an
/// absolute path is in it by its own name and by where its links lead, whatever is done with it.
#[tokio::test]
async fn a_path_in_a_workdir_under_a_home_is_one_in_it() {
    let home = tempfile::tempdir().unwrap();
    let whole = home.path().canonicalize().unwrap();
    put(&whole, "disk/w/a.txt", "in\n");
    put(&whole, "x", "of the home\n");
    std::os::unix::fs::symlink("disk/w", whole.join("w")).unwrap();
    let mut machine = Machine::homely(&whole, "w");
    // As a command that is run in it is told where it is.
    let told = whole.join("w").display().to_string();
    machine.env.push(("PWD".to_owned(), told));
    let (_doing, client) = going(machine).await;
    let asks = async |does: &str, mut said: Value| {
        said["env"] = json!("repo");
        let said = client.outside(does, said).await;
        assert_eq!(said["ok"], true, "{said}");
        said
    };
    asks("write", json!({"path": "~/x", "text": "needle\n"})).await;
    let held = |name: &str| std::fs::read_to_string(whole.join(name)).unwrap();
    assert_eq!(held("disk/w/~/x"), "needle\n");
    assert_eq!(held("x"), "of the home\n");
    assert_eq!(
        asks("read", json!({"path": "~/x"})).await["text"],
        "needle\n"
    );
    let line = json!([{"path": "~/x", "line": 1, "text": "needle"}]);
    for path in ["~", "~/x"] {
        let said = json!({"path": path, "pattern": "."});
        assert_eq!(asks("grep", said).await["matches"], line, "{path}");
    }
    for top in ["w", "disk/w"] {
        let at = whole.join(top);
        assert_eq!(
            asks("read", json!({"path": at.join("a.txt")})).await["text"],
            "in\n"
        );
        asks("write", json!({"path": at.join("new"), "text": top})).await;
        assert_eq!(held("disk/w/new"), top);
        for path in [at.join("~"), at.join("~/x")] {
            let said = json!({"path": path, "pattern": "needle"});
            assert_eq!(asks("grep", said).await["matches"], line, "{path:?}");
        }
    }
}

/// A command is given two minutes where nobody says how long.
#[tokio::test]
async fn a_command_has_two_minutes_unless_it_is_said() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    for (said, given) in [(json!({}), 120), (json!({"seconds": 7}), 7)] {
        let mut said = said;
        said["env"] = json!("repo");
        said["argv"] = json!(["true"]);
        assert_eq!(client.outside("exec", said).await["code"], 0);
        let limits = doing.machine(0).limits.lock().unwrap().clone();
        assert_eq!(limits.last(), Some(&Some(Duration::from_secs(given))));
    }
}

/// What is asked of an environment of another machine is done there and nowhere else, though a
/// directory of the same path is here; and where that machine cannot be reached, nowhere at all.
#[tokio::test]
async fn nothing_is_done_on_the_daemons_own_machine_instead() {
    let root = tempfile::tempdir().unwrap();
    let (here, there) = (root.path().join("here"), root.path().join("there"));
    put(&here, "a.txt", "of this machine");
    put(&there, "a.txt", "of the other");
    let untouched = || {
        let names = std::fs::read_dir(&here).unwrap();
        let names: Vec<_> = names.map(|one| one.unwrap().file_name()).collect();
        assert_eq!(names, ["a.txt"]);
        let held = std::fs::read_to_string(here.join("a.txt")).unwrap();
        assert_eq!(held, "of this machine");
    };
    let whole = here.join("a.txt");
    let asked = [
        ("read", json!({"env": "repo", "path": "a.txt"})),
        ("read", json!({"env": "repo", "path": whole})),
        ("grep", json!({"env": "repo", "pattern": "of"})),
        (
            "exec",
            json!({"env": "repo", "argv": ["sh", "-c", "cat a.txt; echo ran > ran"]}),
        ),
        (
            "write",
            json!({"env": "repo", "path": "a.txt", "text": "written"}),
        ),
    ];

    let (doing, client) = going(Machine::far(&here, &there)).await;
    let mut said = Vec::new();
    for (does, params) in &asked {
        said.push(client.outside(does, params.clone()).await);
        untouched();
    }
    assert_eq!(said[0]["text"], "of the other");
    assert_eq!(said[1]["text"], "of the other");
    let found = json!([{"path": "a.txt", "line": 1, "text": "of the other"}]);
    assert_eq!(said[2]["matches"], found);
    assert_eq!(said[3]["stdout"], "of the other");
    assert_eq!(said[4], json!({"ok": true, "size": 7}));
    let held = |name: &str| std::fs::read_to_string(there.join(name)).unwrap();
    assert_eq!(
        (held("ran"), held("a.txt")),
        ("ran\n".into(), "written".into())
    );
    // Every command was given to the environment asked for.
    let ran = doing.machine(0).ran.lock().unwrap().clone();
    assert!(
        ran.iter().any(|argv| argv[2].contains("echo ran")),
        "{ran:?}"
    );

    // One the epic does not hold is not taken for any other.
    for (does, params) in &asked {
        let mut params = params.clone();
        params["env"] = json!("local");
        let no = client.outside(does, params).await;
        assert_eq!(code(&no), (404, "The epic has no env local."));
    }
    assert_eq!(doing.machine(0).ran.lock().unwrap().len(), ran.len());

    let gone = root.path().join("gone");
    let (_doing, client) = going(Machine::far(&here, &gone)).await;
    for (does, params) in &asked {
        let no = client.outside(does, params.clone()).await;
        assert_eq!(no["ok"], false, "{does}: {no}");
        untouched();
    }
    assert!(!gone.exists());
}

/// A flow holds its workspace from its start on: one that holds nothing has not started yet.
#[tokio::test]
async fn a_flow_that_is_still_starting_has_no_environment_open() {
    let doing = Arc::new(Doing::default());
    let client = hosting(doing.clone());
    let said = json!({"flow": "ralph", "task": "fix it"});
    assert_eq!(client.asked("start", said).await["ok"], true);
    for (does, said) in [
        ("list", json!({})),
        ("read", json!({"env": "repo", "path": "a"})),
        ("write", json!({"env": "repo", "path": "a", "text": ""})),
        ("exec", json!({"env": "repo", "argv": ["true"]})),
        ("grep", json!({"env": "repo", "pattern": "a"})),
    ] {
        let no = client.outside(does, said).await;
        assert_eq!(
            code(&no),
            (409, "no flow is running, so no env is open"),
            "{does}"
        );
    }
    let root = tempfile::tempdir().unwrap();
    doing.holds("repo", "", None, Machine::at(root.path()));
    let listed = client.outside("list", json!({})).await;
    assert_eq!(listed["envs"][0]["name"], "repo");
}

/// `text` is the whole file, whatever it happens to look like.
#[tokio::test]
async fn text_is_written_as_it_was_given() {
    let root = tempfile::tempdir().unwrap();
    let (_doing, client) = going(Machine::at(root.path())).await;
    for text in ["abcd", "aGVsbG8=", "plain text", ""] {
        let said = json!({"env": "repo", "path": "sub/file.txt", "text": text});
        let said = client.outside("write", said).await;
        assert_eq!(said, json!({"ok": true, "size": text.len()}));
        let held = std::fs::read_to_string(root.path().join("sub/file.txt"));
        assert_eq!(held.unwrap(), text);
    }
}

/// A link is followed where it stays inside, and refused where it leads out: to a file, to a
/// directory, or to nothing.
#[tokio::test]
async fn a_link_is_followed_only_inside() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    put(&work, "d/x", "inside");
    put(root.path(), "private/x", "secret");
    for (name, to) in [
        ("file", "../private/x"),
        ("dir", "../private"),
        ("nothing", "../private/new"),
        ("nowhere", "../private/none/new"),
        ("round", "round"),
        ("in-file", "d/x"),
        ("in-dir", "d"),
    ] {
        std::os::unix::fs::symlink(to, work.join(name)).unwrap();
    }
    for driver in ["local", "ssh"] {
        let mut machine = Machine::at(&work);
        machine.driver = driver.to_owned();
        let (_doing, client) = going(machine).await;
        for path in [
            "file", "dir", "dir/x", "dir/new", "nothing", "nowhere", "round",
        ] {
            for (does, mut said) in [
                ("read", json!({})),
                ("write", json!({"text": "taken"})),
                ("grep", json!({"pattern": "."})),
            ] {
                said["env"] = json!("repo");
                said["path"] = json!(path);
                let no = client.outside(does, said).await;
                let why = format!("{path} is outside the env repo.");
                assert_eq!(code(&no), (400, why.as_str()), "{driver} {does}");
            }
        }
        for path in ["in-file", "in-dir/x"] {
            let said = json!({"env": "repo", "path": path});
            assert_eq!(client.outside("read", said).await["text"], "inside");
        }
        let said = json!({"env": "repo", "path": "in-dir", "pattern": "."});
        let found = json!([{"path": "in-dir/x", "line": 1, "text": "inside"}]);
        assert_eq!(client.outside("grep", said).await["matches"], found);
        // What is searched is not left through a link either.
        let said = json!({"env": "repo", "pattern": "secret"});
        assert_eq!(client.outside("grep", said).await["matches"], json!([]));
    }
    let held: Vec<_> = std::fs::read_dir(root.path().join("private"))
        .unwrap()
        .map(|one| one.unwrap().file_name())
        .collect();
    assert_eq!(held, ["x"]);
    let secret = std::fs::read(root.path().join("private/x")).unwrap();
    assert_eq!(secret, b"secret");
}

/// A link put in the way once a path was seen to be inside leads nowhere.
#[tokio::test]
async fn a_link_swapped_in_after_the_look_is_not_followed() {
    for (does, mut said) in [
        ("read", json!({"path": "d/x"})),
        ("write", json!({"path": "d/x", "text": "taken"})),
        ("write", json!({"path": "d/new", "text": "taken"})),
        ("grep", json!({"path": "d", "pattern": "."})),
    ] {
        let root = tempfile::tempdir().unwrap();
        let work = root.path().join("work");
        put(&work, "d/x", "inside");
        put(root.path(), "private/x", "secret");
        let machine = Machine::at(&work);
        *machine.swaps.lock().unwrap() = Some((work.join("d"), root.path().join("private")));
        let (doing, client) = going(machine).await;
        said["env"] = json!("repo");
        let no = client.outside(does, said).await;
        assert!(doing.machine(0).swaps.lock().unwrap().is_none());
        assert_eq!(no["ok"], false, "{does}: {no}");
        assert!(!no.to_string().contains("secret"), "{no}");
        let secret = std::fs::read(root.path().join("private/x")).unwrap();
        assert_eq!(secret, b"secret");
        assert!(!root.path().join("private/new").exists());
    }
}

/// A path its machine cannot follow is not known to be inside, and is refused.
#[tokio::test]
async fn a_link_that_cannot_be_followed_is_not_searched() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    put(root.path(), "private/x", "secret");
    std::fs::create_dir(&work).unwrap();
    std::os::unix::fs::symlink("../private", work.join("out")).unwrap();
    let tools: Vec<&str> = TOOLS
        .iter()
        .copied()
        .filter(|one| *one != "readlink")
        .collect();
    let mut machine = bare(&work, &root.path().join("tools"), &tools);
    machine.driver = "ssh".to_owned();
    let (_doing, client) = going(machine).await;
    let said = json!({"env": "repo", "path": "out", "pattern": "."});
    let no = client.outside("grep", said).await;
    assert_eq!(code(&no), (400, "out is outside the env repo."));
    put(&work, "d/x", "in");
    let read = client
        .outside("read", json!({"env": "repo", "path": "d/x"}))
        .await;
    assert_eq!(read["text"], "in");
    for path in ["out/x", "out/new"] {
        let no = client
            .outside("read", json!({"env": "repo", "path": path}))
            .await;
        assert_eq!(no["code"], 400, "{path}");
    }
}

/// Each is told by what it is on, wherever that is.
#[tokio::test]
async fn an_environment_is_listed_by_its_driver() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let far = Machine::far(std::path::Path::new("/srv/x"), root.path());
    doing.holds("gpu", "", None, far);
    let listed = client.outside("list", json!({})).await;
    let all = listed["envs"].as_array().unwrap().iter();
    let all: Vec<_> = all.map(|one| (&one["kind"], &one["workdir"])).collect();
    let at = json!(root.path());
    assert_eq!(
        all,
        [(&json!("local"), &at), (&json!("ssh"), &json!("/srv/x"))]
    );
}

#[tokio::test]
async fn an_environment_that_cannot_do_it_says_so() {
    let root = tempfile::tempdir().unwrap();
    let mut machine = Machine::at(root.path());
    machine.serves = Vec::new();
    let (_doing, client) = going(machine).await;
    assert_eq!(
        client.outside("list", json!({})).await["envs"][0]["can"],
        json!([])
    );
    for (does, what) in [
        ("read", "read files"),
        ("write", "write files"),
        ("exec", "run commands"),
        ("grep", "search files"),
    ] {
        let said = json!({"env": "repo", "path": "a", "text": "", "argv": ["x"], "pattern": "x"});
        let no = client.outside(does, said).await;
        assert_eq!(
            code(&no),
            (409, format!("The env repo cannot {what}.").as_str())
        );
    }
}
