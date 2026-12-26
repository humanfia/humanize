//! What epics spent, each figure said in words beside it.

use std::sync::Arc;

use serde_json::{Map, Value, json};
use time::OffsetDateTime;

use crate::epic::{self, Had};
use crate::hosts::figures::words::{lasting, thousands};
use crate::seam::money::spelled;

/// What a run spent, each figure said in words beside it: a cost not known in none.
pub fn labelled(spent: &Map<String, Value>) -> Map<String, Value> {
    let number = |name: &str| spent.get(name).and_then(Value::as_f64);
    let complete = spent.get("cost_complete") != Some(&json!(false));
    let cost = number("cost").map(|cost| spelled(cost, complete));
    let mut held = spent.clone();
    held.insert("money".into(), json!(cost.unwrap_or_default()));
    let tokens = number("output_tokens").map(thousands);
    held.insert("tokens".into(), json!(tokens.unwrap_or_default()));
    let worked = number("seconds").map(lasting);
    held.insert("worked".into(), json!(worked.unwrap_or_default()));
    held
}

/// What the runs of the last `days` days spent, as `runs.usage` answers it.
pub fn spending(runs: &[Arc<Had>], days: u32, now: OffsetDateTime) -> Value {
    let mut said = epic::spending(runs, days, now);
    let words = |one: &mut Value| {
        if let Some(spent) = one.as_object() {
            *one = Value::Object(labelled(spent));
        }
    };
    for name in ["days", "flows"] {
        said[name]
            .as_array_mut()
            .into_iter()
            .flatten()
            .for_each(words);
    }
    words(&mut said["whole"]);
    said["days_back"] = json!(days);
    said
}
