//! REQ-DAEMON-044: the nous of an epic balances by the prices the epic itself is counted by.

use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, SystemTime};

use serde_json::{Value, json};

use super::admission::{Admission, Grounds};
use super::parts::Shelf;
use super::stage::bench;
use crate::places::Places;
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
    places.ensure_dirs().unwrap();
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
    let source = root.join("source.json");
    let settings = format!(
        "prices = {}\n[nous.v.graph.nodes.a]\nbalance = \"cost\"\n\
         among = {{ \"claude/m\" = 1, \"codex/n\" = 1 }}\n",
        toml::Value::from(source.to_str().unwrap())
    );
    std::fs::write(places.settings_toml(), settings).unwrap();
    places
}

/// Where the first turn of an epic of an agent at `v` is taken, with that budget.
async fn first(shelf: &Arc<Shelf>, root: &Path, budget: Value) -> String {
    let grounds = Grounds {
        books: shelf.nous.clone(),
        listings: shelf.clone(),
        ..bench().grounds(&shelf.places)
    };
    let said = json!({"flow": "one", "agents": {"coder": "v"}, "budget": budget});
    let said = said.as_object().unwrap().clone();
    let admission = Admission::new(grounds, root, said).await.unwrap();
    admission.unreadable(true).await.unwrap();
    let admitted = admission.launch("", "", false).admitted;
    let prices = admitted.prices.get().cloned();
    let walk = admitted
        .nous
        .unwrap()
        .carries("v", &Picked::default(), prices);
    match walk.unwrap().next(None, false) {
        Step::Take(route) => route.nous,
        _ => panic!("nothing is taken"),
    }
}

/// An epic held to a cost waits for a fresh list, and its nous goes by that one; another's goes
/// by the list as it is kept, whatever is fetched while it runs.
#[tokio::test]
async fn a_nous_goes_by_the_list_its_epic_read() {
    let root = tempfile::tempdir().unwrap();
    let root = root.path().canonicalize().unwrap();
    let places = machine(&root).await;
    std::fs::write(root.join("source.json"), list(1, 9)).unwrap();
    let shelf = Arc::new(Shelf::new(&places));
    assert!(shelf.prices.fetched().await);
    let duration = json!({"duration": 60});
    assert_eq!(first(&shelf, &root, duration).await, "claude/m");

    // Kept long ago, and what the source says now is another matter.
    let kept = std::fs::File::options()
        .write(true)
        .open(places.prices_json());
    let long_ago = SystemTime::now() - Duration::from_secs(3 * 24 * 3600);
    kept.unwrap().set_modified(long_ago).unwrap();
    std::fs::write(root.join("source.json"), list(9, 1)).unwrap();
    let shelf = Arc::new(Shelf::new(&places));
    assert_eq!(first(&shelf, &root, json!({"cost": 5.0})).await, "codex/n");
}
