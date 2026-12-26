//! Texts as Python spells them, which messages about environments are made of.

use unicode_general_category::{GeneralCategory, get_general_category};

/// The longest a command is in a message before it is cut short.
const SHOWN: usize = 120;

/// A text as `repr` writes it.
pub fn repr(text: &str) -> String {
    let quote = if text.contains('\'') && !text.contains('"') {
        '"'
    } else {
        '\''
    };
    let mut said = String::from(quote);
    for one in text.chars() {
        match one {
            '\n' => said.push_str("\\n"),
            '\r' => said.push_str("\\r"),
            '\t' => said.push_str("\\t"),
            '\\' => said.push_str("\\\\"),
            _ if one == quote => said.extend(['\\', one]),
            _ if printable(one) => said.push(one),
            _ => said.push_str(&match u32::from(one) {
                code @ ..=0xff => format!("\\x{code:02x}"),
                code @ ..=0xffff => format!("\\u{code:04x}"),
                code => format!("\\U{code:08x}"),
            }),
        }
    }
    said.push(quote);
    said
}

fn printable(one: char) -> bool {
    use GeneralCategory as Of;
    one == ' '
        || !matches!(
            get_general_category(one),
            Of::Control
                | Of::Format
                | Of::Surrogate
                | Of::PrivateUse
                | Of::Unassigned
                | Of::LineSeparator
                | Of::ParagraphSeparator
                | Of::SpaceSeparator
        )
}

/// A number as `:g` writes it.
pub fn general(number: f64) -> String {
    let trimmed = |said: &str| match said.contains('.') {
        true => said.trim_end_matches('0').trim_end_matches('.').to_owned(),
        false => said.to_owned(),
    };
    let scientific = format!("{number:.5e}");
    let Some((digits, power)) = scientific.split_once('e') else {
        return scientific;
    };
    let power: i32 = power.parse().unwrap_or(0);
    if (-4..6).contains(&power) {
        let after = usize::try_from(5 - power).unwrap_or(0);
        return trimmed(&format!("{number:.after$}"));
    }
    let sign = if power < 0 { '-' } else { '+' };
    format!("{}e{sign}{:02}", trimmed(digits), power.abs())
}

/// Words as a shell would read them back.
pub fn joined(words: &[String]) -> String {
    let quoted = |word: &String| {
        let plain = |c: char| c.is_ascii_alphanumeric() || "_@%+=:,./-".contains(c);
        if !word.is_empty() && word.chars().all(plain) {
            return word.clone();
        }
        format!("'{}'", word.replace('\'', "'\"'\"'"))
    };
    words.iter().map(quoted).collect::<Vec<_>>().join(" ")
}

/// A command, short enough for a message.
pub fn shown(command: String) -> String {
    if command.chars().count() <= SHOWN {
        return command;
    }
    let kept: String = command.chars().take(SHOWN - 3).collect();
    format!("{kept}...")
}

/// What a command that failed said, on one line: its stderr, else its stdout, else its status.
pub fn said(status: i32, out: &str, err: &str) -> String {
    let said = [err.trim(), out.trim()];
    let said = said.into_iter().find(|one| !one.is_empty());
    let Some(said) = said else {
        return format!("exit {status}");
    };
    let ends = |one: char| {
        let ends = ['\n', '\r', '\x0b', '\x0c', '\x1c', '\x1d', '\x1e'];
        ends.contains(&one) || matches!(one, '\u{85}' | '\u{2028}' | '\u{2029}')
    };
    said.replace("\r\n", "\n").replace(ends, " ")
}
