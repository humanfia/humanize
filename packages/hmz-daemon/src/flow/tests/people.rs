//! Outworlders: asked, shown, and away.

use serde_json::{Value, json};

use super::bench::{Bench, Wire, agent};
use crate::session::lock;

fn asks() -> Bench {
    let outside = json!({"outworlder": true});
    Bench::new(json!({
        "agents": [agent("user", outside.clone()), agent("other", outside)],
    }))
}

/// REQ-FLOW-028.
#[tokio::test(flavor = "multi_thread")]
async fn an_answer_the_flow_refuses_is_asked_for_again() {
    let bench = asks();
    lock(&bench.person.answers).extend([
        json!("blue"),
        json!({"size": "big"}),
        json!({"size": 3}),
        json!("spare"),
    ]);
    let spec = bench.launch.spec.clone();
    let person = bench.person.clone();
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
        let shown = json!([{"type": "text", "text": "look"}]);
        let show = json!({"outworlder": user, "session": session, "context": shown});
        wire.call("outworlder.show", show.clone()).await?;
        ask("last", json!({})).await?;
        assert_eq!(ask("away", json!({})).await?, json!({"away": true}));
        assert_eq!(wire.call("outworlder.status", status).await?["away"], true);
        wire.call("outworlder.show", show).await?;

        // A session of one outworlder is no other's, and keeps nothing.
        let other = open(&call["agents"]["other"]["outworlder"], None).await?;
        let why = ask("other", json!({"session": other["session"]}))
            .await
            .unwrap_err();
        assert_eq!(why.kind(), "SessionError");
        assert_eq!(
            why.message,
            "user: <session of other> is not one of this outworlder's"
        );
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
    assert_eq!(sessions, [("user", "user/1"); 4]);
    assert_eq!(asked[0].1.face, "h");
    assert!(asked[1].1.errors.is_empty());
    assert_eq!(
        asked[2].1.errors,
        [json!({"path": ["size"], "message": "not a number"})]
    );
    assert_eq!(lock(&person.faces)[0].html, "<p>");
    assert_eq!(lock(&person.shown).len(), 1);
}
