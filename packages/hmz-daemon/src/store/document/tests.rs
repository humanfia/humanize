use proptest::prelude::*;
use serde_json::{Value, json};

use super::*;

/// A recorded value, in which `{"\0toml": <text>}` stands for what JSON has no form for.
fn recorded(value: &Value) -> Value {
    match value {
        Value::Object(all) => match all.get("\0toml") {
            Some(raw) => literal(raw.as_str().unwrap()),
            None => {
                let all = all.iter().map(|(key, one)| (key.clone(), recorded(one)));
                Value::Object(all.collect())
            }
        },
        Value::Array(all) => all.iter().map(recorded).collect(),
        other => other.clone(),
    }
}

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
        assert_eq!(
            was.to_string(),
            recorded(&case["was"]).to_string(),
            "{text}"
        );
        let again = case["again"].as_str().unwrap_or(text);
        assert_eq!(document.text(), again);
        let held = recorded(&case["held"]);
        document.becomes(held.as_object().unwrap()).unwrap();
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

/// What is held without the tables a change emptied, which may go with the last of what was in
/// them: those that held something and hold nothing now but others such.
fn without_emptied(held: &Map<String, Value>, was: &Map<String, Value>) -> Map<String, Value> {
    let mut left = Map::new();
    for (name, one) in held {
        let (Value::Object(one), Some(Value::Object(was))) = (one, was.get(name)) else {
            left.insert(name.clone(), one.clone());
            continue;
        };
        let one = without_emptied(one, was);
        if !one.is_empty() || was.is_empty() {
            left.insert(name.clone(), Value::Object(one));
        }
    }
    left
}

/// The smallest a random change found: a table left empty by a change, under any name, beside a
/// table of the same name that was empty all along.
#[test]
fn a_table_a_change_empties_goes_alone() {
    for name in ["a", ""] {
        for (was, now) in [
            (json!({ name: { "a": {} } }), json!({ name: {} })),
            (json!({ name: { name: {} } }), json!({ name: {} })),
            (
                json!({ name: { "a": { "b": 1 } }, "e": {} }),
                json!({ name: {}, "e": {} }),
            ),
            (json!({ name: {} }), json!({ name: {} })),
            (json!({ name: 5 }), json!({ name: {} })),
        ] {
            let of = |one: Value| one.as_object().unwrap().clone();
            let first = Document::default();
            first.becomes(&of(was)).unwrap();
            let document = Document::parse(&first.text()).unwrap();
            let (was, now) = (document.value().unwrap(), of(now));
            document.becomes(&now).unwrap();
            let read = standard(&document.text()).unwrap();
            assert_eq!(without_emptied(&read, &was), without_emptied(&now, &was));
        }
    }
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

    /// What is written is what is read back, from nothing and in place over what there is, but for
    /// a table the change emptied.
    #[test]
    fn what_is_written_is_read_back(all in prop::collection::vec(table(value()), 1..4)) {
        let (mut text, mut was) = (String::new(), Map::new());
        for held in &all {
            let document = Document::parse(&text).unwrap();
            prop_assert_eq!(document.becomes(held), Ok(()), "{:?} over {}", held, text);
            text = document.text();
            let read = standard(&text).unwrap();
            let of = |one| without_emptied(one, &was);
            prop_assert_eq!(of(&read), of(held), "{}", text);
            was = read;
        }
    }

    /// What nobody changes stays as it was written, to the letter.
    #[test]
    fn what_is_not_changed_is_left(held in table(value()), at in 0..4_usize) {
        let document = Document::default();
        document.becomes(&held).unwrap();
        let text = format!("# Mine.\n{}{}", document.text(), "\n".repeat(at));
        let document = Document::parse(&text).unwrap();
        // In the order it is written, which another order would be a change of.
        let held = document.value().unwrap();
        document.becomes(&held).unwrap();
        prop_assert_eq!(document.text(), text);
    }

    /// What nobody changes keeps its comments and its layout beside what somebody does: moved, only
    /// its name is spelled again.
    #[test]
    fn what_is_beside_a_change_is_left(
        was in table(value()),
        now in table(value()),
        gone in any::<u8>(),
    ) {
        const MINE: &str = "# Mine.\n  by_hand = [ 1, # one\n  2 ]  # both\n";
        const TABLE: &str = "[a_table] # whose\n# above\nx.y = 0x1F # beside\n";
        let document = Document::default();
        document.becomes(&was).unwrap();
        // Values go before the tables, and a table after them.
        let text = format!("{MINE}{}\n{TABLE}", document.text());
        let document = Document::parse(&text).unwrap();
        let before = document.value().unwrap();
        let mut held = before.clone();
        let mut at = 0;
        held.retain(|name, _| {
            at += 1;
            !was.contains_key(name) || gone >> (at % 8) & 1 == 0
        });
        held.extend(now);
        prop_assert_eq!(document.becomes(&held), Ok(()), "{:?} over {}", held, text);
        let changed = document.text();
        let read = standard(&changed).unwrap();
        let of = |one| without_emptied(one, &before);
        prop_assert_eq!(of(&read), of(&held), "{}", changed);
        for mine in [MINE, TABLE] {
            prop_assert!(changed.contains(mine), "{mine} is lost: {changed}");
        }
    }
}
