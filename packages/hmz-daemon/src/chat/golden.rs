//! What the Python daemon said of many lines, titles, figures and environments, met here:
//! `golden.json` holds its own answers.

use std::path::Path;

use crate::wire::harness::NativeCommand;
use serde_json::Value;

use super::figures::{lasting, money, thousands};
use super::titling::titled;
use super::{Kind, env_spec, resolve};
use crate::places::Places;
use crate::plugins::{self, load_manifest};

fn table(name: &str) -> Vec<Value> {
    let all: Value = serde_json::from_str(include_str!("golden.json")).unwrap();
    all[name].as_array().unwrap().clone()
}

fn text(one: &Value) -> &str {
    one.as_str().unwrap()
}

#[test]
fn figures_and_titles_are_said_alike() {
    for one in table("figures") {
        let of = one[0].as_f64().unwrap();
        let said = [money(of), thousands(of), lasting(of)];
        assert_eq!(
            said.map(Value::from).as_slice(),
            &one.as_array().unwrap()[1..],
            "{of}"
        );
    }
    for one in table("titled") {
        assert_eq!(titled(text(&one[0])), text(&one[1]), "{:?}", one[0]);
    }
}

#[test]
fn lines_are_read_alike() {
    for one in table("lines") {
        let catalog: Vec<NativeCommand> = serde_json::from_value(one[1].clone()).unwrap();
        let flows: Vec<&str> = one[2].as_array().unwrap().iter().map(text).collect();
        let listed = one[4].as_bool().unwrap();
        let read = resolve(text(&one[0]), &catalog, &flows, text(&one[3]), listed);
        let (kind, why) = match read.kind {
            Kind::Reserved => ("reserved", String::new()),
            Kind::Flow => ("flow", String::new()),
            Kind::Native(_) => ("native", String::new()),
            Kind::Refused(why) => ("refused", why),
            Kind::Prose => ("prose", String::new()),
        };
        let said = [kind, &read.name, &read.rest, &why].map(Value::from);
        assert_eq!(said.as_slice(), &one.as_array().unwrap()[5..], "{one}");
    }
}

#[test]
fn environments_are_read_alike() {
    let root = tempfile::tempdir().unwrap();
    let places = Places::under(root.path());
    std::fs::create_dir_all(&places.config).unwrap();
    let own = Path::new(env!("CARGO_MANIFEST_DIR")).join("../hmz-drivers");
    for one in std::fs::read_dir(own).unwrap().flatten() {
        let manifest = one.path().join("hmz.toml");
        if load_manifest(&one.path(), plugins::Kind::Env).is_ok() {
            let at = places.envdrivers_dir().join(one.file_name());
            std::fs::create_dir_all(&at).unwrap();
            std::fs::copy(manifest, at.join("hmz.toml")).unwrap();
        }
    }
    let settings = &table("settings")[0];
    std::fs::write(places.settings_toml(), text(settings)).unwrap();
    for one in table("envs") {
        let (said, why) = match env_spec(&places, Some(&one[0])) {
            Ok(said) => (said.into(), Value::Null),
            Err(why) => (Value::Null, why.into()),
        };
        assert_eq!((&said, &why), (&one[1], &one[2]), "{:?}", one[0]);
    }
}
