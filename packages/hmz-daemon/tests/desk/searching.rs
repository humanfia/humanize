//! Files found by name and by what they hold, whatever the machine searches with.

use hmz_daemon::seam::env::Ran;
use std::os::unix::ffi::OsStrExt;
use std::path::Path;
use std::time::Duration;

use serde_json::{Value, json};

use crate::machine::Machine;
use crate::running::going;
use crate::{TOOLS, UNCLOSED, b64, bare, git, hostile, put, repository};

pub fn found(said: &Value) -> Vec<(String, u64, u64, String)> {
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
        assert!(no.to_lowercase().contains(UNCLOSED), "{no}");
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
            "#!/bin/sh\n\
             case \" $* \" in *' --invert-match '*) exit ;; *' --files '*|*' --text '*) exec cat ;; esac\n\
             {{ [ -z \"$RIPGREP_CONFIG_PATH\" ] || cat \"$RIPGREP_CONFIG_PATH\"\n\
             printf '%s\\n' \"$@\"; }} >>'{}'\n",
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
        "--no-follow",
        "--fixed-strings",
        "--ignore-case",
        "!.git",
        "--no-ignore",
        "!node_modules",
        "*.py",
    ] {
        assert!(outside.contains(&one), "{one} in {outside:?}");
    }
    // In a repository, what its glob brings back is left out again: what git ignores, by name.
    repository(&work);
    for name in [
        ".gitignore",
        "a.py",
        "d/-b.py",
        "gen/c.py",
        "d.txt",
        "d/e.log",
    ] {
        put(&work, name, "gen/\n*.log\n");
    }
    client.asks("env.search", asked.clone()).await;
    let inside = args();
    assert!(!inside.contains("--no-ignore\n"), "{inside}");
    assert!(inside.contains("--no-ignore-dot\n"), "{inside}");
    assert!(inside.contains("--no-follow\n"), "{inside}");
    assert!(inside.contains("--glob\n*.py\n--\n/dev/null\n"), "{inside}");
    let names = "--glob=*.py\n--glob=!/d/e.log\n--glob=!/gen/\n";
    let (_, walk) = inside.split_once(names).expect(&inside);
    assert!(walk.contains("--json\n"), "{inside}");
    assert!(walk.ends_with("--glob\n!.git\n--\n.\n"), "{inside}");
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

/// What the user's settings of rg ask for changes nothing of what is searched, with a glob or without
/// one, in a repository or outside one.
#[tokio::test]
async fn a_search_heeds_no_settings_of_rg() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    put(&work, "b.txt", "needle\nhay\n");
    put(&work, "deep/er/a.js", "needle\n");
    let Some(mut machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    let settings = root.path().join("settings");
    let named = settings.to_string_lossy().into_owned();
    machine.env.push(("RIPGREP_CONFIG_PATH".to_owned(), named));
    let (_doing, client) = going(machine).await;
    for is_git in [false, true] {
        if is_git {
            repository(&work);
            put(&work, ".gitignore", "dist/\n*.log\n");
            put(&work, "dist/gen.js", "needle\n");
            put(&work, "ignored.log", "needle\n");
        }
        for one in [
            "--no-ignore",
            "--no-ignore-vcs",
            "-uu",
            "--glob=!*.txt",
            "--max-depth=1",
            "--invert-match",
            "--no-such-setting",
        ] {
            std::fs::write(&settings, format!("{one}\n")).unwrap();
            for asked in [
                json!({"query": "needle"}),
                json!({"query": "needle", "glob": "*"}),
            ] {
                let said = client.asks("env.search", asked.clone()).await;
                let lines = found(&said);
                let lines: Vec<_> = lines.iter().map(|one| (one.0.as_str(), one.1)).collect();
                let case = format!("{one}, {asked}, in a repository: {is_git}");
                assert_eq!(lines, [("b.txt", 1), ("deep/er/a.js", 1)], "{case}");
            }
        }
    }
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
    let bad = json!({"query": "needle(", "regex": true});
    let no = client.refused("env.search", bad).await;
    assert!(no.contains("unclosed group"), "{no}");
    let bad = json!({"query": "needle", "glob": "["});
    let no = client.refused("env.search", bad).await;
    assert!(no.contains("error parsing glob '['"), "{no}");
}

/// REQ-DAEMON-063: `env.search` answers matches in no file git ignores, be a glob given that fits
/// it, and be its name not UTF-8; on a machine with ripgrep, which a glob has find them, and on
/// one without.
#[tokio::test]
async fn req_daemon_063_a_glob_brings_back_no_ignored_file() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    repository(&work);
    // `rg` brings back an ignored directory only for a glob that fits the directory itself.
    put(&work, ".gitignore", "dist/\nodd*.js\n*.out.js\n");
    for name in [
        "src/a.js",
        "src/b.txt",
        "src/a.out.js",
        "dist/a.js",
        "dist/b.txt",
    ] {
        put(&work, name, "a needle\n");
    }
    // A name a Mac's file system does not take.
    if cfg!(target_os = "linux") {
        let odd = std::ffi::OsStr::from_bytes(b"odd\xff.js");
        std::fs::write(work.join(odd), "a needle, and one more thing\n").unwrap();
    }
    let without = bare(&work, &root.path().join("none"), TOOLS);
    let with = with_rg(&work, &root.path().join("tools"));
    for machine in [Some(without), with].into_iter().flatten() {
        let (_doing, client) = going(machine).await;
        let mut every = Vec::new();
        for glob in ["*.js", "**/*.js", "dist/*", "*", ""] {
            let asked = json!({"query": "needle", "glob": glob});
            let said = client.asks("env.search", asked).await;
            let paths = found(&said).into_iter().map(|one| one.0);
            every.push((glob, paths.collect::<Vec<_>>().join(" ")));
        }
        let held = [
            ("*.js", "src/a.js"),
            ("**/*.js", "src/a.js"),
            ("dist/*", ""),
            ("*", "src/a.js src/b.txt"),
            ("", "src/a.js src/b.txt"),
        ];
        assert_eq!(every, held.map(|(glob, paths)| (glob, paths.to_owned())));
        let asked = json!({"query": "one more thing", "glob": "*.js"});
        let said = client.asks("env.search", asked).await;
        assert_eq!(said["matches"], json!([]));
    }
}

/// A file in conflict is one file, though git lists it once for each of its sides.
#[tokio::test]
async fn a_file_in_conflict_is_searched_once() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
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
    let (_doing, client) = going(Machine::at(&work)).await;
    let listed = client.asks("env.find", json!({})).await;
    assert_eq!(listed["paths"], json!(["a.txt"]));
    let Some(machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    let (_doing, client) = going(machine).await;
    let said = json!({"query": "needle", "glob": "*.txt"});
    let said = client.asks("env.search", said).await;
    assert_eq!(found(&said).len(), 1, "{said}");
}

/// The same of one that git lists last of as many files as are easily asked about at once.
#[tokio::test]
async fn a_file_in_conflict_is_searched_once_among_many() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let Some(machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    repository(&work);
    for at in 0..499 {
        put(&work, &format!("a{at}.txt"), "a needle\n");
    }
    for branch in ["base", "ours", "theirs"] {
        put(&work, "z.txt", format!("{branch}\n"));
        git(&work, &["add", "."]);
        git(&work, &["commit", "-qm", branch]);
        git(&work, &["branch", branch]);
    }
    git(&work, &["read-tree", "ours"]);
    git(&work, &["read-tree", "-i", "-m", "base", "ours", "theirs"]);
    put(&work, "z.txt", "a needle\n");
    let (_doing, client) = going(machine).await;
    let said = json!({"query": "needle", "glob": "*.txt"});
    let said = client.asks("env.search", said).await;
    let found = found(&said);
    assert_eq!(found.iter().filter(|one| one.0 == "z.txt").count(), 1);
    assert_eq!(found.len(), 500);
}

/// What is in a submodule, or in a repository git was never told of, is found with a glob as it
/// is without one.
#[tokio::test]
async fn a_glob_finds_what_is_in_a_repository_within() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let Some(machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    repository(&work);
    put(&work, "a.ts", "a needle\n");
    for name in ["sub", "nested"] {
        let within = work.join(name);
        put(&within, "deep/b.ts", "a needle\n");
        repository(&within);
        git(&within, &["add", "."]);
        git(&within, &["commit", "-qm", "some"]);
    }
    git(&work, &["add", "a.ts", "sub"]);
    assert!(git(&work, &["ls-files", "-s", "sub"]).starts_with("160000 "));
    let (_doing, client) = going(machine).await;
    for glob in ["", "*.ts", "**/*.ts", "!*.md"] {
        let said = json!({"query": "needle", "glob": glob});
        let said = client.asks("env.search", said).await;
        let paths: Vec<String> = found(&said).into_iter().map(|one| one.0).collect();
        assert_eq!(
            paths,
            ["a.ts", "nested/deep/b.ts", "sub/deep/b.ts"],
            "{glob}"
        );
    }
}

/// What such a repository ignores itself is left out too, and what it does not is not.
#[tokio::test]
async fn a_glob_leaves_out_what_a_repository_within_ignores() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let Some(machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    repository(&work);
    put(&work, ".gitignore", "gone/\n");
    for name in ["sub", "a [b]", "a [b]/new\nline", "gone/in"] {
        let within = work.join(name);
        for name in ["a.ts", "b.log.ts", "node_modules/x/c.ts", "deep/node.ts"] {
            put(&within, name, "a needle\n");
        }
        put(&within, ".gitignore", "node_modules/\n*.log.ts\n");
        repository(&within);
    }
    let within = work.join("sub");
    git(&within, &["add", "."]);
    git(&within, &["commit", "-qm", "some"]);
    git(&work, &["add", "sub"]);
    put(&work, "b.log.ts", "a needle\n");
    let (_doing, client) = going(machine).await;
    for glob in ["", "*", "*.ts", "**/*.ts", "!*.md"] {
        let said = json!({"query": "needle", "glob": glob});
        let said = client.asks("env.search", said).await;
        let paths: Vec<String> = found(&said).into_iter().map(|one| one.0).collect();
        let held = [
            "a [b]/a.ts",
            "a [b]/deep/node.ts",
            "a [b]/new\nline/a.ts",
            "a [b]/new\nline/deep/node.ts",
            "b.log.ts",
            "sub/a.ts",
            "sub/deep/node.ts",
        ];
        assert_eq!(paths, held, "{glob}");
    }
}

/// Of many repositories within, each is asked what it ignores: several at a time, as one after
/// another takes long, and no more than eight, as each is a few processes. What they say is not
/// mixed up, though each names something longer than a pipe holds.
#[tokio::test]
async fn many_repositories_within_each_say_what_they_ignore() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let tools = root.path().join("tools");
    let Some(machine) = with_rg(&work, &tools) else {
        return;
    };
    repository(&work);
    for n in 0..20 {
        let within = work.join(format!("got{n:02}"));
        put(&within, "kept.ts", "a needle\n");
        put(&within, ".gitignore", "*.log.ts\n");
        for one in 0..30 {
            put(&within, &format!("{one}.log.ts"), "a needle\n");
        }
        git(&within, &["init", "-q"]);
    }
    let asked = root.path().join("asked");
    let script = format!(
        "case $* in *ls-files*) ;; *) exec /usr/bin/git \"$@\" ;; esac
echo begins >>'{asked}'
sleep 0.2
printf '%070000d\\0' 0
/usr/bin/git \"$@\"
echo ends >>'{asked}'",
        asked = asked.display()
    );
    stands_in(&tools, "git", &script);
    std::os::unix::fs::symlink("/bin/sleep", tools.join("sleep")).unwrap();
    let (_doing, client) = going(machine).await;
    let said = json!({"query": "needle", "glob": "*.ts"});
    let said = client.asks("env.search", said).await;
    let mut paths: Vec<String> = found(&said).into_iter().map(|one| one.0).collect();
    paths.sort();
    let kept: Vec<String> = (0..20).map(|n| format!("got{n:02}/kept.ts")).collect();
    assert_eq!(paths, kept);
    let asked = std::fs::read_to_string(asked).unwrap();
    let (mut going, mut most) = (0, 0);
    for one in asked.lines() {
        going += if one == "begins" { 1 } else { -1 };
        most = most.max(going);
    }
    assert_eq!(asked.lines().count(), 2 * 21, "{asked}");
    assert!((2..=8).contains(&most), "{most} at once");
}

/// Whoever wrote a repository within has nothing run by a search, though it is asked what it
/// ignores.
#[tokio::test]
async fn a_repository_within_has_nothing_run() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let Some(machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    repository(&work);
    let within = work.join("got");
    put(&within, "a.ts", "a needle\n");
    put(&within, "b.log.ts", "a needle\n");
    put(&within, ".gitignore", "*.log.ts\n");
    put(&within, ".gitattributes", "* diff=x\n");
    repository(&within);
    git(&within, &["add", "."]);
    git(&within, &["commit", "-qm", "some"]);
    let mark = hostile(&within, root.path());
    let (_doing, client) = going(machine).await;
    for glob in ["", "*", "*.ts", "!*.md"] {
        let said = json!({"query": "needle", "glob": glob});
        let said = client.asks("env.search", said).await;
        let paths: Vec<String> = found(&said).into_iter().map(|one| one.0).collect();
        assert_eq!(paths, ["got/a.ts"], "{glob}");
    }
    client.asks("env.find", json!({})).await;
    let ran = std::fs::read_to_string(&mark).unwrap_or_default();
    assert_eq!(ran, "");
}

/// The lines after a glob are none of it, as `rg` reads one.
#[tokio::test]
async fn a_glob_ends_with_its_line() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    put(&work, "a.ts", "a needle\n");
    put(&work, "a.md", "a needle\n");
    let Some(machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    repository(&work);
    let (_doing, client) = going(machine).await;
    for (glob, held) in [
        ("*.ts\n", vec!["a.ts"]),
        ("*.ts\n\n", vec!["a.ts"]),
        ("\n", vec!["a.md", "a.ts"]),
        ("\n*.ts", vec![]),
    ] {
        let said = json!({"query": "needle", "glob": glob});
        let said = client.asks("env.search", said).await;
        let paths: Vec<String> = found(&said).into_iter().map(|one| one.0).collect();
        assert_eq!(paths, held, "{glob:?}");
    }
}

/// What git ignores is left out by its name to the letter, whatever is in it.
#[tokio::test]
async fn an_ignored_name_is_no_pattern() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let Some(machine) = with_rg(&work, &root.path().join("tools")) else {
        return;
    };
    repository(&work);
    let left = [
        "日志",
        "q?",
        "s*",
        "[a]",
        "{b,c}",
        "end ",
        "tab\t",
        "new\nline",
        "back\\",
        "!no",
        "#no",
        "d/in",
        "back\\ ",
        "wide\u{3000}",
        "\u{a0}",
    ];
    for name in left {
        put(&work, name, "a needle\n");
    }
    let ignored = git(&work, &["ls-files", "-z", "-o"]);
    let ignored = ignored.split_terminator('\0').map(|one| {
        let escaped = one.chars().map(|one| match one {
            '\n' => "?".to_owned(),
            one if one.is_alphanumeric() || one == '/' => one.to_string(),
            one => format!("\\{one}"),
        });
        format!("/{}\n", escaped.collect::<String>())
    });
    put(&work, ".git/info/exclude", ignored.collect::<String>());
    let kept = ["a", "b", "d/on", "end", "in", "no", "qa", "sa", "文档"];
    for name in kept {
        put(&work, name, "a needle\n");
    }
    let (_doing, client) = going(machine).await;
    let said = json!({"query": "needle", "glob": "*"});
    let search = async || {
        let said = client.asks("env.search", said.clone()).await;
        found(&said)
            .into_iter()
            .map(|one| one.0)
            .collect::<Vec<_>>()
    };
    assert_eq!(search().await, kept);
    // One whose name is no text does not bring the others back.
    let odd = std::os::unix::ffi::OsStrExt::from_bytes(b"odd\xff.log");
    let odd: &std::ffi::OsStr = odd;
    if std::fs::write(work.join(odd), "a needle\n").is_err() {
        return; // This file system takes no such name.
    }
    let exclude = std::fs::read_to_string(work.join(".git/info/exclude")).unwrap();
    put(&work, ".git/info/exclude", format!("{exclude}*.log\n"));
    assert_eq!(search().await, kept);
}

/// A program that stands in for one of a machine's tools.
pub fn stands_in(tools: &Path, name: &str, script: &str) {
    let at = tools.join(name);
    let _ = std::fs::remove_file(&at);
    std::fs::write(&at, format!("#!/bin/sh\n{script}")).unwrap();
    let mode = std::os::unix::fs::PermissionsExt::from_mode(0o755);
    std::fs::set_permissions(at, mode).unwrap();
}

/// A `tr` that ends at a byte that is in no character, as a Mac's does, unless it is told that each
/// byte is one.
pub const TR_OF_CHARACTERS: &str = "PATH=/usr/bin:/bin\n\
    if [ \"$LC_ALL\" = C ]; then exec tr \"$@\"; fi\n\
    iconv -f UTF-8 -t UTF-8 2>/dev/null | tr \"$@\"";

/// A search answers once it has the lines it is asked for, and nothing goes on searching: each
/// tool here prints enough, and then would search on for minutes, finding no more.
#[tokio::test]
async fn a_search_ends_once_it_has_enough() {
    let matched = r#"{"type":"match","data":{"path":{"text":"a.txt"},"lines":{"text":"needle"},"line_number":1,"submatches":[{"start":0,"end":6}]}}"#;
    for (tool, searches, line, is_git, glob) in [
        ("rg", "--json", format!("{matched}\\n"), false, ""),
        ("rg", "--json", format!("{matched}\\n"), true, ""),
        ("rg", "--json", format!("{matched}\\n"), true, "*.txt"),
        (
            "git",
            "-nIz",
            "a.txt\\0001\\0needle\\n".to_owned(),
            true,
            "",
        ),
        (
            "grep",
            "-rnI",
            "a.txt\\0001:needle\\n".to_owned(),
            false,
            "",
        ),
        (
            "find",
            "-exec",
            "a.txt\\0001:needle\\n".to_owned(),
            false,
            "",
        ),
    ] {
        let case = format!("{tool} {is_git} {glob}");
        let root = tempfile::tempdir().unwrap();
        let work = root.path().join("work");
        put(&work, "a.txt", "needle\n");
        if is_git {
            repository(&work);
        }
        let tools = root.path().join("tools");
        let mut machine = bare(&work, &tools, TOOLS);
        let path = format!("{}:/usr/bin:/bin", tools.display());
        let on = root.path().join("on");
        let real = match tool {
            "rg" => {
                "case \" $* \" in *' --files-with-matches '*) printf 'a.txt\\0' ;; esac".to_owned()
            }
            // One whose -r is known to go through no link, whatever is this machine's own.
            "grep" => "[ \"$1\" != --version ] || { echo 'grep (GNU grep) 3.4'; exit; }\n\
                 PATH=/usr/bin:/bin exec grep \"$@\""
                .to_owned(),
            one => format!("PATH=/usr/bin:/bin exec {one} \"$@\""),
        };
        stands_in(
            &tools,
            tool,
            &format!(
                "case \" $* \" in\n*' /dev/null '*) ;;\n*' {searches} '*)\n\
                 echo $$ >'{}'; for i in $(PATH='{path}' seq 200); do printf '{line}'; done\n\
                 PATH='{path}' exec sleep 300 ;;\nesac\n{real}\n",
                on.display()
            ),
        );
        if tool == "find" {
            // As BusyBox's, which knows no long option.
            stands_in(
                &tools,
                "grep",
                "case \"$1\" in --*) exit 2 ;; esac\nexec /usr/bin/grep \"$@\"",
            );
        }
        machine.env.retain(|one| one.0 != "PATH");
        machine
            .env
            .push(("PATH".to_owned(), tools.display().to_string()));
        let (_doing, client) = going(machine).await;
        let said = json!({"query": "needle", "glob": glob, "limit": 2});
        let said = client.asks("env.search", said);
        let said = tokio::time::timeout(Duration::from_secs(20), said).await;
        let said = said.unwrap_or_else(|_| panic!("{case}: it searches on"));
        assert_eq!(
            (found(&said).len(), &said["truncated"]),
            (2, &json!(true)),
            "{case}"
        );
        let pid = std::fs::read_to_string(&on).unwrap();
        let mut rounds = 0;
        let is_there = || {
            let mut asks = std::process::Command::new("sh");
            let asks = asks.args(["-c", "kill -0 \"$0\" 2>/dev/null", pid.trim()]);
            asks.status().unwrap().success()
        };
        while is_there() {
            rounds += 1;
            assert!(rounds < 200, "{case}: {pid} is still there");
            tokio::time::sleep(Duration::from_millis(25)).await;
        }
    }
}

/// However many files a glob finds, git is asked once which are ignored.
#[tokio::test]
async fn git_is_asked_of_a_glob_once() {
    let root = tempfile::tempdir().unwrap();
    let work = root.path().join("work");
    std::fs::create_dir(&work).unwrap();
    let tools = root.path().join("tools");
    let Some(machine) = with_rg(&work, &tools) else {
        return;
    };
    repository(&work);
    for at in 0..1200 {
        put(&work, &format!("{at}.txt"), "a needle\n");
    }
    let asked = root.path().join("asked");
    let script = format!(
        "echo \"$*\" >>'{}'\nexec /usr/bin/git \"$@\"",
        asked.display()
    );
    stands_in(&tools, "git", &script);
    let (_doing, client) = going(machine).await;
    let said = json!({"query": "needle", "glob": "*.txt", "limit": 2000});
    let said = client.asks("env.search", said).await;
    assert_eq!(found(&said).len(), 1200);
    let asked = std::fs::read_to_string(asked).unwrap();
    let lists = asked.lines().filter(|one| one.contains("ls-files"));
    assert_eq!(lists.count(), 1, "{asked}");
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
