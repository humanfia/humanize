//! The harnesses a person added: programs that speak ACP, each under a name in `settings.toml`.

use hmz_wire::pyjson::quoted;
use serde_json::{Map, Value};

use crate::places::Places;
use crate::store::settings::read_settings_json;

/// The package whose driver runs them.
pub const DRIVER: &str = "acp";

const KEYS: [&str; 3] = ["command", "hosts", "state"];

/// The command an entry says, or what is wrong with it.
fn command(entry: &Value) -> Result<Vec<String>, String> {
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
    let words = match said.get("command") {
        Some(Value::String(_)) => return Err("command must be a list".into()),
        Some(Value::Array(words)) if !words.is_empty() => words,
        _ => return Err("command must be a non-empty list".into()),
    };
    for key in ["hosts", "state"] {
        if said.get(key).is_some_and(|one| !one.is_array()) {
            return Err(format!("{key} must be a list"));
        }
    }
    let words = words.iter().map(|one| match one {
        Value::String(word) => word.clone(),
        other => other.to_string(),
    });
    Ok(words.collect())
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
    read.map_err(|why| format!("clis.{name} in {}: {why}", at.display()))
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
        // What has one obvious fix is read as fixed.
        assert_eq!(read("slip"), words(&["x"]));
        for (name, why) in [
            ("word", "command must be a list"),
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
