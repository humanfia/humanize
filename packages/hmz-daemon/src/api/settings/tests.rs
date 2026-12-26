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

/// What the Python daemon made of the same words.
#[test]
fn flows_are_named_as_they_were() {
    for case in golden("refs") {
        let said = case[0].as_str().unwrap();
        assert_eq!(
            refs::check(said).err().as_deref(),
            case[1].as_str(),
            "{said:?}"
        );
        assert_eq!(refs::placed(said), case[2], "{said:?}");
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
