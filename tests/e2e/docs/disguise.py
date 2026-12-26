"""What the pictures say of the machine they are taken on: a made-up one, and nothing of it.

The daemon asks the system what its machine is called and has, and nothing a scene stages is
told to it. So the made-up machine is put in where a picture is drawn: `SCRIPT` has a page say
it, `line` a line of a terminal, and `tells` finds what is left of the real one, which `shots`
refuses to write.
"""

from __future__ import annotations

import json
import os
import re
import socket
from typing import TYPE_CHECKING

import psutil

if TYPE_CHECKING:
    from rich.text import Text

#: The made-up machine: its name, its CPUs, and its memory in bytes.
HOST = "studio"
CPUS = 8
MEMORY = 16 * 1024**3

#: This machine's own name, asked for before a scene makes one up.
_REAL = socket.gethostname()

#: The name again as one word: what a backup's directory is called after.
_SHORT = _REAL.split(".", maxsplit=1)[0]


def _memory(size: int) -> list[str]:
    """How the interfaces write a machine's memory: to a tenth of a GiB, and to a whole one."""
    held = size / 1024**3
    exact = f"{held:.0f}" if held.is_integer() else f"{held:.1f}"
    return list(dict.fromkeys((exact, f"{round(held)}")))


def _rules(host: str, cpus: set[int], memory: int) -> list[tuple[str, str]]:
    """What is looked for, in the regular expressions Python and a page both read, and what for.

    The name wherever it stands as a word. What the machine has only where the two are said
    together, since a flow asks for so many CPUs and so much memory too.
    """
    mine = f"{MEMORY // 1024**3}"
    held = _memory(memory)
    either = "|".join(re.escape(one) for one in (*held, mine))
    others = "|".join(re.escape(one) for one in held if one != mine)
    return [
        *(
            (rf"(?<![a-z0-9]){re.escape(one)}(?![a-z0-9])", HOST)
            for one in dict.fromkeys((host, host.split(".", maxsplit=1)[0]))
            if one.lower() not in ("", "localhost", HOST)
        ),
        *(
            (rf"(?<![\d.]){count}(?= cpus? · (?:{either}) GiB)", f"{CPUS}")
            for count in sorted(cpus - {CPUS})
        ),
        *(
            (rf"(?<= {said} · )(?:{others})(?= GiB)", mine)
            for said in ("cpu", "cpus")
            if others
        ),
    ]


_RULES = _rules(
    _REAL,
    {os.cpu_count() or CPUS, psutil.cpu_count() or CPUS},
    psutil.virtual_memory().total,
)
_FOUND = [(re.compile(said, re.IGNORECASE), instead) for said, instead in _RULES]

#: Has a page say the made-up machine in place of this one, whenever it writes either: run in
#: it before any script of its own.
SCRIPT = """((rules) => {
  const known = rules.map(([said, instead]) => [new RegExp(said, 'gi'), instead])
  const made = (text) => known.reduce((was, [said, instead]) => was.replace(said, instead), text)
  const named = ['title', 'placeholder', 'aria-label', 'data-tip']
  const names = (one) => {
    for (const name of named) {
      const said = one.getAttribute(name)
      if (said && made(said) !== said) one.setAttribute(name, made(said))
    }
  }
  const change = (node) => {
    if (node.nodeType === Node.TEXT_NODE) {
      if (made(node.data) !== node.data) node.data = made(node.data)
    } else if (node.nodeType === Node.ELEMENT_NODE && !/^(SCRIPT|STYLE)$/.test(node.tagName)) {
      names(node)
      node.childNodes.forEach(change)
    }
  }
  new MutationObserver((records) => {
    for (const one of records) {
      if (one.type === 'attributes') names(one.target)
      else if (one.type === 'characterData') change(one.target)
      else one.addedNodes.forEach(change)
    }
  }).observe(document, {
    subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: named,
  })
})(%s);
""" % json.dumps(_RULES)  # noqa: UP031 -- the script is full of braces


def text(said: str) -> str:
    """What was said, of the made-up machine."""
    for found, instead in _FOUND:
        said = found.sub(instead, said)
    return said


def line(said: Text) -> Text:
    """A line of a terminal, of the made-up machine, its columns where they were.

    What a name is shorter or longer by is taken up by the first gap after it: two spaces or
    more, or the edge of a box.
    """
    from rich.text import Text

    for found, instead in _FOUND:
        at = 0
        while one := found.search(said.plain, at):
            was, after = said[one.start() : one.end()], said[one.end() :]
            put = Text(instead, style=was.style)
            for span in was.spans:
                if span.start == 0:
                    put.stylize(span.style)
            spare = len(was) - len(instead)
            if gap := re.search(r"  +| ?(?=[│┃┊|])", after.plain):
                start, end = gap.span()
                kept = max(end - start + spare, 1)
                after = after[:start] + Text(" " * kept) + after[end:]
            said = said[: one.start()] + put + after
            at = one.start() + len(instead)
    return said


def tells(said: str) -> str | None:
    """What is said of this machine as it is, or None.

    Its name is found too where it was wrapped onto two lines, and where it was cut short with
    an ellipsis.
    """
    for found, _ in _FOUND:
        if one := found.search(said):
            return one.group()
    names = [one for one in (_REAL, _SHORT) if one.lower() not in ("localhost", HOST)]
    together = re.sub(r"\s+", "", said).lower()
    for name in names:
        if len(name) >= 8 and name.lower() in together:
            return name
        for cut in re.findall(r"([\w.-]{4,})(?:…|\.\.\.)", said):
            if name.lower().startswith(cut.lower()):
                return str(cut)
    return None
