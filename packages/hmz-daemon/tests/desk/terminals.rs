//! Terminals shown to each who looks at them, typed into, left and come back to.

use std::time::Duration;

use proptest::prelude::*;
use serde_json::{Value, json};

use crate::machine::Machine;
use crate::running::going;
use crate::{MIB, b64, bytes};

/// How often what was printed is waited for: far more often than any of it takes.
const ROUNDS: usize = 200;

/// REQ-DAEMON-033: a terminal is told to whoever opened it and whoever came back to it.
#[tokio::test(start_paused = true)]
async fn req_daemon_033_a_terminal_is_shown_to_each_who_looks_at_it() {
    let root = tempfile::tempdir().unwrap();
    let (doing, alice) = going(Machine::typed(root.path())).await;
    let bob = alice.beside("bob");
    let opened = alice
        .asks("env.term.open", json!({"cols": 100, "rows": 30}))
        .await;
    let term = opened["term"].clone();
    assert_eq!(
        (&opened["shell"], &opened["replay"]),
        (&Value::Null, &json!(""))
    );
    let pty = doing.machine(0).pty_at(0);
    assert_eq!(*pty.size.lock().unwrap(), (100, 30));
    let used = alice.told(|one| one["what"] == "opened a terminal").await;
    assert!(used.get("path").is_none());

    alice
        .does("env.term.input", json!({"term": term, "data": b64("ls\r")}))
        .await;
    alice.drawn(&term, |drawn| drawn == b"ls\r").await;
    assert_eq!(bob.drew(&term), b"");
    let again = json!({"cols": 80, "rows": 24, "term": term});
    let again = bob.asks("env.term.open", again).await;
    assert_eq!(bytes(&again["replay"]), b"ls\r");
    assert_eq!(*pty.size.lock().unwrap(), (80, 24));
    pty.prints(b"both");
    bob.drawn(&term, |drawn| drawn == b"both").await;
    alice.drawn(&term, |drawn| drawn == b"ls\rboth").await;

    alice
        .does(
            "env.term.resize",
            json!({"term": term, "cols": 120, "rows": 40}),
        )
        .await;
    assert_eq!(*pty.size.lock().unwrap(), (120, 40));
    let listed = alice.asks("env.term.list", json!({})).await;
    assert_eq!(
        listed["terms"],
        json!([{
            "term": term, "env": alice.env(), "title": "shell", "cols": 120, "rows": 40, "alive": true,
        }])
    );
    alice.does("env.term.close", json!({ "term": term })).await;
    assert!(pty.is_killed());
    for one in [&alice, &bob] {
        let said = one.told(|one| one["type"] == "term_exit").await;
        assert_eq!((&said["term"], &said["status"]), (&term, &json!(137)));
    }
    let no = alice
        .no("env.term.input", json!({"term": term, "data": ""}))
        .await;
    assert_eq!(
        no,
        format!("There is no terminal {}.", term.as_str().unwrap())
    );
    let no = alice
        .refused("env.term.open", json!({"cols": 1, "rows": 1, "term": "t9"}))
        .await;
    assert_eq!(no, "There is no terminal t9.");
}

/// Of two sizes asked for at once a terminal has the one it is said to have.
#[tokio::test(start_paused = true)]
async fn a_terminal_has_the_size_it_is_listed_with() {
    let root = tempfile::tempdir().unwrap();
    let (doing, alice) = going(Machine::typed(root.path())).await;
    let opened = alice
        .asks("env.term.open", json!({"cols": 80, "rows": 24}))
        .await;
    let bob = alice.beside("bob");
    let sized = |rows: u16| json!({"term": opened["term"], "cols": 90, "rows": rows});
    tokio::join!(
        alice.does("env.term.resize", sized(60)),
        bob.does("env.term.resize", sized(10)),
    );
    let listed = alice.asks("env.term.list", json!({})).await;
    let (_, rows) = *doing.machine(0).pty_at(0).size.lock().unwrap();
    assert_eq!(listed["terms"][0]["rows"], rows);
}

/// REQ-DAEMON-033: one that ends by itself says its status, and is listed while it is looked at.
#[tokio::test(start_paused = true)]
async fn req_daemon_033_a_terminal_that_ended_says_how() {
    let root = tempfile::tempdir().unwrap();
    let (doing, alice) = going(Machine::typed(root.path())).await;
    let term = alice
        .asks("env.term.open", json!({"cols": 80, "rows": 24}))
        .await["term"]
        .clone();
    let pty = doing.machine(0).pty_at(0);
    pty.prints(b"bye");
    pty.ends(3);
    let said = alice.told(|one| one["type"] == "term_exit").await;
    assert_eq!(said["status"], 3);
    assert_eq!(alice.drew(&term), b"bye");
    let listed = alice.asks("env.term.list", json!({})).await;
    assert_eq!(listed["terms"][0]["alive"], false);
    // Typed at, it takes nothing; and whoever comes to it is told what it said, and its end.
    alice
        .does("env.term.input", json!({"term": term, "data": b64("x")}))
        .await;
    let bob = alice.beside("bob");
    let again = json!({"cols": 80, "rows": 24, "term": term});
    let again = bob.asks("env.term.open", again).await;
    assert_eq!(bytes(&again["replay"]), b"bye");
    assert_eq!(
        bob.told(|one| one["type"] == "term_exit").await["status"],
        3
    );
    alice.leaves();
    bob.leaves();
    let carol = bob.beside("carol");
    tokio::time::sleep(Duration::from_secs(1)).await;
    assert_eq!(
        carol.asks("env.term.list", json!({})).await["terms"],
        json!([])
    );
}

/// REQ-DAEMON-033: what nobody has room for is not read, and is all told once it is drawn.
#[tokio::test(start_paused = true)]
async fn req_daemon_033_a_client_that_reads_slowly_is_sent_a_mebibyte() {
    let root = tempfile::tempdir().unwrap();
    let (doing, alice) = going(Machine::typed(root.path())).await;
    let term = alice
        .asks("env.term.open", json!({"cols": 80, "rows": 24}))
        .await["term"]
        .clone();
    let pty = doing.machine(0).pty_at(0);
    let mut whole = Vec::new();
    for n in 0..24u8 {
        let piece = vec![n; 128 << 10];
        pty.prints(&piece);
        whole.extend(piece);
    }
    let (mut drawn, mut turns) = (0, 0);
    while drawn < whole.len() {
        assert!(turns <= ROUNDS, "{drawn} of {} came", whole.len());
        tokio::time::sleep(Duration::from_secs(30)).await;
        let reads = *pty.reads.lock().unwrap();
        let got = alice.drew(&term).len();
        assert!(got > drawn && got - drawn <= MIB, "{} at once", got - drawn);
        tokio::time::sleep(Duration::from_secs(30)).await;
        assert_eq!(
            (alice.drew(&term).len(), *pty.reads.lock().unwrap()),
            (got, reads)
        );
        alice
            .does("env.term.ack", json!({"term": term, "bytes": got - drawn}))
            .await;
        drawn = got;
        turns += 1;
    }
    assert!(turns >= 3, "{turns}");
    assert!(alice.drew(&term) == whole, "in order and whole");
    let longest = alice
        .heard()
        .iter()
        .filter(|one| one["type"] == "term")
        .map(|one| bytes(&one["data"]).len())
        .max();
    assert_eq!(longest, Some(64 << 10));
}

/// REQ-DAEMON-033: of more than 1 MiB printed at once, none is lost to the only client there.
#[tokio::test(start_paused = true)]
async fn req_daemon_033_a_burst_past_a_mebibyte_is_told_whole() {
    let root = tempfile::tempdir().unwrap();
    let (doing, alice) = going(Machine::typed(root.path())).await;
    let term = alice
        .asks("env.term.open", json!({"cols": 80, "rows": 24}))
        .await["term"]
        .clone();
    let pty = doing.machine(0).pty_at(0);
    let mut whole = Vec::new();
    for size in [
        173_431, 32_079, 79_176, 140_345, 135_075, 172_840, 175_756, 139_875, 1,
    ] {
        let piece: Vec<u8> = (0..size).map(|n| ((whole.len() + n) % 251) as u8).collect();
        pty.prints(&piece);
        whole.extend(piece);
    }
    assert_eq!(whole.len(), MIB + 2);
    tokio::time::sleep(Duration::from_secs(1)).await;
    assert_eq!(alice.drew(&term).len(), MIB);
    alice
        .does("env.term.ack", json!({"term": term, "bytes": MIB}))
        .await;
    tokio::time::sleep(Duration::from_secs(1)).await;
    assert!(
        alice.drew(&term) == whole,
        "{} came",
        alice.drew(&term).len()
    );
}

/// REQ-DAEMON-033: one who reads slowly holds up nobody else, and keeps the newest of what it
/// was not sent.
#[tokio::test(start_paused = true)]
async fn req_daemon_033_a_slow_client_holds_up_no_other() {
    let root = tempfile::tempdir().unwrap();
    let (doing, alice) = going(Machine::typed(root.path())).await;
    let bob = alice.beside("bob");
    let term = alice
        .asks("env.term.open", json!({"cols": 80, "rows": 24}))
        .await["term"]
        .clone();
    bob.asks(
        "env.term.open",
        json!({"cols": 80, "rows": 24, "term": term}),
    )
    .await;
    let pty = doing.machine(0).pty_at(0);
    for n in 0..64u8 {
        pty.prints(&vec![n; 64 << 10]);
        tokio::time::sleep(Duration::from_secs(1)).await;
        alice
            .does("env.term.ack", json!({"term": term, "bytes": 64 << 10}))
            .await;
    }
    assert_eq!(alice.drew(&term).len(), 4 * MIB);
    assert_eq!(bob.drew(&term).len(), MIB);
    bob.does("env.term.ack", json!({"term": term, "bytes": MIB}))
        .await;
    tokio::time::sleep(Duration::from_secs(1)).await;
    let drew = bob.drew(&term);
    assert_eq!(
        (drew.len(), drew[MIB], drew[2 * MIB - 1]),
        (2 * MIB, 48, 63)
    );
}

/// REQ-DAEMON-033: coming back, a client gets the output kept, the last 256 KiB, and then the new.
#[tokio::test(start_paused = true)]
async fn req_daemon_033_a_terminal_outlives_its_viewer() {
    let root = tempfile::tempdir().unwrap();
    let (doing, alice) = going(Machine::typed(root.path())).await;
    let term = alice
        .asks("env.term.open", json!({"cols": 80, "rows": 24}))
        .await["term"]
        .clone();
    let bob = alice.beside("bob");
    alice.leaves();
    let pty = doing.machine(0).pty_at(0);
    // More than anybody has room for: with nobody there it is read on.
    for _ in 0..40 {
        pty.prints(&vec![b'x'; 128 << 10]);
    }
    pty.prints(b"end");
    tokio::time::sleep(Duration::from_secs(500)).await;
    assert_eq!(pty.unread(), 0);
    let listed = bob.asks("env.term.list", json!({})).await;
    assert_eq!(listed["terms"][0]["term"], term);
    let back = bob
        .asks(
            "env.term.open",
            json!({"cols": 80, "rows": 24, "term": term}),
        )
        .await;
    let replay = bytes(&back["replay"]);
    assert_eq!(replay.len(), 256 << 10);
    assert!(replay.ends_with(b"xend"));
    pty.prints(b"new");
    bob.drawn(&term, |drawn| drawn == b"new").await;
    // Looked at again, it lives on past the 600 seconds since it was first left.
    tokio::time::sleep(Duration::from_secs(700)).await;
    assert!(!pty.is_killed());
}

/// REQ-DAEMON-033: nobody comes back for 600 seconds.
#[tokio::test(start_paused = true)]
async fn req_daemon_033_a_terminal_nobody_comes_back_to_is_ended() {
    let root = tempfile::tempdir().unwrap();
    let (doing, alice) = going(Machine::typed(root.path())).await;
    let term = alice
        .asks("env.term.open", json!({"cols": 80, "rows": 24}))
        .await["term"]
        .clone();
    let bob = alice.beside("bob");
    let pty = doing.machine(0).pty_at(0);
    tokio::time::sleep(Duration::from_secs(2000)).await;
    alice.leaves();
    tokio::time::sleep(Duration::from_secs(599)).await;
    assert!(!pty.is_killed());
    tokio::time::sleep(Duration::from_secs(2)).await;
    assert!(pty.is_killed());
    let no = bob
        .refused(
            "env.term.open",
            json!({"cols": 80, "rows": 24, "term": term}),
        )
        .await;
    assert_eq!(
        no,
        format!("There is no terminal {}.", term.as_str().unwrap())
    );
}

/// REQ-DAEMON-033: a terminal ends as its environment closes, as its host does, and as it is
/// closed, however far behind whoever looks at it is.
#[tokio::test(start_paused = true)]
async fn req_daemon_033_a_terminal_ends_with_its_environment_or_host() {
    for how in ["environment", "host", "closing"] {
        let root = tempfile::tempdir().unwrap();
        let (doing, alice) = going(Machine::typed(root.path())).await;
        let opened = alice
            .asks("env.term.open", json!({"cols": 80, "rows": 24}))
            .await;
        let pty = doing.machine(0).pty_at(0);
        for _ in 0..24 {
            pty.prints(&vec![b'x'; 128 << 10]);
        }
        tokio::time::sleep(Duration::from_secs(1)).await;
        assert!(pty.unread() > 0, "nobody has room for more");
        match how {
            "environment" => doing.ends(),
            "host" => alice.host.close().await,
            _ => drop(
                alice
                    .does("env.term.close", json!({"term": opened["term"]}))
                    .await,
            ),
        }
        tokio::time::sleep(Duration::from_secs(1)).await;
        assert!(pty.is_killed(), "{how}");
        assert_eq!(pty.unread(), 0, "read out to its end");
        if how != "host" {
            let said = alice.told(|one| one["type"] == "term_exit").await;
            assert_eq!(said["status"], if how == "closing" { 137 } else { 129 });
            assert_eq!(
                alice.heard().last().unwrap()["type"],
                if how == "closing" {
                    "term_exit"
                } else {
                    "envs"
                }
            );
        }
    }
}

/// A real shell on a real terminal: typed into, resized, and its status told.
#[tokio::test(flavor = "multi_thread")]
async fn a_real_shell_is_typed_into() {
    let root = tempfile::tempdir().unwrap();
    let (_doing, alice) = going(Machine::at(root.path())).await;
    let term = alice
        .asks("env.term.open", json!({"cols": 91, "rows": 17}))
        .await["term"]
        .clone();
    let types = async |text: &str| {
        alice
            .does("env.term.input", json!({"term": term, "data": b64(text)}))
            .await;
    };
    let shows =
        |what: &'static str| move |drawn: &[u8]| String::from_utf8_lossy(drawn).contains(what);
    types("stty size; pwd\r").await;
    alice.drawn(&term, shows("17 91\r\n")).await;
    alice
        .does(
            "env.term.resize",
            json!({"term": term, "cols": 40, "rows": 9}),
        )
        .await;
    types("stty size\r").await;
    alice.drawn(&term, shows("9 40\r\n")).await;
    // More than a terminal has room to say is the most it has, and never what is left of it: 0.
    let most = json!({"term": term, "cols": 65_536, "rows": 1});
    alice.does("env.term.resize", most).await;
    types("stty size\r").await;
    alice.drawn(&term, shows("1 65535\r\n")).await;
    let back = json!({"term": term, "cols": 80, "rows": 24});
    alice.does("env.term.resize", back).await;
    types("head -c 700000 /dev/zero | tr '\\0' z; echo; echo do''ne\r").await;
    alice.drawn(&term, shows("done\r\n")).await;
    types("exit 7\r").await;
    assert_eq!(
        alice.told(|one| one["type"] == "term_exit").await["status"],
        7
    );
}

/// REQ-DAEMON-033: a client let go of for falling behind looks at a terminal no more, and holds
/// it up no longer.
#[tokio::test(start_paused = true)]
async fn req_daemon_033_a_client_that_falls_behind_holds_up_no_terminal() {
    let root = tempfile::tempdir().unwrap();
    let (doing, alice) = going(Machine::typed(root.path())).await;
    let term = alice
        .asks("env.term.open", json!({"cols": 80, "rows": 24}))
        .await["term"]
        .clone();
    let pty = doing.machine(0).pty_at(0);
    for n in 0..32u8 {
        pty.prints(&vec![n; 64 << 10]);
    }
    tokio::time::sleep(Duration::from_secs(1)).await;
    assert!(pty.unread() > 0, "held up by alice");
    alice.falls_behind();
    tokio::time::sleep(Duration::from_secs(1)).await;
    assert_eq!(pty.unread(), 0);
    let bob = alice.beside("bob");
    let back = json!({"cols": 80, "rows": 24, "term": term});
    let back = bob.asks("env.term.open", back).await;
    assert_eq!(bytes(&back["replay"]).len(), 256 << 10);
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(100))]

    /// REQ-DAEMON-033: whatever is printed, drawn, left and come back to, what each client is
    /// told is what was printed, in order, and never more than 1 MiB ahead of what it drew.
    #[test]
    fn req_daemon_033_output_is_told_in_order(
        steps in proptest::collection::vec((0u8..5, 1usize..200_000), 1..40),
    ) {
        let runtime = tokio::runtime::Builder::new_current_thread().enable_all().start_paused(true).build().unwrap();
        runtime.block_on(async {
            let root = tempfile::tempdir().unwrap();
            let (doing, first) = going(Machine::typed(root.path())).await;
            let term = first.asks("env.term.open", json!({"cols": 80, "rows": 24})).await["term"].clone();
            let pty = doing.machine(0).pty_at(0);
            let mut printed: Vec<u8> = Vec::new();
            let (mut viewer, mut base, mut acked) = (first, 0, 0);
            for (does, size) in steps {
                match does {
                    0 | 1 => {
                        let some: Vec<u8> = (0..size).map(|n| ((printed.len() + n) % 251) as u8).collect();
                        printed.extend(&some);
                        pty.prints(&some);
                    }
                    2 => tokio::time::sleep(Duration::from_millis(size as u64 % 100)).await,
                    3 => {
                        let some = size.min(viewer.drew(&term).len() - acked);
                        viewer.does("env.term.ack", json!({"term": term, "bytes": some})).await;
                        acked += some;
                    }
                    _ => {
                        let next = viewer.beside("next");
                        viewer.leaves();
                        tokio::time::sleep(Duration::from_secs(1)).await;
                        let back = next.asks("env.term.open", json!({"cols": 80, "rows": 24, "term": term})).await;
                        let replay = bytes(&back["replay"]);
                        assert_eq!(replay.len(), printed.len().min(256 << 10));
                        assert!(printed.ends_with(&replay));
                        (viewer, base, acked) = (next, printed.len(), 0);
                    }
                }
                let drew = viewer.drew(&term);
                assert!(drew.len() - acked <= MIB);
                assert!(printed[base..].starts_with(&drew));
            }
            let mut rounds = 0;
            while viewer.drew(&term).len() < printed.len() - base {
                rounds += 1;
                assert!(rounds <= ROUNDS, "{} of {} came", viewer.drew(&term).len(), printed.len() - base);
                tokio::time::sleep(Duration::from_secs(1)).await;
                let drew = viewer.drew(&term).len();
                viewer.does("env.term.ack", json!({"term": term, "bytes": drew - acked})).await;
                acked = drew;
            }
            assert!(viewer.drew(&term) == printed[base..]);
        });
    }
}
