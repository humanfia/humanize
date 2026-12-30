//! What a run keeps: the state of its calls, picked up by the next; its files; its profile.

use std::io::Write as _;
use std::os::unix::fs::OpenOptionsExt as _;
use std::time::{Duration, Instant};

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD;
use proptest::prelude::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

use super::bench::{Bench, Wire, agent, env, spec};
use crate::flow::journal::{Journal, Past, RESUME};
use crate::seam::record::{Ending, Record, SessionLine};
use crate::session::lock;

fn begins(parent: &Value, digest: &str) -> Value {
    let part = json!({"ref": "local/part:SUB", "name": "part", "resumable": true});
    json!({
        "parent": parent["call"], "flow": spec(part), "task": "part", "digest": digest,
        "agents": {}, "envs": {}, "pools": {}, "default_env": parent["default_env"]["env"],
    })
}

/// REQ-FLOW-022, REQ-FLOW-023, REQ-FLOW-032.
#[tokio::test(flavor = "multi_thread")]
async fn an_epic_picked_up_goes_on_from_what_its_calls_kept() {
    let mut bench = Bench::new(json!({"resumable": true}));
    let top = bench.launch.spec.clone();
    let epics = bench.home.path().join("epics");
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&top).await?;
        assert_eq!(
            (&call["resumed"], &call["state"]),
            (&json!(false), &json!({}))
        );
        let set = |of: &Value, key: &str, value: &str| {
            let said = json!({"call": of["call"], "key": key, "value": value});
            wire.call("state.set", said)
        };
        set(&call, "n", "3").await?;
        // On disk once it is answered.
        let kept = std::fs::read(epics.join("run-1").join(RESUME)).unwrap();
        let kept = Past::read(&kept).unwrap();
        assert_eq!(kept.call(1).unwrap().state(), [("n", "3")]);
        set(&call, "gone", "null").await?;
        wire.call("state.delete", json!({"call": call["call"], "key": "gone"}))
            .await?;
        assert_eq!(
            set(&call, "bad", "{").await.unwrap_err().kind(),
            "FlowRuntimeError"
        );
        for (digest, value) in [("a", "1"), ("b", "2"), ("a", "[Infinity, -0.0,\n1e3]")] {
            let sub = wire.call("call.begin", begins(&call, digest)).await?;
            set(&sub, "of", value).await?;
            wire.ends(&sub, true).await?;
        }
        wire.ends(&call, false).await?;
        // Written on its way out by a task its flow left behind.
        set(&call, "late", "true").await?;
        Err(crate::wire::flow::ErrorKind::Raised.fault("it broke"))
    });
    assert_eq!(ran.await.unwrap_err().kind, "Raised");

    bench.launch.resume = Some(bench.record().path().to_owned());
    // Its last line was being written as its machine went.
    let mut journal = std::fs::OpenOptions::new();
    let journal = journal
        .append(true)
        .open(bench.record().path().join(RESUME));
    let torn = br#"{"t":"set","id":1,"key":"n","va"#;
    std::io::Write::write_all(&mut journal.unwrap(), torn).unwrap();
    let top = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&top).await?;
        assert_eq!(
            (&call["resumed"], &call["state"]),
            (&json!(true), &json!({"n": "3", "late": "true"}))
        );
        // By digest, in the order they were called: another digest is another call.
        for (digest, resumed, state) in [
            ("a", true, json!({"of": "1"})),
            ("c", false, json!({})),
            ("a", true, json!({"of": "[Infinity, -0.0, 1e3]"})),
            ("a", false, json!({})),
            ("b", true, json!({"of": "2"})),
        ] {
            let sub = wire.call("call.begin", begins(&call, digest)).await?;
            assert_eq!(
                (&sub["resumed"], &sub["state"]),
                (&json!(resumed), &state),
                "{digest}"
            );
            wire.ends(&sub, true).await?;
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let begun = lock(&bench.kept.begins);
    assert_eq!(begun[1].resumes, bench.launch.resume);
    assert!(begun[0].resumable);
}

#[tokio::test(flavor = "multi_thread")]
async fn a_flow_that_is_not_resumable_keeps_no_state() {
    let bench = Bench::new(json!({}));
    let top = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&top).await?;
        assert!(call["state"].is_null());
        let set = json!({"call": call["call"], "key": "n", "value": "3"});
        let why = wire.call("state.set", set).await.unwrap_err();
        assert_eq!(
            why.message,
            "local/top:FLOW: it is not resumable, and keeps no state"
        );
        // One that could be, called in an epic that cannot: it keeps none, and is not refused.
        let sub = wire.call("call.begin", begins(&call, "a")).await?;
        assert_eq!(sub["state"], json!({}));
        let set = json!({"call": sub["call"], "key": "n", "value": "3"});
        wire.call("state.set", set).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    assert!(!bench.record().path().join(RESUME).exists());
}

#[tokio::test(flavor = "multi_thread")]
async fn a_journal_that_is_none_refuses_the_epic_that_picks_it_up() {
    let mut bench = Bench::new(json!({"resumable": true, "envs": [env("one", &[], json!({}))]}));
    let was = bench.home.path().join("was");
    std::fs::create_dir(&was).unwrap();
    bench.launch.resume = Some(was.clone());
    for (held, says) in [
        (None, "cannot be read"),
        (Some(""), "holds no call to go on from"),
        (
            Some("{\"t\":\"journal\",\"v\":2}\n"),
            "is no journal to go on from",
        ),
    ] {
        if let Some(held) = held {
            std::fs::write(was.join(RESUME), held).unwrap();
        }
        let Err(why) = bench.loads().await else {
            panic!("it was loaded")
        };
        assert_eq!(why.code, Some(400));
        assert!(why.message.contains(says), "{why}");
    }
    assert!(bench.envs.log().is_empty(), "nothing is opened for it");
}

/// A journal is as long as its flow made it and as slow as the disk it is on: whatever else this
/// machine is asked goes on while one is read. Here it is a pipe, which nothing is read from until
/// it is written to, and all there is to go on by is one worker.
#[test]
fn a_journal_slow_to_be_read_holds_up_nothing_else() {
    let mut runtime = tokio::runtime::Builder::new_multi_thread();
    let runtime = runtime.worker_threads(1).enable_all().build().unwrap();
    let _within = runtime.enter();
    let mut bench = Bench::new(json!({"resumable": true}));
    let was = bench.home.path().join("was");
    std::fs::create_dir(&was).unwrap();
    let at = was.join(RESUME);
    nix::unistd::mkfifo(&at, nix::sys::stat::Mode::S_IRWXU).unwrap();
    bench.launch.resume = Some(was);
    let loads = runtime.spawn(async move { bench.loads().await.map(|_| ()) });

    // It opens for writing once somebody reads it, and not before.
    let mut opens = std::fs::OpenOptions::new();
    opens.write(true).custom_flags(libc::O_NONBLOCK);
    let until = Instant::now() + Duration::from_secs(20);
    let mut pipe = loop {
        match opens.open(&at) {
            Ok(pipe) => break pipe,
            Err(why) => assert!(Instant::now() < until, "nobody reads it: {why}"),
        }
        std::thread::sleep(Duration::from_millis(5));
    };
    let (tells, told) = std::sync::mpsc::channel();
    runtime.spawn(async move { tells.send(()) });
    let goes_on = told.recv_timeout(Duration::from_secs(20));
    // Written before anything is asserted: a worker still in the read would never be let go of.
    pipe.write_all(b"{\"t\":\"journal\",\"v\":1}\n").unwrap();
    pipe.write_all(b"{\"t\":\"call\",\"id\":1,\"parent\":0,\"digest\":\"d\",\"seq\":0}\n")
        .unwrap();
    drop(pipe);
    runtime.block_on(loads).unwrap().unwrap();
    goes_on.expect("the worker is free while the journal is read");
}

/// How long this thread has had a processor for, which no other work on this machine adds to.
fn worked() -> Duration {
    let mut time = std::mem::MaybeUninit::<libc::timespec>::uninit();
    // SAFETY: it writes one timespec where it is told to, and is asked whether it did.
    let time = unsafe {
        let done = libc::clock_gettime(libc::CLOCK_THREAD_CPUTIME_ID, time.as_mut_ptr());
        assert_eq!(done, 0);
        time.assume_init()
    };
    Duration::new(
        time.tv_sec.try_into().unwrap(),
        time.tv_nsec.try_into().unwrap(),
    )
}

/// A flow may keep something of each of many items, and let go of each once it is done with.
#[test]
fn a_journal_of_many_keys_is_read_in_line_with_its_length() {
    let journal = |keys: usize| {
        let mut held = String::from("{\"t\":\"journal\",\"v\":1}\n");
        held += "{\"t\":\"call\",\"id\":1,\"parent\":0,\"digest\":\"d\",\"seq\":0}\n";
        for n in 0..keys {
            held += &format!("{{\"t\":\"set\",\"id\":1,\"key\":\"item-{n}\",\"value\":{n}}}\n");
        }
        for n in 0..keys - 1 {
            held += &format!("{{\"t\":\"del\",\"id\":1,\"key\":\"item-{n}\"}}\n");
        }
        held
    };
    let (few, many) = (journal(10_000), journal(40_000));
    let took = |held: &str, last: &str| {
        let before = worked();
        let past = Past::read(held.as_bytes()).unwrap();
        let took = worked() - before;
        let value = last.trim_start_matches("item-");
        assert_eq!(past.call(1).unwrap().state(), [(last, value)]);
        took
    };
    let (mut short, mut long) = (Duration::MAX, Duration::MAX);
    for _ in 0..3 {
        short = short.min(took(&few, "item-9999"));
        long = long.min(took(&many, "item-39999"));
    }
    // Four times as long: four times the work, where looking through all keys for each is sixteen.
    assert!(long < short * 8, "{short:?} became {long:?}");
}

/// A session kept in the state of its call is carried on by the next epic.
#[tokio::test(flavor = "multi_thread")]
async fn a_session_is_kept_and_carried_on() {
    let bench = Bench::new(json!({"agents": [agent("worker", json!(null))], "resumable": true}));
    let top = bench.launch.spec.clone();
    let openings = bench.openings.clone();
    let agents = bench.agent.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&top).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let session = wire.opens(worker).await?;
        let keep = |of: &Value, session: &Value| {
            wire.call(
                "session.keep",
                json!({"call": of["call"], "session": session}),
            )
        };
        // It has taken no turn to carry on from.
        assert_eq!(
            keep(&call, &session).await.unwrap_err().kind(),
            "StateNotSerializable"
        );
        wire.turns(&call, (worker, &session), json!(null)).await?;
        let kept = keep(&call, &session).await?;
        assert_eq!(
            (&kept["harness"], &kept["id"], &kept["role"]),
            (&json!("fake"), &json!("Fake1-1"), &json!("worker"))
        );
        let sub = wire.call("call.begin", begins(&call, "a")).await?;
        assert_eq!(
            keep(&sub, &session).await.unwrap_err().kind(),
            "StateNotSerializable"
        );

        let on = json!({"agent": worker, "kept": kept});
        let on = wire.call("session.open", on).await?["session"].clone();
        // One not yet opened is kept as what it is to carry on.
        assert_eq!(keep(&call, &on).await?["id"], "Fake1-1");
        wire.turns(&call, (worker, &on), json!(null)).await?;
        let carried = lock(&openings)[1].carry_on.clone().unwrap();
        assert_eq!(json!(carried.at), kept["at"]);
        let mut other = kept.clone();
        other["role"] = json!("someone");
        let other = json!({"agent": worker, "kept": other});
        assert_eq!(
            wire.call("session.open", other).await.unwrap_err().kind(),
            "SessionError"
        );
        // One of a harness that keeps no conversation is refused, and nothing is written of it.
        agents.keeps_none();
        let why = keep(&call, &session).await.unwrap_err();
        assert_eq!(why.kind(), "StateNotSerializable");
        assert_eq!(why.message, "worker: it keeps none");
        // Its harness may call it by another name later on.
        let anew = SessionLine {
            ident: "anew".to_owned(),
            ..SessionLine::default()
        };
        let record = lock(&openings)[0].record.clone();
        record.session(&anew).unwrap();
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let held = std::fs::read_to_string(bench.record().path().join(RESUME)).unwrap();
    for name in ["Fake1-1", "Fake1-2", "anew"] {
        assert!(held.contains(&format!(r#""session":"{name}""#)), "{held}");
    }
}

/// A worker carries on no conversation but one kept by its own epic, or by one that goes on from.
#[tokio::test(flavor = "multi_thread")]
async fn a_conversation_kept_elsewhere_is_not_carried_on() {
    let mut bench = Bench::new(json!({
        "agents": [agent("worker", json!(null))], "resumable": true,
    }));
    for _ in 0..2 {
        let top = bench.launch.spec.clone();
        let ran = bench.runs(|wire: Wire| async move {
            wire.begins(&top).await?;
            Err(crate::wire::flow::ErrorKind::Raised.fault("it broke"))
        });
        ran.await.unwrap_err();
        bench.launch.resume = Some(bench.record().path().to_owned());
    }
    let top = bench.launch.spec.clone();
    let epics = bench.home.path().join("epics");
    // Each of these is where the one before it says it went on from.
    let line = r#"{"event":"began","workspace":"w","picked_up":"run-1"}"#;
    std::fs::write(epics.join("run-2/epic.jsonl"), format!("{line}\n")).unwrap();
    let line = r#"{"event":"began","workspace":"w","picked_up":""}"#;
    std::fs::write(epics.join("run-1/epic.jsonl"), format!("{line}\n")).unwrap();
    std::fs::create_dir_all(epics.join("other/sessions/fake")).unwrap();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&top).await?;
        let worker = &call["agents"]["worker"]["agent"];
        let own = epics.join("run-3/sessions");
        std::fs::create_dir_all(&own).unwrap();
        std::os::unix::fs::symlink(epics.join("other/sessions"), own.join("link")).unwrap();
        for (at, taken) in [
            (epics.join("run-1/sessions/fake"), true),
            (epics.join("run-2/sessions/fake"), true),
            (own.join("fake"), true),
            (epics.join("other/sessions/fake"), false),
            (epics.join("run-1"), false),
            (epics.join("run-1/sessions-too/fake"), false),
            (own.join("link/fake"), false),
            (own.join("none/../../../other/sessions/fake"), false),
            ("sessions/fake".into(), false),
            ("".into(), false),
        ] {
            let kept = json!({"harness": "fake", "id": "x", "at": at, "role": "worker"});
            let open = json!({"agent": worker, "kept": kept});
            let opened = wire.call("session.open", open).await;
            match opened {
                Ok(_) => assert!(taken, "{at:?}"),
                Err(why) => assert!(!taken && why.kind() == "SessionError", "{at:?}: {why:?}"),
            }
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

#[tokio::test(flavor = "multi_thread")]
async fn files_a_flow_registers_are_kept_once_by_what_is_in_them() {
    let mut bench = Bench::new(json!({}));
    bench.launch.profile_flow = true;
    let top = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        assert_eq!(wire.run()["profile"], true);
        let call = wire.begins(&top).await?;
        let add = |name: &str, data: &[u8]| {
            let said = json!({"call": call["call"], "name": name, "data": STANDARD.encode(data)});
            wire.call("artifact.add", said)
        };
        add(" report.md ", b"whole").await?;
        add("again/report.md", b"whole").await?;
        for name in ["", "../up", "a//b", "tab\there"] {
            let why = add(name, b"x").await.unwrap_err();
            assert_eq!(why.kind(), "FlowRuntimeError", "{name:?}");
        }
        let one = |t: f64| json!({"t": t, "dt": 0.5, "stack": ["f a.py:1"]});
        wire.call("profile.write", json!({"samples": [one(1.0), one(1.5)]}))
            .await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let record = bench.record();
    let digest = hex::encode(Sha256::digest(b"whole"));
    let lines = record.lines();
    let lines: Vec<_> = lines
        .iter()
        .filter(|one| one.0 == "artifact")
        .map(|one| &one.1)
        .collect();
    assert_eq!(lines.len(), 2);
    assert_eq!(
        (&lines[0]["name"], &lines[0]["size"]),
        (&json!("report.md"), &json!(5))
    );
    assert_eq!(lines[1]["digest"], json!(digest));
    let kept: Vec<_> = std::fs::read_dir(record.path().join("artifacts"))
        .unwrap()
        .collect();
    assert_eq!(kept.len(), 1);
    let profile = std::fs::read_to_string(record.path().join("flow-profile.jsonl")).unwrap();
    let first = r#"{"t": 1.0, "dt": 0.5, "stack": ["f a.py:1"]}"#;
    assert_eq!(profile.lines().next(), Some(first));
    assert_eq!(record.ended(), Some(Ending::Done));

    let bench = Bench::new(json!({}));
    let ran = bench.runs(|wire: Wire| async move {
        let why = wire
            .call("profile.write", json!({"samples": []}))
            .await
            .unwrap_err();
        assert_eq!(
            why.message,
            "local/top:FLOW: no profile of it was asked for"
        );
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
}

/// REQ-FLOW-022: calls of one digest begun at once are read back.
#[tokio::test(flavor = "multi_thread")]
async fn calls_begun_at_once_are_written_down_in_their_order() {
    let bench = Bench::new(json!({"resumable": true}));
    let top = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&top).await?;
        let begun = (0..60).map(|_| {
            let (wire, said) = (wire.clone(), begins(&call, "a"));
            tokio::spawn(async move {
                let sub = wire.call("call.begin", said).await.unwrap();
                wire.ends(&sub, true).await.unwrap();
            })
        });
        for one in futures_util::future::join_all(begun).await {
            one.unwrap();
        }
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let past = Past::of(bench.record().path()).unwrap();
    assert!((0..60).all(|seq| past.claim(1, "a", seq).is_some()));
    assert!(past.claim(1, "a", 60).is_none());
}

#[test]
fn what_begins_as_no_journal_is_none() {
    for said in [
        r#"{"t":"journal","w":1}"#,
        r#"{"t":"journal","v":2}"#,
        r#"{"t":"journal"}"#,
        r#"{"t":"call","v":1}"#,
        "[]",
        "journal",
    ] {
        assert!(
            Past::read(format!("{said}\n").as_bytes()).is_err(),
            "{said}"
        );
    }
}

/// Every JSON value, the numbers Python alone writes included.
fn jsons() -> impl Strategy<Value = String> {
    let leaf = prop_oneof![
        Just("null".to_owned()),
        Just("NaN".to_owned()),
        Just("-Infinity".to_owned()),
        Just("Infinity".to_owned()),
        // More digits, and deeper, than a reader of JSON may take.
        Just("1".repeat(400)),
        Just("1e999".to_owned()),
        Just(r#""\ud800""#.to_owned()),
        (1..1000usize).prop_map(|deep| "[".repeat(deep) + &"]".repeat(deep)),
        any::<bool>().prop_map(|one| one.to_string()),
        any::<i128>().prop_map(|one| one.to_string()),
        any::<f64>()
            .prop_filter("finite", |one| one.is_finite())
            .prop_map(|one| format!("{one:e}")),
        any::<String>().prop_map(|one| json!(one).to_string()),
        "\\PC{0,8}".prop_map(|one| {
            crate::wire::pyjson::dumps(&json!(one), crate::wire::pyjson::Style::DEFAULT)
        }),
    ];
    leaf.prop_recursive(4, 24, 5, |inner| {
        prop_oneof![
            proptest::collection::vec(inner.clone(), 0..5)
                .prop_map(|all| format!("[{}]", all.join(", "))),
            proptest::collection::vec((any::<String>(), inner), 0..5).prop_map(|all| {
                let all: Vec<String> = all
                    .iter()
                    .map(|(key, one)| format!("{}: {one}", json!(key)))
                    .collect();
                format!("{{{}}}", all.join(", "))
            }),
        ]
    })
}

/// What a flow does to its state: a key set to a value, or deleted where there is none. Some
/// keys are one of three letters, so that one is often set again, and deleted, and set after that.
pub fn changes() -> impl Strategy<Value = Vec<(String, Option<String>)>> {
    let key = prop_oneof![any::<String>(), "[abc]"];
    let value = proptest::option::weighted(0.7, jsons());
    proptest::collection::vec((key, value), 1..10)
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(192))]

    /// INV-FLOW-007: what was set last is read back as it was written, by the epic that picks
    /// this one up and by the one after it. A key set again keeps its place, and one deleted and
    /// set again comes last.
    #[test]
    fn a_value_is_read_back_from_a_journal_as_it_was_set(
        all in changes(),
    ) {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().build().unwrap();
        runtime.block_on(async {
            let at = tempfile::tempdir().unwrap();
            let [one, next] = ["one", "next"].map(|name| at.path().join(name));
            std::fs::create_dir(&one).unwrap();
            std::fs::create_dir(&next).unwrap();
            let journal = Journal::open(&one, None).unwrap();
            journal.call(1, 0, "d", 0, "local/top:FLOW");
            let mut last: Vec<(String, String)> = Vec::new();
            for (key, value) in &all {
                let Some(value) = value else {
                    journal.delete(1, key).unwrap();
                    last.retain(|held| held.0 != *key);
                    continue;
                };
                journal.set(1, key, value).unwrap();
                match last.iter_mut().find(|held| held.0 == *key) {
                    Some(held) => held.1.clone_from(value),
                    None => last.push((key.clone(), value.clone())),
                }
            }
            journal.close();
            let last: Vec<_> = last.iter().map(|(key, value)| (&**key, &**value)).collect();
            let past = Past::of(&one).unwrap();
            assert_eq!(past.call(1).unwrap().state(), last);
            Journal::open(&next, Some(&past)).unwrap().close();
            let again = Past::of(&next).unwrap();
            assert_eq!(again.call(1).unwrap().state(), last);
            assert_eq!(again, past);
        });
    }
}
