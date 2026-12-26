//! What was spent, as every frontend says it.

use serde_json::{Value, json};

use super::story::Line;

/// A count of tokens, abbreviated once it stops fitting.
pub(super) fn thousands(count: f64) -> String {
    if count < 1e3 {
        format!("{count:.0}")
    } else if count < 1e6 {
        format!("{:.1}k", count / 1e3)
    } else {
        format!("{:.2}M", count / 1e6)
    }
}

/// How long something took: cut to the unit it is in, never rounded past it.
pub(super) fn lasting(seconds: f64) -> String {
    let whole = seconds as u64;
    if seconds < 60.0 {
        format!("{whole}s")
    } else if seconds < 3600.0 {
        format!("{}m{:02}s", whole / 60, whole % 60)
    } else {
        format!("{}h{:02}m", whole / 3600, whole % 3600 / 60)
    }
}

/// A sum of dollars, to four places while it is under a cent: what cost something never reads as
/// though it had not.
pub(super) fn money(dollars: f64) -> String {
    if dollars >= 100.0 {
        let whole = format!("{dollars:.0}");
        let mut said = String::new();
        for (at, one) in whole.chars().enumerate() {
            if at > 0 && (whole.len() - at) % 3 == 0 {
                said.push(',');
            }
            said.push(one);
        }
        format!("${said}")
    } else if dollars >= 0.01 {
        format!("${dollars:.2}")
    } else if dollars > 0.0 {
        format!("${dollars:.4}")
    } else {
        "$0.00".to_owned()
    }
}

/// What a chat spent, with each figure also said as a person reads it. One not known is said as
/// "", and never as nothing spent.
pub fn labelled(spent: Option<&Line>) -> Value {
    let Some(spent) = spent else {
        return Value::Null;
    };
    let said = |name: &str, says: fn(f64) -> String| {
        let one = spent.get(name).and_then(Value::as_f64);
        json!(one.map_or(String::new(), says))
    };
    let mut labelled = spent.clone();
    labelled.insert("money".into(), said("cost", money));
    labelled.insert("tokens".into(), said("output_tokens", thousands));
    labelled.insert("worked".into(), said("seconds", lasting));
    Value::Object(labelled)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn figures_are_said_to_be_read_at_a_glance() {
        let table = [
            (0.0, "$0.00", "0", "0s"),
            (0.004, "$0.0040", "0", "0s"),
            (0.42, "$0.42", "0", "0s"),
            (59.99, "$59.99", "60", "59s"),
            (99.999, "$100.00", "100", "1m39s"),
            (999.4, "$999", "999", "16m39s"),
            (3599.9, "$3,600", "3.6k", "59m59s"),
            (3661.0, "$3,661", "3.7k", "1h01m"),
            (1_234_567.0, "$1,234,567", "1.23M", "342h56m"),
        ];
        for (one, dollars, tokens, lasts) in table {
            let said = (money(one), thousands(one), lasting(one));
            assert_eq!(said, (dollars.into(), tokens.into(), lasts.into()), "{one}");
        }
        assert_eq!(labelled(None), Value::Null);
        let spent = json!({"output_tokens": 1500}).as_object().unwrap().clone();
        let said = json!({"output_tokens": 1500, "money": "", "tokens": "1.5k", "worked": ""});
        assert_eq!(labelled(Some(&spent)), said);
    }
}
