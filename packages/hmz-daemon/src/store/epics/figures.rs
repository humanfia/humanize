//! Tokens, time and money, as every frontend says them.

/// A count of tokens, short enough for a status line.
pub(super) fn thousands(count: f64) -> String {
    if count < 1e3 {
        format!("{count:.0}")
    } else if count < 1e6 {
        format!("{:.1}k", count / 1e3)
    } else {
        format!("{:.2}M", count / 1e6)
    }
}

/// How long something went on, cut to the second.
pub(super) fn lasting(seconds: f64) -> String {
    let whole = seconds as u64;
    let (hours, minutes) = (whole / 3600, whole / 60);
    if minutes == 0 {
        format!("{whole}s")
    } else if hours == 0 {
        format!("{minutes}m{:02}s", whole % 60)
    } else {
        format!("{hours}h{:02}m", minutes % 60)
    }
}

/// A bill: `complete` where it is all of it, rather than what of it could be counted.
pub(super) fn money(dollars: f64, complete: bool) -> String {
    if !dollars.is_finite() || !complete && dollars <= 0.0 {
        return "$?".to_owned();
    }
    let said = if dollars >= 100.0 {
        let whole = format!("{dollars:.0}");
        let mut said = String::new();
        for (at, one) in whole.chars().enumerate() {
            if at > 0 && (whole.len() - at).is_multiple_of(3) {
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
    };
    if complete { said } else { format!("{said}+") }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What Python's `hmz.model.figures` said of the same numbers: a kind, a number, and it.
    #[test]
    fn figures_are_said_as_python_says_them() {
        let table = include_str!("figures.tsv");
        let mut checked = 0;
        for line in table.lines() {
            let [kind, number, said] = line.split('\t').collect::<Vec<_>>()[..] else {
                panic!("{line}");
            };
            let number: f64 = number.parse().unwrap();
            let ours = match kind {
                "thousands" => thousands(number),
                "lasting" => lasting(number),
                "money" => money(number, true),
                "partly" => money(number, false),
                kind => panic!("{kind}"),
            };
            assert_eq!(ours, said, "{line}");
            checked += 1;
        }
        assert!(checked >= 400, "{checked}");
    }
}
