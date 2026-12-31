//! YAML, which this daemon and those before it keep some files in: the one place that names the
//! crate that reads and writes it.
//!
//! `serde-saphyr` holds no unsafe code, and yet is not that crate: it reads a title kept bare as
//! `1e999` as `.inf`, whatever its options are.

use std::cell::Cell;
use std::fmt;

use serde::de::value::{I128Deserializer, U128Deserializer};
use serde::de::{
    DeserializeOwned, DeserializeSeed, Deserializer, Error, MapAccess, SeqAccess, Visitor,
};
use serde_json::{Map, Value};

/// How much a document may stand for, in values and bytes of text: so many times what it is long,
/// which is more than one that says each thing itself comes to, and this besides.
const TIMES: usize = 2;
const BESIDES: usize = 1 << 20;

/// What one document says. A key said twice is what it says last, and a tag of somebody's own is
/// refused, as is more than one document. So is one that says again what it said before, by naming
/// it, so often that a short text stands for a great deal.
pub fn read<T: DeserializeOwned>(text: &str) -> anyhow::Result<T> {
    let left = Cell::new(text.len().saturating_mul(TIMES).saturating_add(BESIDES));
    let said = Counted(&left).deserialize(yaml_serde::Deserializer::from_str(text))?;
    Ok(serde_json::from_value(said)?)
}

/// Reads a value as `Value` does, and takes what it comes to from how much there may be, as it is
/// read: what is named again is read again.
#[derive(Clone, Copy)]
struct Counted<'a>(&'a Cell<usize>);

impl Counted<'_> {
    fn takes<E: Error>(self, size: usize) -> Result<(), E> {
        let left = self.0.get().checked_sub(size);
        let left = left.ok_or_else(|| E::custom("it stands for far more than it is long"))?;
        self.0.set(left);
        Ok(())
    }
}

impl<'de> DeserializeSeed<'de> for Counted<'_> {
    type Value = Value;

    fn deserialize<D: Deserializer<'de>>(self, from: D) -> Result<Value, D::Error> {
        self.takes(1)?;
        from.deserialize_any(self)
    }
}

impl<'de> Visitor<'de> for Counted<'_> {
    type Value = Value;

    fn expecting(&self, to: &mut fmt::Formatter<'_>) -> fmt::Result {
        to.write_str("a value")
    }

    fn visit_bool<E: Error>(self, said: bool) -> Result<Value, E> {
        Ok(said.into())
    }

    fn visit_i64<E: Error>(self, said: i64) -> Result<Value, E> {
        Ok(said.into())
    }

    fn visit_u64<E: Error>(self, said: u64) -> Result<Value, E> {
        Ok(said.into())
    }

    fn visit_i128<E: Error>(self, said: i128) -> Result<Value, E> {
        serde::Deserialize::deserialize(I128Deserializer::new(said))
    }

    fn visit_u128<E: Error>(self, said: u128) -> Result<Value, E> {
        serde::Deserialize::deserialize(U128Deserializer::new(said))
    }

    fn visit_f64<E: Error>(self, said: f64) -> Result<Value, E> {
        Ok(said.into())
    }

    fn visit_str<E: Error>(self, said: &str) -> Result<Value, E> {
        self.takes(said.len())?;
        Ok(said.into())
    }

    fn visit_none<E: Error>(self) -> Result<Value, E> {
        Ok(Value::Null)
    }

    fn visit_unit<E: Error>(self) -> Result<Value, E> {
        Ok(Value::Null)
    }

    fn visit_some<D: Deserializer<'de>>(self, from: D) -> Result<Value, D::Error> {
        from.deserialize_any(self)
    }

    fn visit_seq<A: SeqAccess<'de>>(self, mut each: A) -> Result<Value, A::Error> {
        let mut all = Vec::new();
        while let Some(one) = each.next_element_seed(self)? {
            all.push(one);
        }
        Ok(all.into())
    }

    fn visit_map<A: MapAccess<'de>>(self, mut each: A) -> Result<Value, A::Error> {
        let mut all = Map::new();
        while let Some(key) = each.next_key::<String>()? {
            self.takes(1 + key.len())?;
            all.insert(key, each.next_value_seed(self)?);
        }
        Ok(all.into())
    }
}

/// A value as a document of its own.
pub fn written(value: &Value) -> anyhow::Result<String> {
    Ok(yaml_serde::to_string(value)?)
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    use serde_json::json;

    use super::*;
    use crate::worked::worked;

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
        let began = worked();
        assert_eq!(said(&bomb), None);
        assert!(worked() - began < Duration::from_secs(5));
    }

    /// REQ-DAEMON-101: nor one that names what it said before over and over, whatever comes of it.
    #[test]
    fn a_document_stands_for_no_more_than_a_few_times_itself() {
        let list = |one: &str, count: usize| format!("[{}]", vec![one; count].join(","));
        let names = |name: fn(usize) -> String| -> String {
            (0..3000).map(|at| format!("{}: *k\n", name(at))).collect()
        };
        for (what, text) in [
            (
                "lists of lists",
                format!("a: &a {}\nb: {}\n", list("x", 2000), list("*a", 2000)),
            ),
            (
                "one key",
                format!("k: &k {}\n{}", list("0", 8000), names(|_| "a".to_owned())),
            ),
            (
                "many keys",
                format!(
                    "k: &k {}\n{}",
                    list("0", 8000),
                    names(|at| format!("a{at}"))
                ),
            ),
            (
                "a long text",
                format!("- &k {}\n- {}\n", "x".repeat(20_000), list("*k", 1000)),
            ),
            (
                "a long key",
                format!(
                    "- &k {{{}: 1}}\n- {}\n",
                    "x".repeat(20_000),
                    list("*k", 1000)
                ),
            ),
        ] {
            let began = worked();
            assert_eq!(said(&text), None, "{what}");
            assert!(worked() - began < Duration::from_secs(5), "{what}");
        }
        // One said again as often as somebody would is read.
        let some = format!(
            "- &k {{command: x, args: [a, b]}}\n{}",
            "- *k\n".repeat(500)
        );
        assert_eq!(said(&some).unwrap().as_array().unwrap().len(), 501);
        // And a long one that says each thing once, however short.
        let long = format!("[{}]", "{a,b},".repeat(100_000));
        assert!(said(&long).is_some());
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
