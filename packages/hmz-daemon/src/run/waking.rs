//! The harness drivers an epic is to ask, started while its flow is still asked what it declares:
//! each takes about as long as the other.

use std::pin::pin;

use futures_util::future::join_all;
use serde_json::{Map, Value};

use super::admission::turn;
use super::grounds::Grounds;
use super::specs::{AgentSpec, parse_agents};
use crate::seam::reach::Nous;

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
    /// The agents a start names, as far as they can be read.
    fn named(&self, said: &Map<String, Value>, book: &dyn Nous) -> Vec<AgentSpec> {
        let given = said.get("agents").and_then(Value::as_object);
        let given = given.into_iter().flatten().flat_map(|(role, one)| {
            let all = match one {
                Value::Array(all) => all.iter().collect(),
                one => vec![one],
            };
            let all = all.into_iter().filter_map(Value::as_str);
            all.map(move |one| format!("{role}={one}"))
        });
        let named = given.filter_map(|one| parse_agents(&[one], &*self.drivers, book).ok());
        named.flatten().collect()
    }

    /// Whether what a driver depends on is still to be installed, of any harness that a turn of
    /// the agents a start names may come to.
    pub fn is_unprepared(&self, said: &Map<String, Value>) -> bool {
        let Ok(book) = self.books.read() else {
            return false;
        };
        self.named(said, &*book).iter().any(|one| {
            let routes = book.candidates(&one.root()).unwrap_or_default();
            let mut others = routes.iter().map(|route| &route.harness);
            self.drivers.is_unprepared(&one.harness.cli)
                || others.any(|harness| self.drivers.is_unprepared(harness))
        })
    }

    /// Has the drivers of the agents a start names ready to be asked of them, and with `everywhere`
    /// has those of all the harnesses a turn of them may come to say what they are. What is wrong
    /// with any is told as it is asked again. Given up, this ends those that have not said hello.
    pub async fn wakes(&self, said: &Map<String, Value>, everywhere: bool) {
        let Ok(book) = self.books.read() else { return };
        let named = self.named(said, &*book);
        let own = named.iter().map(|one| async {
            self.drivers.driven(one.harness.clone()).await;
            self.checks.readies(&one.role, turn(one)).await;
        });
        if everywhere {
            let roots: Vec<String> = named.iter().map(AgentSpec::root).collect();
            tokio::join!(join_all(own), book.routes(&roots));
        } else {
            join_all(own).await;
        }
    }
}
