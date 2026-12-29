//! YAML, which this daemon and those before it keep some files in: the one place that names the
//! crate that reads and writes it.
//!
//! `serde-saphyr` holds no unsafe code, and yet is not that crate: it reads a title kept bare as
//! `1e999` as `.inf`, whatever its options are.

use serde::de::DeserializeOwned;
use serde_json::Value;

/// What one document says. A key said twice is what it says last, and a tag of somebody's own is
/// refused, as is more than one document.
pub fn read<T: DeserializeOwned>(text: &str) -> anyhow::Result<T> {
    Ok(yaml_serde::from_str(text)?)
}

/// A value as a document of its own.
pub fn written(value: &Value) -> anyhow::Result<String> {
    Ok(yaml_serde::to_string(value)?)
}

#[cfg(test)]
mod tests {
    use std::time::{Duration, Instant};

    use serde_json::json;

    use super::*;

    fn said(text: &str) -> Option<Value> {
        read(text).ok()
    }

    /// What PyYAML 6.0.3 printed by `safe_dump(held, sort_keys=False, allow_unicode=True)`, as the
    /// daemon in Python kept its conversations.
    #[test]
    fn a_title_python_wrote_is_read_as_it_was() {
        let printed = [
            ("no", "- title: 'no'\n"),
            ("y", "- title: y\n"),
            ("0899", "- title: 0899\n"),
            ("0XFF", "- title: 0XFF\n"),
            ("0xff", "- title: '0xff'\n"),
            ("1_000", "- title: '1_000'\n"),
            ("12:30", "- title: '12:30'\n"),
            ("2001-01-01", "- title: '2001-01-01'\n"),
            ("=", "- title: '='\n"),
            ("<<", "- title: '<<'\n"),
            ("~", "- title: '~'\n"),
            ("null", "- title: 'null'\n"),
            ("NaN", "- title: NaN\n"),
            (".inf", "- title: '.inf'\n"),
            ("1e999", "- title: 1e999\n"),
            ("\u{feff}x", "- title: \"\\uFEFFx\"\n"),
            ("x\0y", "- title: \"x\\0y\"\n"),
            ("\u{1b}[31mred", "- title: \"\\e[31mred\"\n"),
            ("trailing ", "- title: 'trailing '\n"),
            (" leading", "- title: ' leading'\n"),
            ("two\nlines", "- title: 'two\n\n    lines'\n"),
            ("a\n\nlast\n", "- title: 'a\n\n\n    last\n\n    '\n"),
            (
                "😀: some more words some more words some more words some more words some more words end",
                "- title: '😀: some more words some more words some more words some more words some\n    more words end'\n",
            ),
            (
                "éééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééé",
                "- title: éééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééééé\n",
            ),
            ("both ' and \"", "- title: both ' and \"\n"),
            ("- a: b # c", "- title: '- a: b # c'\n"),
            ("a: [b, {c", "- title: 'a: [b, {c'\n"),
            ("x\u{2028}y", "- title: 'x\u{2028}    y'\n"),
        ];
        for (title, text) in printed {
            assert_eq!(said(text), Some(json!([{ "title": title }])), "{text:?}");
        }
    }

    /// YAML 1.2 reads as a number what Python, of YAML 1.1, wrote bare as text, and a line break
    /// of YAML 1.1 as a blank.
    #[test]
    fn a_title_python_wrote_that_is_read_as_something_else() {
        let printed = [
            ("- title: 1e3\n", json!(1000.0)),
            ("- title: 0o17\n", json!(15)),
            ("- title: 'x\u{85}    y'\n", json!("x y")),
        ];
        for (text, title) in printed {
            assert_eq!(said(text), Some(json!([{ "title": title }])), "{text:?}");
        }
    }

    #[test]
    fn a_document_is_read_or_refused_as_a_whole() {
        for (text, holds) in [
            ("", json!(null)),
            ("# nothing\n", json!(null)),
            ("[]\n", json!([])),
            (
                "[{\"id\": 1, \"at\": \"a\\/\\u00e9\"}]",
                json!([{"id": 1, "at": "a/é"}]),
            ),
            ("- {record: old1x}", json!([{"record": "old1x"}])),
            ("- a: 1\n  b: 2\n  a: 3\n", json!([{"a": 3, "b": 2}])),
            ("- &one {a: 1}\n- *one\n", json!([{"a": 1}, {"a": 1}])),
            ("<<: {a: 1}\n", json!({"<<": {"a": 1}})),
            (
                "1: a\nnull: b\ntrue: c\n",
                json!({"1": "a", "null": "b", "true": "c"}),
            ),
            ("a: !!str 3\n", json!({"a": "3"})),
            ("\u{feff}a: 1\n", json!({"a": 1})),
        ] {
            assert_eq!(said(text), Some(holds), "{text:?}");
        }
        for text in [
            "- a\n---\n- b\n",
            "{",
            "a: [",
            "a: !x 1",
            "!x\na: 1",
            "? [a]\n: 1\n",
            "- *nowhere\n",
            // Half of a character, which JSON may say.
            "- \"\\ud83d\"",
        ] {
            assert_eq!(said(text), None, "{text:?}");
        }
        assert_eq!(read::<Option<Vec<Value>>>("").unwrap(), None);
        assert!(read::<Option<Vec<Value>>>("a: 1").is_err());
    }

    /// Neither more time and memory nor more of the stack than a small file is worth.
    #[test]
    fn a_small_file_that_stands_for_a_great_one_is_refused() {
        assert_eq!(said(&"[".repeat(10_000)), None);
        let mut bomb = String::from("- &a0 [x, x, x, x, x, x, x, x, x]\n");
        for at in 1..10 {
            let nine = vec![format!("*a{}", at - 1); 9].join(", ");
            bomb += &format!("- &a{at} [{nine}]\n");
        }
        let began = Instant::now();
        assert_eq!(said(&bomb), None);
        assert!(began.elapsed() < Duration::from_secs(1));
    }

    #[test]
    fn what_is_written_is_read_back() {
        let held = json!({
            "flow": "a: b", "no": ["no", "1e3", "~", "", " x\n", "😀"], "of": {"n": 1.5, "of": null},
        });
        assert_eq!(said(&written(&held).unwrap()), Some(held));
    }

    proptest::proptest! {
        #[test]
        fn whatever_is_written_is_read_back(one in "(?s).*") {
            let held = json!([{ "title": one }]);
            proptest::prop_assert_eq!(said(&written(&held).unwrap()), Some(held));
        }
    }
}
