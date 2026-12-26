//! Archives in the `tar` format, compressed or not.

use std::fs::{self, File, OpenOptions};
use std::io::{self, BufRead, BufReader, BufWriter, Read};
use std::path::{Path, PathBuf};

use bzip2::bufread::MultiBzDecoder;
use flate2::bufread::MultiGzDecoder;
use tar::{Archive, Entry};

use super::{Beside, Fault, Member, check, clean, quoted, said_in, written};
use crate::places::ensure_private_dir;

/// The most an archive compressed by xz may come to, which is held in memory whole.
const MOST_XZ: u64 = 512 << 20;

const XZ: &[u8] = b"\xfd7zXZ\0";

/// An archive as a plain tar, read from its start as often as it is asked.
struct Plain {
    path: PathBuf,
    /// Where it was decompressed to, where that cannot be done as it is read.
    _scratch: Option<Beside>,
}

impl Plain {
    fn new(path: &Path, scratch: &Path) -> Result<Self, Fault> {
        let mut read = BufReader::new(File::open(path)?);
        if !read.fill_buf()?.starts_with(XZ) {
            return Ok(Self {
                path: path.to_owned(),
                _scratch: None,
            });
        }
        let bytes = weight(&mut read)?;
        if bytes > MOST_XZ {
            let most = MOST_XZ >> 20;
            let why = format!("holds more than {most} MiB unpacked, compressed by xz");
            return Err(Fault::Refused(why));
        }
        ensure_private_dir(scratch).map_err(io::Error::other)?;
        let held = Beside::new(scratch);
        let mut into = OpenOptions::new();
        let into = into.write(true).create_new(true).open(&held.0)?;
        let mut read = BufReader::new(File::open(path)?);
        lzma_rs::xz_decompress(&mut read, &mut BufWriter::new(into)).map_err(|why| match why {
            lzma_rs::error::Error::IoError(why) => why.into(),
            lzma_rs::error::Error::LzmaError(why) | lzma_rs::error::Error::XzError(why) => {
                Fault::Unreadable(why)
            }
            why => Fault::Unreadable(format!("{why:?}")),
        })?;
        Ok(Self {
            path: held.0.clone(),
            _scratch: Some(held),
        })
    }

    /// Gives each member to `each` with where it is among them, until that says to stop.
    fn walk(
        &self,
        mut each: impl FnMut(usize, &mut Entry<Box<dyn Read>>) -> Result<bool, Fault>,
    ) -> Result<(), Fault> {
        let mut read = BufReader::new(File::open(&self.path)?);
        let head = read.fill_buf()?;
        let (gzip, bzip) = (head.starts_with(b"\x1f\x8b"), head.starts_with(b"BZh"));
        let read: Box<dyn Read> = if gzip {
            Box::new(MultiGzDecoder::new(read))
        } else if bzip {
            Box::new(MultiBzDecoder::new(read))
        } else {
            Box::new(read)
        };
        let mut archive = Archive::new(read);
        let mut at = 0;
        for entry in archive.entries()? {
            let mut entry = entry?;
            if entry.header().entry_type().is_pax_global_extensions() {
                continue;
            }
            if !each(at, &mut entry)? {
                break;
            }
            at += 1;
        }
        Ok(())
    }

    /// Every member there is, once they are known to be a package's.
    fn members(&self) -> Result<Vec<Member>, Fault> {
        let mut members = Vec::new();
        let mut special = None;
        let mut total: u64 = 0;
        self.walk(|_, entry| {
            let kind = entry.header().entry_type();
            let name = String::from_utf8_lossy(&entry.path_bytes()).into_owned();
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
            Ok(members.len() <= super::MOST_MEMBERS && total <= super::MOST_BYTES)
        })?;
        check(&members)?;
        match special {
            Some(why) => Err(Fault::Unreadable(why)),
            None => Ok(members),
        }
    }
}

pub fn peeked(path: &Path, scratch: &Path) -> Result<Option<Vec<u8>>, Fault> {
    let plain = Plain::new(path, scratch)?;
    let members = plain.members()?;
    let Some(wanted) = said_in(&members)? else {
        return Ok(None);
    };
    let mut held = Vec::new();
    plain.walk(|at, entry| {
        if at == wanted {
            entry.read_to_end(&mut held)?;
        }
        Ok(at != wanted)
    })?;
    Ok(Some(held))
}

pub fn unpacked(path: &Path, into: &Path, scratch: &Path) -> Result<(), Fault> {
    let plain = Plain::new(path, scratch)?;
    let members = plain.members()?;
    plain.walk(|at, entry| {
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

/// How many bytes a `.xz` comes to, as the head of each of its chunks says, which what
/// decompresses it holds each to. Nothing is decompressed.
fn weight(read: &mut impl BufRead) -> Result<u64, Fault> {
    let odd = |why: &str| Fault::Unreadable(why.to_owned());
    let skip = |read: &mut dyn BufRead, count: u64| -> Result<(), Fault> {
        let skipped = io::copy(&mut read.take(count), &mut io::sink())?;
        let short = || odd("it ends before it is whole");
        (skipped == count).then_some(()).ok_or_else(short)
    };
    let mut head = [0; 12];
    read.read_exact(&mut head)?;
    let check = match head[7] & 15 {
        0 => 0,
        kind => 4 << ((kind - 1) / 3),
    };
    let mut total = 0;
    loop {
        let mut one = [0; 2];
        read.read_exact(&mut one)?;
        if one[0] == 0 {
            return Ok(total);
        }
        if one[1] & 3 != 0 {
            return Err(odd("it is compressed by more than LZMA2"));
        }
        skip(read, u64::from(one[0]) * 4 + 2)?;
        let mut packed = 0;
        loop {
            let mut kind = [0];
            read.read_exact(&mut kind)?;
            packed += 1;
            let mut sizes = [0; 5];
            let head = match kind[0] {
                0 => break,
                1 | 2 => 2,
                kind if kind >= 0xc0 => 5,
                kind if kind >= 0x80 => 4,
                _ => return Err(odd("one of its chunks is of no kind there is")),
            };
            read.read_exact(&mut sizes[..head])?;
            let long = |at: usize| u64::from(u16::from_be_bytes([sizes[at], sizes[at + 1]])) + 1;
            let (holds, takes) = if head == 2 {
                (long(0), long(0))
            } else {
                (long(0) + (u64::from(kind[0] & 0x1f) << 16), long(2))
            };
            total += holds;
            packed += head as u64 + takes;
            if total > MOST_XZ {
                return Ok(total);
            }
            skip(read, takes)?;
        }
        skip(read, (4 - packed % 4) % 4 + check)?;
    }
}
