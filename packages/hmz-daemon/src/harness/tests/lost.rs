//! Conversations whose process was lost, and which no other can take up.

use super::*;

const PLAIN: &str = "plain/m:high";
const NO_COPY: &str = "plain cannot fork a session";

/// A bench whose harness `plain` copies no conversation, for an agent walked along these steps.
fn bench(root: &'static str, steps: &[Step]) -> Bench {
    let mut roots = HashMap::new();
    roots.insert(root, steps.to_vec());
    let bench = Bench::new().walked(Book {
        roots,
        ..Book::default()
    });
    bench.serving("plain", "[]");
    bench.installs("other", |said| said);
    bench
}

/// REQ-HRNDRV-017, REQ-HRNDRV-027: a harness that copies no conversation carries none on, one whose
/// process was lost neither.
#[tokio::test]
async fn req_hrndrv_017_a_lost_conversation_nobody_can_copy_is_refused() {
    let bench = Bench::new();
    bench.serving("plain", "[]");
    let agent = bench.agent("plain/m").await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let failed = bench.turn(&session, "fail HarnessError it could not").await;
    assert_eq!(failed.unwrap_err().lost, None);
    let died = bench.turn(&session, "die").await.unwrap_err();
    assert_eq!((&*died.kind, died.lost), ("HarnessDropped", None));
    for opened in [2, 3] {
        let refused = bench.turn(&session, "echo b").await.unwrap_err();
        assert_eq!(refused.kind, "UnsupportedOperation");
        assert_eq!(refused.message, NO_COPY);
        assert!(refused.fields.is_empty());
        let lost = refused.lost.unwrap();
        assert!(!lost.asked && lost.went.is_none());
        assert_eq!(bench.asked("plain", "session.open").len(), opened);
    }
    assert_eq!(bench.prompts("plain").len(), 3);
}

/// REQ-DAEMON-043, REQ-HRNDRV-027: a turn that is tried again fails with what its last attempt did,
/// and not with the refusal of its conversation, which is asked for once.
#[tokio::test]
async fn req_daemon_043_a_turn_lost_with_its_process_says_that_it_was() {
    let bench = bench(PLAIN, &[take(PLAIN), take(PLAIN), take(PLAIN), take(PLAIN)]);
    let agent = bench.agent(PLAIN).await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let failed = bench.turn(&session, "die").await.unwrap_err();
    assert_eq!(failed.kind, "HarnessDropped");
    assert!(failed.message.contains("plain is gone"), "{failed}");
    let lost = failed.lost.unwrap();
    assert_eq!((&*lost.why, lost.asked), (NO_COPY, true));
    assert_eq!(lost.went.unwrap().message, failed.message);
    assert_eq!(bench.asked("plain", "session.open").len(), 2);
}

/// REQ-HRNDRV-027: every call a process leaves unanswered as it ends fails, whoever made it.
#[tokio::test]
async fn req_hrndrv_027_every_turn_of_a_process_that_ends_fails() {
    let bench = Bench::new();
    bench.serving("plain", "[]");
    let agent = bench.agent("plain/m").await;
    let mut held = Vec::new();
    for _ in 0..3 {
        let session = agent.open(bench.opening()).await.unwrap();
        assert_eq!(bench.turn(&session, "echo a").await, text("a"));
        held.push(session);
    }
    assert_eq!(bench.asked("plain", "driver.hello").len(), 1);
    let [one, two, dies] = &held[..] else {
        panic!("three")
    };
    let dying = async {
        while bench.prompts("plain").len() < 5 {
            tokio::time::sleep(Duration::from_millis(10)).await;
        }
        bench.turn(dies, "die").await
    };
    let all = async { tokio::join!(bench.turn(one, "wait"), bench.turn(two, "wait"), dying) };
    let all = tokio::time::timeout(Duration::from_secs(60), all).await;
    let (one, two, dies) = all.expect("no turn waits for an answer that cannot come");
    for failed in [one, two, dies] {
        assert_eq!(failed.unwrap_err().kind, "HarnessDropped");
    }
}

/// REQ-DAEMON-043: a turn whose conversation is lost goes on at the next route, and the next turn
/// begins anew where its nous does, which is said.
#[tokio::test]
async fn req_daemon_043_a_turn_goes_on_where_its_conversation_is_lost() {
    let there = "other/n:low";
    let bench = bench(PLAIN, &[take(PLAIN), take(PLAIN), take(there)]);
    let agent = bench.agent(PLAIN).await;
    let session = agent.open(bench.opening()).await.unwrap();
    assert_eq!(bench.turn(&session, "echo a").await, text("a"));
    let dies = |step| does(json!({"plain": [{"die": 1}], "other": [step]}));
    let landed = bench.turn(&session, &dies(json!({"say": "there"}))).await;
    assert_eq!(landed, text("there"));
    let notice = bench.said("notice").pop().unwrap();
    assert!(notice.contains("; carrying on as other/n:low"), "{notice}");
    assert_eq!(session.runs_at(), ("n".into(), "low".into()));

    assert_eq!(bench.turn(&session, "echo b").await, text("b"));
    let notice = bench.said("notice").pop().unwrap();
    assert_eq!(
        notice,
        format!(
            "what was said to plain before could not be carried on ({NO_COPY}); beginning anew there"
        )
    );
    assert_eq!(session.runs_at(), ("m".into(), "high".into()));
    assert_eq!(bench.prompts("plain").len(), 3);
    let opened = bench.asked("plain", "session.open");
    let carried: Vec<_> = opened
        .iter()
        .map(|one| one["carry_on"].is_object())
        .collect();
    assert_eq!(carried, [false, true, true, false]);
}
