use proptest::prelude::*;

use super::*;

fn secret() -> Value {
    json!({"type": "string", "format": "password", "writeOnly": true})
}

fn told_of(value: &Value, schema: &Value) -> Value {
    serde_json::from_str(&told(&value.to_string(), Some(schema))).unwrap()
}

#[track_caller]
fn check(schema: Value, value: Value, expected: Value) {
    assert_eq!(told_of(&value, &schema), expected, "of {schema}");
}

fn object(name: &str, of: Value) -> Value {
    json!({"type": "object", "properties": {name: of, "seen": {"type": "string"}}})
}

/// REQ-DAEMON-031, "A secret field": wherever in an answer it is.
#[test]
fn a_secret_is_hidden_wherever_a_form_has_one() {
    let list = json!({"type": "array", "items": secret()});
    check(
        object("a", list),
        json!({"a": ["x", "y"], "seen": "z"}),
        json!({"a": ["***", "***"], "seen": "z"}),
    );
    let names = json!({"type": "object", "additionalProperties": secret()});
    check(
        object("a", names),
        json!({"a": {"k": "x"}, "seen": "z"}),
        json!({"a": {"k": "***"}, "seen": "z"}),
    );
    let matching = json!({"type": "object", "patternProperties": {"^k": secret(), "^s": {}}});
    check(
        matching,
        json!({"key": "x", "seen": "y"}),
        json!({"key": "***", "seen": "y"}),
    );
    let tuple = json!({"type": "array", "prefixItems": [{"type": "string"}, secret()], "items": {"type": "integer"}});
    check(tuple, json!(["a", "x", 3]), json!(["a", "***", 3]));
    let before = json!({"type": "array", "items": [{"type": "string"}, secret()], "additionalItems": secret()});
    check(before, json!(["a", "x", "y"]), json!(["a", "***", "***"]));
    check(secret(), json!("x"), json!("***"));
    let named = json!({"propertyNames": secret(), "additionalProperties": {"type": "integer"}, "type": "object"});
    check(named, json!({"x": 1}), json!({"***": 1}));
    for all in ["allOf", "anyOf", "oneOf"] {
        let of = json!([{"type": "object", "properties": {"seen": {"type": "string"}}}, object("a", secret())]);
        check(
            json!({all: of}),
            json!({"a": "x", "seen": "z"}),
            json!({"a": "***", "seen": "z"}),
        );
    }
    let widget = json!({"type": "string", "json_schema_extra": {"hmz:widget": "secret"}});
    check(object("a", widget), json!({"a": "x"}), json!({"a": "***"}));
}

/// REQ-DAEMON-031, "A secret field": of a part that names itself, at any depth of the answer.
#[test]
fn a_secret_is_hidden_in_a_form_that_names_itself() {
    let key = json!({
        "type": "object",
        "properties": {
            "key": secret(), "name": {"type": "string"},
            "more": {"type": "array", "items": {"$ref": "#/$defs/Key"}},
        },
    });
    let schema = json!({"$defs": {"Key": key}, "$ref": "#/$defs/Key"});
    let value = json!({"key": "x", "name": "a", "more": [{"key": "y", "name": "b", "more": [{"key": "z"}]}]});
    let expected = json!({"key": "***", "name": "a", "more": [{"key": "***", "name": "b", "more": [{"key": "***"}]}]});
    check(schema, value, expected);
    // One that is nothing but itself says nothing of a value, and ends.
    let schema = json!({"$defs": {"A": {"$ref": "#/$defs/B"}, "B": {"$ref": "#/$defs/A"}}, "$ref": "#/$defs/A"});
    check(schema, json!({"a": "x"}), json!({"a": "x"}));
}

/// REQ-DAEMON-031, "A secret field": what may be one is taken for one.
#[test]
fn what_may_be_a_secret_is_hidden() {
    let either = json!({"anyOf": [{"type": "string"}, secret(), {"type": "null"}]});
    check(
        object("a", either),
        json!({"a": "x", "seen": "z"}),
        json!({"a": "***", "seen": "z"}),
    );
    // What the form says nothing of, beside a secret.
    check(
        object("a", secret()),
        json!({"b": "x", "seen": "z"}),
        json!({"b": "***", "seen": "z"}),
    );
    // One that names a part that is not there, or not in it.
    for name in ["#/$defs/Gone", "https://example.com/key", "#key"] {
        check(
            object("a", json!({"$ref": name})),
            json!({"a": "x", "seen": "z"}),
            json!({"a": "***", "seen": "z"}),
        );
    }
    // Another kind than the form has: a flow may read a list out of it, or an object of a text.
    let list = json!({"type": "array", "items": secret()});
    check(object("a", list), json!({"a": "x,y"}), json!({"a": "***"}));
    let text = json!({"type": "string", "contentMediaType": "application/json", "contentSchema": object("a", secret())});
    check(
        object("b", text),
        json!({"b": "{\"a\": \"x\"}"}),
        json!({"b": "***"}),
    );
    assert_eq!(told("no JSON", Some(&object("a", secret()))), "\"***\"");
    assert_eq!(told("", Some(&secret())), "");
}

/// REQ-DAEMON-031: an answer is told whole but for its secrets.
#[test]
fn what_is_no_secret_is_told() {
    let tagged = |tag: &str, of: Value| {
        let mut one = object("a", of);
        one["properties"]["kind"] = json!({"const": tag});
        one
    };
    let schema = json!({
        "$defs": {"Key": tagged("key", secret()), "Name": tagged("name", json!({"type": "string"}))},
        "oneOf": [{"$ref": "#/$defs/Key"}, {"$ref": "#/$defs/Name"}],
    });
    check(
        schema.clone(),
        json!({"kind": "name", "a": "x"}),
        json!({"kind": "name", "a": "x"}),
    );
    check(
        schema.clone(),
        json!({"kind": "key", "a": "x"}),
        json!({"kind": "key", "a": "***"}),
    );
    // Of neither, by what it says it is.
    check(
        schema.clone(),
        json!({"kind": "keys", "a": "x"}),
        json!({"kind": "keys", "a": "***"}),
    );
    // What only the other has a word for.
    check(
        schema,
        json!({"kind": "name", "b": "x"}),
        json!({"kind": "name", "b": "***"}),
    );
    let plain = json!({"type": "object", "properties": {"a": {"type": "string"}}});
    check(
        plain.clone(),
        json!({"a": "x", "b": [1]}),
        json!({"a": "x", "b": [1]}),
    );
    assert_eq!(told("no JSON", Some(&plain)), "no JSON");
    assert_eq!(told("said", None), "said");
}

/// REQ-DAEMON-031, "A secret field": a refusal says what is wrong, and quotes no secret.
#[test]
fn a_refusal_quotes_no_secret() {
    let list = json!({"type": "array", "items": secret()});
    let schema = object("keys", list);
    let value = json!({"keys": ["a \"long\" one", "ab"], "seen": "fine"});
    let wrong = |message: &str| vec![json!({"path": ["keys", 0], "message": message})];
    let said = |message: &str, failed| untold(wrong(message), failed, &value, &schema);
    assert_eq!(
        said("a \"long\" one is no key", false),
        wrong("*** is no key")
    );
    assert_eq!(
        said(r#""a \"long\" one" is no key"#, false),
        wrong(r#""***" is no key"#)
    );
    assert_eq!(
        said("'ab' is about 'fine'", false),
        wrong("*** is about 'fine'")
    );
    let failed = json!([{"path": [], "message": "the flow could not check it"}]);
    assert_eq!(json!(said("input_value='a \"lo...ne'", true)), failed);
    let path = |name: &str| vec![json!({"path": [name], "message": "no"})];
    let names = json!({"type": "object", "propertyNames": secret()});
    let refused = untold(path("hush"), false, &json!({"hush": 1}), &names);
    assert_eq!(refused, path("***"));
    // A name that the form says is where it is wrong, though all of the value is hidden.
    let whole = json!({"writeOnly": true, "type": "object", "properties": {"seen": {}}});
    assert_eq!(
        untold(path("seen"), false, &json!({"seen": 1}), &whole),
        path("seen")
    );
}

/// A made-up form with an answer that fits it.
#[derive(Clone, Debug)]
enum Made {
    Secret(u8),
    Seen,
    List(Vec<Made>, Box<Made>),
    Names(Box<Made>, bool),
    Object(Vec<Made>),
    /// The one it is of, beside others it may be of, and at which place.
    Either(Box<Made>, Vec<Made>, usize, bool),
    All(Vec<Made>),
    Named(Box<Made>),
}

/// The parts that are named, and how many texts there are.
#[derive(Default)]
struct Making {
    named: Map<String, Value>,
    texts: usize,
    members: usize,
}

impl Making {
    fn text(&mut self, kind: &str) -> Value {
        self.texts += 1;
        json!(format!("{kind}-{}-", self.texts))
    }

    fn makes(&mut self, made: &Made) -> (Value, Value) {
        match made {
            Made::Secret(how) => {
                let marks = match how % 5 {
                    0 => json!({"type": "string", "format": "password"}),
                    1 => json!({"writeOnly": true}),
                    2 => json!({"type": "string", "hmz:widget": "secret"}),
                    3 => json!({"json_schema_extra": {"hmz:widget": "secret"}}),
                    _ => json!({"anyOf": [{"type": "null"}, secret()]}),
                };
                (marks, self.text("hush"))
            }
            Made::Seen => (json!({"type": "string"}), self.text("seen")),
            Made::List(first, rest) => {
                let first: Vec<_> = first.iter().map(|one| self.makes(one)).collect();
                let (forms, mut values): (Vec<_>, Vec<_>) = first.into_iter().unzip();
                let (form, value) = self.makes(rest);
                values.push(value);
                (
                    json!({"type": "array", "prefixItems": forms, "items": form}),
                    json!(values),
                )
            }
            Made::Names(of, by_pattern) => {
                let (form, value) = self.makes(of);
                let forms = match by_pattern {
                    true => json!({"type": "object", "patternProperties": {"^k": form}}),
                    false => json!({"type": "object", "additionalProperties": form}),
                };
                (forms, json!({"key": value}))
            }
            Made::Object(of) => {
                let (mut forms, mut values) = (Map::new(), Map::new());
                for one in of {
                    self.members += 1;
                    let name = format!("m{}", self.members);
                    let (form, value) = self.makes(one);
                    forms.insert(name.clone(), form);
                    values.insert(name, value);
                }
                (
                    json!({"type": "object", "properties": forms}),
                    Value::Object(values),
                )
            }
            Made::Either(of, others, at, one) => {
                let (form, value) = self.makes(of);
                let mut forms: Vec<_> = others.iter().map(|one| self.makes(one).0).collect();
                forms.insert(at % (forms.len() + 1), form);
                (
                    json!({(if *one { "oneOf" } else { "anyOf" }): forms}),
                    value,
                )
            }
            Made::All(of) => {
                let (mut forms, mut values) = (Vec::new(), Map::new());
                for one in of {
                    let (form, value) = self.makes(&Made::Object(vec![one.clone()]));
                    forms.push(form);
                    values.extend(value.as_object().unwrap().clone());
                }
                (json!({"allOf": forms}), Value::Object(values))
            }
            Made::Named(of) => {
                let (form, value) = self.makes(of);
                let name = format!("P{}", self.named.len());
                self.named.insert(name.clone(), form);
                (json!({"$ref": format!("#/$defs/{name}")}), value)
            }
        }
    }
}

fn is_plain(made: &Made) -> bool {
    match made {
        Made::Secret(_) | Made::Seen => true,
        Made::List(first, rest) => first.iter().all(is_plain) && is_plain(rest),
        Made::Names(of, _) | Made::Named(of) => is_plain(of),
        Made::Object(of) | Made::All(of) => of.iter().all(is_plain),
        Made::Either(..) => false,
    }
}

fn made() -> impl Strategy<Value = Made> {
    let leaf = prop_oneof![any::<u8>().prop_map(Made::Secret), Just(Made::Seen)];
    leaf.prop_recursive(5, 40, 4, |of| {
        let some = |at: std::ops::Range<usize>| prop::collection::vec(of.clone(), at);
        let one = of.clone().prop_map(Box::new);
        prop_oneof![
            (some(0..3), one.clone()).prop_map(|(first, rest)| Made::List(first, rest)),
            (one.clone(), any::<bool>()).prop_map(|(of, how)| Made::Names(of, how)),
            some(1..4).prop_map(Made::Object),
            (one.clone(), some(1..3), 0..3usize, any::<bool>())
                .prop_map(|(of, others, at, one)| Made::Either(of, others, at, one)),
            some(1..3).prop_map(Made::All),
            one.prop_map(Made::Named),
        ]
    })
}

fn texts(value: &Value, found: &mut Vec<String>) {
    match value {
        Value::String(one) => found.push(one.clone()),
        Value::Array(some) => some.iter().for_each(|one| texts(one, found)),
        Value::Object(some) => some.values().for_each(|one| texts(one, found)),
        _ => {}
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(1024))]

    /// REQ-DAEMON-031, "A secret field": of any form, no secret is in what is told of an answer
    /// or of what is wrong with it, and all else is where the form leaves no doubt.
    #[test]
    fn no_secret_of_any_form_is_told(made in made()) {
        let mut making = Making::default();
        let (mut schema, value) = making.makes(&made);
        schema["$defs"] = Value::Object(making.named);
        let said = told(&value.to_string(), Some(&schema));
        prop_assert!(!said.contains("hush"), "{said} of {schema}");
        let mut all = Vec::new();
        texts(&value, &mut all);
        for one in all.iter().filter(|one| is_plain(&made) && one.starts_with("seen")) {
            prop_assert!(said.contains(one.as_str()), "{one} is not in {said} of {schema}");
        }
        let wrong = json!({"path": [], "message": format!("{value} or {} is wrong", all.join(" "))});
        let refused = json!(untold(vec![wrong.clone()], false, &value, &schema)).to_string();
        prop_assert!(!refused.contains("hush"), "{refused} of {schema}");
        let failed = json!(untold(vec![wrong], true, &value, &schema)).to_string();
        prop_assert!(!failed.contains("hush"), "{failed} of {schema}");
    }
}
