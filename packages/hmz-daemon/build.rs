//! Says of the drivers in the sources what the daemon knows them by once they are fetched from the
//! tag of its release: the SHA-256 of their tree, and the `hmz.toml` of each.

use std::fmt::Write;
use std::path::Path;
use std::process::Command;
use std::{env, fs};

#[path = "src/plugins/own/tree.rs"]
mod tree;

fn main() {
    let sources = Path::new(&env::var_os("CARGO_MANIFEST_DIR").unwrap()).join("../hmz-drivers");
    let files = listed(&sources);
    // Each file, and no directory: running a driver writes compiled modules in there.
    println!("cargo::rerun-if-changed=build.rs");
    println!("cargo::rerun-if-changed=src/plugins/own/tree.rs");
    for one in &files {
        println!("cargo::rerun-if-changed={}", sources.join(one).display());
    }
    let mut manifests = String::new();
    let mut all: Vec<_> = files.iter().collect();
    all.sort_unstable();
    for one in all {
        if let Some((name, "hmz.toml")) = one.split_once('/')
            && !name.starts_with('_')
        {
            let said = fs::read_to_string(sources.join(one)).unwrap();
            writeln!(manifests, "    ({name:?}, {said:?}),").unwrap();
        }
    }
    let digest = tree::digest(&sources, files).unwrap();
    let said = format!(
        "pub const DIGEST: &str = {digest:?};\n\
         pub const MANIFESTS: &[(&str, &str)] = &[\n{manifests}];\n"
    );
    let to = Path::new(&env::var_os("OUT_DIR").unwrap()).join("drivers.rs");
    fs::write(to, said).unwrap();
}

/// The files of the drivers that are fetched: those the repository has, or, in sources that are no
/// repository, as those of a release are, all but what a run leaves among them.
fn listed(sources: &Path) -> Vec<String> {
    let mut git = Command::new("git");
    git.arg("-C").arg(sources).args(["ls-files", "-z"]);
    for one in ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_PREFIX"] {
        git.env_remove(one);
    }
    let said = git.output().ok().filter(|said| said.status.success());
    let said = said.and_then(|said| String::from_utf8(said.stdout).ok());
    let said = said.unwrap_or_default();
    let tracked: Vec<String> = said
        .split_terminator('\0')
        .filter(|one| !tree::is_left(one) && sources.join(one).symlink_metadata().is_ok())
        .map(str::to_owned)
        .collect();
    if !tracked.is_empty() {
        return tracked;
    }
    tree::files(sources, &|one| tree::is_left(one) || tree::is_litter(one)).unwrap()
}
