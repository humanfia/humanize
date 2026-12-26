//! Times as a record writes them, and as a person says them.
//!
//! What a person says is read by `dateparser`, on the interpreter the drivers run on: "in any
//! wording it reads" can be held to by asking it alone. A time written out whole is read here, so
//! that a program asking for one needs no interpreter.

use std::process::Stdio;
use std::sync::LazyLock;
use std::time::Duration;

use jiff::Timestamp;
use jiff::civil::DateTime;
use jiff::tz::TimeZone;
use regex::Regex;
use tokio::io::AsyncWriteExt;
use tokio::process::Command;

use crate::plugins::python;

/// How long the interpreter is given to answer, the first start of one reading it all off a disk.
const ANSWERING: Duration = Duration::from_secs(30);

/// Reads the texts handed over its standard input, and prints when each is, or why it reads none.
const READS: &str = r#"
import json, sys, warnings
warnings.filterwarnings("ignore")
said = json.load(sys.stdin.buffer)
try:
    import dateparser
except ImportError as why:
    json.dump(str(why), sys.stdout)
    sys.exit()
read = [dateparser.parse(one, settings={"RETURN_AS_TIMEZONE_AWARE": True}) for one in said]
json.dump([one and one.timestamp() for one in read], sys.stdout)
"#;

/// A date, a time and an offset, as every program writes them.
static WHOLE: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(
        r"^[1-9][0-9]{3}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-5][0-9]:[0-5][0-9](\.[0-9]{1,6})?(Z|\+00:00)$",
    )
    .expect("a pattern")
});

/// A moment a record holds, in epoch seconds, or None for what is not one.
pub fn moment(said: &str) -> Option<f64> {
    if let Ok(at) = said.parse::<Timestamp>() {
        return Some(seconds(at));
    }
    // Where the clocks go forward past a time, as though they had not yet; where they go back
    // over one, the first.
    let at: DateTime = said.parse().ok()?;
    let at = TimeZone::system().to_ambiguous_zoned(at).compatible();
    Some(seconds(at.ok()?.timestamp()))
}

fn seconds(at: Timestamp) -> f64 {
    at.as_microsecond() as f64 / 1e6
}

/// When each of some texts says, in epoch seconds, or None for one that says no time. Or why they
/// cannot be read at all.
pub async fn read(said: &[&str]) -> Result<Vec<Option<f64>>, String> {
    let whole = |said: &&str| WHOLE.is_match(said).then(|| moment(said)).flatten();
    let read: Vec<_> = said.iter().map(whole).collect();
    if read.iter().all(Option::is_some) {
        return Ok(read);
    }
    let python = tokio::task::spawn_blocking(python).await;
    let python = python.map_err(|why| why.to_string())??.program;
    let why = |why: String| format!("{} does not read times: {why}.", python.display());
    let mut child = Command::new(&python)
        .args(["-Pc", READS])
        .env("PYTHONDONTWRITEBYTECODE", "1")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .kill_on_drop(true)
        .spawn()
        .map_err(|one| why(one.to_string()))?;
    let mut to = child.stdin.take().expect("piped");
    let texts = serde_json::to_vec(said).expect("texts");
    let answered = tokio::time::timeout(ANSWERING, async {
        // One that ended without reading says why by how it did.
        let _ = to.write_all(&texts).await;
        drop(to);
        child.wait_with_output().await
    });
    let answered = answered
        .await
        .map_err(|_| why("it did not answer".into()))?;
    let answered = answered.map_err(|one| why(one.to_string()))?;
    let read: Result<Result<Vec<Option<f64>>, String>, _> = match &answered.stdout[..] {
        [b'"', ..] => serde_json::from_slice(&answered.stdout).map(Err),
        said => serde_json::from_slice(said).map(Ok),
    };
    let read = read.map_err(|_| why(format!("it ended with {}", answered.status)))?;
    let read = read.map_err(why)?;
    if read.len() == said.len() {
        Ok(read)
    } else {
        Err(why("it did not answer each".into()))
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Times written out whole, and what dateparser makes of each, in epoch seconds.
    const READ: &str = include_str!("../../tests/golden/when.tsv");

    /// REQ-DAEMON-038
    #[tokio::test]
    async fn a_time_written_out_whole_is_read_as_dateparser_reads_it() {
        for line in READ.lines() {
            let (said, expected) = line.split_once('\t').unwrap();
            assert!(WHOLE.is_match(said), "{said} is not read here");
            let read = read(&[said]).await.unwrap();
            assert_eq!(read, [expected.parse::<f64>().ok()], "{said}");
        }
    }

    #[test]
    fn moments_of_a_record() {
        assert_eq!(moment("2026-01-01T00:00:00+00:00"), Some(1_767_225_600.0));
        assert_eq!(moment("2026-01-01T00:00:00.250Z"), Some(1_767_225_600.25));
        assert_eq!(moment(""), None);
        assert_eq!(moment("yesterday"), None);
    }
}
