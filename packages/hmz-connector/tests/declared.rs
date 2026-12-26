//! Every public host built into the connector is one `protocol/connector` declares, and the other
//! way round: whoever allows outbound traffic by the contract allows all of it and nothing more.

use std::collections::BTreeSet;

use hmz_connector::net::p2p::STUN;
use hmz_connector::p2p::{ipns, mainline, mqtt, nostr, webtorrent};
use reqwest::Url;

const EFFECTS: &str = include_str!("../../../protocol/connector/effects.yaml");
const ASYNCAPI: &str = include_str!("../../../protocol/connector/asyncapi.yaml");

/// What of a text is between two marks in it.
fn between<'a>(said: &'a str, from: &str, to: &str) -> &'a str {
    let (_, rest) = said.split_once(from).expect(from);
    rest.split_once(to).expect(to).0
}

/// The hosts one paragraph of the AsyncAPI document names, in its order.
fn named(from: &str, to: &str) -> Vec<&'static str> {
    let words = between(ASYNCAPI, from, to).split_whitespace();
    let words = words.map(|one| one.trim_matches(['(', ')', ',', ';', '.']));
    words
        .filter(|one| one.contains('.') && one.contains(':'))
        .collect()
}

fn with_port(url: &str) -> String {
    let url = Url::parse(url).unwrap();
    let port = url.port_or_known_default().unwrap();
    let path = url.path().trim_end_matches('/');
    format!(
        "{}://{}:{port}{path}",
        url.scheme(),
        url.host_str().unwrap()
    )
}

fn at(hosts: &[(&str, u16)]) -> Vec<String> {
    let hosts = hosts.iter();
    hosts.map(|(host, port)| format!("{host}:{port}")).collect()
}

/// OOS-003; effects.yaml, network.outbound: the hosts of every medium and of STUN are exactly the
/// fixed ones there.
#[test]
fn every_public_host_is_a_declared_one() {
    let declared = between(EFFECTS, "\n  outbound:\n", "\n  listen:\n").lines();
    let declared = declared.map(|line| {
        let entry = line.trim().strip_prefix("- ").expect(line);
        let entry = entry.split("  #").next().unwrap();
        entry.trim_matches('"').to_owned()
    });
    let declared: BTreeSet<String> = declared.filter(|one| !one.contains('{')).collect();
    let mut built: Vec<String> = Vec::new();
    built.extend(STUN.iter().map(|one| one.replacen(':', "://", 1)));
    built.extend(at(mqtt::BROKERS).iter().map(|one| format!("mqtts://{one}")));
    built.extend(
        at(mainline::BOOTSTRAP)
            .iter()
            .map(|one| format!("udp://{one}")),
    );
    built.push(with_port(ipns::ROUTER));
    built.extend(webtorrent::TRACKERS.iter().map(|one| with_port(one)));
    built.extend(nostr::RELAYS.iter().map(|one| with_port(one)));
    assert_eq!(built.iter().cloned().collect::<BTreeSet<_>>(), declared);
    assert_eq!(built.len(), declared.len(), "none twice");
}

/// asyncapi.yaml, servers.p2p: each medium is met at the hosts it is described with, in that order.
#[test]
fn every_medium_is_met_where_it_is_described() {
    assert_eq!(named("- `mqtt` ", "- `mainline`"), at(mqtt::BROKERS));
    assert_eq!(named("- `ipfs` ", "- `webtorrent`"), [ipns::ROUTER]);
    assert_eq!(named("- `webtorrent` ", "- `nostr`"), webtorrent::TRACKERS);
    assert_eq!(named("- `nostr` ", "Built-in STUN:"), nostr::RELAYS);
    let stun = STUN.iter().map(|one| &one["stun:".len()..]);
    let stun: Vec<&str> = stun.collect();
    assert_eq!(named("Built-in STUN: ", " plus the setting"), stun);
}
