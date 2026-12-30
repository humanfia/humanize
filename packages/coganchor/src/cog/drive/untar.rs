//! Unpacking what a turn brings back: `tarfile.open(...).extractall(into, filter="data")`, for
//! the archives a target's `tar cf -` writes (ustar, GNU long names, pax).
//!
//! Python's `data` filter, member by member: a leading `/` is taken off; nothing may land
//! outside `into`, through a link already there or one in the archive; a link may not be
//! absolute; a device or a pipe stops the unpacking; a file's mode loses its high bits and its
//! group's and others' write, keeps its execute bits only where its owner has one, and is at
//! least `0600`; a directory's and a link's mode, and every owner, are ignored. The first
//! member refused, or that cannot be written, stops the unpacking with what came before it
//! left in place, as `extractall` at its default `errorlevel` does.
//!
//! A fenced program may write where a turn brings its sessions back, so everything lands
//! relative to `into` held open, reached from it one name at a time through no link, and a
//! member whose way leads through a link is refused. A directory is made in place (`mkdirat`,
//! `0700`) and given its times once everything is unpacked. A file, a symbolic link or a hard
//! link is made whole under a short name of its own in the directory it lands in (a file
//! `O_EXCL`) and renamed over what was there, never written through it, which stays as it was
//! where the member cannot be made; a file or a hard link is given its mode and times through a
//! descriptor first, and a symbolic link neither. A hard link is made only to a regular file
//! reached the same way, and one whose name already holds that file leaves nothing beside it.

use std::ffi::OsString;
use std::fs;
use std::io::{self, Read, Write};
use std::os::fd::OwnedFd;
use std::os::unix::fs::PermissionsExt;
use std::path::Path;

use nix::errno::Errno;
use nix::fcntl::{AtFlags, OFlag, openat};
use nix::sys::stat::{Mode, UtimensatFlags, fstatat, futimens, mkdirat, utimensat};
use nix::sys::time::TimeSpec;
use nix::unistd::{UnlinkatFlags, linkat, symlinkat, unlinkat};

use super::local::{normpath, placed, regular, resolved, within};
use crate::beneath::{Root, Stat};
use crate::proto::json::to_os;

const BLOCK: usize = 512;

fn refused(why: impl Into<String>) -> io::Error {
    io::Error::other(why.into())
}

/// The records of a pax extended header, as `(key, value)`.
fn pax(data: &[u8]) -> Vec<(String, String)> {
    let mut records = Vec::new();
    let mut rest = data;
    while let Some(space) = rest.iter().position(|b| *b == b' ') {
        let Some(length) = std::str::from_utf8(&rest[..space])
            .ok()
            .and_then(|n| n.parse::<usize>().ok())
        else {
            break;
        };
        if length <= space || length > rest.len() {
            break;
        }
        let record = &rest[space + 1..length];
        let record = record.strip_suffix(b"\n").unwrap_or(record);
        if let Some(equals) = record.iter().position(|b| *b == b'=') {
            records.push((
                String::from_utf8_lossy(&record[..equals]).into_owned(),
                String::from_utf8_lossy(&record[equals + 1..]).into_owned(),
            ));
        }
        rest = &rest[length..];
    }
    records
}

/// What a member is, by its type flag.
#[derive(Clone, Copy, PartialEq)]
enum Kind {
    File,
    Hard,
    Symbolic,
    Directory,
    Special,
}

impl Kind {
    fn of(flag: u8) -> Kind {
        match flag {
            b'1' => Kind::Hard,
            b'2' => Kind::Symbolic,
            b'5' => Kind::Directory,
            b'3' | b'4' | b'6' => Kind::Special,
            // `0`, NUL, `7`, and what tarfile does not know, which it reads as a file.
            _ => Kind::File,
        }
    }
}

/// `mtime` seconds, as a time is set.
fn when(mtime: f64) -> TimeSpec {
    let seconds = mtime.floor();
    let nanos = ((mtime - seconds) * 1e9) as i64;
    TimeSpec::new(seconds as _, nanos as _)
}

/// The directory a member named `name` lands in, reached from `root` through no link and,
/// where `make`, made where it is missing; and its last name there.
fn landing(root: &Root, name: &str, make: bool) -> io::Result<(OwnedFd, OsString)> {
    let (upper, last) = name.rsplit_once('/').unwrap_or(("", name));
    if matches!(last, "" | "." | "..") {
        return Err(refused(format!("{name:?} names nothing to unpack")));
    }
    Ok((root.unlinked(upper, &|_, _| make)?, to_os(last)))
}

/// Gives the file a member made its mode and its time.
fn settled(file: &fs::File, mode: u32, mtime: f64) -> io::Result<()> {
    file.set_permissions(fs::Permissions::from_mode(mode))?;
    let at = when(mtime);
    futimens(file, &at, &at)?;
    Ok(())
}

/// Unpacks `archive` into `into` under the `data` filter. Reading the archive (ustar, GNU long
/// names, pax) is the `tar` crate's; what may land where, and with which mode, is the filter's.
pub(super) fn extract(archive: &[u8], into: &Path) -> io::Result<()> {
    if archive.len() < BLOCK {
        return Err(refused("empty file"));
    }
    let into = std::path::absolute(into)?;
    let dest = resolved(&into);
    // Humanize's own directory, held as this machine reaches it.
    fs::create_dir_all(&into)?;
    let root = Root::reach(&into)?;
    // A pax global header's records, which hold for every member after it.
    let mut global: Vec<(String, String)> = Vec::new();
    let mut directories: Vec<(String, f64)> = Vec::new();
    let mut reader = tar::Archive::new(archive);
    for entry in reader.entries()? {
        let mut entry = entry?;
        // The type flag as written: the crate reads a pre-POSIX NUL as `0`, which loses the
        // old way of saying a directory (a NUL flag and a name ending in `/`).
        let flag = entry.header().as_bytes()[156];
        let mut data = Vec::new();
        if flag == b'g' {
            entry.read_to_end(&mut data)?;
            global.extend(pax(&data));
            continue;
        }
        let own: Vec<(String, String)> = match entry.pax_extensions()? {
            Some(records) => records
                .filter_map(Result::ok)
                .filter_map(|one| Some((one.key().ok()?.to_owned(), one.value().ok()?.to_owned())))
                .collect(),
            None => Vec::new(),
        };
        let said = |key: &str| {
            own.iter()
                .rev()
                .chain(global.iter().rev())
                .find(|(k, _)| k == key)
                .map(|(_, v)| v.clone())
        };
        let mut name = said("path")
            .unwrap_or_else(|| String::from_utf8_lossy(&entry.path_bytes()).into_owned());
        let link = said("linkpath").unwrap_or_else(|| {
            entry
                .link_name_bytes()
                .map(|link| String::from_utf8_lossy(&link).into_owned())
                .unwrap_or_default()
        });
        let mtime = match said("mtime").and_then(|n| n.parse::<f64>().ok()) {
            Some(mtime) => mtime,
            None => entry.header().mtime()? as f64,
        };
        let mode = entry.header().mode()?;
        // A pre-POSIX member named with a trailing slash is a directory, as tarfile reads it.
        let kind = match Kind::of(flag) {
            Kind::File if flag == 0 && name.ends_with('/') => Kind::Directory,
            kind => kind,
        };
        if kind == Kind::File {
            entry.read_to_end(&mut data)?;
        }
        if kind == Kind::Directory {
            name = name.trim_end_matches('/').to_owned();
        }
        let name = normpath(&filtered(&name, &link, kind, &dest)?);
        if kind == Kind::Directory && name == "." {
            // The root itself, there already.
            continue;
        }
        let (dir, last) = landing(&root, &name, true)?;
        let last = last.as_os_str();
        // Its owner's read and write, and execute only where its owner has it.
        let mut mode = mode & 0o755;
        if mode & 0o100 == 0 {
            mode &= !0o111;
        }
        mode |= 0o600;
        match kind {
            Kind::Directory => {
                match mkdirat(&dir, last, Mode::from_bits_truncate(0o700)) {
                    Ok(()) => {}
                    Err(Errno::EEXIST)
                        if fstatat(&dir, last, AtFlags::AT_SYMLINK_NOFOLLOW)
                            .is_ok_and(|seen| Stat(seen).is_dir()) => {}
                    Err(errno) => return Err(errno.into()),
                }
                directories.push((name, mtime));
            }
            Kind::File => {
                placed(&dir, last, |beside| {
                    let flags = OFlag::O_WRONLY
                        | OFlag::O_CREAT
                        | OFlag::O_EXCL
                        | OFlag::O_NOFOLLOW
                        | OFlag::O_CLOEXEC;
                    let made = openat(&dir, beside, flags, Mode::from_bits_truncate(0o600))?;
                    let mut file = fs::File::from(made);
                    file.write_all(&data)?;
                    settled(&file, mode, mtime)
                })?;
            }
            Kind::Symbolic => {
                placed(&dir, last, |beside| {
                    Ok(symlinkat(link.as_str(), &dir, beside)?)
                })?;
            }
            Kind::Hard => {
                // Where what it links to was not unpacked, tarfile unpacks the member it names
                // again; nothing here packs a hard link, so that is refused instead. What it
                // links to is reached as what lands is, and must be a regular file.
                let missing = || refused(format!("{name:?} links to {link:?}, which is not there"));
                let (from, source) = match landing(&root, &normpath(&link), false) {
                    Err(why) if why.raw_os_error() == Some(libc::ENOENT) => return Err(missing()),
                    reached => reached?,
                };
                let beside = placed(&dir, last, |beside| {
                    match linkat(&from, source.as_os_str(), &dir, beside, AtFlags::empty()) {
                        Err(Errno::ENOENT) => return Err(missing()),
                        linked => linked?,
                    }
                    settled(&regular(&dir, beside)?.0, mode, mtime)
                })?;
                // Over another name of the same file the rename changed nothing, and left both.
                match unlinkat(&dir, beside.as_os_str(), UnlinkatFlags::NoRemoveDir) {
                    Ok(()) | Err(Errno::ENOENT) => {}
                    Err(errno) => return Err(errno.into()),
                }
            }
            Kind::Special => unreachable!("refused by the filter"),
        }
    }
    directories.sort_by(|one, other| other.0.cmp(&one.0));
    for (name, mtime) in directories {
        let (dir, last) = landing(&root, &name, false)?;
        let at = when(mtime);
        utimensat(
            &dir,
            last.as_os_str(),
            &at,
            &at,
            UtimensatFlags::NoFollowSymlink,
        )?;
    }
    Ok(())
}

/// The name a member is unpacked at, or why the `data` filter refuses it.
fn filtered(name: &str, link: &str, kind: Kind, dest: &Path) -> io::Result<String> {
    let name = name.trim_start_matches('/').to_owned();
    if !within(&resolved(&dest.join(&name)), dest) {
        return Err(refused(format!(
            "{name:?} would be extracted outside the destination"
        )));
    }
    if kind == Kind::Special {
        return Err(refused(format!("{name:?} is a special file")));
    }
    if matches!(kind, Kind::Symbolic | Kind::Hard) {
        if link.starts_with('/') {
            return Err(refused(format!("{name:?} is a link to an absolute path")));
        }
        let to = if kind == Kind::Symbolic {
            let upper = Path::new(&name).parent().unwrap_or(Path::new(""));
            dest.join(upper).join(link)
        } else {
            dest.join(link)
        };
        if !within(&resolved(&to), dest) {
            return Err(refused(format!(
                "{name:?} would link outside the destination"
            )));
        }
    }
    Ok(name)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::{MetadataExt, symlink};

    /// A ustar header block and its data, padded.
    fn member(name: &str, flag: u8, data: &[u8], link: &str, mode: u32) -> Vec<u8> {
        let mut header = [0u8; BLOCK];
        header[..name.len()].copy_from_slice(name.as_bytes());
        header[100..108].copy_from_slice(format!("{mode:07o}\0").as_bytes());
        header[124..136].copy_from_slice(format!("{:011o}\0", data.len()).as_bytes());
        header[136..148].copy_from_slice(format!("{:011o}\0", 1_700_000_000u64).as_bytes());
        header[156] = flag;
        header[157..157 + link.len()].copy_from_slice(link.as_bytes());
        header[257..263].copy_from_slice(b"ustar\0");
        header[263..265].copy_from_slice(b"00");
        header[148..156].copy_from_slice(b"        ");
        let sum: u32 = header.iter().map(|b| u32::from(*b)).sum();
        header[148..156].copy_from_slice(format!("{sum:06o}\0 ").as_bytes());
        let mut out = header.to_vec();
        out.extend_from_slice(data);
        out.resize(out.len().div_ceil(BLOCK) * BLOCK, 0);
        out
    }

    fn archive(members: &[Vec<u8>]) -> Vec<u8> {
        let mut out: Vec<u8> = members.concat();
        out.extend_from_slice(&[0u8; BLOCK * 2]);
        out
    }

    #[test]
    fn files_directories_and_links_land_inside() {
        let dir = tempfile::tempdir().unwrap();
        let into = dir.path().join("into");
        let packed = archive(&[
            member("sessions/", b'5', b"", "", 0o755),
            member("sessions/one.jsonl", b'0', b"{}\n", "", 0o4777),
            member("/rooted", b'0', b"r", "", 0o640),
            member("sessions/latest", b'2', b"", "one.jsonl", 0o777),
        ]);
        extract(&packed, &into).unwrap();
        assert_eq!(fs::read(into.join("sessions/one.jsonl")).unwrap(), b"{}\n");
        let mode = fs::metadata(into.join("sessions/one.jsonl"))
            .unwrap()
            .permissions()
            .mode();
        assert_eq!(mode & 0o7777, 0o755);
        let mode = fs::metadata(into.join("rooted"))
            .unwrap()
            .permissions()
            .mode();
        assert_eq!(mode & 0o777, 0o640);
        assert_eq!(
            fs::read_link(into.join("sessions/latest")).unwrap(),
            Path::new("one.jsonl")
        );
    }

    #[test]
    fn what_would_land_outside_is_refused() {
        let dir = tempfile::tempdir().unwrap();
        let into = dir.path().join("into");
        for bad in [
            member("../out", b'0', b"x", "", 0o644),
            member("up", b'2', b"", "../../etc", 0o777),
            member("abs", b'2', b"", "/etc/passwd", 0o777),
            member("fifo", b'6', b"", "", 0o644),
        ] {
            assert!(extract(&archive(&[bad]), &into).is_err());
        }
        assert!(!dir.path().join("out").exists());
    }

    /// What lands is reached from the root through no link: a member whose way leads through
    /// one, as a component swapped for a link while the archive is unpacked would have it, is
    /// refused, and nothing is written where the link leads, in the root or out of it.
    #[test]
    fn a_member_whose_way_leads_through_a_link_is_refused() {
        let dir = tempfile::tempdir().unwrap();
        let (into, outside) = (dir.path().join("into"), dir.path().join("outside"));
        fs::create_dir_all(into.join("real")).unwrap();
        fs::create_dir(&outside).unwrap();
        symlink(into.join("real"), into.join("sub")).unwrap();
        symlink(&outside, into.join("out")).unwrap();
        for (name, there) in [("sub/f", into.join("real/f")), ("out/f", outside.join("f"))] {
            let packed = archive(&[member(name, b'0', b"x", "", 0o644)]);
            assert!(extract(&packed, &into).is_err(), "{name}");
            assert!(!there.exists(), "{name}");
        }
    }

    /// A member at a name that is a link takes the link's place rather than being written where
    /// it leads.
    #[test]
    fn a_member_at_a_links_name_takes_its_place() {
        let dir = tempfile::tempdir().unwrap();
        let into = dir.path().join("into");
        fs::create_dir_all(into.join("real")).unwrap();
        fs::write(into.join("real/y"), "kept").unwrap();
        symlink(into.join("real/y"), into.join("x")).unwrap();
        extract(&archive(&[member("x", b'0', b"new", "", 0o644)]), &into).unwrap();
        assert_eq!(fs::read(into.join("real/y")).unwrap(), b"kept");
        assert!(fs::symlink_metadata(into.join("x")).unwrap().is_file());
        assert_eq!(fs::read(into.join("x")).unwrap(), b"new");
    }

    /// A member that cannot be put in place leaves what was at its name as it was, and nothing
    /// beside it: a hard link to what is not there, or to what is no regular file.
    #[test]
    fn a_member_refused_leaves_what_was_at_its_name() {
        let dir = tempfile::tempdir().unwrap();
        let into = dir.path().join("into");
        fs::create_dir_all(&into).unwrap();
        fs::write(into.join("h"), "kept").unwrap();
        symlink("y", into.join("l")).unwrap();
        for link in ["missing", "l"] {
            let packed = archive(&[member("h", b'1', b"", link, 0o644)]);
            assert!(extract(&packed, &into).is_err(), "{link}");
            assert_eq!(fs::read(into.join("h")).unwrap(), b"kept", "{link}");
            let mut left: Vec<_> = fs::read_dir(&into)
                .unwrap()
                .map(|one| one.unwrap().file_name())
                .collect();
            left.sort();
            assert_eq!(left, ["h", "l"], "{link}");
        }
    }

    /// A hard link unpacked again, its name already the same file, leaves nothing beside it.
    #[test]
    fn the_same_hard_link_unpacked_again_leaves_nothing_beside() {
        let dir = tempfile::tempdir().unwrap();
        let into = dir.path().join("into");
        extract(&archive(&[member("f", b'0', b"f", "", 0o644)]), &into).unwrap();
        let identity = |name: &str| {
            let seen = fs::symlink_metadata(into.join(name)).unwrap();
            (seen.dev(), seen.ino())
        };
        for _ in 0..2 {
            extract(&archive(&[member("h", b'1', b"", "f", 0o644)]), &into).unwrap();
            let mut left: Vec<_> = fs::read_dir(&into)
                .unwrap()
                .map(|one| one.unwrap().file_name())
                .collect();
            left.sort();
            assert_eq!(left, ["f", "h"]);
            assert_eq!(identity("h"), identity("f"));
        }
        assert_eq!(fs::read(into.join("h")).unwrap(), b"f");
    }

    /// A member is unpacked whatever the length of its name, up to the longest a name may be.
    #[test]
    fn a_member_of_the_longest_name_is_unpacked() {
        let dir = tempfile::tempdir().unwrap();
        let long = "n".repeat(255);
        let packed = archive(&[
            member(
                "././@LongLink",
                b'L',
                format!("{long}\0").as_bytes(),
                "",
                0o644,
            ),
            member("truncated", b'0', b"long", "", 0o644),
        ]);
        extract(&packed, dir.path()).unwrap();
        assert_eq!(fs::read(dir.path().join(&long)).unwrap(), b"long");
        assert_eq!(fs::read_dir(dir.path()).unwrap().count(), 1);
    }

    /// A hard link is made only to a file reached from the root through no link: never to one
    /// a link leads to, in the root or out of it. A dummy file stands in for one outside.
    #[test]
    fn a_hard_link_is_made_only_to_a_file_reached_through_no_link() {
        let dir = tempfile::tempdir().unwrap();
        let (into, outside) = (dir.path().join("into"), dir.path().join("outside"));
        fs::create_dir_all(into.join("real")).unwrap();
        fs::create_dir(&outside).unwrap();
        fs::write(into.join("real/f"), "in").unwrap();
        fs::write(outside.join("secret"), "a dummy secret").unwrap();
        symlink(into.join("real"), into.join("sub")).unwrap();
        symlink(&outside, into.join("out")).unwrap();
        for link in ["sub/f", "out/secret"] {
            let packed = archive(&[member("h", b'1', b"", link, 0o644)]);
            assert!(extract(&packed, &into).is_err(), "{link}");
            assert!(fs::symlink_metadata(into.join("h")).is_err(), "{link}");
        }
        let packed = archive(&[
            member("f", b'0', b"f", "", 0o644),
            member("h", b'1', b"", "f", 0o644),
        ]);
        extract(&packed, &into).unwrap();
        assert_eq!(fs::read(into.join("h")).unwrap(), b"f");
    }

    #[test]
    fn an_old_style_member_ending_in_a_slash_is_a_directory() {
        let dir = tempfile::tempdir().unwrap();
        let packed = archive(&[
            member("old/", 0, b"", "", 0o755),
            member("old/f", b'0', b"f", "", 0o644),
        ]);
        extract(&packed, dir.path()).unwrap();
        assert!(dir.path().join("old").is_dir());
        assert_eq!(fs::read(dir.path().join("old/f")).unwrap(), b"f");
    }

    #[test]
    fn global_pax_records_hold_for_every_member_after_them() {
        let dir = tempfile::tempdir().unwrap();
        let record = "18 mtime=1234567.5\n";
        let packed = archive(&[
            member("pax_global_header", b'g', record.as_bytes(), "", 0o644),
            member("a", b'0', b"a", "", 0o644),
        ]);
        extract(&packed, dir.path()).unwrap();
        let modified = fs::metadata(dir.path().join("a"))
            .unwrap()
            .modified()
            .unwrap();
        let seconds = modified
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap()
            .as_secs_f64();
        assert_eq!(seconds, 1234567.5);
    }

    #[test]
    fn long_names_are_read() {
        let dir = tempfile::tempdir().unwrap();
        let long = "d/".repeat(60) + "f";
        let packed = archive(&[
            member(
                "././@LongLink",
                b'L',
                format!("{long}\0").as_bytes(),
                "",
                0o644,
            ),
            member("truncated", b'0', b"long", "", 0o644),
        ]);
        extract(&packed, dir.path()).unwrap();
        assert_eq!(fs::read(dir.path().join(long)).unwrap(), b"long");
    }

    #[test]
    fn garbage_is_no_archive() {
        let dir = tempfile::tempdir().unwrap();
        assert!(extract(b"not a tar", dir.path()).is_err());
        assert!(extract(&[1u8; 1024], dir.path()).is_err());
    }
}
