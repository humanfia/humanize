//! Her tools as a program: `hmz-ai <call> --<param> <value> ...`, a mapping typed as JSON.

use std::sync::Arc;

use serde_json::{Map, Value, json};

use super::link::Link;
use super::tools::{Offered, Param, calls, carried, params, taken};
use crate::seam::agent::ToolAnswer;

fn flag(name: &str) -> String {
    format!("--{}", name.replace('_', "-"))
}

/// How a parameter is typed.
fn shown(one: &Param) -> String {
    let (flag, value) = (flag(one.name), one.name.to_uppercase());
    match one.kind {
        "boolean" => format!("{flag} | --no-{}", &flag[2..]),
        "array" => format!("{flag} [{value} ...]"),
        _ => format!("{flag} {value}"),
    }
}

fn usage(program: &str, of: Option<&Offered>) -> String {
    let Some(of) = of else {
        return format!("usage: {program} [-h] COMMAND ...\n");
    };
    let mut said = format!("usage: {program} {} [-h]", of.name.replace('_', "-"));
    for one in params(&of.takes) {
        let shown = shown(&one);
        said.push_str(&match one.required {
            true => format!(" {shown}"),
            false => format!(" [{shown}]"),
        });
    }
    said.push('\n');
    said
}

/// What `--help` prints, of the program or of one call.
fn help(program: &str, about: &str, of: Option<&Offered>) -> String {
    let mut said = format!("{}\n{about}\n\n", usage(program, of));
    let mut line = |name: &str, about: &str| said.push_str(&format!("  {name:<22}  {about}\n"));
    let Some(of) = of else {
        for one in calls() {
            line(&one.name.replace('_', "-"), &one.about);
        }
        return said;
    };
    line("-h, --help", "show this help message and exit");
    for one in params(&of.takes) {
        let or = one.default.filter(|one| !one.is_null());
        let or = or.map_or(String::new(), |or| format!(" (default: {or})"));
        line(&shown(&one), &format!("{}{or}", one.about));
    }
    said
}

/// The flag a word is, its whole name or the start of one alone.
fn named<'a>(typed: &str, flags: &'a [String]) -> Result<Option<&'a String>, String> {
    if !typed.starts_with("--") || typed.len() < 3 {
        return Ok(None);
    }
    if let Some(whole) = flags.iter().find(|one| *one == typed) {
        return Ok(Some(whole));
    }
    let could: Vec<&String> = flags.iter().filter(|one| one.starts_with(typed)).collect();
    match could[..] {
        [] => Ok(None),
        [one] => Ok(Some(one)),
        _ => {
            let could: Vec<&str> = could.iter().map(|one| one.as_str()).collect();
            let could = could.join(", ");
            Err(format!("ambiguous option: {typed} could match {could}"))
        }
    }
}

/// Whether help is asked for among the words of a call, or what each of its flags is given.
fn read(of: &Offered, words: &[&str]) -> Result<Option<Map<String, Value>>, String> {
    let takes: Vec<Param> = params(&of.takes).collect();
    let mut flags = vec!["--help".to_owned()];
    for one in &takes {
        flags.push(flag(one.name));
        if one.kind == "boolean" {
            flags.push(format!("--no-{}", &flag(one.name)[2..]));
        }
    }
    let mut given = Map::new();
    let mut extra = Vec::new();
    let mut words = words.iter().copied().peekable();
    while let Some(word) = words.next() {
        let (typed, value) = match word.split_once('=') {
            Some((typed, value)) => (typed, Some(value)),
            None => (word, None),
        };
        let found = named(typed, &flags)?;
        if word == "-h" || found.is_some_and(|one| one == "--help") {
            return Ok(None);
        }
        let Some(found) = found else {
            extra.push(word);
            continue;
        };
        let of = takes.iter().find(|one| flag(one.name) == *found);
        let read = match of {
            // The only flags of no parameter's own name are those that say no to one.
            None => {
                let name = found["--no-".len()..].replace('-', "_");
                given.insert(name, json!(false));
                continue;
            }
            Some(one) if one.kind == "boolean" => match value {
                Some(value) => {
                    return Err(format!(
                        "argument {found}: ignored explicit argument '{value}'"
                    ));
                }
                None => json!(true),
            },
            // All up to the next flag of this call, so that a command's own flags are its.
            Some(one) if one.kind == "array" => {
                let mut held: Vec<&str> = value.into_iter().collect();
                while value.is_none()
                    && let Some(next) = words.next_if(|one| {
                        let typed = one.split('=').next().unwrap_or(one);
                        !flags.iter().any(|flag| flag == typed)
                    })
                {
                    held.push(next);
                }
                json!(held)
            }
            Some(_) => {
                let next = |one: &&str| !one.starts_with("--") || one.contains(' ');
                let value = value.or_else(|| words.next_if(next));
                json!(value.ok_or_else(|| format!("argument {found}: expected one argument"))?)
            }
        };
        let name = of.map_or("", |one| one.name);
        given.insert(name.to_owned(), read);
    }
    let missing = takes.iter().filter(|one| one.required);
    let missing = missing.filter(|one| !given.contains_key(one.name));
    let missing: Vec<String> = missing.map(|one| flag(one.name)).collect();
    if !missing.is_empty() {
        let missing = missing.join(", ");
        return Err(format!("the following arguments are required: {missing}"));
    }
    if !extra.is_empty() {
        return Err(format!("unrecognized arguments: {}", extra.join(" ")));
    }
    Ok(Some(given))
}

/// Answers one run of the program with the words it was run with, as a program would have: 2 for
/// words it does not take, and 1 for a call that failed.
pub async fn ran(program: &str, about: &str, link: &Arc<Link>, argv: Option<&Value>) -> ToolAnswer {
    let argv = argv.and_then(Value::as_array).into_iter().flatten();
    let words: Vec<&str> = argv.filter_map(Value::as_str).collect();
    let out = |out: String| ToolAnswer {
        out,
        ..ToolAnswer::default()
    };
    let wrong = |of: Option<&Offered>, why: String| {
        let name = of.map_or(String::new(), |of| {
            format!(" {}", of.name.replace('_', "-"))
        });
        ToolAnswer {
            err: format!("{}{program}{name}: error: {why}\n", usage(program, of)),
            status: 2,
            ..ToolAnswer::default()
        }
    };
    let Some((command, words)) = words.split_first() else {
        let why = "the following arguments are required: COMMAND";
        return wrong(None, why.to_owned());
    };
    if matches!(*command, "-h" | "--help") {
        return out(help(program, about, None));
    }
    let of = calls()
        .iter()
        .find(|one| one.name.replace('_', "-") == *command);
    let Some(of) = of else {
        let names = calls().iter().map(|one| one.name.replace('_', "-"));
        let names = names.collect::<Vec<_>>().join(", ");
        let why = format!("argument COMMAND: invalid choice: '{command}' (choose from {names})");
        return wrong(None, why);
    };
    let given = match read(of, words) {
        Ok(Some(given)) => given,
        Ok(None) => return out(help(program, &of.about, Some(of))),
        Err(why) => return wrong(Some(of), why),
    };
    let given = match taken(&of.takes, given) {
        Ok(given) => given,
        Err(wrongly) => {
            let said = wrongly
                .iter()
                .map(|one| format!("{}: {}", flag(&one.0), one.1));
            return wrong(Some(of), said.collect::<Vec<_>>().join("; "));
        }
    };
    match carried(link, &of.name, given).await {
        Ok(said) if said.is_empty() || said.ends_with('\n') => out(said),
        Ok(said) => out(said + "\n"),
        Err(why) => ToolAnswer {
            err: format!("{program}: {}: {why}\n", why.kind),
            status: 1,
            ..ToolAnswer::default()
        },
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn of(name: &str) -> &'static Offered {
        calls().iter().find(|one| one.name == name).unwrap()
    }

    async fn run(words: &[&str]) -> ToolAnswer {
        let link = Arc::new(Link::new("/nowhere/ai-0.sock".into(), String::new()));
        ran("hmz-ai", "Operates hmz.", &link, Some(&json!(words))).await
    }

    #[test]
    fn words_are_what_the_call_takes() {
        let given = |name: &str, words: &[&str]| read(of(name), words).map(Option::unwrap);
        let read = given(
            "env_exec",
            &["--env", "w", "--argv", "ls", "-la", "--x", "--seconds=3"],
        );
        let read = taken(&of("env_exec").takes, read.unwrap()).unwrap();
        assert_eq!(read["argv"], json!(["ls", "-la", "--x"]));
        assert_eq!((&read["seconds"], &read["slot"]), (&json!(3), &json!("")));
        assert_eq!(given("stop", &["--force"]).unwrap()["force"], true);
        assert_eq!(given("stop", &["--no-force"]).unwrap()["force"], false);
        let called = given("hmz_call", &["--meth", "x", "--params", r#"{"a": null}"#]).unwrap();
        let called = taken(&of("hmz_call").takes, called).unwrap();
        assert_eq!(called, json!({"method": "x", "params": {"a": null}}));
        let bad = taken(
            &of("hmz_call").takes,
            given("hmz_call", &["--method", "x", "--params", "3"]).unwrap(),
        );
        assert_eq!(bad.unwrap_err()[0].0, "params");
    }

    /// As the program of the daemon before this one said them.
    #[tokio::test]
    async fn words_it_does_not_take_are_said_as_a_program_says_them() {
        for (words, why) in [
            (
                vec!["start"],
                "hmz-ai start: error: the following arguments are required: --flow\n",
            ),
            (
                vec!["nope"],
                "hmz-ai: error: argument COMMAND: invalid choice: 'nope' (choose from overview,",
            ),
            (
                vec![],
                "hmz-ai: error: the following arguments are required: COMMAND\n",
            ),
            (
                vec!["epics-list", "--limit", "0"],
                "hmz-ai epics-list: error: --limit: Input should be greater than or equal to 1\n",
            ),
            (
                vec!["epics-list", "x"],
                "hmz-ai epics-list: error: unrecognized arguments: x\n",
            ),
        ] {
            let ran = run(&words).await;
            assert_eq!((ran.status, &*ran.out), (2, ""), "{words:?}");
            assert!(ran.err.starts_with("usage: hmz-ai"), "{}", ran.err);
            assert!(ran.err.contains(why), "{}", ran.err);
        }
        let ran = run(&["hmz-call", "--help"]).await;
        assert!(
            ran.status == 0 && ran.out.contains("--params PARAMS"),
            "{}",
            ran.out
        );
        assert!(run(&["-h"]).await.out.contains("env-exec"));
        let ran = run(&["nous-list"]).await;
        assert!(
            ran.status == 1 && ran.err.starts_with("hmz-ai: ConnectionError: "),
            "{}",
            ran.err
        );
    }
}
