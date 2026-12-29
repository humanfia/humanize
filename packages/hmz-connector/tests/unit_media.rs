//! Unit & integration tests for route parsing, board polling, and P2P racing over in-memory media.

use std::collections::HashMap;
use std::sync::Arc;
use std::time::Duration;

use async_trait::async_trait;
use hmz_connector::net::Secret;
use hmz_connector::net::p2p::IceServers;
use hmz_connector::net::psk;
use hmz_connector::p2p::board::{self, Board};
use hmz_connector::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};
use hmz_connector::p2p::mqtt::Mqtt;
use hmz_connector::p2p::racing::{Serving, dial};
use hmz_connector::route::{Route, parse_host_port};
use tokio::io::{AsyncReadExt, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::{Mutex, Notify};

#[test]
fn route_parsing_matches_contract() {
    assert_eq!(Route::parse("unix:").unwrap(), Route::Unix { path: None });
    assert_eq!(
        Route::parse("unix:/tmp/a.sock").unwrap(),
        Route::Unix {
            path: Some("/tmp/a.sock".into())
        }
    );
    assert!(Route::parse("unix:relative.sock").is_err());
    assert_eq!(
        Route::parse("tcp://127.0.0.1:7443").unwrap(),
        Route::Tcp {
            host: "127.0.0.1".into(),
            port: 7443
        }
    );
    assert!(Route::parse("tcp://127.0.0.1:0").is_err());
    assert_eq!(Route::parse("p2p").unwrap(), Route::P2p);
    assert_eq!(Route::parse("wsl").unwrap(), Route::Wsl { distro: None });
    assert_eq!(
        Route::parse("wsl:Ubuntu").unwrap(),
        Route::Wsl {
            distro: Some("Ubuntu".into())
        }
    );
    assert_eq!(
        parse_host_port("127.0.0.1:0").unwrap(),
        ("127.0.0.1".into(), 0)
    );
    assert_eq!(parse_host_port("[::1]:7443").unwrap(), ("::1".into(), 7443));
    assert!(parse_host_port("tcp://127.0.0.1:7443").is_err());
}

struct MemoryBoard {
    slots: Mutex<HashMap<Vec<u8>, Vec<u8>>>,
}

impl MemoryBoard {
    fn new() -> Self {
        Self {
            slots: Mutex::new(HashMap::new()),
        }
    }
}

#[async_trait]
impl Board for MemoryBoard {
    fn name(&self) -> &'static str {
        "mem-board"
    }

    async fn write(&self, _seed: &SeedFn, slot: &[u8], blob: &[u8]) -> anyhow::Result<()> {
        self.slots.lock().await.insert(slot.to_vec(), blob.to_vec());
        Ok(())
    }

    async fn read(&self, _seed: &SeedFn, slot: &[u8]) -> anyhow::Result<Option<Vec<u8>>> {
        Ok(self.slots.lock().await.get(slot).cloned())
    }
}

#[tokio::test]
async fn board_serve_and_ask_round_trip() {
    let board = Arc::new(MemoryBoard::new());
    let room = [7u8; 20];
    let seed: SeedFn = Arc::new(|_| [0u8; 32]);
    let answer: AnswerFn = Arc::new(|offer: Vec<u8>| {
        Box::pin(async move {
            let mut reply = b"ans:".to_vec();
            reply.extend_from_slice(&offer);
            Some(reply)
        })
    });
    let server = tokio::spawn(board::serve(
        Arc::clone(&board),
        room,
        answer,
        Arc::clone(&seed),
        Duration::from_millis(20),
    ));

    let opens: OpensFn = Arc::new(|b: &[u8]| b.starts_with(b"ans:"));
    let reply = board::ask(
        board.as_ref(),
        room,
        b"offer-1".to_vec(),
        seed,
        opens,
        Duration::from_millis(20),
    )
    .await
    .unwrap();
    assert_eq!(reply, b"ans:offer-1");
    server.abort();
}

struct MemoryMedium {
    slots: Mutex<HashMap<Vec<u8>, Vec<u8>>>,
    notify: Notify,
}

impl MemoryMedium {
    fn new() -> Self {
        Self {
            slots: Mutex::new(HashMap::new()),
            notify: Notify::new(),
        }
    }
}

#[async_trait]
impl Medium for MemoryMedium {
    fn name(&self) -> &'static str {
        "mem-medium"
    }

    async fn serve(&self, room: [u8; 20], answer: AnswerFn, _seed: SeedFn) {
        let mut last: Option<Vec<u8>> = None;
        loop {
            let maybe = self.slots.lock().await.get(room.as_slice()).cloned();
            if let Some(offer) = maybe
                && last.as_ref() != Some(&offer)
            {
                last = Some(offer.clone());
                if let Some(reply) = answer(offer.clone()).await {
                    let id = hmz_connector::p2p::signals::offer_id(&offer);
                    self.slots.lock().await.insert(id.to_vec(), reply);
                    self.notify.notify_waiters();
                }
            }
            tokio::select! {
                _ = self.notify.notified() => {}
                _ = tokio::time::sleep(Duration::from_millis(25)) => {}
            }
        }
    }

    async fn ask(
        &self,
        room: [u8; 20],
        offer: Vec<u8>,
        _seed: SeedFn,
        opens: OpensFn,
    ) -> anyhow::Result<Vec<u8>> {
        let id = hmz_connector::p2p::signals::offer_id(&offer);
        self.slots.lock().await.insert(room.to_vec(), offer);
        self.notify.notify_waiters();
        loop {
            if let Some(reply) = self.slots.lock().await.get(id.as_slice()).cloned()
                && opens(&reply)
            {
                return Ok(reply);
            }
            tokio::select! {
                _ = self.notify.notified() => {}
                _ = tokio::time::sleep(Duration::from_millis(25)) => {}
            }
        }
    }
}

#[tokio::test]
async fn p2p_racing_dial_and_serving_end_to_end_tls_psk() {
    let secret = Secret::generate();
    let medium: Arc<dyn Medium> = Arc::new(MemoryMedium::new());

    let (tx, mut rx) = tokio::sync::mpsc::channel(1);
    let server_secret = secret.clone();
    let mut serving = Serving::new(
        IceServers::none(),
        Arc::new(move |opening| {
            let s = server_secret.clone();
            let tx = tx.clone();
            tokio::spawn(async move {
                let stream = opening.await.unwrap();
                let (mut tls, dev) = psk::answer(stream, move |id| {
                    s.is(id).then(|| ("peer-1".to_owned(), s.clone()))
                })
                .await
                .unwrap();
                assert_eq!(dev, "peer-1");
                let mut buf = [0u8; 5];
                tls.read_exact(&mut buf).await.unwrap();
                assert_eq!(&buf, b"hello");
                tls.write_all(b"world").await.unwrap();
                tls.flush().await.unwrap();
                let _ = tx.send(()).await;
            });
        }),
        vec![Arc::clone(&medium)],
    );
    serving.sync(std::slice::from_ref(&secret));

    let channel = dial(
        secret.clone(),
        IceServers::none(),
        Some(vec![medium]),
        Duration::from_secs(15),
    )
    .await
    .unwrap();
    let mut client_tls = psk::dial(channel, &secret).await.unwrap();
    client_tls.write_all(b"hello").await.unwrap();
    client_tls.flush().await.unwrap();
    let mut reply = [0u8; 5];
    client_tls.read_exact(&mut reply).await.unwrap();
    assert_eq!(&reply, b"world");
    rx.recv().await.unwrap();
    serving.stop_all();
}

/// Reaches nobody, as by a proxy that refuses, or asks for ever.
struct Deaf(Option<&'static str>);

#[async_trait]
impl Medium for Deaf {
    fn name(&self) -> &'static str {
        "deaf"
    }

    async fn serve(&self, _room: [u8; 20], _answer: AnswerFn, _seed: SeedFn) {}

    async fn ask(
        &self,
        _room: [u8; 20],
        _offer: Vec<u8>,
        _seed: SeedFn,
        _opens: OpensFn,
    ) -> anyhow::Result<Vec<u8>> {
        match self.0 {
            Some(why) => Err(anyhow::anyhow!(why).context("no way")),
            None => std::future::pending().await,
        }
    }
}

/// One medium that goes on asking does not hide what is wrong with another.
#[tokio::test]
async fn a_dial_that_times_out_says_what_became_of_each_medium() {
    let media: Vec<Arc<dyn Medium>> = vec![Arc::new(Deaf(Some("refused"))), Arc::new(Deaf(None))];
    let within = Duration::from_secs(2);
    let dialed = dial(Secret::generate(), IceServers::none(), Some(media), within).await;
    let said = dialed.err().unwrap().to_string();
    assert!(said.contains("Timed out"), "{said}");
    assert!(said.contains("deaf: no way: refused"), "{said}");
}

/// The next packet of MQTT 3.1.1 (section 2.2) a client sends: its first byte, and what follows its
/// length, which is less than 128 bytes.
async fn packet(stream: &mut TcpStream) -> (u8, Vec<u8>) {
    let kind = stream.read_u8().await.unwrap();
    let mut rest = vec![0; usize::from(stream.read_u8().await.unwrap())];
    stream.read_exact(&mut rest).await.unwrap();
    (kind, rest)
}

/// REQ-CON-005: an answer is one however soon the broker that gave it is gone.
#[tokio::test]
async fn the_answer_a_broker_ends_with_is_heard() {
    let listener = TcpListener::bind("127.0.0.1:0").await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let broker = tokio::spawn(async move {
        let (mut stream, _) = listener.accept().await.unwrap();
        assert_eq!(packet(&mut stream).await.0, 0x10, "CONNECT");
        stream.write_all(&[0x20, 2, 0, 0]).await.unwrap();
        let (kind, asked) = packet(&mut stream).await;
        assert_eq!(kind, 0x82, "SUBSCRIBE");
        // Its identifier, the length of the topic, the topic, and the QoS.
        let topic = &asked[2..asked.len() - 1];
        stream
            .write_all(&[0x90, 3, asked[0], asked[1], 1])
            .await
            .unwrap();
        assert_eq!(packet(&mut stream).await.0, 0x32, "PUBLISH");
        let said = [topic, b"to an offer"].concat();
        let answer = [&[0x30, u8::try_from(said.len()).unwrap()], &said[..]].concat();
        // The end goes with the answer, so both are there as the client reads.
        stream.write_all(&answer).await.unwrap();
        stream.shutdown().await.unwrap();
    });
    let seed: SeedFn = Arc::new(|_| [7; 32]);
    let opens: OpensFn = Arc::new(|said| said.starts_with(b"to "));
    let came = Mqtt::new(vec![("127.0.0.1".to_owned(), port)], false)
        .ask([3; 20], b"an offer".to_vec(), seed, opens)
        .await;
    broker.await.unwrap();
    assert_eq!(came.unwrap(), b"to an offer");
}
