//! What becomes of an offer and of its answer where a relay forgets both, or drops who listens.
//! The events are ephemeral: a relay tells one to those that listen just then, and keeps none.

use std::sync::{Arc, Mutex};
use std::time::Duration;

use futures_util::{SinkExt, StreamExt};
use hmz_connector::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};
use hmz_connector::p2p::nostr::Nostr;
use serde_json::{Value, json};
use tokio::net::TcpListener;
use tokio::sync::broadcast;
use tokio_tungstenite::tungstenite::Message;

/// A relay of this test's own. It drops each client that says something `drops` names, once, and
/// the event with it.
struct Relay {
    url: String,
    /// The events it was told, each as often as it was.
    told: Arc<Mutex<Vec<Value>>>,
    /// How many have asked to be told.
    listening: Arc<Mutex<usize>>,
}

type Drops = fn(&Value) -> bool;

async fn relay(drops: Drops) -> Relay {
    let listener = TcpListener::bind(("localhost", 0)).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (tells, _) = broadcast::channel::<Value>(64);
    let told: Arc<Mutex<Vec<Value>>> = Arc::default();
    let listening: Arc<Mutex<usize>> = Arc::default();
    let dropped = Arc::new(Mutex::new(false));
    let (kept, counted) = (Arc::clone(&told), Arc::clone(&listening));
    tokio::spawn(async move {
        loop {
            let (stream, _) = listener.accept().await.unwrap();
            let (tells, told, listening, dropped) = (
                tells.clone(),
                Arc::clone(&kept),
                Arc::clone(&counted),
                Arc::clone(&dropped),
            );
            tokio::spawn(async move {
                let mut hears = tells.subscribe();
                let mut listens = false;
                let mut socket = tokio_tungstenite::accept_async(stream).await.unwrap();
                loop {
                    tokio::select! {
                        said = socket.next() => {
                            let said = match said {
                                Some(Ok(Message::Text(said))) => said,
                                // Answered as it is read on.
                                Some(Ok(Message::Ping(_))) => continue,
                                _ => return,
                            };
                            let said: Value = serde_json::from_str(&said).unwrap();
                            if drops(&said) && !std::mem::replace(&mut *dropped.lock().unwrap(), true) {
                                return;
                            }
                            if said[0] == "EVENT" {
                                told.lock().unwrap().push(said[1].clone());
                                let _ = tells.send(said[1].clone());
                            } else {
                                listens = true;
                                *listening.lock().unwrap() += 1;
                            }
                        }
                        Ok(event) = hears.recv() => {
                            if listens {
                                let said = json!(["EVENT", "", event]).to_string();
                                if socket.send(Message::text(said)).await.is_err() {
                                    return;
                                }
                            }
                        }
                    }
                }
            });
        }
    });
    Relay {
        url: format!("ws://localhost:{port}"),
        told,
        listening,
    }
}

fn seed() -> SeedFn {
    Arc::new(|_| [7; 32])
}

/// Serves by these relays, as a machine does: each offer is answered once.
fn served(relays: &[&Relay]) -> tokio::task::JoinHandle<()> {
    let medium = Nostr::new(relays.iter().map(|one| one.url.clone()).collect());
    let seen = Arc::new(Mutex::new(Vec::new()));
    let answer: AnswerFn = Arc::new(move |offer| {
        let mut seen = seen.lock().unwrap();
        let new = !seen.contains(&offer);
        seen.push(offer.clone());
        Box::pin(async move { new.then(|| [b"to ", &offer[..]].concat()) })
    });
    tokio::spawn(async move { medium.serve([3; 20], answer, seed()).await })
}

/// What an offer by a relay is answered within a time, a little over a resending and a pause.
async fn asked(by: &Relay) -> Option<Vec<u8>> {
    let medium = Nostr::new(vec![by.url.clone()]);
    let opens: OpensFn = Arc::new(|said| said.starts_with(b"to "));
    let asks = medium.ask([3; 20], b"an offer".to_vec(), seed(), opens);
    let within = Duration::from_secs(14);
    tokio::time::timeout(within, asks).await.ok()?.ok()
}

async fn listening(at: &Relay, many: usize) {
    while *at.listening.lock().unwrap() < many {
        tokio::time::sleep(Duration::from_millis(10)).await;
    }
}

/// An event that answers another names it.
fn answers(said: &Value) -> bool {
    let tags = said[1]["tags"].as_array();
    said[0] == "EVENT" && tags.is_some_and(|tags| tags.iter().any(|tag| tag[0] == "e"))
}

#[tokio::test]
async fn an_offer_is_made_again_to_who_was_not_listening_yet() {
    let relay = relay(|_| false).await;
    let mut serving = None;
    let serves = async {
        while relay.told.lock().unwrap().is_empty() {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        serving = Some(served(&[&relay]));
    };
    let (came, ()) = tokio::join!(asked(&relay), serves);
    assert_eq!(came.as_deref(), Some(&b"to an offer"[..]));
    serving.unwrap().abort();
    // The same event, which a machine answers once, and not another one of the same offer.
    let told = relay.told.lock().unwrap();
    let offers: Vec<_> = told
        .iter()
        .filter(|one| !answers(&json!(["EVENT", one])))
        .collect();
    assert!(offers.len() > 1 && offers.iter().all(|one| one["id"] == offers[0]["id"]));
}

#[tokio::test]
async fn a_relay_that_drops_who_asks_is_asked_again() {
    let relay = relay(|said| said[0] == "EVENT" && !answers(said)).await;
    let serving = served(&[&relay]);
    listening(&relay, 1).await;
    assert_eq!(asked(&relay).await.as_deref(), Some(&b"to an offer"[..]));
    serving.abort();
}

#[tokio::test]
async fn an_answer_is_said_again_to_a_relay_that_dropped_who_gave_it() {
    let relay = relay(answers).await;
    let serving = served(&[&relay]);
    listening(&relay, 1).await;
    assert_eq!(asked(&relay).await.as_deref(), Some(&b"to an offer"[..]));
    serving.abort();
}

#[tokio::test]
async fn an_answer_is_said_to_every_relay() {
    let (one, other) = (relay(|_| false).await, relay(|_| false).await);
    let serving = served(&[&one, &other]);
    listening(&one, 1).await;
    listening(&other, 1).await;
    assert!(asked(&one).await.is_some());
    let said = async {
        while other.told.lock().unwrap().is_empty() {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
    };
    let said = tokio::time::timeout(Duration::from_secs(3), said).await;
    assert!(said.is_ok(), "nobody was told by the other relay");
    serving.abort();
}

/// A while by the clock of the test, in steps so small, and each of them so long by that of the
/// system, that what is on its way arrives in time.
async fn passes(seconds: u64) {
    tokio::time::pause();
    for _ in 0..seconds * 10 {
        std::thread::sleep(Duration::from_millis(2));
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    tokio::time::resume();
}

/// A relay whose connection died without a word, as after a sleep or by a router that forgot it.
#[tokio::test]
async fn a_relay_that_went_without_a_word_is_come_back_to() {
    let listener = TcpListener::bind(("localhost", 0)).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let medium = Nostr::new(vec![format!("ws://localhost:{port}")]);
    let answer: AnswerFn = Arc::new(|_| Box::pin(async { None }));
    let serving = tokio::spawn(async move { medium.serve([3; 20], answer, seed()).await });
    let comes = async || {
        let (stream, _) = listener.accept().await.unwrap();
        let mut socket = tokio_tungstenite::accept_async(stream).await.unwrap();
        let said = socket.next().await.unwrap().unwrap();
        assert!(said.to_text().unwrap().starts_with("[\"REQ\""), "{said}");
        socket
    };
    // Kept, and never read again.
    let _gone = comes().await;
    passes(45).await;
    let again = tokio::time::timeout(Duration::from_secs(8), comes()).await;
    assert!(again.is_ok(), "nobody came back");
    serving.abort();
}

#[tokio::test]
async fn a_quiet_relay_that_is_there_is_kept() {
    let relay = relay(|_| false).await;
    let serving = served(&[&relay]);
    listening(&relay, 1).await;
    passes(120).await;
    tokio::time::sleep(Duration::from_secs(6)).await;
    assert_eq!(*relay.listening.lock().unwrap(), 1);
    assert_eq!(asked(&relay).await.as_deref(), Some(&b"to an offer"[..]));
    serving.abort();
}

/// Who goes on asking says why nothing came of it, for who waits no longer.
#[tokio::test]
async fn a_relay_that_is_not_there_is_said_while_it_is_asked() {
    let medium = Nostr::new(vec!["ws://localhost:1".to_owned()]);
    let asks = medium.ask([3; 20], b"x".to_vec(), seed(), Arc::new(|_| true));
    let asked = tokio::time::timeout(Duration::from_secs(2), asks).await;
    assert!(asked.is_err(), "it gave up: {asked:?}");
    let said = medium.trouble().join("; ");
    assert!(
        said.contains("ws://localhost:1") && said.contains("refused"),
        "{said}"
    );
}
