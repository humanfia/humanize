//! How a run's figures are said: tokens, time, money and bytes.

pub use crate::seam::money::spelled as money;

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
