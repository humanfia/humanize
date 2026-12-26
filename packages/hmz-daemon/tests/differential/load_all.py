"""`load_all.py <part>x<rounds>[,NAME=value]...`: each part of both sides, one after the other, and how they compare."""
import json, os, statistics, subprocess, sys, tempfile, time
from pathlib import Path
HERE = Path(__file__).parent
SIDES = os.environ.get("ONLY", "python rust").split()
def flat(o, at=""):
    if isinstance(o, dict) and "daemon" in o and "others" in o:
        d, more = o["daemon"] or {}, o["others"]
        for k in ("rss", "pss", "threads", "fds", "cpu", "cpu%"):
            if k in d: yield f"{at}: daemon {k}", d[k]
        yield f"{at}: other processes", len(more)
        yield f"{at}: their pss", sum(x[2]["pss"] for x in more)
        yield f"{at}: their open files", sum(x[2]["fds"] for x in more)
        yield f"{at}: their cpu", round(sum(x[2]["cpu"] for x in more), 1)
        if more and "cpu%" in more[0][2]: yield f"{at}: their cpu%", round(sum(x[2].get("cpu%", 0) for x in more), 2)
    elif isinstance(o, dict):
        for k, v in o.items(): yield from flat(v, f"{at}, {k}" if at else str(k))
    elif isinstance(o, list) and o and all(isinstance(x, (int, float)) for x in o):
        for x in o: yield at, x
    elif isinstance(o, (int, float)) and not isinstance(o, bool): yield at, o
    else: yield at, json.dumps(o)
def say(v):
    n = [x for x in v if isinstance(x, (int, float))]
    if not n: return " / ".join(dict.fromkeys(v))[:1500], None
    m = statistics.median(n); f = lambda x: f"{x:.3g}" if x < 100 else f"{x:.0f}"
    return f"{f(m)} [{f(min(n))}-{f(max(n))}]", m
for spec in sys.argv[1:]:
    what, *env = spec.split(","); part, rounds = what.split("x"); env = dict(e.split("=") for e in env)
    held = {}
    for n in range(int(rounds)):
        for side in SIDES if n % 2 == 0 else SIDES[::-1]:
            with tempfile.NamedTemporaryFile() as to:
                t = time.monotonic()
                ran = subprocess.run([sys.executable, str(HERE / "load.py"), "python" if side == "python" else "rust", part, to.name], env={**os.environ, **env, **({"HMZ_DAEMON": os.environ[side.upper()]} if side.upper() in os.environ else {})}, capture_output=True, text=True, timeout=900)
                said = Path(to.name).read_text(); print(f"-- {side} part {part} {n + 1}: {time.monotonic() - t:.0f} s", ran.stdout[-2500:], ran.stderr[-2500:], flush=True)
                for k, v in flat(json.loads(said or '{"raised": "nothing said"}')): held.setdefault(k, {}).setdefault(side, []).append(v)
    print(f"\n===== part {part}, {rounds} rounds, {env}")
    print("| what |", " | ".join(SIDES), "| to the first |")
    for k, by in held.items():
        told = [say(by.get(side, ["-"])) for side in SIDES]
        if all(m is None for _, m in told) and sum(len(t) for t, _ in told) > 90:
            print(k, *(f"\n    {side}: {t}" for side, (t, _) in zip(SIDES, told)))
            continue
        first = told[0][1]
        print("|", k, "|", " | ".join(t for t, _ in told), "|", ", ".join(f"{m / first:.2f}" for _, m in told[1:] if first and m is not None), "|")
    print(flush=True)
