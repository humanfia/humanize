//! How a run came to its end: one reading, for its end said and its record alike.

use serde_json::{Map, Value};

use crate::seam::Failure;
use crate::seam::run::Outcome;

/// How it did.
#[derive(Debug, Clone, Default, PartialEq)]
pub struct End {
    /// `done`, `stopped`, `refused`, `budget`, `failed` or `crashed`.
    pub how: &'static str,
    /// Why, for whoever reads it.
    pub why: String,
    /// The class of the flow API it ended with, and what that adds to its message.
    pub error: String,
    pub fields: Map<String, Value>,
    /// What a flow returned.
    pub result: Value,
}

impl End {
    /// How its record says it ended.
    pub fn recorded(&self) -> &'static str {
        match self.how {
            "done" => "done",
            "stopped" | "budget" => "stopped",
            _ => "failed",
        }
    }
}

/// What a flow raises to refuse its run, by the name its class has.
const REFUSES: &str = "hmz.sdk._internal.model.Refused";

/// What no flow raised as one of the flow API's own: an exception of another kind, and a
/// conversation with a process that went wrong.
fn crashes(kind: &str) -> bool {
    matches!(
        kind,
        "Raised"
            | "InternalError"
            | "ParseError"
            | "InvalidRequest"
            | "MethodNotFound"
            | "InvalidParams"
            | "NotFound"
            | "Conflict"
            | "TooLarge"
            | "ProtocolMismatch"
            | "ValueError"
            | "TypeError"
    )
}

fn budgeted(kind: &str) -> bool {
    matches!(
        kind,
        "BudgetExceeded" | "DurationExceeded" | "CostExceeded" | "OutputTokensExceeded"
    )
}

/// The first of these it is: stopped from outside, refused, out of its budget, failed by an
/// exception of the flow API, and crashed by anything else.
pub fn ending(said: Result<Outcome, Failure>) -> End {
    let why = match said {
        Ok(Outcome::Done(result)) => {
            return End {
                how: "done",
                result,
                ..End::default()
            };
        }
        Ok(Outcome::Stopped) => {
            return End {
                how: "stopped",
                ..End::default()
            };
        }
        Err(why) => why,
    };
    let kind = why.kind.as_str();
    let text = |name: &str| why.fields.get(name).and_then(Value::as_str);
    let raised = text("type").filter(|_| kind == "Raised");
    if why.is_cancelled() || raised == Some("KeyboardInterrupt") {
        return End {
            how: "stopped",
            ..End::default()
        };
    }
    // What went wrong here is answered with a code of its own, and turned nothing down.
    let internal = why.code.is_some_and(|code| code < 0);
    // What a flow refused its run for, by a class of its own that may be another kind as well.
    let of = text("refused").filter(|_| !internal);
    // A limit that cannot count what is spent against it ends its run as one refused.
    let refused = of.is_some()
        || why.code.is_some()
        || matches!(kind, "Refused" | "CostUnknown")
        || raised == Some(REFUSES);
    let kind = of.unwrap_or(kind);
    let how = match kind {
        _ if internal => "crashed",
        _ if refused => "refused",
        _ if budgeted(kind) => "budget",
        _ if crashes(kind) => "crashed",
        _ => "failed",
    };
    // A refusal names what of the flow API it came of, but for a budget spent.
    let named = match how {
        "refused" => !matches!(kind, "" | "Refused") && !budgeted(kind) && !crashes(kind),
        how => how != "crashed",
    };
    let own = match kind {
        _ if !named => None,
        "EnvCommandFailed" => why.fields.get_key_value("returncode"),
        _ if budgeted(kind) => why.fields.get_key_value("own"),
        _ => None,
    };
    let fields = own.map(|(name, value)| (name.clone(), value.clone()));
    End {
        how,
        fields: fields.into_iter().collect(),
        error: if named {
            kind.to_owned()
        } else {
            String::new()
        },
        why: match how {
            "failed" => format!("{kind}: {}", why.message),
            "crashed" => match (text("traceback"), text("type")) {
                (Some(said), _) if !said.trim().is_empty() => said.trim().to_owned(),
                (_, Some(kind)) => format!("{kind}: {}", why.message),
                _ => why.message.clone(),
            },
            _ => why.message.clone(),
        },
        result: Value::Null,
    }
}

#[cfg(test)]
mod tests {
    use serde_json::json;

    use super::*;
    use crate::rpc::RpcError;

    fn end(why: Failure) -> (&'static str, String, String, Value) {
        let said = ending(Err(why));
        (said.how, said.why, said.error, Value::Object(said.fields))
    }

    /// REQ-DAEMON-028: each way a run ends is told apart from the others.
    #[test]
    fn every_end_is_one_of_the_ways_there_are() {
        let done = ending(Ok(Outcome::Done(json!({"a": 1}))));
        assert_eq!((done.how, done.recorded()), ("done", "done"));
        assert_eq!(done.result, json!({"a": 1}));
        assert_eq!(ending(Ok(Outcome::Stopped)).how, "stopped");
        for (kind, how, recorded) in [
            ("Cancelled", "stopped", "stopped"),
            ("Refused", "refused", "failed"),
            ("CostUnknown", "refused", "failed"),
            ("CostExceeded", "budget", "stopped"),
            ("OutputTokensExceeded", "budget", "stopped"),
            ("DurationExceeded", "budget", "stopped"),
            ("BudgetExceeded", "budget", "stopped"),
            ("HarnessThrottled", "failed", "failed"),
            ("FlowException", "failed", "failed"),
            ("Raised", "crashed", "failed"),
            ("InternalError", "crashed", "failed"),
            ("ParseError", "crashed", "failed"),
        ] {
            let said = ending(Err(Failure::new(kind, "why")));
            assert_eq!((said.how, said.recorded()), (how, recorded), "{kind}");
        }
    }

    #[test]
    fn an_end_names_the_class_it_came_of_and_what_that_adds() {
        let data = |why: Failure| why.with("own", json!(true)).with("raised", json!("t1"));
        let words = String::from;
        assert_eq!(
            end(data(Failure::new("CostExceeded", "spent"))),
            (
                "budget",
                words("spent"),
                words("CostExceeded"),
                json!({"own": true})
            )
        );
        let failed = Failure::new("EnvCommandFailed", "ls failed").with("returncode", json!(2));
        assert_eq!(
            end(failed.with("stderr", json!("no"))),
            (
                "failed",
                words("EnvCommandFailed: ls failed"),
                words("EnvCommandFailed"),
                json!({"returncode": 2})
            )
        );
        // One refused by something of the flow API names it, but for a budget.
        let refused = |kind: &str| Failure {
            code: Some(409),
            ..Failure::new(kind, "no")
        };
        assert_eq!(
            end(refused("EnvUnavailable")),
            ("refused", words("no"), words("EnvUnavailable"), json!({}))
        );
        let unread = Failure::refused(503, "no").with("unreadable", json!(true));
        for why in [refused("CostExceeded"), unread] {
            assert_eq!(end(why), ("refused", words("no"), String::new(), json!({})));
        }
    }

    /// What went wrong here turned nothing down, whatever a client is answered with for it.
    #[test]
    fn an_internal_failure_is_no_refusal() {
        for why in [
            RpcError::internal("the disk is full").into(),
            Failure {
                code: Some(-32603),
                ..Failure::new("EnvUnavailable", "the disk is full")
            },
        ] {
            let said = end(why);
            assert_eq!((said.0, &*said.2), ("crashed", ""), "{}", said.1);
            assert!(said.1.ends_with("the disk is full"), "{}", said.1);
        }
        let turned: Failure = RpcError::conflict("it is held").into();
        assert_eq!(end(turned).0, "refused");
    }

    /// REQ-DAEMON-028: what a flow raises to stop or to refuse its run is no crash, however it is
    /// told from the class.
    #[test]
    fn a_run_is_stopped_or_refused_by_what_its_flow_raises() {
        let raised = |class: &str| {
            let raised = Failure::new("Raised", "declined").with("type", json!(class));
            ending(Err(raised.with("traceback", json!("Traceback ..."))))
        };
        let of = |said: &End| (said.how, said.recorded(), said.why.clone());
        let stopped = raised("KeyboardInterrupt");
        assert_eq!(of(&stopped), ("stopped", "stopped", String::new()));
        let refused = raised(REFUSES);
        assert_eq!(of(&refused), ("refused", "failed", "declined".to_owned()));
        assert_eq!((&*stopped.error, &*refused.error), ("", ""));
        assert_eq!(raised("theirs.Refused").how, "crashed");
        // Of another kind, it is what its kind is.
        let other = Failure::new("ValueError", "x").with("type", json!("KeyboardInterrupt"));
        assert_eq!(ending(Err(other)).how, "crashed");
    }

    /// REQ-FLOW-034: one that says it is a refusal is that before it is what its kind says, and is
    /// named by what it was raised from, but for a budget spent.
    #[test]
    fn req_flow_034_a_refusal_is_one_whatever_its_kind_is() {
        let said = |kind: &str, of: Option<&str>| {
            let why = Failure::new(kind, "no").with("own", json!(false));
            let why = why
                .with("returncode", json!(2))
                .with("type", json!("theirs.Stop"));
            end(match of {
                Some(of) => why.with("refused", json!(of)),
                None => why,
            })
        };
        let refused =
            |error: &str, fields: Value| ("refused", "no".to_owned(), error.to_owned(), fields);
        for (kind, of, error, fields) in [
            ("CostExceeded", "", "", json!({})),
            ("Raised", "HarnessThrottled", "HarnessThrottled", json!({})),
            (
                "Raised",
                "EnvCommandFailed",
                "EnvCommandFailed",
                json!({"returncode": 2}),
            ),
            ("HarnessError", "", "", json!({})),
            // What the contract has no such refusal name.
            ("Raised", "CostExceeded", "", json!({})),
            ("Raised", "Raised", "", json!({})),
        ] {
            assert_eq!(
                said(kind, Some(of)),
                refused(error, fields),
                "{kind} of {of:?}"
            );
        }
        // A worker that does not say it is read as it was.
        let spent = said("CostExceeded", None);
        assert_eq!((spent.0, &*spent.2), ("budget", "CostExceeded"));
        assert_eq!(said("Raised", None).0, "crashed");
    }

    /// The class a flow refuses its run with has the name it is told by here.
    #[test]
    fn a_refusal_is_known_by_the_name_of_its_class() {
        let python = concat!(env!("CARGO_MANIFEST_DIR"), "/../../.venv/bin/python");
        let says = "from hmz.sdk import Refused; print(Refused.__module__, Refused.__qualname__)";
        let mut asked = std::process::Command::new(python);
        let said = asked.args(["-c", says]).output().unwrap();
        let named = String::from_utf8(said.stdout).unwrap();
        assert_eq!(named.trim().replace(' ', "."), REFUSES);
    }

    #[test]
    fn a_crash_says_its_traceback_where_there_is_one() {
        let raised = Failure::new("Raised", "bad").with("type", json!("KeyError"));
        assert_eq!(end(raised.clone()).1, "KeyError: bad");
        let traced = raised.with("traceback", json!("Traceback ...\nKeyError: bad\n"));
        assert_eq!(end(traced).1, "Traceback ...\nKeyError: bad");
        assert_eq!(end(Failure::new("InternalError", "gone")).1, "gone");
    }
}
