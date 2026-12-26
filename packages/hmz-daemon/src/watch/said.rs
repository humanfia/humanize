//! How a run's figures are said: tokens, time and money.

use super::bill::{Counted, Spend};

/// What separates the parts of a line of figures.
const DOT: &str = " · ";

/// A count of tokens, abbreviated once it stops fitting a status line.
pub fn thousands(count: f64) -> String {
    match count {
        _ if count < 1e3 => format!("{count:.0}"),
        _ if count < 1e6 => format!("{:.1}k", count / 1e3),
        _ => format!("{:.2}M", count / 1e6),
    }
}

/// How long something has been going, cut to its two greatest units.
pub fn lasting(seconds: f64) -> String {
    let whole = seconds.max(0.0) as u64;
    match whole {
        0..60 => format!("{whole}s"),
        60..3600 => format!("{}m{:02}s", whole / 60, whole % 60),
        _ => format!("{}h{:02}m", whole / 3600, whole % 3600 / 60),
    }
}

/// Dollars, to four places under a cent and none from a hundred; `$?` for a bill nobody can read.
pub fn money(dollars: f64) -> String {
    if !dollars.is_finite() {
        return "$?".to_owned();
    }
    match dollars {
        _ if dollars >= 100.0 => {
            let whole = format!("{dollars:.0}");
            let mut said = String::new();
            for (at, digit) in whole.chars().enumerate() {
                if at > 0 && (whole.len() - at).is_multiple_of(3) {
                    said.push(',');
                }
                said.push(digit);
            }
            format!("${said}")
        }
        _ if dollars >= 0.01 => format!("${dollars:.2}"),
        _ if dollars > 0.0 => format!("${dollars:.4}"),
        _ => "$0.00".to_owned(),
    }
}

/// A figure to a tenth, as the figures of a run carry one.
pub fn tenths(of: f64) -> f64 {
    format!("{of:.1}").parse().unwrap_or(of)
}

/// What a run has cost, in two lines: what went on each kind of token, then the bill and the
/// rate. Nothing before anything was spent. A figure that is only a floor is marked `+`.
pub fn tallied(spending: &[Spend], reckoning: &[Counted]) -> Vec<String> {
    let spent: u64 = spending.iter().map(|one| one.tokens).sum();
    if spent == 0 {
        return Vec::new();
    }
    let floored = |whole: bool| if whole { "" } else { "+" };
    let billed: Vec<f64> = spending.iter().filter_map(|one| one.dollars).collect();
    let costing = if billed.is_empty() {
        String::new()
    } else {
        let whole = billed.len() == spending.len();
        let sum = money(billed.iter().sum());
        format!("{sum}{}{DOT}", floored(whole))
    };
    let kinds: Vec<String> = reckoning
        .iter()
        .map(|one| {
            let tokens = thousands(one.tokens);
            format!("{} {tokens}{}", one.kind, floored(one.whole))
        })
        .collect();
    let kinds = if kinds.is_empty() {
        format!("{} tokens", thousands(spent as f64))
    } else {
        kinds.join(DOT)
    };
    let rate: f64 = spending.iter().map(|one| one.rate).sum();
    vec![kinds, format!("{costing}{rate:.0} out/s")]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn figures_are_said_as_every_frontend_says_them() {
        let counts = [0.0, 999.0, 1000.0, 1250.0, 999_999.0, 1e6, 12_345_678.0];
        let said = ["0", "999", "1.0k", "1.2k", "1000.0k", "1.00M", "12.35M"];
        assert_eq!(counts.map(thousands), said);
        let long = [0.0, 59.9, 60.0, 61.0, 3599.9, 3600.0, 36_061.0];
        let said = ["0s", "59s", "1m00s", "1m01s", "59m59s", "1h00m", "10h01m"];
        assert_eq!(long.map(lasting), said);
        let bills = [0.0, 0.0012, 0.01, 1.999, 99.5, 100.0, 1_234_567.8];
        let said = [
            "$0.00",
            "$0.0012",
            "$0.01",
            "$2.00",
            "$99.50",
            "$100",
            "$1,234,568",
        ];
        assert_eq!(bills.map(money), said);
        assert_eq!(money(f64::INFINITY), "$?");
        assert_eq!([0.05, 0.25, 0.35, 12.34].map(tenths), [0.1, 0.2, 0.3, 12.3]);
    }
}
