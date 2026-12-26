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
    registered(&String::from_utf8(ran.stdout).ok()?)
}

/// The id in what a Mac's registry says of its platform.
#[cfg(any(test, target_os = "macos"))]
fn registered(said: &str) -> Option<String> {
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
    let host = nix::unistd::gethostname().unwrap_or_default();
    called(own(), &host.to_string_lossy())
}

fn called(own: Option<String>, host: &str) -> String {
    let own = own.filter(|one| !one.is_empty() && !one.contains('/'));
    own.unwrap_or_else(|| host.split('.').next().unwrap_or("").to_owned())
}

#[cfg(test)]
mod tests {
    use super::*;

    /// effects.yaml: her conversations are kept by machine, a Mac by what its registry says it is.
    #[test]
    fn a_mac_is_known_by_its_platform_uuid() {
        let said = "+-o J314sAP  <class IOPlatformExpertDevice, id 0x10000024f>\n    {\n      \
                    \"IOPlatformSerialNumber\" = \"C02XX\"\n      \"IOPlatformUUID\" = \
                    \"4F1C9E8A-0B7D-5C3E-9A21-6D0E5F2B7C11\"\n      \"manufacturer\" = <41>\n    }\n";
        let id = "4F1C9E8A-0B7D-5C3E-9A21-6D0E5F2B7C11";
        assert_eq!(registered(said).as_deref(), Some(id));
        assert_eq!(called(registered(said), "mac.local"), id);
        for said in ["", "\"IOPlatformUUID\"", "\"IOPlatformUUID\" = <00>"] {
            assert_eq!(registered(said), None, "{said}");
        }
    }

    /// effects.yaml: one that says no id of its own, or none a directory can be called, is known by
    /// its host name up to the first dot.
    #[test]
    fn a_machine_that_cannot_say_is_known_by_its_host() {
        for own in [None, Some(""), Some("../elsewhere")] {
            let own = own.map(ToOwned::to_owned);
            assert_eq!(called(own.clone(), "box.example.com"), "box");
            assert_eq!(called(own, "box"), "box");
        }
        assert_eq!(called(Some("0a1b".to_owned()), "box"), "0a1b");
    }
}
