//! REQ-DAEMON-044: the nous of an epic balances by the prices the epic itself is counted by.

use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, SystemTime};

use serde_json::{Value, json};

use super::admission::{Admission, Grounds};
use super::parts::Shelf;
use super::stage::bench;
use crate::flow::Workers;
use crate::places::Places;
use crate::plugins::drivers::Drivers;
use crate::seam::flow::Admitted;
use crate::seam::reach::{Picked, Step};

/// A list of the models `m` and `n`, which cost that much a million tokens in and out.
fn list(m: u32, n: u32) -> String {
    let model = |id: &str, price: u32| {
        json!({
            "id": id, "name": id, "provider": "anthropic",
            "pricingItems": [
                {"category": "input_tokens", "price": price},
                {"category": "output_tokens", "price": price},
            ],
        })
    };
    json!({
        "currency": "USD", "unit": "per 1M tokens",
        "versions": [{"date": "2026-09-01", "models": [model("m", m), model("n", n)]}],
    })
    .to_string()
}

/// A machine with a virtual nous `v` that takes the cheapest, and prices read from a file.
async fn machine(root: &Path) -> Places {
    let places = Places::under(root);
    std::fs::create_dir_all(&places.config).unwrap();
    for name in ["claude", "codex"] {
        let at = places.data.join("harnessdrivers").join(name);
        std::fs::create_dir_all(&at).unwrap();
        let double = Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/doubles/told");
        let program = "harness_driver.py";
        std::fs::copy(double.join(program), at.join(program)).unwrap();
        let manifest = format!(
            "format = \"1\"\ntype = \"harness-driver\"\nid = \"{name}\"\nname = \"{name}\"\n\
             [exec]\ncommand = [\"python3\", \"{program}\"]\n[driver]\n"
        );
        std::fs::write(at.join("hmz.toml"), manifest).unwrap();
        let info = json!({
            "profile": {
                "name": name, "aliases": [name], "home_var": "", "home_dir": "", "logs": [],
                "efforts": ["high"],
            },
            "models": null, "accounts": null, "mirror": null, "adoption": null, "tally": null,
            "install": null, "traces": false, "skills": false,
        });
        std::fs::write(at.join("info.json"), info.to_string()).unwrap();
    }
    reads_from(&places, &root.join("source.json"));
    places
}

/// Has the prices read from a file.
fn reads_from(places: &Places, source: &Path) {
    let settings = format!(
        "prices = {}\n[nous.v.graph.nodes.a]\nbalance = \"cost\"\n\
         among = {{ \"claude/m\" = 1, \"codex/n\" = 1 }}\n",
        toml::Value::from(source.to_str().unwrap())
    );
    std::fs::write(places.settings_toml(), settings).unwrap();
}

/// An epic of an agent at `v` as it starts, with that budget.
async fn admits(shelf: &Arc<Shelf>, root: &Path, budget: Value) -> Admitted {
    let grounds = Grounds {
        books: shelf.nous.clone(),
        listings: shelf.clone(),
        ..bench().grounds(&shelf.places)
    };
    let said = json!({"flow": "one", "agents": {"coder": "v"}, "budget": budget});
    let said = said.as_object().unwrap().clone();
    let admission = Admission::new(grounds, root, said).await.unwrap();
    admission.unreadable(true).await.unwrap();
    admission.launch("", "", false, Vec::new()).admitted
}

/// Where a turn of it that begins now is taken.
fn takes(epic: &Admitted) -> String {
    let nous = epic.nous.as_ref().unwrap();
    let prices = epic.prices.get().cloned();
    let walk = nous.carries("v", &Picked::default(), prices);
    match walk.unwrap().next(None, false) {
        Step::Take(route) => route.nous,
        _ => panic!("nothing is taken"),
    }
}

/// An epic's nous goes by the list the epic read as it started, whatever is fetched while it
/// runs; one held to a cost waits for a fresh list first.
#[tokio::test]
async fn a_nous_goes_by_the_list_its_epic_read() {
    let root = tempfile::tempdir().unwrap();
    let root = root.path().canonicalize().unwrap();
    let places = machine(&root).await;
    std::fs::write(root.join("source.json"), list(1, 9)).unwrap();
    let shelf = Arc::new(Shelf::new(&places, Drivers::own(), Workers::none()));
    assert!(shelf.prices.fetched().await);
    let duration = json!({"duration": 60});
    let first = admits(&shelf, &root, duration.clone()).await;
    assert_eq!(takes(&first), "claude/m");
    // Another file, for each is read once an hour at most.
    std::fs::write(root.join("newer.json"), list(9, 1)).unwrap();
    reads_from(&places, &root.join("newer.json"));
    assert!(shelf.prices.fetched().await);
    assert_eq!(takes(&first), "claude/m");
    let next = admits(&shelf, &root, duration).await;
    assert_eq!(takes(&next), "codex/n");

    // Kept long ago, and what the source says now is another matter.
    let kept = std::fs::File::options()
        .write(true)
        .open(places.prices_json());
    let long_ago = SystemTime::now() - Duration::from_secs(3 * 24 * 3600);
    kept.unwrap().set_modified(long_ago).unwrap();
    std::fs::write(root.join("newer.json"), list(1, 9)).unwrap();
    let shelf = Arc::new(Shelf::new(&places, Drivers::own(), Workers::none()));
    let held = admits(&shelf, &root, json!({"cost": 5.0})).await;
    assert_eq!(takes(&held), "claude/m");
}
