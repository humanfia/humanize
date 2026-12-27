use std::time::Instant;

use async_trait::async_trait;
use proptest::prelude::*;

use super::*;

mod leaving;

/// A clock that stands where it is put, in milliseconds since the epoch.
struct Stood(Mutex<u64>);

#[async_trait]
impl Clock for Stood {
    fn now(&self) -> Instant {
        Instant::now()
    }
    fn wall(&self) -> SystemTime {
        SystemTime::UNIX_EPOCH + Duration::from_millis(*lock(&self.0))
    }
    async fn sleep(&self, _lasting: Duration) {}
}

/// When every test begins, in epoch seconds.
const BEGAN: f64 = 1_000.0;

struct Watched {
    kept: tempfile::TempDir,
    clock: Arc<Stood>,
    notices: Notices,
}

impl Watched {
    fn new() -> Self {
        Self::over(tempfile::tempdir().unwrap(), 1_000_000)
    }

    /// One that begins at `now`, over what one before it left.
    fn over(kept: tempfile::TempDir, now: u64) -> Self {
        let clock = Arc::new(Stood(Mutex::new(now)));
        let notices = Notices::by(clock.clone(), kept.path().join("hmz/notices.last"));
        Self {
            kept,
            clock,
            notices,
        }
    }

    /// One that looked first at `status`.
    fn at(status: &Value) -> Self {
        let made = Self::new();
        assert!(made.looks(status).is_empty());
        made
    }

    fn looks(&self, status: &Value) -> Vec<Value> {
        self.at_slot("", status)
    }

    fn at_slot(&self, slot: &str, status: &Value) -> Vec<Value> {
        *lock(&self.clock.0) += 2_000;
        let key = ("/w".to_owned(), slot.to_owned());
        self.notices.look(vec![(key, status.clone())])
    }

    fn kinds(&self, status: &Value) -> Vec<String> {
        let made = self.looks(status);
        made.iter().map(|one| text(one, "kind")).collect()
    }
}

fn stands(pending: Value, ended: Value) -> Value {
    json!({
        "state": "running", "flow": "ralph", "epic": "e1", "task": "fix it",
        "pending": pending, "ended": ended,
    })
}

fn over(how: &str, at: f64, why: &str) -> Value {
    json!({"how": how, "why": why, "epic": "e1", "at": at, "flow": "ralph", "task": "t"})
}

fn asked(question: &str, mode: &str) -> Value {
    json!({"question": question, "role": "outworlder", "text": "which?", "mode": mode})
}

fn idle() -> Value {
    stands(json!([]), Value::Null)
}

/// A status, with some members said anew.
fn with(mut status: Value, more: Value) -> Value {
    for (name, one) in more.as_object().unwrap() {
        status[name] = one.clone();
    }
    status
}

/// A chat standing at a turn, waiting for its next line where `listening` names the question.
fn chat(turn: &str, listening: Option<&str>) -> Value {
    let pending: Vec<Value> = listening.iter().map(|one| asked(one, "listen")).collect();
    with(
        stands(json!(pending), Value::Null),
        json!({"epic_kind": "chat", "flow": "", "epic": "", "chat": "c1", "turn": turn}),
    )
}

#[test]
fn what_stood_at_the_start_is_no_news() {
    let status = stands(json!([asked("q1", "ask")]), over("done", BEGAN - 1.0, ""));
    let watched = Watched::at(&status);
    assert!(watched.looks(&status).is_empty());
    assert!(watched.notices.since(0).0.is_empty());
    assert_eq!(watched.notices.last(), 0);
}

#[test]
fn an_epic_ending_is_told_by_how_it_did() {
    for (how, kind) in [
        ("done", "done"),
        ("stopped", "stopped"),
        ("failed", "failed"),
        ("crashed", "failed"),
        ("budget", "failed"),
        ("refused", "failed"),
    ] {
        let watched = Watched::at(&idle());
        let status = stands(json!([]), over(how, 5_000.0, "because"));
        let made = watched.looks(&status);
        assert_eq!(
            made,
            [json!({
                "id": 1_004_000, "kind": kind, "workspace": "/w", "slot": "", "epic": "e1",
                "chat": "", "flow": "ralph", "task": "t", "role": "", "text": "because",
                "at": 5_000.0,
            })]
        );
        assert_eq!(watched.notices.last(), 1_004_000);
        assert!(watched.looks(&status).is_empty());
    }
}

#[test]
fn another_epic_ending_after_is_another_notice() {
    let watched = Watched::at(&stands(json!([]), over("done", BEGAN - 1.0, "")));
    let status = stands(json!([]), over("failed", 5_000.0, ""));
    assert_eq!(watched.kinds(&status), ["failed"]);
}

#[test]
fn a_question_is_asked_and_a_flow_waiting_is_listening() {
    let watched = Watched::at(&stands(json!([asked("q1", "ask")]), Value::Null));
    let each = [("q1", "ask"), ("q2", "ask"), ("q3", "listen"), ("q4", "x")];
    let pending = json!(each.map(|(one, mode)| asked(one, mode)));
    let made = watched.looks(&stands(pending, Value::Null));
    let kinds: Vec<_> = made
        .iter()
        .map(|one| one["kind"].as_str().unwrap())
        .collect();
    assert_eq!(kinds, ["asked", "listening"]);
    assert_eq!(
        made[0],
        json!({
            "id": 1_004_000, "kind": "asked", "workspace": "/w", "slot": "", "epic": "e1",
            "chat": "", "flow": "ralph", "task": "fix it", "role": "outworlder",
            "text": "which?", "at": 1_004.0,
        })
    );
}

#[test]
fn each_turn_of_a_chat_done_is_told() {
    let watched = Watched::at(&chat("running", None));
    let first = watched.looks(&chat("done", Some("q1")));
    assert_eq!(first.len(), 1);
    let said = ["kind", "flow", "chat", "epic", "text"].map(|one| text(&first[0], one));
    assert_eq!(said, ["done", "chat", "c1", "", "which?"]);
    assert!(watched.looks(&chat("running", None)).is_empty());
    // What the agent asks in the middle of a turn is asked, and is not the turn done.
    let asking = with(
        chat("running", None),
        json!({"pending": [asked("q2", "ask")]}),
    );
    assert_eq!(watched.kinds(&asking), ["asked"]);
    assert_eq!(watched.kinds(&chat("done", Some("q3"))), ["done"]);
}

#[test]
fn a_chat_waiting_again_with_no_turn_taken_is_no_news() {
    let watched = Watched::at(&chat("running", None));
    assert_eq!(watched.kinds(&chat("done", Some("q1"))), ["done"]);
    for listening in [None, Some("q2"), Some("q3")] {
        assert!(watched.looks(&chat("done", listening)).is_empty());
    }
    watched.looks(&chat("running", None));
    assert_eq!(watched.kinds(&chat("done", Some("q4"))), ["done"]);
}

fn spent(output: u64, duration: &str) -> Value {
    json!({"usage": {"cost": 0.0, "output_tokens": output, "duration": duration}})
}

#[test]
fn a_turn_taken_between_two_looks_is_told_by_what_it_spent() {
    let unspent = with(chat("done", Some("q1")), spent(0, "PT0S"));
    let watched = Watched::at(&unspent);
    let next = with(chat("done", Some("q2")), spent(7, "PT1S"));
    assert_eq!(watched.kinds(&next), ["done"]);
    let next = with(chat("done", Some("q3")), spent(7, "PT1S"));
    assert!(watched.looks(&next).is_empty());
}

/// REQ-DAEMON-039: a look may find a turn done and nothing waiting yet, as the chat is about to
/// ask for its next line, or has been given an empty one and is closing.
#[test]
fn req_daemon_039_a_turn_done_is_told_though_a_look_found_nothing_waiting() {
    let named = json!({"flow": "", "epic": "", "chat": "c1"});
    let ended = json!({"ended": with(over("stopped", 5_000.0, ""), named)});
    for (first, later) in [("PT1S", "PT2S"), ("PT2S", "PT2S")] {
        let going = with(chat("running", None), spent(3, first));
        let between = with(chat("done", None), spent(7, later));
        for after in [
            with(chat("done", Some("q2")), spent(7, later)),
            with(chat("done", None), ended.clone()),
        ] {
            let watched = Watched::at(&going);
            for _ in 0..2 {
                assert!(watched.looks(&between).is_empty());
            }
            assert_eq!(watched.kinds(&after), ["done"]);
            assert!(watched.looks(&after).is_empty());
        }
    }
}

/// REQ-DAEMON-039: a turn that a chat took and ended with since it was last looked at is told, and
/// not what its last turn is only now said to have spent.
#[test]
fn req_daemon_039_a_chat_that_ends_is_told_of_a_turn_and_not_of_late_spending() {
    let named = json!({"flow": "", "epic": "", "chat": "c1"});
    let ended = json!({"ended": with(over("stopped", 5_000.0, ""), named)});
    let turns = |status: Value, turns: Value| match turns {
        Value::Null => status,
        turns => with(status, json!({ "turns": turns })),
    };
    // A runner of an earlier release counts none.
    for (first, last, kinds) in [
        (json!(1), json!(1), &[][..]),
        (json!(1), json!(2), &["done"]),
        (Value::Null, Value::Null, &[]),
    ] {
        let going = with(chat("running", None), spent(3, "PT0S"));
        let listening = with(chat("done", Some("q1")), spent(3, "PT1S"));
        let late = with(chat("done", Some("q1")), spent(9, "PT1S"));
        let closing = with(chat("done", None), spent(12, "PT1S"));
        let ended = turns(with(chat("done", None), ended.clone()), last);
        for looks in [&[][..], &[&late], &[&closing], &[&late, &closing]] {
            let zero = if first.is_null() {
                Value::Null
            } else {
                json!(0)
            };
            let watched = Watched::at(&turns(going.clone(), zero));
            assert_eq!(
                watched.kinds(&turns(listening.clone(), first.clone())),
                ["done"]
            );
            for one in looks {
                let one = turns((*one).clone(), first.clone());
                assert!(watched.looks(&one).is_empty(), "{one}");
            }
            assert_eq!(watched.kinds(&ended), kinds, "{looks:?}");
            assert!(watched.looks(&ended).is_empty());
        }
        // Nor is what was over when the daemon came any news.
        assert!(Watched::at(&ended).looks(&ended).is_empty());
    }
}

/// What a chat does next.
#[derive(Debug, Clone, Copy)]
enum Does {
    Turn,
    Command,
}

/// How a chat stands from one moment to the next, each with how many turns it has ended and
/// whether that is to be told by then: as it waits for its next line, and once it has ended. What a
/// turn spent is said while it goes, and more of it `late`, whatever the chat does by then. Its
/// runner `counts` its turns, or is of an earlier release.
fn moments(carried: bool, does: &[Does], (counts, late): (bool, u64)) -> Vec<Moment> {
    let host = json!({"pid": 1, "started": "1970-01-01T00:16:41Z", "run": 1});
    let (mut questions, mut spends, mut said) = (0, 0, Vec::new());
    let mut stands = |turn: &str, listens: bool, turns: u64, more: u64| {
        questions += usize::from(listens);
        let question = format!("q{questions}");
        let status = chat(turn, listens.then_some(question.as_str()));
        for more in [more, late] {
            spends += more;
            let usage = spent(spends, &format!("PT{turns}S"));
            let mut status = with(with(status.clone(), usage), host.clone());
            if counts {
                status["turns"] = json!(turns);
            }
            said.push((status, turns, listens));
            if turns == 0 {
                break;
            }
        }
    };
    let mut turns = 0;
    let first = (!carried).then_some(&Does::Turn);
    if carried {
        stands("done", false, 0, 0);
        stands("done", true, 0, 0);
    }
    for one in first.into_iter().chain(does) {
        // The line is taken, and nothing has come of it.
        if turns > 0 || carried {
            stands("done", false, turns, 0);
        }
        if matches!(one, Does::Turn) {
            stands("running", false, turns, 0);
            stands("running", false, turns, 3);
            turns += 1;
            stands("done", false, turns, 4);
        }
        stands("done", true, turns, 0);
    }
    stands("done", false, turns, 0);
    let (mut last, ..) = said.last().unwrap().clone();
    let named = json!({"flow": "", "epic": "", "chat": "c1"});
    last["usage"] = Value::Null;
    last["ended"] = with(over("stopped", 5_000.0, ""), named);
    last["ended"]["run"] = json!(1);
    said.push((last, turns, true));
    said
}

/// How a chat stands, how many turns it has ended, and whether those are to be told by then.
type Moment = (Value, u64, bool);

proptest! {
    #![proptest_config(ProptestConfig::with_cases(400))]

    /// REQ-DAEMON-039: whichever moments of a chat are looked at, a look that finds it waiting or
    /// ended tells that a turn is done where one has ended since the last that did, and once; and
    /// no other tells of anything. Of a runner that does not count them, a turn that a chat ended
    /// with may be missed where no look fell in it, one first seen when it has ended is taken to
    /// have ended in a turn, and none is told twice.
    #[test]
    fn req_daemon_039_every_turn_of_a_chat_is_told_whenever_it_is_looked_at(
        carried in any::<bool>(),
        does in prop::collection::vec(prop_oneof![Just(Does::Turn), Just(Does::Command)], 0..5),
        looked in prop::collection::vec(0_usize..3, 64),
        counts in any::<bool>(),
        late in 0_u64..3,
    ) {
        let watched = Watched::at(&json!({"attached": 0}));
        let (mut told, mut unseen) = (0, true);
        let moments = moments(carried, &does, (counts, if counts { late } else { 0 }));
        let last = moments.len() - 1;
        for (at, (status, turns, tells)) in moments.iter().enumerate() {
            // Each moment is passed over, or looked at once or twice.
            for _ in 0..looked[at].max(usize::from(at == last)) {
                let taken = std::mem::take(&mut unseen) && at == last && !counts;
                let due = taken || *tells && *turns > told;
                let kinds = watched.kinds(status);
                if due && at == last && !counts && kinds.is_empty() {
                    let after = moments.iter().position(|one| one.1 == *turns).unwrap();
                    let before = looked[..after].iter().rposition(|one| *one > 0);
                    let seen = before.is_some_and(|at| moments[at].0["turn"] == "running");
                    prop_assert!(before.is_some() && !seen, "{}", status);
                    return Ok(());
                }
                prop_assert_eq!(kinds, vec!["done"; usize::from(due)], "{} {}", at, status);
                if due {
                    told = *turns;
                }
            }
        }
        prop_assert_eq!(told, moments[last].1);
    }
}

#[test]
fn a_chat_another_host_carries_on_is_no_news_until_it_takes_a_turn() {
    let host = |pid: u64, question: &str, spent: Value| {
        let status = with(chat("done", Some(question)), spent);
        with(status, json!({"pid": pid, "started": pid}))
    };
    let watched = Watched::at(&host(1, "q1", spent(7, "PT1S")));
    assert!(watched.looks(&host(2, "q1", spent(0, "PT0S"))).is_empty());
    assert_eq!(watched.kinds(&host(2, "q2", spent(7, "PT1S"))), ["done"]);
    assert_eq!(watched.kinds(&host(3, "q1", spent(7, "PT1S"))), ["done"]);
}

#[test]
fn a_flow_named_chat_listens_and_stops_as_a_flow() {
    let named = json!({"epic_kind": "flow", "flow": "chat"});
    let watched = Watched::at(&with(idle(), named.clone()));
    let status = stands(json!([asked("q1", "listen")]), over("stopped", 5_000.0, ""));
    assert_eq!(
        watched.kinds(&with(status, named)),
        ["stopped", "listening"]
    );
}

#[test]
fn a_chat_ending_is_news_only_where_it_failed_or_ended_a_turn() {
    for (turn, how, kinds) in [
        ("done", "stopped", &[][..]),
        ("running", "stopped", &["done"]),
        ("done", "done", &[]),
        ("running", "done", &["done"]),
        ("done", "failed", &["failed"]),
        ("running", "crashed", &["failed"]),
    ] {
        let watched = Watched::at(&chat(turn, None));
        let named = json!({"flow": "", "epic": "", "chat": "c1"});
        let ended = with(over(how, 5_000.0, ""), named);
        let made = watched.looks(&with(chat("done", None), json!({"ended": ended})));
        let said: Vec<_> = made
            .iter()
            .map(|one| one["kind"].as_str().unwrap())
            .collect();
        assert_eq!(said, kinds, "{turn} {how}");
        assert!(
            made.iter()
                .all(|one| one["chat"] == "c1" && one["epic"] == "")
        );
    }
}

#[test]
fn a_host_first_seen_later_is_news_but_for_what_ended_before_the_start() {
    let watched = Watched::at(&idle());
    let old = stands(json!([]), over("done", 1.0, ""));
    assert!(watched.at_slot("exec:1", &old).is_empty());
    let new = stands(json!([]), over("done", 5_000.0, ""));
    assert_eq!(watched.at_slot("exec:2", &new)[0]["slot"], "exec:2");
}

#[test]
fn a_crash_is_told_by_the_last_line_of_why() {
    let watched = Watched::at(&idle());
    let why = "Traceback:\n  here\nValueError: no\n";
    let made = watched.looks(&stands(json!([]), over("crashed", 5_000.0, why)));
    assert_eq!(made[0]["text"], "ValueError: no");
}

#[test]
fn another_host_asking_a_question_of_the_same_id_is_news() {
    let host = |pid: u64| {
        let status = stands(json!([asked("q1", "ask")]), Value::Null);
        with(status, json!({"pid": pid, "started": pid}))
    };
    let watched = Watched::at(&host(1));
    assert!(watched.looks(&host(1)).is_empty());
    assert_eq!(watched.kinds(&host(2)), ["asked"]);
}

#[test]
fn a_host_that_would_not_answer_is_not_taken_for_one_that_went() {
    let watched = Watched::at(&idle());
    let ended = stands(json!([]), over("done", 5_000.0, ""));
    assert_eq!(watched.kinds(&ended), ["done"]);
    let silent = json!({"attached": 0, "flows": [], "calls": []});
    assert!(watched.looks(&silent).is_empty());
    assert!(watched.looks(&ended).is_empty());

    // Nor is a question it had, where what it did not say is said to be nothing.
    let asks = stands(json!([asked("q1", "ask")]), over("done", 5_000.0, ""));
    assert_eq!(watched.kinds(&asks), ["asked"]);
    let silent = json!({"attached": 0, "state": null, "pending": [], "ended": null});
    assert!(watched.looks(&silent).is_empty());
    assert!(watched.looks(&asks).is_empty());
}

/// REQ-DAEMON-039: a host of the daemon before, back or answering only after the first look, is
/// told of from there on, and of what ended since.
#[test]
fn a_host_left_running_is_no_news_whenever_it_comes_back() {
    let old = |status: Value| with(status, json!({"pid": 1, "started": "1970-01-01T00:15:00Z"}));
    let open = old(stands(json!([asked("q1", "ask")]), over("done", 950.0, "")));
    let watched = Watched::at(&json!({"attached": 0}));
    assert!(watched.looks(&open).is_empty());
    let more = json!([asked("q1", "ask"), asked("q2", "ask")]);
    assert_eq!(watched.kinds(&old(stands(more, Value::Null))), ["asked"]);

    let watched = Watched::at(&json!({"attached": 0}));
    let since = old(stands(json!([]), over("done", 1_003.0, "")));
    assert_eq!(watched.kinds(&since), ["done"]);
    // One started since is news, whenever it is first seen.
    let new = with(open, json!({"started": "1970-01-01T00:16:40Z"}));
    assert_eq!(watched.at_slot("exec:1", &new).len(), 1);
}

/// REQ-DAEMON-039: a question a host left running asked, or a turn it ended, once the daemon had
/// started is told of, though the host first answers later.
#[test]
fn what_a_host_left_running_came_to_meanwhile_is_told() {
    let old = |status: Value| with(status, json!({"pid": 1, "started": "1970-01-01T00:15:00Z"}));
    let at = |mode: &str, at: f64| with(asked("q1", mode), json!({"at": at}));
    let since = |status: Value| Watched::at(&json!({"attached": 0})).kinds(&old(status));
    let asks = |when: f64| stands(json!([at("ask", when)]), Value::Null);
    assert!(since(asks(BEGAN - 0.5)).is_empty());
    assert_eq!(since(asks(BEGAN)), ["asked"]);
    let flow = |when: f64| stands(json!([at("listen", when)]), Value::Null);
    assert_eq!(since(flow(BEGAN + 0.5)), ["listening"]);

    let chatted = |when: f64, usage: Value| {
        let pending = json!({"pending": [at("listen", when)]});
        with(with(chat("done", None), usage), pending)
    };
    assert_eq!(since(chatted(BEGAN + 0.5, spent(3, "PT1S"))), ["done"]);
    assert!(since(chatted(BEGAN - 0.5, spent(3, "PT1S"))).is_empty());
    // One that has taken no turn has ended none.
    assert!(since(chatted(BEGAN + 0.5, spent(0, "PT0S"))).is_empty());

    // The very first look comes a while after the daemon started, too.
    assert_eq!(Watched::new().kinds(&old(asks(BEGAN + 0.5))), ["asked"]);
}

/// REQ-DAEMON-039, "Starting a daemon": a host may have started in the second the daemon did, which
/// is all that is said of when, and what it says it asked before the daemon is no news still.
#[test]
fn a_question_open_before_a_daemon_of_the_same_second_is_no_news() {
    let asks = |mode: &str, when: f64| {
        let watched = Watched::over(tempfile::tempdir().unwrap(), 1_000_500);
        assert!(watched.looks(&json!({"attached": 0})).is_empty());
        let one = with(asked("q1", mode), json!({"at": when}));
        let of = json!({"pid": 1, "started": "1970-01-01T00:16:40Z", "pending": [one]});
        let host = if mode == "ask" {
            stands(Value::Null, Value::Null)
        } else {
            with(chat("done", None), spent(3, "PT1S"))
        };
        let status = with(host, of);
        let kinds = watched.kinds(&status);
        assert!(watched.looks(&status).is_empty(), "it is told once at most");
        kinds
    };
    assert!(asks("ask", 1_000.2).is_empty());
    assert_eq!(asks("ask", 1_000.7), ["asked"]);
    assert!(asks("listen", 1_000.2).is_empty());
    assert_eq!(asks("listen", 1_000.7), ["done"]);
}

/// REQ-DAEMON-039: how a host stood is held for as long as it runs, its link down or not, and no
/// longer: a daemon that runs for months sees a host for every chat.
#[test]
fn a_host_that_has_gone_is_forgotten_and_one_that_dials_again_is_no_news() {
    let mut ended = std::process::Command::new("true").spawn().unwrap();
    ended.wait().unwrap();
    let host = |pid: u32| {
        let open = stands(json!([asked("q1", "ask")]), over("done", 5_000.0, ""));
        with(
            open,
            json!({"pid": pid, "started": "1970-01-01T00:16:43Z", "calls": ["much"]}),
        )
    };
    let watched = Watched::at(&idle());
    let stood = || {
        let state = lock(&watched.notices.state);
        let stood = state.stood.as_ref().unwrap();
        let mut stood: Vec<_> = stood
            .iter()
            .map(|one| (one.0.1.clone(), one.1.clone()))
            .collect();
        stood.sort_by(|one, other| one.0.cmp(&other.0));
        stood
    };
    let up = host(std::process::id());
    assert_eq!(watched.at_slot("chat:up", &up).len(), 2);
    for k in 0..50 {
        let slot = format!("chat:{k}");
        assert_eq!(watched.at_slot(&slot, &host(ended.id())).len(), 2);
    }
    assert!(watched.notices.look(vec![]).is_empty());
    let kept = stood();
    assert_eq!(
        kept.iter().map(|one| &one.0).collect::<Vec<_>>(),
        ["chat:up"]
    );
    assert_eq!(kept[0].1.get("calls"), None);
    assert!(watched.at_slot("chat:up", &up).is_empty());
}

#[test]
fn a_host_that_went_is_looked_at_before_the_one_in_its_place() {
    let key = || ("/w".to_owned(), String::new());
    let host = |pid: u64, state: &str| (key(), json!({"pid": pid, "started": "", "is": state}));
    let gone = || vec![host(1, "went")];
    assert_eq!(
        both(gone(), vec![host(2, "up")]),
        [host(1, "went"), host(2, "up")]
    );
    assert_eq!(both(gone(), vec![host(1, "up")]), gone());

    // The epic it ended was told of as it stood: it is not told again, nor a question twice.
    let watched = Watched::at(&idle());
    let ended = with(
        stands(json!([]), over("done", 5_000.0, "")),
        json!({"pid": 1, "started": "1970-01-01T00:16:43Z"}),
    );
    assert_eq!(watched.kinds(&ended), ["done"]);
    let next = with(
        stands(json!([asked("q1", "ask")]), Value::Null),
        json!({"pid": 2, "started": "1970-01-01T00:16:44Z"}),
    );
    let made = watched
        .notices
        .look(vec![(key(), ended), (key(), next.clone())]);
    assert_eq!(made.len(), 1);
    assert!(watched.looks(&next).is_empty());
}

#[test]
fn the_latest_two_hundred_are_kept_and_read_after_an_id() {
    let watched = Watched::at(&idle());
    let mut made = Vec::new();
    for one in 0..205 {
        let pending = json!([asked(&format!("q{one}"), "ask")]);
        made.extend(watched.looks(&stands(pending, Value::Null)));
    }
    assert_eq!(watched.notices.since(0).0, made[5..]);
    assert_eq!(
        watched.notices.since(made[203]["id"].as_i64().unwrap()).0,
        made[204..]
    );
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(200))]

    /// REQ-DAEMON-039: whatever the clock does, an id is higher than every one before it.
    #[test]
    fn ids_only_grow(looks in prop::collection::vec((0u64..3_000_000, 0usize..5), 1..40)) {
        let watched = Watched::at(&idle());
        let (mut last, mut asking) = (0, 0);
        for (now, many) in looks {
            *lock(&watched.clock.0) = now;
            let pending: Vec<Value> = (0..many)
                .map(|_| { asking += 1; asked(&format!("q{asking}"), "ask") })
                .collect();
            let made = watched.looks(&stands(json!(pending), Value::Null));
            prop_assert_eq!(made.len(), many);
            for one in &made {
                let id = one["id"].as_i64().unwrap();
                prop_assert!(id > last);
                last = id;
            }
            prop_assert_eq!(watched.notices.last(), last);
        }
    }
}

#[test]
fn every_kind_is_wanted_where_the_settings_do_not_say() {
    let all = json!({
        "kinds": {
            "done": true, "failed": true, "stopped": true, "asked": true, "listening": true,
        },
        "system": true,
    });
    for held in [
        json!({}),
        json!({"notifications": 3}),
        json!({"notifications": {"kinds": []}}),
    ] {
        assert_eq!(preferences(&held), all);
    }
    let said = json!({"notifications": {"kinds": {"done": false, "asked": 0}, "system": false}});
    let read = preferences(&said);
    assert_eq!(
        (&read["kinds"]["done"], &read["kinds"]["asked"]),
        (&json!(false), &json!(true))
    );
    assert_eq!(read["system"], false);
}

// REQ-DAEMON-039: an id is higher than every earlier one, those of the daemon before included,
// also where the clock was set back since: `after` misses none.
#[test]
fn ids_go_on_from_the_daemon_before_however_the_clock_was_set() {
    let watched = Watched::at(&idle());
    let last = watched.looks(&stands(json!([asked("q1", "ask")]), Value::Null));
    let last = last[0]["id"].as_i64().unwrap();

    let again = Watched::over(watched.kept, 1_000);
    assert_eq!(again.notices.last(), last);
    assert!(again.looks(&idle()).is_empty());
    let asks = stands(json!([asked("q2", "ask"), asked("q3", "ask")]), Value::Null);
    let made = again.looks(&asks);
    let ids: Vec<_> = made.iter().map(|one| one["id"].as_i64().unwrap()).collect();
    assert_eq!(ids, [last + 1, last + 2]);
    assert_eq!(again.notices.since(last), (made, last + 2));

    // What says nothing, or no id, is as if none had been.
    for said in ["", "-4\n", "9223372036854775807\n", "none\n"] {
        let kept = tempfile::tempdir().unwrap();
        std::fs::create_dir(kept.path().join("hmz")).unwrap();
        std::fs::write(kept.path().join("hmz/notices.last"), said).unwrap();
        assert_eq!(Watched::over(kept, 1_000).notices.last(), 0, "{said:?}");
    }
}
