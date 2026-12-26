//! Route and TCP listener address grammar, as `protocol/daemon/asyncapi.yaml` states it.

use std::net::{IpAddr, Ipv6Addr};

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Route {
    Unix {
        path: Option<String>,
    },
    Tcp {
        host: String,
        port: u16,
    },
    Ssh {
        user: Option<String>,
        host: String,
        port: Option<u16>,
        /// Each parameter as the ssh option it stands for, in the order given.
        options: Vec<(String, String)>,
    },
    Wsl {
        distro: Option<String>,
    },
    P2p,
}

impl Route {
    pub fn trusted(&self) -> bool {
        matches!(
            self,
            Route::Unix { .. } | Route::Ssh { .. } | Route::Wsl { .. }
        )
    }

    /// Reads a route, its parts percent-decoded, or says that it is none.
    pub fn parse(raw: &str) -> Result<Self, String> {
        read(raw).ok_or_else(|| format!("{raw} is not a route."))
    }
}

/// What `ssh` is told to reach, or `None` where it would read that as an option of its own or as
/// more than one word. Asked of what is decoded: `%2D` is a `-` too.
pub fn destination(user: Option<&str>, host: &str) -> Option<String> {
    let said = match user {
        Some(user) => format!("{user}@{host}"),
        None => host.to_owned(),
    };
    let misread = said.starts_with('-') || said.contains(|c: char| c.is_whitespace() || c == '\0');
    (!misread).then_some(said)
}

fn read(raw: &str) -> Option<Route> {
    if raw == "p2p" {
        return Some(Route::P2p);
    }
    if let Some(path) = raw.strip_prefix("unix:") {
        if path.is_empty() {
            return Some(Route::Unix { path: None });
        }
        let path = path.starts_with('/').then(|| decoded(path, "/"))??;
        return Some(Route::Unix { path: Some(path) });
    }
    if raw == "wsl" {
        return Some(Route::Wsl { distro: None });
    }
    if let Some(distro) = raw.strip_prefix("wsl:") {
        let distro = decoded(distro, "").filter(|one| !one.is_empty())?;
        return Some(Route::Wsl {
            distro: Some(distro),
        });
    }
    if let Some(rest) = raw.strip_prefix("tcp://") {
        let (host, port) = authority(rest)?;
        return Some(Route::Tcp { host, port: port? });
    }
    let rest = raw.strip_prefix("ssh://")?;
    let (rest, params) = match rest.split_once('?') {
        Some((rest, params)) => (rest, Some(params)),
        None => (rest, None),
    };
    let (user, rest) = match rest.split_once('@') {
        Some((user, rest)) => (decoded(user, "!$&'()*+,;=:")?, rest),
        None => (String::new(), rest),
    };
    let (host, port) = authority(rest)?;
    let params = params.map(|all| all.split('&')).into_iter().flatten();
    Some(Route::Ssh {
        user: (!user.is_empty()).then_some(user),
        host,
        port,
        options: params.map(option).collect::<Option<_>>()?,
    })
}

/// The ssh option a parameter of an `ssh` route stands for.
fn option(param: &str) -> Option<(String, String)> {
    let (name, value) = param.split_once('=')?;
    let value = decoded(value, "=")?;
    let (keyword, value) = match name {
        "identity" => ("IdentityFile", value.as_str()),
        "jump" => ("ProxyJump", value.as_str()),
        "option" => value.split_once('=')?,
        _ => return None,
    };
    let named = keyword.starts_with(|c: char| c.is_ascii_alphabetic())
        && keyword.bytes().all(|c| c.is_ascii_alphanumeric());
    // ssh reads a value as a line of its configuration: a second line would be another option.
    let said = !value.is_empty() && !value.contains(['\n', '\r', '\0', '"']);
    (named && said).then(|| (keyword.to_owned(), value.to_owned()))
}

/// `host [":" port]`: the host, an IPv6 one without its brackets, and the port where one is given.
fn authority(said: &str) -> Option<(String, Option<u16>)> {
    let (host, after) = match said.strip_prefix('[') {
        Some(rest) => {
            let (inside, after) = rest.split_once(']')?;
            inside.parse::<Ipv6Addr>().ok()?;
            (inside.to_owned(), after)
        }
        None => {
            let (host, after) = said.split_at(said.find(':').unwrap_or(said.len()));
            let host = decoded(host, "!$&'()*+,;=")?;
            (Some(host).filter(|one| !one.is_empty())?, after)
        }
    };
    if after.is_empty() {
        return Some((host, None));
    }
    let port = port(after.strip_prefix(':')?).filter(|one| *one != 0)?;
    Some((host, Some(port)))
}

/// Digits alone, which `parse` does not ask for.
fn port(said: &str) -> Option<u16> {
    let digits = said.bytes().all(|c| c.is_ascii_digit());
    digits.then(|| said.parse().ok())?
}

/// Percent-decoded, where it is made of unreserved characters, those of `also` and `%XX`, and is
/// UTF-8 then.
fn decoded(said: &str, also: &str) -> Option<String> {
    let mut out = Vec::with_capacity(said.len());
    let mut from = said.bytes();
    while let Some(one) = from.next() {
        if one == b'%' {
            let mut digit = || char::from(from.next()?).to_digit(16);
            let (high, low) = (digit()?, digit()?);
            out.push(u8::try_from(high << 4 | low).ok()?);
        } else if one.is_ascii_alphanumeric()
            || b"-._~".contains(&one)
            || also.as_bytes().contains(&one)
        {
            out.push(one);
        } else {
            return None;
        }
    }
    String::from_utf8(out).ok()
}

/// Parses the `<addr>:<port>` that `hmz-connector tcp` listens on, port 0 being any free one.
pub fn parse_host_port(raw: &str) -> Result<(String, u16), String> {
    if raw.starts_with("tcp://") {
        return Err(format!(
            "{raw} is not an <addr>:<port> address (omit tcp://)."
        ));
    }
    if raw.contains('/') || raw.chars().any(char::is_whitespace) {
        return Err(format!("{raw} is not a valid <addr>:<port> address."));
    }
    let (host, port_str) = if let Some(rest) = raw.strip_prefix('[') {
        let (h, after) = rest
            .split_once("]:")
            .ok_or_else(|| format!("{raw} is not a valid <addr>:<port> address."))?;
        let _: IpAddr = h
            .parse()
            .map_err(|_| format!("{raw} is not a valid IPv6 address."))?;
        (h.to_owned(), after)
    } else {
        let (h, p) = raw
            .rsplit_once(':')
            .ok_or_else(|| format!("{raw} is not a valid <addr>:<port> address."))?;
        if h.is_empty() || h.contains(':') {
            return Err(format!("{raw} is not a valid <addr>:<port> address."));
        }
        (h.to_owned(), p)
    };
    let port = port(port_str).ok_or_else(|| format!("{raw} has an invalid port."))?;
    Ok((host, port))
}

pub fn format_tcp_route(host: &str, port: u16) -> String {
    if host.contains(':') && !host.starts_with('[') {
        format!("tcp://[{host}]:{port}")
    } else {
        format!("tcp://{host}:{port}")
    }
}
