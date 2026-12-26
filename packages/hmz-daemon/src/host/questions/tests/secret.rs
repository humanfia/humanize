use std::path::Path;
use std::sync::Arc;

use serde_json::{Value, json};

use super::{Checking, asked, asks};
use crate::host::lines::doubles::{Flows, Held};
use crate::seam::run::{Ask, Checks};
use crate::session::lock;

fn is_written(at: &Path, text: &str) -> bool {
    let some = std::fs::read_dir(at).unwrap();
    some.map(|one| one.unwrap().path()).any(|one| {
        if one.is_dir() {
            return is_written(&one, text);
        }
        let held = std::fs::read(&one).unwrap_or_default();
        String::from_utf8_lossy(&held).contains(text)
    })
}

/// REQ-DAEMON-031, "A secret field": wherever a form has it, the flow gets the value, and no
/// client is told it, whether attached or later, nor one whose answer is refused, and it is not
/// written.
#[tokio::test(start_paused = true)]
async fn a_secret_of_any_field_is_only_the_flows() {
    let key = json!({"type": "string", "format": "password", "writeOnly": true});
    let named = json!({"type": "object", "properties": {"key": {"$ref": "#/$defs/Key"}}});
    let forms = [
        (json!({"type": "array", "items": key}), json!(["hush-1"])),
        (
            json!({"type": "object", "additionalProperties": key}),
            json!({"a": "hush-1"}),
        ),
        (
            json!({"type": "array", "items": named}),
            json!([{"key": "hush-1"}]),
        ),
        (
            json!({"anyOf": [{"type": "integer"}, {"type": "null"}, key]}),
            json!("hush-1"),
        ),
        (
            json!({"oneOf": [{"type": "string"}, named]}),
            json!({"key": "hush-1"}),
        ),
    ];
    for (form, given) in forms {
        for fails in [
            None,
            Some("cannot read hush-1"),
            Some("cannot read 'hush..."),
        ] {
            let held = Held::new(Flows::default());
            let (alice, bob) = (held.client("alice"), held.client("bob"));
            let run = held.started(&alice).await;
            let ask = Ask {
                prompt: "with which?".into(),
                schema: Some(json!({
                    "$defs": {"Key": key}, "type": "object", "properties": {"a": form},
                })),
                ..Ask::default()
            };
            let checks: Arc<dyn Checks> = Arc::new(Checking {
                fails,
                ..Checking::default()
            });
            let answer = asks(&run, ask, Some(checks)).await;
            let value = json!({"a": given});
            let said = json!({"question": asked(&alice).await, "value": value});
            let said = alice.asks("answer", said).await;
            assert_eq!(said["ok"], json!(fails.is_none()), "{said}");
            assert!(!said.to_string().contains("hush"), "{said}");
            if fails.is_none() {
                assert_eq!(answer.await.unwrap().unwrap(), value);
                assert_eq!(bob.of("answered").len(), 1);
            }
            let carol = held.client("carol");
            for client in [&alice, &bob, &carol] {
                let heard = Value::Array(lock(&client.heard).clone()).to_string();
                assert!(!heard.contains("hush"), "{form}: {heard}");
            }
            assert!(!is_written(held.root.path(), "hush"), "{form}");
        }
    }
}
