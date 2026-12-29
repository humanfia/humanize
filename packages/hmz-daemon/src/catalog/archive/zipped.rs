//! Archives in the `zip` format.

use std::collections::HashSet;
use std::fs::{self, File};
use std::io::{BufReader, Read, Seek, SeekFrom};
use std::path::{Component, Path, PathBuf};

use zip::ZipArchive;
use zip::result::ZipError;

use super::{Fault, Member, check, clean, quoted, said_in, written};

type Opened = ZipArchive<BufReader<File>>;

impl From<ZipError> for Fault {
    fn from(why: ZipError) -> Self {
        match why {
            ZipError::Io(why) => why.into(),
            why => Self::Unreadable(why.to_string()),
        }
    }
}

pub fn peeked(path: &Path) -> Result<Option<Vec<u8>>, Fault> {
    let (mut archive, members) = opened(path)?;
    let Some(at) = said_in(&members)? else {
        return Ok(None);
    };
    let mut held = Vec::new();
    let size = members[at].size;
    archive.by_index(at)?.take(size).read_to_end(&mut held)?;
    Ok(Some(held))
}

pub fn unpacked(path: &Path, into: &Path) -> Result<(), Fault> {
    let (mut archive, members) = opened(path)?;
    for (at, member) in members.iter().enumerate() {
        let name = PathBuf::from(clean(&member.name));
        let plain = |part| matches!(part, Component::Normal(_));
        debug_assert!(name.components().all(plain));
        if member.folder {
            fs::create_dir_all(into.join(name))?;
            continue;
        }
        let mut file = archive.by_index(at)?;
        // The one bit kept of its mode: without it a program could not be started.
        let program = file.unix_mode().is_some_and(|mode| mode & 0o100 != 0);
        written(into, &name, &mut file, member.size, program)?;
    }
    Ok(())
}

fn opened(path: &Path) -> Result<(Opened, Vec<Member>), Fault> {
    let mut read = BufReader::new(File::open(path)?);
    let start = ZipArchive::new(&mut read)?.central_directory_start();
    // Asked of the file itself: read into a map, two members of one name are one.
    if let Some(name) = repeated(&mut read, start)? {
        return Err(Fault::Refused(format!("holds {} twice", quoted(&name))));
    }
    let mut archive = ZipArchive::new(read)?;
    let mut members = Vec::with_capacity(archive.len());
    for at in 0..archive.len() {
        let one = archive.by_index_raw(at)?;
        members.push(Member {
            name: one.name()?.into_owned(),
            link: one.is_symlink(),
            folder: one.is_dir(),
            size: one.size(),
        });
    }
    check(&members)?;
    Ok((archive, members))
}

/// The name of a file the central directory lists more than once.
fn repeated(read: &mut (impl Read + Seek), start: u64) -> Result<Option<String>, Fault> {
    const ENTRY: [u8; 4] = [0x50, 0x4b, 1, 2];
    let mut seen = HashSet::new();
    read.seek(SeekFrom::Start(start))?;
    let mut head = [0; 46];
    while read.read_exact(&mut head).is_ok() && head[..4] == ENTRY {
        let length = |at: usize| usize::from(u16::from_le_bytes([head[at], head[at + 1]]));
        let mut name = vec![0; length(28)];
        read.read_exact(&mut name)?;
        let shown = String::from_utf8_lossy(&name).into_owned();
        if !name.ends_with(b"/") && !seen.insert(name) {
            return Ok(Some(shown));
        }
        read.seek_relative((length(30) + length(32)) as i64)?;
    }
    Ok(None)
}
