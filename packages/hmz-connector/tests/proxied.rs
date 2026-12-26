//! The WebSocket media and IPFS go out by the HTTP proxy the environment names (hmz-connector(1),
//! ENVIRONMENT; `protocol/connector/effects.yaml`: `{proxy:url}` and `HTTP_PROXY`, `HTTPS_PROXY`,
//! `ALL_PROXY`, `NO_PROXY`; REQ-CON-008 of their names in small letters). Relay, tracker, router
//! and proxy are this test's own, on this machine.

use std::ffi::OsStr;
use std::os::unix::ffi::OsStrExt;
use std::sync::{Arc, Mutex};
use std::time::Duration;

use base64::Engine as _;
use base64::engine::general_purpose::STANDARD as BASE64;
use futures_util::{SinkExt, StreamExt};
use hmz_connector::p2p::board::Board;
use hmz_connector::p2p::ipns::Ipns;
use hmz_connector::p2p::media::{AnswerFn, Medium, OpensFn, SeedFn};
use hmz_connector::p2p::mqtt::Mqtt;
use hmz_connector::p2p::nostr::Nostr;
use hmz_connector::p2p::webtorrent::WebTorrent;
use openssl::asn1::Asn1Time;
use openssl::bn::BigNum;
use openssl::hash::MessageDigest;
use openssl::nid::Nid;
use openssl::pkey::{PKey, Private};
use openssl::rsa::Rsa;
use openssl::ssl::{Ssl, SslAcceptor, SslMethod};
use openssl::x509::extension::{BasicConstraints, SubjectAlternativeName};
use openssl::x509::{X509, X509Name};
use serde_json::{Value, json};
use tokio::io::{AsyncRead, AsyncReadExt, AsyncWrite, AsyncWriteExt};
use tokio::net::{TcpListener, TcpStream};
use tokio::sync::broadcast;
use tokio_openssl::SslStream;
use tokio_tungstenite::tungstenite::Message;

const VARIABLES: [&str; 8] = [
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
];
/// A name nothing resolves: whoever reaches it had the proxy find it.
const NOWHERE: &str = "meets.invalid";

trait Io: AsyncRead + AsyncWrite + Send + Unpin {}
impl<T: AsyncRead + AsyncWrite + Send + Unpin> Io for T {}

/// Sets the variables of a proxy to these alone.
fn set(given: &[(&str, &str)]) {
    // SAFETY: the one test of this program calls it, between runs of its runtime.
    unsafe {
        VARIABLES.iter().for_each(|one| std::env::remove_var(one));
        given
            .iter()
            .for_each(|(one, to)| std::env::set_var(one, to));
    }
}

/// A certificate for a name, signed by another or, as an authority, by itself.
fn signed(name: &str, by: Option<&(X509, PKey<Private>)>) -> (X509, PKey<Private>) {
    let key = PKey::from_rsa(Rsa::generate(2048).unwrap()).unwrap();
    let mut called = X509Name::builder().unwrap();
    called.append_entry_by_nid(Nid::COMMONNAME, name).unwrap();
    let called = called.build();
    let mut made = X509::builder().unwrap();
    made.set_version(2).unwrap();
    let number = BigNum::from_u32(1 + u32::from(by.is_some())).unwrap();
    made.set_serial_number(&number.to_asn1_integer().unwrap())
        .unwrap();
    made.set_subject_name(&called).unwrap();
    made.set_issuer_name(by.map_or(&called, |(one, _)| one.subject_name()))
        .unwrap();
    made.set_not_before(&Asn1Time::days_from_now(0).unwrap())
        .unwrap();
    made.set_not_after(&Asn1Time::days_from_now(2).unwrap())
        .unwrap();
    made.set_pubkey(&key).unwrap();
    let kind = match by {
        Some((one, _)) => SubjectAlternativeName::new()
            .dns(name)
            .build(&made.x509v3_context(Some(one), None)),
        None => BasicConstraints::new().critical().ca().build(),
    };
    made.append_extension(kind.unwrap()).unwrap();
    made.sign(by.map_or(&key, |(_, key)| key), MessageDigest::sha256())
        .unwrap();
    (made.build(), key)
}

/// What answers as a name, with a certificate that an authority signed.
fn answering(name: &str, by: &(X509, PKey<Private>)) -> SslAcceptor {
    let (own, key) = signed(name, Some(by));
    let mut acceptor = SslAcceptor::mozilla_intermediate(SslMethod::tls()).unwrap();
    acceptor.set_private_key(&key).unwrap();
    acceptor.set_certificate(&own).unwrap();
    acceptor.build()
}

/// A certificate no TLS client can make out, as the store of a system may well hold one.
fn odd(like: &X509) -> String {
    let mut der = like.to_der().unwrap();
    der.extend(b"more than it says it is");
    let text = BASE64.encode(der);
    format!("-----BEGIN CERTIFICATE-----\n{text}\n-----END CERTIFICATE-----\n")
}

async fn secured(stream: TcpStream, by: Option<&SslAcceptor>) -> Option<Box<dyn Io>> {
    let Some(by) = by else {
        return Some(Box::new(stream));
    };
    let mut stream = SslStream::new(Ssl::new(by.context()).unwrap(), stream).unwrap();
    std::pin::Pin::new(&mut stream).accept().await.ok()?;
    Some(Box::new(stream))
}

/// A relay and a tracker in one: what one client says is told to every other, an offer as a
/// tracker tells one. Gives its port, and how many have asked to be told.
async fn meets(by: Option<SslAcceptor>) -> (u16, Arc<Mutex<usize>>) {
    let listener = TcpListener::bind(("localhost", 0)).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let (tells, _) = broadcast::channel::<(usize, String)>(64);
    let waiting = Arc::new(Mutex::new(0));
    let counted = Arc::clone(&waiting);
    tokio::spawn(async move {
        for me in 0..=usize::MAX {
            let (stream, _) = listener.accept().await.unwrap();
            let (tells, by, waiting) = (tells.clone(), by.clone(), Arc::clone(&counted));
            tokio::spawn(async move {
                let mut told = tells.subscribe();
                let stream = secured(stream, by.as_ref()).await?;
                let mut socket = tokio_tungstenite::accept_async(stream).await.ok()?;
                loop {
                    tokio::select! {
                        said = socket.next() => {
                            let Message::Text(said) = said?.ok()? else { continue };
                            let said: Value = serde_json::from_str(&said).ok()?;
                            let tell = if said[0] == "EVENT" {
                                json!(["EVENT", "", said[1]])
                            } else if let Some(offer) = said.pointer("/offers/0") {
                                json!({"action": "announce", "peer_id": said["peer_id"],
                                       "offer_id": offer["offer_id"], "offer": offer["offer"]})
                            } else if said.get("answer").is_some() {
                                said
                            } else {
                                *waiting.lock().unwrap() += 1;
                                continue;
                            };
                            let _ = tells.send((me, tell.to_string()));
                        }
                        Ok((from, said)) = told.recv() => {
                            if from != me {
                                socket.send(Message::text(said)).await.ok()?;
                            }
                        }
                    }
                }
                #[allow(unreachable_code)]
                Some(())
            });
        }
    });
    (port, waiting)
}

/// An HTTP proxy that takes every client wherever it asks to go to one port of this machine, or
/// answers it `refuses`. Gives its port, and the head of each request.
async fn proxy(
    to: u16,
    refuses: Option<&'static str>,
    by: Option<SslAcceptor>,
) -> (u16, Arc<Mutex<Vec<String>>>) {
    let listener = TcpListener::bind(("localhost", 0)).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let heads: Arc<Mutex<Vec<String>>> = Arc::default();
    let kept = Arc::clone(&heads);
    tokio::spawn(async move {
        loop {
            let (stream, _) = listener.accept().await.unwrap();
            let (kept, by) = (Arc::clone(&kept), by.clone());
            tokio::spawn(async move {
                let mut stream = secured(stream, by.as_ref()).await?;
                let mut head = Vec::new();
                while !head.ends_with(b"\r\n\r\n") {
                    head.push(stream.read_u8().await.ok()?);
                }
                kept.lock().unwrap().push(String::from_utf8(head).unwrap());
                let said = refuses.unwrap_or("200 Connection established");
                // With a header more, which a client is to read past.
                let said = format!("HTTP/1.1 {said}\r\nVia: 1.1 test\r\n\r\n");
                stream.write_all(said.as_bytes()).await.ok()?;
                if refuses.is_none() {
                    let mut there = TcpStream::connect(("localhost", to)).await.unwrap();
                    let _ = tokio::io::copy_bidirectional(&mut stream, &mut there).await;
                }
                Some(())
            });
        }
    });
    (port, heads)
}

/// Has one end of a medium wait for an offer and the other make one: what the other is answered.
async fn met(medium: Arc<dyn Medium>, waiting: &Mutex<usize>) -> anyhow::Result<Vec<u8>> {
    let seed: SeedFn = Arc::new(|_| [7; 32]);
    let answer: AnswerFn =
        Arc::new(|offer| Box::pin(async move { Some([b"to ", &offer[..]].concat()) }));
    let opens: OpensFn = Arc::new(|said| said.starts_with(b"to "));
    let before = *waiting.lock().unwrap();
    let serving = {
        let (medium, seed) = (Arc::clone(&medium), Arc::clone(&seed));
        tokio::spawn(async move { medium.serve([3; 20], answer, seed).await })
    };
    let came = tokio::time::timeout(Duration::from_secs(20), async {
        while *waiting.lock().unwrap() == before {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        medium.ask([3; 20], b"an offer".to_vec(), seed, opens).await
    });
    let came = came.await;
    serving.abort();
    came.map_err(|_| anyhow::anyhow!("nobody met"))?
}

/// A router of IPFS that keeps nothing: each name asked of it is one it has none of. Gives its
/// port, and how many have asked.
async fn router(by: SslAcceptor) -> (u16, Arc<Mutex<usize>>) {
    let listener = TcpListener::bind(("localhost", 0)).await.unwrap();
    let port = listener.local_addr().unwrap().port();
    let asked = Arc::new(Mutex::new(0));
    let counted = Arc::clone(&asked);
    tokio::spawn(async move {
        loop {
            let (stream, _) = listener.accept().await.unwrap();
            let (by, counted) = (by.clone(), Arc::clone(&counted));
            tokio::spawn(async move {
                let mut stream = secured(stream, Some(&by)).await?;
                let mut head = Vec::new();
                while !head.ends_with(b"\r\n\r\n") {
                    head.push(stream.read_u8().await.ok()?);
                }
                *counted.lock().unwrap() += 1;
                let none =
                    "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
                stream.write_all(none.as_bytes()).await.ok()?;
                stream.shutdown().await.ok()
            });
        }
    });
    (port, asked)
}

/// What is found at a place by a router at a URL: `Ok` of nothing where it is reached.
async fn looks(url: &str) -> Result<(), String> {
    let seed: SeedFn = Arc::new(|_| [7; 32]);
    let found = Ipns::new(url.to_owned()).read(&seed, b"a place").await;
    match found {
        Ok(found) => Ok(assert_eq!(found, None)),
        Err(why) => Err(format!("{why:#}")),
    }
}

fn both(url: &str) -> [Arc<dyn Medium>; 2] {
    let urls = vec![url.to_owned()];
    [
        Arc::new(Nostr::new(urls.clone())),
        Arc::new(WebTorrent::new(urls)),
    ]
}

/// What a medium says that reaches nobody.
async fn fails(medium: &Arc<dyn Medium>) -> String {
    let asks = medium.ask(
        [3; 20],
        b"x".to_vec(),
        Arc::new(|_| [7; 32]),
        Arc::new(|_| true),
    );
    // One that goes on trying says it beside.
    let troubles = async {
        while medium.trouble().is_empty() {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        medium.trouble().join("; ")
    };
    let said = async {
        tokio::select! {
            asked = asks => asked.unwrap_err().to_string(),
            said = troubles => said,
        }
    };
    tokio::time::timeout(Duration::from_secs(20), said)
        .await
        .expect("an answer in time")
}

fn runs(does: impl Future<Output = ()>) {
    let mut made = tokio::runtime::Builder::new_multi_thread();
    made.worker_threads(2)
        .enable_all()
        .build()
        .unwrap()
        .block_on(does);
}

/// One test, since the variables are the whole program's.
#[test]
fn the_media_go_by_the_proxy_the_environment_names() {
    let (authority, unknown) = (signed("a test", None), signed("nobody", None));
    let kept = tempfile::NamedTempFile::new().unwrap();
    let trusted = String::from_utf8(authority.0.to_pem().unwrap()).unwrap();
    std::fs::write(kept.path(), odd(&authority.0) + &trusted).unwrap();
    // SAFETY: as in `set`.
    unsafe { std::env::set_var("SSL_CERT_FILE", kept.path()) };
    let log = tempfile::NamedTempFile::new().unwrap();
    // As the program itself has it, but for where it goes.
    tracing_subscriber::fmt()
        .with_writer(Mutex::new(log.reopen().unwrap()))
        .with_max_level(tracing::Level::WARN)
        .init();
    let logged = || std::fs::read_to_string(log.path()).unwrap();

    // Plain, by HTTP_PROXY, which goes before ALL_PROXY; who asks is said, decoded.
    runs(async {
        let (to, waiting) = meets(None).await;
        let (port, heads) = proxy(to, None, None).await;
        let given = format!("http://ada:p%40ss@localhost:{port}");
        set(&[("HTTP_PROXY", &given), ("ALL_PROXY", "http://localhost:1")]);
        for medium in both(&format!("ws://{NOWHERE}/announce")) {
            let came = met(Arc::clone(&medium), &waiting).await.unwrap();
            assert_eq!(came, b"to an offer", "{}", medium.name());
        }
        let heads = heads.lock().unwrap();
        assert_eq!(heads.len(), 4, "both ends of both media: {heads:?}");
        for head in heads.iter() {
            assert!(
                head.starts_with(&format!("CONNECT {NOWHERE}:80 HTTP/1.1\r\n")),
                "{head}"
            );
            assert!(
                head.contains(&format!("\r\nHost: {NOWHERE}:80\r\n")),
                "{head}"
            );
            // `ada:p@ss`
            assert!(
                head.contains("\r\nProxy-Authorization: Basic YWRhOnBAc3M=\r\n"),
                "{head}"
            );
        }
    });

    // Secured, by HTTPS_PROXY: secured to the relay itself, by a proxy that is secured too or not.
    let relay = answering(NOWHERE, &authority);
    let near = answering("localhost", &authority);
    for over in [None, Some(near.clone())] {
        runs(async {
            let (to, waiting) = meets(Some(relay.clone())).await;
            let scheme = if over.is_some() { "https" } else { "http" };
            let (port, heads) = proxy(to, None, over).await;
            let given = format!("{scheme}://localhost:{port}");
            set(&[
                ("HTTPS_PROXY", &given),
                ("HTTP_PROXY", "http://localhost:1"),
            ]);
            for medium in both(&format!("wss://{NOWHERE}")) {
                let came = met(Arc::clone(&medium), &waiting).await.unwrap();
                assert_eq!(came, b"to an offer", "{} by {scheme}", medium.name());
            }
            let heads = heads.lock().unwrap();
            assert_eq!(heads.len(), 4);
            assert!(
                heads[0].starts_with(&format!("CONNECT {NOWHERE}:443 HTTP/1.1\r\n")),
                "{heads:?}"
            );
            assert!(!heads[0].contains("Authorization"), "{heads:?}");
        });
    }

    // Each end is who it is asked for as, and known to somebody trusted: a relay that answers as
    // the proxy, one nobody knows, and a proxy nobody knows.
    for (relay, over) in [
        (near.clone(), None),
        (answering(NOWHERE, &unknown), None),
        (relay, Some(answering("localhost", &unknown))),
    ] {
        runs(async {
            let (to, waiting) = meets(Some(relay)).await;
            let scheme = if over.is_some() { "https" } else { "http" };
            let (port, _) = proxy(to, None, over).await;
            set(&[("HTTPS_PROXY", &format!("{scheme}://localhost:{port}"))]);
            for medium in both(&format!("wss://{NOWHERE}")) {
                let said = fails(&medium).await;
                assert!(said.contains("certificate"), "{said}");
            }
            assert_eq!(*waiting.lock().unwrap(), 0);
        });
    }

    // The certificate nothing can be made of does not take the brokers of mqtt away either.
    runs(async {
        let listener = TcpListener::bind(("localhost", 0)).await.unwrap();
        let port = listener.local_addr().unwrap().port();
        let broker = Mqtt::new(vec![("localhost".to_owned(), port)], true);
        let asks = tokio::spawn(async move {
            let seed: SeedFn = Arc::new(|_| [7; 32]);
            broker
                .ask([3; 20], b"x".to_vec(), seed, Arc::new(|_| true))
                .await
        });
        let came = tokio::time::timeout(Duration::from_secs(5), listener.accept());
        let (stream, _) = came.await.expect("a client in time").unwrap();
        assert!(secured(stream, Some(&near)).await.is_some());
        asks.abort();
    });

    // ALL_PROXY where the scheme has none of its own, and an empty one is none; no scheme is http.
    runs(async {
        let (to, waiting) = meets(None).await;
        let (port, heads) = proxy(to, None, None).await;
        set(&[
            ("ALL_PROXY", &format!("localhost:{port}")),
            ("HTTP_PROXY", ""),
        ]);
        for medium in both(&format!("ws://{NOWHERE}:81")) {
            assert_eq!(met(medium, &waiting).await.unwrap(), b"to an offer");
        }
        assert!(heads.lock().unwrap()[0].starts_with(&format!("CONNECT {NOWHERE}:81 ")));
    });

    // Straight to what NO_PROXY names.
    for (named, straight) in [
        ("localhost", true),
        ("*", true),
        (" other.invalid , LOCALHOST", true),
        ("host", false),
        ("other.invalid", false),
        ("", false),
    ] {
        runs(async {
            let (to, waiting) = meets(None).await;
            let (port, heads) = proxy(to, None, None).await;
            set(&[
                ("HTTP_PROXY", &format!("http://localhost:{port}")),
                ("NO_PROXY", named),
            ]);
            for medium in both(&format!("ws://localhost:{to}")) {
                assert_eq!(met(medium, &waiting).await.unwrap(), b"to an offer");
            }
            assert_eq!(
                heads.lock().unwrap().is_empty(),
                straight,
                "NO_PROXY={named:?}"
            );
        });
    }

    // IPFS too, and each by the name in small letters where the one in capitals is not set.
    for set_by in ["HTTPS_PROXY", "ALL_PROXY", "https_proxy", "all_proxy"] {
        runs(async {
            let (to, waiting) = meets(Some(answering(NOWHERE, &authority))).await;
            let (port, heads) = proxy(to, None, None).await;
            let given = format!("http://ada:p%40ss@localhost:{port}");
            // Not for `https`, whatever it says.
            set(&[(set_by, &given), ("http_proxy", "http://localhost:1")]);
            for medium in both(&format!("wss://{NOWHERE}")) {
                let came = met(Arc::clone(&medium), &waiting).await.unwrap();
                assert_eq!(came, b"to an offer", "{} by {set_by}", medium.name());
            }
            assert_eq!(heads.lock().unwrap().len(), 4, "{set_by}");

            let (to, asked) = router(answering(NOWHERE, &authority)).await;
            let (port, heads) = proxy(to, None, None).await;
            set(&[(set_by, &format!("http://ada:p%40ss@localhost:{port}"))]);
            looks(&format!("https://{NOWHERE}/routing/v1"))
                .await
                .unwrap();
            assert_eq!(*asked.lock().unwrap(), 1);
            let heads = heads.lock().unwrap();
            assert_eq!(heads.len(), 1, "{set_by}: {heads:?}");
            let head = heads[0].to_ascii_lowercase();
            assert!(head.starts_with(&format!("connect {NOWHERE}:443 http/1.1\r\n")));
            assert!(
                head.contains("\r\nproxy-authorization: basic ywrhonbac3m=\r\n"),
                "{head}"
            );
        });
    }
    runs(async {
        let (to, waiting) = meets(None).await;
        let (port, heads) = proxy(to, None, None).await;
        let given = format!("http://localhost:{port}");
        set(&[("http_proxy", &given)]);
        for medium in both(&format!("ws://{NOWHERE}")) {
            assert_eq!(met(medium, &waiting).await.unwrap(), b"to an offer");
        }
        assert_eq!(heads.lock().unwrap().len(), 4);
    });

    // The one in capitals goes before the one in small letters, and `no_proxy` is read as well.
    runs(async {
        let (to, asked) = router(near.clone()).await;
        let (port, heads) = proxy(to, None, None).await;
        let (good, gone) = (format!("http://localhost:{port}"), "http://localhost:1");
        let url = format!("https://localhost:{to}");
        set(&[("HTTPS_PROXY", &good), ("https_proxy", gone)]);
        looks(&url).await.unwrap();
        set(&[("HTTPS_PROXY", ""), ("https_proxy", &good)]);
        looks(&url).await.unwrap();
        assert_eq!(heads.lock().unwrap().len(), 2);
        set(&[("https_proxy", gone)]);
        looks(&url).await.unwrap_err();
        assert_eq!(
            *asked.lock().unwrap(),
            2,
            "one was reached around the proxy"
        );
        for given in [
            [("https_proxy", gone), ("no_proxy", "localhost")],
            [("HTTPS_PROXY", gone), ("no_proxy", "localhost")],
            [("HTTPS_PROXY", gone), ("NO_PROXY", "*")],
        ] {
            set(&given);
            looks(&url).await.unwrap();
        }
        set(&[
            ("https_proxy", gone),
            ("no_proxy", "localhost"),
            ("NO_PROXY", "other.invalid"),
        ]);
        looks(&url).await.unwrap_err();
        assert_eq!(heads.lock().unwrap().len(), 2);
        assert_eq!(*asked.lock().unwrap(), 5);
    });

    // A socks proxy named in capitals is refused by each, and one in small letters that is no URL.
    runs(async {
        let (to, waiting) = meets(None).await;
        let (port, asked) = router(near.clone()).await;
        for (name, given, why) in [
            (
                "ALL_PROXY",
                "socks5://ada:secret@localhost:1",
                "only http and https proxies are supported",
            ),
            ("all_proxy", "http://ada:1/secret@localhost:1", "all_proxy"),
        ] {
            set(&[(name, given)]);
            let mut all = vec![
                looks(&format!("https://localhost:{port}"))
                    .await
                    .unwrap_err(),
            ];
            for medium in both(&format!("ws://localhost:{to}")) {
                all.push(fails(&medium).await);
            }
            for said in all {
                assert!(said.contains(why) && said.contains(name), "{said}");
                assert!(!said.contains("secret") && !said.contains("ada"), "{said}");
            }
        }
        let reached = (*waiting.lock().unwrap(), *asked.lock().unwrap());
        assert_eq!(reached, (0, 0), "one was reached around the proxy");
    });

    // One that refuses, is none, is of a kind not spoken, or is no URL, be it for a password that
    // was not escaped: never gone around, and told of without what it is asked with.
    let refused = "407 Proxy Authentication Required";
    runs(async {
        let (to, waiting) = meets(None).await;
        let (port, _) = proxy(to, Some(refused), None).await;
        for (given, whys) in [
            (
                &format!("http://ada:secret@localhost:{port}")[..],
                &[refused][..],
            ),
            ("http://ada:secret@localhost:1", &["localhost:1", "refused"]),
            ("socks5://ada:secret@localhost:1", &["HTTP_PROXY", "socks5"]),
            ("http://ada:1#secret@localhost:1", &["HTTP_PROXY"]),
            ("http://ada:1?secret@localhost:1", &["HTTP_PROXY"]),
            ("http://ada:1/secret@localhost:1", &["HTTP_PROXY"]),
            ("ada:1/secret@localhost:1", &["HTTP_PROXY"]),
            ("ada:x://secret@localhost:1", &["HTTP_PROXY"]),
            ("http://ada:secret@local host:1", &["HTTP_PROXY"]),
        ] {
            set(&[("HTTP_PROXY", given)]);
            for medium in both(&format!("ws://localhost:{to}")) {
                let said = fails(&medium).await;
                assert!(whys.iter().all(|why| said.contains(why)), "{given}: {said}");
                assert!(!said.contains("secret") && !said.contains("ada"), "{said}");
            }
        }
        for name in ["HTTP_PROXY", "NO_PROXY"] {
            set(&[("HTTP_PROXY", "http://localhost:1")]);
            let no_text = OsStr::from_bytes(b"http://ada:\xffsecret@localhost:1");
            // SAFETY: as in `set`: nothing else runs.
            unsafe { std::env::set_var(name, no_text) };
            for medium in both(&format!("ws://localhost:{to}")) {
                let said = fails(&medium).await;
                assert!(said.contains(name) && !said.contains("secret"), "{said}");
            }
        }
        let met = *waiting.lock().unwrap();
        assert_eq!(met, 0, "none was met going around the proxy");
    });

    // Who waits for peers says so, once for all the servers it takes away. A server that is gone
    // is not worth a word: there are others.
    assert_eq!(logged(), "", "nothing is said until then");
    runs(async {
        let (port, _) = proxy(1, Some(refused), None).await;
        let waits = async |given: &[(&str, &str)]| {
            set(given);
            let before = logged();
            let mut serving = tokio::task::JoinSet::new();
            for at in 1..4 {
                for medium in both(&format!("ws://localhost:{at}")) {
                    let (answer, seed): (AnswerFn, SeedFn) = (
                        Arc::new(|_| Box::pin(async { None })),
                        Arc::new(|_| [7; 32]),
                    );
                    serving.spawn(async move { medium.serve([3; 20], answer, seed).await });
                }
            }
            tokio::time::sleep(Duration::from_secs(1)).await;
            logged().strip_prefix(&before).unwrap().to_owned()
        };
        assert_eq!(waits(&[]).await, "");
        for (given, why) in [
            (format!("http://ada:secret@localhost:{port}"), refused),
            ("http://ada:secret@localhost:1".to_owned(), "refused"),
            ("socks5://ada:secret@localhost:1".to_owned(), "socks5"),
        ] {
            let said = waits(&[("HTTP_PROXY", &given)]).await;
            assert_eq!(said.lines().count(), 1, "{said}");
            assert!(said.contains(why) && !said.contains("secret"), "{said}");
            assert_eq!(waits(&[("HTTP_PROXY", &given)]).await, "", "said once");
        }
    });

    // A socks proxy named in small letters is left aside, by each, and said once without its value.
    let before = logged();
    runs(async {
        let (to, waiting) = meets(None).await;
        let (port, asked) = router(near.clone()).await;
        set(&[("all_proxy", "socks5://ada:secret@localhost:1080")]);
        for medium in both(&format!("ws://localhost:{to}")) {
            assert_eq!(met(medium, &waiting).await.unwrap(), b"to an offer");
        }
        looks(&format!("https://localhost:{port}")).await.unwrap();
        assert_eq!(*asked.lock().unwrap(), 1);
        let all = logged();
        let said = all.strip_prefix(&before).unwrap();
        assert_eq!(said.lines().count(), 1, "{said}");
        assert!(
            said.contains("WARN") && said.contains("all_proxy"),
            "{said}"
        );
        for one in ["secret", "ada", "localhost", "1080"] {
            assert!(!said.contains(one), "{said}");
        }

        // As though it were not set: another that is one is gone by.
        let (port, heads) = proxy(to, None, None).await;
        set(&[
            ("http_proxy", "socks5://localhost:1080"),
            ("ALL_PROXY", &format!("http://localhost:{port}")),
        ]);
        for medium in both(&format!("ws://{NOWHERE}")) {
            assert_eq!(met(medium, &waiting).await.unwrap(), b"to an offer");
        }
        assert_eq!(heads.lock().unwrap().len(), 4);
    });

    // Who waits for peers over IPFS says what is wrong with the proxy too.
    runs(async {
        set(&[("HTTPS_PROXY", "socks4://ada:secret@localhost:1")]);
        let before = logged();
        let (answer, seed): (AnswerFn, SeedFn) = (
            Arc::new(|_| Box::pin(async { None })),
            Arc::new(|_| [7; 32]),
        );
        let ipfs = Ipns::new("https://localhost:1".to_owned());
        let serves = ipfs.serve([3; 20], answer, seed);
        let ended = tokio::time::timeout(Duration::from_secs(1), serves).await;
        assert!(ended.is_err());
        let all = logged();
        let said = all.strip_prefix(&before).unwrap();
        assert_eq!(said.lines().count(), 1, "{said}");
        assert!(
            said.contains("socks4") && !said.contains("secret"),
            "{said}"
        );
    });
}
