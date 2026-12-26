//! `nous.*`: the models agents run, and where a turn goes when one cannot take it.

use std::collections::BTreeSet;

use serde_json::{Value, json};

use super::Ask;
use crate::accounts::Accounts;
use crate::accounts::known::Known;
use crate::nous::answers::{FAULTS, POLICIES, STRATEGIES, is_policy};
use crate::nous::book::Book;
use crate::nous::graph::{ANY, DEFAULT, Graph, Nous};
use crate::nous::names::{lacks, reads, spec};
use crate::nous::reading::Reader;
use crate::nous::scan::Scans;
use crate::rpc::{RpcError, RpcResult};
use crate::store::settings::update_settings;

methods! {
    "nous.list" => list,
    "nous.scan" => scan,
    "nous.set" => set,
    "nous.check" => check,
    "nous.rename" => rename,
    "nous.clear" => clear,
}

async fn list(ask: Ask) -> RpcResult {
    let known = ask.app.part::<Accounts>().known();
    let book = ask.app.part::<Reader>().book(&known);
    listed(&ask, &known, &book).await
}

async fn listed(ask: &Ask, known: &Known, book: &Book) -> RpcResult {
    let about = |all: &[(&str, &str)]| -> Vec<Value> {
        let all = all.iter();
        all.map(|(name, about)| json!({"name": name, "about": about}))
            .collect()
    };
    let faults: Vec<&str> = FAULTS.into_iter().chain([ANY]).collect();
    Ok(json!({
        "nous": book.iter().map(Nous::shown).collect::<Vec<_>>(),
        "policies": about(&POLICIES),
        "default": DEFAULT,
        "strategies": about(&STRATEGIES),
        "faults": faults,
        "concrete": concrete(&ask.app.part::<Accounts>(), known).await,
        "scanning": ask.app.part::<Scans>().going(),
    }))
}

/// Every concrete nous there is: each model of each harness here, and of each account.
async fn concrete(accounts: &Accounts, known: &Known) -> BTreeSet<String> {
    let mut found = BTreeSet::new();
    let saved = accounts.store.all(known);
    for one in accounts.drivers.told(known).await {
        let mut whose: Vec<&str> = Vec::new();
        if accounts.drivers.installed(&one).await {
            whose.push("");
        }
        let held = saved.iter().filter(|saved| saved.cli == one.id());
        whose.extend(held.map(|saved| &*saved.name));
        for account in whose {
            let models = accounts.offered(&one, account).models;
            let models = models
                .iter()
                .map(|model| spec(one.id(), &model.name, account, ""));
            found.extend(models);
        }
    }
    found
}

async fn scan(ask: Ask) -> RpcResult {
    let failed = ask.app.part::<Scans>().scan(false).await?;
    let mut listed = list(ask).await?;
    listed["failed"] = json!(failed);
    Ok(listed)
}

/// The nous a call spells.
fn said(ask: &Ask, known: &Known) -> Result<Nous, RpcError> {
    let refused = |why: String| Err(RpcError::bad_request(why));
    let name = ask.text("name");
    if let Some(why) = lacks(known, name) {
        return refused(why);
    }
    if reads(known, name).is_none() {
        return refused(format!(
            "{name} is not a nous: say it as HARNESS[@ACCOUNT]/MODEL[:EFFORT] or a name."
        ));
    }
    let tries = ask.params.get("tries").map_or(Some(0), Value::as_i64);
    let Some(tries) = tries.filter(|tries| *tries >= 0) else {
        return refused("Say tries as how many more goes, 0 or more.".to_owned());
    };
    let policy = Some(ask.text("policy")).filter(|one| !one.is_empty());
    let policy = policy.unwrap_or(DEFAULT);
    if !is_policy(policy) {
        return refused(format!("{policy} is no way of waiting."));
    }
    let timeout = ask.params.get("timeout").map_or(Some(0.0), Value::as_f64);
    let Some(timeout) = timeout.filter(|one| *one >= 0.0) else {
        return refused("Say timeout in seconds, or 0 for no limit.".to_owned());
    };
    let graph = |of: &str| {
        let said = ask.params.get(of).unwrap_or(&Value::Null);
        Graph::read(said).map_err(RpcError::bad_request)
    };
    Ok(Nous {
        name: name.to_owned(),
        tries,
        policy: policy.to_owned(),
        timeout,
        graph: graph("graph")?,
        then: graph("then")?,
    })
}

/// Writes the book as `change` makes it, and answers with it.
async fn changes(
    ask: &Ask,
    change: impl FnOnce(&Book, &Known) -> Result<Book, RpcError> + Send + 'static,
) -> RpcResult {
    let known = ask.app.part::<Accounts>().known();
    let at = ask.app.places.settings_toml();
    let written = update_settings(&at, move |settings| {
        let book = change(&Book::read(settings, &known), &known)?;
        book.write(settings);
        Ok((book, known))
    });
    let (book, known) = written.await?;
    listed(ask, &known, &book).await
}

async fn set(ask: Ask) -> RpcResult {
    changes(&ask.clone(), move |book, known| {
        let one = said(&ask, known)?;
        book.with(one, known).map_err(RpcError::bad_request)
    })
    .await
}

async fn check(ask: Ask) -> RpcResult {
    let known = ask.app.part::<Accounts>().known();
    let one = said(&ask, &known)?;
    let book = ask.app.part::<Reader>().book(&known);
    let book = book.with(one, &known).map_err(RpcError::bad_request)?;
    listed(&ask, &known, &book).await
}

async fn rename(ask: Ask) -> RpcResult {
    changes(&ask.clone(), move |book, known| {
        let renamed = book.renamed(ask.text("name"), ask.text("to"), known);
        renamed.map_err(RpcError::bad_request)
    })
    .await
}

async fn clear(ask: Ask) -> RpcResult {
    changes(&ask.clone(), move |book, known| {
        let name = ask.text("name");
        let cleared = book.cleared(name, known).map_err(RpcError::bad_request)?;
        cleared
            .ok_or_else(|| RpcError::not_found(format!("Nothing is written down against {name}.")))
    })
    .await
}
