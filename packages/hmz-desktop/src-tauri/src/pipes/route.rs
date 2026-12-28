//! Routes, as the page names a carrier to a daemon: the grammar a route is written in, read
//! into what opens each.

/// An ssh route's host and what `ssh` is told to reach it with, percent-decoded.
#[derive(Clone, Debug, Default, PartialEq)]
pub struct Ssh {
    pub user: Option<String>,
    pub host: String,
    pub port: Option<u16>,
    pub identity: Option<String>,
    pub jump: Option<String>,
    /// Each `<Keyword>=<value>`, in the order given.
    pub options: Vec<String>,
}

/// One route, read.
#[derive(Clone, Debug, PartialEq)]
pub enum Route {
    Unix(Option<String>),
    Ssh(Ssh),
    Wsl(Option<String>),
    /// The host, an IPv6 one without its brackets, and the port.
    Tcp(String, u16),
    P2p,
}

impl Route {
    /// Reads a route, or says that it is none.
    pub fn parse(route: &str) -> Result<Route, String> {
        read(route).ok_or_else(|| format!("{route} is not a route."))
    }

    /// Whether reaching its end already proves the client is the daemon's user.
    pub fn trusted(&self) -> bool {
        matches!(self, Route::Unix(_) | Route::Ssh(_) | Route::Wsl(_))
    }

    /// Whether the app opens it here: `unix` on macOS, `wsl` on
    /// Windows, and `tcp`, `p2p` and `ssh` on both -- an `ssh` one only where `ssh` reads its
    /// destination as one destination.
    pub fn offered(&self) -> bool {
        match self {
            Route::Unix(_) => cfg!(not(windows)),
            Route::Wsl(_) => cfg!(windows),
            Route::Ssh(ssh) => {
                let first = ssh.user.as_ref().unwrap_or(&ssh.host);
                let said = |part: &str| !part.contains([' ', '\t', '\r', '\n', '\0']);
                !first.starts_with('-') && said(first) && said(&ssh.host)
            }
            Route::Tcp(..) | Route::P2p => true,
        }
    }
}

fn read(route: &str) -> Option<Route> {
    if route == "p2p" {
        return Some(Route::P2p);
    }
    if let Some(path) = route.strip_prefix("unix:") {
        let ok =
            path.is_empty() || path.starts_with('/') && chars(path, |c| unreserved(c) || c == b'/');
        return ok.then(|| Route::Unix((!path.is_empty()).then(|| path.to_owned())));
    }
    if let Some(rest) = route.strip_prefix("ssh://") {
        return ssh(rest).map(Route::Ssh);
    }
    if let Some(rest) = route.strip_prefix("wsl") {
        return match rest.strip_prefix(':') {
            None if rest.is_empty() => Some(Route::Wsl(None)),
            Some(distro) if !distro.is_empty() && chars(distro, unreserved) => {
                Some(Route::Wsl(Some(decoded(distro)?)))
            }
            _ => None,
        };
    }
    let (host, port) = authority(route.strip_prefix("tcp://")?)?;
    Some(Route::Tcp(host, port?))
}

fn ssh(rest: &str) -> Option<Ssh> {
    let (authority, query) = match rest.split_once('?') {
        Some((authority, query)) => (authority, Some(query)),
        None => (rest, None),
    };
    let (user, hostport) = match authority.rsplit_once('@') {
        Some((user, hostport)) => {
            let ok = chars(user, |c| unreserved(c) || sub_delim(c) || c == b':');
            (Some(decoded(user).filter(|_| ok)?), hostport)
        }
        None => (None, authority),
    };
    let (host, port) = self::authority(hostport)?;
    let mut ssh = Ssh {
        user,
        host,
        port,
        ..Ssh::default()
    };
    for param in query.map(|query| query.split('&')).into_iter().flatten() {
        let (key, value) = param.split_once('=')?;
        if value.is_empty() || !chars(value, |c| unreserved(c) || c == b'=') {
            return None;
        }
        let value = decoded(value)?;
        match key {
            "identity" => ssh.identity = Some(value),
            "jump" => ssh.jump = Some(value),
            "option" => ssh.options.push(value),
            _ => return None,
        }
    }
    Some(ssh)
}

/// `host [":" port]`: the host, an IPv6 one without its brackets, and the port where one is
/// given.
fn authority(hostport: &str) -> Option<(String, Option<u16>)> {
    let (host, port) = if let Some(literal) = hostport.strip_prefix('[') {
        let (inside, after) = literal.split_once(']')?;
        if inside.is_empty() || !chars(inside, |c| unreserved(c) || sub_delim(c) || c == b':') {
            return None;
        }
        let port = match after {
            "" => None,
            _ => Some(after.strip_prefix(':')?),
        };
        (inside, port)
    } else {
        let (host, port) = match hostport.rsplit_once(':') {
            Some((host, port)) => (host, Some(port)),
            None => (hostport, None),
        };
        if host.is_empty() || !chars(host, |c| unreserved(c) || sub_delim(c)) {
            return None;
        }
        (host, port)
    };
    let port = match port {
        Some(port) if port.bytes().all(|c| c.is_ascii_digit()) => {
            Some(port.parse().ok().filter(|&port| port != 0)?)
        }
        Some(_) => return None,
        None => None,
    };
    Some((decoded(host)?, port))
}

/// Whether every byte of `text` is allowed, a `%` only where two hex digits follow it.
fn chars(text: &str, allowed: impl Fn(u8) -> bool) -> bool {
    let bytes = text.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            if !bytes
                .get(i + 1..i + 3)
                .is_some_and(|hex| hex.iter().all(u8::is_ascii_hexdigit))
            {
                return false;
            }
            i += 3;
        } else if allowed(bytes[i]) {
            i += 1;
        } else {
            return false;
        }
    }
    true
}

/// Percent-decoded, where it is UTF-8 then.
fn decoded(text: &str) -> Option<String> {
    let mut out = Vec::with_capacity(text.len());
    let bytes = text.as_bytes();
    let mut i = 0;
    while i < bytes.len() {
        if bytes[i] == b'%' {
            let hex = std::str::from_utf8(bytes.get(i + 1..i + 3)?).ok()?;
            out.push(u8::from_str_radix(hex, 16).ok()?);
            i += 3;
        } else {
            out.push(bytes[i]);
            i += 1;
        }
    }
    String::from_utf8(out).ok()
}

fn unreserved(c: u8) -> bool {
    c.is_ascii_alphanumeric() || b"-._~".contains(&c)
}

fn sub_delim(c: u8) -> bool {
    b"!$&'()*+,;=".contains(&c)
}
