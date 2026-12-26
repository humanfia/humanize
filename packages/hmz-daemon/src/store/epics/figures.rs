//! A bill of runs of which not everything may be priced, as every frontend says it.

use crate::hosts::figures::words;

/// A bill: `complete` where it is all of it, rather than what of it could be counted.
pub(super) fn money(dollars: f64, complete: bool) -> String {
    if complete {
        words::money(dollars)
    } else if !dollars.is_finite() || dollars <= 0.0 {
        "$?".to_owned()
    } else {
        format!("{}+", words::money(dollars))
    }
}

#[cfg(test)]
mod tests {
    use super::words::{lasting, thousands};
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
