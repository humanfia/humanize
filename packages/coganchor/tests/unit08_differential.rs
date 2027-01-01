//! The router answers every case of `fixtures/unit08_router.json`: a router's settings, the
//! platform its target says (`""` for none yet), and what each path and each text comes to.
//!
//! The file was recorded on 2026-11-16 of the Python router that this one took the place of.
//! Nothing writes it any more: a case is added or changed by hand. Changed so on 2027-01-01: what
//! stays here by the mirror's own root is no reason to run a program of the mirror here.

use coganchor::cog::router::{Layout, Router, RouterConfig};
use serde_json::Value;

#[path = "common/alone.rs"]
mod alone;

fn strings(value: &Value) -> Vec<String> {
    value
        .as_array()
        .map(|all| {
            all.iter()
                .map(|one| one.as_str().unwrap().to_owned())
                .collect()
        })
        .unwrap_or_default()
}

fn pairs(value: &Value) -> Vec<(String, String)> {
    value
        .as_array()
        .map(|all| {
            all.iter()
                .map(|one| {
                    (
                        one[0].as_str().unwrap().to_owned(),
                        one[1].as_str().unwrap().to_owned(),
                    )
                })
                .collect()
        })
        .unwrap_or_default()
}

fn build(config: &Value, platform: &str) -> Router {
    let layouts = config["layouts"]
        .as_array()
        .unwrap()
        .iter()
        .map(|one| Layout::create(one[0].as_str().unwrap(), one[1].as_str()))
        .collect();
    let router = Router::new(RouterConfig {
        layouts,
        aliases: pairs(&config["aliases"]),
        local_paths: strings(&config["local_paths"]),
        local_programs: strings(&config["local_programs"]),
        redirects: pairs(&config["redirects"]),
        ..RouterConfig::default()
    });
    router.learn_platform(platform);
    router
}

#[test]
fn every_case_is_answered_as_python_answered_it() {
    let text = include_str!("fixtures/unit08_router.json");
    let cases: Vec<Value> = serde_json::from_str(text).unwrap();
    let mut checked = 0;
    for case in &cases {
        let platform = case["platform"].as_str().unwrap();
        let router = build(&case["config"], platform);
        let at = format!("{} on {platform:?}", case["config"]);
        assert_eq!(router.settles(), case["settles"].as_bool().unwrap(), "{at}");
        for (path, said) in case["paths"].as_object().unwrap() {
            assert_eq!(
                router.canonical(path),
                said["canonical"].as_str().unwrap(),
                "canonical {path} under {at}"
            );
            assert_eq!(
                router.to_virtual(path).as_deref(),
                said["virtual"].as_str(),
                "virtual {path} under {at}"
            );
            assert_eq!(
                router.runs_locally(path),
                said["runs_locally"].as_bool().unwrap(),
                "runs_locally {path} under {at}"
            );
            assert_eq!(
                router.swap(path).as_deref(),
                said["swap"].as_str(),
                "swap {path} under {at}"
            );
            checked += 1;
        }
        for (text, said) in case["texts"].as_object().unwrap() {
            assert_eq!(
                router.rewrite(text),
                said.as_str().unwrap(),
                "rewrite {text:?} under {at}"
            );
        }
    }
    assert!(checked > 1000);
}

/// What stays here around a mirror says nothing of what is in it, for a program as for a path: of a
/// mirror's own, only what is named by its whole path, or is below a directory named within it.
#[test]
fn a_program_in_a_mirror_is_local_only_by_what_is_named_within_it() {
    let layouts = serde_json::json!([["/data/proj", "/data/proj"]]);
    for (local, path, is_local) in [
        ("/data", "/data/proj/tools/x", false),
        ("/data", "/data/proj/.venv/bin/python", false),
        ("/data/proj", "/data/proj/tools/x", false),
        // Elsewhere in that directory.
        ("/data", "/data/bin/x", true),
        ("/data", "/data/project/x", true),
        // A directory below the mirror's root, and a CLI that is installed in the work.
        ("/data/proj/.cli", "/data/proj/.cli/bin/x", true),
        ("/data/proj/.cli", "/data/proj/.client/x", false),
        ("/data/proj/bin/cli", "/data/proj/bin/cli", true),
        ("/data/proj/bin/cli", "/data/proj/bin/other", false),
    ] {
        let config = serde_json::json!({"layouts": layouts, "local_programs": [local]});
        let router = build(&config, "linux");
        assert_eq!(router.runs_locally(path), is_local, "{path} by {local}");
    }
}
