use proptest::prelude::*;
use serde_json::{Value, json};

use super::*;

/// What tomlkit 0.15.1 read of a document, wrote back of it, and wrote once what it holds was
/// changed as the Python daemon changes its settings.
#[test]
fn documents_are_written_as_tomlkit_writes_them() {
    let golden: Value = serde_json::from_str(include_str!("golden.json")).unwrap();
    for case in golden["written"].as_array().unwrap() {
        let text = case["text"].as_str().unwrap();
        let document = Document::parse(text).unwrap_or_else(|_| panic!("refused: {text}"));
        let was = Value::Object(document.value().unwrap());
        // Compared as text, which says the order of the keys too.
        assert_eq!(was.to_string(), case["was"].to_string(), "{text}");
        let again = case["again"].as_str().unwrap_or(text);
        assert_eq!(document.text(), again);
        document.becomes(case["held"].as_object().unwrap()).unwrap();
        assert_eq!(document.text(), case["written"].as_str().unwrap(), "{text}");
    }
    for case in golden["refused"].as_array().unwrap() {
        let text = case["text"].as_str().unwrap();
        assert!(Document::parse(text).is_err(), "{text}");
    }
}

fn key() -> impl Strategy<Value = String> {
    prop_oneof![
        "[a-c]",
        "[a-c.\"' ]{1,4}",
        "\\PC{0,4}",
        Just("\n\u{1b}\0".to_owned())
    ]
}

/// Anything the settings may hold, but for nothing.
fn value() -> impl Strategy<Value = Value> {
    let one = prop_oneof![
        any::<bool>().prop_map(|one| json!(one)),
        any::<i64>().prop_map(|one| json!(one)),
        (-1e300..1e300).prop_map(|one: f64| json!(one)),
        "\\PC{0,8}".prop_map(|one| json!(one)),
        "[\n\t\r\"'\\\\#a\u{7f}\u{1b}]{0,5}".prop_map(|one| json!(one)),
    ];
    one.prop_recursive(4, 24, 4, |inner| {
        prop_oneof![
            prop::collection::vec(inner.clone(), 0..4).prop_map(|all| json!(all)),
            table(inner).prop_map(Value::Object),
        ]
    })
}

fn table(of: impl Strategy<Value = Value>) -> impl Strategy<Value = Map<String, Value>> {
    prop::collection::vec((key(), of), 0..5).prop_map(|all| all.into_iter().collect())
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(256))]

    /// INV-DAEMON-004: what is written is what is read back, from nothing and over what there is.
    #[test]
    fn what_is_written_is_read_back(all in prop::collection::vec(table(value()), 1..4)) {
        let mut text = String::new();
        for held in &all {
            let document = Document::parse(&text).unwrap();
            // A file is never left as what it was not told to hold: where the text there is
            // cannot be made to say it, it is written anew.
            let laid = document.becomes(held).ok().map(|()| document.text());
            let laid = laid.filter(|text| standard(text).as_ref() == Some(held));
            text = laid.unwrap_or_else(|| {
                let new = Document::new();
                new.becomes(held).unwrap();
                new.text()
            });
            let read = standard(&text);
            prop_assert_eq!(read.as_ref(), Some(held), "{}", text);
        }
    }

    /// What nobody changes stays as it was written, to the letter.
    #[test]
    fn what_is_not_changed_is_left(held in table(value()), at in 0..4_usize) {
        let document = Document::new();
        document.becomes(&held).unwrap();
        let text = format!("# Mine.\n{}{}", document.text(), "\n".repeat(at));
        let document = Document::parse(&text).unwrap();
        // In the order it is written, which another order would be a change of.
        let held = document.value().unwrap();
        document.becomes(&held).unwrap();
        prop_assert_eq!(document.text(), text);
    }
}
