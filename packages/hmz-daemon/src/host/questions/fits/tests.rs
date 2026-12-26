use proptest::prelude::*;

use super::*;

fn ways(value: Value, schema: Value) -> Vec<(Value, String)> {
    let ways = misfits(&value, &schema).into_iter();
    ways.map(|one| (one["path"].clone(), one["message"].as_str().unwrap().into()))
        .collect()
}

/// REQ-DAEMON-031: each way an answer does not fit is said where it is.
#[test]
fn every_way_is_said_where_it_is() {
    let schema = json!({
        "$defs": {"Item": {
            "type": "object",
            "properties": {"count": {"type": "integer", "minimum": 1}, "name": {"type": "string"}},
            "required": ["count", "name"], "additionalProperties": false,
        }},
        "type": "object",
        "properties": {
            "items": {"type": "array", "items": {"$ref": "#/$defs/Item"}, "maxItems": 2},
            "note": {"anyOf": [{"type": "string", "maxLength": 3}, {"type": "null"}]},
            "first": {"anyOf": [{"$ref": "#/$defs/Item"}, {"type": "null"}]},
        },
    });
    let value = json!({
        "items": [{"count": 0, "name": "a"}, {"count": 1.5, "more": 1}, {"count": 2, "name": "b"}],
        "note": 4, "first": {"count": 1, "name": 2},
    });
    let expected = [
        (json!(["items"]), "at most 2 items are expected"),
        (json!(["items", 0, "count"]), "at least 1 is expected"),
        (json!(["items", 1, "name"]), "it is required"),
        (json!(["items", 1, "count"]), "an integer is expected"),
        (json!(["items", 1, "more"]), "nothing is expected here"),
        (
            json!(["note"]),
            "a string is expected, or a null is expected",
        ),
        (json!(["first", "name"]), "a string is expected"),
    ];
    let expected: Vec<_> = expected
        .into_iter()
        .map(|(path, why)| (path, why.to_owned()))
        .collect();
    assert_eq!(ways(value, schema), expected);
}

#[test]
fn a_form_that_names_itself_is_read_no_deeper_than_its_value() {
    let schema = json!({
        "$defs": {"Tree": {
            "type": "object",
            "properties": {"left": {"anyOf": [{"$ref": "#/$defs/Tree"}, {"type": "null"}]}},
        }},
        "$ref": "#/$defs/Tree",
    });
    assert_eq!(ways(json!({"left": {"left": null}}), schema.clone()), []);
    assert_eq!(ways(json!({"left": {"left": 3}}), schema).len(), 1);
    let endless = json!({"$defs": {"A": {"$ref": "#/$defs/A"}}, "$ref": "#/$defs/A"});
    assert_eq!(ways(json!(1), endless).len(), 1);
}

/// A form that names itself is read as deep as an answer goes, in a time that grows with the
/// answer and no faster.
#[test]
fn a_form_of_forms_is_read_once_over() {
    let node = |kind: &str| {
        json!({
            "type": "object", "required": ["kind"], "additionalProperties": false,
            "properties": {
                "of": {"anyOf": [{"$ref": "#/$defs/E"}, {"type": "null"}]}, "kind": {"const": kind},
            },
        })
    };
    for choice in ["anyOf", "oneOf"] {
        let schema = json!({
            "$defs": {"E": {choice: [{"$ref": "#/$defs/A"}, {"$ref": "#/$defs/B"}]},
                "A": node("a"), "B": node("b")},
            "$ref": "#/$defs/E",
        });
        let chain = |last: Value| (0..120).fold(last, |of, _| json!({"kind": "b", "of": of}));
        assert_eq!(ways(chain(Value::Null), schema.clone()), []);
        assert_ne!(ways(chain(json!(3)), schema), []);
    }
}

/// Lists in lists, by forms each of which reads every list twice over: by the next form, and
/// its items by the next.
fn twice_over(forms: usize) -> (Value, Value) {
    let named = (0..=forms).map(|at| {
        let next = json!({ "$ref": format!("#/$defs/F{}", at + 1) });
        let node = json!({"items": next, "allOf": [next], "maxItems": 0});
        let last = at == forms;
        (format!("F{at}"), if last { json!({}) } else { node })
    });
    let named: Map<_, _> = named.collect();
    let value = (0..40).fold(json!([]), |one, _| json!([one]));
    (value, json!({"$defs": named, "$ref": "#/$defs/F0"}))
}

/// What is wrong by a form that reads the same again and again is kept once, and in all no more
/// than there is room for; one too deep is refused, wherever in the form that is.
#[test]
fn a_form_read_over_and_over_takes_no_more_room() {
    let (value, schema) = twice_over(60);
    let too_many = |at: usize| {
        let place = Value::from(vec![0; at]);
        (place, "at most 0 items are expected".to_owned())
    };
    let expected: Vec<_> = (0..40).map(too_many).collect();
    let mut wrong = ways(value, schema);
    wrong.sort_by_key(|one| one.0.as_array().unwrap().len());
    assert_eq!(wrong, expected);
    let (value, mut schema) = twice_over(2000);
    let lost = [(
        json!([]),
        "its form is nested too deeply to be read".to_owned(),
    )];
    assert_eq!(ways(value.clone(), schema.clone()), lost);
    schema["$ref"].take();
    schema["not"] = json!({ "$ref": "#/$defs/F0" });
    assert_eq!(ways(value, schema), lost);

    let wrong = json!((0..1000).collect::<Vec<_>>());
    let texts = json!({"items": {"type": "string"}});
    assert_eq!(ways(wrong, texts).len(), MOST);
}

/// How long this thread has run, whatever else the machine is busy with.
fn worked() -> std::time::Duration {
    let mut time = libc::timespec {
        tv_sec: 0,
        tv_nsec: 0,
    };
    // SAFETY: a plain system call that writes the time where it is told to.
    let done = unsafe { libc::clock_gettime(libc::CLOCK_THREAD_CPUTIME_ID, &raw mut time) };
    assert_eq!(done, 0);
    std::time::Duration::new(
        time.tv_sec.try_into().unwrap(),
        time.tv_nsec.try_into().unwrap(),
    )
}

/// An answer or a form as large as a frontend or a flow can make one is read in the time it is
/// long, and what is said of it stays short.
#[test]
fn a_large_answer_is_read_in_the_room_it_takes() {
    let began = worked();
    let said = |value: &Value, schema: &Value| json!(misfits(value, schema)).to_string().len();

    // Every item is in a place of a long name.
    let long = "a".repeat(1 << 20);
    let many: Vec<_> = (0..50_000).collect();
    let texts = json!({"additionalProperties": {"items": {"type": "string"}}});
    assert!(said(&json!({ long: many }), &texts) < 3 << 20);

    // Every item is held to a long list, a pattern slow to be made, and every other item.
    let listed: Vec<_> = (0..5000).map(|one| format!("one of these {one}")).collect();
    let texts: Vec<_> = (0..50_000).map(|one| format!("{one}")).collect();
    let schema = json!({
        "uniqueItems": true, "items": {"pattern": "^([a-z]{1,40}[0-9]{1,40}){1,40}$"},
        "prefixItems": vec![json!({ "enum": listed }); 1000],
    });
    assert!(said(&json!(texts), &schema) < 1 << 20);

    // Every choice says twice over what those inside it say.
    let mut defs = Map::new();
    for at in 0..60 {
        let next = json!({ "$ref": format!("#/$defs/F{}", at + 1) });
        let other = json!({"anyOf": [next, {"const": at}]});
        defs.insert(
            format!("F{at}"),
            json!({"anyOf": [{"anyOf": [next]}, other]}),
        );
    }
    defs.insert("F60".into(), json!({"type": "string"}));
    let schema = json!({"$defs": defs, "$ref": "#/$defs/F0"});
    assert!(said(&json!(1.5), &schema) < 1 << 13);
    assert!(worked() - began < std::time::Duration::from_secs(30));
}

#[test]
fn an_item_twice_is_one_however_it_is_written() {
    let unique = json!({"uniqueItems": true});
    for (value, fits) in [
        (json!([1, 1.0]), false),
        (json!([0.0, -0.0]), false),
        (json!([{"a": 1, "b": [2]}, {"b": [2.0], "a": 1}]), false),
        (
            json!([1, "1", true, "true", null, "null", [1], [[1]]]),
            true,
        ),
        (json!(["a\",\"b", "a", "b"]), true),
        (json!([i64::MAX, i64::MAX - 1]), true),
    ] {
        assert_eq!(
            ways(value.clone(), unique.clone()).is_empty(),
            fits,
            "{value}"
        );
    }
}

/// Numbers past what a float tells apart, or of tenths, are held to what the form says.
#[test]
fn numbers_are_read_exactly() {
    let most = json!({"maximum": i64::MAX});
    let whole = json!({"multipleOf": 1});
    let cents = json!({"multipleOf": 0.01});
    for (value, schema, fits) in [
        (json!(i64::MAX), &most, true),
        (json!(i64::MAX as u64 + 1), &most, false),
        (json!(10_000_000_000.5), &whole, false),
        (json!(1e300), &whole, true),
        (json!(0.07), &cents, true),
        (json!(19.99), &cents, true),
        (json!(10_000_000.005), &cents, false),
    ] {
        assert_eq!(
            ways(value.clone(), schema.clone()).is_empty(),
            fits,
            "{value}"
        );
    }
}

fn values() -> impl Strategy<Value = Value> {
    let one = prop_oneof![
        Just(Value::Null),
        any::<bool>().prop_map(Value::from),
        (-4..5i64).prop_map(Value::from),
        (-4..5i64).prop_map(|one| json!(one as f64 / 2.0)),
        "[ab]{0,3}".prop_map(Value::from),
    ];
    one.prop_recursive(3, 16, 4, |inner| {
        prop_oneof![
            prop::collection::vec(inner.clone(), 0..4).prop_map(Value::from),
            prop::collection::vec(("[abc]", inner), 0..4)
                .prop_map(|some| Value::Object(some.into_iter().collect())),
        ]
    })
}

/// REQ-DAEMON-031: a pattern names are held to is made ready once, not for every name.
#[test]
fn a_pattern_of_names_is_read_once() {
    let schema = json!({"propertyNames": {"pattern": "^[a-c]$"}, "patternProperties": {"^a": {}}});
    let value = json!({"a": 1, "b": 2, "dd": 3, "ee": 4});
    let mut fits = Fits::new(&schema);
    fits.reads(&value, &schema);
    assert_eq!(fits.wrong.len(), 2);
    let mut patterns: Vec<_> = fits.patterns.keys().copied().collect();
    patterns.sort_unstable();
    assert_eq!(patterns, ["^[a-c]$", "^a"]);
}

const KINDS: [&str; 7] = [
    "null", "boolean", "integer", "number", "string", "array", "object",
];

fn schemas() -> impl Strategy<Value = Value> {
    let one = prop_oneof![
        Just(json!({})),
        any::<bool>().prop_map(Value::from),
        prop::sample::select(&KINDS[..]).prop_map(|one| json!({ "type": one })),
        prop::sample::subsequence(&KINDS[..], 1..3).prop_map(|some| json!({ "type": some })),
        values().prop_map(|one| json!({ "const": one })),
        prop::collection::vec(values(), 1..4).prop_map(|some| json!({ "enum": some })),
        (-3..4i64, 0..3i64).prop_map(|(one, more)| json!({
            "minimum": one, "exclusiveMaximum": one + more,
        })),
        (1..3u64).prop_map(|one| json!({"type": "number", "multipleOf": one})),
        (0..3u64, 0..3u64).prop_map(|(least, most)| json!({
            "minLength": least, "maxLength": most, "maxItems": most, "minItems": least,
            "minProperties": least,
        })),
        Just(json!({"pattern": "^a", "uniqueItems": true})),
        Just(json!({ "$ref": "#/$defs/Named" })),
    ];
    one.prop_recursive(3, 24, 3, |inner| {
        let some = || prop::collection::vec(inner.clone(), 1..3);
        let members = prop::collection::vec(("[abc]", inner.clone()), 0..3)
            .prop_map(|some| Value::Object(some.into_iter().collect()));
        let needed = prop::sample::subsequence(&["a", "b", "c"][..], 0..3);
        prop_oneof![
            some().prop_map(|some| json!({ "anyOf": some })),
            some().prop_map(|some| json!({ "allOf": some })),
            some().prop_map(|some| json!({ "oneOf": some })),
            inner.clone().prop_map(|one| json!({ "not": one })),
            (inner.clone(), inner.clone(), inner.clone())
                .prop_map(|(one, then, other)| json!({"if": one, "then": then, "else": other})),
            (inner.clone(), 0..3u64, 1..3u64).prop_map(|(one, least, most)| json!({
                "contains": one, "minContains": least, "maxContains": most,
            })),
            inner.clone().prop_map(|one| json!({"contains": one})),
            (inner.clone(), inner.clone()).prop_map(|(one, other)| json!({
                "patternProperties": {"^[ab]$": one}, "additionalProperties": other,
            })),
            (inner.clone(), inner.clone(), needed.clone()).prop_map(|(name, one, some)| json!({
                "propertyNames": name, "dependentSchemas": {"b": one},
                "dependentRequired": {"a": some},
            })),
            (some(), inner.clone())
                .prop_map(|(some, one)| json!({"prefixItems": some, "items": one})),
            (members, needed, inner.clone()).prop_map(|(members, needed, other)| json!({
                "type": "object", "properties": members, "required": needed,
                "additionalProperties": other,
            })),
        ]
    })
}

/// What a validator of the standard says. It holds two objects apart whose members are the same in
/// another order, which JSON Schema calls equal (Core, 4.2.2), so it is given them in one order.
fn is_valid(value: &Value, schema: &Value) -> bool {
    let (mut value, mut schema) = (value.clone(), schema.clone());
    value.sort_all_objects();
    schema.sort_all_objects();
    jsonschema::draft202012::is_valid(&schema, &value)
}

/// REQ-DAEMON-031: an object is the same in whatever order its members are said.
#[test]
fn members_are_the_same_in_any_order() {
    let value = json!({"c": null, "b": null});
    let named = json!({
        "if": false, "then": {}, "else": {"enum": [{"b": null, "c": null}]},
    });
    let schema = json!({
        "allOf": [{
            "if": {"minimum": 0, "exclusiveMaximum": 0},
            "then": {"allOf": [{"$ref": "#/$defs/Named"}]},
            "else": {},
        }],
        "$defs": {"Named": named},
    });
    let twice = json!([{"a": [value]}, {"a": [{"b": null, "c": null}]}]);
    for (value, schema, fits) in [
        (&value, schema, true),
        (&value, json!({"const": {"b": null, "c": null}}), true),
        (&value, json!({"const": {"b": null, "c": 0}}), false),
        (&twice, json!({"uniqueItems": true}), false),
    ] {
        assert_eq!(misfits(value, &schema).is_empty(), fits, "{schema}");
        assert_eq!(is_valid(value, &schema), fits, "{schema}");
    }
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(4000))]

    /// REQ-DAEMON-031: a value fits exactly where a validator of the standard says it does.
    #[test]
    fn a_value_fits_where_the_standard_says_it_does(
        value in values(), schema in schemas(), named in schemas(),
    ) {
        let mut schema = json!({ "allOf": [schema] });
        // Of a reference to itself alone the standard says nothing.
        let named = if named.to_string().contains("$ref") { json!({}) } else { named };
        schema["$defs"] = json!({ "Named": named });
        let theirs = is_valid(&value, &schema);
        let ways = misfits(&value, &schema);
        prop_assert_eq!(ways.is_empty(), theirs, "{:?}", ways);
    }
}
