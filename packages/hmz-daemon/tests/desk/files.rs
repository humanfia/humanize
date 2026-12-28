//! Files listed, read in chunks, written where they are as they were read, moved and removed.

use std::path::Path;
use std::sync::Arc;
use std::time::Duration;

use serde_json::{Value, json};

use crate::machine::Machine;
use crate::running::going;
use crate::{DIGESTS, MIB, b64, bytes, put, sha};

#[tokio::test]
async fn a_directory_is_listed_and_a_path_stated() {
    // In a directory of its own, whose parent is listed too.
    let above = tempfile::tempdir().unwrap();
    let root = above.path().join("work");
    put(&root, "a.txt", "hello\n");
    put(&root, "src/main.py", "print(1)\n");
    put(&root, "B", "");
    std::os::unix::fs::symlink("a.txt", root.join("link")).unwrap();
    nix::unistd::mkfifo(&root.join("pipe"), nix::sys::stat::Mode::S_IRUSR).unwrap();
    let (_doing, client) = going(Machine::at(&root)).await;
    let work = root.to_str().unwrap();

    let listed = client.asks("env.list", json!({"path": "."})).await;
    assert_eq!(listed["path"], work);
    let entries = listed["entries"].as_array().unwrap();
    let said: Vec<_> = entries
        .iter()
        .map(|one| (one["name"].as_str().unwrap(), one["kind"].as_str().unwrap()))
        .collect();
    let kinds = [
        ("src", "dir"),
        ("B", "file"),
        ("a.txt", "file"),
        ("link", "link"),
        ("pipe", "other"),
    ];
    assert_eq!(said, kinds);
    assert_eq!(
        (&entries[3]["target"], &entries[3]["size"]),
        (&json!("a.txt"), &json!(5))
    );
    assert!(entries[2].get("target").is_none());

    let stated = client
        .asks("env.stat", json!({"path": "src/../src/main.py"}))
        .await;
    assert_eq!(stated["path"], format!("{work}/src/main.py"));
    assert_eq!(
        (&stated["name"], &stated["size"]),
        (&json!("main.py"), &json!(9))
    );
    // Anywhere on its machine, as a person looks around it.
    let listed = client.asks("env.list", json!({"path": ".."})).await;
    assert_eq!(listed["path"], above.path().to_str().unwrap());
    assert_eq!(listed["entries"][0]["name"], "work");
    let gone = client.refused("env.stat", json!({"path": "nope"})).await;
    assert_eq!(gone, "No such file: nope");
    let nowhere = client
        .no("env.read", json!({"env": "9:nowhere", "path": "a"}))
        .await;
    assert_eq!(nowhere, "There is no environment 9:nowhere.");
}

/// `env.list` and `env.stat` answer an absolute path of one under a home only its machine knows.
#[tokio::test]
async fn a_path_under_a_home_is_answered_as_an_absolute_one() {
    // What is beside it is listed too, and no other test's: that may go meanwhile.
    let root = tempfile::tempdir().unwrap();
    let home = root.path().join("home");
    put(&home, "proj/src/a.py", "x = 1\n");
    let (_doing, client) = going(Machine::homely(&home, "proj")).await;
    let at = home.to_str().unwrap();
    let envs = client.envs(|envs| envs.len() == 1).await;
    assert_eq!(envs[0]["workdir"], "~/proj");
    for (path, whole) in [
        ("~/proj", format!("{at}/proj")),
        (".", format!("{at}/proj")),
        ("~/../", root.path().display().to_string()),
        ("src", format!("{at}/proj/src")),
        ("~", at.to_owned()),
    ] {
        let said = client.asks("env.list", json!({ "path": path })).await;
        assert_eq!(said["path"], whole, "{path}");
    }
    let said = client.asks("env.stat", json!({"path": "src/a.py"})).await;
    assert_eq!(said["path"], format!("{at}/proj/src/a.py"));
    let read = client
        .asks("env.read", json!({"path": "~/proj/src/a.py"}))
        .await;
    assert_eq!(bytes(&read["data"]), b"x = 1\n");
}

#[tokio::test]
async fn a_file_is_read_in_chunks_and_from_its_machine_once() {
    let root = tempfile::tempdir().unwrap();
    let whole: Vec<u8> = (0..=255).cycle().take(MIB + 300).collect();
    put(root.path(), "z.bin", &whole);
    let (doing, client) = going(Machine::at(root.path())).await;
    let first = client.asks("env.read", json!({"path": "z.bin"})).await;
    let rest = client
        .asks("env.read", json!({"path": "z.bin", "offset": MIB}))
        .await;
    assert_eq!(bytes(&first["data"]).len(), MIB);
    assert_eq!(
        [bytes(&first["data"]), bytes(&rest["data"])].concat(),
        whole
    );
    assert_eq!((&first["eof"], &rest["eof"]), (&json!(false), &json!(true)));
    assert_eq!(
        (&first["etag"], &rest["etag"]),
        (&json!(sha(&whole)), &json!(sha(&whole)))
    );
    assert_eq!(first["size"], whole.len());
    let past = client
        .asks("env.read", json!({"path": "z.bin", "offset": 1u64 << 40}))
        .await;
    assert_eq!((&past["data"], &past["eof"]), (&json!(""), &json!(true)));
    // More than the most is the most, and none is none.
    let most = client
        .asks("env.read", json!({"path": "z.bin", "length": 1 << 30}))
        .await;
    assert_eq!(bytes(&most["data"]).len(), MIB);
    let none = client
        .asks("env.read", json!({"path": "z.bin", "length": 0}))
        .await;
    assert_eq!((&none["data"], &none["eof"]), (&json!(""), &json!(false)));
    assert_eq!(*doing.machine(0).reads.lock().unwrap(), 1);
    std::fs::create_dir(root.path().join("dir")).unwrap();
    let no = client.refused("env.read", json!({"path": "dir"})).await;
    assert_eq!(no, "dir is a directory");
}

/// A file of more than 128 MiB is held nowhere: each chunk is read where it is.
#[tokio::test]
async fn a_file_too_large_to_hold_is_read_where_it_is() {
    let root = tempfile::tempdir().unwrap();
    let at = put(root.path(), "-big", "begins");
    let size = (128 * MIB + 5) as u64;
    let file = std::fs::File::options().write(true).open(&at).unwrap();
    file.set_len(size).unwrap();
    std::os::unix::fs::FileExt::write_all_at(&file, b"\0end\xff", size - 5).unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let first = client
        .asks("env.read", json!({"path": "-big", "length": 8}))
        .await;
    assert_eq!(bytes(&first["data"]), b"begins\0\0");
    assert_eq!(
        (&first["size"], &first["eof"]),
        (&json!(size), &json!(false))
    );
    let last = client
        .asks("env.read", json!({"path": "-big", "offset": size - 5}))
        .await;
    assert_eq!(
        (bytes(&last["data"]), &last["eof"]),
        (b"\0end\xff".to_vec(), &json!(true))
    );
    let etag = std::process::Command::new(DIGESTS[0])
        .args(&DIGESTS[1..])
        .arg("--")
        .arg(&at)
        .output()
        .unwrap();
    let etag = String::from_utf8(etag.stdout).unwrap();
    let etag = etag.trim_start_matches('\\').split(' ').next().unwrap();
    assert_eq!(
        (&first["etag"], &last["etag"]),
        (&json!(etag), &json!(etag))
    );
    assert_eq!(*doing.machine(0).reads.lock().unwrap(), 0);
    let stale = json!({"path": "-big", "data": "", "if_match": "0"});
    let no = client.refused("env.write", stale).await;
    assert_eq!(no, "-big changed since you read it.");
    client
        .asks(
            "env.write",
            json!({"path": "-big", "data": "", "if_match": etag}),
        )
        .await;
    assert_eq!(std::fs::metadata(at).unwrap().len(), 0);
}

#[tokio::test]
async fn a_write_goes_only_where_the_file_is_as_it_was_read() {
    let root = tempfile::tempdir().unwrap();
    let at = put(root.path(), "a.txt", "hello\n");
    let (_doing, client) = going(Machine::at(root.path())).await;
    let etag = client.asks("env.read", json!({"path": "a.txt"})).await["etag"].clone();
    let writes = |path: &str, data: &[u8], held: Value| json!({"path": path, "data": b64(data), "if_match": held});

    let wrote = client
        .asks("env.write", writes("a.txt", b"hi", etag.clone()))
        .await;
    assert_eq!(
        (&wrote["etag"], &wrote["size"]),
        (&json!(sha(b"hi")), &json!(2))
    );
    // The etag read before is stale now, and "" makes a file only where there is none.
    for held in [etag, json!("")] {
        let no = client
            .refused("env.write", writes("a.txt", b"x", held))
            .await;
        assert_eq!(no, "a.txt changed since you read it.");
        assert_eq!(std::fs::read(&at).unwrap(), b"hi");
    }
    client
        .asks("env.write", writes("new/n.txt", b"\xff\0", json!("")))
        .await;
    assert_eq!(
        std::fs::read(root.path().join("new/n.txt")).unwrap(),
        b"\xff\0"
    );
    let gone = client
        .refused("env.write", writes("gone", b"x", json!("0")))
        .await;
    assert_eq!(gone, "gone changed since you read it.");
    assert!(!root.path().join("gone").exists());
    // null writes whatever is there, and what is read after is the file as it is now.
    client
        .asks("env.write", writes("a.txt", b"y", Value::Null))
        .await;
    let read = client.asks("env.read", json!({"path": "a.txt"})).await;
    assert_eq!(bytes(&read["data"]), b"y");
    for bad in [json!("a"), json!("!!!!"), json!(4)] {
        let no = client
            .refused("env.write", json!({"path": "a.txt", "data": bad}))
            .await;
        assert_eq!(no, "data is base64");
    }
    let used = client
        .told(|one| one["what"] == "wrote" && one["path"] == "new/n.txt")
        .await;
    let env = client.env();
    assert_eq!(
        (&used["run"], &used["env"], &used["by"]),
        (&json!(1), &json!(env), &json!("alice"))
    );
}

/// Of two who write what they both read, one is refused.
#[tokio::test(flavor = "multi_thread")]
async fn two_writes_of_one_etag_are_one_write() {
    let root = tempfile::tempdir().unwrap();
    let at = put(root.path(), "a", "0");
    let (_doing, client) = going(Machine::at(root.path())).await;
    let client = Arc::new(client);
    for round in 0..20 {
        let etag = sha(&std::fs::read(&at).unwrap());
        let writes = (0..4).map(|n| {
            let (client, etag) = (client.clone(), etag.clone());
            let data = b64(format!("{round} {n}"));
            let said = json!({"path": "a", "data": data, "if_match": etag});
            tokio::spawn(
                async move { client.asked("env.write", client.here(said)).await["ok"] == true },
            )
        });
        let wrote = futures_util::future::join_all(writes).await;
        assert_eq!(
            wrote
                .into_iter()
                .filter(|one| *one.as_ref().unwrap())
                .count(),
            1
        );
    }
}

#[tokio::test]
async fn a_file_is_read_and_written_where_a_persons_path_leads() {
    let outside = tempfile::tempdir().unwrap();
    let root = tempfile::tempdir().unwrap();
    put(outside.path(), "kept.txt", "kept\n");
    // Two files of one size and one time, which only their paths tell apart.
    let then = std::time::UNIX_EPOCH + Duration::from_millis(1500);
    for (name, text) in [
        ("seed", "top\n"),
        ("inside/seed", "in!\n"),
        ("inside/nested/x", ""),
    ] {
        let at = put(root.path(), name, text);
        std::fs::File::options()
            .write(true)
            .open(at)
            .unwrap()
            .set_modified(then)
            .unwrap();
    }
    let links = [
        ("pick", "inside/nested"),
        ("again", "pick/x"),
        ("lost", "nowhere"),
    ];
    for (name, to) in links {
        std::os::unix::fs::symlink(to, root.path().join(name)).unwrap();
    }
    std::os::unix::fs::symlink(outside.path(), root.path().join("data")).unwrap();
    std::os::unix::fs::symlink("round", root.path().join("round")).unwrap();
    let (_doing, client) = going(Machine::at(root.path())).await;
    let top = client.asks("env.read", json!({"path": "seed"})).await;
    // A link is followed before the `..` after it, as the machine follows a path.
    let read = client
        .asks("env.read", json!({"path": "pick/../seed"}))
        .await;
    assert_eq!(
        (bytes(&top["data"]), bytes(&read["data"])),
        (b"top\n".to_vec(), b"in!\n".to_vec())
    );
    assert_eq!(read["mtime"], 1.5);
    let edits = json!({"path": "pick/../seed", "data": b64("edited"), "if_match": read["etag"]});
    client.asks("env.write", edits).await;
    assert_eq!(
        std::fs::read(root.path().join("inside/seed")).unwrap(),
        b"edited"
    );
    assert_eq!(std::fs::read(root.path().join("seed")).unwrap(), b"top\n");
    // A person opens what a link leads to, out of the workspace too, as a flow may not.
    let kept = client
        .asks("env.read", json!({"path": "data/kept.txt"}))
        .await;
    assert_eq!(bytes(&kept["data"]), b"kept\n");
    // What is read and written through a link is the file, with the file's own size and time.
    let through = client.asks("env.read", json!({"path": "again"})).await;
    assert_eq!(
        (&through["size"], &through["mtime"]),
        (&json!(0), &json!(1.5))
    );
    let wrote = client
        .asks("env.write", json!({"path": "again", "data": b64("hi")}))
        .await;
    assert_eq!(wrote["size"], 2);
    assert_eq!(
        std::fs::read(root.path().join("inside/nested/x")).unwrap(),
        b"hi"
    );
    // One right under the root is told from there.
    if Path::new("/bin").is_symlink() {
        let bin = client.refused("env.read", json!({"path": "/bin"})).await;
        assert_eq!(bin, "/bin is a directory");
    }
    let lost = client.refused("env.read", json!({"path": "lost"})).await;
    assert_eq!(lost, "No such file: lost");
    assert!(
        !client
            .refused("env.read", json!({"path": "round"}))
            .await
            .is_empty()
    );
}

#[tokio::test]
async fn files_are_made_renamed_and_removed_and_each_is_written_down() {
    let root = tempfile::tempdir().unwrap();
    put(root.path(), "a.txt", "a");
    put(root.path(), "src/deep/x", "x");
    put(root.path(), "taken", "t");
    let (_doing, client) = going(Machine::at(root.path())).await;
    client.asks("env.mkdir", json!({"path": "docs/deep"})).await;
    client
        .asks("env.rename", json!({"path": "a.txt", "to": "b.txt"}))
        .await;
    client.asks("env.remove", json!({"path": "src"})).await;
    assert!(root.path().join("docs/deep").is_dir());
    assert!(!root.path().join("a.txt").exists() && root.path().join("b.txt").exists());
    assert!(!root.path().join("src").exists());
    for (what, path) in [
        ("made", "docs/deep"),
        ("renamed", "a.txt"),
        ("removed", "src"),
    ] {
        client
            .told(|one| one["what"] == what && one["path"] == path)
            .await;
    }
    for (method, said) in [
        ("env.remove", json!({"path": "gone"})),
        ("env.rename", json!({"path": "gone", "to": "x"})),
    ] {
        assert_eq!(client.refused(method, said).await, "No such file: gone");
    }
    let no = client
        .refused("env.rename", json!({"path": "b.txt", "to": "taken"}))
        .await;
    assert!(no.contains("already there"), "{no}");
    let no = client
        .refused("env.rename", json!({"path": "b.txt", "to": ""}))
        .await;
    assert_eq!(no, "where to rename it to is said");
}

/// What a machine does not serve is refused by name, and tried nowhere.
#[tokio::test]
async fn what_an_environment_has_not_is_refused() {
    let root = tempfile::tempdir().unwrap();
    let mut machine = Machine::at(root.path());
    machine.serves = Vec::new();
    let (doing, client) = going(machine).await;
    for (method, lacks) in [
        ("env.list", "files"),
        ("env.stat", "files"),
        ("env.read", "files"),
        ("env.write", "files"),
        ("env.mkdir", "files"),
        ("env.rename", "files"),
        ("env.remove", "files"),
        ("env.find", "files"),
        ("env.search", "files"),
        ("env.term.open", "shell"),
        ("env.git.status", "git"),
        ("env.git.diff", "git"),
        ("env.git.log", "git"),
        ("env.git.stage", "git"),
        ("env.git.unstage", "git"),
        ("env.git.discard", "git"),
        ("env.git.commit", "git"),
        ("env.git.snapshots", "git"),
        ("env.git.rewind", "git"),
    ] {
        let said = json!({
            "path": "a", "to": "b", "data": "", "query": "q", "paths": ["a"], "message": "m",
            "ref": "r", "cols": 80, "rows": 24,
        });
        let no = client.refused(method, said).await;
        assert_eq!(
            no,
            format!("repo: this environment has no {lacks}."),
            "{method}"
        );
    }
    // One to look at again is no way round it.
    let again = json!({"cols": 80, "rows": 24, "term": "t1"});
    let no = client.refused("env.term.open", again).await;
    assert_eq!(no, "repo: this environment has no shell.");
    assert!(doing.machine(0).ran.lock().unwrap().is_empty());
    let no = client.no("env.nope", json!({})).await;
    assert_eq!(no, "no such request: 'env.nope'");
}

/// One that answers nothing is given up on after two minutes, or as it closes.
#[tokio::test(start_paused = true)]
async fn an_environment_that_does_not_answer_is_given_up_on() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    *doing.machine(0).stuck.lock().unwrap() = true;
    let began = tokio::time::Instant::now();
    let no = client.refused("env.list", json!({"path": "."})).await;
    assert_eq!(no, "repo: the environment did not answer in time");
    assert_eq!(began.elapsed().as_secs(), 120);
    let client = Arc::new(client);
    let asks = client.clone();
    let asked = tokio::spawn(async move { asks.refused("env.list", json!({"path": "."})).await });
    tokio::time::sleep(Duration::from_secs(5)).await;
    doing.ends();
    assert_eq!(asked.await.unwrap(), "That environment has closed.");
}

/// A write that hangs holds up those of its own file alone, and each no longer than it is waited
/// for itself.
#[tokio::test(start_paused = true)]
async fn a_write_that_hangs_holds_up_no_other_file() {
    let root = tempfile::tempdir().unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let client = Arc::new(client);
    let began = tokio::time::Instant::now();
    let writes = |path: &str| {
        let (client, said) = (client.clone(), json!({"path": path, "data": b64("x")}));
        tokio::spawn(async move {
            let said = client.asked("env.write", client.here(said)).await;
            (said, began.elapsed().as_secs())
        })
    };
    *doing.machine(0).stuck.lock().unwrap() = true;
    let mut same = Vec::new();
    for _ in 0..5 {
        same.push(writes("a"));
        tokio::time::sleep(Duration::from_secs(1)).await;
    }
    *doing.machine(0).stuck.lock().unwrap() = false;
    let (said, after) = writes("b").await.unwrap();
    assert_eq!((&said["ok"], after), (&json!(true), 5));
    *doing.machine(0).stuck.lock().unwrap() = true;
    let late = "repo: the environment did not answer in time";
    let mut waited = Vec::new();
    for one in same {
        let (said, after) = one.await.unwrap();
        assert_eq!(said["why"], late, "{said}");
        waited.push(after);
    }
    // The second has the file once the first is given up on; the others never do.
    assert_eq!(waited, [120, 240, 122, 123, 124]);
}

/// A file read through a link is fetched once while it stays as it is, and again once it changed,
/// though the link did not.
#[tokio::test]
async fn a_file_read_through_a_link_is_fetched_again_once_it_changed() {
    let root = tempfile::tempdir().unwrap();
    put(root.path(), "real", "before");
    std::os::unix::fs::symlink("real", root.path().join("link")).unwrap();
    let (doing, client) = going(Machine::at(root.path())).await;
    let reads = async || bytes(&client.asks("env.read", json!({"path": "link"})).await["data"]);
    let fetched = || *doing.machine(0).reads.lock().unwrap();
    assert_eq!(
        (reads().await, reads().await),
        (b"before".into(), b"before".into())
    );
    assert_eq!(fetched(), 1);
    put(root.path(), "real", "and after");
    assert_eq!(
        (reads().await, reads().await),
        (b"and after".into(), b"and after".into())
    );
    assert_eq!(fetched(), 2);
}
