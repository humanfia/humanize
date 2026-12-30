"""Makes an index of the wheels of packages in a directory, for what installs them to ask no other.

    wheels.py <directory> <name of a package>...

Each is made of its sources in this repository, or of what is installed beside this Python, and so
is all that it depends on. `tiny`, which is in neither, says `tiny.SAID`, and so does its program.
"""

import re
import sys
import tomllib
import zipfile
from importlib import metadata
from pathlib import Path

PACKAGES = Path(__file__).parents[4]
#: Those of this repository, by the directory of each.
OURS = {"hmz-flowrt": "hmz-flowrt", "hmz-sdk": "hmz-sdk-python"}
PURE = "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n"


def listed(index: Path, name: str) -> Path:
    """The directory of the index for a package."""
    to = index / name
    to.mkdir(parents=True, exist_ok=True)
    return to


def packed(
    to: Path, name: str, version: str, needs: list[str], files: dict[str, bytes]
) -> None:
    stem = f"{name.replace('-', '_')}-{version}"
    said = [
        f"Name: {name}",
        f"Version: {version}",
        *(f"Requires-Dist: {one}" for one in needs),
    ]
    at = f"{stem}.dist-info"
    with zipfile.ZipFile(to / f"{stem}-py3-none-any.whl", "w") as made:
        for path, text in files.items():
            made.writestr(path, text)
        made.writestr(f"{at}/METADATA", "\n".join(["Metadata-Version: 2.1", *said, ""]))
        made.writestr(f"{at}/WHEEL", PURE)
        made.writestr(f"{at}/RECORD", "")


def of_ours(to: Path, name: str) -> list[str]:
    at = PACKAGES / OURS[name]
    said = tomllib.loads((at / "pyproject.toml").read_text())["project"]
    sources = at / "src"
    files = {
        str(one.relative_to(sources)): one.read_bytes()
        for one in sorted(sources.rglob("*"))
        if one.is_file() and one.suffix != ".pyc"
    }
    packed(to, name, said["version"], said["dependencies"], files)
    return said["dependencies"]


def of_installed(to: Path, name: str) -> list[str]:
    try:
        one = metadata.distribution(name)
    except metadata.PackageNotFoundError:
        # For another Python or platform than this.
        return []
    tags = re.findall(r"^Tag: (.*)$", one.read_text("WHEEL") or "", re.MULTILINE)
    parts = [sorted({tag.split("-")[at] for tag in tags}) for at in range(3)]
    stem = f"{re.sub(r'[-_.]+', '_', one.metadata['Name'])}-{one.version}"
    # Named by each tag it has, as one of several is.
    whole = to / f"{stem}-{'-'.join('.'.join(part) for part in parts)}.whl"
    left = ("INSTALLER", "REQUESTED", "direct_url.json", ".pyc")
    with zipfile.ZipFile(whole, "w") as made:
        for file in one.files or []:
            # What it has beside its modules, as its programs, is made as it is installed.
            if ".." not in file.parts and not file.name.endswith(left):
                made.write(str(file.locate()), str(file))
    return one.requires or []


def main() -> None:
    index = Path(sys.argv[1])
    asked, made = sys.argv[2:], set[str]()
    while asked:
        name = re.sub(r"[-_.]+", "-", asked.pop()).lower()
        if name in made:
            continue
        made.add(name)
        to = listed(index, name)
        if name == "tiny":
            text = b'SAID = "tiny is here"\ndef says(): print(SAID, "as a program")\n'
            says = b"[console_scripts]\ntiny = tiny:says\n"
            files = {"tiny.py": text, "tiny-1.2.dist-info/entry_points.txt": says}
            packed(to, name, "1.2", [], files)
            continue
        needs = (of_ours if name in OURS else of_installed)(to, name)
        needs = [one for one in needs if not re.search(r"\bextra\s*==", one)]
        asked += [re.split(r"[^\w.-]", one, maxsplit=1)[0] for one in needs]
    for of in index.iterdir():
        links = [f'<a href="{one.name}">{one.name}</a>' for one in of.iterdir()]
        (of / "index.html").write_text("<!DOCTYPE html>\n" + "\n".join(links))


if __name__ == "__main__":
    main()
