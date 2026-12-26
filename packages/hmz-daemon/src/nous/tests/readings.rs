//! Readings of the book over drivers in processes of their own, taken turns of as whoever takes
//! one does: through the traits, and with a price list that changes under it.

use std::path::Path;

use hmz_wire::harness::{Model, Usage};

use super::*;
use crate::accounts::Accounts;
use crate::accounts::store::{Saved, Variables};
use crate::catalogue::models::keep;
use crate::nous::reading::Reader;
use crate::nous::routes::starts;
use crate::plugins::drivers::Drivers;
use crate::seam::Failure;
use crate::seam::money::Counting;
use crate::seam::reach::{self, Offered, Prices, Quote};

/// A home with the drivers `one`, which is `uno` too, `two` and `three`.
struct Home {
    accounts: Arc<Accounts>,
    root: TempDir,
}

impl Home {
    fn new(settings: &str) -> Self {
        let root = TempDir::new().unwrap();
        let places = Places::under(root.path());
        std::fs::create_dir_all(&places.config).unwrap();
        std::fs::write(places.settings_toml(), settings).unwrap();
        for (name, alias) in [("one", "uno"), ("two", "dos"), ("three", "tres")] {
            let at = places.data.join("harnessdrivers").join(name);
            std::fs::create_dir_all(&at).unwrap();
            let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/told");
            let program = "harness_driver.py";
            std::fs::copy(double.join(program), at.join(program)).unwrap();
            let manifest = format!(
                "format = \"1\"\ntype = \"harness-driver\"\nid = \"{name}\"\nname = \"{name}\"\n[exec]\n\
                 command = [\"python3\", \"{program}\"]\n[driver]\naliases = [\"{alias}\"]\n"
            );
            std::fs::write(at.join("hmz.toml"), manifest).unwrap();
            let info = json!({
                "profile": {
                    "name": name, "aliases": [name, alias], "home_var": "", "home_dir": "",
                    "logs": [], "efforts": ["high", "low"],
                },
                "models": null, "accounts": null, "mirror": null, "adoption": null,
                "tally": null, "install": null, "traces": false, "skills": false,
            });
            std::fs::write(at.join("info.json"), info.to_string()).unwrap();
        }
        let accounts = Arc::new(Accounts::over(places, Drivers::own()));
        Self { accounts, root }
    }

    async fn reads(&self, roots: &[&str]) -> Reading {
        let reader = Reader::over(self.accounts.clone(), FakeClock::new(true));
        reader.read(roots).await
    }

    fn was_asked(&self, harness: &str) -> bool {
        let at = self.root.path().join("data/hmz/harnessdrivers");
        at.join(harness).join("heard.jsonl").exists()
    }
}

/// What a million tokens in and as many out cost at each model: `half` has no price out.
struct List;

impl Prices for List {
    fn quote(&self, model: &str, tokens: &Usage) -> Result<Quote, Failure> {
        let prices = match model {
            "m" => [Some(1.0), Some(9.0)],
            "n" => [Some(5.0), Some(1.0)],
            "half" => [Some(0.5), None],
            _ => [None, None],
        };
        let each = ["input", "output"].map(|kind| tokens.kinds[kind] / 1e6);
        let costs = prices.iter().zip(each);
        Ok(Quote {
            dollars: costs.map(|(price, many)| price.unwrap_or(0.0) * many).sum(),
            complete: prices.iter().all(Option::is_some),
            counting: Counting::Exact,
        })
    }
    fn sheet(&self) -> Value {
        json!({})
    }
}

/// The machine's own list, which may be another the next time, and so says of nothing that it is
/// all of it.
struct Live;

impl Prices for Live {
    fn quote(&self, model: &str, tokens: &Usage) -> Result<Quote, Failure> {
        let quote = List.quote(model, tokens)?;
        Ok(Quote {
            complete: false,
            counting: Counting::Unknown,
            ..quote
        })
    }
    fn sheet(&self) -> Value {
        json!({})
    }
    fn pinned(&self) -> Option<Arc<dyn Prices>> {
        Some(Arc::new(List))
    }
}

/// Every nous a turn that is refused everywhere is taken at.
fn taken(nous: &dyn reach::Nous, root: &str, prices: Option<Arc<dyn Prices>>) -> Vec<String> {
    let mut walk = nous.carries(root, &Picked::default(), prices).unwrap();
    let mut fault = None;
    let mut found = Vec::new();
    while let Step::Take(route) = walk.next(fault, false) {
        found.push(route.nous);
        fault = Some("refused");
    }
    found
}

const CHEAPEST: &str = "[nous.v.graph.nodes.a]\nbalance = \"cost\"\n\
    among = { \"one/m\" = 1, \"two/half\" = 1, \"two/n:high\" = 1 }\n";

/// The cheapest for tokens in and out together is first, and one not priced both ways last.
#[tokio::test]
async fn a_reading_prices_what_it_balances_by_cost() {
    let home = Home::new(CHEAPEST);
    let by_cost = ["two/n:high", "one/m", "two/half"];
    let lists: [Arc<dyn Prices>; 2] = [Arc::new(List), Arc::new(Live)];
    let reading = home.reads(&["v"]).await;
    for prices in lists {
        assert_eq!(taken(&reading, "v", Some(prices)), by_cost);
    }
    // Nothing is known to be cheaper where there is no list.
    assert_eq!(
        taken(&reading, "v", None),
        ["one/m", "two/half", "two/n:high"]
    );
}

/// Only the drivers a turn may need are asked, those of the roots among them, whatever name a
/// root calls one by.
#[tokio::test]
async fn a_reading_asks_only_the_drivers_it_needs() {
    let home = Home::new("[nous.v]\ngraph = \"two/n\"\n");
    home.reads(&["uno@work/m:high"]).await;
    assert!(home.was_asked("one") && !home.was_asked("two"));
    let reading = home.reads(&["v", "uno@work/m:high"]).await;
    assert!(home.was_asked("two") && !home.was_asked("three"));
    let routes = reach::Nous::routes(&reading, "uno@work/m:high").unwrap();
    let shown = |one: &reach::Route| {
        let one = [&one.harness, &one.provider, &one.model, &one.effort];
        one.map(String::clone).join(" ")
    };
    let shown: Vec<_> = routes.iter().map(shown).collect();
    assert_eq!(shown, ["one work m high"]);
    assert_eq!(taken(&reading, "v", None), ["two/n"]);
    let refused = reach::Nous::entry(&reading, "nobody").err().unwrap();
    assert_eq!(refused.message, "'nobody' is no nous written down");
    // A turn of a conversation whose nous was taken away meanwhile comes to nowhere, as it does
    // for one that names no agent.
    assert!(taken(&reading, "nobody", None).is_empty());
}

/// What a turn is run as, by any name of its harness.
#[tokio::test]
async fn an_account_is_found_by_whoever_takes_a_turn() {
    let home = Home::new("");
    let harness = home.accounts.harness("one").await.unwrap().unwrap();
    let env = Variables::from_iter([("KEY", "hush")]);
    let saved = Saved {
        cli: "one".to_owned(),
        name: "work".to_owned(),
        way: "env".to_owned(),
        env,
        ..Saved::default()
    };
    let store: &dyn reach::Accounts = &home.accounts.store;
    assert_eq!(store.find("one", "work").unwrap(), None);
    let written = home.accounts.store.write(saved, harness.profile().unwrap());
    written.unwrap();
    for name in ["one", "uno"] {
        let found = store.find(name, "work").unwrap().unwrap();
        assert_eq!((&*found.cli, &*found.name), ("one", "work"));
        assert_eq!(found.env.unwrap()["KEY"], "hush");
        let at = home.root.path().join("data/hmz/providers/one/work");
        assert_eq!(found.directory.as_deref(), at.to_str());
    }
    for (harness, name) in [
        ("one", "play"),
        ("two", "work"),
        ("nobody", "work"),
        ("one", ""),
    ] {
        assert_eq!(store.find(harness, name).unwrap(), None, "{harness}@{name}");
    }
}

/// What an account was offered is what it last said, and nothing before it was asked.
#[test]
fn an_offer_is_what_was_kept_of_the_account() {
    let home = Home::new("");
    let models: &dyn reach::Models = &*home.accounts;
    assert_eq!(models.offered("one", "work"), None);
    let said = vec![Model {
        name: "m".to_owned(),
        efforts: vec!["high".to_owned()],
        swarms: Some(false),
    }];
    let places = home.accounts.store.places();
    let at = std::time::UNIX_EPOCH + Duration::from_secs(1_790_000_000);
    keep(places, "one", "work", Some(said.clone()), at).unwrap();
    let offered = Offered {
        models: said,
        asked: "2026-09-21".to_owned(),
    };
    assert_eq!(models.offered("one", "work"), Some(offered));
    assert_eq!(models.offered("one", ""), None);
    assert_eq!(models.offered("two", "work"), None);
}

/// An agent named by a word alone is the virtual nous written under it, and nothing else is.
#[test]
fn a_word_names_the_nous_written_under_it() {
    let home = Home::new(
        "[nous.smart]\ngraph = \"on\"\n[nous.on]\ngraph = [\"uno@work/m:high\", \"two/n\"]\n",
    );
    let places = home.accounts.store.places();
    let (name, agent) = starts(places, " smart ").unwrap();
    assert_eq!(name, "smart");
    let agent = [agent.harness, agent.provider, agent.model, agent.effort];
    assert_eq!(agent, ["one", "work", "m", "high"]);
    for word in ["other", ""] {
        let why = format!("'{word}' is no nous written down");
        assert_eq!(starts(places, word), Err(why));
    }
}

/// Every route but the last that would take a turn, whatever each is kept for: each member of a
/// balance node once, no try made again, and only the edges of a harness that is missing.
#[tokio::test]
async fn a_nous_is_looked_through_for_a_route_that_would_do() {
    let home = Home::new(
        r#"
        [nous.v]
        then = ["one/last"]
        [nous.v.graph]
        start = "a"
        [nous.v.graph.nodes.a]
        use = "w"
        on = { refused = "lost", missing = "b" }
        [nous.v.graph.nodes.lost]
        use = "one/lost"
        [nous.v.graph.nodes.b]
        balance = "cost"
        among = { "one/m" = 1, "two/n:high" = 1 }
        spread = 1
        next = "c"
        [nous.v.graph.nodes.c]
        use = "back"
        next = "d"
        [nous.v.graph.nodes.d]
        use = "one/z"
        on = { throttled = "lost" }
        [nous.back]
        graph = ["gone", "one/x"]
        [nous.w]
        graph = ["one/w", "two/w"]
        tries = 3
        then = ["three/t"]
        [nous."one/m"]
        then = ["two/m", "one/w"]
        "#,
    );
    let reading = home.reads(&["v"]).await;
    let reading: &dyn reach::Nous = &reading;
    let found = |root: &str| {
        let found = reading.candidates(root).unwrap().into_iter();
        found.map(|one| one.nous).collect::<Vec<_>>()
    };
    let whole = [
        "one/w",
        "two/w",
        "three/t",
        "one/m",
        "two/m",
        "two/n:high",
        "one/x",
        "one/z",
        "one/last",
    ];
    assert_eq!(found("v"), whole);
    // Any effort of a route goes on as what is written of it without one does.
    assert_eq!(found("uno/m:high"), ["one/m:high", "two/m", "one/w"]);
    assert!(found("nobody").is_empty());
    let last = reading.candidates("v").unwrap().remove(5);
    assert_eq!(
        [&*last.harness, &last.model, &last.effort],
        ["two", "n", "high"]
    );
}

/// Nous that name each other twice over are looked through once each.
#[tokio::test]
async fn a_nous_named_by_many_is_looked_through_once() {
    let mut book = String::from("[nous.v0]\ngraph = \"one/m\"\n");
    for at in 1..30 {
        let below = at - 1;
        book += &format!("[nous.v{at}]\ngraph = [\"v{below}\", \"two/n{at}\", \"v{below}\"]\n");
    }
    let reading = Home::new(&book).reads(&["v29"]).await;
    let found = reach::Nous::candidates(&reading, "v29").unwrap();
    assert_eq!(
        (found.len(), &*found[0].nous, &*found[29].nous),
        (30, "one/m", "two/n29")
    );
}
