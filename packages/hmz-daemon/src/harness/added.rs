//! The harnesses a person added: programs that speak ACP, each under a name in `settings.toml`.

use std::path::Path;

use crate::wire::pyjson::quoted;
use serde_json::{Map, Value};

use crate::flow_names::known::words;
use crate::places::Places;
use crate::store::settings::read_settings_json;

/// The package whose driver runs them.
pub const DRIVER: &str = "acp";

const KEYS: [&str; 3] = ["command", "hosts", "state"];

/// The command an entry of `clis` says, or what is wrong with it.
pub fn command(entry: &Value) -> Result<Vec<String>, String> {
    let bare;
    let said: &Map<String, Value> = match entry {
        Value::Array(_) => {
            bare = Map::from_iter([("command".to_owned(), entry.clone())]);
            &bare
        }
        Value::Object(said) => said,
        _ => {
            return Err(
                "expected a command as a list, such as [my-agent, --acp], or a mapping".into(),
            );
        }
    };
    if let Some(key) = said.keys().find(|one| !KEYS.contains(&one.as_str())) {
        let key = quoted(key);
        return Err(format!(
            "unknown key {key}; expected command, hosts and state"
        ));
    }
    let argv = match said.get("command") {
        Some(Value::String(line)) => {
            let such = words(line).map(|words| {
                let words: Vec<String> = words.iter().map(|one| quoted(one)).collect();
                format!(", such as [{}]", words.join(", "))
            });
            let such = such.unwrap_or_default();
            return Err(format!("command must be a list{such}"));
        }
        Some(Value::Array(argv)) if !argv.is_empty() => argv,
        _ => return Err("command must be a non-empty list".into()),
    };
    for key in ["hosts", "state"] {
        if said.get(key).is_some_and(|one| !one.is_array()) {
            return Err(format!("{key} must be a list"));
        }
    }
    let words = argv.iter().map(|one| match one {
        Value::String(word) => word.clone(),
        other => other.to_string(),
    });
    Ok(words.collect())
}

/// Every harness added to the settings, by name, with its command or what is wrong with its entry.
pub fn all(settings: &Value) -> impl Iterator<Item = (&String, Result<Vec<String>, String>)> {
    let all = settings["clis"].as_object().into_iter().flatten();
    all.map(|(name, entry)| (name, command(entry)))
}

/// What is wrong with the entry of a name in the settings at `at`, as whoever asks for it is told.
pub fn broken(name: &str, at: &Path, why: &str) -> String {
    format!("clis.{name} in {}: {why}", at.display())
}

/// The command the harness added under a name is started with; None where none is, and why not
/// where its entry says none.
pub fn added(places: &Places, name: &str) -> Result<Option<Vec<String>>, String> {
    let at = places.settings_toml();
    // One that cannot be read adds nothing, and is said to be so where the settings are asked for.
    let Ok(settings) = read_settings_json(&at) else {
        return Ok(None);
    };
    let Some(entry) = settings.get("clis").and_then(|all| all.get(name)) else {
        return Ok(None);
    };
    let read = command(entry).map(Some);
    read.map_err(|why| broken(name, &at, &why))
}

/// The paths that the harness added under a name was declared to keep its state at, as its entry
/// writes them.
pub fn state(settings: &Value, name: &str) -> Vec<String> {
    let all = settings["clis"][name]["state"].as_array();
    let all = all.into_iter().flatten().map(|one| match one {
        Value::String(word) => word.clone(),
        other => other.to_string(),
    });
    all.filter(|one| !one.trim().is_empty()).collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What the Python daemon says of the same settings.
    #[test]
    fn an_added_harness_is_read_as_its_entry_says() {
        let home = tempfile::tempdir().unwrap();
        let places = Places::under(home.path());
        assert_eq!(added(&places, "mine"), Ok(None));
        let at = places.settings_toml();
        std::fs::create_dir_all(at.parent().unwrap()).unwrap();
        let said = r#"
            [clis]
            mine = ["my-agent", "--acp"]
            text = "my-agent --acp"
            none = []
            odd = 3
            [clis.word]
            command = "my-agent --acp"
            [clis.whole]
            command = ["whole", "acp"]
            hosts = ["api.example.com"]
            state = ["~/.whole", " "]
            [clis.slip]
            command = ["x"]
            hots = "y"
            [clis.typo]
            command = ["x"]
            colour = ["y"]
            [clis.host]
            command = ["x"]
            hosts = 3
        "#;
        std::fs::write(&at, said).unwrap();
        let read = |name: &str| added(&places, name);
        let words = |all: &[&str]| Ok(Some(all.iter().map(|one| (*one).to_owned()).collect()));
        assert_eq!(read("mine"), words(&["my-agent", "--acp"]));
        assert_eq!(read("whole"), words(&["whole", "acp"]));
        assert_eq!(read("other"), Ok(None));
        let settings = read_settings_json(&at).unwrap();
        assert_eq!(state(&settings, "whole"), ["~/.whole"]);
        for none in ["mine", "slip", "host", "other"] {
            assert!(state(&settings, none).is_empty(), "{none}");
        }
        // What has one obvious fix is read as fixed.
        assert_eq!(read("slip"), words(&["x"]));
        for (name, why) in [
            (
                "word",
                "command must be a list, such as ['my-agent', '--acp']",
            ),
            ("none", "command must be a non-empty list"),
            (
                "text",
                "expected a command as a list, such as [my-agent, --acp], or a mapping",
            ),
            (
                "odd",
                "expected a command as a list, such as [my-agent, --acp], or a mapping",
            ),
            (
                "typo",
                "unknown key 'colour'; expected command, hosts and state",
            ),
            ("host", "hosts must be a list"),
        ] {
            let told = format!("clis.{name} in {}: {why}", at.display());
            assert_eq!(read(name), Err(told));
        }
    }
}
