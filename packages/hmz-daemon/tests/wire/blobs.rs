//! Blobs and the text both implementations must write alike.

use base64::{Engine, engine::general_purpose::STANDARD};
use hmz_daemon::wire::blob::{Blobs, KEY};
use hmz_daemon::wire::pyjson::{Style, dumps, repr};
use hmz_daemon::wire::shape::{Contract, Stands};
use hmz_daemon::wire::{Fault, line};
use proptest::prelude::*;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};

fn text(value: &Value) -> String {
    dumps(value, Style::COMPACT)
}

fn values() -> impl Strategy<Value = Value> {
    let leaf = prop_oneof![
        Just(Value::Null),
        any::<bool>().prop_map(Value::from),
        any::<i64>().prop_map(Value::from),
        "[a-zé\"\\\\\n\u{1F600}]{0,900}".prop_map(|text| Value::from(format!("t{text}"))),
    ];
    leaf.prop_recursive(4, 40, 6, |inner| {
        prop_oneof![
            prop::collection::vec(inner.clone(), 0..6).prop_map(Value::from),
            prop::collection::btree_map("[a-z]{1,6}|\\$blob", inner, 0..5)
                .prop_map(|held| Value::Object(held.into_iter().collect())),
        ]
    })
}

/// Those, and the numbers and texts that JSON writes in more than one way.
fn written() -> impl Strategy<Value = Value> {
    let one = prop_oneof![
        values(),
        any::<u64>().prop_map(Value::from),
        any::<f64>().prop_map(Value::from),
        prop::collection::vec(any::<char>(), 0..40)
            .prop_map(|text| Value::from(text.into_iter().collect::<String>())),
    ];
    prop::collection::vec(one, 0..5).prop_map(Value::from)
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(200))]

    /// A value takes up as many bytes in a line as it has once written out.
    #[test]
    fn a_size_is_that_of_what_is_written(value in written()) {
        prop_assert_eq!(line::size(&value), value.to_string().len());
    }

    /// Any params fit their line once shrunk, and are the same once restored: text, bytes and
    /// values of any shape alike, the text of one that is JSON itself among them.
    #[test]
    fn shrunk_params_fit_and_come_back_whole(
        params in prop::collection::btree_map("[a-z]{1,6}|\\$blob", values(), 0..5),
        task in "[a-z{}\"\\[\\]]{0,3000}", more in any::<bool>(),
        data in prop::collection::vec(any::<u8>(), 0..5000),
    ) {
        let blobs = Blobs::new(1 << 30);
        let task = if more { format!("{{\"a\":\"{}\"}}", "x".repeat(task.len())) } else { task };
        let started = json!({"flow": "f", "task": task, "params": params});
        let written = json!({"env_id": "e", "path": "p", "data": STANDARD.encode(data)});
        for (method, whole) in [("flow.run", started), ("env.write", written)] {
            let shape = Contract::flow().params(method);
            let mut sent = whole.clone();
            blobs.fit(&mut sent, shape, 1024, text);
            prop_assert!(line::size(&sent) <= 1024);
            blobs.restore(&mut sent, shape).unwrap();
            prop_assert_eq!(sent, whole);
        }
    }

    /// Pieces that do not overlap are taken in any order, and any that does is refused.
    #[test]
    fn pieces_come_in_any_order(
        data in prop::collection::vec(any::<u8>(), 1..3000), piece in 1usize..400,
        order in any::<u64>(),
    ) {
        let blobs = Blobs::new(1 << 20);
        let id = blobs.create(data.len() as u64, &hex::encode(Sha256::digest(&data))).unwrap();
        let mut pieces: Vec<_> = data.chunks(piece).enumerate().collect();
        pieces.sort_by_key(|(at, _)| Sha256::digest((order ^ *at as u64).to_le_bytes()));
        for (at, some) in pieces {
            prop_assert_eq!(kind(blobs.read(&id, 0, 1)), "Conflict");
            let at = (at * piece) as u64;
            blobs.write(&id, at, &STANDARD.encode(some)).unwrap();
            prop_assert_eq!(kind(blobs.write(&id, at, &STANDARD.encode(some))), "Conflict");
        }
        let read = blobs.read(&id, 0, data.len() as u64).unwrap();
        prop_assert_eq!(STANDARD.decode(read).unwrap(), data);
    }

    /// Bytes written in any pieces read back in any pieces.
    #[test]
    fn pieces_read_back(data in prop::collection::vec(any::<u8>(), 0..5000), piece in 1usize..700) {
        let blobs = Blobs::new(1 << 20);
        let hash = hex::encode(Sha256::digest(&data));
        let id = blobs.create(data.len() as u64, &hash).unwrap();
        for (at, some) in data.chunks(piece).enumerate() {
            blobs.write(&id, (at * piece) as u64, &STANDARD.encode(some)).unwrap();
        }
        let mut read = Vec::new();
        while read.len() < data.len() {
            let some = blobs.read(&id, read.len() as u64, 333).unwrap();
            read.extend(STANDARD.decode(some).unwrap());
        }
        prop_assert_eq!(read, data);
    }

    #[test]
    fn floats_read_back_as_themselves(float in any::<f64>()) {
        prop_assume!(float.is_finite());
        prop_assert_eq!(repr(float).parse::<f64>().unwrap(), float);
    }
}

fn kind(refused: Result<impl std::fmt::Debug, Fault>) -> String {
    refused.unwrap_err().kind().to_owned()
}

#[test]
fn a_blob_that_is_not_whole_or_not_its_hash_is_refused() {
    let blobs = Blobs::new(100);
    let id = blobs
        .create(3, &hex::encode(Sha256::digest(b"abc")))
        .unwrap();
    assert_eq!(kind(blobs.read(&id, 0, 3)), "Conflict");
    assert_eq!(kind(blobs.write(&id, 3, "YQ==")), "Conflict");
    assert_eq!(kind(blobs.write(&id, u64::MAX, "YQ==")), "Conflict");
    assert_eq!(kind(blobs.write(&id, 0, "YWJjZA==")), "Conflict");
    assert_eq!(kind(blobs.write(&id, 0, "?")), "InvalidParams");
    blobs.write(&id, 0, "YWJk").unwrap();
    assert_eq!(kind(blobs.read(&id, 0, 3)), "Conflict");
    blobs.close(&id);
    assert_eq!(kind(blobs.read(&id, 0, 3)), "NotFound");
    assert_eq!(kind(blobs.create(101, "")), "TooLarge");
}

#[test]
fn a_value_that_looks_like_a_name_goes_as_a_blob() {
    let blobs = Blobs::new(1000);
    let whole = json!({"flow": "f", "task": "", "params": {"a": {"$blob": "mine"}}});
    let mut sent = whole.clone();
    let shape = Contract::flow().params("flow.run");
    assert_eq!(blobs.fit(&mut sent, shape, 65536, text).len(), 1);
    assert!(sent["params"][KEY]["id"].is_string());
    blobs.restore(&mut sent, shape).unwrap();
    assert_eq!(sent, whole);
}

/// Whatever is too long, a line has a few names, and none in what another names.
#[test]
fn many_small_parts_go_together() {
    let shape = Contract::harness().result("traces.collect");
    let action = |at: usize| json!({"name": format!("{at}"), "args": {"text": "y".repeat(400)}});
    let mut actions: Vec<Value> = (0..3000).map(action).collect();
    actions[7]["args"] = json!({"$blob": "mine"});
    actions[9]["args"]["text"] = json!("z".repeat(400_000));
    let whole = json!({"sessions": [{"ident": "s", "actions": actions}]});
    let blobs = Blobs::new(1 << 30);
    let mut sent = whole.clone();
    let began = std::time::Instant::now();
    let made = blobs.fit(&mut sent, shape, 65536, text);
    // One at a time they take minutes, the whole measured again for each.
    assert!(began.elapsed() < std::time::Duration::from_secs(30));
    assert_eq!(made.len(), 1, "{sent}");
    assert!(line::size(&sent) <= 65536);
    blobs.restore(&mut sent, shape).unwrap();
    assert!(sent == whole);
}

#[test]
fn a_blob_holds_what_the_contract_says_stands_there() {
    let flow = Contract::flow();
    let params = |method, name| flow.params(method).member(name).stands();
    assert_eq!(params("flow.run", "task"), Stands::Text);
    assert_eq!(params("env.write", "data"), Stands::Bytes);
    assert_eq!(params("artifact.add", "data"), Stands::Bytes);
    assert_eq!(
        flow.result("env.read").member("data").stands(),
        Stands::Bytes
    );
    assert_eq!(params("flow.run", "params"), Stands::Free);
    assert_eq!(params("agent.run", "output_schema"), Stands::Free);
    assert_eq!(
        flow.result("flow.run").member("value").stands(),
        Stands::Free
    );
    assert_eq!(params("flow.run", "agents"), Stands::Json);
    let harness = Contract::harness();
    let prompt = harness.params("turn.start").member("prompt");
    assert_eq!(prompt.stands(), Stands::Text);
    let env = harness
        .params("session.open")
        .member("agent")
        .member("account");
    assert_eq!(env.member("env").member("KEY").stands(), Stands::Text);
    let blobs = Blobs::new(1000);
    let mut sent = json!({"data": blobs.keep(b"\xff\x00".to_vec())});
    blobs.restore(&mut sent, flow.params("env.write")).unwrap();
    assert_eq!(sent, json!({"data": "/wA="}));
    let mut sent = json!({"path": blobs.keep(b"\xff".to_vec())});
    let refused = blobs.restore(&mut sent, flow.params("env.write"));
    assert_eq!(kind(refused), "InvalidParams");
}

/// REQ-FLOW-018, INV-FLOW-009: the hash of a blob is made once, not again for every piece read.
#[test]
fn a_large_blob_is_read_in_many_pieces() {
    let blobs = Blobs::new(1 << 30);
    let data: Vec<u8> = (0..8usize << 20).map(|at| (at % 251) as u8).collect();
    let hash = hex::encode(Sha256::digest(&data));
    let id = blobs.create(data.len() as u64, &hash).unwrap();
    for (at, some) in data.chunks(1 << 20).enumerate() {
        blobs
            .write(&id, (at as u64) << 20, &STANDARD.encode(some))
            .unwrap();
    }
    let began = std::time::Instant::now();
    let mut read = Vec::new();
    while read.len() < data.len() {
        let some = blobs.read(&id, read.len() as u64, 1024).unwrap();
        read.extend(STANDARD.decode(some).unwrap());
        // Hashed again for each of the 8192 pieces, it takes minutes.
        assert!(began.elapsed() < std::time::Duration::from_secs(30));
    }
    assert!(read == data);
}

/// INV-FLOW-009.
#[test]
fn a_blob_that_is_not_its_hash_is_refused_each_time() {
    let blobs = Blobs::new(100);
    let sha256 = hex::encode(Sha256::digest(b"abc"));
    let id = blobs.create(3, &sha256).unwrap();
    blobs.write(&id, 0, "YWJk").unwrap();
    let name = json!({"id": id, "size": 3, "sha256": sha256});
    for _ in 0..3 {
        assert_eq!(kind(blobs.read(&id, 0, 3)), "Conflict");
        assert_eq!(kind(blobs.bytes(&name)), "Conflict");
    }
}

/// REQ-FLOW-018: what the blobs a message names come to is held to what may be kept, each counted
/// as often as it is named.
#[test]
fn a_message_unpacks_to_no_more_than_may_be_kept() {
    let blobs = Blobs::new(1000);
    let shape = Contract::flow().params("flow.run");
    let restored = |names: &[&Value]| {
        let mut said = json!({"flow": "f", "task": "", "params": {"all": names}});
        blobs.restore(&mut said, shape).map(|()| said)
    };
    let large = blobs.keep(vec![b'x'; 600]);
    assert_eq!(kind(restored(&[&large, &large])), "TooLarge");
    // Another message may name it again.
    for _ in 0..3 {
        let said = restored(&[&large]).unwrap();
        assert_eq!(said["params"]["all"][0], json!("x".repeat(600)));
    }
    blobs.close(large[KEY]["id"].as_str().unwrap());
    let small = blobs.keep(vec![b'y'; 400]);
    let said = restored(&[&small, &small]).unwrap();
    assert_eq!(said["params"]["all"][1], json!("y".repeat(400)));
    assert_eq!(kind(restored(&[&small, &small, &small])), "TooLarge");
    // One alone is let by whatever its size: this side may keep one that is larger.
    blobs.close(small[KEY]["id"].as_str().unwrap());
    let huge = blobs.keep(vec![b'z'; 5000]);
    let said = restored(&[&huge]).unwrap();
    assert_eq!(said["params"]["all"][0], json!("z".repeat(5000)));
}

/// REQ-FLOW-018: blobs of no bytes take room too.
#[test]
fn only_so_many_blobs_are_kept_at_once() {
    let blobs = Blobs::new(1000);
    let first = blobs.create(0, "").unwrap();
    for _ in 1..65_536 {
        blobs.create(0, "").unwrap();
    }
    assert_eq!(kind(blobs.create(0, "")), "TooLarge");
    blobs.close(&first);
    // Closed again, it makes no more room.
    blobs.close(&first);
    blobs.create(0, "").unwrap();
    assert_eq!(kind(blobs.create(0, "")), "TooLarge");
}

/// REQ-FLOW-018: what closes gives back the room it took, and no more.
#[test]
fn a_closed_blob_gives_its_room_back() {
    let blobs = Blobs::new(1000);
    let first = blobs.create(600, "").unwrap();
    assert_eq!(kind(blobs.create(401, "")), "TooLarge");
    let second = blobs.create(400, "").unwrap();
    assert_eq!(kind(blobs.create(1, "")), "TooLarge");
    blobs.close(&second);
    blobs.close(&second);
    assert_eq!(kind(blobs.create(401, "")), "TooLarge");
    blobs.close(&first);
    blobs.create(1000, "").unwrap();
}

/// REQ-FLOW-018: there is no room for more of this side's own while the other has yet to let go of
/// as much as may be kept, however few these are, and what the other makes counts to its own.
#[test]
fn there_is_no_room_while_too_much_is_unread() {
    let blobs = Blobs::new(1000);
    let id = |name: &Value| name[KEY]["id"].as_str().unwrap().to_owned();
    blobs.create(1000, "").unwrap();
    blobs.has_room().unwrap();
    let first = blobs.keep(vec![0; 600]);
    blobs.has_room().unwrap();
    let second = blobs.keep(vec![0; 600]);
    assert_eq!(kind(blobs.has_room()), "TooLarge");
    blobs.close(&id(&first));
    blobs.close(&id(&first));
    blobs.has_room().unwrap();
    blobs.close(&id(&second));
    let huge = blobs.keep(vec![0; 5000]);
    assert_eq!(kind(blobs.has_room()), "TooLarge");
    // What this side lets go of itself is not waited for, and is read as any other.
    let lent = blobs.keep(vec![0; 5000]);
    blobs.lends(&id(&lent));
    blobs.lends(&id(&lent));
    blobs.read(&id(&lent), 0, 1).unwrap();
    blobs.close(&id(&huge));
    blobs.has_room().unwrap();
    blobs.close(&id(&lent));
    let huge = blobs.keep(vec![0; 5000]);
    assert_eq!(kind(blobs.has_room()), "TooLarge");
    blobs.close(&id(&huge));
    blobs.has_room().unwrap();
    while blobs.create(0, "").is_ok() {}
    assert_eq!(kind(blobs.has_room()), "TooLarge");
}

/// REQ-FLOW-018: room is waited for while the other side goes on reading, and no longer.
#[tokio::test(start_paused = true)]
async fn room_is_waited_for_while_anything_is_read() {
    use std::time::Duration;
    let blobs = Blobs::new(1000);
    let name = blobs.keep(vec![0; 5000]);
    let id = name[KEY]["id"].as_str().unwrap();
    let patience = Duration::from_secs(30);
    let began = tokio::time::Instant::now();
    assert_eq!(kind(blobs.room(patience).await), "TooLarge");
    assert!((30..31).contains(&began.elapsed().as_secs()));
    let reads = async {
        for at in 0..10 {
            tokio::time::sleep(Duration::from_secs(20)).await;
            blobs.read(id, at, 1).unwrap();
        }
        tokio::time::sleep(Duration::from_secs(20)).await;
        blobs.close(id);
    };
    let (room, ()) = tokio::join!(blobs.room(patience), reads);
    room.unwrap();
    // What the other side makes and closes itself says nothing of what it reads.
    let theirs: Vec<String> = (0..3).map(|_| blobs.create(10, "").unwrap()).collect();
    let name = blobs.keep(vec![0; 5000]);
    let began = tokio::time::Instant::now();
    let closes = async {
        for one in &theirs {
            tokio::time::sleep(Duration::from_secs(20)).await;
            blobs.close(one);
        }
    };
    let (room, ()) = tokio::join!(
        async {
            let room = blobs.room(patience).await;
            (room, began.elapsed().as_secs())
        },
        closes
    );
    assert_eq!((kind(room.0).as_str(), room.1), ("TooLarge", 30));
    // One this side turns out to let go of itself makes room at once.
    let began = tokio::time::Instant::now();
    let (room, ()) = tokio::join!(blobs.room(patience), async {
        tokio::time::sleep(Duration::from_secs(5)).await;
        blobs.lends(name[KEY]["id"].as_str().unwrap());
    });
    room.unwrap();
    assert_eq!(began.elapsed().as_secs(), 5);
}

/// REQ-FLOW-018: what holds text, or whatever a flow likes, may be long, and nothing else.
#[test]
fn what_is_never_long_is_told_by_the_contract() {
    let flow = Contract::flow();
    for method in ["call.end", "env.release", "session.close", "call.status"] {
        assert!(flow.result(method).is_short(), "{method}");
    }
    for method in ["env.read", "env.exec", "agent.run", "call.begin", "none"] {
        assert!(!flow.result(method).is_short(), "{method}");
    }
}

/// What CPython 3.14's `json.dumps` writes for the same values.
#[test]
fn json_is_written_as_python_writes_it() {
    for (float, said) in [
        (0.0, "0.0"),
        (-0.0, "-0.0"),
        (1.0, "1.0"),
        (0.1, "0.1"),
        (0.0001, "0.0001"),
        (0.00001, "1e-05"),
        (1.5e-7, "1.5e-07"),
        (1e15, "1000000000000000.0"),
        (1e16, "1e+16"),
        (1.234e22, "1.234e+22"),
        (123_456_789.125, "123456789.125"),
        (5e-324, "5e-324"),
        (f64::MAX, "1.7976931348623157e+308"),
        (f64::INFINITY, "Infinity"),
    ] {
        assert_eq!(repr(float), said);
    }
    let value = json!({"b": [1, 2.0, null, true], "a": "é\u{7f}\u{1F600}\n\u{1}\"\\"});
    assert_eq!(
        dumps(&value, Style::DEFAULT),
        r#"{"b": [1, 2.0, null, true], "a": "\u00e9\u007f\ud83d\ude00\n\u0001\"\\"}"#
    );
    assert_eq!(
        dumps(&value, Style::COMPACT),
        "{\"b\":[1,2.0,null,true],\"a\":\"é\u{7f}\u{1F600}\\n\\u0001\\\"\\\\\"}"
    );
    let sorted = Style {
        sorted: true,
        ..Style::COMPACT
    };
    assert!(dumps(&value, sorted).starts_with("{\"a\":"));
}
