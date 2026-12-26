//! What must not leave this machine, taken out of what does.

use std::borrow::Cow;
use std::sync::LazyLock;

use regex::{Captures, Regex};
use serde_json::{Map, Value};

/// How much of one string a report carries: a longer one is a file somebody pasted.
const LONGEST: usize = 500;

static HOME: LazyLock<Regex> = LazyLock::new(|| pattern(r#"/(?:home|homes|Users)/[^/\s:'"]+"#));

/// What a failed command says of itself: its whole line, which of a coding agent's holds the
/// prompt.
static RAN: LazyLock<Regex> =
    LazyLock::new(|| pattern(r"(?s)Command\s+'.*?'\s+(?P<then>returned|timed out|died)"));

/// The shapes of a credential, in the order they are struck out in. What a pattern names `kept`
/// or `then` stands on either side of one, and stays.
static STRUCK: LazyLock<Vec<Regex>> = LazyLock::new(|| {
    let all = [
        // A user and a password in a URL.
        r#"(?P<kept>//)[^/\s@"'<>]+(?P<then>@)"#,
        // A token in a query string, by a name that ends there: `?max_tokens=` is a count.
        r#"(?i)(?P<kept>[?&](?:[a-z0-9.-]+[_-])?(?:access_token|token|api[_-]?key|key|secret|sig|signature|password|credential)=)[^&\s"'<>]+"#,
        // The vendors' own prefixes.
        r"\b(?:sk|pk|ghp|gho|ghu|ghs|ghr|github_pat|glpat|xai|xoxb|xoxp|hf)[-_][A-Za-z0-9_-]{12,}\b",
        r"\bAIza[A-Za-z0-9_-]{16,}\b",
        // A JSON web token.
        r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b",
        r"(?i)\b(?P<kept>bearer\s+)[A-Za-z0-9._~+/=-]{16,}",
        // A value something named itself, in JSON and in an environment.
        r#"(?i)(?P<kept>"[A-Za-z0-9_.-]*(?:token|secret|api[_-]?key|password|credential)"\s*:\s*")[^"]{4,}"#,
        r#"(?i)\b(?P<kept>[A-Za-z0-9_]*(?:token|secret|api[_-]?key|password|credential)=)[^\s"',}]{4,}"#,
    ];
    all.into_iter().map(pattern).collect()
});

fn pattern(said: &str) -> Regex {
    Regex::new(said).expect("a pattern of this file's")
}

/// A text with every credential in it struck out: what a report is put through, and all that an
/// exported bundle holds.
pub fn scrubbed(said: &str, instead: &str) -> String {
    let mut said = Cow::Borrowed(said);
    for pattern in STRUCK.iter() {
        let struck = pattern.replace_all(&said, |found: &Captures<'_>| {
            let of = |name| found.name(name).map_or("", |one| one.as_str());
            format!("{}{instead}{}", of("kept"), of("then"))
        });
        if let Cow::Owned(struck) = struck {
            said = Cow::Owned(struck);
        }
    }
    said.into_owned()
}

/// A text as a report may carry it: no home directory, credential or command line, and no more
/// of it than is read.
pub fn plainer(said: &str) -> String {
    let said = RAN.replace_all(said, "A command $then");
    let said = scrubbed(&HOME.replace_all(&said, "~"), "…");
    match said.char_indices().nth(LONGEST) {
        Some((cut, _)) => format!("{}…", &said[..cut]),
        None => said,
    }
}

/// The same of every text in a value, one by one: a document cut in the middle is none.
pub fn plainly(said: Value) -> Value {
    match said {
        Value::String(said) => Value::String(plainer(&said)),
        Value::Array(each) => each.into_iter().map(plainly).collect(),
        Value::Object(each) => {
            let each = each.into_iter();
            let each: Map<_, _> = each.map(|one| (plainer(&one.0), plainly(one.1))).collect();
            Value::Object(each)
        }
        other => other,
    }
}
