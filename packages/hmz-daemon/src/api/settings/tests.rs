use serde_json::Value;

use super::remembered::agent;
use super::{budget, refs};
use crate::catalog::names::{parted, plain};
use crate::seam::money;

fn golden(name: &str) -> Vec<Value> {
    let mut golden: Value = serde_json::from_str(include_str!("golden.json")).unwrap();
    let Value::Array(all) = golden[name].take() else {
        panic!("no {name}")
    };
    assert!(all.len() >= 90, "{name}");
    all
}

/// What the Python daemon made of the same words, but that it took a repository over a connection
/// nothing protects (REQ-DAEMON-047), and showed what signs in to one.
#[test]
fn flows_are_named_as_they_were() {
    let quotes = regex::Regex::new(r#"'[^']*'|"[^"]*""#).unwrap();
    let mut cut = 0;
    for case in golden("refs") {
        let said = case[0].as_str().unwrap();
        let open = ["http", "git"].iter().find(|scheme| {
            let named = said.trim().strip_prefix("git+");
            named.is_some_and(|url| url.starts_with(&format!("{scheme}:")))
        });
        let why = refs::check(said).err();
        if let Some(scheme) = open {
            let refused = format!(
                "{}: git+{scheme} is refused, as nothing protects it on the way: git+https, \
                 git+ssh or git+file",
                plain(&crate::wire::pyjson::quoted(said.trim()))
            );
            assert_eq!(why, Some(refused));
        } else if parted(said).0.contains('#') {
            // Python ended the URL within what signs it in, and showed what was before that.
            let whole = plain(&crate::wire::pyjson::quoted(said.trim()));
            assert!(case[1].is_string() && why.is_some_and(|why| why.starts_with(&whole)));
            cut += 1;
        } else {
            let shown = |said: &str| {
                let struck = |one: &regex::Captures<'_>| plain(&one[0]);
                quotes.replace_all(said, struck).into_owned()
            };
            assert_eq!(why, case[1].as_str().map(shown), "{said:?}");
        }
        assert_eq!(refs::placed(said), case[2], "{said:?}");
    }
    assert!(cut < 5, "{cut} were");
}

/// Where Python took any `#` for a repository's.
#[test]
fn a_path_is_one_whatever_its_directories_are_called() {
    for said in ["/c#/goal", "./goal#1:main", "~/git+x#/goal", "/a b/@x/goal"] {
        assert_eq!(refs::check(said), Ok(()), "{said}");
        assert!(refs::placed(said), "{said}");
    }
    for said in ["goal#1", "https://example.com/r#goal", "/c#/goal:"] {
        assert!(refs::check(said).is_err(), "{said}");
    }
}

/// What signs in to a repository is not shown of a flow that is no ref.
#[test]
fn a_ref_is_refused_without_what_signs_it_in() {
    for said in [
        "https://me:TOKEN@h.test/r#x",
        "git+http://me:TOKEN@h.test/r",
        "git+ftp://me:TOKEN@h.test/r",
        "git+https://me:TOKEN@h.test/",
        "git+https://me:TOKEN@h.test/r#..",
        "git+https://me:TOKEN#x@h.test/r",
        "git+ftp://me:TOKEN#x@h.test/r",
        "git+https://me:TOKEN/x@h.test/r",
        "git+https://me:x/TOKEN@h.test/r",
        ":https://me:TOKEN@h.test/r",
        "https://me:TOKEN@h.test/r",
        "https://me:TOKEN@h.test/r:x",
        "https://me:TOKEN@h.test:",
    ] {
        let why = refs::check(said).unwrap_err();
        assert!(
            why.contains("***@h.test") && !why.contains("TOKEN"),
            "{why}"
        );
    }
}

#[test]
fn agents_are_read_back_as_they_were() {
    for case in golden("agents") {
        let said = case[0].as_str().unwrap();
        let read = agent(said, &|word| word == "claude");
        assert_eq!(read.as_deref(), case[1].as_str(), "{said:?}");
    }
}

/// What pydantic 2 read of the same durations and budgets, and wrote of them.
#[test]
fn budgets_are_kept_as_they_were() {
    for case in golden("durations") {
        let said = case[0].as_str().unwrap();
        let read = budget::lasting(said).ok().map(money::lasting_micros);
        assert_eq!(read.as_deref(), case[1].as_str(), "{said:?}");
    }
    for case in golden("budgets") {
        let read = budget::kept(case[0].as_object().unwrap());
        let kept = read.map_or(Value::Null, Value::Object);
        assert_eq!(kept, case[1], "{}", case[0]);
    }
}
