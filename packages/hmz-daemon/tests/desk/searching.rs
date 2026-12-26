//! Files found by name and by what they hold, whatever the machine searches with.

use hmz_daemon::seam::env::Ran;
use std::path::Path;

use serde_json::{Value, json};

use crate::machine::Machine;
use crate::running::going;
use crate::{TOOLS, b64, bare, git, put, repository};

fn found(said: &Value) -> Vec<(String, u64, u64, String)> {
    let text = |one: &Value, name: &str| one[name].as_str().unwrap().to_owned();
    let number = |one: &Value, name: &str| one[name].as_u64().unwrap();
    let matches = said["matches"].as_array().unwrap().iter();
    let mut found: Vec<_> = matches
        .map(|one| {
            (
                text(one, "path"),
                number(one, "line"),
                number(one, "column"),
                text(one, "text"),
            )
        })
        .collect();
    found.sort();
    found
}

/// `env.find` lists what git tracks or could, or everything but `.git` and `node_modules`, and
/// `env.search` reads those, whatever the machine searches with.
#[tokio::test]
async fn what_is_found_is_what_is_searched() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    for name in [
        ".env",
        "a:12:b.txt",
        "sub/b:c.txt",
        "node_modules/dep.js",
        "é ü",
        "-dash",
    ] {
        put(&work, name, "one\ntwo\nthe Néedle: 1:2\r\n");
    }
    put(&work, "picture", b"\0N\xc3\xa9edle\n");
    put(&work, "ignored", "Néedle\n");
    for (git_is_there, tools) in [(false, TOOLS), (true, TOOLS)] {
        if git_is_there {
            repository(&work);
            put(&work, ".gitignore", "ignored\n");
        }
        let machine = bare(
            &work,
            &root.path().join(format!("tools{git_is_there}")),
            tools,
        );
        let (_doing, client) = going(machine).await;
        let listed = client.asks("env.find", json!({})).await;
        assert_eq!(listed["truncated"], false);
        let mut paths: Vec<_> = listed["paths"]
            .as_array()
            .unwrap()
            .iter()
            .map(|one| one.as_str().unwrap())
            .collect();
        paths.sort_unstable();
        let mut wanted = vec![
            "-dash",
            ".env",
            "a:12:b.txt",
            "picture",
            "sub/b:c.txt",
            "é ü",
        ];
        wanted.extend(if git_is_there {
            [".gitignore", "node_modules/dep.js"].as_slice()
        } else {
            &["ignored"]
        });
        wanted.sort_unstable();
        assert_eq!(paths, wanted);
        let some = client.asks("env.find", json!({"limit": 2})).await;
        assert_eq!(
            (some["paths"].as_array().unwrap().len(), &some["truncated"]),
            (2, &json!(true))
        );

        let said = client.asks("env.search", json!({"query": "néedle"})).await;
        let mut held: Vec<&str> = wanted
            .iter()
            .copied()
            .filter(|one| !matches!(*one, "picture" | ".gitignore" | "ignored"))
            .collect();
        held.sort_unstable();
        let mut lines = found(&said);
        if !git_is_there {
            assert_eq!(lines.pop().unwrap().0, "é ü");
            held.pop();
            assert!(
                lines
                    .iter()
                    .any(|one| one.0 == "ignored" && one.1 == 1 && one.2 == 1)
            );
            lines.retain(|one| one.0 != "ignored");
        }
        assert_eq!(
            lines.iter().map(|one| one.0.as_str()).collect::<Vec<_>>(),
            held
        );
        for (_, line, column, text) in &lines {
            assert_eq!((*line, *column, text.as_str()), (3, 5, "the Néedle: 1:2"));
        }
        let exact = client
            .asks("env.search", json!({"query": "néedle", "case": true}))
            .await;
        assert_eq!(exact, json!({"matches": [], "truncated": false}));
        let regex = json!({"query": "N.+dle: [0-9]", "regex": true, "case": true, "glob": "*.txt"});
        let said = client.asks("env.search", regex).await;
        assert_eq!(
            found(&said)
                .iter()
                .map(|one| one.0.as_str())
                .collect::<Vec<_>>(),
            ["a:12:b.txt", "sub/b:c.txt"]
        );
        let said = client
            .asks("env.search", json!({"query": "t", "limit": 1}))
            .await;
        assert_eq!((found(&said).len(), &said["truncated"]), (1, &json!(true)));
        let no = client
            .refused("env.search", json!({"query": "wor(", "regex": true}))
            .await;
        assert!(no.to_lowercase().contains("unmatched"), "{no}");
    }
    let (_doing, client) = going(Machine::at(&work)).await;
    let no = client.refused("env.search", json!({"query": ""})).await;
    assert_eq!(no, "what to search for is said");
}

/// `rg` is told which files `env.find` lists, and its JSON is read, bytes that are no text too.
#[tokio::test]
async fn a_search_with_rg_is_told_the_same_files() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let tools = root.path().join("tools");
    let told = root.path().join("told");
    let machine = bare(&work, &tools, TOOLS);
    let said = put(
        &tools,
        "rg",
        format!(
            "#!/bin/sh\nprintf '%s\\n' \"$@\" >>'{}'\ncase \" $* \" in\n  \
             *' --files-with-matches '*) printf '%s\\0' ./gen/c.py ./a.py ./d/-b.py ;;\nesac\n",
            told.display()
        ),
    );
    let mode = std::os::unix::fs::PermissionsExt::from_mode(0o755);
    std::fs::set_permissions(said, mode).unwrap();
    let (doing, client) = going(machine).await;
    let asked = json!({"query": "print", "glob": "*.py"});
    client.asks("env.search", asked.clone()).await;
    let args = || {
        let args = std::fs::read_to_string(&told).unwrap();
        std::fs::remove_file(&told).unwrap();
        args
    };
    let outside = args();
    let outside: Vec<&str> = outside.lines().collect();
    for one in [
        "--json",
        "--hidden",
        "--fixed-strings",
        "--ignore-case",
        "!.git",
        "--no-ignore",
        "!node_modules",
        "*.py",
    ] {
        assert!(outside.contains(&one), "{one} in {outside:?}");
    }
    // In a repository, what its glob finds is said by git to be ignored or not.
    repository(&work);
    for name in [".gitignore", "a.py", "d/-b.py", "gen/c.py", "d.txt"] {
        put(&work, name, "gen/\n");
    }
    client.asks("env.search", asked.clone()).await;
    let inside = args();
    assert!(!inside.contains("--no-ignore\n"), "{inside}");
    assert!(inside.contains("--no-ignore-dot\n"), "{inside}");
    let walks = "--glob\n*.py\n--glob\n!.git\n--\n.\n";
    assert!(inside.contains(walks), "{inside}");
    assert!(
        inside.ends_with("--json\n--\na.py\nd/-b.py\n/dev/null\n"),
        "{inside}"
    );
    client.asks("env.search", json!({"query": "print"})).await;
    let args = args();
    assert!(args.ends_with("--glob\n!.git\n--\n.\n"), "{args}");

    let lines = [
        json!({"type": "begin", "data": {"path": {"text": "./src/main.py"}}}),
        json!({"type": "match", "data": {
            "path": {"text": "./src/main.py"}, "lines": {"text": "é print(1)\u{2028}\r\n"},
            "line_number": 3, "submatches": [{"start": 3, "end": 8}],
        }}),
        json!({"type": "match", "data": {
            "path": {"bytes": b64(b"odd\xff")}, "lines": {"bytes": b64(b"print\xff\n")},
            "line_number": 1, "submatches": [{"start": 0, "end": 5}],
        }}),
        json!({"type": "end", "data": {"path": {"text": "odd"}, "binary_offset": null}}),
        // A binary it was given by name is searched all the same.
        json!({"type": "begin", "data": {"path": {"text": "picture"}}}),
        json!({"type": "match", "data": {
            "path": {"text": "picture"}, "lines": {"text": "print\n"}, "line_number": 1,
            "submatches": [{"start": 0, "end": 5}],
        }}),
        json!({"type": "end", "data": {"path": {"text": "picture"}, "binary_offset": 7}}),
    ];
    let lines: Vec<String> = lines.iter().map(Value::to_string).collect();
    let answers = |status, stdout: String, stderr: &str| {
        let ran = Ran {
            status,
            stdout,
            stderr: stderr.to_owned(),
        };
        *doing.machine(0).answers.lock().unwrap() = Some(ran);
    };
    answers(0, format!("rg\n{}\n", lines.join("\n")), "");
    let said = client.asks("env.search", asked.clone()).await;
    assert_eq!(
        said["matches"],
        json!([
            {"path": "src/main.py", "line": 3, "column": 3, "text": "é print(1)\u{2028}"},
            {"path": "odd\u{fffd}", "line": 1, "column": 1, "text": "print\u{fffd}"},
        ])
    );
    for (err, why) in [
        (
            "rg: regex parse error:\n    (\n    ^\nerror: unclosed group\n",
            "error: unclosed group",
        ),
        (
            "rg: no\nerror: look-around is not supported\n\nConsider --pcre2.\n",
            "error: look-around is not supported",
        ),
        ("", "the search failed"),
    ] {
        answers(2, "rg\n".to_owned(), err);
        assert_eq!(client.refused("env.search", asked.clone()).await, why);
    }
}

/// A machine with the `rg` of this one's PATH, or None where there is none.
fn with_rg(work: &Path, tools: &Path) -> Option<Machine> {
    let path = std::env::var_os("PATH")?;
    let rg = std::env::split_paths(&path).map(|dir| dir.join("rg"));
    let Some(rg) = rg.into_iter().find(|one| one.is_file()) else {
        eprintln!("skipped: no rg on PATH");
        return None;
    };
    let machine = bare(work, tools, TOOLS);
    std::os::unix::fs::symlink(rg, tools.join("rg")).unwrap();
    Some(machine)
}

/// What a glob finds in a repository is what `rg` 14.1.1 found for the script this one stands in
/// for, less what git ignores, which a glob of rg's own brings back.
#[tokio::test]
async fn a_glob_is_read_by_a_real_rg() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let Some(machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    repository(&work);
    let every = [
        "-d.ts",
        ".hid.ts",
        "a.ts",
        "lib/main.rs",
        "main.rs",
        "readme.md",
        "src/b.tsx",
        "src/deep/c.ts",
        "src/top.ts",
        "z.dat",
    ];
    for name in every.iter().chain(&["gen/made.ts", "e.out.ts"]) {
        put(&work, name, "a needle\n");
    }
    put(&work, ".gitignore", "gen/\n*.out.ts\n");
    put(
        &work,
        "bin.dat",
        format!("\0\n{}", "a needle\n".repeat(20_000)),
    );
    std::os::unix::fs::symlink("a.ts", work.join("link.ts")).unwrap();
    git(&work, &["add", "a.ts", "bin.dat", "main.rs"]);
    git(&work, &["commit", "-qm", "some"]);
    let (_doing, client) = going(machine).await;
    let but = |gone: &str| every.into_iter().filter(|one| *one != gone).collect();
    for (glob, held) in [
        ("", every.to_vec()),
        ("*", every.to_vec()),
        ("!*.md", but("readme.md")),
        (
            "*.{ts,tsx}",
            vec![
                "-d.ts",
                ".hid.ts",
                "a.ts",
                "src/b.tsx",
                "src/deep/c.ts",
                "src/top.ts",
            ],
        ),
        ("**/*.rs", vec!["lib/main.rs", "main.rs"]),
        ("main.rs", vec!["lib/main.rs", "main.rs"]),
        ("/main.rs", vec!["main.rs"]),
        ("src/*.ts", vec!["src/top.ts"]),
        ("src/**/*.ts", vec!["src/deep/c.ts", "src/top.ts"]),
        ("src", vec![]),
        ("*.none", vec![]),
        // The binary has more matching lines than are read of rg for so few.
        ("*.dat", vec!["z.dat"]),
    ] {
        let said = json!({"query": "needle", "glob": glob, "limit": 10});
        let said = client.asks("env.search", said).await;
        let mut paths: Vec<String> = found(&said).into_iter().map(|one| one.0).collect();
        paths.sort();
        assert_eq!(paths, held, "{glob}");
        assert_eq!(said["truncated"], false, "{glob}");
    }
    let bad = json!({"query": "needle", "glob": "["});
    let no = client.refused("env.search", bad).await;
    assert!(no.contains("error parsing glob '['"), "{no}");
}

/// A file in conflict is one file, though git lists it once for each of its sides.
#[tokio::test]
async fn a_file_in_conflict_is_searched_once() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let Some(machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    repository(&work);
    for branch in ["base", "ours", "theirs"] {
        put(&work, "a.txt", format!("{branch}\n"));
        git(&work, &["add", "."]);
        git(&work, &["commit", "-qm", branch]);
        git(&work, &["branch", branch]);
    }
    git(&work, &["read-tree", "ours"]);
    git(&work, &["read-tree", "-i", "-m", "base", "ours", "theirs"]);
    put(&work, "a.txt", "a needle\n");
    assert_eq!(git(&work, &["ls-files", "-u"]).lines().count(), 3);
    let (_doing, client) = going(machine).await;
    let said = json!({"query": "needle", "glob": "*.txt"});
    let said = client.asks("env.search", said).await;
    assert_eq!(found(&said).len(), 1, "{said}");
}

/// A line is cut at 1000 characters.
#[tokio::test]
async fn a_long_line_is_cut() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    put(&work, "a", format!("{}needle", "é".repeat(1500)));
    let (_doing, client) = going(bare(&work, &root.path().join("tools"), TOOLS)).await;
    let said = client.asks("env.search", json!({"query": "needle"})).await;
    assert_eq!(said["matches"][0]["text"], "é".repeat(1000));
    assert_eq!(said["matches"][0]["column"], 1501);
}

/// One with files and no shell is walked a directory at a time, and searched by nobody.
#[tokio::test]
async fn an_environment_with_no_shell_is_walked() {
    let root = tempfile::tempdir().unwrap();
    for name in ["a", "d/b", "d/e/c", ".git/x", "node_modules/y"] {
        put(root.path(), name, "");
    }
    let mut machine = Machine::at(root.path());
    machine.serves = vec!["FilesEnvMixin"];
    let (doing, client) = going(machine).await;
    let said = client.asks("env.find", json!({})).await;
    assert_eq!(
        said,
        json!({"paths": ["a", "d/b", "d/e/c"], "truncated": false})
    );
    let said = client.asks("env.find", json!({"limit": 1})).await;
    assert_eq!(said, json!({"paths": ["a"], "truncated": true}));
    let no = client.refused("env.search", json!({"query": "x"})).await;
    assert_eq!(no, "repo: this environment has no files.");
    assert!(doing.machine(0).ran.lock().unwrap().is_empty());
}
