//! The session itself, with a controller that says what the test has it say.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use async_trait::async_trait;
use hmz_daemon::coganchor::failure::{errno, is_gone};
use hmz_daemon::coganchor::running::Fenced;
use hmz_daemon::coganchor::turns::{Taking, Turn};
use hmz_daemon::coganchor::{CogAnchorClient, PROTOCOL};
use hmz_daemon::seam::Failure;
use hmz_daemon::seam::reach::{Answers, Asked, Controller, ControllerSession};
use proptest::prelude::*;
use serde_json::{Value, json};

use super::far::{Home, PATIENCE, Scripted};

/// Makes a call in a task of its own.
fn calls(
    session: &Arc<dyn ControllerSession>,
    method: &'static str,
    params: Value,
) -> tokio::task::JoinHandle<Result<Value, Failure>> {
    let session = session.clone();
    tokio::spawn(async move { session.call(method, params).await })
}

#[tokio::test]
async fn a_session_says_what_it_is_and_what_it_speaks() {
    let far = Scripted::new();
    let client = CogAnchorClient::new(far.home.places.clone());
    let opens = tokio::spawn(async move { client.open().await.map(|one| one.close()) });
    let mut wire = far.takes().await;
    let hello = wire.next().await.unwrap();
    assert_eq!(hello["method"], "session.hello");
    let client = json!({ "name": "hmz", "kind": "daemon" });
    assert_eq!(
        hello["params"],
        json!({ "protocol": PROTOCOL, "client": client })
    );
    let said = json!({ "version": "coganchor 1", "protocol": "2.9.1", "pid": 7 });
    wire.answers(&hello, said).await;
    opens.await.unwrap().unwrap();
    assert_eq!(wire.next().await, None);
}

// A controller admits the minor versions up to its own. One of
// 2.7.0, which an older Humanize left running, is used as it is. One before it is not: that cannot
// start the flow of an epic here, or does not say that all a worker started is gone.
#[tokio::test]
async fn a_controller_that_speaks_2_7_0_is_still_used() {
    let far = Scripted::new();
    let session = far.home.session();
    let call = calls(&session, "fence.able", json!({}));
    let mut wire = far.takes().await;
    let hello = wire.next().await.unwrap();
    let said = hello["params"]["protocol"].as_str().unwrap();
    let said: Vec<u64> = said.split('.').map(|one| one.parse().unwrap()).collect();
    assert_eq!(said[..2], [2, 7]);
    let answer = json!({ "version": "coganchor 1", "protocol": "2.7.0", "pid": 7 });
    wire.answers(&hello, answer).await;
    let asked = wire.next().await.unwrap();
    assert_eq!(asked["method"], "fence.able");
    wire.answers(&asked, json!({})).await;
    assert_eq!(call.await.unwrap().unwrap(), json!({}));
}

#[tokio::test]
async fn a_controller_of_another_protocol_is_named_and_left_running() {
    let far = Scripted::new();
    let session = far.home.session();
    let speaks = |protocol: &str| json!({ "pid": 4321, "protocol": protocol }).to_string();
    for (record, names) in [
        (speaks("3.0.0"), true),
        (speaks("2.0.0"), false),
        (json!({ "pid": -1, "protocol": "3.0.0" }).to_string(), false),
        ("{".to_owned(), false),
    ] {
        std::fs::write(far.home.record(), record).unwrap();
        let call = calls(&session, "fence.able", json!({}));
        let mut wire = far.takes().await;
        let hello = wire.next().await.unwrap();
        let data = json!({ "protocol": "3.0.0" });
        let refused = json!({ "code": 426, "message": "Another protocol.", "data": data });
        wire.refuses(&hello, refused).await;
        let why = call.await.unwrap().unwrap_err();
        assert_eq!(why.code, Some(426));
        let (who, then) = match names {
            true => (
                " (pid 4321)",
                "Let that Humanize's runs end, then stop it with `kill 4321` and try again.",
            ),
            false => (
                "",
                "Try again once that Humanize's runs have ended and its controller has stopped.",
            ),
        };
        let said = format!(
            "This machine's coganchor controller{who} speaks protocol 3.0.0, which this \
             Humanize, speaking {PROTOCOL}, cannot use: another Humanize started it. {then}"
        );
        assert_eq!(why.message, said);
    }
}

#[tokio::test]
async fn calls_are_answered_in_any_order() {
    let far = Scripted::new();
    let session = far.home.session();
    let made: Vec<_> = (0..20)
        .map(|n| calls(&session, "fs.stat", json!({ "n": n })))
        .collect();
    let mut wire = far.greets().await;
    let mut asked = Vec::new();
    for _ in 0..20 {
        asked.push(wire.next().await.unwrap());
    }
    for call in asked.iter().rev() {
        wire.answers(call, call["params"].clone()).await;
    }
    for (n, one) in made.into_iter().enumerate() {
        assert_eq!(one.await.unwrap().unwrap(), json!({ "n": n }));
    }
}

#[tokio::test]
async fn a_refusal_is_the_machines_or_the_ways() {
    let far = Scripted::new();
    let session = far.home.session();
    let mut wire = None;
    for (error, number, gone) in [
        (json!({ "code": 503, "message": "no" }), None, true),
        (json!({ "code": 502, "message": "no" }), None, true),
        (json!({ "code": 404, "message": "no" }), None, false),
        (
            json!({ "code": 409, "message": "no", "data": {
                "errno": 2, "strerror": "no", "filename": "/work/gone"
            } }),
            Some(2),
            false,
        ),
        (json!({ "code": -32603, "message": "no" }), None, false),
    ] {
        let call = calls(&session, "fs.stat", json!({}));
        if wire.is_none() {
            wire = Some(far.greets().await);
        }
        let wire = wire.as_mut().unwrap();
        let asked = wire.next().await.unwrap();
        wire.refuses(&asked, error.clone()).await;
        let why = call.await.unwrap().unwrap_err();
        assert_eq!((errno(&why), is_gone(&why)), (number, gone), "{error}");
        assert_eq!(why.code, error["code"].as_i64());
        assert_eq!(why.message, "no");
        // Which file it is of too, where the machine says.
        assert_eq!(why.fields.get("filename"), error["data"].get("filename"));
    }
}

#[tokio::test]
async fn a_call_dropped_is_given_up() {
    let far = Scripted::new();
    let session = far.home.session();
    let call = calls(&session, "fs.read", json!({}));
    let mut wire = far.greets().await;
    let asked = wire.next().await.unwrap();
    call.abort();
    let given_up = wire.next().await.unwrap();
    assert_eq!(given_up["method"], "session.cancel");
    assert_eq!(given_up["params"], json!({ "id": asked["id"] }));
}

// What is told before the answer names it, and before anybody follows, is not lost.
#[tokio::test]
async fn what_is_told_early_is_followed_from_its_first() {
    let far = Scripted::new();
    let session = far.home.session();
    let call = calls(&session, "exec.start", json!({ "anchor": "anchor-1" }));
    let mut wire = far.greets().await;
    let asked = wire.next().await.unwrap();
    let output = json!({ "sub": "sub-9", "stream": 1, "data": "aA==" });
    wire.tells("exec.output", output.clone()).await;
    wire.answers(&asked, json!({ "exec": "exec-8", "sub": "sub-9" }))
        .await;
    call.await.unwrap().unwrap();
    let mut told = session.follow("exec-8");
    let exited = json!({ "sub": "sub-9", "exit_code": 0 });
    wire.tells("exec.output", json!({ "sub": "sub-1", "data": "" }))
        .await;
    wire.tells("exec.exited", exited.clone()).await;
    assert_eq!(told.recv().await, Some(("exec.output".into(), output)));
    assert_eq!(told.recv().await, Some(("exec.exited".into(), exited)));
    assert_eq!(told.recv().await, None);
}

/// What is told of a turn before its start is answered is kept, in order: that a command of it was
/// fenced, which says nothing of the turn itself, and what fenced the turn.
#[tokio::test]
async fn what_fenced_a_turn_and_a_command_of_it_is_told_apart() {
    let far = Scripted::new();
    let session = far.home.session();
    let starts = tokio::spawn(async move { Turn::start(&session, Taking::default()).await });
    let mut wire = far.greets().await;
    let asked = wire.next().await.unwrap();
    let fenced = |backend: &str, command: bool| Fenced {
        backend: backend.to_owned(),
        command,
    };
    let told = [fenced("landlock", true), fenced("bwrap", false)];
    for one in &told {
        let said = json!({ "sub": "sub-1", "backend": one.backend, "command": one.command });
        wire.tells("turns.fenced", said).await;
    }
    wire.answers(
        &asked,
        json!({ "turn": "turn-1", "sub": "sub-1", "pid": 7 }),
    )
    .await;
    let turn = starts.await.unwrap().unwrap();
    let of_itself = turn.running.is_fenced(PATIENCE).await;
    assert_eq!(of_itself.as_deref(), Some("bwrap"));
    assert_eq!(turn.running.fenced(), told);
}

// Another controller counts its names from the start again: what an older one named is refused,
// and never taken for what the newer one named the same.
#[tokio::test]
async fn a_handle_ends_with_its_connection() {
    let far = Scripted::new();
    let session = far.home.session();
    let mut names = Vec::new();
    let mut before: Option<String> = None;
    for round in 0..3 {
        let call = calls(&session, "anchors.open", json!({}));
        let mut wire = far.greets().await;
        let asked = wire.next().await.unwrap();
        assert_eq!(asked["method"], "anchors.open");
        wire.answers(&asked, json!({ "anchor": "anchor-1" })).await;
        let said = call.await.unwrap().unwrap();
        let name = said["anchor"].as_str().unwrap().to_owned();
        assert!(!names.contains(&name), "{name} is given twice");

        for old in &names {
            let why = session.call("fs.stat", json!({ "anchor": old })).await;
            assert!(is_gone(&why.unwrap_err()));
        }
        let call = calls(&session, "exec.start", json!({ "anchor": name }));
        let asked = wire.next().await.unwrap();
        assert_eq!(asked["params"], json!({ "anchor": "anchor-1" }));
        wire.answers(&asked, json!({ "exec": "exec-2", "sub": "sub-3" }))
            .await;
        let exec = call.await.unwrap().unwrap()["exec"].clone();
        // One of an older connection, which nobody had followed yet.
        if let Some(older) = before.replace(exec.as_str().unwrap().to_owned()) {
            let mut told = session.follow(&older);
            assert_eq!(told.recv().await, Some(("closed".into(), json!({}))));
            assert_eq!(told.recv().await, None);
        }
        // A grant is what a worker names to its machine, and never named to the controller.
        let call = calls(&session, "flows.grant_scope", json!({}));
        let asked = wire.next().await.unwrap();
        let granted = json!({ "grant": "grant-7", "edge": "edge-1", "scope": "s" });
        wire.answers(&asked, granted.clone()).await;
        assert_eq!(call.await.unwrap().unwrap(), granted);
        let mut told = session.follow(exec.as_str().unwrap());
        drop(wire);
        assert_eq!(told.recv().await, Some(("closed".into(), json!({}))));
        assert_eq!(told.recv().await, None, "round {round}");
        names.push(name);
    }
}

#[tokio::test]
async fn a_session_closed_carries_nothing_more() {
    let far = Scripted::new();
    let session = far.home.session();
    let call = calls(&session, "fence.able", json!({}));
    let mut wire = far.greets().await;
    wire.next().await.unwrap();
    session.close();
    assert!(is_gone(&call.await.unwrap().unwrap_err()));
    assert_eq!(wire.next().await, None);
    let why = session.call("fence.able", json!({})).await.unwrap_err();
    assert!(is_gone(&why), "{why}");
    let told = session.follow("sub-1").recv().await;
    assert_eq!(told, Some(("closed".into(), json!({}))));
}

/// Answers what it is sent as the line says, and keeps who sent it.
struct Echoes(Mutex<Vec<(String, String)>>);

#[async_trait]
impl Answers for Echoes {
    async fn answer(&self, asked: Asked) -> Result<Option<String>, Failure> {
        self.0.lock().unwrap().push((asked.of, asked.kind));
        match asked.line.as_str() {
            "nothing" => Ok(None),
            "fails" => Err(Failure::new("InternalError", "out of ink")),
            "long" => Ok(Some("x".repeat(65_537))),
            "waits" => {
                asked.cancelled.cancelled().await;
                Ok(None)
            }
            line => Ok(Some(line.to_owned())),
        }
    }
}

// INV-COGANCHOR-005
#[tokio::test]
async fn a_line_sent_back_is_answered_by_whoever_opened_its_handle() {
    let far = Scripted::new();
    let session = far.home.session();
    let echoes = Arc::new(Echoes(Mutex::default()));
    let opens = tokio::spawn({
        let (session, echoes) = (session.clone(), echoes.clone());
        async move { session.answers(echoes).await }
    });
    let mut wire = far.greets().await;
    let asked = wire.next().await.unwrap();
    assert_eq!(asked["method"], "callbacks.open");
    wire.answers(&asked, json!({ "callbacks": "callbacks-x-1" }))
        .await;
    let handle = opens.await.unwrap().unwrap();
    assert_eq!(handle, "callbacks-x-1");

    let flow = |line: &str| json!({ "callbacks": handle, "flow": "flow-1", "line": line });
    let said = wire.asks(1, "flows.callback", flow("hello")).await;
    assert_eq!(said["result"], json!({ "line": "hello" }));
    let said = wire.asks(2, "flows.callback", flow("nothing")).await;
    assert_eq!(said["result"], json!({}));
    for (line, code, why) in [
        (
            "fails",
            500,
            "The flow callback could not answer: out of ink",
        ),
        ("long", 413, "flows.callback response exceeds 65536 bytes."),
        (
            &"x".repeat(65_537),
            413,
            "flows.callback payload exceeds 65536 bytes.",
        ),
    ] {
        let said = wire.asks(3, "flows.callback", flow(line)).await;
        assert_eq!(said["error"], json!({ "code": code, "message": why }));
    }
    let turn = json!({ "callbacks": handle, "turn": "turn-1", "kind": "cli", "line": "x" });
    let said = wire.asks(4, "callbacks.call", turn).await;
    assert_eq!(said["result"], json!({ "line": "x" }));
    let heard = echoes.0.lock().unwrap().clone();
    // The one too long to be handed on is not.
    let one = ("flow-1".to_owned(), "flow".to_owned());
    let all = [vec![one; 4], vec![("turn-1".into(), "cli".into())]];
    assert_eq!(heard, all.concat());

    let close = calls(&session, "callbacks.close", json!({ "callbacks": handle }));
    let asked = wire.next().await.unwrap();
    let said = wire.asks(5, "flows.callback", flow("late")).await;
    assert_eq!(said["error"]["code"], 404);
    wire.answers(&asked, json!({})).await;
    close.await.unwrap().unwrap();
}

// One line waits on another's answer, and is let go of with its session.
#[tokio::test]
async fn a_line_waiting_holds_up_no_other() {
    let far = Scripted::new();
    let session = far.home.session();
    let echoes = Arc::new(Echoes(Mutex::default()));
    let opens = tokio::spawn({
        let (session, echoes) = (session.clone(), echoes.clone());
        async move { session.answers(echoes).await }
    });
    let mut wire = far.greets().await;
    let asked = wire.next().await.unwrap();
    wire.answers(&asked, json!({ "callbacks": "c" })).await;
    opens.await.unwrap().unwrap();
    let line = |id: i64, line: &str| {
        let params = json!({ "callbacks": "c", "flow": "flow-1", "line": line });
        json!({ "jsonrpc": "2.0", "id": id, "method": "flows.callback", "params": params })
    };
    wire.says(line(1, "waits")).await;
    wire.says(line(2, "quick")).await;
    let said = wire.next().await.unwrap();
    assert_eq!(said["id"], 2);
    drop(wire);
    let gone = async {
        while Arc::strong_count(&echoes) > 1 {
            tokio::time::sleep(Duration::from_millis(5)).await;
        }
    };
    tokio::time::timeout(PATIENCE, gone).await.unwrap();
}

/// Makes calls over connections that each answer so many and then break, having taken one more
/// or not. What was taken, in order, and what each call came to.
async fn broken(breaks: &[(usize, bool)], calls: usize) -> (Vec<u64>, Vec<Result<Value, Failure>>) {
    let far = Scripted::new();
    let session = far.home.session();
    let taken: Arc<Mutex<Vec<u64>>> = Arc::default();
    let serving = tokio::spawn({
        let (taken, breaks) = (taken.clone(), breaks.to_vec());
        async move {
            let took = |call: &Value| {
                let n = call["params"]["n"].as_u64().unwrap();
                taken.lock().unwrap().push(n);
            };
            for (answers, takes) in breaks.into_iter().chain([(usize::MAX, false)]) {
                let mut wire = far.greets().await;
                for _ in 0..answers {
                    let Some(call) = wire.next().await else {
                        return;
                    };
                    took(&call);
                    wire.answers(&call, call["params"].clone()).await;
                }
                if takes && let Some(call) = wire.next().await {
                    took(&call);
                }
            }
        }
    });
    let mut said = Vec::new();
    for n in 0..calls {
        said.push(session.call("fs.stat", json!({ "n": n })).await);
    }
    serving.abort();
    let taken = taken.lock().unwrap().clone();
    (taken, said)
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(100))]

    // Wherever its connections break, no call is made twice, and one that is answered was made.
    #[test]
    fn no_call_is_made_twice(
        breaks in prop::collection::vec((0usize..4, any::<bool>()), 0..4),
        calls in 1usize..12,
    ) {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build();
        let (taken, said) = runtime.unwrap().block_on(broken(&breaks, calls));
        prop_assert!(taken.is_sorted_by(|one, next| one < next), "{:?}", taken);
        for (n, one) in said.iter().enumerate() {
            match one {
                Ok(said) => {
                    prop_assert_eq!(said, &json!({ "n": n }));
                    prop_assert!(taken.contains(&(n as u64)));
                }
                Err(why) => prop_assert!(is_gone(why), "{}", why),
            }
        }
        prop_assert!(said.iter().filter(|one| one.is_err()).count() <= breaks.len());
    }
}

// --- starting one

#[tokio::test]
async fn one_that_cannot_start_says_why() {
    let home = Home::new();
    let fails = home.script("fails", "echo 'hmz: the disk is full' >&2; exit 1");
    home.sets(&format!("coganchor = {fails:?}\n"));
    let why = home.client().open().await.err().unwrap();
    assert!(is_gone(&why));
    assert_eq!(why.message, "the disk is full");
    let silent = home.script("silent", "exit 1");
    home.sets(&format!("coganchor = {silent:?}\n"));
    let why = home.client().open().await.err().unwrap();
    let said = "coganchor controller ended before it came up; daemon.log says why";
    assert_eq!(why.message, said);
    // And so it does, of one that said nothing itself.
    let killed = home.script("killed", "kill -9 $$");
    let done = home.script("done", "exit 0");
    let ways = [
        (silent, "exit status: 1"),
        (killed, "signal: 9 (SIGKILL)"),
        (done, "exit status: 0"),
    ];
    let mut lines = vec!["hmz: the disk is full".to_owned()];
    for (at, how) in ways {
        // The first was started already.
        if lines.len() > 1 {
            home.sets(&format!("coganchor = {at:?}\n"));
            let why = home.client().open().await.err().unwrap();
            assert_eq!(why.message, said);
        }
        let begins = "hmz-daemon: coganchor controller ended before it came up and said nothing";
        lines.push(format!("{begins}: {}: {how}", at.display()));
    }
    let log = std::fs::read_to_string(home.places.machine.join("daemon.log")).unwrap();
    assert_eq!(log.lines().collect::<Vec<_>>(), lines);
}

// Settings that cannot be read are none, and never what keeps a controller from starting. The
// log here cannot be opened, which comes after they are read and before any program is run.
#[tokio::test]
async fn settings_that_cannot_be_read_keep_none_from_starting() {
    let home = Home::new();
    home.sets("coganchor = \"half a line\n");
    std::fs::create_dir(home.places.machine.join("daemon.log")).unwrap();
    let why = home.client().open().await.err().unwrap();
    assert!(is_gone(&why), "{why:?}");
    let settings = home.places.settings_toml();
    assert!(!why.message.contains(settings.to_str().unwrap()), "{why}");
}

// What is told on standard input, and which options go before the mode.
#[tokio::test]
async fn one_is_started_as_the_settings_say() {
    let home = Home::new();
    let says = home.script(
        "says",
        "printf '%s ' \"$@\" >\"$0.said\"; cat >>\"$0.said\"",
    );
    home.sets(&format!(
        "coganchor = {says:?}\nssh_reuse = false\nice_servers = [\"stun:one\", {{ urls = \"stun:two\" }}]\n"
    ));
    home.client().open().await.err().unwrap();
    let said = std::fs::read_to_string(says.with_extension("said")).unwrap();
    let (sock, record) = (home.places.coganchor_sock(), home.record());
    let line = format!(
        "--no-ssh-reuse controller --socket {} --record {} {{\"ice_servers\":[\"stun:one\",{{\"urls\":\"stun:two\"}}]}}\n",
        sock.display(),
        record.display()
    );
    assert_eq!(said, line);
}

// One that holds its record is used, and no other is started, though it is asked several times.
#[tokio::test]
async fn while_one_runs_no_other_is_started() {
    let far = Scripted::new();
    let started = far.home.script("started", "touch \"$0.ran\"; exit 1");
    far.home.sets(&format!("coganchor = {started:?}\n"));
    for _ in 0..2 {
        let call = calls(&far.home.session(), "fence.able", json!({}));
        let mut wire = far.greets().await;
        let asked = wire.next().await.unwrap();
        wire.answers(&asked, json!({ "fs": true })).await;
        call.await.unwrap().unwrap();
    }
    assert!(!started.with_extension("ran").exists());
}

// The log is everybody's who starts one at that moment, and its last line may be half written.
#[tokio::test]
async fn one_that_finds_another_is_no_failure_whatever_the_log_says() {
    let far = Scripted::new();
    let held = far.home.places.machine.join("coganchor.json.lock");
    let away = held.with_extension("away");
    std::fs::rename(&held, &away).unwrap();
    let back = format!("mv {away:?} {held:?}; printf 'hmz: ' >&2; exit 1");
    let late = far.home.script("late", &back);
    far.home.sets(&format!("coganchor = {late:?}\n"));
    let call = calls(&far.home.session(), "fence.able", json!({}));
    let mut wire = far.greets().await;
    let asked = wire.next().await.unwrap();
    wire.answers(&asked, json!({ "fs": true })).await;
    call.await.unwrap().unwrap();
}

// Another process started one a moment before: that one is the controller.
#[tokio::test]
async fn one_that_finds_another_is_no_failure() {
    let far = Scripted::new();
    let held = far.home.places.machine.join("coganchor.json.lock");
    std::fs::rename(&held, held.with_extension("away")).unwrap();
    let late = far
        .home
        .script("late", "echo 'hmz: r is held by pid 7' >&2; exit 1");
    far.home.sets(&format!("coganchor = {late:?}\n"));
    let call = calls(&far.home.session(), "fence.able", json!({}));
    let mut wire = far.greets().await;
    let asked = wire.next().await.unwrap();
    wire.answers(&asked, json!({ "fs": true, "net": true }))
        .await;
    call.await.unwrap().unwrap();
}
