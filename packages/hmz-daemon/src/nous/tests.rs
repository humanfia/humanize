//! Holds nous to what the Python daemon's come to, which `tests/tables/nous.py` writes down.

mod day;
mod readings;

use std::sync::{Arc, LazyLock, Mutex};
use std::time::Duration;

use crate::wire::harness::DriverInfo;
use proptest::prelude::*;
use serde_json::{Map, Value, json};
use tempfile::TempDir;

use super::answers::{answers, waits};
use super::book::Book;
use super::graph::{Graph, Nous};
use super::names::{parts, reads};
use super::reading::Reading;
use super::routes::{Profiles, entry, level};
use super::walk::Means;
use crate::accounts::Accounts;
use crate::accounts::known::Known;
use crate::accounts::profile::takes;
use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::seam::fake::FakeClock;
use crate::seam::reach::{Again, Nous as _, Picked, Step, Walk};
use crate::session::lock;

static TABLE: LazyLock<Value> =
    LazyLock::new(|| serde_json::from_str(include_str!("../../tests/tables/nous.json")).unwrap());

/// The numbers `Draws` of the script gives.
fn draws(seed: u64) -> impl Fn() -> f64 + Send + Sync {
    let held = Mutex::new(seed);
    move || {
        let mut held = lock(&held);
        *held = held
            .wrapping_mul(6_364_136_223_846_793_005)
            .wrapping_add(1_442_695_040_888_963_407);
        (*held >> 11) as f64 / (1u64 << 53) as f64
    }
}

/// The harnesses of the table, as drivers that were installed in a home since gone.
struct Harnesses {
    known: Arc<Known>,
    profiles: Profiles,
    /// The same drivers, none of which can be asked anything.
    accounts: Arc<Accounts>,
}

static HARNESSES: LazyLock<Harnesses> = LazyLock::new(|| {
    let home = TempDir::new().unwrap();
    let places = Places::under(home.path());
    let mut profiles = Profiles::default();
    for (order, (name, said)) in TABLE["profiles"].as_object().unwrap().iter().enumerate() {
        let at = places.data.join("harnessdrivers").join(name);
        std::fs::create_dir_all(&at).unwrap();
        // A manifest gives the names beside the id.
        let mut others = said["aliases"].as_array().unwrap().clone();
        others.retain(|alias| alias != name.as_str());
        let manifest = format!(
            "format = \"1\"\ntype = \"harness-driver\"\nid = \"{name}\"\nname = \"{name}\"\n[exec]\n\
             command = [\"true\"]\n[driver]\norder = {order}\naliases = {}\n",
            json!(others)
        );
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        let info: DriverInfo = serde_json::from_value(json!({
            "profile": {
                "name": name, "aliases": said["aliases"], "home_var": "", "home_dir": "",
                "logs": [], "efforts": said["efforts"], "beyond": said["beyond"],
                "swarms": said["swarms"],
            },
            "models": null, "accounts": null, "mirror": null, "adoption": null, "tally": null,
            "install": null, "traces": false, "skills": false,
        }))
        .unwrap();
        profiles.known.insert(name.clone(), Arc::new(info));
    }
    Harnesses {
        known: Arc::new(Known::read(&places)),
        profiles,
        accounts: Arc::new(Accounts::over(places, Drivers::own())),
    }
});

fn rows(of: &str) -> impl Iterator<Item = &'static Value> {
    TABLE[of].as_array().unwrap().iter()
}

fn text(said: &Value) -> &str {
    said.as_str().unwrap()
}

#[test]
fn a_nous_is_read_in_its_one_spelling() {
    for row in rows("reads") {
        let read = reads(&HARNESSES.known, text(&row[0]));
        assert_eq!(read.as_deref().unwrap_or(""), row[1], "{row}");
    }
}

/// A model is all that follows the harness, however many slashes and colons it holds.
#[test]
fn a_model_that_holds_a_slash_is_read_whole() {
    let known = &HARNESSES.known;
    let mut names = HARNESSES.profiles.known.keys();
    let harness = names.next().unwrap();
    for model in ["moonshot/kimi-k3", "ollama/qwen3:latest"] {
        let said = format!("{harness}/{model}");
        let read = reads(known, &said).unwrap();
        assert!(read.starts_with(&said), "{said} is read as {read}");
    }
}

/// A weight that is no number, or less than any, is one a nous is still picked by.
#[test]
fn a_weight_that_is_none_is_read_as_one() {
    for (said, weight) in [
        (json!(null), 1),
        (json!("x"), 1),
        (json!(0), 1),
        (json!(-2), 1),
        (json!(3), 3),
    ] {
        let node = json!({"balance": "random", "among": {"claude/m": said}});
        let graph = json!({"start": "a", "nodes": {"a": node}});
        let read = Graph::read(&graph).unwrap().unwrap();
        assert_eq!(read.nodes[0].among, [("claude/m".into(), weight)], "{said}");
    }
}

#[test]
fn a_failure_is_owed_what_its_kind_is() {
    for said in rows("answers") {
        let one = answers(text(&said["fault"]));
        let shown = json!({
            "fault": said["fault"], "tries": one.tries, "held": one.held,
            "policy": if one.paced { "constant" } else { "" }, "least": one.least,
        });
        assert_eq!(&shown, said);
    }
}

#[test]
fn a_wait_is_as_long_as_its_policy_says() {
    for row in rows("waits") {
        let attempt = row[1].as_i64().unwrap();
        let draws = draws(attempt.unsigned_abs());
        let waited = waits(text(&row[0]), attempt, draws);
        assert_eq!(Some(waited), row[2].as_f64(), "{row}");
    }
}

#[test]
fn an_effort_is_carried_onto_another_ladder() {
    for row in rows("efforts") {
        let profile = |of: &str| HARNESSES.profiles.get(row[of].as_str()?);
        let now = profile("now").unwrap();
        let found = level(profile("was"), now, text(&row["pin"]), text(&row["role"]));
        assert_eq!(found, row["level"], "{row}");
    }
}

#[test]
fn a_graph_is_read_in_every_shape_it_is_written_in() {
    for row in rows("graphs") {
        let found = match Graph::read(&row[0]) {
            Ok(None) => Value::Null,
            Ok(Some(graph)) => json!({"shown": graph.shown(), "written": graph.written()}),
            Err(why) => json!({"refused": why}),
        };
        assert_eq!(found.to_string(), row[1].to_string(), "{row}");
    }
}

/// REQ-DAEMON-041: read, set, renamed and cleared, and refused in the same words.
#[test]
fn a_book_changes_as_the_table_says() {
    let known = &HARNESSES.known;
    let mut apart = 0;
    for row in rows("books") {
        let book = Book::read(&json!({"nous": row["rows"]}), known);
        let read: Vec<Value> = book.iter().map(Nous::shown).collect();
        // As text, which holds the order too.
        assert_eq!(json!(read).to_string(), row["read"].to_string());
        let (name, said) = (text(&row["name"]), &row["said"]);
        let made = match text(&row["what"]) {
            "set" => {
                let graph = |of: &str| Graph::read(&said[of]);
                graph("graph").and_then(|body| {
                    let one = Nous {
                        name: name.to_owned(),
                        tries: said["tries"].as_i64().unwrap(),
                        policy: text(&said["policy"]).to_owned(),
                        timeout: said["timeout"].as_f64().unwrap(),
                        graph: body,
                        then: graph("then")?,
                    };
                    book.with(one, known).map(Some)
                })
            }
            "clear" => book.cleared(name, known),
            _ => book.renamed(name, text(&row["to"]), known).map(Some),
        };
        let mut made = match made {
            Ok(Some(book)) => {
                let mut settings = json!({});
                book.write(&mut settings);
                settings["nous"].take()
            }
            Ok(None) => Value::Null,
            Err(why) => json!({"refused": why}),
        };
        // What names a harness there is none of is kept here, and lost by the Python daemon.
        let lost = |row: &Value| row.to_string().contains("nobody/m");
        if let Some(rows) = made.as_object_mut() {
            rows.retain(|_, row| !lost(row));
        }
        let unwritten = |name: &String| {
            let why = row["made"]["refused"].as_str().unwrap_or_default();
            why.ends_with(&format!(" names {name}, which is no nous written down"))
        };
        let mut names = row["rows"].as_object().unwrap().iter();
        if names.any(|(name, row)| lost(row) && unwritten(name)) {
            assert_eq!(made.get("refused"), None, "{row}");
            apart += 1;
            continue;
        }
        assert_eq!(made.to_string(), row["made"].to_string(), "{row}");
    }
    assert_eq!(
        apart, 1,
        "as `what_was_written_may_name_one_that_is_away` says"
    );
}

/// REQ-DAEMON-041: where the Python daemon refuses every change to a book of which one entry names
/// another whose driver is away, that entry is left as it is. A nous being set may not name one.
#[test]
fn what_was_written_may_name_one_that_is_away() {
    let known = &HARNESSES.known;
    let rows = json!({"both": {"graph": "nobody/m"}, "over": {"graph": "both"}});
    let book = Book::read(&json!({"nous": rows}), known);
    let sets = |name: &str, graph: Value| {
        let graph = Graph::read(&graph).unwrap();
        book.with(
            Nous {
                graph,
                ..Nous::plain(name)
            },
            known,
        )
    };
    let made = sets("new", json!("claude/m")).unwrap();
    let mut settings = json!({});
    made.write(&mut settings);
    for name in ["both", "over", "new"] {
        assert!(settings["nous"].get(name).is_some(), "{settings}");
    }
    for name in ["new", "over"] {
        let why = sets(name, json!("both")).unwrap_err();
        assert_eq!(
            why,
            format!("{name} names both, which is no nous written down")
        );
    }
}

fn reading(row: &Value, clock: &Arc<FakeClock>) -> Reading {
    let harnesses = &*HARNESSES;
    Reading {
        book: Arc::new(Book::read(&json!({"nous": row["rows"]}), &harnesses.known)),
        known: harnesses.known.clone(),
        accounts: harnesses.accounts.clone(),
        means: Means {
            seen: Arc::default(),
            clock: clock.clone(),
            draws: Arc::new(draws(row["seed"].as_u64().unwrap())),
            price: Arc::new(|name| match parts(name).model {
                "m" => Some(15.0),
                "n" => Some(5.0),
                _ => None,
            }),
        },
    }
}

/// Every step of every turn: the waits, the skips, the sticky landings, and the tries of each nous
/// and of each virtual one.
#[test]
fn a_turn_is_walked_as_the_table_says() {
    for row in rows("walks") {
        let clock = FakeClock::new(true);
        let reading = reading(row, &clock);
        let root = text(&row["root"]);
        let said = |found: Result<Value, String>| match found {
            Ok(found) => found,
            Err(why) => json!({"refused": why}),
        };
        let own = entry(&reading.book, &reading.known, root);
        assert_eq!(said(own.map(|own| json!(own))), row["entry"], "{row}");
        let routes = reading.among(&HARNESSES.profiles, root);
        let routes = routes.map_err(|why| why.message);
        let named = |one: crate::seam::reach::Reached| one.route.nous;
        let routes = routes.map(|all| json!(all.into_iter().map(named).collect::<Vec<_>>()));
        assert_eq!(said(routes), row["reachable"], "{row}");
        let conversations = [Picked::default(), Picked::default()];
        for (at, turn) in row["turns"].as_array().unwrap().iter().enumerate() {
            let whose = turn["conversation"].as_u64().unwrap() as usize;
            let steps = walked(&reading, root, &conversations[whose], turn, &clock);
            let expected = turn["steps"].as_array().unwrap();
            for (step, expected) in steps.iter().zip(expected) {
                assert_eq!(step, expected, "seed {} turn {at}", row["seed"]);
            }
            assert_eq!(
                steps.len(),
                expected.len(),
                "seed {} turn {at}",
                row["seed"]
            );
        }
    }
}

/// A turn, each go of which comes to what the table says it did.
fn walked(
    reading: &Reading,
    root: &str,
    picked: &Picked,
    turn: &Value,
    clock: &FakeClock,
) -> Vec<Value> {
    let mut walk = reading.carries(root, picked, None).unwrap();
    let mut gone = turn["gone"].as_array().unwrap().iter();
    let mut steps = Vec::new();
    let (mut fault, mut skipped) = (None, false);
    loop {
        let step = walk.next(fault, skipped);
        (fault, skipped) = (None, false);
        let again = match walk.again() {
            None => Value::Null,
            Some(Again::Route { taken, goes }) => json!([taken, goes]),
            Some(Again::Nous { name, taken, goes }) => json!([name, taken, goes]),
        };
        match step {
            Step::Spent => {
                steps.push(json!(["spent"]));
                return steps;
            }
            Step::Wait(lasting) => {
                // To the nanosecond a wait is cut to.
                let whole = turn["steps"][steps.len()][1]
                    .as_f64()
                    .unwrap_or(-1.0)
                    .max(0.0);
                let same = Duration::from_secs_f64(whole) == lasting;
                let lasted = if same { whole } else { lasting.as_secs_f64() };
                steps.push(json!(["wait", lasted, again]));
                clock.passes(lasting);
            }
            Step::Take(route) => {
                steps.push(json!(["take", route.nous]));
                let Some(went) = gone.next() else {
                    return steps;
                };
                clock.passes(Duration::from_secs_f64(went[1].as_f64().unwrap()));
                walk.spent(went[2].as_u64().unwrap());
                match went[0].as_str() {
                    None => {
                        walk.landed();
                        steps.push(json!(["landed"]));
                        return steps;
                    }
                    Some("skipped") => skipped = true,
                    said => fault = said,
                }
            }
        }
    }
}

/// A balance by who is least busy counts the turns under way, whichever way each ends.
#[test]
fn turns_under_way_at_once_are_counted() {
    for row in rows("busy") {
        let clock = FakeClock::new(true);
        let reading = reading(row, &clock);
        let mut walks = Vec::new();
        for event in row["events"].as_array().unwrap() {
            let at = event[1].as_u64().map(|at| usize::try_from(at).unwrap());
            let goes = |walk: &mut Box<dyn Walk>, fault| match walk.next(fault, false) {
                Step::Take(route) => route.nous,
                Step::Spent => String::new(),
                Step::Wait(lasting) => panic!("{event} waits {lasting:?}"),
            };
            match (text(&event[0]), at) {
                ("begins", _) => {
                    let mut walk = reading.walk("busy").unwrap();
                    assert_eq!(goes(&mut walk, None), event[1], "{row}");
                    walks.push(Some(walk));
                }
                ("landed", Some(at)) => walks[at].take().unwrap().landed(),
                ("cut", Some(at)) => drop(walks[at].take()),
                (_, Some(at)) => {
                    let walk = walks[at].as_mut().unwrap();
                    assert_eq!(goes(walk, Some("refused")), event[2], "{row}");
                }
                _ => panic!("{event}"),
            }
        }
    }
}

fn concrete() -> impl Strategy<Value = String> {
    let harness = prop::sample::select(vec!["claude", "codex@work", "pi"]);
    let model = prop::sample::select(vec!["m", "x:y", "n:high", "m:off", "x:y:auto"]);
    (harness, model).prop_map(|(harness, model)| format!("{harness}/{model}"))
}

/// A name a nous may name: a concrete one, or a virtual one written before it.
fn named(below: usize) -> BoxedStrategy<String> {
    match below {
        0 => concrete().boxed(),
        _ => prop_oneof![concrete(), (0..below).prop_map(|at| format!("v{at}"))].boxed(),
    }
}

/// A graph whose every edge goes to a node after it, the last of which every other comes to.
fn graph(below: usize) -> impl Strategy<Value = Value> {
    let strategy = prop::sample::select(super::answers::STRATEGIES.map(|one| one.0).to_vec());
    let among = prop::collection::btree_map(named(below), 1..5i64, 1..4);
    let node = prop_oneof![
        named(below).prop_map(|name| json!({"use": name})),
        (strategy, among, 0..4i64).prop_map(
            |(how, among, spread)| json!({"balance": how, "among": among, "spread": spread})
        ),
    ];
    let fault = prop::sample::select(super::answers::FAULTS.to_vec());
    prop::collection::vec((node, fault, any::<prop::sample::Index>()), 1..5).prop_map(|all| {
        let many = all.len();
        let nodes = all
            .into_iter()
            .enumerate()
            .map(|(at, (mut node, fault, to))| {
                if at + 1 < many {
                    let to = at + 1 + to.index(many - at - 1);
                    node["on"] = json!({fault: format!("n{to}"), "*": format!("n{}", at + 1)});
                }
                (format!("n{at}"), node)
            });
        json!({"start": "n0", "nodes": nodes.collect::<Map<_, _>>()})
    })
}

fn row(below: usize, body: bool) -> impl Strategy<Value = Value> {
    let policy = prop::sample::select(super::answers::POLICIES.map(|one| one.0).to_vec());
    let timeout = prop::sample::select(vec![0.0, 5.0, 45.0]);
    let then = prop::option::of(graph(below));
    (0..3i64, policy, timeout, graph(below), then).prop_map(move |said| {
        let (tries, policy, timeout, graph, then) = said;
        let mut row = json!({"tries": tries, "policy": policy, "timeout": timeout});
        if body {
            row["graph"] = graph;
        }
        if let Some(then) = then {
            row["then"] = then;
        }
        row
    })
}

/// The rows of a book that holds together: none comes back to a virtual one before it.
fn book() -> impl Strategy<Value = Value> {
    let rows = (row(0, true), row(1, true), row(2, true));
    let other = prop::option::of((concrete(), row(0, false)));
    (rows, other).prop_map(|((one, two, three), other)| {
        let mut rows = json!({"v0": one, "v1": two, "v2": three});
        if let Some((name, row)) = other {
            rows[name] = row;
        }
        rows
    })
}

/// Whether two entries say the same. A chain is written as the nous on it alone, so the names of
/// its nodes are not kept; of any other graph everything is.
fn alike(one: &Nous, was: &Nous) -> bool {
    let chain = |of: &Option<Graph>| of.as_ref().is_some_and(|of| !of.written().is_object());
    let kept = |of: &Nous| Nous {
        graph: of.graph.clone().filter(|_| !chain(&of.graph)),
        then: of.then.clone().filter(|_| !chain(&of.then)),
        ..of.clone()
    };
    kept(one) == kept(was) && one.written() == was.written()
}

proptest! {
    #![proptest_config(ProptestConfig::with_cases(256))]

    /// REQ-DAEMON-041: what is written is read back as it was.
    #[test]
    fn a_book_written_is_read_back_whole(rows in book()) {
        let known = &HARNESSES.known;
        let book = Book::read(&json!({"nous": rows}), known);
        let mut settings = json!({"language": "en", "fallbacks": []});
        book.write(&mut settings);
        let again = Book::read(&settings, known);
        prop_assert_eq!(again.iter().count(), book.iter().count());
        for (one, was) in again.iter().zip(book.iter()) {
            prop_assert!(alike(one, was), "{was:?}\nis read back as {one:?}");
        }
        prop_assert_eq!(settings.as_object().unwrap().len(), 2);
    }

    /// A turn that fails everywhere comes to an end, and is taken nowhere but at a route said
    /// ahead, however long each go lasts and whatever it fails with.
    #[test]
    fn a_walk_ends_and_stays_on_its_routes(
        rows in book(),
        seed: u64,
        gone in prop::collection::vec((0..13usize, 0..20u64), 1..40),
    ) {
        let clock = FakeClock::new(true);
        let row = json!({"rows": rows, "seed": seed});
        let reading = reading(&row, &clock);
        let routes = reading.among(&HARNESSES.profiles, "v2").unwrap();
        let routes: Vec<_> = routes.into_iter().map(|one| one.route).collect();
        let mut walk = reading.walk("v2").unwrap();
        let mut gone = gone.iter().cycle();
        let mut fault = None;
        for _ in 0..100_000 {
            match walk.next(fault, false) {
                Step::Spent => return Ok(()),
                Step::Wait(lasting) => {
                    prop_assert!(lasting <= Duration::from_mins(1));
                    clock.passes(lasting);
                }
                Step::Take(route) => {
                    // Where the harness takes no such effort, whoever takes the turn skips it.
                    let profile = HARNESSES.profiles.get(&route.harness).unwrap();
                    prop_assert_eq!(routes.contains(&route), takes(profile, &route.effort));
                    let (kind, lasted) = gone.next().unwrap();
                    fault = Some(super::answers::FAULTS.get(*kind).copied().unwrap_or(""));
                    clock.passes(Duration::from_secs(*lasted));
                }
            }
        }
        prop_assert!(false, "it goes on");
    }
}
