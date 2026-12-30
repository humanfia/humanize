//! What the flow API's own Python says of permissions and numbers, said here alike.
//!
//! `python.json` holds pairs of permissions, whether the first covers the second and how it is
//! printed; paths of rules, tidied or refused; and numbers as `format(number, "g")` writes them.

use crate::wire::flow::{Access, Grant, Permission};
use serde_json::{Value, json};

use crate::flow::{budget, permission};

#[test]
fn python_says_the_same() {
    let golden: Value = serde_json::from_str(include_str!("python.json")).unwrap();
    let all = |name: &str| golden[name].as_array().unwrap().clone();
    let read = |said: &Value| {
        let said: Permission = serde_json::from_value(said.clone()).unwrap();
        permission::read(said).unwrap()
    };
    for case in all("covers") {
        let [wide, narrow] = [&case[0], &case[1]].map(read);
        assert_eq!(json!(permission::covers(&wide, &narrow)), case[2], "{case}");
        assert_eq!(json!(permission::said(&wide)), case[3]);
    }
    for case in all("paths") {
        let one = Grant {
            path: case[0].as_str().unwrap().to_owned(),
            access: Access::Read,
        };
        let whole = Permission {
            granular: vec![one],
            ..read(&json!({"preset": "read-only", "network": true, "granular": []}))
        };
        match permission::read(whole) {
            Ok(read) => assert_eq!(json!(read.granular[0].path), case[1]),
            Err(why) => assert_eq!(json!({ "error": why }), case[1]),
        }
    }
    for case in all("general") {
        let number = case[0].as_f64().unwrap();
        assert_eq!(json!(budget::general(number)), case[1], "{number}");
    }
}
