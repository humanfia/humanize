//! A date or a time, checked and spelled one way.

use std::sync::LazyLock;

use regex::Regex;

/// A date, a time or both as RFC 3339 has them, as Python's `isoformat` spells it with `Z` for
/// UTC; None for one there is not.
pub fn read(raw: &str) -> Option<String> {
    static FORM: LazyLock<Regex> = LazyLock::new(|| {
        let date = r"(?<y>[0-9]{4})-(?<m>[0-9]{2})-(?<d>[0-9]{2})";
        let time = r"(?<h>[0-9]{2}):(?<n>[0-9]{2})(?::(?<s>[0-9]{2})(?:\.(?<f>[0-9]+))?)?";
        let zone = r"(?<z>[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])";
        let form = format!(
            "^(?:{date}(?:[Tt ]{time}{zone}?)?|{})$",
            time.replace("?<", "?<o")
        );
        Regex::new(&form).expect("a pattern")
    });
    let said = FORM.captures(raw)?;
    let text = |name: &str| {
        said.name(name)
            .or(said.name(&format!("o{name}")))
            .map(|one| one.as_str())
    };
    let number = |name: &str| text(name).map_or(0, |one| one.parse::<u32>().unwrap_or(0));
    let mut out = String::new();
    if let Some(year) = text("y") {
        let (year, month, day) = (year.parse::<i32>().ok()?, number("m"), number("d"));
        let month = time::Month::try_from(u8::try_from(month).ok()?).ok()?;
        time::Date::from_calendar_date(year, month, u8::try_from(day).ok()?).ok()?;
        if year == 0 {
            return None;
        }
        out += &raw[..10];
    }
    if text("h").is_none() {
        return Some(out);
    }
    if number("h") > 23 || number("n") > 59 || number("s") > 59 {
        return None;
    }
    if !out.is_empty() {
        out.push('T');
    }
    out += &format!("{:02}:{:02}:{:02}", number("h"), number("n"), number("s"));
    let part: String = text("f")
        .unwrap_or("")
        .chars()
        .chain("000000".chars())
        .take(6)
        .collect();
    if part != "000000" {
        out += &format!(".{part}");
    }
    match text("z") {
        None => {}
        Some("Z" | "z" | "+00:00" | "-00:00") => out.push('Z'),
        Some(zone) => out += zone,
    }
    Some(out)
}
