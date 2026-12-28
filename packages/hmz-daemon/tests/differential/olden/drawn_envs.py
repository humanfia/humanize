"""What a drawn flow does with its environments."""
# ruff: noqa: E501 -- the lines of a flow are told whole

from __future__ import annotations

import textwrap

from .drawn_agents import Agents


class Envs(Agents):
    """Draws commands, files, derived environments and pools."""

    def command(self, _: int) -> list[str]:
        by = self.by
        ways = [
            "space.exec(['sh', '-c', 'echo out; echo err >&2; exit 4'])",
            "space.exec(['sh', '-c', 'exit 4'], check=True)",
            "space.exec(['no-such-program'])",
            "space.exec(['sleep', '30'], timeout=0.2)",
            "space.exec('echo $((1 + 2))')",
            'space.shell(\'printf "%s" "$0"; false\', check=True)',
            "space.exec([])",
            "space.exec('pwd', 'ls')",
            "space.getenv('HMZ_NOT_SET')",
            "space.getenv('')",
            "space.getenv('LANG')",
            "space.setenv('MINE', 'yes')",
            "space.setenv('MINE', None)",
            "space.setenv('A=B', 'x')",
            "space.exec(['sh', '-c', 'echo ${MINE-unset}'])",
            "space.exec(['printf', '\\\\377\\\\0x'])",
            "space.exec(['sh', '-c', 'cat'])",
        ]
        return [
            f"await tried('command', {one})"
            for one in by.sample(ways, by.randint(1, 4))
        ]

    def files(self, _: int) -> list[str]:
        ways = [
            "space.write('deep/er/file', b'bytes\\x00\\xff')",
            "space.read('deep/er/file')",
            "space.read('README.md')",
            "space.read('missing')",
            "space.read('../escape')",
            "space.write('../escape', b'')",
            "space.read('deep')",
            "space.write('README.md', b'changed')",
            "space.write('text', 'not bytes')",
        ]
        return [
            f"await tried('file', {one})"
            for one in self.by.sample(ways, self.by.randint(1, 4))
        ]

    def derived(self, deep: int) -> list[str]:
        by, env = self.by, self.name("env")
        how = by.choice(
            [
                "derive_subdir(subdir='sub/dir')",
                "derive_subdir(subdir='../out')",
                "derive_subdir(subdir='/abs')",
                "derive_temp_clone(mine('one'))",
                "derive_temp_clone(mine('two'))",
                "derive_scratch(mine('one'))",
                "derive_scratch(mine('wide'), as_=Bare)",
                "derive_worktree()",
                "derive_worktree(ref='nowhere')",
                "derive_worktree(ref='HEAD', dir=mine('tree'))",
            ]
        )
        inside = [
            f"says('there', [{env}.available, {env}.machine == space.machine, type({env}.workdir)])",
            by.choice(
                [
                    f"await tried('in it', {env}.exec(['ls']))",
                    f"await tried('in it', {env}.write('kept', b'kept'))",
                    f"await tried('in it', worker.run('there', session=await worker.spawn(), env={env}))",
                    f"with {env}:",
                ]
            ),
        ]
        if inside[-1].startswith("with"):
            inside += [
                f"    says('default', current_env().workdir == {env}.workdir)",
                *textwrap.indent("\n".join(self.turn(0)), "    ").splitlines(),
            ]
        if by.random() < 0.5:
            block = [
                f"async with space.{how} as {env}:",
                *(f"    {one}" for one in inside),
            ]
            return [
                "try:",
                *(f"    {one}" for one in block),
                "except Exception as why:",
                "    says('derived', why)",
            ]
        ends = by.choice(
            [
                f"await tried('release', {env}.release())",
                "await tried('release', space.release())",
                "",
            ]
        )
        return [
            f"{env} = await tried('derive', space.{how})",
            f"if {env} is not None:",
            *(f"    {one}" for one in inside),
            *([f"    {ends}"] if ends else []),
        ]

    def git(self, _: int) -> list[str]:
        ref = self.name("ref")
        return [
            f"{ref} = await tried('snapshot', space.snapshot('kept'))",
            "await tried('change', space.write('later', b'later'))",
            f"await tried('rewind', space.rewind({self.by.choice([ref, repr('HEAD'), repr('nothing'), repr('')])}))",
            "await tried('snapshots', space.snapshots())",
            "says('later', pathlib.Path('later').exists())",
        ]  # fmt: skip

    def pooled(self, _: int) -> list[str]:
        by = self.by
        asks = by.choice(
            ["", "cpu_count=1", "cpu_count=99999", "cpu_count=True", "memory=1"]
        )
        return [
            "if pools is not None:",
            "    try:",
            f"        async with pools['boxes'].acquire({asks}) as box:",
            "            await tried('box', box.exec(['ls', '-a']))",
            "            await tried('box', box.write('mine', b'mine'))",
            "    except Exception as why:",
            "        says('pool', why)",
        ]
