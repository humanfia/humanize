"""What a drawn flow does with its agents."""
# ruff: noqa: E501 -- the lines of a flow are told whole

from __future__ import annotations

import json

from .drawing import Drawing
from .drawn_words import ASKS, HOOKS, VALUES, WORDS


class Agents(Drawing):
    """Draws turns, hooks, questions and what is kept of them."""

    def prompt(self) -> str:
        by = self.by
        kinds = [
            f'"{by.choice(WORDS)}"',
            "task",
            'f"{task} again"',
            '"silent"',
            '"fail: it broke"',
            '"cached: read before"',
            '"/goal be done"',
            '"/loop 5m look"',
            '"run: " + json.dumps([["sh", "-c", "echo out; echo err >&2; exit 3"]])',
            '"run: " + json.dumps([["sh", "-c", "echo made > made.txt; pwd; ls"]])',
        ]
        if by.random() < 0.1:
            return self.asking()
        if self.tools:
            kinds += ['"tool: counts " + json.dumps({"by": 2})']
            kinds += ['"tool: breaks {}"', '"tool: wordless {}"']
        return by.choice(kinds)

    def asking(self) -> str:
        """A prompt that has the agent ask before it does things, or put a question."""
        asks = self.by.sample(ASKS, self.by.randint(1, len(ASKS)))
        return repr("asks: " + json.dumps(asks))

    def more(self) -> str:
        """The keywords of a turn."""
        by = self.by
        ways = {
            "output_schema": (0.2, ("Verdict", "Deep")),
            "effort": (0.1, ("'low'", "'high'", "'auto'", "''", "'wild'", "7")),
            "budget": (
                0.12,
                (
                    *(f"Budget(output_tokens={one})" for one in (0, 1, 7, 50)),
                    "Budget(duration=datetime.timedelta(seconds=30))",
                ),
            ),
            "env": (0.1, ("space", "space", "space", "'nothing'")),
            "harness_env": (0.04, ("space",)),
        }
        return "".join(
            f", {key}={by.choice(values)}"
            for key, (chance, values) in ways.items()
            if by.random() < chance
        )

    def turn(self, _: int) -> list[str]:
        who, session = self.agent(), self.name("session")
        said = [
            f"{session} = await {who}.spawn()",
            f"await tried('turn', {who}.run({self.prompt()}, session={session}{self.more()}))",
        ]
        if self.by.random() < 0.4:
            said.append(f"says('usage', spent({session}.usage))")
        return said

    def conversation(self, _: int) -> list[str]:
        who, session = self.agent(), self.name("session")
        said = [f"{session} = await {who}.spawn()"]
        said += [
            f"await tried('turn', {who}.run({self.prompt()}, session={session}{self.more()}))"
            for _ in range(self.by.randint(2, 4))
        ]
        if self.by.random() < 0.2:
            said.append(f"await tried('others', other.run('mine?', session={session}))")
        return [*said, f"says('usage', [spent({session}.usage), spent(ctx.usage)])"]

    def forked(self, _: int) -> list[str]:
        session, fork = self.name("session"), self.name("fork")
        said = [f"{session} = await worker.spawn()"]
        if self.by.random() < 0.85:
            said.append(
                f"await tried('before', worker.run('before', session={session}))"
            )
        said.append(f"{fork} = await tried('fork', worker.fork({session}))")
        turns = [
            f"    await tried('forked', worker.run('in the fork', session={fork}))",
            f"    await tried('parent', worker.run('in the parent', session={session}))",
        ]
        self.by.shuffle(turns)
        return [*said, f"if {fork} is not None:", *turns]

    def hook(self, _: int) -> list[str]:
        by, moment, hook = self.by, self.by.choice(list(HOOKS)), self.name("hook")
        result, ways = HOOKS[moment]
        way = by.choice(["", *ways, *ways])
        does = by.choice(
            [f"return {result}({way})"] * 6
            + ["raise Own('of a hook', 5)", "return None"]
        )
        prompt = self.prompt()
        # A hook inside a turn is run in the context of the turn, where Python's was in none of the
        # flow's, as with a tool.
        inside = []
        if moment not in {"session_start", "user_prompt_submit", "stop", "session_end"}:
            prompt = by.choice([self.asking(), self.asking(), prompt])
            inside = ["    BRANCH.set('inside')"]
        fields = "sorted(one.name for one in dataclasses.fields(params))"
        return [
            f"async def {hook}(params):",
            *inside,
            f"    says('{moment}', {fields})",
            "    for one in ('prompt', 'said', 'again', 'tool', 'input', 'question', 'options', 'subagent', 'task', 'message'):",
            "        if hasattr(params, one):",
            "            says(one, getattr(params, one))",
            f"    {does}",
            f"attempt('hang', lambda: worker.on_{moment}({hook}))",
            f"await tried('hooked', worker.run({prompt}, session=await worker.spawn()))",
            *([f"attempt('take down', lambda: worker.on_{moment}(None))"] if by.random() < 0.8 else []),
        ]  # fmt: skip

    def asked(self, _: int) -> list[str]:
        by = self.by
        schema = by.choice(["", ", output_schema=Verdict", ", output_schema=Answered"])
        blocks = by.choice(
            [
                "",
                ", context=[Markdown(text='# hi'), Table(columns=('a',), rows=((1,),))]",
                ", context=[Json(value={'a': 1}), Code(text='x = 1', language='python')]",
            ]
        )
        who = by.choice(["person", "Outworlder.new()"])
        said = [f"somebody = {who}", "asking = await somebody.spawn()"]
        if who != "person" and by.random() < 0.8:
            said += [
                "async def answers(params):",
                "    says('asked', [params.prompt, params.output_schema, len(params.context)])",
                f"    return OutworlderRunHookResult(output={by.choice([repr('yes'), 'Verdict(done=True)', '5'])})",
                "somebody.on_outworlder_run(answers)",
            ]
        said += [
            "says('away', somebody.away)",
            f"await tried('answer', somebody.run('which?', session=asking{schema}{blocks}))",
        ]
        if by.random() < 0.3:
            said.append(
                "await tried('show', somebody.show([Diff(patch='--- a\\n+++ b\\n')], session=asking))"
            )
        return said  # fmt: skip

    def artifact(self, _: int) -> list[str]:
        name = self.by.choice(
            ["report.txt", "deep/plot.png", "", "bad\\x07name", "é.md"]
        )
        return [
            f"attempt('artifact', lambda: ctx.artifacts.add('{name}', b'bytes'))",
            f"ctx.progress({self.by.choice(['1', '1, 4', '0.5, 1'])})",
        ]

    def derive(self, _: int) -> list[str]:
        how = self.by.choice(
            [
                "permission=Permission(preset='read-only')",
                "permission=Permission(preset='danger-full-access')",
                "permission=Permission(network=False)",
                "skills=()",
                "skills=('nobody',)",
                "permission=Permission(granular=(deny('./secret'), read_only('~/x')))",
                "permission='read-only'",
            ]
        )
        narrow = self.name("narrow")
        return [
            f"{narrow} = attempt('derive', lambda: worker.derive({how}))",
            f"if {narrow} is not None:",
            f"    await tried('narrow', {narrow}.run({self.prompt()}, session=await {narrow}.spawn()))",
        ]

    def models(self, _: int) -> list[str]:
        return self.by.choice(
            [
                ["attempt('params', lambda: Params(times='4', later=1))"],
                ["says('params', [params, type(params).__name__, params.model_dump(mode='json')])"],
                ["attempt('frozen', lambda: setattr(ctx.budget, 'cost', 5))"],
                ["attempt('collection', lambda: Agents(worker=worker)['worker'] is worker)"],
                ["attempt('wrong', lambda: Agents(nobody=worker))"],
                ["attempt('face', lambda: [Face('<p>hi', 'hi').hash, Face.html('<p>x', title='t').title])"],
                ["attempt('kind', lambda: [HarnessKind('claude') is HarnessKind.CLAUDE, len(list(HarnessKind)), HarnessKind('else').name])"],
                ["attempt('kind', lambda: HarnessKind('Not One'))"],
                ["attempt('block', lambda: [Image(data=b'x', mime='image/png').as_json(), Chart(spec={}, title='t').as_json()])"],
                ["attempt('tool', lambda: ReflectiveTool('a b', 'x', print, mode='cli'))"],
            ]
        )  # fmt: skip

    def state(self, _: int) -> list[str]:
        by, key = self.by, self.by.choice(["n", "é", "seen", "one"])
        said = ["if ctx.state is not None:"]
        for _ in range(by.randint(1, 4)):
            said += by.choice(
                [
                    [f"    ctx.state['{key}'] = ctx.state['{key}'] + 1 if '{key}' in ctx.state and isinstance(ctx.state['{key}'], int) else 1"],
                    [f"    attempt('keep', lambda: ctx.state.__setitem__('{key}', {by.choice(VALUES)}))"],
                    [f"    attempt('read', lambda: ctx.state['{key}'])"],
                    [f"    attempt('drop', lambda: ctx.state.__delitem__('{key}'))"],
                    ["    attempt('number', lambda: ctx.state.__setitem__(4, 5))"],
                    [f"    says('kept', '{key}' in ctx.state)"],
                    [
                        "    kept = await worker.spawn()",
                        *(["    await tried('to keep', worker.run('keep this', session=kept))"] if by.random() < 0.8 else []),
                        "    attempt('keep it', lambda: ctx.state.__setitem__('talk', {'in': [kept]}))",
                        "    if 'talk' in ctx.state:",
                        "        await tried('kept on', worker.run('go on', session=ctx.state['talk']['in'][0]))",
                    ],
                ]
            )  # fmt: skip
        return [*said, "else:", "    says('no state')"]

    def budget(self, _: int) -> list[str]:
        ways = [
            "Budget()",
            "Budget(output_tokens=-1)",
            "Budget(cost=math.inf)",
            "Budget(cost=1, later=2)",
            "Budget(duration=60, graceful=False)",
            "Budget(output_tokens=5, graceful=Graceful(cost=False))",
            "Budget(duration='PT1H').model_dump(mode='json')",
            "Budget(cost=2.5).graces",
            "Usage(cost=1.0, api_equivalent=5)",
            "Usage(output_tokens=3).model_dump(mode='json')",
            "ctx.budget.model_dump(exclude={'duration'})",
            "Permission(preset='wild')",
            "Permission().covers(Permission(preset='read-only'))",
            "[one.path for one in Permission(granular=(allow('~/a//b/'),)).rules]",
            "Rule('a/../b', 'read')",
            "Access('read') < Access.WRITE",
        ]
        return [f"attempt('made', lambda: {self.by.choice(ways)})"]
