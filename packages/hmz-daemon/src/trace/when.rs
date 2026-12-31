//! Times as a record writes them, and as a person says them.
//!
//! What a person says is read by `dateparser`, on the Python the drivers run on: "in any
//! wording it reads" can be held to by asking it alone. A time written out whole is read here, so
//! that a program asking for one needs no interpreter.

use std::path::{Path, PathBuf};
use std::process::Stdio;
use std::sync::{Arc, LazyLock, Mutex};
use std::time::Duration;

use jiff::Timestamp;
use jiff::civil::DateTime;
use jiff::tz::TimeZone;
use regex::Regex;
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};
use tokio::process::{Child, ChildStdin, ChildStdout, Command};

use crate::places::Places;
use crate::plugins::python;
use crate::seam::reach::{Clock, SystemClock};
use crate::session::lock;

/// How long an interpreter is given to answer. A text that says no time has it load every language
/// that dateparser knows: seconds of a processor, and minutes where many share one.
const ANSWERING: Duration = Duration::from_secs(300);

/// How long an interpreter is kept for what is asked next, which it has loaded all that for.
const KEEPING: Duration = Duration::from_secs(60);

/// Reads the texts of each line of its standard input, and prints a line of when each is, or of
/// why it reads none.
const READS: &str = r#"
import json, sys, warnings
warnings.filterwarnings("ignore")
try:
    import dateparser
except ImportError as why:
    print(json.dumps(str(why)))
    sys.exit()
for said in sys.stdin.buffer:
    read = [
        dateparser.parse(one, settings={"RETURN_AS_TIMEZONE_AWARE": True})
        for one in json.loads(said)
    ]
    print(json.dumps([one and one.timestamp() for one in read]), flush=True)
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
    let at = TimeZone::system()
        .to_ambiguous_zoned_datetime(at)
        .compatible();
    Some(seconds(at.ok()?.timestamp()))
}

fn seconds(at: Timestamp) -> f64 {
    at.as_microsecond() as f64 / 1e6
}

/// An interpreter that reads times, until it is dropped.
struct Interpreter {
    program: PathBuf,
    child: Child,
    to: ChildStdin,
    said: BufReader<ChildStdout>,
}

impl Interpreter {
    fn starts(program: &Path) -> std::io::Result<Self> {
        let mut child = Command::new(program)
            .args(["-BPc", READS])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .kill_on_drop(true)
            .spawn()?;
        Ok(Self {
            program: program.to_owned(),
            to: child.stdin.take().expect("piped"),
            said: BufReader::new(child.stdout.take().expect("piped")),
            child,
        })
    }

    /// The line it answers one with, or None where it ended without.
    async fn asks(&mut self, line: &str) -> Option<String> {
        // One that has ended may have said why before.
        let _ = self.to.write_all(line.as_bytes()).await;
        let mut said = String::new();
        let read = self.said.read_line(&mut said).await;
        (read.is_ok() && said.ends_with('\n')).then_some(said)
    }
}

/// Reads times on an interpreter, which it keeps for a while.
pub struct Reader {
    places: Places,
    clock: Arc<dyn Clock>,
    /// The one that answered last, and how many had been kept before it.
    kept: Arc<Mutex<(u64, Option<Interpreter>)>>,
}

impl Reader {
    /// One on the Python the drivers of this home run on.
    pub fn of(places: &Places) -> Self {
        Self::by(places, Arc::new(SystemClock))
    }

    fn by(places: &Places, clock: Arc<dyn Clock>) -> Self {
        Self {
            places: places.clone(),
            clock,
            kept: Arc::default(),
        }
    }

    /// When each of some texts says, in epoch seconds, or None for one that says no time. Or why
    /// they cannot be read at all.
    pub async fn read(&self, said: &[&str]) -> Result<Vec<Option<f64>>, String> {
        let whole = |said: &&str| WHOLE.is_match(said).then(|| moment(said)).flatten();
        let read: Vec<_> = said.iter().map(whole).collect();
        if read.iter().all(Option::is_some) {
            return Ok(read);
        }
        let places = self.places.clone();
        let python = tokio::task::spawn_blocking(move || python(&places)).await;
        let python = python.map_err(|why| why.to_string())?;
        let python = python.map_err(|lacks| lacks.why)?;
        self.read_on(&python.program, said).await
    }

    async fn read_on(&self, program: &Path, said: &[&str]) -> Result<Vec<Option<f64>>, String> {
        let why = |why: String| format!("{} does not read times: {why}.", program.display());
        let line = serde_json::to_string(said).expect("texts") + "\n";
        let (one, answer) = tokio::select! {
            answered = self.asks(program, &line) => answered.map_err(why)?,
            () = self.clock.sleep(ANSWERING) => {
                return Err(why("it did not answer within 5 min".to_owned()));
            }
        };
        let read: Result<Vec<Option<f64>>, String> = if answer.starts_with('"') {
            Err(serde_json::from_str(&answer).unwrap_or(answer))
        } else {
            serde_json::from_str(&answer).map_err(|one| one.to_string())
        };
        let read = read.map_err(why)?;
        if read.len() != said.len() {
            return Err(why("it did not answer each".to_owned()));
        }
        self.keeps(one);
        Ok(read)
    }

    /// What an interpreter answers a line, and which did: the one kept where nobody has it now.
    async fn asks(&self, program: &Path, line: &str) -> Result<(Interpreter, String), String> {
        let kept = lock(&self.kept).1.take();
        if let Some(mut one) = kept.filter(|one| one.program == program)
            && let Some(answer) = one.asks(line).await
        {
            return Ok((one, answer));
        }
        let mut one = Interpreter::starts(program).map_err(|why| why.to_string())?;
        if let Some(answer) = one.asks(line).await {
            return Ok((one, answer));
        }
        let ended = one.child.wait().await.map_err(|why| why.to_string())?;
        Err(format!("it ended with {ended}"))
    }

    fn keeps(&self, one: Interpreter) {
        let number = {
            let mut kept = lock(&self.kept);
            *kept = (kept.0 + 1, Some(one));
            kept.0
        };
        let (clock, kept) = (self.clock.clone(), self.kept.clone());
        tokio::spawn(async move {
            clock.sleep(KEEPING).await;
            let mut kept = lock(&kept);
            if kept.0 == number {
                kept.1 = None;
            }
        });
    }
}

#[cfg(test)]
mod tests {
    use std::fs;
    use std::os::unix::fs::PermissionsExt;

    use nix::sys::signal::{Signal, kill};
    use nix::unistd::Pid;
    use tempfile::TempDir;
    use tokio::task::JoinHandle;

    use super::*;
    use crate::seam::fake::FakeClock;

    /// A `dateparser` that keeps who was asked what, and reads one wording. It answers nothing
    /// while there is a file `busy` beside it, and ends where it is told to.
    const DATEPARSER: &str = r#"
import datetime, os, pathlib, time
AT = pathlib.Path(__file__).parent
def parse(text, settings=None):
    with (AT / "heard").open("a") as to:
        to.write(f"{os.getpid()} {text}\n")
    while (AT / "busy").exists():
        time.sleep(0.005)
    if text == "end":
        os._exit(3)
    if text == "the epoch":
        return datetime.datetime.fromtimestamp(0, datetime.UTC)
"#;

    /// A reader on an interpreter of that `dateparser`.
    struct Bench {
        home: TempDir,
        clock: Arc<FakeClock>,
        reader: Arc<Reader>,
    }

    impl Bench {
        fn new() -> Self {
            let home = TempDir::new().unwrap();
            fs::write(home.path().join("dateparser.py"), DATEPARSER).unwrap();
            let beside = home.path().display();
            let says = format!("#!/bin/sh\nPYTHONPATH={beside} exec python3 \"$@\"\n");
            lays(&home.path().join("python3"), &says);
            let clock = FakeClock::new(false);
            let reader = Arc::new(Reader::by(&Places::under(home.path()), clock.clone()));
            Self {
                home,
                clock,
                reader,
            }
        }

        /// Asks for a time, and does not wait for it.
        fn asks(&self, said: &'static str) -> JoinHandle<Result<Vec<Option<f64>>, String>> {
            let (reader, home) = (self.reader.clone(), self.home.path().to_owned());
            tokio::spawn(async move { reader.read_on(&home.join("python3"), &[said]).await })
        }

        async fn reads(&self, said: &'static str) -> Result<Vec<Option<f64>>, String> {
            self.asks(said).await.unwrap()
        }

        /// Who was asked, and what, once that many times have been.
        async fn heard(&self, times: usize) -> Vec<(i32, String)> {
            let at = self.home.path().join("heard");
            let all = || fs::read_to_string(&at).unwrap_or_default();
            until("it is asked", || all().lines().count() >= times).await;
            let all = all();
            let all = all.lines().map(|one| one.split_once(' ').unwrap());
            all.map(|(pid, said)| (pid.parse().unwrap(), said.to_owned()))
                .collect()
        }

        fn is_busy(&self, busy: bool) {
            let at = self.home.path().join("busy");
            if busy {
                fs::write(at, "").unwrap();
            } else {
                fs::remove_file(at).unwrap();
            }
        }
    }

    /// Lays out a program that is run at once, which another process writes: none that this one
    /// starts meanwhile holds it open.
    fn lays(at: &Path, text: &str) {
        let from = at.with_extension("text");
        fs::write(&from, text).unwrap();
        fs::set_permissions(&from, fs::Permissions::from_mode(0o755)).unwrap();
        let cp = std::process::Command::new("cp")
            .arg("-p")
            .args([&from, at])
            .status();
        assert!(cp.unwrap().success());
    }

    async fn gone(pid: i32) {
        let is_gone = || kill(Pid::from_raw(pid), None).is_err();
        until("it is gone", is_gone).await;
    }

    async fn until(what: &str, is_so: impl Fn() -> bool) {
        for _ in 0..4000 {
            if is_so() {
                return;
            }
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
        panic!("never so: {what}");
    }

    /// REQ-DAEMON-038, "A time that cannot be read": it is said to be none however slow the machine
    /// is, where the interpreter takes minutes over it.
    #[tokio::test]
    async fn an_interpreter_that_takes_minutes_is_waited_for() {
        let bench = Bench::new();
        bench.is_busy(true);
        let asked = bench.asks("sometime");
        bench.heard(1).await;
        until("it is timed", || bench.clock.is_waited(ANSWERING)).await;
        bench.clock.passes(Duration::from_secs(290));
        tokio::time::sleep(Duration::from_millis(50)).await;
        bench.is_busy(false);
        assert_eq!(asked.await.unwrap(), Ok(vec![None]));
    }

    /// REQ-DAEMON-038: whoever asks hears of an interpreter that hangs, which is ended; and so is one
    /// that nobody waits for any more. Neither answers for what is asked next.
    #[tokio::test]
    async fn one_that_hangs_or_is_given_up_is_ended() {
        let bench = Bench::new();
        bench.reads("the epoch").await.unwrap();
        bench.is_busy(true);
        let asked = bench.asks("sometime");
        bench.heard(2).await;
        until("it is timed", || bench.clock.is_waited(ANSWERING)).await;
        bench.clock.passes(ANSWERING);
        let why = asked.await.unwrap().unwrap_err();
        assert!(why.ends_with("python3 does not read times: it did not answer within 5 min."));
        gone(bench.heard(2).await[1].0).await;

        let asked = bench.asks("sometime");
        let pid = bench.heard(3).await[2].0;
        asked.abort();
        gone(pid).await;
        bench.is_busy(false);
        assert_eq!(bench.reads("the epoch").await, Ok(vec![Some(0.0)]));
    }

    /// REQ-DAEMON-038: what is asked soon after is read by the interpreter that answered, which ends
    /// once nobody has asked for a minute.
    #[tokio::test]
    async fn an_interpreter_is_kept_for_what_is_asked_next() {
        let bench = Bench::new();
        assert_eq!(bench.reads("sometime").await, Ok(vec![None]));
        until("it is kept", || bench.clock.is_waited(KEEPING)).await;
        bench.clock.passes(Duration::from_secs(50));
        assert_eq!(bench.reads("the epoch").await, Ok(vec![Some(0.0)]));
        until("it is kept", || bench.clock.waiting(KEEPING) == 2).await;
        bench.clock.passes(Duration::from_secs(50));
        assert_eq!(bench.reads("sometime").await, Ok(vec![None]));
        let heard = bench.heard(3).await;
        let pid = heard[0].0;
        assert!(heard.iter().all(|one| one.0 == pid), "{heard:?}");
        until("it is kept", || bench.clock.waiting(KEEPING) == 2).await;
        bench.clock.passes(KEEPING);
        gone(pid).await;
        assert_eq!(bench.reads("the epoch").await, Ok(vec![Some(0.0)]));
    }

    /// REQ-DAEMON-038: one that ended since it was kept is no reason to read nothing; one that ends
    /// over what it is asked is.
    #[tokio::test]
    async fn one_that_ended_meanwhile_is_asked_anew() {
        let bench = Bench::new();
        bench.reads("the epoch").await.unwrap();
        let pid = bench.heard(1).await[0].0;
        kill(Pid::from_raw(pid), Signal::SIGKILL).unwrap();
        assert_eq!(bench.reads("the epoch").await, Ok(vec![Some(0.0)]));
        let why = bench.reads("end").await.unwrap_err();
        assert!(why.ends_with("it ended with exit status: 3."), "{why}");
    }

    /// REQ-DAEMON-038: two at once are each answered their own.
    #[tokio::test]
    async fn two_at_once_are_each_answered_their_own() {
        let bench = Bench::new();
        bench.reads("sometime").await.unwrap();
        bench.is_busy(true);
        let asked = [bench.asks("the epoch"), bench.asks("sometime")];
        bench.heard(3).await;
        bench.is_busy(false);
        let [one, two] = asked;
        assert_eq!(one.await.unwrap(), Ok(vec![Some(0.0)]));
        assert_eq!(two.await.unwrap(), Ok(vec![None]));
    }

    /// Times written out whole, and what dateparser makes of each, in epoch seconds.
    const READ: &str = include_str!("../../tests/golden/when.tsv");

    /// REQ-DAEMON-038
    #[tokio::test]
    async fn a_time_written_out_whole_is_read_as_dateparser_reads_it() {
        for line in READ.lines() {
            let (said, expected) = line.split_once('\t').unwrap();
            assert!(WHOLE.is_match(said), "{said} is not read here");
            let read = Reader::of(&Places::nowhere()).read(&[said]).await.unwrap();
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
