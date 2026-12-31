//! The hosts a CLI reaches though its session has no network: its model and its sign-in, wherever
//! its account has them. Those of a cloud, which no address says, its driver names as it starts it
//! (`needs.hosts` of `process.start`).

use std::collections::BTreeMap;

use crate::wire::harness::Profile;

/// How a variable ends that says where a model or a sign-in is.
const ROUTES: [&str; 6] = ["_URL", "_BASE", "_HOST", "_ENDPOINT", "_ORIGIN", "_ISSUER"];
/// Those that say where a search is, which nothing without a network is to reach.
const SEARCHES: [&str; 4] = [
    "KIMI_SEARCH_BASE_URL",
    "MOONSHOT_SEARCH_BASE_URL",
    "STENCIL_SEARCH_URL",
    "STENCIL_SPOTLIGHT_URL",
];

/// The host a variable names, as an address or by itself, with the port where it names one.
fn place(said: &str) -> Option<String> {
    let said = said.trim();
    let rest = said.split_once("://").map_or(said, |one| one.1);
    let named = rest.split(['/', '?', '#']).next()?;
    let named = named.rsplit_once('@').map_or(named, |one| one.1);
    let (host, port) = match named.strip_prefix('[') {
        Some(rest) => {
            let (host, port) = rest.split_once(']')?;
            host.parse::<std::net::Ipv6Addr>().ok()?;
            (format!("[{host}]"), port.strip_prefix(':'))
        }
        None => match named.split_once(':') {
            Some((host, port)) => (host.to_owned(), Some(port)),
            None => (named.to_owned(), None),
        },
    };
    let host = host.trim_end_matches('.').to_lowercase();
    let odd = |one: char| one.is_whitespace() || one.is_control();
    if host.is_empty() || host.contains(odd) {
        return None;
    }
    match port.filter(|one| !one.is_empty()) {
        Some(port) => Some(format!("{host}:{}", port.parse::<u16>().ok()?)),
        // A host alone, which is spelled without the brackets.
        None => Some(host.trim_matches(['[', ']']).to_owned()),
    }
}

/// Each host of a CLI started with this environment: a name, `*.<name>`, or either with a port.
pub fn reached(profile: &Profile, env: &BTreeMap<String, String>) -> Vec<String> {
    let said = |name: &str| env.get(name).map_or("", String::as_str);
    let ambient = profile.ambient.as_deref().unwrap_or_default();
    let routes = ambient
        .iter()
        .map(String::as_str)
        .filter(|name| ROUTES.iter().any(|end| name.ends_with(end)) && !SEARCHES.contains(name));
    let routes = profile.endpoint.as_deref().into_iter().chain(routes);
    let mut hosts = profile.hosts.clone().unwrap_or_default();
    for one in routes.filter_map(|name| place(said(name))) {
        if !hosts.contains(&one) {
            hosts.push(one);
        }
    }
    hosts
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_variable_names_a_host_or_nothing() {
        for (said, host) in [
            ("https://Gateway.test/v1", Some("gateway.test")),
            ("https://one:two@a.test.:8443/x?y@z", Some("a.test:8443")),
            ("a.test", Some("a.test")),
            ("a.test:80", Some("a.test:80")),
            ("a.test:", Some("a.test")),
            ("http://[::1]:80/", Some("[::1]:80")),
            ("http://[::1]/", Some("::1")),
            ("", None),
            ("  ", None),
            ("https://", None),
            ("a.test:x", None),
            ("a.test:70000", None),
            ("[oops]:1", None),
        ] {
            assert_eq!(place(said).as_deref(), host, "{said:?}");
        }
    }
}
