//! Figures, against what Python said of the same.

use crate::hosts::figures::words::{lasting, thousands};
use crate::seam::money::spelled;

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
            "money" => spelled(number, true),
            "partly" => spelled(number, false),
            kind => panic!("{kind}"),
        };
        assert_eq!(ours, said, "{line}");
        checked += 1;
    }
    assert!(checked >= 400, "{checked}");
}
