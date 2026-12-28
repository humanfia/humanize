//! The host of a URL, refused as Python's `urlsplit` refuses one, and how it may be reached.

use unicode_normalization::UnicodeNormalization;

use super::names::{plain, quoted};

/// Refuses the host of the URL `said`, where it can be none.
pub fn checked(host: &str, said: &str) -> Result<(), String> {
    bracketed(host)?;
    folded(host).map_err(|()| {
        // Up to its path, as a key that was not escaped may hold what ends a host.
        let signed = said.split_once("//").map_or("", |(_, rest)| rest);
        let signed = plain(&format!("//{}", signed.split('/').next().unwrap_or("")));
        let host = signed[2..].split(['?', '#']).next().unwrap_or("");
        format!("netloc '{host}' contains invalid characters under NFKC normalization")
    })
}

/// Refuses a scheme by which what is fetched, which is code that is then run, may be another's by
/// the time it is here.
pub fn protects(scheme: &str) -> Result<(), String> {
    match scheme {
        "http" | "git" => Err(format!(
            "git+{scheme} is refused, as nothing protects it on the way: git+https, git+ssh or \
             git+file"
        )),
        _ => Ok(()),
    }
}

/// Refuses a host whose brackets hold no IPv6 address.
fn bracketed(host: &str) -> Result<(), String> {
    const INVALID: &str = "Invalid IPv6 URL";
    if !host.contains(['[', ']']) {
        return Ok(());
    }
    if !(host.contains('[') && host.contains(']')) {
        return Err(INVALID.to_owned());
    }
    let address = host.rsplit_once('@').map_or(host, |(_, address)| address);
    let inside = match address.split_once('[') {
        Some((before, _)) if !before.is_empty() => return Err(INVALID.to_owned()),
        Some((_, rest)) => match rest.split_once(']') {
            Some((_, port)) if !port.is_empty() && !port.starts_with(':') => {
                return Err(INVALID.to_owned());
            }
            Some((inside, _)) => inside,
            None => rest,
        },
        None => address.split(':').next().unwrap_or(""),
    };
    if let Some(future) = inside.strip_prefix('v') {
        let read = future.split_once('.');
        let is_hex = |one: &str| !one.is_empty() && one.bytes().all(|one| one.is_ascii_hexdigit());
        return match read {
            Some((version, rest)) if is_hex(version) && !rest.is_empty() => Ok(()),
            _ => Err("IPvFuture address is invalid".to_owned()),
        };
    }
    // Python takes a scope after a `%`, which its address has as well.
    let (address, scope) = match inside.split_once('%') {
        Some((address, scope)) => (address, Some(scope)),
        None => (inside, None),
    };
    if scope.is_none() && address.parse::<std::net::Ipv4Addr>().is_ok() {
        return Err("An IPv4 address cannot be in brackets".to_owned());
    }
    let scoped = scope.is_none_or(|one| !one.is_empty() && !one.contains('%'));
    if scoped && address.parse::<std::net::Ipv6Addr>().is_ok() {
        return Ok(());
    }
    Err(format!(
        "{} does not appear to be an IPv4 or IPv6 address",
        quoted(&plain(inside))
    ))
}

/// Refuses a host that comes to hold a delimiter once its look-alikes are folded.
fn folded(host: &str) -> Result<(), ()> {
    if host.is_ascii() {
        return Ok(());
    }
    let bare: String = host
        .chars()
        .filter(|one| !matches!(one, '@' | ':' | '#' | '?'))
        .collect();
    let folded: String = bare.nfkc().collect();
    if folded != bare && folded.contains(['/', '?', '#', '@', ':']) {
        return Err(());
    }
    Ok(())
}
