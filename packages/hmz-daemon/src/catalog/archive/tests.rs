use std::io::{Cursor, Write};
use std::os::unix::fs::PermissionsExt;

use base64::Engine as _;
use proptest::prelude::*;

use super::*;

const TEXT: &str = "format = \"0\"\ntype = \"flow\"\nid = \"x\"\nname = \"X\"\n\
                    entries.main.function = \"a:b\"\n";

/// `x/hmz.toml` and `x/a.py` in a tar, as the program `xz` compresses one.
const XZ: &str = "/Td6WFoAAATm1rRGAgAhARYAAAB0L+Wj4Cf/AMBdADwLyQcUeDo9HKDRnCD7ddUfQaAdTLD3KI9Cg88EjjfDVjBKbZ\
    ndGCSlsh5HZPkuxARDjjLY43uojhsBT5/QJ0c1MososZ+E+NCtz4wnthjpmYlaajDsglFYuDadImd5PugJ84GcJEXW\
    uimtq42UA34ItK8OvG0u6P+oxxqtHxDCBz4iFBmXvbHEY65mT2CCiL6CCFcrF7kXKz4+Z2hgot2hfeuI+irkNM9Hx3\
    zqlAsPoFMqamC5ddOQyC5C+yAtAAAmEhZxtFaJrwAB3AGAUAAAsrksGrHEZ/sCAAAAAARZWg==";

/// The same, as two streams of `xz`, the second from where `x/a.py` starts.
const XZ_START: &str = "/Td6WFoAAATm1rRGBMCDAYAIIQEWAAAAAAAAAAxVRkngA/8Ae10APAvJBxR4Oj0coNGcIPt11R9\
    BoB1MsPcoj0KDzwSON8NWMEptmd0YJKWyHkdk+S7EBEOOMtjje6iOGwFPn9AnRzUyiyixn4T40K3PjCe2GOmZiVpqMOyCUV\
    i4Np0iZ3k+6AnzgZwkRda6Ka2rjZQDfgi0rw68bS7n1JmgAABdeO7HBDsbIgABnwGACAAAeL5P8bHEZ/sCAAAAAARZWg==";

/// The rest of it.
const XZ_REST: &str = "/Td6WFoAAATm1rRGBMBpgEghARYAAAAAAAAAALYYcn/gI/8AYV0APAvIIw3HRbuuXCzM2HVLh2iv\
    bMiWZI8KNnH7svszYjhPJ1GIC65+5ET1YRYQr/efdJb3hsR95sQTjY9Ex9u7qQBK5alVJpbrrOB54F3QRfn6qFTmMjGw1MU\
    E9N/7GC3UAAAAAADSMdA5JbUynwABhQGASAAARRKYI7HEZ/sCAAAAAARZWg==";

/// The same by `xz --check=sha256`.
const XZ_SHA256: &str = "/Td6WFoAAArh+wyhBMDIAYBQIQEWAAAAAAAAAHGluoXgJ/8AwF0APAvJBxR4Oj0coNGcIPt11R\
    9BoB1MsPcoj0KDzwSON8NWMEptmd0YJKWyHkdk+S7EBEOOMtjje6iOGwFPn9AnRzUyiyixn4T40K3PjCe2GOmZiVpqMOyCU\
    Vi4Np0iZ3k+6AnzgZwkRda6Ka2rjZQDfgi0rw68bS7o/6jHGq0fEMIHPiIUGZe9scRjrmZPYIKIvoIIVysXuRcrPj5naGCi\
    3aF964j6KuQ0z0fHfOqUCw+gUypqYLl105DILkL7IC0AAK6p35Ay60xNphCqSPIqE5g/Z5/++rIhRu+bLuEke/GiAAH8AYB\
    QAACEvIAdtunfHAIAAAAAClla";

/// The same by `xz --x86 --lzma2`.
const XZ_X86: &str = "/Td6WFoAAATm1rRGBMHIAYBQBAAhARYAAAAAABgSvn7gJ/8AwF0APAvJBxR4Oj0coNGcIPt11R9Bo\
    B1MsPcoj0KDzwSON8NWMEptmd0YJKWyHkdk+S7EBEOOMtjje6iOGwFPn9AnRzUyiyixn4T40K3PjCe2GOmZiVpqMOyCUVi4\
    Np0iZ3k+6AnzgZwkRda6Ka2rjZQDfgi0rw68bS7o/6jHGq0fEMIHPiIUGZe9scRjrmZPYIKIvoIIVysXuRcrPj5naGCi3aF\
    964j6KuQ0z0fHfOqUCw+gUypqYLl105DILkL7IC0AACYSFnG0VomvAAHkAYBQAAByPAXyscRn+wIAAAAABFla";

/// The header of a file of 5 GiB, and none of it, by `xz`.
const XZ_BIG: &str = "/Td6WFoAAATm1rRGBMA2gAQhARYAAAAAAAAAAKydhDvgAf8ALl0AMRpJEnL6GtvCOU7dUSp0+xB/s\
    NTbGwt1vWy2pp59Vn/npKCTWPE66LIQTO9OAAAAAPpC7d5J1pWrAAFSgAQAAADkWpe8scRn+wIAAAAABFla";

struct Fixture {
    root: tempfile::TempDir,
    places: Places,
}

impl Fixture {
    fn new() -> Self {
        let root = tempfile::tempdir().unwrap();
        let places = Places::under(root.path());
        Self { root, places }
    }

    fn file(&self, name: &str, bytes: &[u8]) -> PathBuf {
        let at = self.root.path().join(name);
        fs::write(&at, bytes).unwrap();
        at
    }

    /// What is left in the cache beside what was unpacked.
    fn left(&self) -> usize {
        let kept = fs::read_dir(self.places.cache.join("archives"));
        kept.map_or(0, |all| {
            all.flatten()
                .filter(|one| one.file_name().to_string_lossy().starts_with('.'))
                .count()
        })
    }

    fn refused(&self, at: &Path, why: &str) {
        for said in [
            opened(&self.places, at).unwrap_err(),
            peeked(at).unwrap_err(),
        ] {
            assert!(said.contains(why), "{said}");
        }
        assert_eq!(self.left(), 0);
    }
}

fn zipped(files: &[(&str, &str)]) -> Vec<u8> {
    let mut made = zip::ZipWriter::new(Cursor::new(Vec::new()));
    for (name, text) in files {
        let options = zip::write::SimpleFileOptions::default();
        let options = options.unix_permissions(if text.starts_with("#!") { 0o755 } else { 0o600 });
        match name.strip_suffix('/') {
            Some(name) => made.add_directory(name, options).unwrap(),
            None => {
                made.start_file(*name, options).unwrap();
                made.write_all(text.as_bytes()).unwrap();
            }
        }
    }
    made.finish().unwrap().into_inner()
}

/// One member as a tar writes it, whatever its name says.
fn member(name: &str, kind: tar::EntryType, bytes: &[u8]) -> Vec<u8> {
    let mut head = tar::Header::new_ustar();
    head.as_mut_bytes()[..name.len()].copy_from_slice(name.as_bytes());
    head.set_entry_type(kind);
    head.set_size(bytes.len() as u64);
    head.set_mode(if bytes.starts_with(b"#!") {
        0o777
    } else {
        0o644
    });
    head.set_cksum();
    let mut whole = head.as_bytes().to_vec();
    whole.extend(bytes);
    whole.resize(whole.len().next_multiple_of(512), 0);
    whole
}

fn tarred(files: &[(&str, &str)]) -> Vec<u8> {
    let one = |(name, text): &(&str, &str)| {
        let kind = if name.ends_with('/') {
            tar::EntryType::Directory
        } else {
            tar::EntryType::Regular
        };
        member(name, kind, text.as_bytes())
    };
    let mut whole: Vec<u8> = files.iter().flat_map(one).collect();
    whole.extend([0; 1024]);
    whole
}

fn gzipped(bytes: &[u8]) -> Vec<u8> {
    let mut made = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::fast());
    made.write_all(bytes).unwrap();
    made.finish().unwrap()
}

fn bzipped(bytes: &[u8]) -> Vec<u8> {
    let mut made = bzip2::write::BzEncoder::new(Vec::new(), bzip2::Compression::fast());
    made.write_all(bytes).unwrap();
    made.finish().unwrap()
}

/// What `xz` made, out of its base64.
fn xz(made: &str) -> Vec<u8> {
    let made = base64::engine::general_purpose::STANDARD.decode(made);
    made.unwrap()
}

#[test]
fn an_archive_opens_at_its_root_or_in_its_one_directory() {
    let held = Fixture::new();
    let flat: &[_] = &[("hmz.toml", TEXT), ("run", "#!/bin/sh\n"), ("d/", "")];
    let deep: &[_] = &[
        ("x/", ""),
        ("x/hmz.toml", TEXT),
        ("x/run", "#!/bin/sh\n"),
        ("__MACOSX/x", ""),
        (".DS_Store", ""),
    ];
    for (name, bytes) in [
        ("flat.zip", zipped(flat)),
        ("deep.ZIP", zipped(deep)),
        ("flat.tar", tarred(flat)),
        ("deep.tar.gz", gzipped(&tarred(deep))),
        ("deep.tgz", gzipped(&tarred(deep))),
        // By what is in it, whatever its name says.
        ("odd.tar.xz", bzipped(&tarred(deep))),
        ("real.tar.xz", xz(XZ)),
    ] {
        let file = held.file(name, &bytes);
        assert_eq!(peeked(&file).unwrap().unwrap(), TEXT, "{name}");
        let at = opened(&held.places, &file).unwrap();
        assert_eq!(fs::read_to_string(at.join(FILE)).unwrap(), TEXT, "{name}");
        if name != "real.tar.xz" {
            let mode = |of: &str| at.join(of).metadata().unwrap().permissions().mode() & 0o111;
            assert_ne!(mode("run"), 0, "{name}");
            assert_eq!(mode(FILE), 0, "{name}");
        } else {
            assert_eq!(at.join("a.py").metadata().unwrap().len(), 2400);
        }
        // Unpacked once: what is there is what is read the next time.
        fs::write(at.join("mark"), "").unwrap();
        assert!(opened(&held.places, &file).unwrap().join("mark").is_file());
    }
    assert_eq!(held.left(), 0);
}

#[test]
fn a_directory_is_itself_and_another_file_is_none() {
    let held = Fixture::new();
    assert_eq!(
        opened(&held.places, held.root.path()).unwrap(),
        held.root.path()
    );
    for at in [held.file("x.txt", b""), held.root.path().join("gone.zip")] {
        let why = opened(&held.places, &at).unwrap_err();
        assert!(why.contains("neither a directory nor an archive"), "{why}");
    }
}

#[test]
fn one_with_no_manifest_where_it_is_looked_for_says_so() {
    let held = Fixture::new();
    for files in [
        &[("a/hmz.toml", TEXT), ("b/x", "")][..],
        &[("a/b/hmz.toml", TEXT)],
        &[("readme", "")],
    ] {
        let at = held.file("x.zip", &zipped(files));
        assert_eq!(peeked(&at).unwrap(), None);
        let why = opened(&held.places, &at).unwrap_err();
        assert!(why.contains("holds no hmz.toml at its root"), "{why}");
    }
}

#[test]
fn what_is_no_plain_tree_of_files_is_refused() {
    use tar::EntryType as Of;

    let held = Fixture::new();
    for (name, kind, why) in [
        ("../x", Of::Regular, "outside it"),
        ("a/../../x", Of::Regular, "outside it"),
        ("/etc/x", Of::Regular, "outside it"),
        ("C:/x", Of::Regular, "outside it"),
        ("a\\..\\..\\x", Of::Regular, "outside it"),
        ("link", Of::Symlink, "holds a link, link"),
        ("link", Of::Link, "holds a link, link"),
        ("pipe", Of::Fifo, "'pipe' is a special file"),
        ("null", Of::Char, "'null' is a special file"),
        ("./hmz.toml", Of::Regular, "holds './hmz.toml' twice"),
    ] {
        let mut bytes = member(name, kind, b"");
        let mut whole = member(FILE, Of::Regular, TEXT.as_bytes());
        whole.append(&mut bytes);
        whole.extend([0; 1024]);
        held.refused(&held.file("x.tar", &whole), why);
        if kind == Of::Regular && name != "./hmz.toml" {
            let bytes = zipped(&[(FILE, TEXT), ("holding-place", "")]);
            // The writer cleans what it is given, so that the name is put in after it.
            let long = format!("{name:x<13}");
            let bytes = replaced(&bytes, b"holding-place", long.as_bytes());
            held.refused(&held.file("x.zip", &bytes), why);
        }
    }
    let twice = replaced(
        &zipped(&[(FILE, TEXT), ("one", "1"), ("two", "2")]),
        b"two",
        b"one",
    );
    held.refused(&held.file("x.zip", &twice), "holds 'one' twice");
    let link = zip_link();
    held.refused(&held.file("x.zip", &link), "holds a link, link");
    // Said to be made on Unix, and on OS X.
    held.refused(
        &held.file("x.zip", &listed(&link, 5, 19)),
        "holds a link, link",
    );
}

/// Names that are not said to be UTF-8, as many programs write them, and are, or are not.
#[test]
fn a_name_in_a_zip_is_utf8_where_it_can_be() {
    let held = Fixture::new();
    for (name, written, read) in [
        ("utf8.zip", "\u{e9}t\u{e9}".as_bytes(), "\u{e9}t\u{e9}"),
        ("cp437.zip", b"\x82t\x82xx", "\u{e9}t\u{e9}xx"),
    ] {
        let bytes = replaced(&zipped(&[(FILE, TEXT), ("a_day", "1")]), b"a_day", written);
        let at = opened(&held.places, &held.file(name, &bytes)).unwrap();
        assert_eq!(fs::read_to_string(at.join(read)).unwrap(), "1", "{name}");
    }
}

/// A zip whose list of files has one byte of each of its entries as this (APPNOTE.TXT, 4.3.12).
fn listed(bytes: &[u8], at: usize, to: u8) -> Vec<u8> {
    let mut held = bytes.to_vec();
    for start in 0..held.len() - at {
        if held[start..].starts_with(b"PK\x01\x02") {
            held[start + at] = to;
        }
    }
    held
}

fn zip_link() -> Vec<u8> {
    let mut made = zip::ZipWriter::new(Cursor::new(Vec::new()));
    let options = zip::write::SimpleFileOptions::default();
    made.add_symlink("link", "/etc", options).unwrap();
    made.finish().unwrap().into_inner()
}

fn replaced(bytes: &[u8], from: &[u8], to: &[u8]) -> Vec<u8> {
    assert_eq!(from.len(), to.len());
    let mut held = bytes.to_vec();
    for at in 0..=held.len() - from.len() {
        if held[at..].starts_with(from) {
            held[at..at + from.len()].copy_from_slice(to);
        }
    }
    held
}

#[test]
fn a_damaged_one_is_not_read() {
    let held = Fixture::new();
    let good = zipped(&[(FILE, TEXT)]);
    for (name, bytes) in [
        ("x.zip", good[..good.len() - 9].to_vec()),
        ("x.tar", b"not a tar at all".repeat(64)),
        ("x.tar.gz", b"\x1f\x8b\x08 no".to_vec()),
        ("x.tar.xz", xz(XZ)[..200].to_vec()),
    ] {
        held.refused(
            &held.file(name, &bytes),
            "is not an archive Humanize can read",
        );
    }
}

#[test]
fn one_that_comes_to_too_much_is_refused_unread() {
    let held = Fixture::new();
    let mut head = tar::Header::new_ustar();
    head.set_path("big").unwrap();
    head.set_size(5 << 30);
    head.set_cksum();
    held.refused(
        &held.file("x.tar", head.as_bytes()),
        "holds more than 4096 MiB unpacked",
    );
    let mut said = member(FILE, tar::EntryType::Regular, &[b'#'; (1 << 20) + 1]);
    said.extend([0; 1024]);
    let why = peeked(&held.file("said.tar", &said)).unwrap_err();
    assert!(why.ends_with("holds an hmz.toml over 1 MiB"), "{why}");
    held.refused(
        &held.file("x.tar.xz", &xz(XZ_BIG)),
        "holds more than 4096 MiB unpacked",
    );
}

/// However `xz` was told to make it: in several streams, with padding between them and after, by
/// another check than its own choice, and by a filter before its compression.
#[test]
fn whatever_xz_makes_is_read() {
    let held = Fixture::new();
    let (start, rest) = (xz(XZ_START), xz(XZ_REST));
    for (name, bytes) in [
        ("streams.tar.xz", [&*start, &rest].concat()),
        ("padded.tar.xz", [&*start, &[0; 4], &rest, &[0; 8]].concat()),
        ("sha256.tar.xz", xz(XZ_SHA256)),
        ("x86.tar.xz", xz(XZ_X86)),
    ] {
        let file = held.file(name, &bytes);
        let said = peeked(&file);
        assert_eq!(
            said.as_ref().map(Option::as_deref),
            Ok(Some(TEXT)),
            "{name}"
        );
        let at = opened(&held.places, &file).unwrap();
        assert_eq!(at.join("a.py").metadata().unwrap().len(), 2400, "{name}");
    }
    assert_eq!(held.left(), 0);
}

/// All of it is checked, though a tar ends before what holds it does.
#[test]
fn a_byte_of_an_xz_gone_wrong_is_told() {
    let held = Fixture::new();
    let good = xz(XZ);
    for at in 0..good.len() {
        let mut bytes = good.clone();
        bytes[at] ^= 1;
        let file = held.file("x.tar.xz", &bytes);
        held.refused(&file, "is not an archive Humanize can read");
    }
}

/// An `.xz` says how much memory it takes to read, up to 4 GiB of it.
#[test]
fn an_xz_that_takes_too_much_memory_is_refused() {
    let held = Fixture::new();
    let mut bytes = xz(XZ);
    // The size of its dictionary, 1.5 GiB, in the header of its block (the .xz file format, 3.1
    // and 5.3.1), and the CRC32 that header ends with.
    bytes[16] = 37;
    let mut sum = flate2::Crc::new();
    sum.update(&bytes[12..20]);
    bytes[20..24].copy_from_slice(&sum.sum().to_le_bytes());
    held.refused(
        &held.file("x.tar.xz", &bytes),
        "it takes more memory to read than any package",
    );
}

/// What says something of the next member: a name too long for its header, or whatever else.
#[test]
fn what_is_said_of_a_member_is_bounded() {
    use tar::EntryType as Of;

    let held = Fixture::new();
    let long = vec![b'a'; 2 << 20];
    for kind in [
        Of::GNULongName,
        Of::GNULongLink,
        Of::XHeader,
        Of::XGlobalHeader,
    ] {
        let whole = [
            member(FILE, Of::Regular, TEXT.as_bytes()),
            member("said", kind, &long),
            member("x", Of::Regular, b"x"),
            vec![0; 1024],
        ];
        held.refused(
            &held.file("x.tar.gz", &gzipped(&whole.concat())),
            "more is said of a member than of any file",
        );
    }
    // Many that each say little.
    let mut whole = member(FILE, Of::Regular, TEXT.as_bytes());
    for _ in 0..1200 {
        whole.extend(member("said", Of::XGlobalHeader, &[b'a'; 512]));
    }
    whole.extend(member("x", Of::Regular, b"x"));
    held.refused(
        &held.file("x.tar.gz", &gzipped(&whole)),
        "more is said of a member than of any file",
    );
}

#[test]
fn names_that_come_to_too_much_are_refused() {
    use tar::EntryType as Of;

    let held = Fixture::new();
    let named = |name: &str| {
        let said = member("././@LongLink", Of::GNULongName, name.as_bytes());
        [said, member("x", Of::Regular, b"")].concat()
    };
    let first = member(FILE, Of::Regular, TEXT.as_bytes());
    let whole = [first.clone(), named(&"a/".repeat(2049))].concat();
    held.refused(
        &held.file("x.tar.gz", &gzipped(&whole)),
        "a name in it is longer than any path",
    );
    let mut made = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::fast());
    made.write_all(&first).unwrap();
    // Each as long as a path here may be, less what its number takes.
    let long = "a".repeat(libc::PATH_MAX as usize - 10);
    for at in 0..=(64 << 20) / long.len() {
        made.write_all(&named(&format!("{at}/{long}"))).unwrap();
    }
    held.refused(
        &held.file("x.tar.gz", &made.finish().unwrap()),
        "it holds more names than any package",
    );
}

/// A file as `tar --sparse` writes one: a hole of `hole` bytes, and then these.
fn holed(name: &str, hole: u64, bytes: &[u8]) -> Vec<u8> {
    let mut whole = member(name, tar::EntryType::GNUSparse, bytes);
    let mut head = tar::Header::new_gnu();
    head.as_mut_bytes()[..156].copy_from_slice(&whole[..156]);
    head.set_entry_type(tar::EntryType::GNUSparse);
    let octal = |at: u64| -> [u8; 12] { format!("{at:011o}\0").into_bytes().try_into().unwrap() };
    let said = head.as_gnu_mut().unwrap();
    said.sparse[0].offset = octal(hole);
    said.sparse[0].numbytes = octal(bytes.len() as u64);
    said.realsize = octal(hole + bytes.len() as u64);
    head.set_cksum();
    whole[..512].copy_from_slice(head.as_bytes());
    whole
}

#[test]
fn a_file_with_holes_in_it_is_read() {
    use tar::EntryType as Of;

    let held = Fixture::new();
    let first = member(FILE, Of::Regular, TEXT.as_bytes());
    let last = [member("last", Of::Regular, b"x"), vec![0; 1024]].concat();
    let holed = holed("holed", 5 << 20, &vec![b'x'; 2 << 20]);
    let whole = [&*first, &holed, &last].concat();
    let at = opened(&held.places, &held.file("x.tar.gz", &gzipped(&whole))).unwrap();
    let read = fs::read(at.join("holed")).unwrap();
    assert_eq!(read.len(), 7 << 20);
    assert_eq!((read[(5 << 20) - 1], read[5 << 20]), (0, b'x'));
    assert!(at.join("last").is_file());
    // Its header says how much of it there is, and nothing before that may say otherwise.
    let size = member("PaxHeader", Of::XHeader, b"16 size=2097152\n");
    let whole = [&*first, &size, &holed, &last].concat();
    let why = "a file with holes in it is of two sizes";
    held.refused(&held.file("x.tar.gz", &gzipped(&whole)), why);
}

/// As `git archive` says of which commit it is, and as names over 100 characters are written.
#[test]
fn what_is_said_of_members_is_read() {
    use tar::EntryType as Of;

    let held = Fixture::new();
    let (gnu, pax) = ("gnu/".repeat(75), "pax/".repeat(75));
    let commit = format!("52 comment={}\n", "c".repeat(40));
    let path = format!("318 path=x/{pax}pax.py\n");
    assert_eq!((commit.len(), path.len()), (52, 318));
    let big = vec![b'#'; 3 << 20];
    let whole = [
        member("pax_global_header", Of::XGlobalHeader, commit.as_bytes()),
        member("x/", Of::Directory, b""),
        // More than may be said of a member, before the next one.
        member("x/big", Of::Regular, &big),
        member(
            "././@LongLink",
            Of::GNULongName,
            format!("x/{gnu}gnu.py\0").as_bytes(),
        ),
        member("cut", Of::Regular, b"1"),
        member("PaxHeader", Of::XHeader, path.as_bytes()),
        member("cut", Of::Regular, b"22"),
        member("x/hmz.toml", Of::Regular, TEXT.as_bytes()),
        vec![0; 1024],
    ];
    let file = held.file("x.tar.gz", &gzipped(&whole.concat()));
    assert_eq!(peeked(&file).unwrap().unwrap(), TEXT);
    let at = opened(&held.places, &file).unwrap();
    for (name, long) in [
        ("big".to_owned(), 3 << 20),
        (format!("{gnu}gnu.py"), 1),
        (format!("{pax}pax.py"), 2),
    ] {
        assert_eq!(at.join(&name).metadata().unwrap().len(), long, "{name}");
    }
}

proptest! {
    #![proptest_config(ProptestConfig { cases: 300, ..ProptestConfig::default() })]

    /// Whatever an archive names its members, nothing is written outside of where
    /// it is unpacked, and nothing of one that is refused is left.
    #[test]
    fn nothing_is_unpacked_outside(
        names in prop::collection::vec("[./\\\\a:]{1,9}", 1..5),
        links in prop::collection::vec(prop::bool::weighted(0.1), 5),
    ) {
        let held = Fixture::new();
        let mut whole = member(FILE, tar::EntryType::Regular, TEXT.as_bytes());
        for (name, link) in names.iter().zip(links) {
            let kind = if link { tar::EntryType::Symlink } else { tar::EntryType::Regular };
            whole.extend(member(name, kind, b"x"));
        }
        whole.extend([0; 1024]);
        let file = held.file("x.tar", &whole);
        let _ = opened(&held.places, &file);
        let mut outside = walkdir::WalkDir::new(held.root.path()).into_iter().flatten();
        let cache = held.places.cache.join("archives");
        let inside = outside.all(|one| {
            let at = one.path();
            let kept = at.starts_with(&cache) && !one.path_is_symlink();
            kept || at == file || cache.starts_with(at) || held.places.machine.starts_with(at)
        });
        prop_assert!(inside);
        prop_assert_eq!(held.left(), 0);
    }
}
