//! The harness drivers an epic is to ask, started while its flow is still asked what it declares:
//! each takes about as long as the other.

use std::pin::pin;

use futures_util::future::join_all;
use serde_json::{Map, Value};

use super::grounds::Grounds;
use super::specs::{AgentSpec, parse_agents};

/// Waits for the first of two alone, the second going on meanwhile.
pub async fn beside<T>(first: impl Future<Output = T>, second: impl Future<Output = ()>) -> T {
    let (mut first, mut second) = (pin!(first), pin!(second));
    let mut is_over = false;
    loop {
        tokio::select! {
            biased;
            first = &mut first => return first,
            () = &mut second, if !is_over => is_over = true,
        }
    }
}

impl Grounds {
    /// Has the drivers of the agents a start names say what they are, and with `everywhere` those
    /// of all the harnesses a turn of them may come to. What is wrong with any is told as it is
    /// asked again. Given up, this ends those that have not said hello.
    pub async fn wakes(&self, said: &Map<String, Value>, everywhere: bool) {
        let Ok(book) = self.books.read() else { return };
        let given = said.get("agents").and_then(Value::as_object);
        let given = given.into_iter().flatten().flat_map(|one| match one.1 {
            Value::Array(all) => all.iter().collect(),
            one => vec![one],
        });
        let named = given.filter_map(Value::as_str).filter_map(|one| {
            let given = [format!("agent={one}")];
            parse_agents(&given, &*self.drivers, &*book).ok()
        });
        let named: Vec<AgentSpec> = named.flatten().collect();
        let own = named
            .iter()
            .map(|one| self.drivers.driven(one.harness.clone()));
        if everywhere {
            let roots: Vec<String> = named.iter().map(AgentSpec::root).collect();
            tokio::join!(join_all(own), book.routes(&roots));
        } else {
            join_all(own).await;
        }
    }
}
