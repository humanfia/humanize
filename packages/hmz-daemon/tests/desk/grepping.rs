//! Files searched with a grep that knows little, or says much.

use std::path::Path;

use serde_json::json;

use crate::machine::Machine;
use crate::running::going;
use crate::searching::{TR_OF_CHARACTERS, found, stands_in};
use crate::{TOOLS, UNCLOSED, bare, put};

/// It goes through links, takes what is no text for text, and reads no query before it has a line to
/// look for it in.
const OF_SHORT_OPTIONS: &str = "\
    for one do case $one in --) break ;; --*) exit 2 ;; /dev/null) exit 1 ;; esac; done\n\
    export LC_ALL=C PATH=/usr/bin:/bin\n\
    case $1 in -*r*) first=$(echo \"$1\" | tr rI Ra); shift; set -- \"$first\" \"$@\" ;; esac\n\
    exec grep \"$@\"";

/// An older BusyBox's prints no NUL.
const OF_NO_NUL: &str = "PATH=/usr/bin:/bin; awk \"$@\" | tr -d '\\000'";

/// A machine whose grep is such a one, and so whose tools are BusyBox's, or near it: it has an awk.
fn of_short_options(work: &Path, tools: &Path) -> Machine {
    let machine = bare(work, tools, TOOLS);
    stands_in(tools, "grep", OF_SHORT_OPTIONS);
    stands_in(tools, "awk", OF_NO_NUL);
    stands_in(tools, "tr", TR_OF_CHARACTERS);
    machine
}

/// It knows every option, and goes through links as GNU's did before 2.12.
const OF_LINKS: &str = "\
    [ \"$1\" != --version ] || { echo 'grep (GNU grep) 2.5.1'; exit; }\n\
    first=$(printf %s \"$1\" | PATH=/usr/bin:/bin sed 's/^-r/-R/'); shift\n\
    PATH=/usr/bin:/bin exec grep \"$first\" \"$@\"";

/// It puts what `GREP_OPTIONS` says before what it is told, as GNU's did before 3.6.
const OF_SETTINGS: &str = "\
    [ \"$1\" != --version ] || { echo 'grep (GNU grep) 3.4'; exit; }\n\
    PATH=/usr/bin:/bin exec grep $GREP_OPTIONS \"$@\"";

/// As a Mac's, its -r goes through no link, be it one it is asked for.
const OF_A_MAC: &str = "\
    [ \"$1\" != --version ] || { echo 'grep (BSD grep, GNU compatible) 2.6.0-FreeBSD'; exit; }\n\
    for last do :; done\n\
    case $1 in -*r*) [ ! -L \"$last\" ] || exit 1 ;; esac\n\
    PATH=/usr/bin:/bin exec grep \"$@\"";

/// A machine whose tools are its system's, but for a grep that is this.
fn of_grep(work: &Path, tools: &Path, grep: &str) -> Machine {
    let mut machine = bare(work, tools, TOOLS);
    stands_in(tools, "grep", grep);
    if grep == OF_SETTINGS {
        machine
            .env
            .push(("GREP_OPTIONS".to_owned(), "-R".to_owned()));
    }
    machine
}

/// A machine whose tools are all BusyBox's, where there is one here.
fn of_busybox(work: &Path, tools: &Path) -> Option<Machine> {
    let busybox = Path::new("/usr/bin/busybox");
    if !busybox.exists() {
        return None;
    }
    let machine = bare(work, tools, &[]);
    for name in TOOLS.iter().filter(|one| **one != "git").chain(&["awk"]) {
        std::os::unix::fs::symlink(busybox, tools.join(name)).unwrap();
    }
    Some(machine)
}

/// A file outside is reached through no link in it, and each is said by its name, whatever is in
/// that, by one grep as by another.
#[tokio::test]
async fn any_grep_says_the_same_and_goes_through_no_link() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    put(root.path(), "private/x", "needle of another\n");
    for (name, text) in [
        ("a:12:b.txt", "one\nthe needle: 1:2\n"),
        ("sub/b:c.txt", "a needle\n"),
        ("sub/x\n./y", "a needle in lines\n"),
        ("-dash", "needle\n"),
        ("{}.txt", "needle in braces\n"),
        ("picture", "\0needle\n"),
        ("many", "needle 1\nneedle 2\nneedle 3\n"),
        ("none", "nothing\n"),
        ("-name/z.txt", "a needle\n"),
        // What comes after text is no reason to pass over that.
        ("log", &format!("needle\n{}\0\n", "text\n".repeat(600_000))),
    ] {
        put(&work, name, text);
    }
    for (name, to) in [
        ("file", "../private/x"),
        ("dir", "../private"),
        ("-inner", "many"),
        ("below", "sub"),
        ("dangles", "nowhere"),
    ] {
        std::os::unix::fs::symlink(to, work.join(name)).unwrap();
    }
    let mut every = Vec::new();
    let tools = |name: &str| root.path().join(name);
    let machines = [
        Some(("knows much", bare(&work, &tools("much"), TOOLS))),
        Some(("knows little", of_short_options(&work, &tools("little")))),
        of_busybox(&work, &tools("busybox")).map(|one| ("is BusyBox's", one)),
        Some((
            "goes through links",
            of_grep(&work, &tools("links"), OF_LINKS),
        )),
        Some(("is a Mac's", of_grep(&work, &tools("mac"), OF_A_MAC))),
        Some((
            "has settings",
            of_grep(&work, &tools("settings"), OF_SETTINGS),
        )),
    ];
    for (name, machine) in machines.into_iter().flatten() {
        let (_doing, client) = going(machine).await;
        let mut said = Vec::new();
        for (path, many) in [
            // Nothing is found twice, through a link to what is inside.
            (".", 10),
            ("-name", 1),
            // A link that is asked for itself, and leads to what is inside.
            ("-inner", 3),
            ("below", 2),
            ("log", 1),
            ("sub", 2),
            ("sub/b:c.txt", 1),
            ("-dash", 1),
            ("{}.txt", 1),
        ] {
            let asks = json!({"env": "repo", "pattern": "ne+dle", "path": path});
            let answer = client.outside("grep", asks).await;
            let mut lines = answer["matches"].as_array().unwrap().clone();
            lines.sort_by_key(ToString::to_string);
            assert!(
                lines.iter().all(|one| one["text"] != "needle of another"),
                "{name}: {lines:?}"
            );
            assert_eq!(lines.len(), many, "{name} {path}: {lines:?}");
            said.push(json!(lines));
        }
        let asks = json!({"env": "repo", "pattern": "ne+dle", "path": "many", "limit": 2});
        let answer = client.outside("grep", asks).await;
        assert_eq!(answer["more"], true, "{name}");
        said.push(answer);
        for (glob, many) in [("", 10), ("*", 10), ("*.txt", 4)] {
            let asks = json!({"query": "needle", "glob": glob});
            let found = found(&client.asks("env.search", asks).await);
            assert_eq!(found.len(), many, "{name} {glob}: {found:?}");
            said.push(json!(found));
        }
        every.push(said);

        let asks = json!({"env": "repo", "pattern": "wor("});
        let no = client.outside("grep", asks).await;
        assert_eq!(no["code"], 400, "{name}: {no}");
        let asks = json!({"query": "wor(", "regex": true});
        let why = client.refused("env.search", asks).await;
        for why in [no["why"].as_str().unwrap(), &why] {
            // BusyBox's has a word of its own for it.
            let is_said = why.to_lowercase().contains(UNCLOSED) || why.contains("bad regex");
            assert!(is_said, "{name}: {why}");
        }
    }
    for one in &every[1..] {
        assert_eq!(&every[0], one);
    }
}

/// A grep that passes over what is no text itself is given many files at once.
#[tokio::test]
async fn a_grep_that_knows_much_is_started_few_times() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    for n in 0..300 {
        put(&work, &format!("{n}.txt"), "a needle\n");
    }
    put(&work, "picture", "\0needle\n");
    for (name, grep) in [("much", "exec /usr/bin/grep \"$@\""), ("links", OF_LINKS)] {
        let tools = root.path().join(name);
        let machine = of_grep(&work, &tools, grep);
        let ran = root.path().join(format!("{name}-ran"));
        for (tool, does) in [
            ("grep", grep),
            ("tr", "exec /usr/bin/tr \"$@\""),
            ("cmp", "exec /usr/bin/cmp \"$@\""),
        ] {
            stands_in(&tools, tool, &format!("echo >>'{}'\n{does}", ran.display()));
        }
        let (_doing, client) = going(machine).await;
        let asks = json!({"env": "repo", "pattern": "needle", "limit": 1000});
        let answer = client.outside("grep", asks).await;
        assert_eq!(answer["matches"].as_array().unwrap().len(), 300, "{name}");
        let answer = client.asks("env.search", json!({"query": "needle"})).await;
        assert_eq!(found(&answer).len(), 300, "{name}");
        let many = std::fs::read_to_string(&ran).unwrap().lines().count();
        assert!(many < 20, "{name}: {many} times");
    }
}

/// One name of more lines than one costs no more than itself.
#[tokio::test]
async fn a_name_of_lines_leaves_the_other_files_searched_at_once() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    for n in 0..300 {
        put(&work, &format!("{n}.txt"), "nothing\n");
    }
    put(&work, "of\nlines", "a needle\n");
    let tools = root.path().join("tools");
    let machine = of_short_options(&work, &tools);
    let ran = root.path().join("ran");
    let counted = format!("echo >>'{}'\n{OF_SHORT_OPTIONS}", ran.display());
    std::fs::remove_file(tools.join("grep")).unwrap();
    stands_in(&tools, "grep", &counted);
    let (_doing, client) = going(machine).await;
    let asks = json!({"env": "repo", "pattern": "needle"});
    let found = client.outside("grep", asks).await["matches"].clone();
    assert_eq!(
        found,
        json!([{"path": "lines", "line": 1, "text": "a needle"}])
    );
    let many = std::fs::read_to_string(&ran).unwrap().lines().count();
    assert!(many < 20, "{many} times");
}

/// A grep that knows no long option, as BusyBox's, finds the same lines in the same files.
#[tokio::test]
async fn a_grep_of_short_options_finds_the_same() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    for (name, text) in [
        ("notes.txt", "one\nthe Needle: 1:2\n"),
        ("sub/b:c.txt", "a needle\n"),
        ("a:12:b.txt", "two\nneedles\n"),
        ("x\n./y", "of lines: needle\n"),
        ("lib.rs", "// needle\n"),
        ("picture", "\0needle\n"),
        ("braces.js", "return {:}{}\n"),
        (".git/HEAD", "needle\n"),
        ("node_modules/dep.js", "needle\n"),
    ] {
        put(&work, name, text);
    }
    // Text of any bytes: this is no UTF-8.
    put(&work, "latin.txt", b"needle \xff:80:\xfe\n");
    let tools = root.path().join("tools");
    let machine = of_short_options(&work, &tools);
    let (_doing, client) = going(machine).await;
    let every = [
        ("a:12:b.txt", 2, 1, "needles"),
        ("latin.txt", 1, 1, "needle \u{fffd}:80:\u{fffd}"),
        ("lib.rs", 1, 4, "// needle"),
        ("notes.txt", 2, 5, "the Needle: 1:2"),
        ("sub/b:c.txt", 1, 3, "a needle"),
        // A name of more lines than one is told by its last, by any grep.
        ("y", 1, 11, "of lines: needle"),
    ];
    for (said, wanted) in [
        (json!({"query": "needle"}), every.to_vec()),
        (
            json!({"query": "needle", "glob": "*.txt"}),
            vec![every[0], every[1], every[3], every[4]],
        ),
        (
            json!({"query": "needle", "case": true}),
            vec![every[0], every[1], every[2], every[4], every[5]],
        ),
        (
            json!({"query": "n.+dle: [0-9]", "regex": true}),
            vec![every[3]],
        ),
        (json!({"query": "n.+dle: [0-9]"}), vec![]),
        // What find itself reads in the words of a command it runs is a query as any other.
        (
            json!({"query": "{}"}),
            vec![("braces.js", 1, 11, "return {:}{}")],
        ),
        (
            json!({"query": "{:}{"}),
            vec![("braces.js", 1, 8, "return {:}{}")],
        ),
    ] {
        let answer = client.asks("env.search", said.clone()).await;
        let wanted: Vec<_> = wanted
            .into_iter()
            .map(|one| (one.0.to_owned(), one.1, one.2, one.3.to_owned()))
            .collect();
        assert_eq!(found(&answer), wanted, "{said}");
        assert_eq!(answer["truncated"], false);
    }
    let said = json!({"query": "wor(", "regex": true});
    let no = client.refused("env.search", said).await;
    assert!(no.to_lowercase().contains(UNCLOSED), "{no}");
    for (path, wanted) in [
        (
            "sub",
            json!([{"path": "sub/b:c.txt", "line": 1, "text": "a needle"}]),
        ),
        (
            "notes.txt",
            json!([{"path": "notes.txt", "line": 2, "text": "the Needle: 1:2"}]),
        ),
    ] {
        let said = json!({"env": "repo", "pattern": "[nN]e+dle", "path": path});
        assert_eq!(client.outside("grep", said).await["matches"], wanted);
    }
}

/// A shell that reads the first half of a file's line, a byte at a time as any does what comes by a
/// pipe: however busy the machine is, this is how long that takes there.
struct Shell([std::process::Child; 2]);

impl Shell {
    fn reads(at: &Path) -> Self {
        use std::process::{Command, Stdio};

        let half = std::fs::metadata(at).unwrap().len() / 2;
        let mut gives = Command::new("head");
        let gives = gives.args(["-c", &half.to_string()]).arg(at);
        let mut gives = gives.stdout(Stdio::piped()).spawn().unwrap();
        let mut reads = Command::new("/bin/sh");
        let reads = reads.args(["-c", "IFS= read -r line; exit 0"]);
        let reads = reads.stdin(gives.stdout.take().unwrap());
        Self([reads.spawn().unwrap(), gives])
    }

    fn is_done(&mut self) -> bool {
        self.0[0].try_wait().unwrap().is_some()
    }
}

impl Drop for Shell {
    fn drop(&mut self) {
        for one in &mut self.0 {
            let _ = one.kill();
            let _ = one.wait();
        }
    }
}

/// What it finds in a line of megabytes, as a bundle for the web is one of, is told as soon: no shell
/// reads that line on its way.
#[tokio::test]
async fn a_long_line_is_told_at_once_by_a_grep_of_short_options() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    put(
        &work,
        "a/app.js",
        format!("needle {}\n", "x".repeat(24 << 20)),
    );
    put(&work, "b.txt", "one\na needle\n");
    let tools = root.path().join("tools");
    let machine = of_short_options(&work, &tools);
    let (_doing, client) = going(machine).await;
    let mut shell = Shell::reads(&work.join("a/app.js"));
    let answer = client.asks("env.search", json!({"query": "needle"})).await;
    assert!(!shell.is_done(), "a shell reads half of the line meanwhile");
    let text = format!("needle {}", "x".repeat(993));
    let wanted = [
        ("a/app.js".to_owned(), 1, 1, text),
        ("b.txt".to_owned(), 2, 3, "a needle".to_owned()),
    ];
    assert_eq!(found(&answer), wanted);
    let asks = json!({"env": "repo", "pattern": "needle"});
    let mut shell = Shell::reads(&work.join("a/app.js"));
    let answer = client.outside("grep", asks).await;
    assert!(!shell.is_done(), "a shell reads half of the line meanwhile");
    let mut lines = answer["matches"].as_array().unwrap().clone();
    lines.sort_by_key(|one| one["path"].to_string());
    assert_eq!(
        json!(lines),
        json!([
            {"path": "a/app.js", "line": 1, "text": format!("needle {}", "x".repeat(393))},
            {"path": "b.txt", "line": 2, "text": "a needle"},
        ])
    );
}

/// One that finds nothing has found nothing, whatever it says of files it could not read.
#[tokio::test]
async fn a_grep_that_finds_nothing_is_no_refusal() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    put(&work, "a.txt", "one\n");
    let tools = root.path().join("tools");
    let machine = bare(&work, &tools, TOOLS);
    stands_in(&tools, "grep", "echo 'grep: b: it went' >&2; exit 1");
    let (_doing, client) = going(machine).await;
    let said = json!({"env": "repo", "pattern": "x"});
    let said = client.outside("grep", said).await;
    assert_eq!(said, json!({"ok": true, "matches": [], "more": false}));
    let said = client.asks("env.search", json!({"query": "x"})).await;
    assert_eq!(said, json!({"matches": [], "truncated": false}));
}
