//! Archives in the `tar` format, compressed or not.

use std::cell::Cell;
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader, Read};
use std::path::{Path, PathBuf};
use std::rc::Rc;

use bzip2::bufread::MultiBzDecoder;
use flate2::bufread::MultiGzDecoder;
use lzma_rust2::XzReader;
use tar::Archive;

use super::written;
use super::{Fault, MOST_BYTES, MOST_MEMBERS, Member, check, clean, quoted, said_in, too_much};

/// The most of an archive that is read before a member's own bytes, all of it held in memory: its
/// header, a name too long for that, and whatever else is said of it.
const SAID_MOST: u64 = 1 << 20;
/// The longest name in an archive, which is what a path here may be, and the most of all of them
/// that is held at once, each with what is kept beside it.
const NAME_MOST: usize = libc::PATH_MAX as usize;
const NAMES_MOST: usize = 64 << 20;
const BESIDE_NAME: usize = 64;
/// The most KiB that reading an `.xz` may take: a dictionary of 128 MiB, twice that of `xz -9`,
/// and what is held beside it.
const XZ_MOST_KIB: u32 = 129 << 10;

/// What is read of an archive, for so many bytes more at most.
struct Metered {
    reading: Box<dyn Read>,
    left: Rc<Cell<u64>>,
}

impl Read for Metered {
    fn read(&mut self, into: &mut [u8]) -> io::Result<usize> {
        let left = self.left.get();
        if left == 0 {
            return Err(io::Error::other(
                "more is said of a member than of any file",
            ));
        }
        let most = into.len().min(usize::try_from(left).unwrap_or(usize::MAX));
        let read = self.reading.read(&mut into[..most])?;
        self.left.set(left - read as u64);
        Ok(read)
    }
}

type Entry<'a> = tar::Entry<'a, Metered>;

/// Gives each member to `each` with where it is among them, until that says to stop.
fn walk(
    path: &Path,
    mut each: impl FnMut(usize, &mut Entry<'_>) -> Result<bool, Fault>,
) -> Result<(), Fault> {
    let mut read = BufReader::new(File::open(path)?);
    let head = read.fill_buf()?;
    let (gzip, bzip) = (head.starts_with(b"\x1f\x8b"), head.starts_with(b"BZh"));
    let xz = head.starts_with(b"\xfd7zXZ\0");
    let reading: Box<dyn Read> = if gzip {
        Box::new(MultiGzDecoder::new(read))
    } else if bzip {
        Box::new(MultiBzDecoder::new(read))
    } else if xz {
        Box::new(XzReader::new_mem_limit(read, true, XZ_MOST_KIB))
    } else {
        Box::new(read)
    };
    let left = Rc::new(Cell::new(SAID_MOST));
    let mut archive = Archive::new(Metered {
        reading,
        left: left.clone(),
    });
    let mut at = 0;
    let mut most = MOST_BYTES;
    for entry in archive.entries()? {
        let mut entry = entry?;
        // What is said of every member counts with what is said of the next one.
        if entry.header().entry_type().is_pax_global_extensions() {
            continue;
        }
        // Its own bytes, read here or passed over on the way to the next one, and what is said of
        // that one.
        let holds = stored(&mut entry)?;
        left.set(holds.saturating_add(SAID_MOST));
        if !each(at, &mut entry)? {
            return Ok(());
        }
        most = most.saturating_sub(holds);
        at += 1;
    }
    if xz {
        // The sums an `.xz` is checked by come after what they are of, and so after a tar's end.
        left.set(u64::MAX);
        let mut rest = archive.into_inner().take(most + 1);
        if io::copy(&mut rest, &mut io::sink())? > most {
            return Err(too_much());
        }
    }
    Ok(())
}

/// How many bytes an archive holds of a member, which are fewer than its size where it has holes.
fn stored(entry: &mut Entry<'_>) -> Result<u64, Fault> {
    if !entry.header().entry_type().is_gnu_sparse() {
        return Ok(entry.size());
    }
    for one in entry.pax_extensions()?.into_iter().flatten() {
        // It would stand in place of its header's, and no program writes both.
        if one?.key_bytes() == b"size" {
            let why = "a file with holes in it is of two sizes";
            return Err(Fault::Unreadable(why.to_owned()));
        }
    }
    Ok(entry.header().entry_size()?)
}

/// Every member there is, once they are known to be a package's.
fn members(path: &Path) -> Result<Vec<Member>, Fault> {
    let unreadable = |why: &str| Err(Fault::Unreadable(why.to_owned()));
    let mut members = Vec::new();
    let mut special = None;
    let mut names = 0;
    let mut total: u64 = 0;
    walk(path, |_, entry| {
        let kind = entry.header().entry_type();
        let name = entry.path_bytes();
        if name.len() > NAME_MOST {
            return unreadable("a name in it is longer than any path");
        }
        let name = String::from_utf8_lossy(&name).into_owned();
        names += name.len() + BESIDE_NAME;
        if names > NAMES_MOST {
            return unreadable("it holds more names than any package");
        }
        let link = kind.is_symlink() || kind.is_hard_link();
        let folder = kind.is_dir();
        let file = kind.is_file() || kind.is_contiguous() || kind.is_gnu_sparse();
        if !(link || folder || file) && special.is_none() {
            special = Some(format!("{} is a special file", quoted(&name)));
        }
        let size = entry.size();
        members.push(Member {
            name,
            link,
            folder,
            size,
        });
        // One past the most there may be is enough to say that there are more, and what
        // comes to too much is not read to its end.
        total = total.saturating_add(size);
        Ok(members.len() <= MOST_MEMBERS && total <= MOST_BYTES)
    })?;
    check(&members)?;
    match special {
        Some(why) => Err(Fault::Unreadable(why)),
        None => Ok(members),
    }
}

pub fn peeked(path: &Path) -> Result<Option<Vec<u8>>, Fault> {
    let members = members(path)?;
    let Some(wanted) = said_in(&members)? else {
        return Ok(None);
    };
    let mut held = Vec::new();
    walk(path, |at, entry| {
        if at == wanted {
            entry.read_to_end(&mut held)?;
        }
        Ok(at != wanted)
    })?;
    Ok(Some(held))
}

pub fn unpacked(path: &Path, into: &Path) -> Result<(), Fault> {
    let members = members(path)?;
    walk(path, |at, entry| {
        let Some(member) = members.get(at) else {
            return Err(Fault::Unreadable("it changed as it was read".to_owned()));
        };
        let name = PathBuf::from(clean(&member.name));
        if member.folder {
            fs::create_dir_all(into.join(name))?;
            return Ok(true);
        }
        let program = entry.header().mode().is_ok_and(|mode| mode & 0o100 != 0);
        written(into, &name, entry, member.size, program)?;
        Ok(true)
    })
}

/// Unpacks what an archive has in the directory `within` of the one it holds. A member that is not
/// in there may be anything, and one that is may be no more than a file or a directory.
pub fn directory(path: &Path, within: &str, without: &[&str], into: &Path) -> Result<(), Fault> {
    let refused = |why: String| Err(Fault::Refused(why));
    fs::create_dir(into)?;
    let (mut total, mut found) = (0_u64, false);
    walk(path, |at, entry| {
        if at >= MOST_MEMBERS {
            return refused(format!("holds more than {MOST_MEMBERS} files"));
        }
        let name = entry.path_bytes();
        let name = std::str::from_utf8(&name).ok();
        let inside = name.and_then(|name| {
            let (_, name) = name.split_once('/')?;
            let name = name.strip_prefix(within)?.strip_prefix('/')?;
            Some(name.trim_end_matches('/').to_owned())
        });
        let Some(name) = inside else { return Ok(true) };
        let is_left = |one: &&str| {
            let rest = name.strip_prefix(*one);
            rest.is_some_and(|rest| rest.is_empty() || rest.starts_with('/'))
        };
        if name.is_empty()
            || without
                .iter()
                .any(|one| is_left(&one.trim_end_matches('/')))
        {
            return Ok(true);
        }
        let mut parts = name.split('/');
        if parts.any(|part| matches!(part, "" | "." | "..")) || name.contains('\\') {
            return refused(format!("holds {}, which is outside it", quoted(&name)));
        }
        let kind = entry.header().entry_type();
        if kind.is_dir() {
            fs::create_dir_all(into.join(name))?;
            return Ok(true);
        }
        if !(kind.is_file() || kind.is_contiguous()) {
            return refused(format!("holds {}, which is no plain file", quoted(&name)));
        }
        total = total.saturating_add(entry.size());
        if total > MOST_BYTES {
            return Err(too_much());
        }
        found = true;
        let size = entry.size();
        let program = entry.header().mode().is_ok_and(|mode| mode & 0o100 != 0);
        written(into, Path::new(&name), entry, size, program)?;
        Ok(true)
    })?;
    match found {
        true => Ok(()),
        false => Err(Fault::Refused(format!("holds no {within}"))),
    }
}
