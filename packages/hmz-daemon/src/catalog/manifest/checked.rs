//! What a table of an `hmz.toml` holds, each key checked and everything wrong with it said at once.

use toml::{Table, Value};

use super::quoted;

/// Everything wrong that was found, each where it is.
#[derive(Default)]
pub struct Faults(Vec<String>);

impl Faults {
    pub fn add(&mut self, at: &str, why: impl AsRef<str>) {
        let why = why.as_ref();
        self.0.push(if at.is_empty() {
            why.to_owned()
        } else {
            format!("{at}: {why}")
        });
    }

    pub fn count(&self) -> usize {
        self.0.len()
    }

    /// `held` where nothing was wrong, or everything that was, in a line.
    pub fn or<T>(self, held: T) -> Result<T, String> {
        if self.0.is_empty() {
            Ok(held)
        } else {
            Err(self.0.join("; "))
        }
    }
}

/// A table as it is read: where it is, and what of it is wrong.
pub struct Checked<'a> {
    pub table: &'a Table,
    /// What its keys are said after: `driver.`, or "" at the top.
    pub at: &'static str,
    pub faults: &'a mut Faults,
}

const REQUIRED: &str = "Field required";

impl Checked<'_> {
    pub fn wrong(&mut self, key: &str, why: impl AsRef<str>) {
        self.faults.add(&format!("{}{key}", self.at), why);
    }

    /// A key that has to be there.
    pub fn required(&mut self, key: &str) -> String {
        if self.table.contains_key(key) {
            return self.text(key).unwrap_or_default();
        }
        self.wrong(key, REQUIRED);
        String::new()
    }

    /// One that has to be there and to say something.
    pub fn named(&mut self, key: &str) -> String {
        let before = self.faults.count();
        let said = self.required(key);
        if said.is_empty() && self.faults.count() == before {
            self.wrong(key, "String should have at least 1 character");
        }
        said
    }

    pub fn text(&mut self, key: &str) -> Option<String> {
        match self.table.get(key)? {
            Value::String(said) => Some(said.clone()),
            _ => {
                self.wrong(key, "Input should be a valid string");
                None
            }
        }
    }

    pub fn flag(&mut self, key: &str) -> Option<bool> {
        match self.table.get(key)? {
            Value::Boolean(said) => return Some(*said),
            Value::Integer(_) | Value::Float(_) | Value::String(_) => self.wrong(
                key,
                "Input should be a valid boolean, unable to interpret input",
            ),
            _ => self.wrong(key, "Input should be a valid boolean"),
        }
        None
    }

    /// A number no less than 0.
    pub fn count(&mut self, key: &str) -> Option<i64> {
        const WHOLE: &str = "Input should be a valid integer";
        let said = match self.table.get(key)? {
            Value::Integer(said) => *said,
            Value::Float(said) if said.fract() == 0.0 && said.abs() < 1e15 => *said as i64,
            Value::Float(_) => {
                self.wrong(key, format!("{WHOLE}, got a number with a fractional part"));
                return None;
            }
            Value::String(_) => {
                self.wrong(
                    key,
                    format!("{WHOLE}, unable to parse string as an integer"),
                );
                return None;
            }
            _ => {
                self.wrong(key, WHOLE);
                return None;
            }
        };
        if said < 0 {
            self.wrong(key, "Input should be greater than or equal to 0");
            return None;
        }
        Some(said)
    }

    /// One word of those there are.
    pub fn one_of(&mut self, key: &str, all: &[&str]) -> Option<String> {
        let said = self.table.get(key)?;
        if let Some(said) = said.as_str().filter(|said| all.contains(said)) {
            return Some(said.to_owned());
        }
        self.wrong(key, choice(all));
        None
    }

    /// A list of texts, or None where it is not there or is none.
    pub fn words(&mut self, key: &str) -> Option<Vec<String>> {
        let Some(all) = self.table.get(key)?.as_array() else {
            self.wrong(key, "Input should be a valid tuple");
            return None;
        };
        let mut held = Vec::new();
        for (at, one) in all.iter().enumerate() {
            match one.as_str() {
                Some(one) => held.push(one.to_owned()),
                None => self.wrong(&format!("{key}.{at}"), "Input should be a valid string"),
            }
        }
        (held.len() == all.len()).then_some(held)
    }

    /// A list of texts, none twice, that each pass: `twice` is what is said of one that is.
    pub fn distinct(
        &mut self,
        key: &str,
        twice: &str,
        pass: impl Fn(&str) -> Result<(), String>,
    ) -> Option<Vec<String>> {
        let held = self.words(key)?;
        let failed = held.iter().find_map(|one| pass(one).err());
        let again = || {
            let again = (1..held.len()).any(|at| held[..at].contains(&held[at]));
            again.then(|| twice.to_owned())
        };
        match failed.or_else(again) {
            Some(why) => {
                self.wrong(key, why);
                None
            }
            None => Some(held),
        }
    }

    /// The argv of a command: at least a program, and no empty word.
    pub fn command(&mut self, key: &str) -> Option<Vec<String>> {
        let held = self.words(key)?;
        if held.is_empty() {
            self.wrong(
                key,
                "Tuple should have at least 1 item after validation, not 0",
            );
            return None;
        }
        if let Some(at) = held.iter().position(String::is_empty) {
            let key = format!("{key}.{at}");
            self.wrong(&key, "String should have at least 1 character");
            return None;
        }
        Some(held)
    }

    /// Refuses every key but those there are.
    pub fn no_other(&mut self, all: &[&str]) {
        for key in self.table.keys() {
            if !all.contains(&key.as_str()) {
                self.faults.add(
                    &format!("{}{key}", self.at),
                    "Extra inputs are not permitted",
                );
            }
        }
    }
}

/// What is said of a word that is none of those there are.
pub fn choice(all: &[&str]) -> String {
    let all: Vec<String> = all.iter().map(|one| format!("'{one}'")).collect();
    let (last, most) = all.split_last().expect("a choice of something");
    if most.is_empty() {
        return format!("Input should be {last}");
    }
    format!("Input should be {} or {last}", most.join(", "))
}

/// A value of TOML, as a message shows it.
pub fn shown(said: &Value) -> String {
    match said {
        Value::String(said) => quoted(said),
        Value::Integer(said) => said.to_string(),
        Value::Float(said) => format!("{said:?}"),
        Value::Boolean(said) => if *said { "True" } else { "False" }.to_owned(),
        Value::Datetime(said) => said.to_string(),
        Value::Array(all) => {
            let all: Vec<String> = all.iter().map(shown).collect();
            format!("[{}]", all.join(", "))
        }
        Value::Table(all) => {
            let one = |(key, one): (&String, &Value)| format!("{}: {}", quoted(key), shown(one));
            let all: Vec<String> = all.iter().map(one).collect();
            format!("{{{}}}", all.join(", "))
        }
    }
}
