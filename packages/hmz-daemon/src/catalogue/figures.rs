//! How a run's figures are said: tokens, time, money and bytes.

/// Every kind of token, in the order a reader is shown them.
pub const KINDS: [&str; 5] = ["input", "output", "cache_read", "cache_write", "reasoning"];

const MINUTE: f64 = 60.0;
const HOUR: f64 = 3600.0;

/// A count of tokens, abbreviated once it stops fitting: `999`, `12.3k`, `2.35M`.
pub fn thousands(count: f64) -> String {
    if count < 1e3 {
        format!("{count:.0}")
    } else if count < 1e6 {
        format!("{:.1}k", count / 1e3)
    } else {
        format!("{:.2}M", count / 1e6)
    }
}

/// How long something has been going: `59s`, `1m00s`, `3h05m`. Cut rather than rounded, so that
/// a clock never counts past the unit it is in.
pub fn lasting(seconds: f64) -> String {
    let whole = |one: f64| one as i64;
    if seconds < MINUTE {
        return format!("{}s", whole(seconds));
    }
    let (unit, under, names) = if seconds < HOUR {
        (MINUTE, 1.0, ['m', 's'])
    } else {
        (HOUR, MINUTE, ['h', 'm'])
    };
    let rest = whole((seconds % unit / under).floor());
    let most = whole((seconds / unit).floor());
    format!("{most}{}{rest:02}{}", names[0], names[1])
}

/// An agent's name, cut down to what fits beside a transcript.
pub fn short(agent: &str) -> String {
    let (kind, tail) = agent.split_once('#').unwrap_or((agent, ""));
    if tail.is_empty() {
        return agent.chars().take(16).collect();
    }
    let mut backend = kind;
    for suffix in ["Agent", "CLI", "Code"] {
        backend = backend.strip_suffix(suffix).unwrap_or(backend);
    }
    let tail: String = tail.chars().take(4).collect();
    format!("{}#{tail}", backend.to_lowercase())
}

/// A bill: `$0.42`, to four places under a cent, with a `+` after one that is not `complete`,
/// and `$?` for one nobody can read, or of which nothing could be counted.
pub fn money(dollars: f64, complete: bool) -> String {
    if !dollars.is_finite() || !complete && dollars <= 0.0 {
        return "$?".to_owned();
    }
    let said = if dollars >= 100.0 {
        format!("${}", grouped(&format!("{dollars:.0}")))
    } else if dollars >= 0.01 {
        format!("${dollars:.2}")
    } else if dollars > 0.0 {
        format!("${dollars:.4}")
    } else {
        "$0.00".to_owned()
    };
    if complete { said } else { said + "+" }
}

/// Digits with a comma between each three.
fn grouped(digits: &str) -> String {
    let mut said = String::new();
    for (nth, one) in digits.chars().enumerate() {
        if nth > 0 && (digits.len() - nth).is_multiple_of(3) {
            said.push(',');
        }
        said.push(one);
    }
    said
}

/// A size in three digits and a unit: `912 kB`, `1.4 MB`.
pub fn sized(bytes: u64) -> String {
    let mut held = bytes as f64;
    let mut units = ["B", "kB", "MB", "GB", "TB"].into_iter().peekable();
    let mut unit = "";
    while let Some(next) = units.next() {
        unit = next;
        if held < 1e3 || units.peek().is_none() {
            break;
        }
        held /= 1e3;
    }
    if unit == "B" || held >= 10.0 {
        format!("{held:.0} {unit}")
    } else {
        format!("{held:.1} {unit}")
    }
}
