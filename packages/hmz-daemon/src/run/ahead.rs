//! An epic a host was told may start, and the start that follows.

use std::sync::atomic::Ordering;
use std::time::Duration;

use serde_json::{Map, Value, json};
use tokio::io::{AsyncBufReadExt, AsyncWriteExt, BufReader};

use super::stage::{Client, House};
use crate::runner_link::Carrier;
use crate::session::lock;

const STRICT: &str = "strict_cost_caps = true\n";

/// A house whose flow is in a directory, as one that is installed is.
fn house() -> House {
    let house = House::new("", STRICT, false);
    let at = house.places().0.join("flow");
    std::fs::create_dir(&at).unwrap();
    std::fs::write(at.join("flow.py"), "").unwrap();
    *lock(&house.bench.at) = at;
    house
}

fn start() -> Map<String, Value> {
    let said = json!({
        "flow": "one", "task": "it", "agents": {"coder": "claude/opus:high"},
        "budget": {"cost": 5},
    });
    said.as_object().unwrap().clone()
}

/// Has the host told of the start, and goes on once its price list was read for it.
async fn readied(house: &House, client: &Client) -> tokio::task::JoinHandle<()> {
    let (host, id) = (house.host.clone(), client.id.clone());
    let readies = tokio::spawn(async move { host.readies(&id, start()).await });
    for _ in 0..2000 {
        if house.bench.fetched[0].load(Ordering::Relaxed) > 0 {
            return readies;
        }
        tokio::time::sleep(Duration::from_millis(5)).await;
    }
    panic!("it was not admitted ahead");
}

/// One admitted ahead starts as it was admitted, and is asked nothing twice.
#[tokio::test]
async fn what_was_admitted_ahead_is_not_admitted_again() {
    let house = house();
    let one = house.attaches();
    let readies = readied(&house, &one).await;
    one.starts(json!({"budget": {"cost": 5}})).await.unwrap();
    assert_eq!(house.bench.fetched[0].load(Ordering::Relaxed), 1);
    readies.await.unwrap();
}

/// What refused one ahead of its start may be over by the start, which is then not refused by it.
#[tokio::test]
async fn what_was_refused_ahead_is_admitted_afresh() {
    let house = house();
    let one = house.attaches();
    house.bench.unpriced.store(true, Ordering::Relaxed);
    let readies = readied(&house, &one).await;
    house.bench.unpriced.store(false, Ordering::Relaxed);
    let said = one.starts(json!({"budget": {"cost": 5}})).await;
    assert_eq!(said.map_err(|no| no.why).unwrap()["run"], json!(1));
    assert_eq!(house.bench.fetched[0].load(Ordering::Relaxed), 2);
    readies.await.unwrap();
}

/// A start never overtakes what was said ahead of it on the same link, however close it follows.
#[tokio::test(flavor = "multi_thread", worker_threads = 1)]
async fn a_start_finds_what_was_said_just_ahead_of_it() {
    for _ in 0..20 {
        let house = house();
        let one = house.attaches();
        house.bench.unpriced.store(true, Ordering::Relaxed);
        let (mut theirs, ours) = tokio::io::duplex(1 << 16);
        let (from, to) = tokio::io::split(ours);
        let _link = Carrier::new(house.host.clone(), json!({})).over(from, to);
        let ready = json!({"client": one.id, "said": start()});
        let mut asked = ready.clone();
        asked["said"]["do"] = json!("start");
        let both = [("ready", ready), ("ask", asked)].map(|(method, params)| {
            let call = json!({"jsonrpc": "2.0", "id": method, "method": method, "params": params});
            format!("{call}\n")
        });
        // In one piece, as a runner that is slow to read has them.
        theirs.write_all(both.concat().as_bytes()).await.unwrap();
        let mut said = BufReader::new(theirs).lines();
        for _ in both {
            let said = said.next_line().await.unwrap().unwrap();
            let said: Value = serde_json::from_str(&said).unwrap();
            assert!(said["error"].is_null(), "{said}");
            assert!(
                said["id"] == "ready" || said["result"]["ok"] == false,
                "{said}"
            );
        }
        // What was refused ahead, and then the start.
        assert_eq!(house.bench.fetched[0].load(Ordering::Relaxed), 2);
    }
}
