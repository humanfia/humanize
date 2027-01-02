"""What an `hmz.toml` says, opening the archive holding one, and searching a tree for them."""

from __future__ import annotations

import io
import stat
import tarfile
import zipfile
from typing import TYPE_CHECKING

import pytest

from hmz.drivers.manifest import (
    ARCHIVES,
    FILE,
    Entry,
    Flow,
    ManifestError,
    Ref,
    Source,
    archived,
    followed,
    loads,
    opened,
    read,
    scan,
    source,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

FLOW = """\
format = "0"
type = "flow"
id = "ralph_loop"
name = "Ralph loop"
description = "Loops."
url = "git+https://github.com/humanfia/ralph-loop-flow@v1.2.0#."

[entries.main]
function = "loop:ralph"
name = "Ralph"
description = "The loop."

[entries.init]
function = "__init__:main"
"""

#: What a flowverse's `hmz.toml` said, a type there is no more.
FLOWVERSE = """\
format = "0"
type = "flowverse"
name = "Team flows"
url = "git+https://github.com/team/flowverse"
flows = "flows"
"""


def flow(at: Path, flow_id: str = "demo") -> Path:
    """A flow's directory, with its `hmz.toml` and the module its entry point is in."""
    at.mkdir(parents=True, exist_ok=True)
    (at / FILE).write_text(FLOW.replace("ralph_loop", flow_id))
    (at / "loop.py").write_text("def ralph(): ...\n")
    return at


def ref(at: Path, of: str = "flow", where: str = "example.com/team/flows") -> Path:
    """A ref's directory: to a flow, `where` is its id; to anything else, its url."""
    at.mkdir(parents=True, exist_ok=True)
    key = "id" if of == "flow" else "url"
    (at / FILE).write_text(
        f'format = "0"\ntype = "ref"\n\n[ref]\nof = "{of}"\n{key} = "{where}"\n'
    )
    return at


def packed(source_dir: Path, archive: Path, *, top: str | None = None) -> Path:
    """An archive of a directory's files, under `top/` or at its root."""
    files = {
        str(one.relative_to(source_dir)): one.read_bytes()
        for one in sorted(source_dir.rglob("*"))
        if one.is_file()
    }
    return write(
        archive,
        {f"{top}/{name}" if top else name: said for name, said in files.items()},
    )


def write(archive: Path, files: Mapping[str, bytes]) -> Path:
    """An archive holding these files, of the kind its name says."""
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive, "w") as writing:
            for name, said in files.items():
                writing.writestr(name, said)
        return archive
    mode = (
        "w:gz"
        if archive.name.endswith((".tar.gz", ".tgz"))
        else "w:xz"
        if archive.name.endswith(".xz")
        else "w"
    )
    with tarfile.open(archive, mode) as writing:
        for name, said in files.items():
            held = tarfile.TarInfo(name)
            held.size = len(said)
            writing.addfile(held, io.BytesIO(said))
    return archive


@pytest.fixture(autouse=True)
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    kept = tmp_path / "cache"
    monkeypatch.setattr("hmz.drivers._internal.places.cache", lambda: kept)
    return kept


# ------------------------------------------------------------------------ the models


def test_a_flow_reads_with_its_entries() -> None:
    said = loads(FLOW)

    assert isinstance(said, Flow)
    assert (said.id, said.name, said.description) == (
        "ralph_loop",
        "Ralph loop",
        "Loops.",
    )
    assert said.source == Source(
        "git", "https://github.com/humanfia/ralph-loop-flow", "v1.2.0", ""
    )
    main = said.entries["main"]
    assert (main.module, main.attr, main.name, main.description) == (
        "loop",
        "ralph",
        "Ralph",
        "The loop.",
    )
    assert said.entries["init"] == Entry(function="__init__:main")


def test_a_flowverse_is_no_type_at_all() -> None:
    with pytest.raises(ManifestError) as caught:
        loads(FLOWVERSE)

    assert str(caught.value) == (
        "hmz.toml says type = 'flowverse'; it is one of "
        "flow, env-driver, harness-driver, ref"
    )


@pytest.mark.parametrize(
    ("of", "url", "read_as"),
    [
        ("env-driver", "./there", Source("path", "./there", None, "")),
        (
            "harness-driver",
            "git+ssh://git@example.com/team/drivers.git@main#sub/dir",
            Source("git", "ssh://git@example.com/team/drivers.git", "main", "sub/dir"),
        ),
        (
            "env-driver",
            "https://example.com/a.tar.xz",
            Source("archive", "https://example.com/a.tar.xz", None, ""),
        ),
        (
            "harness-driver",
            "git+https://example.com/my-cli-driver",
            Source("git", "https://example.com/my-cli-driver", None, ""),
        ),
    ],
)
def test_a_ref_reads_its_url(of: str, url: str, read_as: Source) -> None:
    said = loads(f'format = "0"\ntype = "ref"\n\n[ref]\nof = "{of}"\nurl = "{url}"\n')

    assert isinstance(said, Ref)
    assert (said.type, said.of, said.url, said.id) == ("ref", of, url, "")
    assert said.source == read_as


def test_a_ref_to_a_flow_names_it_by_its_id() -> None:
    said = loads(
        'format = "0"\ntype = "ref"\n\n[ref]\nof = "flow"\n'
        'id = "github.com/humanfia/flows//ralph_loop@v1"\ndescription = "Loops."\n'
    )

    assert isinstance(said, Ref)
    assert (said.of, said.id, said.url) == (
        "flow",
        "github.com/humanfia/flows//ralph_loop@v1",
        "",
    )
    assert said.ref.description == "Loops."
    with pytest.raises(ValueError, match="a url is empty"):
        _ = said.source


def test_a_ref_to_a_flowverse_is_refused_as_of_no_type_there_is() -> None:
    with pytest.raises(ManifestError) as caught:
        loads(
            'format = "0"\ntype = "ref"\n\n[ref]\nof = "flowverse"\n'
            'url = "git+https://example.com/team/verse"\n'
        )

    assert str(caught.value) == (
        "hmz.toml (ref): ref.of: Input should be 'flow', 'env-driver' or "
        "'harness-driver'"
    )


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ('[ref]\nof = "ref"\nurl = "./x"\n', "of"),
        ('[ref]\nof = "harness"\nurl = "./x"\n', "of"),
        ('[ref]\nurl = "./x"\n', "of"),
        ('[ref]\nof = "flow"\n', "ref.id: Field required"),
        ('[ref]\nof = "flow"\nurl = "./x"\n', "ref.id: Field required"),
        ('[ref]\nof = "flow"\nid = " "\n', "ref.id: String should have at least 1"),
        ('[ref]\nof = "env-driver"\n', "ref.url: Field required"),
        ('[ref]\nof = "harness-driver"\nid = "x"\n', "ref.url: Field required"),
        ('url = "./x"\n', "ref"),
        ('[ref]\nof = "env-driver"\nurl = "ftp://x/y"\n', "is not git"),
    ],
)
def test_a_ref_said_wrong_is_refused(text: str, why: str) -> None:
    with pytest.raises(ManifestError, match=why):
        loads(f'format = "0"\ntype = "ref"\n{text}')


@pytest.mark.parametrize("old", ["flow-ref", "flowverse-ref", "env-driver-ref"])
def test_a_type_of_before_is_refused(old: str) -> None:
    with pytest.raises(ManifestError, match=f"type = '{old}'"):
        loads(f'format = "0"\ntype = "{old}"\nurl = "./x"\n')


def test_followed_takes_only_what_the_ref_says() -> None:
    flow_ = loads(FLOW)
    ref_ = loads('format = "0"\ntype = "ref"\n[ref]\nof = "flow"\nid = "a.example/x"\n')

    assert followed("flow", flow_, "x") is flow_
    with pytest.raises(
        ManifestError, match="x is a flow, not the env-driver its ref says"
    ):
        followed("env-driver", flow_, "x")
    with pytest.raises(ManifestError, match="never on to another"):
        followed("flow", ref_, "x")


def test_a_flow_is_published_nowhere_on_this_machine() -> None:
    with pytest.raises(ManifestError, match="url"):
        loads(
            FLOW.replace(
                "git+https://github.com/humanfia/ralph-loop-flow@v1.2.0#.", "./x"
            )
        )


def test_format_as_a_number_says_how_it_is_written() -> None:
    with pytest.raises(ManifestError, match=r'format = "0"'):
        loads(FLOW.replace('format = "0"', "format = 0"))


def test_another_format_is_refused() -> None:
    with pytest.raises(ManifestError, match="format"):
        loads(FLOW.replace('format = "0"', 'format = "1"'))


def test_no_format_is_refused() -> None:
    with pytest.raises(ManifestError, match="format"):
        loads(FLOW.replace('format = "0"\n', ""))


@pytest.mark.parametrize(
    ("type_line", "why"),
    [('type = "plugin"', "'plugin'"), ("", "no type")],
)
def test_a_type_is_one_of_four(type_line: str, why: str) -> None:
    with pytest.raises(ManifestError, match=why) as caught:
        loads(FLOW.replace('type = "flow"', type_line))

    assert "flow, env-driver, harness-driver, ref" in str(caught.value)


@pytest.mark.parametrize("flow_id", ["Ralph", "1x", "a.b", "a b", ""])
def test_an_id_is_lower_case(flow_id: str) -> None:
    with pytest.raises(ManifestError, match="not a flow id"):
        loads(FLOW.replace('id = "ralph_loop"', f'id = "{flow_id}"'))


def test_a_flow_declares_an_entry_point() -> None:
    with pytest.raises(ManifestError, match="at least one entry point"):
        loads(FLOW.split("[entries.main]", maxsplit=1)[0] + "entries = {}\n")


def test_an_entry_key_is_a_flow_name() -> None:
    with pytest.raises(ManifestError, match="not an entry key"):
        loads(FLOW.replace("[entries.main]", '[entries."a:b"]'))


@pytest.mark.parametrize(
    "function", ["loop", "loop:", ":ralph", "a..b:c", "1x:f", "class:f"]
)
def test_a_function_is_module_and_attribute(function: str) -> None:
    with pytest.raises(ManifestError, match="not <module>:<function>"):
        loads(FLOW.replace('"loop:ralph"', f'"{function}"'))


def test_a_dotted_module_reads() -> None:
    said = loads(FLOW.replace('"loop:ralph"', '"pkg.loop:ralph"'))

    assert isinstance(said, Flow)
    assert said.entries["main"].module == "pkg.loop"


def test_keys_nobody_knows_are_let_through() -> None:
    assert isinstance(
        loads(FLOW.replace('type = "flow"', 'type = "flow"\nlater = 1')), Flow
    )


def test_text_that_is_not_toml_says_so() -> None:
    with pytest.raises(ManifestError, match="not TOML"):
        loads("format = ")


# ------------------------------------------------------------------------ urls


@pytest.mark.parametrize(
    ("url", "read_as"),
    [
        (
            "git+https://github.com/a/b",
            Source("git", "https://github.com/a/b", None, ""),
        ),
        (
            "git+https://github.com/a/b@v1.0.0#flows/x/",
            Source("git", "https://github.com/a/b", "v1.0.0", "flows/x"),
        ),
        ("git+file:///srv/repo#.", Source("git", "file:///srv/repo", None, "")),
        (
            "git+https://example.com/@scope/repo@v1",
            Source("git", "https://example.com/@scope/repo", "v1", ""),
        ),
        (
            "git+https://github.com/a/b@feat/x#flows/y",
            Source("git", "https://github.com/a/b", "feat/x", "flows/y"),
        ),
        (
            "git+https://example.com/@scope/repo@users/me/try",
            Source("git", "https://example.com/@scope/repo", "users/me/try", ""),
        ),
        (
            "git+ssh://git@example.com/a/b.git",
            Source("git", "ssh://git@example.com/a/b.git", None, ""),
        ),
        (
            "https://example.com/dl/a%20b.zip",
            Source("archive", "https://example.com/dl/a%20b.zip", None, ""),
        ),
    ],
)
def test_a_url_reads(url: str, read_as: Source) -> None:
    assert source(url) == read_as


@pytest.mark.parametrize(
    "url",
    [
        "",
        "git+ftp://example.com/a",
        "git+https:///a",
        "git+https://example.com/",
        "git+https://example.com/a@",
        "git+https://example.com/a#../up",
        "git+https://example.com/a#/abs/../../x",
        "https://example.com/page",
        "https://example.com/a.zip#sub",
        "ftp://example.com/a.zip",
        "http://example.com/a.zip",
        "./local",
    ],
)
def test_a_url_that_is_none_of_them_is_refused(url: str) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        source(url)


def test_a_path_is_a_ref_s_only() -> None:
    assert source("~/flows/x", local=True) == Source("path", "~/flows/x", None, "")
    with pytest.raises(ValueError, match="or a path"):
        source("ftp://example.com/x", local=True)


def test_a_path_is_taken_from_where_it_is_written(tmp_path: Path) -> None:
    assert source("x/y", local=True).at(tmp_path) == tmp_path / "x/y"
    assert source("/abs", local=True).at(tmp_path).as_posix() == "/abs"
    with pytest.raises(ValueError, match="not a path"):
        source("git+https://example.com/a").at(tmp_path)


# ------------------------------------------------------------------------ read


def test_read_reads_a_directory_s_manifest(tmp_path: Path) -> None:
    assert read(flow(tmp_path / "f")) == loads(FLOW.replace("ralph_loop", "demo"))


def test_read_says_a_directory_has_none(tmp_path: Path) -> None:
    with pytest.raises(ManifestError, match=f"has no {FILE}"):
        read(tmp_path)


def test_read_says_a_manifest_is_not_utf8(tmp_path: Path) -> None:
    (tmp_path / FILE).write_bytes(b"\xff\xfe")

    with pytest.raises(ManifestError, match="UTF-8"):
        read(tmp_path)


# ------------------------------------------------------------------------ archives


def test_archived_knows_the_archives(tmp_path: Path) -> None:
    assert all(archived(tmp_path / f"a{one}") for one in ARCHIVES)
    assert archived(tmp_path / "A.TAR.GZ")
    assert not archived(tmp_path / "a.gz")


def test_a_directory_is_itself(tmp_path: Path, cache: Path) -> None:
    assert opened(tmp_path) == tmp_path
    assert not cache.exists()


@pytest.mark.parametrize("suffix", ARCHIVES)
@pytest.mark.parametrize("top", [None, "demo-1.0"])
def test_an_archive_opens_to_the_same_flow(
    suffix: str, top: str | None, tmp_path: Path, cache: Path
) -> None:
    made = flow(tmp_path / "src")
    archive = packed(made, tmp_path / f"demo{suffix}", top=top)

    root = opened(archive)

    assert read(root) == read(made)
    assert (root / "loop.py").read_text() == "def ralph(): ...\n"
    assert root.is_relative_to(cache / "archives")
    assert opened(archive) == root
    assert [one.name for one in (cache / "archives").iterdir()] == [
        (root if top is None else root.parent).name
    ]


def test_an_archive_beside_litter_still_opens(tmp_path: Path) -> None:
    archive = write(
        tmp_path / "a.zip",
        {"top/hmz.toml": FLOW.encode(), "__MACOSX/._top": b"", ".DS_Store": b""},
    )

    assert read(opened(archive)).type == "flow"


def test_an_archive_with_no_manifest_is_refused(tmp_path: Path) -> None:
    archive = write(tmp_path / "a.tar.gz", {"one/hmz.toml": b"", "two/x": b""})

    with pytest.raises(ManifestError, match=f"no {FILE}"):
        opened(archive)


@pytest.mark.parametrize("name", ["../evil", "/abs", "a/../../evil", "C:/x"])
def test_a_zip_member_outside_it_is_refused(
    name: str, tmp_path: Path, cache: Path
) -> None:
    archive = write(tmp_path / "a.zip", {FILE: FLOW.encode(), name: b"x"})

    with pytest.raises(ManifestError, match="outside it"):
        opened(archive)

    assert list((cache / "archives").iterdir()) == []
    assert not (tmp_path / "evil").exists()


def test_a_zip_link_is_refused(tmp_path: Path) -> None:
    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as writing:
        writing.writestr(FILE, FLOW)
        link = zipfile.ZipInfo("link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        writing.writestr(link, "/etc/passwd")

    with pytest.raises(ManifestError, match="a link"):
        opened(archive)


@pytest.mark.parametrize("name", ["../evil", "/abs"])
def test_a_tar_member_outside_it_is_refused(
    name: str, tmp_path: Path, cache: Path
) -> None:
    archive = write(tmp_path / "a.tar", {FILE: FLOW.encode(), name: b"x"})

    with pytest.raises(ManifestError, match="outside it"):
        opened(archive)

    assert list((cache / "archives").iterdir()) == []


def tarred(archive: Path, members: list[tuple[str, bytes | str]]) -> Path:
    """A tar of these members in this order: bytes for a file, a string for a link to it."""
    with tarfile.open(archive, "w") as writing:
        for name, said in members:
            held = tarfile.TarInfo(name)
            if isinstance(said, str):
                held.type = tarfile.SYMTYPE
                held.linkname = said
                writing.addfile(held)
            else:
                held.size = len(said)
                writing.addfile(held, io.BytesIO(said))
    return archive


def test_a_tar_link_is_refused(tmp_path: Path) -> None:
    archive = tarred(
        tmp_path / "a.tar", [("real.toml", FLOW.encode()), (FILE, "real.toml")]
    )

    with pytest.raises(ManifestError, match="a link"):
        opened(archive)
    assert "a link" in scan(tmp_path, ALL, REFS)[1][0].why


def test_a_file_held_twice_is_refused(tmp_path: Path) -> None:
    archive = tarred(
        tmp_path / "a.tar",
        [
            (FILE, FLOW.encode()),
            ("./" + FILE, FLOW.replace("ralph_loop", "x").encode()),
        ],
    )

    with pytest.raises(ManifestError, match="twice"):
        opened(archive)
    assert "twice" in scan(tmp_path, ALL, REFS)[1][0].why


def test_a_zip_member_named_absolute_is_skipped_by_a_search(tmp_path: Path) -> None:
    with zipfile.ZipFile(tmp_path / "a.zip", "w") as writing:
        # ZipFile.writestr strips a leading /, so the name is set after.
        info = zipfile.ZipInfo("x")
        writing.writestr(info, FLOW)
        info.filename = "/" + FILE

    found, skipped = scan(tmp_path, ALL, REFS)

    assert found == []
    assert [one.at for one in skipped] == [tmp_path / "a.zip"]


def test_a_broken_archive_is_refused(tmp_path: Path) -> None:
    archive = tmp_path / "a.tar.xz"
    archive.write_bytes(b"not xz")

    with pytest.raises(ManifestError, match="not an archive Humanize can read"):
        opened(archive)


def test_a_file_that_is_no_archive_is_refused(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("x")

    with pytest.raises(ManifestError, match="neither a directory nor an archive"):
        opened(tmp_path / "a.txt")
    with pytest.raises(ManifestError, match="neither a directory nor an archive"):
        opened(tmp_path / "missing.zip")


# ------------------------------------------------------------------------ scan


ALL = {"flow"}
REFS = {"flow", "env-driver"}


def test_scan_finds_entries_and_says_why_it_skipped(tmp_path: Path) -> None:
    root = tmp_path / "flows"
    flow(root / "a" / "b" / "demo")
    flow(root / "a" / "b" / "demo" / "inner", "inner")
    ref(root / "theirs")
    (root / "bad").mkdir(parents=True)
    (root / "bad" / FILE).write_text('format = "0"\ntype = "flow"\nid = "Bad"\n')
    packed(flow(tmp_path / "src", "packed"), root / "c" / "packed.tar.gz", top="packed")
    flow(root / ".hidden" / "x")
    flow(root / "_private" / "x")
    write(root / "notes.zip", {"readme.md": b"hi"})
    (root / "readme.md").write_text("hi")

    found, skipped = scan(root, ALL, REFS)

    assert [(one.at, one.manifest.type) for one in found] == [
        (root / "a" / "b" / "demo", "flow"),
        (root / "c" / "packed.tar.gz", "flow"),
        (root / "theirs", "ref"),
    ]
    packed_flow = found[1].manifest
    assert isinstance(packed_flow, Flow)
    assert packed_flow.id == "packed"
    assert [one.at for one in skipped] == [root / "bad"]
    assert "not a flow id" in skipped[0].why


def test_scan_skips_a_type_not_allowed(tmp_path: Path) -> None:
    ref(tmp_path / "driver", "env-driver", "git+https://example.com/v")

    found, skipped = scan(tmp_path, {"flow"}, {"flow"})

    assert found == []
    assert skipped[0].at == tmp_path / "driver"
    assert (
        "a ref to an env-driver is not taken here, only flow, a ref to a flow"
        in skipped[0].why
    )


def test_scan_skips_a_flowverse_as_of_no_type_there_is(tmp_path: Path) -> None:
    (tmp_path / "verse").mkdir()
    (tmp_path / "verse" / FILE).write_text(FLOWVERSE)
    ref(tmp_path / "theirs", "flowverse", "git+https://example.com/v")

    found, skipped = scan(tmp_path, ALL, REFS)

    assert found == []
    assert [(one.at, one.why) for one in skipped] == [
        (
            tmp_path / "theirs",
            (
                "hmz.toml (ref): ref.of: Input should be 'flow', 'env-driver' or "
                "'harness-driver'"
            ),
        ),
        (
            tmp_path / "verse",
            (
                "hmz.toml says type = 'flowverse'; it is one of "
                "flow, env-driver, harness-driver, ref"
            ),
        ),
    ]


def test_scan_skips_a_broken_archive(tmp_path: Path) -> None:
    (tmp_path / "x.zip").write_bytes(b"nope")

    found, skipped = scan(tmp_path, ALL, REFS)

    assert found == []
    assert [one.at for one in skipped] == [tmp_path / "x.zip"]
    assert "not an archive" in skipped[0].why


def test_scan_skips_an_archive_with_a_bad_manifest(tmp_path: Path) -> None:
    write(tmp_path / "x.zip", {FILE: b'format = 0\ntype = "flow"\n'})

    found, skipped = scan(tmp_path, ALL, REFS)

    assert found == []
    assert 'format = "0"' in skipped[0].why


def test_scan_of_nothing_finds_nothing(tmp_path: Path) -> None:
    assert scan(tmp_path / "missing", ALL) == ([], [])


def test_scan_does_not_take_its_root_as_an_entry(tmp_path: Path) -> None:
    flow(tmp_path)

    assert scan(tmp_path, ALL, REFS) == ([], [])


def test_scan_goes_round_a_loop_once(tmp_path: Path) -> None:
    flow(tmp_path / "a" / "f")
    (tmp_path / "a" / "loop").symlink_to(tmp_path)

    found, skipped = scan(tmp_path, ALL, REFS)

    assert [one.at for one in found] == [tmp_path / "a" / "f"]
    assert skipped == []


def test_scan_finds_an_entry_once_however_many_links_lead_to_it(tmp_path: Path) -> None:
    flow(tmp_path / "a")
    (tmp_path / "b").symlink_to(tmp_path / "a")

    found, _ = scan(tmp_path, ALL, REFS)

    assert [one.at for one in found] == [tmp_path / "a"]


def test_scan_follows_a_link_out_of_its_root_only_to_an_entry(tmp_path: Path) -> None:
    root = tmp_path / "flows"
    root.mkdir()
    flow(tmp_path / "elsewhere" / "deep" / "f")
    flow(tmp_path / "mine")
    (root / "out").symlink_to(tmp_path / "elsewhere")
    (root / "mine").symlink_to(tmp_path / "mine")

    found, _ = scan(root, ALL, REFS)

    assert [one.at for one in found] == [root / "mine"]
