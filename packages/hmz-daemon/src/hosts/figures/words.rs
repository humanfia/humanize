//! How a count of tokens, a length of time and a bill are written.

/// A count of tokens, short enough for a status line.
pub fn thousands(count: f64) -> String {
    if count < 1e3 {
        format!("{count:.0}")
    } else if count < 1e6 {
        format!("{:.1}k", count / 1e3)
    } else {
        format!("{:.2}M", count / 1e6)
    }
}

/// How long something has been going, cut to a whole second or minute, never rounded up.
pub fn lasting(seconds: f64) -> String {
    let whole = seconds as u64;
    match whole {
        0..60 => format!("{whole}s"),
        60..3600 => format!("{}m{:02}s", whole / 60, whole % 60),
        _ => format!("{}h{:02}m", whole / 3600, whole % 3600 / 60),
    }
}

/// A bill: to four places under a cent, since a run that cost a tenth of one still cost
/// something, and `$?` where it is no number.
pub fn money(dollars: f64) -> String {
    if !dollars.is_finite() {
        "$?".to_owned()
    } else if dollars >= 100.0 {
        let whole = format!("{dollars:.0}");
        let mut said = String::from("$");
        for (at, digit) in whole.chars().enumerate() {
            if at > 0 && (whole.len() - at).is_multiple_of(3) {
                said.push(',');
            }
            said.push(digit);
        }
        said
    } else if dollars >= 0.01 {
        format!("${dollars:.2}")
    } else if dollars > 0.0 {
        format!("${dollars:.4}")
    } else {
        "$0.00".to_owned()
    }
}

/// A figure to one decimal place.
pub fn tenths(said: f64) -> f64 {
    format!("{said:.1}").parse().unwrap_or(said)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What the Python daemon wrote of the same figures.
    #[test]
    fn figures_are_written_as_they_were() {
        for (count, said) in [
            (0.0, "0"),
            (2.5, "2"),
            (999.4, "999"),
            (999.9, "1000"),
            (1000.0, "1.0k"),
            (1250.0, "1.2k"),
            (999_999.0, "1000.0k"),
            (1e6, "1.00M"),
            (12_345_678.0, "12.35M"),
        ] {
            assert_eq!(thousands(count), said);
        }
        for (seconds, said) in [
            (0.0, "0s"),
            (59.99, "59s"),
            (60.0, "1m00s"),
            (3599.9, "59m59s"),
            (3600.0, "1h00m"),
            (90_061.0, "25h01m"),
        ] {
            assert_eq!(lasting(seconds), said);
        }
        for (dollars, said) in [
            (0.0, "$0.00"),
            (0.00123, "$0.0012"),
            (0.01, "$0.01"),
            (1.005, "$1.00"),
            (99.999, "$100.00"),
            (100.0, "$100"),
            (1_234_567.5, "$1,234,568"),
            (f64::INFINITY, "$?"),
        ] {
            assert_eq!(money(dollars), said);
        }
        assert_eq!([tenths(0.25), tenths(0.35), tenths(7.0)], [0.2, 0.3, 7.0]);
    }
}
