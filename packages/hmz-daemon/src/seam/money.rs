//! What is spent, and what may be.

use std::sync::{Arc, OnceLock};

use hmz_wire::harness::Strictness;
use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

/// How much of what was spent its price says, from the least known to the most.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Counting {
    Unknown,
    Accounted,
    #[default]
    Exact,
}

/// What a turn, a session, a call or a run spent.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct Usage {
    /// In USD: what was priced, and no less than was spent only where `counting` is exact.
    pub cost: f64,
    /// How much of `cost` is what a subscription's tokens would have cost through the API.
    pub api_equivalent: f64,
    pub output_tokens: u64,
    /// Of agents' turns, in seconds.
    pub duration: f64,
    pub counting: Counting,
}

impl Usage {
    /// Adds what was spent since. What is known of the sum is what is known of its least part.
    pub fn add(&mut self, more: Self) {
        self.cost += more.cost;
        self.api_equivalent += more.api_equivalent;
        self.output_tokens += more.output_tokens;
        self.duration += more.duration;
        self.counting = self.counting.min(more.counting);
    }
}

/// Where a turn reports what it spends, as it spends it.
pub trait UsageSink: Send + Sync {
    /// Adds what was spent since the last call.
    fn add(&self, more: Usage);
}

/// A limit, and whether a turn that reaches it runs to its end.
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Limit<T> {
    pub most: T,
    pub graceful: bool,
}

/// What a run, a call or a turn may spend. A limit absent is none.
#[derive(Debug, Clone, Copy, Default, PartialEq)]
pub struct Budget {
    /// In seconds.
    pub duration: Option<Limit<f64>>,
    /// In USD.
    pub cost: Option<Limit<f64>>,
    pub output_tokens: Option<Limit<u64>>,
}

impl Budget {
    pub fn is_unlimited(&self) -> bool {
        self.duration.is_none() && self.cost.is_none() && self.output_tokens.is_none()
    }

    /// As pydantic writes a `hmz.flows.Budget` in JSON.
    pub fn to_json(&self) -> Value {
        let graces = [
            self.duration.is_none_or(|one| one.graceful),
            self.cost.is_none_or(|one| one.graceful),
            self.output_tokens.is_none_or(|one| one.graceful),
        ];
        let graceful = if graces.iter().all(|one| *one == graces[0]) {
            json!(graces[0])
        } else {
            json!({"duration": graces[0], "cost": graces[1], "output_tokens": graces[2]})
        };
        json!({
            "duration": self.duration.map(|one| lasting(one.most)),
            "cost": self.cost.map(|one| if one.most.is_finite() {
                json!(one.most)
            } else {
                json!("Infinity")
            }),
            "output_tokens": self.output_tokens.map(|one| one.most),
            "graceful": graceful,
        })
    }
}

/// A bill as a person reads it: to four places while it is under a cent, since what cost a tenth of
/// one still cost something, and with a `+` where it is not the `whole` of it. One that is no
/// number nobody can read, nor one nothing of which could be priced.
pub fn spelled(dollars: f64, whole: bool) -> String {
    if !dollars.is_finite() || !whole && dollars <= 0.0 {
        return "$?".to_owned();
    }
    let more = if whole { "" } else { "+" };
    if dollars >= 100.0 {
        let digits = format!("{dollars:.0}");
        let mut said = String::new();
        for (at, one) in digits.chars().enumerate() {
            if at > 0 && (digits.len() - at).is_multiple_of(3) {
                said.push(',');
            }
            said.push(one);
        }
        return format!("${said}{more}");
    }
    let small = dollars > 0.0 && dollars < 0.01;
    let places = if small { 4 } else { 2 };
    format!("${:.places$}{more}", dollars.max(0.0))
}

/// How the budget of a run that picks an epic up is held: its cost limit is its line's, so that
/// what the line spent before it counts against it.
#[derive(Debug, Clone, PartialEq)]
pub struct Cap {
    /// As it was asked for.
    pub budget: Budget,
    /// How well the cost has to be known.
    pub level: Strictness,
    /// What is left of the budget, set as the epic is picked up: its line may have spent more
    /// since the run was admitted.
    pub left: Arc<OnceLock<Budget>>,
}

impl Cap {
    pub fn new(budget: Budget, level: Strictness) -> Self {
        Self {
            budget,
            level,
            left: Arc::default(),
        }
    }
}

/// Holds nothing back.
impl Default for Cap {
    fn default() -> Self {
        Self::new(Budget::default(), Strictness::Off)
    }
}

/// A duration as pydantic writes a `timedelta`: ISO 8601, a year being 365 days.
pub fn lasting(seconds: f64) -> String {
    let seconds = seconds.max(0.0);
    // Apart, since the longest there is counts more microseconds than a float tells apart.
    let part = (seconds.fract() * 1e6).round() as u128;
    lasting_micros(seconds as u128 * 1_000_000 + part)
}

/// The same, of a length in microseconds.
pub fn lasting_micros(micros: u128) -> String {
    let (whole, part) = (micros / 1_000_000, micros % 1_000_000);
    let (days, rest) = (whole / 86_400, whole % 86_400);
    let mut said = "P".to_owned();
    for (count, unit) in [(days / 365, 'Y'), (days % 365, 'D')] {
        if count > 0 {
            said.push_str(&format!("{count}{unit}"));
        }
    }
    if rest > 0 || part > 0 || whole == 0 {
        said.push('T');
        for (count, unit) in [(rest / 3600, 'H'), (rest / 60 % 60, 'M')] {
            if count > 0 {
                said.push_str(&format!("{count}{unit}"));
            }
        }
        if part > 0 {
            let part = format!("{part:06}");
            said.push_str(&format!("{}.{}S", rest % 60, part.trim_end_matches('0')));
        } else if rest % 60 > 0 || whole == 0 {
            said.push_str(&format!("{}S", rest % 60));
        }
    }
    said
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What the Python daemon wrote of the same dollars.
    #[test]
    fn a_bill_is_written_as_python_writes_it() {
        for (dollars, said) in [
            (0.0, "$0.00"),
            (0.000_04, "$0.0000"),
            (0.0012, "$0.0012"),
            (0.00123, "$0.0012"),
            (0.01, "$0.01"),
            (1.005, "$1.00"),
            (1.239, "$1.24"),
            (99.999, "$100.00"),
            (100.0, "$100"),
            (100.4, "$100"),
            (1234.5, "$1,234"),
            (1_234_567.0, "$1,234,567"),
            (1_234_567.5, "$1,234,568"),
        ] {
            assert_eq!(spelled(dollars, true), said);
            if dollars > 0.0 {
                assert_eq!(spelled(dollars, false), format!("{said}+"));
            }
        }
        for none in [f64::INFINITY, f64::NAN] {
            assert_eq!([spelled(none, true), spelled(none, false)], ["$?", "$?"]);
        }
        assert_eq!(spelled(0.0, false), "$?");
    }

    /// What pydantic 2 wrote for the same durations and budgets.
    #[test]
    fn budgets_are_written_as_pydantic_writes_them() {
        for (seconds, said) in [
            (0.0, "PT0S"),
            (1.0, "PT1S"),
            (59.5, "PT59.5S"),
            (60.0, "PT1M"),
            (3600.0, "PT1H"),
            (3661.25, "PT1H1M1.25S"),
            (86400.0, "P1D"),
            (90061.000001, "P1DT1H1M1.000001S"),
            (8e6, "P92DT14H13M20S"),
            (1e-6, "PT0.000001S"),
            (94_608_005.0, "P3YT5S"),
        ] {
            assert_eq!(lasting(seconds), said);
        }
        let hard = |most| Limit {
            most,
            graceful: false,
        };
        let budget = Budget {
            cost: Some(hard(f64::INFINITY)),
            ..Budget::default()
        };
        assert_eq!(
            budget.to_json(),
            json!({
                "duration": null, "cost": "Infinity", "output_tokens": null,
                "graceful": {"duration": true, "cost": false, "output_tokens": true},
            })
        );
    }
}
