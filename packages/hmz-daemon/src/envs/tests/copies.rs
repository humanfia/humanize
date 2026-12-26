use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::process::Command;

use crate::envs::machine::script;
use crate::envs::scripts::CLONE;

/// On a full disk what was copied is taken away again, and `cp` is heard: a copy of another id
/// would find less room each time, and nobody sweeps for one nobody asks for again.
#[test]
fn a_copy_there_is_no_room_for_leaves_nothing() {
    let root = tempfile::tempdir().unwrap();
    let at = |name: &str| root.path().join(name).to_str().unwrap().to_owned();
    fs::create_dir(at("source")).unwrap();
    fs::create_dir(at("bin")).unwrap();
    let full = "for into; do :; done\necho half >\"$into/half\"\n\
                echo 'cp: No space left on device' >&2\nexit 1\n";
    fs::write(at("bin/cp"), format!("#!/bin/sh\n{full}")).unwrap();
    fs::set_permissions(at("bin/cp"), fs::Permissions::from_mode(0o755)).unwrap();

    let argv = script(CLONE, &[&at("source"), &at("copies/one")]);
    let mut ran = Command::new(&argv[0]);
    let ran = ran.args(&argv[1..]);
    let ran = ran.env("PATH", format!("{}:/usr/bin:/bin", at("bin")));
    let ran = ran.output().unwrap();

    assert_eq!(ran.status.code(), Some(1));
    let said = String::from_utf8_lossy(&ran.stderr).into_owned();
    assert_eq!(said, "cp: No space left on device\n");
    assert_eq!(fs::read_dir(at("copies")).unwrap().count(), 0);
}
