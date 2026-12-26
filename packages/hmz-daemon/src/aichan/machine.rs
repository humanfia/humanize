//! Which machine this is, among those that mount one home.

/// Where Linux keeps the id of the machine, written once when it was installed.
#[cfg(target_os = "linux")]
fn own() -> Option<String> {
    let said = std::fs::read_to_string("/etc/machine-id").ok()?;
    Some(said.trim().to_owned())
}

/// A Mac's own id, as its registry says it.
#[cfg(target_os = "macos")]
fn own() -> Option<String> {
    let ran = std::process::Command::new("/usr/sbin/ioreg")
        .args(["-rd1", "-c", "IOPlatformExpertDevice"])
        .output()
        .ok()
        .filter(|one| one.status.success())?;
    let said = String::from_utf8(ran.stdout).ok()?;
    let (_, said) = said.split_once("\"IOPlatformUUID\"")?;
    let (_, said) = said.split_once('"')?;
    Some(said.split_once('"')?.0.to_owned())
}

#[cfg(not(any(target_os = "linux", target_os = "macos")))]
fn own() -> Option<String> {
    None
}

/// What this machine is called: its own id, and where it has none, as in a container that was
/// given none, its host name up to its first `.`.
pub fn machine_id() -> String {
    let own = own().filter(|one| !one.is_empty() && !one.contains('/'));
    own.unwrap_or_else(|| {
        let host = nix::unistd::gethostname().unwrap_or_default();
        let host = host.to_string_lossy().into_owned();
        host.split('.').next().unwrap_or("").to_owned()
    })
}
