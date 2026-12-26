//! What names, paths, messages and errors come to, held to what the Python daemon made of random
//! ones: `tests/differential/envs/words.txt`, which `record_words.py` beside it writes.

use serde_json::{Value, json};

use crate::envs::brought::named;
use crate::envs::far::Facts;
use crate::envs::here::gpus_of;
use crate::envs::trouble::{Trouble, strerror};
use crate::envs::{names, paths, words};

fn text(said: &Value) -> &str {
    said.as_str().unwrap()
}

fn texts(said: &Value) -> Vec<String> {
    serde_json::from_value(said.clone()).unwrap()
}

fn does(asked: &str, given: &[Value]) -> Value {
    let first = &given[0];
    match asked {
        "repr" => json!(words::repr(text(first))),
        "joined" => json!(words::joined(&texts(first))),
        "shown" => json!(words::shown(words::joined(&texts(first)))),
        "script" => json!(words::shown(format!(
            "the script {}",
            words::repr(text(first))
        ))),
        "said" => {
            let status = first.as_i64().unwrap() as i32;
            json!(words::said(status, text(&given[1]), text(&given[2])))
        }
        "general" => json!(words::general(first.as_f64().unwrap())),
        "readable" => {
            let keep = given[1].as_u64().unwrap() as usize;
            json!(names::readable(text(first), keep))
        }
        "digest" => json!(names::digest(text(first))),
        "clone_dir" | "scratch_dir" => {
            let does = match asked {
                "clone_dir" => names::clone_dir,
                _ => names::scratch_dir,
            };
            let source = paths::normal(text(&given[1]));
            json!(does(text(first), &source, text(&given[2])))
        }
        "tidy" => match paths::tidy(text(first)) {
            Ok(at) => json!([true, at]),
            Err(why) => json!([false, why]),
        },
        "gpus_of" => {
            let lines = texts(first);
            let said = gpus_of(lines.iter().map(String::as_str), given[1].as_str());
            json!([said.0, said.1])
        }
        "facts" => match Facts::read(text(first)) {
            Ok(facts) => {
                let has = facts.hardware;
                let tools = ["git", "bash"].into_iter();
                let tools = tools.filter_map(|one| Some((one.to_owned(), json!(facts.has(one)?))));
                let tools = Value::Object(tools.collect());
                let amounts = json!([has.cpus, has.memory, has.gpus, has.gpu_memory]);
                json!([true, facts.home, facts.state, amounts, tools])
            }
            Err(why) => json!([false, why.kind, why.message]),
        },
        "failure" => {
            let flag = |at: usize| given[at].as_bool().unwrap();
            let number = first.as_i64().unwrap() as i32;
            let mut trouble = Trouble::says(number, strerror(number));
            trouble.reported = flag(2);
            let beneath = flag(3).then_some("/w");
            let said = trouble.failure("could not do it", flag(1), beneath);
            json!([said.kind, said.message])
        }
        "named" => {
            let said = named(text(first), text(&given[1]), text(&given[2]));
            json!(said[..said.len() - "-01234567".len()])
        }
        asked => panic!("nothing is {asked}"),
    }
}

/// The errors other systems number, or say, otherwise than the Linux that was recorded on.
const ERRORS: [(i32, i32, &str); 7] = [
    (39, libc::ENOTEMPTY, "Directory not empty"),
    (40, libc::ELOOP, "Too many levels of symbolic links"),
    (95, libc::ENOTSUP, "Operation not supported"),
    (104, libc::ECONNRESET, "Connection reset by peer"),
    (107, libc::ENOTCONN, "Transport endpoint is not connected"),
    (110, libc::ETIMEDOUT, "Connection timed out"),
    (111, libc::ECONNREFUSED, "Connection refused"),
];

/// A recorded failure, its error the same one by its number and words here.
fn here(asked: &str, mut given: Vec<Value>, then: Value) -> (Vec<Value>, Value) {
    let error = ERRORS.iter().find(|one| given[0] == one.0);
    let Some((_, number, said)) = error.filter(|_| asked == "failure") else {
        return (given, then);
    };
    given[0] = json!(number);
    let whole = text(&then[1]).replace(said, &strerror(*number));
    (given, json!([then[0], whole]))
}

#[test]
fn words_paths_and_errors_are_the_python_daemons() {
    let recorded = include_str!("../../../tests/differential/envs/words.txt");
    let mut differs = Vec::new();
    for line in recorded.lines() {
        let (asked, given, then): (String, Vec<Value>, Value) = serde_json::from_str(line).unwrap();
        let (given, then) = here(&asked, given, then);
        let now = does(&asked, &given);
        if now != then {
            differs.push(format!("{asked} {given:?}\n  then {then}\n  now  {now}"));
        }
    }
    assert!(
        differs.is_empty(),
        "{}:\n{}",
        differs.len(),
        differs.join("\n")
    );
}
