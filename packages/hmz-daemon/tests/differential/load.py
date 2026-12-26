"""The daemon under load: `load.py <python|rust> <part>...`; one JSON object of findings a part."""
import asyncio, json, os, re, signal, sys, time
from pathlib import Path
W = Path(os.environ.get("LOAD_REPO") or Path(__file__).resolve().parents[4])
D = W / "packages/hmz-daemon/tests/differential"
sys.path.insert(0, str(D))
from sides import Side, protocol
from records import Record, began, journal
from cases.chat import AGENT, standin as standin_

def standin():
    """The stand-in, no two of which write one file at once unless RACE is set."""
    said = standin_()
    assert 'Path("landed.txt.part")' in said
    return said if os.environ.get("RACE") else said.replace('Path("landed.txt.part")', 'Path(f"landed.txt.{os.getpid()}")')

from cases.epic import MANIFEST, WORKS

BUSY = '''

@flow(agents=Agents, envs=Envs, params=Params)
async def busy(task, *, agents, envs, params, ctx):
    """Has some turns, and says something between them."""
    session = await agents.worker.spawn()
    for n in range(5):
        print(f"line {n}")
        await agents.worker.run(f"turn {n}", session=session)
    return {"task": task}
'''
ENTRY = '''
[entries.busy]
function = "__init__:busy"
description = "Has some turns."
'''
HZ = os.sysconf("SC_CLK_TCK")


def flows(on):
    at = on.project / "works"; at.mkdir()
    (at / "__init__.py").write_text(WORKS + BUSY)
    (at / "hmz.toml").write_text(MANIFEST + ENTRY)


class Client:
    n = 0
    async def open(self, on, name="test"):
        self.r, self.w = await asyncio.open_unix_connection(str(on.runtime / "hmz/daemon.sock"), limit=1 << 29)
        self.waits, self.told, self.bell, self.gone = {}, [], asyncio.Event(), False
        self.task = asyncio.create_task(self.reads())
        await self.call("session.hello", protocol=protocol(), client={"name": name, "kind": "cli"})
        return self
    async def reads(self):
        try:
            while line := await self.r.readline():
                at = time.monotonic(); said = json.loads(line)
                if "id" in said and said["id"] in self.waits:
                    self.waits.pop(said["id"]).set_result((at, said))
                elif "params" in said:
                    p = said["params"]
                    self.told.append((at, p.get("sub"), p.get("message", p)))
                    self.bell.set()
        except (ConnectionError, asyncio.CancelledError):
            pass
        self.gone = True; self.bell.set()
        for one in self.waits.values():
            if not one.done(): one.set_exception(ConnectionError("hung up"))
    async def call(self, method, patience=120, **params):
        self.n += 1; n = self.n
        self.waits[n] = asyncio.get_running_loop().create_future()
        fut = self.waits[n]
        self.w.write(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": params}).encode() + b"\n")
        t = time.monotonic()
        _, said = await asyncio.wait_for(fut, patience)
        self.took = time.monotonic() - t
        return said["result"] if "result" in said else {"refused": said["error"]}
    async def until(self, is_it, since=0, patience=120):
        over = time.monotonic() + patience
        while True:
            while since < len(self.told):
                at, sub, m = self.told[since]; since += 1
                if is_it(m): return at, m, since
            if self.gone: raise ConnectionError("hung up")
            self.bell.clear()
            await asyncio.wait_for(self.bell.wait(), max(0.01, over - time.monotonic()))
    def close(self):
        self.task.cancel(); self.w.close()


def procs(on):
    mine = f"XDG_RUNTIME_DIR={on.runtime}".encode(); found = {}
    for one in Path("/proc").glob("[0-9]*"):
        try:
            if mine in (one / "environ").read_bytes().split(b"\0"):
                st = (one / "stat").read_text().rsplit(")", 1)[1].split()
                if st[0] == "Z": continue
                argv = (one / "cmdline").read_bytes().replace(b"\0", b" ").decode().strip()
                stat = (one / "status").read_text()
                smaps = (one / "smaps_rollup").read_text()
                found[int(one.name)] = {
                    "argv": argv[:160], "rss": int(re.search(r"VmRSS:\s+(\d+)", stat)[1]) // 1024,
                    "pss": int(re.search(r"\nPss:\s+(\d+)", smaps)[1]) // 1024,
                    "threads": int(re.search(r"Threads:\s+(\d+)", stat)[1]),
                    "fds": len(os.listdir(one / "fd")), "cpu": (int(st[11]) + int(st[12])) / HZ}
        except (OSError, TypeError): pass
    return found


async def look(on, idle=0.0):
    """The daemon, and everything else of the home; idle CPU over some seconds, in percent."""
    a = procs(on); t = time.monotonic()
    if idle:
        await asyncio.sleep(idle)
        b = procs(on)
        for pid, one in b.items():
            one["cpu%"] = round(100 * (one["cpu"] - a.get(pid, one)["cpu"]) / (time.monotonic() - t), 2)
        a = b
    me = a.pop(on._daemon.pid, None)
    short = lambda o: {k: o[k] for k in ("rss", "pss", "threads", "fds", "cpu", "cpu%") if k in o}
    return {"daemon": me and short(me), "others": [(p, o["argv"].replace(str(on.root), "")[:70], short(o)) for p, o in a.items()]}


def ended(m): return m["type"] == "ended"
def live(m): return m["type"] == "live"
def listens(m): return m["type"] == "asked" and m["mode"] == "listen"


GOOD = {"agents": {"worker": AGENT}, "budget": {"duration": 600}, "task": "hi"}


async def runs_one(c, sub, flow_, **params):
    n = len(c.told); t = time.monotonic()
    said = await c.call("epic.start", sub=sub, flow=flow_, params=params, **GOOD)
    if "refused" in said: raise AssertionError(said)
    answered = c.took
    at, m, _ = await c.until(ended, n)
    if m["how"] != "done": raise AssertionError(m)
    c.told.clear()
    return answered, at - t


async def part1(on):
    """Start, 20 epics of five turns, then many that end at once, clients and hosts that come and go."""
    quick = int(os.environ.get("QUICK", 60)); c = await Client().open(on); where = str(on.project); out = {}
    await asyncio.sleep(2); out["start"] = await look(on, 5)
    sub = (await c.call("epic.attach", workspace=where))["sub"]; await c.until(live)
    took = [await runs_one(c, sub, "./works:busy") for _ in range(int(os.environ.get("BUSY", 20)))]
    out["epic of 5 turns, answered s"], out["epic of 5 turns, ended s"] = ([round(t[i], 3) for t in took] for i in (0, 1))
    await asyncio.sleep(1.5); out["after 20 epics"] = await look(on, 5)
    for k in range(1, 4):
        took = [await runs_one(c, sub, "./works:works", how="returns") for _ in range(quick)]
        await asyncio.sleep(1.5); out[f"after {20 + k * quick} epics"] = await look(on)
        out[f"epic of no turn, ended s, {k}"] = [round(t[1], 3) for t in took]
    for k in range(100):
        o = await Client().open(on); await o.call("epic.attach", workspace=where, slot=""); await o.until(live); o.close()
    await asyncio.sleep(2); out["after 100 clients"] = await look(on)
    for k in range(20):
        await c.call("hosts.open", workspace=where, slot=f"exec:{k:032x}"); await c.call("hosts.stop", workspace=where, slot=f"exec:{k:032x}")
    await asyncio.sleep(2); out["after 20 hosts"] = await look(on, 5)
    c.close(); return out


async def part8(on):
    """Epics each of a host of its own, that come and go."""
    c = await Client().open(on); where = str(on.project); out = {}
    for k in range(1, int(os.environ.get("HOSTS", 45)) + 1):
        sub = (await c.call("epic.attach", workspace=where, slot=f"exec:{k:032x}"))["sub"]; await c.until(live)
        out.setdefault("ended s", []).append(round((await runs_one(c, sub, "./works:works", how="returns"))[1], 3))
        await c.call("epic.detach", sub=sub); c.told.clear()
        if k % int(os.environ.get("EACH", 15)) == 0: await asyncio.sleep(3); out[f"after {k} hosts"] = await look(on)
    c.close(); return out


async def part1h(on):
    """An hour's worth of epics, each of a host of its own, that come and go."""
    c = await Client().open(on); where = str(on.project); rows = []
    for k in range(1, int(os.environ.get("EPICS", 120)) + 1):
        sub = (await c.call("epic.attach", workspace=where, slot=f"exec:{k:032x}"))["sub"]
        said = await c.call("epic.start", sub=sub, flow="./works:busy", **GOOD)
        if "refused" in said: raise AssertionError(said)
        await c.until(ended); await c.call("epic.detach", sub=sub); c.told.clear()
        if k == 1 or k % 30 == 0:
            await asyncio.sleep(4); rows.append((k, await look(on)))
    c.close(); return rows


KINDS = {}
def whole(name, clients, sub_of):
    """What each client of one host was told, held to the others'."""
    says = []
    seqs = []
    for c, sub in zip(clients, sub_of):
        got = [m for _, s, m in c.told if s == sub and "seq" in m and m["type"] not in ("live", "welcome")]
        seq = [m["seq"] for m in got]
        if seq != sorted(seq): says.append("out of order")
        if len(set(seq)) != len(seq): says.append(f"doubled {len(seq) - len(set(seq))}")
        if seq and seq != list(range(seq[0], seq[0] + len(seq))): says.append(f"gap in {seq[:3]}..{seq[-1]} of {len(seq)}")
        seqs.append((seq[0] if seq else None, seq[-1] if seq else None, len(seq)))
        kinds = [m["type"] for m in got]
        seqs[-1] += (hash(json.dumps(got, sort_keys=True)),)
    if len({s[3] for s in seqs}) != 1: says.append(f"clients differ {[s[:3] for s in seqs]}")
    from collections import Counter
    KINDS[f"{len(got)} {name.split()[0]}"] = dict(Counter(m['type'] + ':' + str(m.get('kind') or m.get('mode') or '') for m in got)), [json.dumps(m)[:400] for m in got if m["type"] in ("printed", "ended") or m.get("kind") == "notice"]
    return [f"{name}: {s}" for s in says], seqs[0][2]


def spread(v): return [round(x, 3) for x in v]


async def part2(on):
    N = int(os.environ.get("AT_ONCE", 20)); where = str(on.project); out = {}; bad = []
    starts, firsts, overs, cstarts, cfirsts, says, count = [], [], [], [], [], [], []
    async def epic(k):
        slot = f"exec:{k + 1:032x}"
        four = [await Client().open(on, f"c{i}") for i in range(4)]
        t0 = time.monotonic()
        subs = [(await c.call("epic.attach", workspace=where, slot=slot))["sub"] for c in four]
        for c in four: await c.until(live)
        ready.append(time.monotonic() - t0)
        gate[0] += 1
        while gate[0] < N: await asyncio.sleep(0.01)
        t = time.monotonic()
        said = await four[0].call("epic.start", sub=subs[0], flow="./works:busy", **GOOD)
        if "refused" in said: raise AssertionError(said)
        starts.append(time.monotonic() - t)
        for c in four:
            at, _, _ = await c.until(lambda m: m["type"] == "event"); firsts.append(at - t)
        for c in four:
            at, m, _ = await c.until(ended); overs.append(at - t)
            if m["how"] != "done": bad.append(f"epic {k}: {m}")
        await asyncio.sleep(1)
        b, n = whole(f"epic {k}", four, subs); bad.extend(b); count.append(n)
        for c in four: c.close()
    async def chat(k):
        while gate[0] < N: await asyncio.sleep(0.01)
        four = [await Client().open(on, f"c{i}") for i in range(4)]
        t = time.monotonic()
        said = await four[0].call("chat.start", workspace=where, agent=AGENT, task="one")
        if "slot" not in said: raise AssertionError(said)
        cstarts.append(time.monotonic() - t); slot = said["slot"]
        subs = [(await c.call("epic.attach", workspace=where, slot=slot))["sub"] for c in four]
        for c in four:
            at, _, _ = await c.until(lambda m: m["type"] == "event"); cfirsts.append(at - t)
        seen = [(await c.until(listens))[2] for c in four]
        for turn in range(5):
            t = time.monotonic()
            await four[turn % 4].call("chat.say", workspace=where, slot=slot, text=f"turn {turn}")
            for i, c in enumerate(four):
                at, _, seen[i] = await c.until(listens, seen[i]); says.append(at - t)
        await asyncio.sleep(1)
        b, n = whole(f"chat {k}", four, subs); bad.extend(b); count.append(n)
        await four[0].call("chat.stop", workspace=where, slot=slot)
        for c in four: c.close()
    gate, ready = [0], []
    t = time.monotonic()
    done = asyncio.gather(*(epic(k) for k in range(N)), *(chat(k) for k in range(N)), return_exceptions=True)
    peak = {}
    async def watch():
        while True:
            l = await look(on); d = l["daemon"]
            for key in ("rss", "threads", "fds"): peak[key] = max(peak.get(key, 0), d[key])
            peak["others"] = max(peak.get("others", 0), len(l["others"]))
            peak["pss of all"] = max(peak.get("pss of all", 0), d["pss"] + sum(o[2]["pss"] for o in l["others"]))
            await asyncio.sleep(1)
    w = asyncio.create_task(watch()); got = await done; w.cancel()
    out["raised"] = [repr(g)[:300] for g in got if g is not None]
    out |= {"whole": round(time.monotonic() - t, 1), "attach (20 hosts at once)": spread(ready), "epic.start answers": starts and spread(starts),
            "epic first event": firsts and spread(firsts), "epic ended": overs and spread(overs), "chat.start answers": cstarts and spread(cstarts),
            "chat first event": cfirsts and spread(cfirsts), "chat turn": says and spread(says), "wrong": bad, "records a host": sorted(count), "peak": peak}
    await asyncio.sleep(5); out["after"] = await look(on); out["kinds"] = {k: v[0] for k, v in KINDS.items()}; out["said"] = [KINDS[k][1] for k in sorted(KINDS, key=lambda k: -int(k.split()[0]))[:2]] if os.environ.get("RACE") else []; os.environ.get("KINDS") and Path(os.environ["KINDS"]).write_text(json.dumps(KINDS, indent=1))
    return out


def recorded(on, where, n, big):
    for k in range(n):
        name = f"20260102T{k // 3600:02}{k // 60 % 60:02}{k % 60:02}.000Z-{k:06x}"
        r = Record(on, name, began(on, workspace=where, task=f"fix number {k}\n" + "why " * 40), where=where)
        opened = {"event": "opened", "at": "2026-01-02T00:00:01.000Z", "agent": "builder", "backend": "claude", "provider": "work", "session": f"s{k}", "name": f"builder-claude@work-s{k}", "where": f"sessions/builder-claude@work-s{k}"}
        r.says(opened, *({"event": "usage", "at": "2026-01-02T00:00:09.000Z", "cost": 0.01 * u, "output_tokens": 100 * u, "seconds": 1.0 * u} for u in range(20)),
               {"event": "ended", "at": "2026-01-02T00:00:09.000Z", "how": "done"})
        r.holds(".held", "")
    return name


LONG = "20260104T000000.000Z-eeeeee"
async def part3(on):
    """2000 epics, and one more whose journal is 200 MB."""
    where = str(on.project); size = int(os.environ.get("MB", 200)) << 20
    some = recorded(on, where, 2000, 0); c = await Client().open(on); out = {"start": await look(on)}
    big = await real(on, c, size)
    async def times(label, method, n=4, **p):
        for _ in range(n):
            said = await c.call(method, patience=170, **p); out.setdefault(label + ", s", []).append(round(c.took, 3))
            if "refused" in said: raise AssertionError((method, said))
        out[label + ", s first"] = out[label + ", s"].pop(0)
        return said
    said = await times("runs.list", "runs.list", workspace=where)
    if said["total"] != 2001: raise AssertionError(said["total"])
    await times("runs.list everywhere", "runs.list")
    await times("runs.list, searched", "runs.list", workspace=where, q="number 77")
    await times("runs.trace of one", "runs.trace", name=some)
    await times("runs.trace of the 200 MB one", "runs.trace", name=big)
    await times("runs.get of one", "runs.get", name=some)
    out["before the 200 MB are read"] = await look(on)
    await times("runs.get of the 200 MB one", "runs.get", name=big)
    out["after the 200 MB were read"] = await look(on)
    for k in range(4):
        slot = "" if k == 0 else f"exec:{k:032x}"
        o = await Client().open(on); t = time.monotonic(); await o.call("epic.attach", workspace=where, slot=slot); at, _, _ = await o.until(live)
        out.setdefault("epic.attach, s", []).append(round(at - t, 3)); o.close()
    (on.project / "go").touch()
    sub = (await c.call("epic.attach", workspace=where))["sub"]; await asyncio.sleep(1); n = len(c.told); t = time.monotonic()
    said = await c.call("epic.start", sub=sub, patience=170, flow="./works:carries", resume=True, **{**GOOD, "budget": {"cost": 5}})
    if "refused" in said: raise AssertionError(said)
    out["200 MB picked up, answered s"] = round(c.took, 3)
    at, m, _ = await c.until(ended, n, patience=170); out["200 MB picked up, ended s"] = round(at - t, 3)
    if m["how"] != "done": raise AssertionError(m)
    out["last"] = await look(on)
    return out


def left(on):
    return sorted(str(p.relative_to(on.root)) for d in ("run", "tmp", "state", "cache") for p in (on.root / d).rglob("*") if not p.is_dir() or not any(p.iterdir()))[:80]


async def part4(on):
    where = str(on.project); out = {}; c = await Client().open(on)
    subs = {}
    for k in range(4):
        slot = f"exec:{k + 1:032x}"; subs[slot] = (await c.call("epic.attach", workspace=where, slot=slot))["sub"]
        flow = "./works:carries" if k == 3 else "./works:works"
        said = await c.call("epic.start", sub=subs[slot], flow=flow, params={"how": "waits"}, **GOOD)
        if "refused" in said: raise AssertionError(said)
    chat = await c.call("chat.start", workspace=where, agent=AGENT, task="one"); slot = chat["slot"]
    await c.call("epic.attach", workspace=where, slot=slot); await c.until(listens)
    await asyncio.sleep(2)
    out["held"] = [(h.get("slot"), h.get("pid")) for h in (await c.call("hosts.list"))["held"]]
    brief = lambda l: sorted(re.sub(r"/\S*/", "", o[1])[:60] for o in l["others"])
    out["processes"] = brief(await look(on)); out["files"] = left(on)
    pid = on._daemon.pid
    os.kill(pid, signal.SIGKILL); on._daemon.wait(); t = time.monotonic(); c.close()
    await asyncio.sleep(5)
    out["daemon killed: processes"] = brief(await look(on)); out["daemon killed: files"] = left(on)
    on._sessions.clear(); t = time.monotonic(); on.start(); out["started again in"] = round(time.monotonic() - t, 2)
    c = await Client().open(on)
    for _ in range(100):
        held = (await c.call("hosts.list"))["held"]
        if len(held) >= 5: break
        await asyncio.sleep(0.1)
    out["held again after"] = round(time.monotonic() - t, 2)
    out["held again"] = [(h.get("slot"), h.get("pid")) for h in held]
    out["listed"] = [(r["name"][-6:], r.get("status") or r.get("ending") or r.get("how")) for r in (await c.call("runs.list", workspace=where))["runs"]]
    subs = {}
    for h in held:
        s = await c.call("epic.attach", workspace=where, slot=h["slot"]); subs[h["slot"]] = s["sub"]
    await asyncio.sleep(1)
    n = len(c.told); await c.call("chat.say", workspace=where, slot=slot, text="two"); await c.until(listens, n); out["chat goes on"] = True
    # A runner of an epic, and one of the chat, killed.
    pids = {h["slot"]: h["pid"] for h in held}
    for name, s in (("epic's", f"exec:{4:032x}"), ("plain epic's", f"exec:{1:032x}"), ("chat's", slot)):
        n = len(c.told); before = await look(on); t = time.monotonic()
        os.kill(pids[s], signal.SIGKILL)
        try:
            at, m, _ = await c.until(lambda m: m["type"] == "gone", n, patience=20); out[f"{name} runner killed: told"] = (round(at - t, 2), m)
        except TimeoutError: out[f"{name} runner killed: told"] = "nothing"
        await asyncio.sleep(3); a = await look(on)
        out[f"{name} runner killed: gone"] = sorted(set(o[0:2] for o in before["others"]) - set(o[0:2] for o in a["others"]))
    out["after the runners"] = [o[:2] for o in (await look(on))["others"]]
    out["held then"] = [(h.get("slot"), h.get("pid")) for h in (await c.call("hosts.list"))["held"]]
    rows = (await c.call("runs.list", workspace=where))["runs"]
    out["listed then"] = [(r["name"][-6:], r["flow"], r.get("status") or r.get("ending") or r.get("how")) for r in rows]
    chats = await c.call("chat.list", workspace=where); out["chats then"] = json.dumps(chats)[:900]
    sub = (await c.call("epic.attach", workspace=where))["sub"]; await c.until(live, n)
    (on.project / "go").touch(); n = len(c.told)
    said = await c.call("epic.start", sub=sub, flow="./works:carries", resume=True, **GOOD); out["resume"] = str(said)[:300]
    if "refused" not in said:
        _, m, _ = await c.until(ended, n); out["resumed"] = (m["how"], m.get("why"))
    n = len(c.told); said = await c.call("chat.say", workspace=where, slot=slot, text="three"); out["say to the killed chat"] = str(said)[:300]
    for h in (await c.call("hosts.list"))["held"]: await c.call("hosts.stop", workspace=where, slot=h["slot"])
    await asyncio.sleep(4); out["all stopped"] = [o[:2] for o in (await look(on))["others"]]; out["files last"] = left(on)
    return out


async def part5(on):
    """Runners whose daemon is gone for good, one way and another: which of them go, and when."""
    where = str(on.project); out = {}; c = await Client().open(on); pids = {}
    async def host(name, slot, how=None):
        sub = (await c.call("epic.attach", workspace=where, slot=slot))["sub"]
        n = len(c.told)
        if how:
            said = await c.call("epic.start", sub=sub, **{**GOOD, "flow": "./works:busy" if how == "busy" else "./works:carries", "budget": {"duration": 45}})
            if "refused" in said: raise AssertionError(said)
            if how == "busy": await c.until(ended, n)
        pids[name] = next(h["pid"] for h in (await c.call("hosts.list"))["held"] if h["slot"] == slot)
    await host("nothing ever run", f"exec:{1:032x}")
    await host("an epic had ended", "", "busy")
    await host("an epic goes on, to its budget", f"exec:{2:032x}", "waits")
    chat = await c.call("chat.start", workspace=where, agent=AGENT, task="one")
    await c.call("epic.attach", workspace=where, slot=chat["slot"]); await c.until(listens)
    pids["a chat waits"] = next(h["pid"] for h in (await c.call("hosts.list"))["held"] if h["slot"] == chat["slot"])
    os.kill(on._daemon.pid, signal.SIGKILL); on._daemon.wait(); c.close(); t = time.monotonic()
    if os.environ.get("ALL_GONE"):
        import shutil; shutil.rmtree(on.runtime / "hmz", ignore_errors=True); shutil.rmtree(on.data / "hmz", ignore_errors=True)
    while time.monotonic() - t < 100 and len(out) < len(pids):
        here = procs(on)
        for name, pid in pids.items():
            if name not in out and pid not in here: out[name] = f"went after {time.monotonic() - t:.0f} s"
        await asyncio.sleep(0.5)
    out["never went"] = [name for name in pids if name not in out]
    out["left"] = [(p, o["argv"][-60:]) for p, o in procs(on).items()]
    return out


async def real(on, c, size):
    """An epic of `carries` stopped once it has saved something, its journal then made `size` long: its name."""
    where = str(on.project)
    sub = (await c.call("epic.attach", workspace=where))["sub"]; await c.until(live); n = len(c.told)
    said = await c.call("epic.start", sub=sub, flow="./works:carries", **{**GOOD, "budget": {"cost": 5}})
    if "refused" in said: raise AssertionError(said)
    while not any('"t":"set"' in j.read_text() for j in on.data.glob("hmz/epics/*/*/resume.jsonl")): await asyncio.sleep(0.1)
    await c.call("epic.stop", sub=sub); await c.until(ended, n); await c.call("epic.detach", sub=sub); await asyncio.sleep(3)
    j = next(on.data.glob("hmz/epics/*/*/resume.jsonl"))
    with j.open("a") as f:
        k = 0
        while f.tell() < size:
            f.write(json.dumps({"t": "set", "id": 1, "key": f"k{k % 500}", "value": "x" * 2000 + str(k)}, separators=(",", ":")) + "\n"); k += 1
        f.write('{"t":"end","id":1,"ok":false}\n')
    return j.parent.name


async def part6(on):
    """What is held once one record of 20 MB was read, one at a time and four at once."""
    where = str(on.project); size = int(os.environ.get("MB6", 20)) << 20; c = await Client().open(on); out = {}
    r = Record(on, LONG, began(on, task="long"))
    with (r.at / "epic.jsonl").open("a") as f:
        k = 0
        while f.tell() < size:
            f.write(json.dumps({"event": "usage", "at": "2026-01-04T00:00:09.000Z", "cost": 0.01 * k, "output_tokens": k, "seconds": 1.0 * k}) + "\n"); k += 1
    r.says({"event": "ended", "at": "2026-01-04T00:00:09.000Z", "how": "done"}); r.holds(".held", "")
    out["before"] = await look(on)
    for method in ("runs.get", "runs.trace"):
        for _ in range(3):
            said = await c.call(method, name=LONG, patience=170); out.setdefault(f"{method} s", []).append(round(c.took, 3))
            if "refused" in said: raise AssertionError(said)
    out["after 3 of each"] = await look(on)
    for k in range(3):
        some = [await Client().open(on) for _ in range(4)]
        await asyncio.gather(*(o.call("runs.get", name=LONG, patience=170) for o in some)); out[f"after 4 at once, {k + 1}"] = await look(on)
        for o in some: o.close()
    await asyncio.sleep(12); out["12 s later"] = await look(on)
    c.close(); return out


async def part9(on):
    """One epic whose agent dies in its first turn, and what is told of it."""
    source = standin().replace("answered = answer(text)", "if text == 'turn 1' and not pathlib.Path('died').exists():\n        pathlib.Path('died').touch(); raise ValueError('no more')\n    answered = answer(text)")
    on.program("claude", source); c = await Client().open(on)
    sub = (await c.call("epic.attach", workspace=str(on.project)))["sub"]
    said = await c.call("epic.start", sub=sub, flow="./works:busy", **GOOD)
    await c.until(ended)
    return {"told": [json.dumps(m)[:700] for _, _, m in c.told if "seq" in m and m["type"] in ("printed", "ended", "event", "notice")]}


async def main():
    side, part, to = sys.argv[1:]
    with Side(side) as on:
        on.env |= {k: v for k, v in os.environ.items() if k.startswith(("MALLOC_", "GLIBC_"))}
        on.program("claude", standin()); flows(on); on.start()
        t = time.monotonic()
        try: out = await globals()[f"part{part}"](on)
        except BaseException as why:
            import traceback; traceback.print_exc(); out = {"raised": repr(why)[:500]}
            for f in ("state/hmz/daemon.log", "run/hmz/daemon.log", "daemon.out"):
                if (on.root / f).exists(): print(f, (on.root / f).read_text()[-2000:])
        out["whole scene, s"] = round(time.monotonic() - t, 1)
        Path(to).write_text(json.dumps(out, default=str).replace(str(on.root), "<root>"))


asyncio.run(main())
