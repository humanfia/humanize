//! What a machine is sent is read by the strictest awk there is, a Mac's.

use std::path::Path;
use std::process::{Command, Stdio};

use regex::Regex;

use crate::walking::walk;

/// The scripts of this crate, by their names, and its sources, in which there are more.
fn sources() -> Vec<(String, String)> {
    let top = Path::new(env!("CARGO_MANIFEST_DIR")).join("src");
    let mut found = Vec::new();
    for one in walk(&top) {
        let at = one.unwrap().into_path();
        let ends = at.extension().and_then(|one| one.to_str());
        // Not this one, which has examples of what is refused.
        if matches!(ends, Some("sh" | "rs"))
            && !at.ends_with(Path::new(file!()).file_name().unwrap())
        {
            let named = at.strip_prefix(&top).unwrap().display().to_string();
            found.push((named, std::fs::read_to_string(&at).unwrap()));
        }
    }
    assert!(found.iter().any(|one| one.0 == "envs/rewind.sh"));
    found
}

/// A comparison that is printed as it stands: POSIX has no meaning for it, and a Mac's awk refuses
/// the whole program.
fn compares() -> Regex {
    Regex::new(r#"\bprint +[^("';}\n]*(==|!=|<=|>=|~)"#).unwrap()
}

/// Every awk program that is written down whole, in one pair of quotes.
fn programs(text: &str) -> Vec<&str> {
    let awk = Regex::new(r#"\bawk((?: +-v +\w+="[^"\n]*")*) +(?:\\\n *)?'([^']*)'"#).unwrap();
    let found = awk.captures_iter(text);
    found.map(|one| one.get(2).unwrap().as_str()).collect()
}

#[test]
fn nothing_compared_is_printed_as_it_stands() {
    let refused = compares();
    assert!(refused.is_match(r#"print side == "was" ? $3 : $4"#));
    assert!(!refused.is_match(r#"print (side == "was" ? $3 : $4)"#));
    assert!(!refused.is_match(r#"{ print; next } $1 == "x""#));
    for (named, text) in sources() {
        for (at, line) in text.lines().enumerate() {
            assert!(!refused.is_match(line), "{named}:{}: {line}", at + 1);
        }
    }
}

/// By the one true awk, where it is here: a Mac's own, and what Debian names so.
#[test]
fn every_awk_program_is_read_by_the_one_true_awk() {
    let awk = if cfg!(target_os = "macos") {
        "/usr/bin/awk"
    } else {
        "original-awk"
    };
    let reads = |program: &str| {
        let mut asked = Command::new(awk);
        asked
            .args([program, "/dev/null"])
            .stdin(Stdio::null())
            .output()
    };
    // Where it is not, what is above has to do.
    if reads("{}").is_err() && !cfg!(target_os = "macos") {
        return;
    }
    let mut many = 0;
    for (named, text) in sources() {
        for program in programs(&text) {
            many += 1;
            let said = String::from_utf8(reads(program).unwrap().stderr).unwrap();
            assert!(said.is_empty(), "{named}: {program}\n{said}");
        }
    }
    assert!(many > 20, "{many}");
}

/// By the shell this machine has as its own: a Mac's is an old bash, Debian's is dash.
#[test]
fn every_script_is_read_by_the_shell_here() {
    for (named, text) in sources() {
        if named.ends_with(".sh") {
            let mut asked = Command::new("/bin/sh");
            let said = asked.args(["-n", "-c", &text]).output().unwrap();
            let said = String::from_utf8(said.stderr).unwrap();
            assert!(said.is_empty(), "{named}: {said}");
        }
    }
}
