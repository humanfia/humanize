//! Making an account out of the answers to a way in, and the command its CLI's own sign-in is.

use std::sync::LazyLock;

use crate::wire::harness::{Profile, Way};
use crate::wire::pyjson::quoted;
use regex::Regex;
use serde_json::{Value, json};

use super::profile::{ENV, asks, linked};
use super::store::{Saved, Store, Variables, filled};
use crate::coganchor::program::find;
use crate::store::settings::read;

/// What a way still has to be told.
pub fn missing(way: &Way, given: &Variables) -> Vec<String> {
    let unanswered = asks(way).iter().filter(|one| {
        let answered = given.get(&one.env).is_some_and(|said| !said.is_empty());
        !answered && one.fixed.as_deref().unwrap_or_default().is_empty()
    });
    unanswered.map(|one| one.env.clone()).collect()
}

/// The answers, over those a way has where nobody was asked.
fn answered(way: &Way, answers: &Variables) -> Variables {
    let fixed = asks(way)
        .iter()
        .filter_map(|one| Some((one.env.as_str(), one.fixed.as_deref()?)));
    let fixed = fixed.filter(|one| !one.1.is_empty());
    fixed.chain(answers.iter()).collect()
}

/// Whether what a way is answered with under a name is the account's, and not only for the command
/// of the way.
pub fn keeps(way: &Way, name: &str) -> bool {
    let asked = asks(way).iter().find(|one| one.env == name);
    way.name == ENV || asked.is_some_and(|one| one.keep != Some(false))
}

/// The variables an account sets, of what its way was answered with: not an answer that is only
/// for the command of the way, which the CLI keeps in a store of its own.
pub fn kept(way: &Way, said: &Variables) -> Variables {
    let said = said
        .iter()
        .filter(|(name, value)| !value.is_empty() && keeps(way, name));
    let sets = way.sets.iter().flatten();
    let sets = sets.map(|(name, value)| (name.as_str(), value.as_str()));
    said.chain(sets).collect()
}

/// What a way adds to the command line of a turn, filled in.
pub fn adds(way: &Way, said: &Variables) -> Vec<String> {
    let args = way.args.iter().flatten();
    args.map(|one| filled(one, said)).collect()
}

/// An account, as a way in answered makes it.
pub fn made(cli: &str, name: &str, way: &Way, answers: &Variables) -> Saved {
    let said = answered(way, answers);
    Saved {
        cli: cli.to_owned(),
        name: name.to_owned(),
        way: way.name.clone(),
        env: kept(way, &said),
        args: adds(way, &said),
        made: String::new(),
    }
}

fn shown(at: &std::path::Path) -> Result<String, String> {
    let shown = at.to_str().map(str::to_owned);
    shown.ok_or_else(|| format!("{} is not a path that can be shown", at.display()))
}

/// The command that signs an account in, and the variables to run it with.
///
/// Every path the CLI would keep its credentials at is answered by one in the account's own
/// directory, by this machine's `coganchor`. A key the command reads from its standard input is fed to it by a shell, out of a
/// variable: a command line is in every user's `ps`. Nothing is written: the directories are made
/// by [`Store::ready`]. Refused where what an account has there is, or is in, a link: the sign-in
/// would be written where that leads, which may be another account.
pub fn signing(
    store: &Store,
    one: &Saved,
    profile: &Profile,
    way: &Way,
    answers: &Variables,
) -> Result<(Vec<String>, Variables), String> {
    static VARIABLE: LazyLock<Regex> =
        LazyLock::new(|| Regex::new(r"\A[A-Za-z_][A-Za-z0-9_]*\z").expect("a pattern"));
    let said = answered(way, answers);
    let argv = way.argv.iter().flatten();
    let argv: Vec<String> = argv.map(|one| filled(one, &said)).collect();
    let swaps = store.swaps(one, profile)?;
    if !swaps.is_empty() {
        let accounts = store.places().data.join("providers");
        if let Some(at) = linked(profile, &store.at(&one.cli, &one.name)?, Some(&accounts)) {
            return Err(format!(
                "{} is or is in a link, and the sign-in would be written where that leads: remove \
                 it and sign in again",
                at.display()
            ));
        }
    }
    let argv = if swaps.is_empty() {
        argv
    } else {
        let settings = read(&store.places().settings_toml());
        let mut runs = vec![shown(&find(&settings)?)?];
        runs.extend(["internal", "plain"].map(str::to_owned));
        for (named, instead) in &swaps {
            let (named, instead) = (shown(named)?, shown(instead)?);
            if named.contains("=/") {
                // It would be told from what answers it there.
                return Err(format!(
                    "{} cannot be answered by another path",
                    quoted(&named)
                ));
            }
            runs.extend(["--map".to_owned(), format!("{named}={instead}")]);
        }
        runs.push("--".to_owned());
        [runs, argv].concat()
    };
    let mut env = one.env.clone();
    let Some(fed) = way.stdin.as_deref().filter(|name| !name.is_empty()) else {
        return Ok((argv, env));
    };
    if !VARIABLE.is_match(fed) {
        let why = format!("{} is not a variable a shell can name", quoted(fed));
        return Err(why);
    }
    env.set(fed, said.get(fed).unwrap_or_default());
    let script = format!("printf \"%s\\n\" \"${fed}\" | {{ unset {fed}; exec \"$@\"; }}");
    let shell = ["/bin/sh", "-c", &script, "sh"].map(str::to_owned);
    Ok(([shell.into(), argv].concat(), env))
}

/// The way in a copied account says it was made by: the CLI's own that asks for exactly what it
/// holds, or variables of one's own.
pub fn as_made<'a>(ways: &'a [Way], env: &Variables) -> Option<&'a Way> {
    let holds = |way: &&Way| {
        let sets = way.sets.iter().flatten().map(|one| one.0.as_str());
        let asked = asks(way).iter().filter(|one| one.keep != Some(false));
        let mut names: Vec<&str> = asked.map(|one| one.env.as_str()).chain(sets).collect();
        names.sort_unstable();
        names.dedup();
        let mut held: Vec<&str> = env.iter().map(|one| one.0).collect();
        held.sort_unstable();
        !super::profile::signs_in(way) && names == held
    };
    let own = ways.iter().find(holds);
    own.or_else(|| ways.iter().find(|way| way.name == ENV))
}

/// What `accounts.login` answers.
pub fn answer(argv: &[String], env: &Variables, cwd: &std::path::Path) -> Value {
    json!({"argv": argv, "env": env.to_json(), "cwd": cwd})
}
