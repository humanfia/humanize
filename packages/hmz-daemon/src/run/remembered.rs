//! What a workspace is set up with, against what the Python daemon wrote of the same.

use serde_json::{Value, json};

use super::bench::Bench;
use super::remembering::remembers;
use super::stage;
use crate::places::Places;
use crate::store::settings::read_settings_json;

const BASE: &str = r#"[backup]
targets = [{name = "b1", url = "x"}, {name = "b2", url = "y"}, {name = "bad one", url = "z"}, {name = "nourl"}]
"#;

/// A set-up is refused, or written down beside what was kept, as it was.
#[tokio::test]
async fn a_set_up_is_kept_or_refused_as_it_was() {
    let root = tempfile::tempdir().unwrap();
    let at = root.path().canonicalize().unwrap();
    let places = Places::under(&at);
    let work = at.join("work");
    let bench: std::sync::Arc<Bench> = stage::bench();
    let grounds = bench.grounds(&places);
    let settings = places.settings_toml();
    std::fs::create_dir_all(settings.parent().unwrap()).unwrap();
    let golden = include_str!("golden/remembered.json").replace("$W", &work.to_string_lossy());
    let golden: Value = serde_json::from_str(&golden).unwrap();
    let mut wrong = Vec::new();
    for case in golden.as_array().unwrap() {
        std::fs::write(&settings, format!("{BASE}{}", case[1].as_str().unwrap())).unwrap();
        let before = std::fs::read(&settings).unwrap();
        let got = match remembers(&grounds, &work, case[0].as_object().unwrap(), None).await {
            Ok(setup) => {
                // Nothing is written until the start is taken.
                assert_eq!(std::fs::read(&settings).unwrap(), before);
                setup.write(&places, &work).await.unwrap();
                json!({"ok": read_settings_json(&settings).unwrap()["workspaces"]})
            }
            Err(why) => {
                assert_eq!(std::fs::read(&settings).unwrap(), before);
                json!({"no": [why.code, why.message, why.data]})
            }
        };
        if got != case[2] {
            wrong.push(format!(
                "{} {}\n  was {}\n  is  {got}",
                case[0], case[1], case[2]
            ));
        }
    }
    let shown = &wrong[..wrong.len().min(8)];
    assert!(wrong.is_empty(), "{}:\n{}", wrong.len(), shown.join("\n"));
}
