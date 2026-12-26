"""Flows drawn by chance over what `hmz.flows` offers, each of which writes down what it met."""
# ruff: noqa: E501 -- the lines of a flow are told whole

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .drawn_together import Together
from .drawn_words import (
    AGENT_MIXINS,
    ENV_MIXINS,
    EVERY,
    LOCAL,
    NAMES,
    POOLS,
    TOOLS,
    apart,
)
from .playing import AGENT
from .written import Written, package

if TYPE_CHECKING:
    from collections.abc import Callable

HEAD = (
    Path(__file__)
    .with_name("drawn_head.py")
    .read_text()
    .partition("# pyright: basic\n")[2]
)


class Drawer(Together):
    """Draws one module: some flows called by the last of them, which is run."""

    def __init__(self, seed: int, holds: bool) -> None:
        super().__init__(seed, holds)
        self.statements: dict[str, tuple[int, Callable[[int], list[str]]]] = {
            "turn": (9, self.turn),
            "conversation": (4, self.conversation),
            "forked": (3, self.forked),
            "hook": (4, self.hook),
            "command": (4, self.command),
            "files": (3, self.files),
            "derived": (4, self.derived),
            "git": (2, self.git),
            "state": (5, self.state),
            "called": (5, self.called),
            "raises": (3, self.raises),
            "together": (4, self.together),
            "raced": (2, self.raced),
            "streamed": (2, self.streamed),
            "threaded": (2, self.threaded),
            "varied": (2, self.varied),
            "named": (2, self.named),
            "asked": (2, self.asked),
            "artifact": (1, self.artifact),
            "derive": (2, self.derive),
            "budget": (3, self.budget),
            "patched": (2, self.patched),
            "said": (1, self.said),
            "models": (2, self.models),
            "loaded": (2, self.loaded),
            "pooled": (2, self.pooled),
        }

    def varied(self, _: int) -> list[str]:
        return self.by.choice(
            [
                [
                    "token = BRANCH.set('varied')",
                    "await tried('varied', asyncio.create_task(worker.run('in a task', session=await worker.spawn())))",
                    "BRANCH.reset(token)",
                ],
                ["atexit.register(lambda: says('at exit'))"],
                [
                    "atexit.register(lambda: pathlib.Path('left-at-exit').write_text('left'))"
                ],
                [
                    "asyncio.get_running_loop().call_soon(lambda: says('soon'))",
                    "await asyncio.sleep(0.01)",
                ],
                [
                    "left = asyncio.create_task(asyncio.Event().wait())",
                    "says('left behind', left.done())",
                ],
                ["says('where', [os.getcwd(), __name__, __package__])"],
                [
                    "says('about', [ctx.flow.description, ctx.flow.resumable, ctx.resumed, bool(ctx.attempt)])",
                    "says('budget', ctx.budget)",
                ],
                [
                    "says('agent', [worker.model, worker.harness, worker.role, worker.provider, worker.effort])",
                    "says('kinds', [type(worker.harness), str(worker), repr(worker)])",
                ],
                [
                    "says('roles', [sorted(agents), sorted(envs), len(agents), 'worker' in agents])"
                ],
            ]
        )

    def named(self, _: int) -> list[str]:
        name = self.by.choice(NAMES)
        return self.by.choice(
            [
                [f"says('{name}', [one.__name__ for one in getattr(hmz.flows.{name}, '__mro__', ())])"],
                [f"attempt('{name}', lambda: str(inspect.signature(hmz.flows.{name})))"],
                [f"says('{name}', sorted(one for one in dir(hmz.flows.{name}) if not one.startswith('_')))"],
                [f"attempt('{name}', lambda: hmz.flows.{name}())"],
                [f"says('{name}', [isinstance(one, type) and isinstance(worker, one) for one in [hmz.flows.{name}] if getattr(one, '_is_runtime_protocol', False)])"],
                ["says('all', [name for name in hmz.flows.__all__ if name not in globals()])"],
            ]
        )  # fmt: skip

    def patched(self, _: int) -> list[str]:
        return self.by.choice(
            [
                [
                    "was, hmz.flows.current_env = hmz.flows.current_env, lambda: 'patched'",
                    "says('patched', hmz.flows.current_env())",
                    "says('own', type(current_env()) is type('patched'))",
                    "hmz.flows.current_env = was",
                ],
                [
                    "class Loud(hmz.flows.Budget):",
                    "    loud: bool = True",
                    "was, hmz.flows.Budget = hmz.flows.Budget, Loud",
                    "await tried('loud', worker.run('loud', session=await worker.spawn(), budget=Loud(output_tokens=90)))",
                    "hmz.flows.Budget = was",
                ],
                [
                    "was = type(worker).run",
                    "async def counted(self, prompt, **more):",
                    "    says('counted', prompt)",
                    "    return await was(self, prompt, **more)",
                    "attempt('patch', lambda: setattr(type(worker), 'run', counted))",
                    "await tried('counted', worker.run('counted', session=await worker.spawn()))",
                    "attempt('mend', lambda: setattr(type(worker), 'run', was))",
                ],
                [
                    "attempt('set', lambda: setattr(worker, 'mine', 5))",
                    "attempt('set model', lambda: setattr(worker, 'model', 'else'))",
                    "attempt('set role', lambda: agents.__setitem__('worker', other))",
                ],
                [
                    "was, asyncio.sleep = asyncio.sleep, functools.partial(asyncio.sleep, 0)",
                    "await tried('slept', worker.run('slept', session=await worker.spawn()))",
                    "asyncio.sleep = was",
                ],
            ]
        )

    def said(self, _: int) -> list[str]:
        return self.by.choice(
            [
                ["print('printed', task)", "print('to stderr', file=sys.stderr)"],
                ["logging.getLogger('mine').warning('logged')"],
                ["warnings.warn('warned', stacklevel=1)"],
                ["os.write(1, b'straight\\n')"],
                ["sys.stdout.write('no end')", "sys.stdout.flush()"],
            ]
        )

    def loaded(self, _: int) -> list[str]:
        ref = self.by.choice(
            [
                "",
                ":",
                "@local/drawn:nobody",
                "@local/drawn:main",
                "nobody",
                "@nobody/x",
                "./missing",
                "/nowhere:x",
                "git+wrong://x",
                " :main ",
                "../drawn:main",
                "a b",
                "x#y",
            ]
        )
        return [
            f"found = attempt('load', lambda: load('{ref}'))",
            "if found is not None:",
            "    says('it', [found.description, found.resumable, found.expected_params.__name__, sorted(found.expected_agents.__annotations__)])",
        ]  # fmt: skip

    def statement(self, deep: int) -> list[str]:
        kinds = [
            one
            for one in self.statements
            if deep == 0 or one not in {"together", "raced", "patched", "git", "varied"}
        ]
        weights = [self.statements[one][0] for one in kinds]
        kind = self.by.choices(kinds, weights)[0]
        return self.statements[kind][1](deep)

    def body(self, least: int, most: int) -> list[str]:
        many = self.by.randint(least, most)
        said = [self.statement(0) for _ in range(many)]
        if self.holds and not self.held and self.by.random() < 0.7:
            said.insert(self.by.randint(0, len(said)), ["await holds()"])
            self.held = True
        return [line for one in said for line in one]

    def flow(self, name: str, least: int, most: int, *, top: bool) -> str:
        by = self.by
        resumable = self.holds or by.random() < 0.5
        declared = f"resumable={resumable}"
        if by.random() < 0.3:
            declared += f", description='The {name} of them.'"
        pools = top and self.pools
        agents = "Agents" if top else "Fewer"
        takes = f"agents={agents}, envs=Envs, params=Params, "
        takes += "pools=Pools, " if pools else ""
        returns = by.choice(
            ["None", "task", "ctx.usage.output_tokens", "{'a': [1, 2]}", "Verdict(done=True)", "object()", "Record('r')", "b'raw'", "{1, 2}", "says('returns')"]
        )  # fmt: skip
        body = [
            "says('begins', [task, ctx.resumed, params.times])",
            "worker, space = agents['worker'], envs['workspace']",
            "other = agents.get('other') or worker",
            "person = agents.get('person') or Outworlder.new()",
            *([] if pools else ["pools = None"]),
            *self.body(least, most),
            f"return {returns}",
        ]
        lines = [
            f"@flow({takes}{declared})",
            f"async def {name}(task, *, agents, envs, params, ctx{', pools' if pools else ''}):",
            f'    """What {name} does."""',
            *(f"    {one}" for one in body),
        ]
        return "\n".join(lines)

    def drawn(self) -> tuple[str, tuple[str, ...]]:
        """The module, and what its line gives it."""
        by = self.by
        self.tools = by.random() < 0.3
        self.pools = by.random() < 0.2
        grants = self.some(AGENT_MIXINS, 3)
        if self.holds and "ForkAgentMixin" not in grants and by.random() < 0.5:
            grants.append("ForkAgentMixin")
        local = by.random() < 0.6
        spaces = [
            one
            for one in apart(by.sample(ENV_MIXINS, by.randint(2, 6)))
            if not local or one not in LOCAL
        ]
        space = ["LocalEnv" if local else "Env", *spaces]
        worker = [f"class Worker({', '.join(['Agent', *apart(grants)])}):"]
        if by.random() < 0.3:
            preset = by.choice(["read-only", "workspace-write", "danger-full-access"])
            worker.append(f"    permission = Permission(preset='{preset}')")
        if self.tools:
            worker.append("    tools = (COUNTS, BREAKS, WORDLESS)")
        if len(worker) == 1:
            worker.append("    pass")
        least = by.randint(0, 2)
        for n in range(least):
            name = f"child{n}"
            made = self.flow(name, 1, 3, top=False)
            self.children.append(name)
            self.made.append(made)
        main = self.flow("main", 2, 6, top=True)
        head = HEAD.strip()
        if self.holds and by.random() < 0.5:
            # Wherever it is by then, whatever else is under way.
            head = head.replace("HOLDS_AT = 0", f"HOLDS_AT = {by.randint(1, 16)}")
        elif self.holds and not self.held:
            most, _, last = main.rpartition("\n    return ")
            main = f"{most}\n    await holds()\n    return {last}"
        imports = by.choice(
            ["from hmz.flows import *"] * 3
            + ["from hmz.flows import (\n    {}\n)".format(",\n    ".join(EVERY))]
        )
        parts = [
            head,
            imports,
            TOOLS if self.tools else "",
            "\n".join(worker),
            "class Bare(Env, FilesEnvMixin): ...",
            "class Answered(pydantic.BaseModel):\n    colour: str = 'red'\n    count: int = 2",
            f"class Space({', '.join(space)}): ...",
            "class Fewer(AgentCollection):\n    worker: Worker",
            "class Agents(Fewer):\n    other: Agent | None = None\n    person: Outworlder",
            "class Envs(EnvCollection):\n    workspace: Space",
            "class Params(FlowParams):\n    times: int = 1\n    title: str = 'none'",
            POOLS if self.pools else "",
            *self.made,
            main,
        ]
        given = ["-a", f"worker={AGENT}{by.choice(['', '', ':low', ':high'])}"]
        if by.random() < 0.5:
            given += ["-a", "other=claude/claude-opus-4-1"]
        if self.pools:
            given += ["-e", "boxes=local/{root}/elsewhere"]
        if not local:
            given += ["-e", "workspace=local/{root}/project"]
        if by.random() < 0.3:
            given += ["-p", f"times={by.choice(['2', '3', '3', '4', 'x'])}"]
        limits = by.choice(
            ["duration=60"] * 6 + ["duration=60,budget.output_tokens=20", "duration=60,budget.output_tokens=15,budget.graceful=false", "duration=90,budget.cost=5"]
        )  # fmt: skip
        source = "\n\n\n".join(one for one in parts if one) + "\n"
        if "async def work" in source:
            # REQ-DAEMON-044: what turns going at once spend is counted together, and cuts all of
            # them off, where Python gave each what there was as it began.
            limits = limits.removesuffix(",budget.graceful=false")
        return source, (
            *given,
            "-p",
            f"budget.{limits}",
        )


def drawn(seed: int, *, holds: bool = False) -> Written:
    """The flow of a seed, always the same one."""
    source, given = Drawer(seed, holds).drawn()
    compile(source, f"drawn {seed}", "exec")
    name = f"{'held' if holds else 'drawn'}-{seed}"
    files = package("drawn", source)
    return Written(name, files, "@local/drawn:main", f"task {seed % 7}", given, holds)
