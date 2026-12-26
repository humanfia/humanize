//! Outworlders: asked, shown, and away.

use serde_json::{Value, json};

use super::bench::{Bench, Wire, agent};
use crate::session::lock;

fn asks() -> Bench {
    let outside = json!({"outworlder": true});
    Bench::new(json!({
        "agents": [
            agent("user", outside.clone()), agent("other", outside),
            agent("worker", json!(null)),
        ],
    }))
}

/// REQ-FLOW-028, REQ-DAEMON-031: whoever answers is told what the flow's model finds wrong, of the
/// one question asked.
#[tokio::test(flavor = "multi_thread")]
async fn an_answer_the_flow_refuses_leaves_the_question_open() {
    let bench = asks();
    lock(&bench.person.answers).extend([
        json!("blue"),
        json!({"size": "big"}),
        json!({"size": 3}),
        json!("spare"),
    ]);
    let spec = bench.launch.spec.clone();
    let person = &bench.person;
    let wire = Wire::default().answers("answer.check", |said| {
        if said["value"]["size"].is_number() {
            return Ok(json!({"errors": []}));
        }
        Ok(json!({"errors": [{"path": ["size"], "message": "not a number"}]}))
    });
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let user = &call["agents"]["user"]["outworlder"];
        let face = json!({"html": "<p>", "title": "t", "hash": "h"});
        let open = |who: &Value, face: Option<&Value>| {
            let mut said = json!({"outworlder": who});
            if let Some(face) = face {
                said["face"] = face.clone();
            }
            wire.call("outworlder.open", said)
        };
        let session = open(user, Some(&face)).await?["session"].clone();
        let ask = |id: &str, more: Value| {
            let mut said = json!({
                "outworlder": user, "session": session, "prompt": "which?", "context": [],
            });
            for (key, value) in more.as_object().unwrap() {
                said[key] = value.clone();
            }
            let (wire, id) = (wire.clone(), id.to_owned());
            async move { wire.calls(&id, "outworlder.run", said).await }
        };
        assert_eq!(ask("plain", json!({})).await?, json!({"text": "blue"}));
        let shaped = ask("shaped", json!({"output_schema": {"type": "object"}}));
        assert_eq!(shaped.await?, json!({"value": {"size": 3}}));
        let checked = wire.taken("answer.check");
        assert_eq!(checked.len(), 2);
        assert_eq!(
            checked[0],
            json!({"ask": "shaped", "value": {"size": "big"}})
        );

        let status = json!({"outworlder": user});
        assert_eq!(
            wire.call("outworlder.status", status.clone()).await?["away"],
            false
        );
        let shown = json!([{"type": "text", "kind": "text", "text": "look"}, {"type": "own"}]);
        let show = json!({"outworlder": user, "session": session, "context": shown});
        wire.call("outworlder.show", show.clone()).await?;
        ask("last", json!({})).await?;
        assert_eq!(ask("away", json!({})).await?, json!({"away": true}));
        assert_eq!(wire.call("outworlder.status", status).await?["away"], true);
        wire.call("outworlder.show", show).await?;

        // Every outworlder role of a run is the same person's, and so are their sessions; a
        // session of an agent is none of theirs.
        lock(&person.answers).push_back(json!("both"));
        let other = open(&call["agents"]["other"]["outworlder"], None).await?;
        let both = ask("both", json!({"session": other["session"]})).await?;
        assert_eq!(both, json!({"text": "both"}));
        let session_of_worker = wire.opens(&call["agents"]["worker"]["agent"]).await?;
        let why = ask("agent", json!({"session": session_of_worker}))
            .await
            .unwrap_err();
        assert_eq!(why.kind(), "SessionError");
        assert_eq!(
            why.message,
            "user: <session of worker> is not one of this outworlder's"
        );
        // It keeps nothing.
        let keep = json!({"call": call["call"], "session": session});
        let why = wire.call("session.keep", keep).await.unwrap_err();
        assert_eq!(why.kind(), "StateNotSerializable");
        let status = wire
            .call("session.status", json!({"session": session}))
            .await?;
        assert_eq!(status["usage"]["output_tokens"], 0);
        wire.call("session.close", json!({"session": session}))
            .await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let asked = lock(&person.asked);
    let sessions: Vec<_> = asked
        .iter()
        .map(|one| (one.0.as_str(), one.1.session.as_str()))
        .collect();
    let own = ("user", "user/1");
    assert_eq!(sessions, [own, own, own, ("user", "other/1")]);
    assert_eq!(asked[0].1.face, "h");
    assert_eq!(
        *lock(&person.refused),
        [[json!({"path": ["size"], "message": "not a number"})]]
    );
    assert_eq!(lock(&person.faces)[0].html, "<p>");
    // A block is told of by its kind, which the worker says as its type too.
    let told = [
        json!({"kind": "text", "text": "look"}),
        json!({"type": "own"}),
    ];
    assert_eq!(*lock(&person.shown), told);
}
