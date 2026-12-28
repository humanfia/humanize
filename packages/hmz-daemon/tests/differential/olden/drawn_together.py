"""What a drawn flow does at once, in turn, and where it fails."""
# ruff: noqa: E501 -- the lines of a flow are told whole

from __future__ import annotations

from .drawn_envs import Envs
from .drawn_words import ERRORS


class Together(Envs):
    """Draws calls of other flows, errors, and what runs beside something else."""

    def called(self, _: int) -> list[str]:
        by = self.by
        if not self.children:
            return ["says('nobody to call')"]
        child = by.choice(self.children)
        flow = by.choice(
            [child, f"load(':{child}')", f"load(':{child}')", "load(':nobody')"]
        )
        agents = by.choice(
            ["{'worker': worker}"] * 5
            + [
                "{'worker': other}",
                "{}",
                "{'worker': worker, 'nobody': other}",
                "{'worker': 'text'}",
            ]
        )
        envs = by.choice(["{'workspace': space}"] * 4 + ["{}", "{'workspace': None}"])
        params = by.choice(
            [
                "{}",
                "{'times': 2}",
                "{'times': '3'}",
                "{'times': 'many'}",
                "{'later': 1}",
                "FlowParams()",
                "None",
            ]
        )
        more = by.choice(
            [
                "",
                "",
                "",
                ", budget=Budget(output_tokens=10)",
                ", budget=5",
                ", budget=Budget(output_tokens=0)",
            ]
        )
        task = by.choice(["task", "'the same'", "'the same'", "'other'"])
        return [
            f"await tried('call', attempt('found', lambda: {flow})({task}, agents={agents}, envs={envs}, params={params}{more}))"
            if flow != "load(':nobody')"
            else "attempt('found', lambda: load(':nobody'))"
        ]  # fmt: skip

    def raises(self, deep: int) -> list[str]:
        by, error = self.by, self.by.choice(ERRORS)
        caught = by.choice(
            [
                "Exception",
                "BaseException",
                "FlowException",
                "FlowRuntimeError",
                "(ValueError, OSError)",
                "HarnessError",
                "TimeoutError",
            ]
        )
        tail = by.choice(
            ["pass", "says('else')", "raise Own('instead') from why", "raise"]
        )
        block = [
            "try:",
            f"    raise {error}('drawn')",
            f"except {caught} as why:",
            "    says('caught', why)",
            "    attempt('pickled', lambda: pickle.loads(pickle.dumps(why)))",
            "    attempt('copied', lambda: copy.copy(why))",
        ]
        ends = by.random() < 0.12
        if tail.startswith("raise") and not ends:
            tail = "pass"
        block += [f"    {tail}", "finally:", "    says('finally')"]
        if ends:
            return block
        return [
            "try:",
            *(f"    {one}" for one in block),
            "except BaseException as beyond:",
            "    says('beyond', beyond)",
        ]

    def together(self, deep: int) -> list[str]:
        by, work = self.by, self.name("work")
        body = [
            one for _ in range(by.randint(1, 2)) for one in self.statement(deep + 1)
        ]
        fails = by.random() < 0.2
        how = by.choice(
            [
                f"await asyncio.gather(*({work}(n) for n in range({by.randint(2, 4)})), return_exceptions=True)",
                f"await asyncio.gather({work}(0), {work}(1))",
                "grouped",
                "bounded",
            ]
        )
        said = [
            f"async def {work}(nth):",
            f"    BRANCH.set(f'{{BRANCH.get()}}/{work}-{{nth}}')",
            *(f"    {one}" for one in body),
            *(["    if nth == 1:", "        raise Own('of a branch', nth)"] if fails else []),
            "    return nth",
        ]  # fmt: skip
        if how == "grouped":
            did = [
                "async with asyncio.TaskGroup() as group:",
                f"    made = [group.create_task({work}(n)) for n in range(2)]",
                "says('grouped', [one.result() for one in made])",
            ]
        elif how == "bounded":
            did = [
                "limit = asyncio.Semaphore(2)",
                "async def held(n):",
                "    async with limit:",
                f"        return await {work}(n)",
                "says('bounded', await asyncio.gather(*map(held, range(3)), return_exceptions=True))",
            ]
        else:
            did = [f"says('gathered', {how})"]
        return [
            *said,
            "try:",
            *(f"    {one}" for one in did),
            "except BaseException as why:",
            "    says('together', why)",
        ]

    def raced(self, _: int) -> list[str]:
        by = self.by
        if by.random() < 0.5:
            wait = by.choice(
                [
                    "asyncio.Event().wait()",
                    "worker.run('run: ' + json.dumps([['sleep', '20']]), session=await worker.spawn())",
                ]
            )
            return [
                "try:",
                f"    async with asyncio.timeout({by.choice([0.05, 1.5])}):",
                f"        await {wait}",
                "except TimeoutError as why:",
                "    says('timed out', type(why).__name__)",
            ]  # fmt: skip
        return [
            "racing = [",
            "    asyncio.ensure_future(worker.run('first', session=await worker.spawn())),",
            "    asyncio.ensure_future(asyncio.Event().wait()),",
            "]",
            "done, left = await asyncio.wait(racing, return_when=asyncio.FIRST_COMPLETED)",
            "for one in left:",
            "    one.cancel()",
            "await asyncio.gather(*left, return_exceptions=True)",
            "says('won', [one.exception() or one.result() for one in done])",
        ]

    def streamed(self, _: int) -> list[str]:
        stream = self.name("stream")
        ends = self.by.choice(["", "        break", "        raise Own('mid-stream')"])
        return [
            f"async def {stream}():",
            "    session = await worker.spawn()",
            "    try:",
            "        for n in range(2):",
            "            yield await worker.run(f'step {n}', session=session)",
            "    finally:",
            "        says('stream over', spent(session.usage))",
            "try:",
            f"    async for one in {stream}():",
            "        says('streamed', one)",
            *([ends] if ends else []),
            "except Own as why:",
            "    says('stream broke', why)",
        ]

    def threaded(self, _: int) -> list[str]:
        by = self.by
        where = by.choice(
            [
                "worker.run('from a thread', session=session)",
                "space.exec(['echo', 'threaded'])",
                "asyncio.sleep(0, 'slept')",
            ]
        )
        return [
            "session, loop = await worker.spawn(), asyncio.get_running_loop()",
            "def beside():",
            "    says('thread', [threading.current_thread() is threading.main_thread(), BRANCH.get()])",
            f"    return asyncio.run_coroutine_threadsafe({where}, loop).result(60)",
            f"await tried('thread', {by.choice(['asyncio.to_thread(beside)', 'loop.run_in_executor(None, beside)'])})",
            *(
                ["await tried('wrong thread', asyncio.to_thread(lambda: ctx.usage.output_tokens))"]
                if by.random() < 0.3
                else []
            ),
        ]  # fmt: skip
