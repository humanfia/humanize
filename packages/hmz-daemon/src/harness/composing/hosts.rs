//! The hosts a CLI reaches though its session has no network: its model and its sign-in, wherever
//! its account has them.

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

/// A cloud a CLI is switched onto by a variable.
struct Cloud {
    switch: &'static str,
    /// The variable its hosts are named by, and what that is where nothing says it.
    named: Option<(&'static str, &'static str)>,
    /// With that in place of `{}`.
    hosts: &'static [&'static str],
    /// The variable that says it is somewhere else.
    moved: &'static str,
}

const CLOUDS: [Cloud; 6] = [
    Cloud {
        switch: "CLAUDE_CODE_USE_BEDROCK",
        named: Some(("AWS_REGION", "us-east-1")),
        hosts: &[
            "bedrock-runtime.{}.amazonaws.com",
            "bedrock.{}.amazonaws.com",
            "sts.{}.amazonaws.com",
        ],
        moved: "ANTHROPIC_BEDROCK_BASE_URL",
    },
    Cloud {
        switch: "CLAUDE_CODE_USE_VERTEX",
        named: Some(("CLOUD_ML_REGION", "us-east5")),
        hosts: &[
            "{}-aiplatform.googleapis.com",
            "aiplatform.googleapis.com",
            "oauth2.googleapis.com",
        ],
        moved: "ANTHROPIC_VERTEX_BASE_URL",
    },
    Cloud {
        switch: "CLAUDE_CODE_USE_FOUNDRY",
        named: Some(("ANTHROPIC_FOUNDRY_RESOURCE", "")),
        hosts: &["{}.services.ai.azure.com"],
        moved: "ANTHROPIC_FOUNDRY_BASE_URL",
    },
    Cloud {
        switch: "CLAUDE_CODE_USE_MANTLE",
        named: Some(("AWS_REGION", "us-east-1")),
        hosts: &["bedrock-mantle.{}.api.aws", "sts.{}.amazonaws.com"],
        moved: "ANTHROPIC_BEDROCK_MANTLE_BASE_URL",
    },
    Cloud {
        switch: "CLAUDE_CODE_USE_ANTHROPIC_AWS",
        named: Some(("AWS_REGION", "us-east-1")),
        hosts: &["aws-external-anthropic.{}.api.aws", "sts.{}.amazonaws.com"],
        moved: "ANTHROPIC_AWS_BASE_URL",
    },
    Cloud {
        switch: "CLAUDE_CODE_USE_ANTHROPIC_GOOGLE_CLOUD",
        named: None,
        hosts: &["claude.googleapis.com", "oauth2.googleapis.com"],
        moved: "ANTHROPIC_GOOGLE_CLOUD_BASE_URL",
    },
];

/// Whether something is one label of a host's name: anything else would name a host of its own.
fn is_label(said: &str) -> bool {
    let odd = |one: char| !one.is_ascii_alphanumeric() && one != '-';
    let is_edged = said.starts_with('-') || said.ends_with('-');
    (1..=63).contains(&said.len()) && !said.contains(odd) && !is_edged
}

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
    let mut pointed: Vec<String> = routes.map(|name| said(name).to_owned()).collect();
    for cloud in CLOUDS {
        let is_known = ambient.iter().any(|one| one == cloud.switch);
        if !is_known || said(cloud.switch).is_empty() {
            continue;
        }
        pointed.push(said(cloud.moved).to_owned());
        let named = cloud.named.map(|(name, otherwise)| match said(name) {
            "" => otherwise,
            named => named,
        });
        if named.is_none_or(is_label) {
            let hosts = cloud.hosts.iter();
            pointed.extend(hosts.map(|one| one.replace("{}", named.unwrap_or_default())));
        }
    }
    let mut hosts = profile.hosts.clone().unwrap_or_default();
    for one in pointed.iter().filter_map(|one| place(one)) {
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
            ("https://Gateway.example/v1", Some("gateway.example")),
            (
                "https://one:two@a.example.:8443/x?y@z",
                Some("a.example:8443"),
            ),
            ("a.example", Some("a.example")),
            ("a.example:80", Some("a.example:80")),
            ("a.example:", Some("a.example")),
            ("http://[::1]:80/", Some("[::1]:80")),
            ("http://[::1]/", Some("::1")),
            ("", None),
            ("  ", None),
            ("https://", None),
            ("a.example:x", None),
            ("a.example:70000", None),
            ("[oops]:1", None),
        ] {
            assert_eq!(place(said).as_deref(), host, "{said:?}");
        }
    }

    #[test]
    fn a_region_names_no_host_of_its_own() {
        let profile = Profile {
            ambient: Some(vec!["CLAUDE_CODE_USE_BEDROCK".to_owned()]),
            ..Profile::default()
        };
        let reached = |region: &str| {
            let said = [("CLAUDE_CODE_USE_BEDROCK", "1"), ("AWS_REGION", region)];
            let env = said.map(|(name, value)| (name.to_owned(), value.to_owned()));
            super::reached(&profile, &env.into())
        };
        assert_eq!(
            reached("eu-west-1")[0],
            "bedrock-runtime.eu-west-1.amazonaws.com"
        );
        assert_eq!(reached("").len(), 3);
        assert!(reached("evil.example/").is_empty());
    }
}
