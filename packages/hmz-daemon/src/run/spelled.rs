//! What the Python daemon read out of the same words.

use serde_json::{Value, json};

use super::budget::{flow_params, parse_budget, read};
use super::doubles::{Book, Own};
use super::drivers::Machines;
use super::duration::{rounded, written};
use super::specs::{parse_agents, parse_envs};
use crate::seam::money::{Budget, Limit};

/// Holds `mine` to every row of one table: what was read, or why it was not.
fn met<T: serde::de::DeserializeOwned>(table: &str, mine: impl Fn(T) -> Result<Value, String>) {
    let all: Value = serde_json::from_str(include_str!("golden/spelled.json")).unwrap();
    let rows = all[table].as_array().unwrap();
    let mut wrong = Vec::new();
    for row in rows {
        let said = mine(serde_json::from_value(row[0].clone()).unwrap());
        let said = match said {
            Ok(one) => json!({ "ok": one }),
            Err(why) => json!({ "no": why }),
        };
        if said != row[1] {
            wrong.push(format!("{}\n  is {said}\n  not {}", row[0], row[1]));
        }
    }
    let all = rows.len();
    assert!(
        wrong.is_empty(),
        "{} of {all}:\n{}",
        wrong.len(),
        wrong.join("\n")
    );
}

fn saved() -> Machines {
    Machines::of(&json!({"machines": {
        "ssh": {
            "gpu-box": {
                "host": "gpu.example", "workdir": "/srv/work",
                "fallback": ["docker:local", "ssh:far", "ghost:x"],
            },
            "far": {"host": "far.example"},
        },
        "docker": {"gpubox": {"endpoint": "local", "workdir": "/opt/x"}},
    }}))
}

#[test]
fn agents_are_read_as_they_were() {
    let book = Book(
        vec![("fast", vec!["claude/haiku:low", "codex/m"])],
        Vec::new(),
    );
    met("agents", |values: Vec<String>| {
        let read = parse_agents(&values, &Own, &book)?;
        let said = read.iter().map(|one| {
            let spec = if one.nous.is_empty() {
                one.concrete()
            } else {
                one.nous.clone()
            };
            json!([
                one.role,
                spec,
                one.harness.id,
                one.provider,
                one.model,
                one.effort,
                one.nous
            ])
        });
        Ok(said.collect())
    });
}

/// A CLI added by hand is written down under its own name, and is of the harness of its protocol.
#[test]
fn an_added_cli_is_written_as_it_is_called() {
    let read = parse_agents(&["a=mine@work/m:high".to_owned()], &Own, &Book::default());
    let read = &read.unwrap()[0];
    assert_eq!(read.harness.id, "acp");
    let said = "mine@work/m:high".to_owned();
    assert_eq!((read.concrete(), read.root()), (said.clone(), said));
}

#[test]
fn environments_are_read_as_they_were() {
    met("envs", |values: Vec<String>| {
        let read = parse_envs(&values, &Own, &saved())?;
        let said = read
            .iter()
            .map(|one| json!([one.role, one.driver, one.provider, one.workdir]));
        Ok(said.collect())
    });
}

#[test]
fn budgets_and_params_are_read_as_they_were() {
    met("budgets", |values: Vec<String>| {
        Ok(parse_budget(&values)?.map_or(Value::Null, |one| one.to_json()))
    });
    met("params", |values: Vec<String>| {
        Ok(json!(flow_params(&values)?))
    });
    met("durations", |text: String| Ok(json!(written(&text)?)));
    met("given", |said: Value| {
        Ok(read(said.as_object().unwrap())?.to_json())
    });
}

proptest::proptest! {
    /// REQ-DAEMON-044: a budget written down is read back as what it was, to the microsecond and
    /// the cent, each limit graceful or not on its own.
    #[test]
    fn a_budget_is_read_back_as_it_was_written(
        micros in proptest::option::of(0..86_399_999_999_999_999_999_u128),
        cost in proptest::option::of(0.0..1e12_f64),
        output_tokens in proptest::option::of(0..u64::MAX),
        graces: [bool; 3],
    ) {
        // One that sets none is refused, which is another's to show.
        proptest::prop_assume!(micros.is_some() || cost.is_some() || output_tokens.is_some());
        let limit = |graceful| move |most| Limit { most, graceful };
        // As near to it as a float of seconds is.
        let seconds = |micros: u128| {
            (micros / 1_000_000) as f64 + (micros % 1_000_000) as f64 / 1e6
        };
        let budget = Budget {
            duration: micros.map(seconds).map(rounded).map(limit(graces[0])),
            cost: cost.map(limit(graces[1])),
            output_tokens: output_tokens.map(|most| Limit { most, graceful: graces[2] }),
        };
        let said = budget.to_json();
        let back = read(said.as_object().unwrap()).unwrap();
        proptest::prop_assert_eq!(back.budget, budget);
        proptest::prop_assert_eq!(back.to_json()["duration"].clone(), said["duration"].clone());
    }
}

/// hmz-run.1.scd: "An empty item is a usage error", and none is read past.
#[test]
fn an_empty_item_is_none() {
    for said in ["", " ", ",budget.cost=1"] {
        let why = parse_budget(&[said.to_owned()]).unwrap_err();
        assert!(
            why.starts_with("-p ") && why.ends_with(": an item is empty"),
            "{said:?}: {why}"
        );
    }
}
