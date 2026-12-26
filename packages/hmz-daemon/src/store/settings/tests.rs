use serde_json::Value;

use super::fixed::{closest, respelled};

/// What the Python daemon made of the same words.
#[test]
fn slips_are_fixed_as_they_were() {
    let golden: Value = serde_json::from_str(include_str!("golden.json")).unwrap();
    let saved = |driver: &str, name: &str| {
        [("ssh", "gpu"), ("docker", "local"), ("slurm", "a.b")].contains(&(driver, name))
    };
    for case in golden["respelled"].as_array().unwrap() {
        let said = case[0].as_str().unwrap();
        assert_eq!(respelled(said, &saved), case[1], "{said:?}");
    }
    for case in golden["closest"].as_array().unwrap() {
        let said = case[0].as_str().unwrap();
        let close = closest(said, &["command", "hosts", "state"]);
        assert_eq!(close, case[1].as_str(), "{said:?}");
    }
}
