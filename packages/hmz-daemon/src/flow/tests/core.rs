//! An epic from its start to its end: its worker, its calls, a turn and a command.

use serde_json::json;

use super::bench::{Bench, Wire, agent, env};
use crate::seam::fake::{FakeAgent, Takes};
use crate::seam::money::Usage;
use crate::seam::record::Ending;
use crate::seam::run::Outcome;

/// REQ-FLOW-013, REQ-FLOW-015, REQ-FLOW-016, REQ-FLOW-021, REQ-DAEMON-014.
#[tokio::test(flavor = "multi_thread")]
async fn a_flow_runs_from_its_start_to_its_end() {
    let spent = Usage {
        cost: 0.25,
        output_tokens: 9,
        ..Usage::default()
    };
    let bench = Bench::with(
        json!({
            "agents": [agent("worker", json!(null))],
            "envs": [env("here", &["ShellEnvMixin"], json!({"local": true}))],
        }),
        FakeAgent::new("Fake1", [Takes::Answers("done it".into(), spent)]),
    );
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let run = wire.run();
        assert_eq!(run["task"], "do it");
        assert_eq!(run["attempt"], "attempt-1");
        assert_eq!(run["entry"], "FLOW");
        let call = wire.begins(&spec).await?;
        assert_eq!(call["resumed"], false);
        assert_eq!(call["agents"]["worker"]["harness"], "fake");
        let agent = &call["agents"]["worker"]["agent"];
        let session = wire.call("session.open", json!({"agent": agent})).await?;
        let turn = json!({
            "agent": agent, "session": session["session"], "prompt": "go on",
            "default_env": call["default_env"]["env"],
        });
        let answered = wire.call("agent.run", turn).await?;
        assert_eq!(answered, json!({"text": "done it"}));
        let env = &call["envs"]["here"]["env"];
        let exec = json!({"env": env, "argv": ["/bin/sh", "-c", "pwd; exit 3"]});
        let ran = wire.call("env.exec", exec).await?;
        assert_eq!(ran["returncode"], 3);
        assert!(
            ran["stdout"]
                .as_str()
                .unwrap()
                .trim_end()
                .ends_with("/work")
        );
        wire.ends(&call, true).await?;
        Ok(json!({"value": {"whole": true}}))
    });
    assert_eq!(ran.await.unwrap(), Outcome::Done(json!({"whole": true})));
    assert_eq!(bench.agent.asked(), [("Fake1-1".into(), "go on".into())]);
    assert_eq!(bench.agent.sessions().1, ["Fake1-1"]);
    let record = bench.record();
    assert_eq!(record.ended(), Some(Ending::Done));
    let last = record.lines().pop().unwrap();
    assert_eq!(last.0, "usage");
    assert_eq!(last.1["cost"], 0.25);
    assert_eq!(last.1["output_tokens"], 9);
    let printed = ("printed".to_owned(), "worker up".to_owned());
    assert!(bench.told.all().contains(&printed));
    assert!(
        std::fs::read_dir(bench.home.path().join("m"))
            .unwrap()
            .next()
            .is_none()
    );
}

/// REQ-FLOW-027: a flow is run with the params it was given, and recorded with them as its model
/// writes them, which may leave a secret out.
#[tokio::test(flavor = "multi_thread")]
async fn a_flow_is_run_with_its_params_and_recorded_with_what_may_be_said_of_them() {
    let mut bench = Bench::new(json!({}));
    let given = json!({"key": "abc"});
    bench.launch.params = given.as_object().unwrap().clone();
    let masked = json!({"key": "**********"});
    let said = masked.clone();
    let wire = Wire::default().answers("flow.params", move |asked| {
        assert_eq!(asked["params"], json!({"key": "abc"}));
        Ok(json!({"params": said}))
    });
    let ran = bench.runs_with(wire, |wire: Wire| async move {
        assert_eq!(wire.run()["params"], given);
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let begins = crate::session::lock(&bench.kept.begins);
    assert_eq!(json!(begins[0].params), masked);
}

/// REQ-DAEMON-019: what a start tells of its agents is the name of each that fills a role, numbered
/// where the role takes many.
#[tokio::test(flavor = "multi_thread")]
async fn a_run_names_the_agents_of_its_roles() {
    let mut bench = Bench::new(json!({"agents": [
        agent("coder", json!(null)), agent("reviewer", json!({"multiple": true})),
    ]}));
    for (role, places) in &mut bench.launch.agents {
        if role == "reviewer" {
            places.push("fake/model".to_owned());
        }
    }
    let running = bench.loads().await.unwrap();
    assert_eq!(
        running.about()["names"],
        json!({"coder": "Fake1", "reviewer[0]": "Fake1", "reviewer[1]": "Fake1"})
    );
}
