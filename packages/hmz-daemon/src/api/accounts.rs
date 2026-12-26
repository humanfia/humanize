//! `accounts.*`: who agents run as.
//!
//! An answer names the variables of an account and never what they hold, but for the one of
//! `accounts.login`, whose command is run with them.

use futures_util::future::join_all;
use serde_json::{Map, Value, json};

use super::Ask;
use crate::accounts::drivers::Told;
use crate::accounts::login::{adds, answer, as_made, keeps, kept, made, missing, signing};
use crate::accounts::profile::{ENV, asks, signs_in, ways};
use crate::accounts::store::{Saved, Variables};
use crate::accounts::{Accounts, serves, way_of};
use crate::catalogue::models::{self, Catalogue};
use crate::rpc::{RpcError, RpcResult};

methods! {
    "accounts.list" => list,
    "accounts.create" => create,
    "accounts.login" => login,
    "accounts.correct" => correct,
    "accounts.remove" => remove,
    "accounts.models" => models,
    "accounts.copy" => copy,
    "accounts.preview" => preview,
}

async fn list(ask: Ask) -> RpcResult {
    listed(&ask.app.part::<Accounts>()).await
}

async fn listed(accounts: &Accounts) -> RpcResult {
    let known = accounts.known();
    let told = accounts.drivers.told(&known).await;
    let mut held = accounts.store.all(&known);
    let own = known
        .iter()
        .filter(|one| held.iter().any(|held| held.cli == one.id));
    let own: Vec<_> = own
        .filter_map(|one| accounts.store.find(&one.id, ""))
        .collect();
    held.extend(own);
    held.sort_by(|one, other| {
        let place = |one: &Saved| (one.cli.clone(), one.name.is_empty(), one.name.clone());
        place(one).cmp(&place(other))
    });
    let shown = held.iter().map(|one| {
        let whose = told.iter().find(|told| told.id() == one.cli);
        account(accounts, one, whose, &told)
    });
    // All at once, so that a driver that does not answer is waited for only once.
    let shown = join_all(shown).await;
    let backends: Vec<Value> = told.iter().filter_map(backend).collect();
    Ok(json!({"accounts": shown, "backends": backends}))
}

async fn account(accounts: &Accounts, one: &Saved, whose: Option<&Told>, all: &[Told]) -> Value {
    let mut sets: Vec<&str> = one.env.iter().map(|one| one.0).collect();
    sets.sort_unstable();
    let offered = match whose {
        Some(whose) => accounts.offered(whose, &one.name),
        None => Catalogue {
            models: Vec::new(),
            ..models::kept(accounts.store.places(), &one.cli, &one.name)
        },
    };
    let models = offered.models.into_iter().map(|one| one.name);
    let usable = match (whose, accounts.store.handed(one)) {
        (_, None) => true,
        (Some(whose), Some(handed)) => accounts.drivers.usable(whose, handed).await,
        (None, Some(_)) => false,
    };
    json!({
        "cli": one.cli,
        "name": one.name,
        "way": one.way,
        "sets": sets,
        "made": one.made,
        "models": models.collect::<Vec<_>>(),
        "asked": offered.asked,
        "serves": serves(&one.env, &one.cli, all),
        "usable": usable,
    })
}

/// How a harness is signed into, or None for one whose driver does not say.
fn backend(one: &Told) -> Option<Value> {
    let info = one.info.as_ref()?;
    let accounting = info.accounts.as_ref();
    let ways = ways(&info.profile, accounting);
    let ways = ways.iter().map(|way| {
        let asked = asks(way).iter().map(|one| {
            json!({
                "env": one.env,
                "about": one.about,
                "secret": one.secret == Some(true),
                "fixed": one.fixed.as_deref().unwrap_or_default(),
            })
        });
        json!({
            "name": way.name,
            "about": way.about,
            "terminal": signs_in(way),
            "asks": asked.collect::<Vec<_>>(),
        })
    });
    Some(json!({
        "cli": one.id(),
        "ways": ways.collect::<Vec<_>>(),
        "accounting": {
            "local": accounting.map_or("", |one| &one.local),
            "unaccounted": accounting.map_or("", |one| &one.unaccounted),
        },
    }))
}

/// The answers a call gives, one left empty being none.
fn answers(ask: &Ask) -> Result<Variables, RpcError> {
    let said = ask.params.get("answers").and_then(Value::as_object);
    let mut held = Variables::default();
    for (name, value) in said.into_iter().flat_map(Map::iter) {
        let value = value.as_str();
        let value = value.ok_or_else(|| RpcError::bad_request("Say each answer as text."))?;
        if !value.is_empty() {
            held.set(name, value);
        }
    }
    Ok(held)
}

fn no_way(cli: &str, way: &str) -> RpcError {
    RpcError::bad_request(format!("{cli} has no way in called {way}."))
}

fn needs(way: &str, missing: &[String]) -> RpcError {
    RpcError::bad_request(format!("{way} still needs {}.", missing.join(", ")))
}

async fn create(ask: Ask) -> RpcResult {
    let (cli, name, named) = (ask.text("cli"), ask.text("name"), ask.text("way"));
    let accounts = ask.app.part::<Accounts>();
    let harness = accounts.harness(cli).await?;
    let harness = harness.ok_or_else(|| no_way(cli, named))?;
    let way = way_of(&harness, named).ok_or_else(|| no_way(cli, named))?;
    if signs_in(&way) {
        return Err(RpcError::bad_request(format!(
            "{named} runs {cli}'s own sign-in, which needs a terminal: make it from /settings \
             in hmz."
        )));
    }
    let said = answers(&ask)?;
    let missing = missing(&way, &said);
    if !missing.is_empty() {
        return Err(needs(named, &missing));
    }
    {
        let _writing = accounts.writing.lock().await;
        if accounts.store.find(harness.id(), name).is_some() {
            let why = format!("{cli} has an account called {name} already.");
            return Err(RpcError::conflict(why));
        }
        writes(&accounts, &harness, made(harness.id(), name, &way, &said))?;
    }
    listed(&accounts).await
}

fn writes(accounts: &Accounts, harness: &Told, one: Saved) -> Result<Saved, RpcError> {
    let profile = harness
        .profile()
        .expect("a harness that was found said what it is");
    accounts
        .store
        .write(one, profile)
        .map_err(RpcError::bad_request)
}

async fn login(ask: Ask) -> RpcResult {
    let (cli, name, named) = (ask.text("cli"), ask.text("name"), ask.text("way"));
    let accounts = ask.app.part::<Accounts>();
    let harness = accounts.harness(cli).await?;
    let harness = harness.ok_or_else(|| no_way(cli, named))?;
    let way = way_of(&harness, named).ok_or_else(|| no_way(cli, named))?;
    if !signs_in(&way) {
        let why = format!("{named} runs no command of its own: make it with accounts.create.");
        return Err(RpcError::bad_request(why));
    }
    if name.is_empty() {
        let why = format!("Name the account of {cli} to sign in.");
        return Err(RpcError::bad_request(why));
    }
    let said = answers(&ask)?;
    let _writing = accounts.writing.lock().await;
    let held = accounts.store.find(harness.id(), name);
    if let Some(held) = held.as_ref().filter(|held| held.way != way.name) {
        let why = format!(
            "{cli} has an account called {name} already, made by {}.",
            held.way
        );
        return Err(RpcError::conflict(why));
    }
    let was = held.iter().flat_map(|held| held.env.iter());
    let given: Variables = was.chain(said.iter()).collect();
    let missing = missing(&way, &given);
    if !missing.is_empty() {
        return Err(needs(named, &missing));
    }
    // Written again for an answer it keeps that changed, and for no other: one that only its
    // command reads is handed over and never written here.
    let same = |held: &Saved| {
        said.iter()
            .all(|(name, value)| !keeps(&way, name) || held.env.get(name) == Some(value))
    };
    let as_it_was = held.filter(same);
    let written = as_it_was.is_some();
    let one = as_it_was.unwrap_or_else(|| made(harness.id(), name, &way, &given));
    let profile = harness.profile().expect("it offers a way in");
    // First, so that one that cannot be begun makes no account.
    let signs = signing(&accounts.store, &one, profile, &way, &given);
    let (argv, env) = signs.map_err(RpcError::bad_request)?;
    if written {
        let ready = accounts.store.ready(&one, profile);
        ready.map_err(RpcError::bad_request)?;
    } else {
        writes(&accounts, &harness, one)?;
    }
    let cwd = accounts.store.at(harness.id(), name);
    Ok(answer(&argv, &env, &cwd.map_err(RpcError::bad_request)?))
}

async fn correct(ask: Ask) -> RpcResult {
    let (cli, name) = (ask.text("cli"), ask.text("name"));
    let accounts = ask.app.part::<Accounts>();
    let found = found(&accounts, cli, name)?.filter(|_| !name.is_empty());
    let gone = || {
        let called = called(name);
        RpcError::not_found(format!("{cli} has no account called {called} to correct."))
    };
    let one = found.ok_or_else(gone)?;
    let harness = accounts.harness(cli).await?;
    let harness = harness.ok_or_else(|| no_way(cli, &one.way))?;
    let way = way_of(&harness, &one.way);
    if way.as_ref().is_some_and(signs_in) {
        return Err(RpcError::bad_request(format!(
            "{name} runs {cli}'s own sign-in, which needs a terminal: sign in again from \
             /settings in hmz."
        )));
    }
    let asked = ask.params.get("answers").and_then(Value::as_object);
    if let Some(way) = way.as_ref().filter(|way| way.name != ENV) {
        let known = |name: &str| asks(way).iter().any(|one| one.env == name);
        let names = asked.into_iter().flat_map(Map::keys);
        let mut unknown: Vec<_> = names.filter(|name| !known(name)).cloned().collect();
        unknown.sort_unstable();
        if !unknown.is_empty() {
            let why = format!("{} asks nothing called {}.", one.way, unknown.join(", "));
            return Err(RpcError::bad_request(why));
        }
    }
    let said = answers(&ask)?;
    {
        let _writing = accounts.writing.lock().await;
        // As it is now, another having corrected it or taken it away meanwhile.
        let one = accounts.store.find(harness.id(), name).ok_or_else(gone)?;
        let given: Variables = one.env.iter().chain(said.iter()).collect();
        let keeps = |name: &str| way.as_ref().is_none_or(|way| keeps(way, name));
        let said = said.iter().filter(|(name, _)| keeps(name));
        let env = one.env.iter().chain(said).collect();
        // A way no longer offered says nothing of what it added.
        let args = way.as_ref().map_or(one.args, |way| adds(way, &given));
        writes(&accounts, &harness, Saved { env, args, ..one })?;
    }
    listed(&accounts).await
}

/// What an account of no name is called.
fn called(name: &str) -> &str {
    if name.is_empty() {
        "of this machine"
    } else {
        name
    }
}

/// The account a call names, by any name of its harness, or why there is no such harness now.
fn found(accounts: &Accounts, cli: &str, name: &str) -> Result<Option<Saved>, RpcError> {
    let known = accounts.known();
    known.there(cli).map_err(RpcError::bad_request)?;
    let harness = known.named(cli);
    Ok(harness.and_then(|one| accounts.store.find(&one.id, name)))
}

async fn remove(ask: Ask) -> RpcResult {
    let (cli, name) = (ask.text("cli"), ask.text("name"));
    let accounts = ask.app.part::<Accounts>();
    let known = accounts.known();
    known.there(cli).map_err(RpcError::bad_request)?;
    let harness = known.named(cli);
    let harness = harness.ok_or_else(|| RpcError::bad_request(format!("{cli}: unknown agent")))?;
    {
        let _writing = accounts.writing.lock().await;
        let gone = accounts.store.remove(&harness.id, name);
        if !gone.map_err(RpcError::bad_request)? {
            return Err(nobody(cli, name));
        }
        // One that cannot be taken away is of an account there is none of.
        let _ = models::forget(accounts.store.places(), &harness.id, name);
    }
    listed(&accounts).await
}

fn nobody(cli: &str, name: &str) -> RpcError {
    RpcError::not_found(format!("{cli} has no account called {name}."))
}

async fn models(ask: Ask) -> RpcResult {
    let (cli, name) = (ask.text("cli"), ask.text("name"));
    let accounts = ask.app.part::<Accounts>();
    let one = found(&accounts, cli, name)?.ok_or_else(|| nobody(cli, called(name)))?;
    let silent =
        |why: String| RpcError::new(502, format!("{cli} would not say what it runs: {why}"));
    let harness = accounts.harness(cli).await;
    let harness = harness.map_err(|why| silent(why.message))?;
    let harness = harness.ok_or_else(|| nobody(cli, called(name)))?;
    accounts.ask(&harness, &one).await.map_err(silent)?;
    listed(&accounts).await
}

async fn copy(ask: Ask) -> RpcResult {
    let (cli, name, into) = (ask.text("cli"), ask.text("name"), ask.text("into"));
    let accounts = ask.app.part::<Accounts>();
    let one = found(&accounts, cli, name)?.ok_or_else(|| nobody(cli, name))?;
    let harness = accounts.harness(into).await?;
    let profile = harness.as_ref().and_then(Told::profile);
    let env = profile.and_then(|profile| crate::accounts::profile::serves(&one.env, profile));
    let (Some(harness), Some(env)) = (&harness, env) else {
        let why = format!("{}/{} cannot be used with {into}", one.cli, one.name);
        return Err(RpcError::bad_request(why));
    };
    {
        let _writing = accounts.writing.lock().await;
        let info = harness.info.as_ref().expect("it said what it reads");
        let ways = ways(&info.profile, info.accounts.as_ref());
        let way = as_made(&ways, &env);
        let copied = Saved {
            cli: harness.id().to_owned(),
            name: one.name,
            way: way.map_or(ENV, |way| &way.name).to_owned(),
            args: way.map_or_else(Vec::new, |way| adds(way, &env)),
            env,
            made: String::new(),
        };
        writes(&accounts, harness, copied)?;
    }
    listed(&accounts).await
}

async fn preview(ask: Ask) -> RpcResult {
    let (cli, named) = (ask.text("cli"), ask.text("way"));
    let accounts = ask.app.part::<Accounts>();
    let names = ask.params.get("names").and_then(Value::as_array);
    let names: Option<Vec<&str>> = names.into_iter().flatten().map(Value::as_str).collect();
    let names = names.ok_or_else(|| RpcError::bad_request("Say each name as text."))?;
    let harness = accounts.harness(cli).await?;
    let harness = harness.ok_or_else(|| no_way(cli, named))?;
    let way = way_of(&harness, named).ok_or_else(|| no_way(cli, named))?;
    let asked = asks(&way).iter().map(|one| one.env.as_str());
    let answered: Variables = asked.chain(names).map(|name| (name, "_")).collect();
    let told = accounts.told().await;
    let serves = serves(&kept(&way, &answered), harness.id(), &told);
    Ok(json!({"serves": serves}))
}
