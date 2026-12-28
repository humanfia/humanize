//! What tools print, read as the desk written in Python read it: `tests/desk/golden.json`.

use super::*;

fn table(name: &str) -> Vec<Value> {
    let golden: Value = serde_json::from_str(include_str!("../../tests/desk/golden.json")).unwrap();
    let table = golden[0]["tables"][name].as_array().unwrap().clone();
    assert!(!table.is_empty());
    table
}

fn text(said: &Value) -> &str {
    said.as_str().unwrap()
}

#[test]
fn what_a_mixin_serves_is_what_it_did() {
    for one in table("caps") {
        let mixins = one[0]
            .as_array()
            .unwrap()
            .iter()
            .map(|one| text(one).to_owned());
        assert_eq!(json!(caps_of(&mixins.collect())), one[1], "{}", one[0]);
    }
}

#[test]
fn paths_are_written_plainly() {
    for one in table("paths") {
        let whole = named("/work/dir", text(&one[0]));
        assert_eq!(normal(&whole), text(&one[1]), "{}", one[0]);
    }
    assert!(is_under("/a/b", "/a") && is_under("/a", "/a") && is_under("/a", "/"));
    assert!(!is_under("/ab", "/a") && !is_under("/", "/a"));
}

#[test]
fn a_rename_is_found_by_where_it_went() {
    for one in table("renames") {
        for (to, from) in one[1].as_object().unwrap() {
            let found = repository::renamed(text(&one[0]), to);
            assert!(found.is_some(), "{to:?} in {}", one[0]);
            // The last of several was kept, which git never says.
            let count = text(&one[0]).split('\0').filter(|one| one == to).count();
            assert!(
                count > 1 || found == Some(text(from)),
                "{to:?} in {}",
                one[0]
            );
        }
    }
}

#[test]
fn two_sides_are_read_of_whatever_was_printed() {
    for one in table("sides") {
        let sides = repository::sides(text(&one[0])).map(|one| match one {
            repository::Side::Nothing => json!([null, false]),
            repository::Side::TooLarge => json!([null, true]),
            repository::Side::Holds(data) => json!([encoded(data), false]),
        });
        assert_eq!(json!(sides), one[1], "{}", one[0]);
    }
}

#[test]
fn matches_are_read_of_whatever_was_printed() {
    let said =
        |found: Vec<search::Match>| -> Value { found.iter().map(search::Match::said).collect() };
    for one in table("grep") {
        let pattern = search::pattern(text(&one[1]), true, false);
        let found = search::of_grep(text(&one[0]), pattern.as_ref(), 5);
        assert_eq!(said(found), one[2], "{one}");
    }
    for one in table("rg") {
        assert_eq!(said(search::of_rg(text(&one[0]), 5)), one[1], "{}", one[0]);
    }
}
