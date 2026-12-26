//! Route and TCP listener address grammar matching `hmz.reach.routes`.

use std::net::IpAddr;

use url::Url;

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

    pub fn parse(raw: &str) -> Result<Self, String> {
        let s = raw.trim();
        if s.is_empty() {
            return Err("empty route".into());
        }
        if s == "p2p" {
            return Ok(Route::P2p);
        }
        if s == "unix:" {
            return Ok(Route::Unix { path: None });
        }
        if let Some(rest) = s.strip_prefix("unix:") {
            if !rest.starts_with('/') {
                return Err(format!("{raw} is not a route: unix: path must be absolute"));
            }
            return Ok(Route::Unix {
                path: Some(rest.to_owned()),
            });
        }
        if s == "wsl" {
            return Ok(Route::Wsl { distro: None });
        }
        if let Some(rest) = s.strip_prefix("wsl:") {
            if rest.is_empty() || rest.contains('/') || rest.chars().any(char::is_whitespace) {
                return Err(format!("{raw} is not a route."));
            }
            return Ok(Route::Wsl {
                distro: Some(rest.to_owned()),
            });
        }
        if let Some(rest) = s.strip_prefix("tcp://") {
            let (host, port) =
                parse_host_port(rest, false).map_err(|e| format!("{raw} is not a route: {e}"))?;
            return Ok(Route::Tcp { host, port });
        }
        if s.starts_with("ssh://") {
            let url = Url::parse(s).map_err(|_| format!("{raw} is not a route."))?;
            if url.scheme() != "ssh" || (url.path() != "" && url.path() != "/") {
                return Err(format!("{raw} is not a route."));
            }
            let host = url
                .host_str()
                .ok_or_else(|| format!("{raw} is not a route."))?
                .trim_matches(|c| c == '[' || c == ']')
                .to_owned();
            if host.is_empty() {
                return Err(format!("{raw} is not a route."));
            }
            // As `ssh` is to read it: `%2D` is a `-` too.
            let decode = |part: &str| decoded(part).ok_or_else(|| format!("{raw} is not a route."));
            let (host, user) = (decode(&host)?, decode(url.username())?);
            let user = (!user.is_empty()).then_some(user);
            let port = url.port();
            let options = url
                .query_pairs()
                .map(|(k, v)| (k.into_owned(), v.into_owned()))
                .collect();
            return Ok(Route::Ssh {
                user,
                host,
                port,
                options,
            });
        }
        Err(format!("{raw} is not a route."))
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

/// Percent-decoded, where it is UTF-8 then.
fn decoded(said: &str) -> Option<String> {
    let mut out = Vec::with_capacity(said.len());
    let mut from = said.bytes();
    while let Some(one) = from.next() {
        if one == b'%' {
            let mut digit = || char::from(from.next()?).to_digit(16);
            let (high, low) = (digit()?, digit()?);
            out.push(u8::try_from(high << 4 | low).ok()?);
        } else {
            out.push(one);
        }
    }
    String::from_utf8(out).ok()
}

/// Parses `<addr>:<port>` for `hmz-connector tcp` (port 0 allowed) or `tcp://` route (port 1..=65535).
pub fn parse_host_port(raw: &str, allow_zero: bool) -> Result<(String, u16), String> {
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
    let port: u16 = port_str
        .parse()
        .map_err(|_| format!("{raw} has an invalid port."))?;
    if !allow_zero && port == 0 {
        return Err(format!("{raw} port must be 1..=65535."));
    }
    Ok((host, port))
}

pub fn format_tcp_route(host: &str, port: u16) -> String {
    if host.contains(':') && !host.starts_with('[') {
        format!("tcp://[{host}]:{port}")
    } else {
        format!("tcp://{host}:{port}")
    }
}
