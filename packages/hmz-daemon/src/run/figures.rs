//! Numbers as a message says them.

/// A number to six significant digits, as Python's `:g` writes it.
pub fn general(number: f64) -> String {
    if !number.is_finite() {
        return if number.is_nan() {
            "nan"
        } else if number > 0.0 {
            "inf"
        } else {
            "-inf"
        }
        .to_owned();
    }
    let said = format!("{number:.5e}");
    let (digits, power) = said.split_once('e').expect("an exponent is written");
    let power: i32 = power.parse().expect("and is a number");
    let trimmed = |said: &str| {
        if said.contains('.') {
            said.trim_end_matches('0').trim_end_matches('.').to_owned()
        } else {
            said.to_owned()
        }
    };
    if (-4..6).contains(&power) {
        let places = usize::try_from(5 - power).unwrap_or(0);
        return trimmed(&format!("{number:.places$}"));
    }
    let sign = if power < 0 { '-' } else { '+' };
    format!("{}e{sign}{:02}", trimmed(digits), power.abs())
}

/// Dollars, cut to what can be read at a glance.
pub fn money(dollars: f64) -> String {
    if !dollars.is_finite() {
        return "$?".to_owned();
    }
    if dollars >= 100.0 {
        let whole = format!("{dollars:.0}");
        let mut said = String::new();
        for (at, digit) in whole.chars().enumerate() {
            if at > 0 && (whole.len() - at) % 3 == 0 {
                said.push(',');
            }
            said.push(digit);
        }
        return format!("${said}");
    }
    if dollars >= 0.01 || dollars <= 0.0 {
        return format!("${:.2}", dollars.max(0.0));
    }
    format!("${dollars:.4}")
}

#[cfg(test)]
mod tests {
    use super::*;

    /// What Python wrote for the same numbers.
    #[test]
    fn numbers_are_written_as_python_writes_them() {
        for (number, said) in [
            (0.0, "0"),
            (1.0, "1"),
            (2.5, "2.5"),
            (0.1 + 0.2, "0.3"),
            (1e-4, "0.0001"),
            (1.5e-5, "1.5e-05"),
            (123456.0, "123456"),
            (1234567.0, "1.23457e+06"),
            (999999.5, "1e+06"),
            (1e100, "1e+100"),
            (0.00012345678, "0.000123457"),
            (f64::INFINITY, "inf"),
        ] {
            assert_eq!(general(number), said);
        }
        for (dollars, said) in [
            (0.0, "$0.00"),
            (0.0012, "$0.0012"),
            (0.01, "$0.01"),
            (1.239, "$1.24"),
            (99.999, "$100.00"),
            (100.4, "$100"),
            (1234.5, "$1,234"),
            (1234567.0, "$1,234,567"),
            (f64::NAN, "$?"),
        ] {
            assert_eq!(money(dollars), said);
        }
    }
}
