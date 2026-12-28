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

/// The id that a Mac's registry says among all else of the machine.
#[cfg(any(target_os = "macos", test))]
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
    called(own())
}

fn called(own: Option<String>) -> String {
    let own = own.filter(|one| !one.is_empty() && !one.contains('/'));
    own.unwrap_or_else(crate::places::machine_name)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// effects.yaml: a Mac is called what its registry says it is.
    #[test]
    fn a_mac_is_called_by_its_own_id() {
        let said = concat!(
            "+-o J314cAP  <class IOPlatformExpertDevice, id 0x100000227, registered>\n",
            "    {\n",
            "      \"manufacturer\" = <\"Apple Inc.\">\n",
            "      \"IOPlatformUUID\" = \"5D3A6E0C-1B0F-5C1B-9C7E-0A4B1D2C3E4F\"\n",
            "      \"IOPlatformSerialNumber\" = \"C02XXXXXXXXX\"\n",
            "    }\n",
        );
        let id = "5D3A6E0C-1B0F-5C1B-9C7E-0A4B1D2C3E4F";
        assert_eq!(registered(said).unwrap(), id);
        assert_eq!(called(registered(said)), id);
        assert_eq!(registered("+-o Root  <class IORegistryEntry>\n"), None);
    }

    /// effects.yaml: one with no id of its own is called by its host name, which is no path.
    #[test]
    fn a_machine_of_no_id_is_called_by_its_host_name() {
        let host = nix::unistd::gethostname().unwrap();
        let host = host.to_string_lossy();
        let short = host.split('.').next().unwrap();
        for own in [None, Some(String::new()), Some("../elsewhere".to_owned())] {
            assert_eq!(called(own.clone()), short, "{own:?}");
        }
    }
}
