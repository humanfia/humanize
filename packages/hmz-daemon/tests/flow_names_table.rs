//! Random flow names, refs and `-a`/`-e` specs, each read as the Python daemon read it.
//!
//! `tests/tables/flow_names.py` wrote down what that one made of each.

use std::collections::BTreeMap;
use std::path::Path;
use std::sync::LazyLock;

use hmz_daemon::catalog::source::Source;
use hmz_daemon::flow_names::given;
use hmz_daemon::flow_names::known::{Cli, Driver, Known, whole, words};
use hmz_daemon::flow_names::{naming, refs, setups};
use hmz_daemon::plugins::Kind;
use hmz_daemon::wire::pyjson::quoted;
use regex::Regex;
use serde_json::{Value, json};

static TABLE: LazyLock<Value> = LazyLock::new(|| {
    let at = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/tables/flow_names.json");
    serde_json::from_slice(&std::fs::read(at).unwrap()).unwrap()
});

/// The machine the table was made on, but for its packages, which the table names.
struct Machine {
    settings: Value,
}

impl Machine {
    fn new() -> Self {
        let said = TABLE["settings"].as_str().unwrap();
        let said: toml::Value = said.parse().unwrap();
        Self {
            settings: hmz_daemon::store::settings::toml_to_json(said),
        }
    }
}

impl Known for Machine {
    fn cli(&self, name: &str) -> Result<Option<Cli>, String> {
        let why = match name {
            "broken" => "expected a command as a list, such as [my-agent, --acp], or a mapping",
            "odd" => "unknown key 'nope'; expected command, hosts and state",
            _ => {
                let one = &TABLE["clis"][name];
                return Ok(one.is_array().then(|| Cli {
                    name: text(&one[0]),
                    harness: text(&one[1]),
                }));
            }
        };
        Err(format!("clis.{name} in <settings>: {why}"))
    }

    fn nous(&self, name: &str) -> Result<String, String> {
        Err(format!("'{name}' is no nous written down"))
    }

    fn drivers(&self) -> BTreeMap<String, Driver> {
        let all = TABLE["drivers"].as_object().unwrap().iter();
        let read = all.map(|(id, one)| {
            let driver = Driver {
                here: one[0] == true,
                address: one[1].as_str().map(|one| whole(one).unwrap()),
            };
            (id.clone(), driver)
        });
        read.collect()
    }

    fn uninstalled(&self, _kind: Kind, _name: &str) -> Option<String> {
        None
    }

    fn saved(&self, driver: &str, name: &str) -> Option<Value> {
        let tables = ["machines", "runtimes"];
        let mut tables = tables
            .map(|one| &self.settings[one][driver][name])
            .into_iter();
        tables.find(|one| one.is_object()).cloned()
    }
}

fn text(said: &Value) -> String {
    said.as_str().unwrap().to_owned()
}

fn texts(said: &Value) -> Vec<String> {
    said.as_array().unwrap().iter().map(text).collect()
}

fn answered(read: Result<Value, String>) -> Value {
    read.map_or_else(|why| json!({ "why": why }), |is| json!({ "is": is }))
}

/// What is to be answered of a row where a repository nothing protects on its way here is refused,
/// which Python fetched (REQ-DAEMON-047).
fn protected(row: &[Value], said: &Value) -> Value {
    let asked = row[0].as_str().unwrap().trim();
    let open = ["http", "git"].into_iter();
    let mut open = open.filter(|scheme| asked.starts_with(&format!("git+{scheme}:")));
    let Some(scheme) = open.next() else {
        return struck(row, said);
    };
    let shown = naming::plain(&quoted(asked));
    json!({ "why": format!(
        "{shown}: git+{scheme} is refused, as nothing protects it on the way: git+https, git+ssh \
         or git+file"
    ) })
}

/// What is to be answered of a row by what it asks: what Python said, word for word, unless something is signed
/// into a URL of it. A refusal here never says that, and says all the rest.
fn struck(row: &[Value], said: &Value) -> Value {
    static SIGNED: LazyLock<Regex> = LazyLock::new(|| Regex::new("//[^/]+@").unwrap());
    let mut said = said.clone();
    if let Some(why) = said.get_mut("why")
        && SIGNED.is_match(row[0].as_str().unwrap())
    {
        // The `@` of a spelling is Humanize's own, and each piece it quotes is by itself.
        let mut one = why.as_str().unwrap().to_owned();
        let apart = [("[@<", "[\0<"), ("': ", "'/\0: "), ("\": ", "\"/\0: ")];
        for (said, kept) in apart {
            one = one.replace(said, kept);
        }
        one = naming::plain(&one);
        for (said, kept) in apart {
            one = one.replace(kept, said);
        }
        *why = json!(one);
    }
    said
}

/// Holds every row of one table to what is made of its first column.
fn holds(table: &str, read: impl Fn(&[Value]) -> Vec<Value>) {
    holds_to(table, |_, said| said.clone(), read);
}

/// Holds every row of one table to what it and an answer of it are to come to here.
fn holds_to(
    table: &str,
    expected: impl Fn(&[Value], &Value) -> Value,
    read: impl Fn(&[Value]) -> Vec<Value>,
) {
    let rows = TABLE[table].as_array().unwrap();
    assert!(rows.len() >= 100, "{table} has {} rows", rows.len());
    let mut wrong = Vec::new();
    for row in rows {
        let row = row.as_array().unwrap();
        let ours = read(row);
        let theirs = row[row.len() - ours.len()..].iter();
        let theirs: Vec<Value> = theirs.map(|one| expected(row, one)).collect();
        if ours != theirs {
            wrong.push(format!(
                "{}\n  theirs {theirs:?}\n  ours   {ours:?}",
                row[0]
            ));
        }
    }
    let first = wrong.iter().take(20).cloned().collect::<Vec<_>>();
    assert!(
        wrong.is_empty(),
        "{} differ:\n{}",
        wrong.len(),
        first.join("\n")
    );
}

/// What a ref is to be read as: Python took any `#` for a repository's and refused a path that has
/// one, which `load` of `hmz.flows` says is the directory there.
fn placed(row: &[Value], said: &Value) -> Value {
    let asked = row[0].as_str().unwrap().trim();
    if naming::is_path(asked) && asked.contains('#') {
        let whole = asked
            .rsplit_once(':')
            .is_none_or(|(_, key)| key.contains('/'));
        assert!(
            whole,
            "{asked} names an entry point, which this does not read"
        );
        return json!({ "is": [null, null, asked, ""] });
    }
    protected(row, said)
}

#[test]
fn refs_are_read_alike() {
    holds_to("refs", placed, |row| {
        let read = refs::Ref::read(row[0].as_str().unwrap());
        vec![answered(
            read.map(|one| json!([one.url, one.rev, one.place, one.key])),
        )]
    });
}

#[test]
fn names_are_read_alike() {
    // The last column is for the test after this one.
    holds_to("names", struck, |row| {
        let said = row[0].as_str().unwrap();
        let there = ["official", "theirs", "local", "user", "a"];
        vec![
            answered(naming::split(said).map(|one| json!([one.0, one.1]))),
            json!([naming::keyed(said).0, naming::keyed(said).1]),
            json!(naming::renamed(said, there.into_iter())),
            json!(naming::is_placed(said)),
            row[row.len() - 1].clone(),
        ]
    });
}

/// Python strikes what is before the first `@` alone, once: here nothing signed in is left, so its
/// answers are struck as well.
#[test]
fn what_is_signed_in_is_struck_and_nothing_else() {
    let strikes = |said: &Value| json!(naming::plain(said.as_str().unwrap()));
    holds_to(
        "names",
        |_, said| strikes(said),
        |row| vec![strikes(&row[0])],
    );
}

#[test]
fn urls_are_refused_alike() {
    // A package may say it is published there.
    let expected = |row: &[Value], said: &Value| match row[1] == true {
        true => protected(row, said),
        false => struck(row, said),
    };
    holds_to("urls", expected, |row| {
        let url = row[0].as_str().unwrap();
        let read = match row[1] == true {
            true => Source::reached(url),
            false => Source::published(url),
        };
        vec![answered(read.map(|_| Value::Null))]
    });
}

#[test]
fn items_are_parted_alike() {
    holds("items", |row| {
        let values = texts(&row[0]);
        let read = given::role_items(&values, "-a", row[1] == true);
        vec![answered(read.map(|all| json!(all)))]
    });
}

#[test]
fn agents_are_read_alike() {
    let machine = Machine::new();
    holds("agents", |row| {
        let read = given::parse_agents(&machine, &texts(&row[0]));
        let read = read.map(|all| {
            let all = all.iter().map(|one| {
                json!([
                    one.role,
                    one.harness,
                    one.provider,
                    one.model,
                    one.effort,
                    one.cli,
                    one.to_string()
                ])
            });
            all.collect()
        });
        vec![answered(read)]
    });
}

#[test]
fn environments_are_read_alike() {
    let machine = Machine::new();
    holds("envs", |row| {
        let read = given::parse_envs(&machine, &texts(&row[0]));
        let read = read.map(|all| {
            let all = all.iter().map(|one| {
                let onward = given::fallbacks(&machine, one).into_iter();
                let onward: Vec<String> = onward
                    .map(|on| given::place(&on.driver, &on.provider, &on.workdir))
                    .collect();
                json!([one.role, one.driver, one.provider, one.workdir, onward])
            });
            all.collect()
        });
        vec![answered(read)]
    });
}

#[test]
fn kept_agents_are_read_alike() {
    let machine = Machine::new();
    holds("kept", |row| {
        let said = row[0].as_str().unwrap();
        vec![json!(given::kept_agent(&machine, said))]
    });
}

/// How settings keep an agent whose model holds a colon, a slash or a space, or says no effort.
#[test]
fn an_agent_is_kept_with_its_whole_model() {
    let machine = Machine::new();
    for (said, kept) in [
        ("claude/a:b-", Some("claude/a:b-:auto")),
        (
            "claude/provider/model:7",
            Some("claude/provider/model:7:auto"),
        ),
        ("claude/m: ", Some("claude/m:auto")),
        ("claude/m:high", Some("claude/m:high")),
        ("", None),
        ("2fast", None),
    ] {
        assert_eq!(given::kept_agent(&machine, said).as_deref(), kept, "{said}");
    }
}

#[test]
fn kept_environments_are_respelled_alike() {
    let saved =
        |driver: &str, name: &str| [("ssh", "gpu"), ("docker", "local")].contains(&(driver, name));
    holds("respelled", |row| {
        vec![json!(given::respelled(row[0].as_str().unwrap(), &saved))]
    });
}

#[test]
fn budgets_are_kept_alike() {
    holds("budgets", |row| {
        vec![json!(setups::budget(row[0].as_object().unwrap()))]
    });
}

#[test]
fn commands_are_parted_alike() {
    holds("commands", |row| {
        vec![json!(words(row[0].as_str().unwrap()))]
    });
}
