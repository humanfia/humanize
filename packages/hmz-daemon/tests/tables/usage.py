"""Writes `usage.json`: what the Python daemon says was spent on each day, across odd dates.

Run on a checkout of the Python daemon, with a home of its own, by the Python that has it
installed: `python usage.py > usage.json`. `src/epic/spend.rs` holds the Rust one to it.
"""

import datetime
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from hmz.runtime.epic import spend

#: Beside midnights that end a year, a month and the day before or after a leap day, and where
#: clocks are changed; one of a century that leaps, and one of a century that does not.
NOWS = [
    "2027-12-31T23:59:59.999Z",
    "2028-01-01T00:00:00.000Z",
    "2028-02-28T23:59:59.999Z",
    "2028-02-29T00:00:00.000Z",
    "2028-02-29T23:59:59.999Z",
    "2028-03-01T00:00:00.000Z",
    "2027-03-01T00:00:00.000Z",
    "2000-03-01T12:00:00.000Z",
    "2100-03-01T12:00:00.000Z",
    "2027-03-28T01:30:00.000Z",
    "2027-10-31T01:30:00.000Z",
    "2027-05-01T00:00:00.001Z",
]


def row(now: str, days: int) -> dict[str, Any]:
    """The runs begun on both sides of each midnight there, and one after `now`."""
    at = datetime.datetime.fromisoformat(now)
    midnight = at.replace(hour=0, minute=0, second=0, microsecond=0)
    moments = [at + datetime.timedelta(hours=30)]
    for back in (0, 1, 2, 27, 28, 29, 30, 364, 365):
        day = midnight - datetime.timedelta(days=back)
        moments += [day, day - datetime.timedelta(milliseconds=1)]
    runs = []
    for number, moment in enumerate(moments):
        began = moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        cost = {} if number % 7 == 3 else {"cost": 2.0**-number}
        spent = {"output_tokens": number, "seconds": number / 4, **cost}
        runs.append({"began": began, "flow": f"flow{number % 3}", "spent": spent})
    nowhere = Path("/nowhere/epic")
    of = [SimpleNamespace(**one, kind="chat", how="done", at=nowhere) for one in runs]
    said = spend.spending(of, days, at)
    # The days nothing was spent on are only counted.
    spent_on = [one for one in said["days"] if one["runs"]]
    return {
        "now": now,
        "days": days,
        "runs": runs,
        "first": said["days"][0]["day"],
        "count": len(said["days"]),
        "spent_on": spent_on,
        "whole": said["whole"],
        "ended": said["ended"],
    }


def main() -> None:
    rows = [row(now, days) for now in NOWS for days in (1, 2, 30, 365)]
    json.dump(rows, sys.stdout, separators=(",", ":"))
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
