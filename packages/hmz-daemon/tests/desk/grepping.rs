//! Files searched with a grep that knows little, or says much.

use serde_json::json;

use crate::running::going;
use crate::searching::{found, stands_in};
use crate::{TOOLS, UNCLOSED, bare, put};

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
    let tools = root.path().join("tools");
    let machine = bare(&work, &tools, TOOLS);
    stands_in(
        &tools,
        "grep",
        // It reads no query before it has a line to look for it in.
        "for one do case $one in --) break ;; --*) exit 2 ;; /dev/null) exit 1 ;; esac; done\n\
         PATH=/usr/bin:/bin exec grep \"$@\"",
    );
    let (_doing, client) = going(machine).await;
    let every = [
        ("a:12:b.txt", 2, 1, "needles"),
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
            vec![every[0], every[2], every[3]],
        ),
        (
            json!({"query": "needle", "case": true}),
            vec![every[0], every[1], every[3], every[4]],
        ),
        (
            json!({"query": "n.+dle: [0-9]", "regex": true}),
            vec![every[2]],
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
