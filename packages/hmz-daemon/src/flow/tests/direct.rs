//! A model called directly, which has no machine to work on.

use std::sync::atomic::Ordering;

use serde_json::{Value, json};

use super::bench::{Bench, Wire, agent, env};
use super::calls::begins;
use crate::session::lock;

fn bench() -> Bench {
    let some = &["ShellEnvMixin"];
    let bench = Bench::new(json!({
        "agents": [agent("model", json!(null))], "envs": [env("one", some, json!({}))],
    }));
    bench.opened.is_direct.store(true, Ordering::Relaxed);
    bench
}

/// It takes its turns wherever the flow is, and is placed in none of it.
#[tokio::test(flavor = "multi_thread")]
async fn a_model_called_directly_works_in_no_environment() {
    let bench = bench();
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let model = &call["agents"]["model"]["agent"];
        let session = wire.opens(model).await?;
        // As in a block that works in it.
        let within = json!({"default_env": call["envs"]["one"]["env"]});
        wire.turns(&call, (model, &session), within).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    let placed = lock(&bench.openings)[0].placement.clone();
    let work = bench.launch.workspace.to_str().unwrap();
    assert_eq!(
        (placed.wire.workdir.as_str(), placed.wire.anchor),
        (work, None)
    );
    assert_eq!(placed.wire.env.as_deref(), Some(""));
}

/// Asked to work somewhere, or given what it has no shell for, its turn is refused, saying what to
/// write instead.
#[tokio::test(flavor = "multi_thread")]
async fn a_model_called_directly_is_given_nothing_it_has_no_machine_for() {
    let bench = bench();
    let spec = bench.launch.spec.clone();
    let ran = bench.runs(|wire: Wire| async move {
        let call = wire.begins(&spec).await?;
        let (model, one) = (
            &call["agents"]["model"]["agent"],
            &call["envs"]["one"]["env"],
        );
        let session = wire.opens(model).await?;
        let refused = async |call: &Value, (agent, session): (&Value, &Value), more: Value| {
            let why = wire.turns(call, (agent, session), more).await.unwrap_err();
            assert_eq!(why.kind(), "UnsupportedOperation");
            why.message
        };
        let direct = "litellm is a model called directly, with";
        assert_eq!(
            refused(&call, (model, &session), json!({"env": one})).await,
            format!(
                "model: {direct} no shell and no filesystem, so its turns work in no \
                 environment; run it with env=None"
            )
        );
        assert_eq!(
            refused(&call, (model, &session), json!({"harness_env": one})).await,
            format!("model: {direct} no harness to run anywhere; run it with harness_env=None")
        );
        let tools = |mode: &str| json!([{"name": "ship", "about": "Ships.", "mode": mode}]);
        let taking = |mode: &str| {
            let role = json!({"tools": tools(mode)});
            begins(
                &call,
                json!({"agents": [agent("a", role)]}),
                json!({"agents": {"a": model}}),
            )
        };
        let sub = wire.call("call.begin", taking("cli")).await?;
        let a = &sub["agents"]["a"]["agent"];
        let of = wire.opens(a).await?;
        assert_eq!(
            refused(&sub, (a, &of), json!({})).await,
            format!("a: {direct} no shell, so it takes none of the role's command lines")
        );
        let sub = wire.call("call.begin", taking("mcp")).await?;
        let a = &sub["agents"]["a"]["agent"];
        let of = wire.opens(a).await?;
        wire.turns(&sub, (a, &of), json!({})).await?;
        Ok(json!({"value": null}))
    });
    ran.await.unwrap();
    assert_eq!(bench.agent.requests().len(), 1);
}
