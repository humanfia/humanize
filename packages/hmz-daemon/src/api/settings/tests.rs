use serde_json::Value;

use super::remembered::agent;
use super::{budget, refs};
use crate::seam::money;

fn golden(name: &str) -> Vec<Value> {
    let mut golden: Value = serde_json::from_str(include_str!("golden.json")).unwrap();
    let Value::Array(all) = golden[name].take() else {
        panic!("no {name}")
    };
    assert!(all.len() >= 90, "{name}");
    all
}

/// A flow is kept under a path or an id alone; any other text is refused, and a
/// refusal shows nothing that signs in to a host.
#[test]
fn a_flow_is_kept_under_a_path_or_an_id() {
    for said in [
        "./goal",
        "/c#/goal:main",
        "~/x:b",
        "github.com/o/r/dir@v1:main",
        "h.test/r//d@v2",
    ] {
        assert_eq!(refs::check(said), Ok(()), "{said}");
    }
    for said in [
        "goal",
        "@theirs/goal",
        "git+https://h.test/r",
        ":main",
        "",
        "goal#1",
    ] {
        assert!(refs::check(said).is_err(), "{said}");
    }
    for said in [
        "https://me:TOKEN@h.test/r#x",
        "git+https://me:TOKEN@h.test/r",
        "git+ftp://me:TOKEN#x@h.test/r",
        "https://me:TOKEN@h.test:",
    ] {
        let why = refs::check(said).unwrap_err();
        assert!(!why.contains("TOKEN"), "{why}");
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
