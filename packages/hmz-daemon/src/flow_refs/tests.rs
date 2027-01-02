//! One reading of a reference, here and in the flow library. The table of examples and the
//! random corpus are read by the flow library's parser too (`test_flow_refs.py` of hmz-flowrt),
//! which wrote the corpus's answers.

use std::path::Path;

use proptest::prelude::*;
use serde_json::{Value, json};

use super::*;

fn rows(name: &str) -> Vec<Value> {
    let at = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("tests/tables")
        .join(name);
    serde_json::from_slice(&std::fs::read(at).expect("a table")).expect("a table of rows")
}

/// What `text` is read as, as the tables write it.
fn answer(text: &str) -> Value {
    let Ok(read) = parse(text) else {
        return Value::Null;
    };
    let (kind, path, id) = match &read {
        FlowRef::Own { .. } => ("own", None, None),
        FlowRef::Path { path, .. } => ("path", Some(path), None),
        FlowRef::Id { id, .. } => ("id", None, Some(id)),
    };
    json!({
        "kind": kind,
        "path": path,
        "host": id.map(|id| &id.host),
        "repository": id.map(|id| &id.repository),
        "directory": id.and_then(|id| id.directory.as_ref()),
        "version": id.and_then(|id| id.version.as_ref()),
        "entry": read.entry(),
    })
}

#[test]
fn a_text_of_the_table_is_read_as_the_table_says() {
    let rows = rows("flow_refs.json");
    assert!(rows.len() > 150);
    let differ: Vec<_> = rows
        .iter()
        .filter(|row| answer(row["text"].as_str().unwrap()) != row["ref"])
        .map(|row| {
            (
                &row["text"],
                answer(row["text"].as_str().unwrap()),
                &row["note"],
            )
        })
        .collect();
    assert!(differ.is_empty(), "{differ:#?}");
}

#[test]
fn a_random_text_is_read_as_the_flow_library_reads_it() {
    let rows = rows("flow_refs_corpus.json");
    assert!(rows.len() >= 1000);
    let differ: Vec<_> = rows
        .iter()
        .filter(|row| answer(row["text"].as_str().unwrap()) != row["ref"])
        .map(|row| {
            (
                &row["text"],
                answer(row["text"].as_str().unwrap()),
                &row["ref"],
            )
        })
        .take(5)
        .collect();
    assert!(differ.is_empty(), "{differ:#?}");
}

#[test]
fn a_refusal_names_the_text_with_its_controls_escaped() {
    let Err(Refused(said)) = parse("./x\x1b[2J") else {
        panic!("read");
    };
    assert!(!said.contains('\x1b') && said.contains("\\u{1b}"), "{said}");
    let Err(Refused(said)) = parse("github.com/o/r@a\u{202e}b") else {
        panic!("read");
    };
    assert!(!said.contains('\u{202e}'), "{said}");
}

#[test]
fn a_refused_entry_of_a_path_says_a_trailing_slash_keeps_the_colon() {
    let Err(Refused(said)) = parse("./a:b c") else {
        panic!("read");
    };
    assert!(said.contains("\"./a:b c/\""), "{said}");
}

#[test]
fn a_reference_is_read_by_from_str_too() {
    let read: FlowRef = "github.com/o/r/d@v1:main".parse().unwrap();
    assert_eq!(
        read,
        FlowRef::Id {
            id: FlowId {
                host: GITHUB.into(),
                repository: "o/r".into(),
                directory: Some("d".into()),
                version: Some("v1".into()),
            },
            entry: Some("main".into()),
        }
    );
    assert_eq!(read.to_string(), "github.com/o/r/d@v1:main");
}

// What the grammar writes, drawn at random.

const CF: &str = "\u{ad}\u{61c}\u{200b}\u{200c}\u{200d}\u{200e}\u{200f}\u{202a}\u{202e}\u{2060}\u{2066}\u{2069}\u{feff}";
const CC: &str = "\x00\x01\t\n\r\x1b\x7f\u{80}\u{85}\u{9f}";

/// Texts that `pattern` matches.
fn regex(pattern: &str) -> proptest::string::RegexGeneratorStrategy<String> {
    proptest::string::string_regex(pattern).expect("a pattern")
}

fn alphabet() -> Vec<char> {
    format!("abcxyzABZ0129._-~/:@{{}}^?*[\\ +#$%é字ا\u{2028}{CF}{CC}............//////:::@@@")
        .chars()
        .collect()
}

fn entry() -> impl Strategy<Value = String> {
    "[A-Za-z0-9_][A-Za-z0-9_.-]{0,6}"
}

fn segment(github: bool) -> impl Strategy<Value = String> {
    "[A-Za-z0-9._~-]{1,8}".prop_filter("a segment", move |one| {
        !matches!(one.as_str(), "." | ".." | ".git")
            && !one.starts_with('-')
            && !(github && one.starts_with('~'))
    })
}

fn host() -> impl Strategy<Value = String> {
    let label = "[a-z0-9]([a-z0-9-]{0,5}[a-z0-9])?";
    let top = "[a-z]([a-z0-9-]{0,5}[a-z0-9])?";
    let port = "[0-9]{1,5}";
    prop_oneof![
        (
            proptest::collection::vec(label, 1..4),
            top,
            proptest::option::of(port)
        )
            .prop_map(|(labels, top, port)| {
                let mut host = format!("{}.{top}", labels.join("."));
                if let Some(port) = port {
                    host = format!("{host}:{port}");
                }
                host
            }),
        (proptest::collection::vec(label, 1..4), port)
            .prop_map(|(labels, port)| format!("{}:{port}", labels.join("."))),
    ]
    .prop_filter("not github.com", |host| {
        host.split(':').next() != Some(GITHUB)
    })
}

fn version() -> impl Strategy<Value = String> {
    let part = regex("[A-Za-z0-9._~@{}!é字-]{1,6}");
    proptest::collection::vec(part, 1..4)
        .prop_map(|parts| parts.join("/"))
        .prop_filter("a version", |one| check_version("", one).is_ok())
}

fn path_text() -> impl Strategy<Value = String> {
    regex(&format!("[abc/ :.@é字{CF}]{{0,10}}")).prop_map(|mut text| {
        // A `:` after the last `/` would be read as an entry.
        if text
            .rsplit('/')
            .next()
            .is_some_and(|last| last.contains(':'))
        {
            text.push('/');
        }
        text
    })
}

fn flow_id() -> impl Strategy<Value = FlowId> {
    let github = (proptest::collection::vec(segment(true), 2..6))
        .prop_filter("no .git", |segments| !segments[1].ends_with(".git"))
        .prop_map(|segments| {
            (
                GITHUB.to_owned(),
                segments[..2].join("/"),
                (segments.len() > 2).then(|| segments[2..].join("/")),
            )
        });
    let other = (
        host(),
        proptest::collection::vec(segment(false), 1..4),
        proptest::option::of(proptest::collection::vec(segment(false), 1..4)),
    )
        .prop_map(|(host, repository, directory)| {
            (host, repository.join("/"), directory.map(|d| d.join("/")))
        });
    (prop_oneof![github, other], proptest::option::of(version())).prop_map(
        |((host, repository, directory), version)| FlowId {
            host,
            repository,
            directory,
            version,
        },
    )
}

fn flow_ref() -> impl Strategy<Value = FlowRef> {
    prop_oneof![
        entry().prop_map(|entry| FlowRef::Own { entry }),
        (
            prop_oneof![
                Just(".".to_owned()),
                Just("..".to_owned()),
                ("\\./|\\.\\./|/|~/", path_text())
                    .prop_map(|(start, text)| format!("{start}{text}")),
            ],
            proptest::option::of(entry()),
        )
            .prop_map(|(path, entry)| FlowRef::Path { path, entry }),
        (flow_id(), proptest::option::of(entry()))
            .prop_map(|(id, entry)| FlowRef::Id { id, entry }),
        (flow_id(), proptest::option::of(entry()))
            .prop_map(|(id, entry)| FlowRef::Id { id, entry }),
    ]
}

fn mutated() -> impl Strategy<Value = String> {
    let change = (
        any::<prop::sample::Index>(),
        0..3u8,
        prop::sample::select(alphabet()),
    );
    (flow_ref(), proptest::collection::vec(change, 1..4)).prop_map(|(read, changes)| {
        let mut chars: Vec<char> = read.to_string().chars().collect();
        for (at, how, one) in changes {
            let at = at.index(chars.len() + 1);
            match how {
                0 => chars.insert(at, one),
                _ if chars.is_empty() => chars.push(one),
                1 => {
                    chars.remove(at.min(chars.len() - 1));
                }
                _ => {
                    let last = chars.len() - 1;
                    chars[at.min(last)] = one;
                }
            }
        }
        chars.into_iter().collect()
    })
}

fn text() -> impl Strategy<Value = String> {
    prop_oneof![
        flow_ref().prop_map(|read| read.to_string()),
        mutated(),
        proptest::collection::vec(prop::sample::select(alphabet()), 0..20)
            .prop_map(|chars| chars.into_iter().collect()),
    ]
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 2000, ..ProptestConfig::default() })]

    /// What the grammar writes is read back as itself.
    #[test]
    fn a_reference_the_grammar_writes_is_read_back_as_itself(read in flow_ref()) {
        prop_assert_eq!(parse(&read.to_string()), Ok(read));
    }

    /// Nothing is lost or changed in reading, and nothing but a refusal comes of a text.
    #[test]
    fn a_text_that_is_read_is_written_back_as_it_was(said in text()) {
        if let Ok(read) = parse(&said) {
            prop_assert_eq!(read.to_string(), said.clone());
            prop_assert_eq!(parse(&read.to_string()), Ok(read));
        }
    }
}
