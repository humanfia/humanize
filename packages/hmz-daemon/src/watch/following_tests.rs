use std::fs::OpenOptions;
use std::io::Write;
use std::path::Path;
use std::sync::atomic::{AtomicUsize, Ordering};

use crate::wire::harness::{
    DriverInfo, Profile, TallyEntry, Tallying, TraceSession, TracesCollectParams, Usage,
};
use async_trait::async_trait;

use super::*;
use crate::seam::Failure;
use crate::watch::bill::{Priced, Unpriced};

/// The logs of two harnesses whose rows say themselves what they spent: `all`, whose names for a
/// request hold across every log, and `one`, whose do not. A third, `mute`, keeps no logs to read.
pub(super) struct Rows;

#[async_trait]
impl Logs for Rows {
    fn harnesses(&self) -> Vec<String> {
        vec!["all".into(), "one".into()]
    }
    async fn info(&self, harness: &str) -> Option<DriverInfo> {
        let kinds = ["input", "output", "cache_read", "cache_write"];
        let info = DriverInfo {
            profile: Profile {
                name: harness.into(),
                logs: vec!["{ident}*.jsonl".into()],
                ..Profile::default()
            },
            models: None,
            accounts: None,
            mirror: None,
            adoption: None,
            tally: (harness != "mute").then(|| Tallying {
                kinds: kinds.map(|one| (one.into(), one.into())).into(),
                everywhere: harness == "all",
            }),
            install: None,
            traces: false,
            skills: false,
            counts: None,
        };
        ["all", "one", "mute"].contains(&harness).then_some(info)
    }
    async fn collect(
        &self,
        _harness: &str,
        _asked: &TracesCollectParams,
    ) -> Result<Vec<TraceSession>, Failure> {
        Ok(Vec::new())
    }
    async fn tally(
        &self,
        _harness: &str,
        rows: Vec<Map<String, Value>>,
    ) -> Result<Vec<TallyEntry>, Failure> {
        if rows.iter().any(|one| one.contains_key("odd")) {
            return Err(Failure::new("HarnessUnrecoverable", "it cannot be read"));
        }
        let rows = rows.into_iter().map(Value::Object);
        Ok(rows
            .map(|one| serde_json::from_value(one).unwrap())
            .collect())
    }
}

/// The prices that `tests/golden` was made with.
struct Recorded;

impl Pricing for Recorded {
    fn now(&self) -> Arc<dyn Priced> {
        Arc::new(Recorded)
    }
}

impl Priced for Recorded {
    fn tiered(&self, request: &Kinds, model: &str, hour: f64, tier: &str) -> Kinds {
        let of = |kind: &str| request.get(kind).copied().unwrap_or(0.0);
        let long = model == "big" && of("input") + of("cache_read") > 1000.0;
        let mark = if tier.is_empty() && long {
            "1000"
        } else {
            tier
        };
        if mark.is_empty() {
            return Kinds::new();
        }
        let hour = Some(("cache_write_1h".to_owned(), hour)).filter(|one| one.1 > 0.0);
        let marked = request.clone().into_iter().chain(hour);
        marked
            .map(|(kind, one)| (format!("{kind}>{mark}"), one))
            .collect()
    }
    fn cost(&self, model: &str, tokens: &Usage) -> Option<f64> {
        let rate = |kind: &str| match kind {
            "input" => 1.0,
            "output" => 5.0,
            "cache_read" => 0.1,
            "cache_write" => 1.25,
            _ => 0.0,
        };
        let whole: f64 = tokens
            .kinds
            .iter()
            .map(|(kind, one)| rate(kind) * one)
            .sum();
        let tiered: f64 = tokens.tiered.iter().flatten().map(|one| one.1).sum();
        let whole = whole + tokens.hour.unwrap_or(0.0) * 0.5 + tiered * 0.25;
        match model {
            "free" => None,
            "odd" => Some(f64::INFINITY),
            _ => Some(whole / 1e4),
        }
    }
}

pub(super) fn appends(at: &Path, rows: &[Value]) {
    let mut to = OpenOptions::new()
        .append(true)
        .create(true)
        .open(at)
        .unwrap();
    for row in rows {
        writeln!(to, "{row}").unwrap();
    }
}

/// Whether two are one but for how a sum of parts is rounded.
fn alike(one: &Value, other: &Value) -> bool {
    match (one, other) {
        (Value::Array(one), Value::Array(other)) => {
            one.len() == other.len() && one.iter().zip(other).all(|(one, other)| alike(one, other))
        }
        (Value::Object(one), Value::Object(other)) => {
            one.len() == other.len()
                && one
                    .iter()
                    .all(|(name, one)| other.get(name).is_some_and(|other| alike(one, other)))
        }
        (Value::Number(one), Value::Number(other)) => {
            let (one, other) = (one.as_f64().unwrap(), other.as_f64().unwrap());
            (one - other).abs() <= 1e-9 * one.abs().max(1.0)
        }
        (one, other) => one == other,
    }
}

/// What the Python daemon told of the same messages and logs, at the same moments.
#[tokio::test]
async fn figures_are_as_they_were() {
    let golden = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/golden");
    let said = std::fs::read_to_string(golden.join("figures.jsonl")).unwrap();
    for (case, line) in said.lines().enumerate() {
        let kept = tempfile::tempdir().unwrap();
        let line = line.replace("KEPT", kept.path().to_str().unwrap());
        let steps: Vec<Value> = serde_json::from_str(&line).unwrap();
        let following = Following::new(Arc::new(Rows), Arc::new(Recorded));
        let mut tallies = HashMap::new();
        for (at, step) in steps.iter().enumerate() {
            let now = step["now"].as_f64().unwrap_or(0.0);
            if let Some(name) = step["log"].as_str() {
                let log = kept.path().join(format!("{name}.jsonl"));
                appends(&log, step["rows"].as_array().unwrap());
            } else if let Some(run) = step["read"].as_u64() {
                let (tally, counting): &mut (Tally, Counting) = tallies.get_mut(&run).unwrap();
                tally.reads(&Rows, &counting.bill, || now).await;
            } else if let Some(run) = step["over"].as_u64() {
                following.ended(run, now);
                tallies.remove(&run);
            } else if step["say"]["type"] == "started" {
                let said = &step["say"];
                tallies.insert(number(said, "run"), following.begins(said));
            } else if step["say"].is_object() {
                following.told(&step["say"]);
            } else {
                let mut drawn = following.figures(now).unwrap();
                drawn.as_object_mut().unwrap().shift_remove("type");
                assert!(
                    alike(&drawn, &step["figures"]),
                    "case {case}, step {at}:\n{drawn}\n{}",
                    step["figures"]
                );
            }
        }
    }
}

/// Prices input and output alone, and nothing of a model called `unlisted`.
struct Listed;

impl Pricing for Listed {
    fn now(&self) -> Arc<dyn Priced> {
        Arc::new(Listed)
    }
}

impl Priced for Listed {
    fn tiered(&self, _request: &Kinds, _model: &str, _hour: f64, _tier: &str) -> Kinds {
        Kinds::new()
    }
    fn cost(&self, model: &str, tokens: &Usage) -> Option<f64> {
        let of = |kind: &str| tokens.kinds.get(kind).copied().unwrap_or(0.0);
        (model != "unlisted").then(|| of("input") * 1e-6 + of("output") * 5e-6)
    }
}

/// Each run of `following_told.json` is records with the moment each came, and between them what
/// the Python daemon worked out of those so far at the moment it was asked.
#[tokio::test]
async fn what_is_told_alone_is_worked_out_as_it_was() {
    let runs: Value = serde_json::from_str(include_str!("following_told.json")).unwrap();
    for (at, run) in runs.as_array().unwrap().iter().enumerate() {
        let following = Following::new(Arc::new(Rows), Arc::new(Listed));
        for step in run.as_array().unwrap() {
            let now = step["now"].as_f64().unwrap();
            if let Some(message) = step.get("told") {
                following.told(message);
                continue;
            }
            let mut said = following.figures(now).unwrap_or(Value::Null);
            if let Value::Object(said) = &mut said {
                said.shift_remove("type");
            }
            assert!(
                alike(&said, &step["figures"]),
                "run {at} at {now}:\n{said}\n{}",
                step["figures"]
            );
        }
    }
}

#[tokio::test]
async fn nothing_is_said_before_any_run() {
    let following = Following::new(Arc::new(Rows), Arc::new(Unpriced));
    following.told(&json!({"type": "run", "state": "idle", "run": 0}));
    assert_eq!(following.figures(1.0), None);
    following.told(&json!({"type": "run", "state": "running", "run": 2, "began": 1.0}));
    let said = following.figures(3.0).unwrap();
    assert_eq!((&said["run"], &said["elapsed"]), (&json!(2), &json!(2.0)));
    // Nor is a model named that took no tokens, or fewer.
    for (count, spending) in [(0, 0), (-5, 0), (5, 1)] {
        following.told(&json!({
            "type": "event", "run": 2, "agent": "ada", "session": "ada/1", "ident": "", "kind": "",
            "text": "", "whose": "", "tokens": {"m": count}, "spent": {"input": count}, "mono": 3.0,
        }));
        let said = following.figures(3.0).unwrap();
        assert_eq!(said["spending"].as_array().unwrap().len(), spending);
    }
}

/// A session of `ada`'s whose log is `<ident>.jsonl` under `kept`.
pub(super) fn seen(harness: &str, ident: &str, kept: &Path) -> Seen {
    Seen {
        agent: "ada".into(),
        harness: harness.into(),
        model: "big".into(),
        idents: [ident.to_owned()].into(),
        kept: kept.to_str().unwrap().into(),
        ..Seen::default()
    }
}

pub(super) fn row(request: &str, output: u64) -> Value {
    json!({
        "model": null, "tokens": output, "kinds": {"output": output}, "request": request,
        "written": null, "hour": 0, "tier": "",
    })
}

/// A run follows its own logs as they grow, and once more as it ends.
#[tokio::test]
async fn a_run_is_followed_until_its_last_turn_is_in() {
    let kept = tempfile::tempdir().unwrap();
    let following = Arc::new(Following::new(Arc::new(Rows), Arc::new(Unpriced)));
    assert_eq!(following.figures(mono()), None);
    let (sends, mut told) = tokio::sync::mpsc::unbounded_channel();
    let teller = following.clone();
    let telling = tokio::spawn(async move {
        let tells = |one: Option<Value>| match one {
            Some(one) => sends.send(one).is_ok(),
            None => !sends.is_closed(),
        };
        teller.tells(tells).await;
    });
    let began = mono();
    following.told(&json!({"type": "run", "state": "running", "run": 1, "began": began}));
    following.told(&json!({
        "type": "opened", "run": 1, "key": "ada/1", "agent": "ada", "cli": "all", "model": "big",
        "counts": ["output"], "person": false, "kept": kept.path(), "wall": 0.0,
    }));
    let event = |kind: &str| {
        json!({
            "type": "event", "run": 1, "agent": "ada", "session": "ada/1", "ident": "s1",
            "kind": kind, "text": "", "whose": "", "tokens": {}, "spent": {}, "mono": mono(),
        })
    };
    following.told(&event("begins"));
    appends(&kept.path().join("s1.jsonl"), &[row("r1", 7)]);
    // Told while the turn goes, before its harness said anything of what it spent.
    let spent = loop {
        let figures = told.recv().await.unwrap();
        if figures["spending"] != json!([]) {
            break figures;
        }
    };
    assert_eq!(spent["spending"][0]["tokens"], 7);
    assert_eq!(spent["agents"][0]["working"], true);
    let kinds = "input 0 · output 7 · cache_read 0 · cache_write 0";
    assert_eq!(spent["tally"][0], kinds);

    following.told(&event("ends"));
    appends(&kept.path().join("s1.jsonl"), &[row("r1", 7), row("r2", 5)]);
    following.told(&json!({"type": "ended", "run": 1, "mono": mono()}));
    let last = loop {
        let figures = told.recv().await.unwrap();
        if figures["spending"][0]["tokens"] == 12 {
            break figures;
        }
    };
    assert_eq!(
        (&last["ended"], &last["agents"][0]["working"]),
        (&json!(true), &json!(false))
    );
    // Read back long after, it still ended when it did.
    let late = Following::new(Arc::new(Rows), Arc::new(Unpriced));
    // Of whole seconds, between which nothing is rounded away.
    let began = began.floor() - 3600.0;
    late.told(&json!({"type": "started", "run": 1, "began": began}));
    late.told(&json!({"type": "ended", "run": 1, "mono": began + 120.0}));
    assert_eq!(late.figures(mono()).unwrap()["lasting"], "2m00s");
    // One that is over stands still.
    assert_eq!(following.figures(mono() + 60.0), Some(last));
    // Let go of, though its figures change no more.
    drop(told);
    tokio::time::timeout(Duration::from_secs(5), telling)
        .await
        .unwrap()
        .unwrap();
}

/// How often the prices were read.
#[derive(Default)]
struct Counted(AtomicUsize);

impl Pricing for Counted {
    fn now(&self) -> Arc<dyn Priced> {
        self.0.fetch_add(1, Ordering::Relaxed);
        Arc::new(Recorded)
    }
}

/// However many requests a log says, the prices are read once for them all.
#[tokio::test]
async fn prices_are_read_once_for_many_requests() {
    let kept = tempfile::tempdir().unwrap();
    let rows: Vec<Value> = (0..500).map(|one| row(&format!("r{one}"), 2)).collect();
    appends(&kept.path().join("s1.jsonl"), &rows);
    let prices = Arc::new(Counted::default());
    let following = Following::new(Arc::new(Rows), prices.clone());
    let (mut tally, counting) = following.begins(&json!({"run": 1, "began": 0.0}));
    lock(&counting.sessions).push(seen("all", "s1", kept.path()));
    tally.reads(&Rows, &counting.bill, || 1.0).await;
    let read = || prices.0.load(Ordering::Relaxed);
    assert_eq!(read(), 1);
    assert_eq!(
        following.figures(1.0).unwrap()["spending"][0]["tokens"],
        1000
    );
    // Nor again at every look, while nothing moves.
    assert_eq!(read(), 2);
    following.figures(3.0);
    assert_eq!(read(), 2);
    following.figures(6.0);
    assert_eq!(read(), 3);
    // Something that happened is a reason to, though it spent nothing.
    following.told(&json!({
        "type": "event", "run": 1, "agent": "ada", "session": "", "ident": "", "kind": "text",
        "text": "hello", "whose": "", "tokens": {}, "spent": {}, "mono": 6.5,
    }));
    following.figures(7.0);
    assert_eq!(read(), 4);
}

/// What each model was asked the price of last, by the prices of `Recorded`.
#[derive(Clone, Default)]
struct Noted(Arc<Mutex<HashMap<String, Usage>>>);

impl Pricing for Noted {
    fn now(&self) -> Arc<dyn Priced> {
        Arc::new(self.clone())
    }
}

impl Priced for Noted {
    fn tiered(&self, request: &Kinds, model: &str, hour: f64, tier: &str) -> Kinds {
        Recorded.tiered(request, model, hour, tier)
    }
    fn cost(&self, model: &str, tokens: &Usage) -> Option<f64> {
        lock(&self.0).insert(model.to_owned(), tokens.clone());
        Recorded.cost(model, tokens)
    }
}

/// A message a forked session's log says again is one message, where what the harness calls it
/// holds across every log, and one of each log where it does not.
#[tokio::test]
async fn a_message_said_again_in_the_log_of_a_fork_is_counted_once() {
    for (harness, tokens) in [("all", 12), ("one", 19)] {
        let kept = tempfile::tempdir().unwrap();
        appends(&kept.path().join("s1.jsonl"), &[row("r1", 7)]);
        appends(&kept.path().join("s2.jsonl"), &[row("r1", 7), row("r2", 5)]);
        let following = Following::new(Arc::new(Rows), Arc::new(Unpriced));
        let (mut tally, counting) = following.begins(&json!({"run": 1, "began": 0.0}));
        for ident in ["s1", "s2"] {
            lock(&counting.sessions).push(seen(harness, ident, kept.path()));
        }
        tally.reads(&Rows, &counting.bill, || 1.0).await;
        let spending = &following.figures(1.0).unwrap()["spending"];
        assert_eq!(spending[0]["tokens"], tokens, "{harness}");
    }
}

/// What a request said on several rows is priced apart for is read off the most any of them
/// said, once, at the tier the first of them named.
#[tokio::test]
async fn the_tier_of_a_request_said_on_several_rows_is_counted_once() {
    let kept = tempfile::tempdir().unwrap();
    let said = |request: &str, kinds: Value, hour: u64, tier: &str| {
        let each = kinds.as_object().unwrap().values();
        let tokens: u64 = each.map(|one| one.as_u64().unwrap()).sum();
        json!({
            "model": null, "tokens": tokens, "kinds": kinds, "request": request,
            "written": null, "hour": hour, "tier": tier,
        })
    };
    let long = |output: u64| {
        let kinds = json!({"input": 6, "cache_read": 2000, "cache_write": 40, "output": output});
        said("m1", kinds, 40, "")
    };
    let rows = [
        long(1),
        long(500),
        said("m2", json!({"input": 10, "output": 5}), 0, "fast"),
        said("m2", json!({"input": 10, "output": 9}), 0, ""),
    ];
    appends(&kept.path().join("s1.jsonl"), &rows);
    let prices = Noted::default();
    let following = Following::new(Arc::new(Rows), Arc::new(prices.clone()));
    let (mut tally, counting) = following.begins(&json!({"run": 1, "began": 0.0}));
    lock(&counting.sessions).push(seen("all", "s1", kept.path()));
    tally.reads(&Rows, &counting.bill, || 1.0).await;
    assert_eq!(
        following.figures(1.0).unwrap()["spending"][0]["tokens"],
        2565
    );
    let priced = serde_json::to_value(&lock(&prices.0)["big"]).unwrap();
    let expected = json!({
        "kinds": {"cache_read": 2000.0, "cache_write": 40.0, "input": 16.0, "output": 509.0},
        "hour": 40.0,
        "tiered": {
            "cache_read>1000": 2000.0, "cache_write>1000": 40.0, "cache_write_1h>1000": 40.0,
            "input>1000": 6.0, "input>fast": 10.0, "output>1000": 500.0, "output>fast": 9.0,
        },
    });
    assert_eq!(priced, expected);
}

/// A kind the harness counts, though its log never says it, is still one it counts once that log
/// is read: none of it, and not some that may be missing.
#[tokio::test]
async fn a_kind_the_log_does_not_say_is_counted_still() {
    let kept = tempfile::tempdir().unwrap();
    appends(&kept.path().join("s1.jsonl"), &[row("r1", 7)]);
    let following = Following::new(Arc::new(Rows), Arc::new(Unpriced));
    let (mut tally, counting) = following.begins(&json!({"run": 1, "began": 0.0}));
    let counts = ["output".to_owned(), "reasoning".to_owned()];
    lock(&counting.sessions).push(Seen {
        counts: counts.into(),
        ..seen("all", "s1", kept.path())
    });
    tally.reads(&Rows, &counting.bill, || 1.0).await;
    let figures = following.figures(1.0).unwrap();
    let counted = figures["reckoning"].as_array().unwrap();
    let none = json!({"kind": "reasoning", "tokens": 0.0, "whole": true});
    assert!(counted.contains(&none), "{counted:?}");
}

/// A session whose harness nobody drives, or keeps no logs that say what was spent, is passed
/// over, and those after it are counted.
#[tokio::test]
async fn a_session_that_cannot_be_read_is_passed_over() {
    let kept = tempfile::tempdir().unwrap();
    let following = Following::new(Arc::new(Rows), Arc::new(Recorded));
    let (mut tally, counting) = following.begins(&json!({"run": 1, "began": 0.0}));
    for (harness, ident, output) in [("nobody", "s1", 5), ("mute", "s2", 6), ("all", "s3", 7)] {
        let log = kept.path().join(format!("{ident}.jsonl"));
        appends(&log, &[row(ident, output)]);
        lock(&counting.sessions).push(seen(harness, ident, kept.path()));
    }
    tally.reads(&Rows, &counting.bill, || 1.0).await;
    let spending = &following.figures(1.0).unwrap()["spending"];
    assert_eq!(spending.as_array().unwrap().len(), 1);
    assert_eq!(spending[0]["tokens"], 7);
}
