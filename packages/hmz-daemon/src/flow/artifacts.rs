//! The files a run's flows register, each kept once by its SHA-256 beside the run's record.

use std::collections::HashMap;
use std::fs;
use std::path::Path;

use sha2::{Digest, Sha256};
use unicode_general_category::{GeneralCategory, get_general_category};

use crate::places::atomic_write;

/// Where they are kept, in the run's directory.
const ARTIFACTS: &str = "artifacts";
const NAME: usize = 255;
const MOST_BYTES: u64 = 64 << 20;
const MOST: usize = 256;
const MOST_TOTAL: u64 = 256 << 20;

/// What a run has registered so far.
#[derive(Default)]
pub struct Artifacts {
    count: usize,
    /// The size of each file kept, by its digest.
    kept: HashMap<String, u64>,
}

pub struct Artifact {
    pub name: String,
    pub size: u64,
    pub digest: String,
}

/// A name as it is shown, or why it is none: what is not drawn is refused, that it may hide
/// nothing.
fn named(name: &str) -> Result<&str, String> {
    let shown = name.trim();
    if shown.is_empty() {
        return Err("an artifact needs a name".to_owned());
    }
    if shown.chars().count() > NAME {
        return Err(format!("an artifact's name is at most {NAME} characters"));
    }
    let hidden = |one| {
        use GeneralCategory::{
            Control, Format, LineSeparator, ParagraphSeparator, PrivateUse, Surrogate,
        };
        matches!(
            get_general_category(one),
            Control | Format | LineSeparator | ParagraphSeparator | PrivateUse | Surrogate
        )
    };
    if shown.chars().any(hidden) {
        return Err("an artifact's name is made of characters that are drawn".to_owned());
    }
    if shown.split('/').any(|one| matches!(one, "" | "." | "..")) {
        return Err("an artifact's name is a name, not a path".to_owned());
    }
    Ok(shown)
}

/// Whether a file has these bytes already, whole: kept by a try whose line was not written.
fn holds(at: &Path, data: &[u8]) -> bool {
    let long = fs::metadata(at).map(|one| one.len());
    long.is_ok_and(|long| long == data.len() as u64) && fs::read(at).is_ok_and(|had| had == data)
}

impl Artifacts {
    /// Keeps one file in the run's directory, and has it written down, or says why it is not to
    /// be. One that is not written down is none of what the run registered.
    pub fn keeps(
        &mut self,
        run: &Path,
        name: &str,
        data: &[u8],
        records: impl FnOnce(&Artifact) -> Result<(), String>,
    ) -> Result<(), String> {
        let shown = named(name)?;
        let size = data.len() as u64;
        if size > MOST_BYTES {
            return Err(format!(
                "an artifact is at most {MOST_BYTES} bytes, and {shown} is {size}"
            ));
        }
        if self.count >= MOST {
            return Err(format!(
                "a run takes at most {MOST} artifact registrations, and took {}",
                self.count
            ));
        }
        let digest = hex::encode(Sha256::digest(data));
        if !self.kept.contains_key(&digest) {
            if self.kept.values().sum::<u64>() + size > MOST_TOTAL {
                return Err(format!(
                    "a run keeps at most {MOST_TOTAL} bytes of artifacts, and {shown} would \
                     take it past that"
                ));
            }
            let at = run.join(ARTIFACTS).join(&digest);
            if !holds(&at, data) {
                atomic_write(&at, data, 0o600)
                    .map_err(|why| format!("{shown} could not be kept: {why:#}"))?;
            }
        }
        let one = Artifact {
            name: shown.to_owned(),
            size,
            digest,
        };
        records(&one)?;
        self.count += 1;
        self.kept.insert(one.digest, size);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use std::os::unix::fs::MetadataExt;

    use super::*;

    /// One whose bytes are there already, though no line says so, takes no more room: what is
    /// there is looked at, and written only where it is something else.
    #[test]
    fn what_is_there_is_not_written_again() {
        let root = tempfile::tempdir().unwrap();
        let data = b"what was made";
        let at = root
            .path()
            .join(ARTIFACTS)
            .join(hex::encode(Sha256::digest(data)));
        let mut artifacts = Artifacts::default();
        let refused = artifacts.keeps(root.path(), "one", data, |_| Err("full".to_owned()));
        assert_eq!(refused.unwrap_err(), "full");
        let first = fs::metadata(&at).unwrap().ino();
        for _ in 0..2 {
            artifacts
                .keeps(root.path(), "one", data, |_| Ok(()))
                .unwrap();
            assert_eq!(fs::metadata(&at).unwrap().ino(), first);
        }
        for other in [&b"what was MADE"[..], b"what"] {
            fs::write(&at, other).unwrap();
            let mut anew = Artifacts::default();
            anew.keeps(root.path(), "one", data, |_| Ok(())).unwrap();
            assert_eq!(fs::read(&at).unwrap(), data);
        }
    }
}
