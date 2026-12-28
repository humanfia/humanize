"""What a Codex server and its turns are started at, read off a config and a fence.

The sandbox and approval policy a fence comes to (:func:`sandboxing`), what a turn is sent of
them and what a thread keeps (:func:`turning`) -- where Codex's own sandbox holds the fence
(:func:`held_policy`), or the fence holds it from outside (:func:`held_outside`) --, what
Codex's own sandbox can hold on this machine (:func:`_landlocked`, :func:`_starts`) and which
features it offers (:func:`_offered`), and the requirements a server says bound all of it
(:class:`_Requirements`). Driven by :mod:`hmz.harnessdrivers.builtin.codex.agent`.
"""

# The agent and its server read these as their own, which is what the underscore keeps out
# of the package rather than out of them.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import collections
import functools
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from hmz.harnessdrivers.engine import AgentConfig, Failed, Fence

#: What Codex is run under for a fence that writes nothing, said where the thread is opened and
#: again when it is picked back up: a thread resumed does not carry the settings it was started
#: with. Its `read-only` sandbox keeps the shell -- a command reads what it likes -- and refuses
#: every write, which is the grant; Codex has no file-writing tool that is not held by the same
#: sandbox, so there is nothing to withhold besides. And it is never asked, because a turn
#: waiting on an approval nobody is there to give is a flow that has stopped.
_READING = {"approvalPolicy": "never", "sandbox": "read-only"}

#: What Codex is run under for a fence that writes somewhere: every tool and nothing asked,
#: the fence holding where the writes land. Codex's own sandbox is the one thing left out --
#: the fence is what says where a write may land, and around Codex here, on Linux and macOS,
#: Codex's sandbox cannot start at all (:func:`held_outside`).
_WRITING = {"approvalPolicy": "never", "sandbox": "danger-full-access"}

#: The sandbox a fence that writes somewhere asks for, and the widest there is.
_FULL = _WRITING["sandbox"]

#: Codex's sandboxes, narrowest first.
_WIDTHS = ("read-only", "workspace-write", _FULL)

#: The approval policies that put what the agent asks for to this client, in the order one is
#: taken where `never` may not be: `on-request` asks only for what its sandbox would refuse,
#: `untrusted` for every command besides. Asked under either, a request is put to the user --
#: this client -- and never to a model Codex would have review it (`approvalsReviewer`), which
#: no grant is held by. codex-cli 0.163.0 has no `on-failure` to take.
_ASKING = ("on-request", "untrusted")

#: Who a request is put to under :data:`_ASKING`: this client, rather than a model.
_REVIEWER = {"approvalsReviewer": "user"}

#: The permission profiles of Codex's own that are its three sandboxes, which requirements
#: may name in place of the sandboxes themselves -- and where they do, codex-cli 0.163.0 says
#: the sandboxes they list are ignored.
_PROFILES = {
    "read-only": ":read-only",
    "workspace-write": ":workspace",
    _FULL: ":danger-full-access",
}

#: The one of those a turn does not take. `thread/start` and `thread/resume` take `sandbox` as
#: one of Codex's three mode names; `turn/start` has no `sandbox` at all -- its field is
#: `sandboxPolicy`, and that is a tagged object (`{"type": "dangerFullAccess"}`) rather than a
#: mode. A `sandbox` sent with a turn is therefore read by nothing: checked against codex-cli
#: 0.153.4, where `turn/start` given `sandboxPolicy: "no"` answers `invalid type: string ...
#: expected internally tagged enum SandboxPolicyDeserialize` and the same turn given
#: `sandbox: "no"` answers as though the key were not there. Which it is not, so it is not
#: sent: the sandbox a turn runs in is the one its thread was opened or picked up in, and
#: this driver says that at every thread call. What a turn does still carry is the approval policy
#: and the service tier, both of which `turn/start` names and reads.
_THREAD_ONLY = ("sandbox",)

#: The feature that has Codex hold a sandboxed command with Landlock rather than with
#: bubblewrap, which is the one of its two sandboxes that starts where the kernel lends no
#: user namespace -- `apparmor_restrict_unprivileged_userns`, an unprivileged container.
#: There, on codex-cli 0.153.4, every command of a `read-only` thread answers `bwrap: loopback:
#: Failed RTM_NEWADDR: Operation not permitted` and never runs; with this on, the same command
#: runs, reading what it likes and writing nothing and reaching no network. It holds nothing
#: else: `workspace-write` needs bubblewrap for the parts of the workspace it keeps read-only,
#: and 0.153.4 given this and that sandbox panics with `permission profiles requiring direct
#: runtime enforcement are incompatible with --use-legacy-landlock` -- which is no worse than
#: the bubblewrap error it would have answered with, and a thread stepped down from it to
#: `read-only` is then held. So it is asked for only where bubblewrap cannot start: inside a
#: fence, or for a sandbox Codex holds itself where :func:`_landlocked` found it cannot.
_LANDLOCK = "use_legacy_landlock"

#: The sandboxes this driver may ask for that confine a command at all, and so the ones
#: :data:`_LANDLOCK` has anything to do with.
_SANDBOXED = ("read-only", "workspace-write")


def _runs(mode: str, *flags: str) -> bool:
    """Whether this machine's Codex runs a `true` in its own sandbox at a mode.

    Asked of Codex itself rather than of the kernel, the sandbox being Codex's to start. A
    tenth of a second, and asked once per process by each that wants it.

    The mode goes as `-c sandbox_mode=`, which codex-cli 0.175.0 deprecates outside `codex
    app-server` and still takes for the keys it calls legacy -- this among them, answered
    with no notice on either stream, where a key it does not know now fails the command.
    `codex sandbox` has no flag of its own for the mode: its `-P` takes a permissions
    profile, whose built-in `:read-only` and `:workspace` are not spelled as these are.

    Args:
      mode: The sandbox mode, as `sandbox_mode` names it.
      flags: More of what `codex sandbox` is started with.

    Returns:
      Whether it ran.
    """
    from hmz.harnessdrivers.engine import elsewhere

    codex = elsewhere("codex") or "codex"
    try:
        return (
            subprocess.run(
                [
                    codex,
                    "sandbox",
                    *flags,
                    "-c",
                    f'sandbox_mode="{mode}"',
                    "--",
                    "true",
                ],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


@functools.cache
def _landlocked() -> bool:
    """Whether this machine's Codex holds a read-only command only with :data:`_LANDLOCK` on.

    One sandboxed `true` as a `read-only` thread would run it, and again with the feature on
    where that one failed.

    Returns:
      True where bubblewrap cannot start and Landlock can, and False where bubblewrap starts
      -- which is the better sandbox, and the one Codex picks by itself -- or where neither
      does, which the feature would not mend.
    """
    return not _runs("read-only") and _runs("read-only", "--enable", _LANDLOCK)


@functools.cache
def _starts() -> bool:
    """Whether this machine's Codex starts the sandbox a fence handed to it is held by.

    `workspace-write`, as it would run it with nothing else said: the one :func:`held_policy`
    sends where the workdir may be written, and the wider of the two it sends.
    """
    return _runs("workspace-write")


@functools.cache
def _offered(feature: str) -> bool:
    """Whether this machine's Codex has a feature by that name, as `codex features list` says.

    Asked once per process and feature, for a feature switched off whatever the flow said, so
    that a Codex too old to know it is not started with a name it refuses.

    Args:
      feature: The feature's name.

    Returns:
      Whether a line of that command's output starts with the name; False where it cannot be
      run.
    """
    from hmz.harnessdrivers.engine import elsewhere

    try:
        listed = subprocess.run(
            [elsewhere("codex") or "codex", "features", "list"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return listed.returncode == 0 and any(
        line.split()[:1] == [feature] for line in listed.stdout.splitlines()
    )


#: What a thread is opened under in place of :data:`_WRITING` where Codex's own sandbox holds
#: the fence (:meth:`CodexAgent.holds`): that sandbox rather than none, which each turn then
#: says the whole of (:func:`held_policy`), and nothing asked. An approval granted is a command run
#: outside Codex's sandbox, and there nothing else is around it -- so such a thread is never
#: opened in a wider sandbox than this, and where requirements forbid `never` it asks and is
#: refused whatever would leave the sandbox (:meth:`CodexAgent.grants`).
_HOLDING = {"approvalPolicy": "never", "sandbox": "workspace-write"}

#: A turn's `sandboxPolicy` for a `read-only` sandbox whose fence grants the network: the
#: filesystem read-only, as the fence writes nothing, and the network the fence grants left to
#: the commands. `turn/start` takes it and keeps it for every turn after, and it is sent with each.
_REACHING = {"type": "readOnly", "networkAccess": True}

#: A turn's `sandboxPolicy` for a sandbox whose turns land on another machine, where the
#: fence holds what that sandbox would: Codex's own sandbox left out, and the model told the
#: commands it runs are held by one from outside. Codex wraps a sandboxed command in a helper
#: -- `bwrap`, or itself as `codex-linux-sandbox` -- and under an anchor that helper is a
#: command like any other, run on the target where it may not be installed, cannot start, and
#: would be handed this machine's paths besides: on codex-cli 0.153.4 every command of a
#: `read-only` thread under a supervised anchor answered `bwrap: setting up uid map:
#: Permission denied` and never ran. The anchor holds the fence on both machines instead
#: (:meth:`~hmz.coganchor.agents.AgentBase._abroad`), and :func:`held_outside` says where that holds
#: the sandbox -- and where a fence around Codex here does, Codex's own sandbox being one that
#: cannot start inside it. `networkAccess` is filled in from the fence.
_EXTERNAL = {"type": "externalSandbox"}


def held_outside(config: AgentConfig, sandbox: object) -> bool:
    """Whether a sandbox a turn runs in is held by the fence rather than by Codex.

    Where the agent's turns land on another machine and its fence -- held there by the
    anchor, on both machines -- is at least as narrow as the sandbox: writing nothing at
    `read-only`, and nothing but the workdir at `workspace-write`. A fence wider than the
    sandbox, or none, leaves it to Codex's own, which is what it always was.

    And on Linux or a Mac wherever a fence is held around Codex here, in a sandbox, whatever
    its width: Codex's own sandbox cannot start inside it. On Linux Landlock forbids the
    mounts bubblewrap makes (`bwrap: Failed to make / slave: Operation not permitted`), and
    codex-cli 0.163.0 with :data:`_LANDLOCK` on panics with `filesystem-restricted execution
    requires bubblewrap`, so every command of a sandboxed turn failed. On a Mac the fence is
    Seatbelt, and Codex's own sandbox is Seatbelt too, which cannot be applied inside another
    -- on codex-cli 0.154.0 every command of a `read-only` thread inside a fence answered
    `sandbox-exec: sandbox_apply: Operation not permitted` and never ran. What is held there
    is the fence, which is the grant, its network included; a sandbox narrower than it --
    `workspace-write` that a Codex refusing `danger-full-access` stepped down to, under a
    fence that writes the home -- is not held beyond it.

    Args:
      config: What the agent runs at.
      sandbox: The sandbox a turn runs in, as the server may have stepped it down.

    Returns:
      True where the turn is to be told its commands are sandboxed from outside
      (:data:`_EXTERNAL`).
    """
    fence = config.fence
    if fence is None or fence.open or sandbox not in _SANDBOXED:
        return False
    if config.machine is None:
        return sys.platform in ("darwin", "linux")
    if not fence.drawn:
        return False
    if sandbox == _READING["sandbox"]:
        return not fence.writes
    return not fence.outward


def held_policy(fence: Fence, cwd: str) -> dict[str, Any]:
    """The `sandboxPolicy` a turn is sent where Codex's own sandbox holds its fence.

    Read-only where the fence does not let the directory it works in be written, the network
    as the fence has it; else `workspaceWrite`, whose roots are what the fence writes but for
    the devices and `/proc`, which a sandbox Codex makes already lets a command use, and
    which leaves out `/tmp` and `$TMPDIR` where the fence does. Reading is everything, which
    is all Codex's sandbox can say of it.

    Args:
      fence: The fence.
      cwd: Where the session works.

    Returns:
      The policy.
    """
    if not fence.allows(cwd, write=True):
        return {"type": "readOnly", "networkAccess": fence.online}
    tmpdir = os.environ.get("TMPDIR", "")
    return {
        "type": "workspaceWrite",
        "writableRoots": [
            one
            for one in fence.write
            if not any(
                one == at or one.startswith(f"{at}/") for at in ("/dev", "/proc")
            )
        ],
        "networkAccess": fence.online,
        "excludeSlashTmp": not fence.allows("/tmp", write=True),  # noqa: S108
        "excludeTmpdirEnvVar": not (
            tmpdir.startswith("/") and fence.allows(tmpdir, write=True)
        ),
    }


def sandboxing(fence: Fence | None, service_tier: str = "default") -> dict[str, Any]:
    """What a thread is opened with, read off the grant the agent's fence holds.

    :data:`_READING` for a fence that writes nothing (:attr:`~hmz.coganchor.fence.Fence.writes`),
    :data:`_WRITING` for one that writes somewhere, and no sandbox and no approval policy at
    all for an agent with no fence -- one driven by hand, which is Codex left at its own
    defaults, exactly as it would be for somebody running the CLI themselves.

    ``priority`` is Codex's own word for the common ``fast`` tier and is the only other thing
    said here that a bare app server would not have said for itself; ``default`` is what it
    runs at when nobody asks, and is what an agent nobody configured a tier for asks for.

    Args:
      fence: The agent's fence, or None for an agent with none.
      service_tier: The common provider service tier requested for this agent.

    Returns:
      The settings to send with the thread. :func:`turning` is what a turn of it takes.
    """
    service = _PRIORITY if service_tier == _FAST else "default"
    if fence is None:
        return {"serviceTier": service}
    return {"serviceTier": service} | (_WRITING if fence.writes else _READING)


#: The common tier that buys lower latency, as the price list names it too, and Codex's own
#: word for it, which a thread and a turn are sent.
_FAST = "fast"
_PRIORITY = "priority"


def served(settings: Mapping[str, Any]) -> str:
    """The tier a call sent with these settings is priced at, as the price list names it.

    Args:
      settings: What the call was sent, :func:`sandboxing`'s `serviceTier` among them.

    Returns:
      `fast` for Codex's `priority`, and "" for the standard tier.
    """
    return _FAST if settings.get("serviceTier") == _PRIORITY else ""


def turning(settings: Mapping[str, Any]) -> dict[str, Any]:
    """The same settings, less the ones only a thread call takes.

    Args:
      settings: What :func:`sandboxing` said, as the server may have stepped it down.

    Returns:
      What `turn/start` names and reads, which is everything of that but :data:`_THREAD_ONLY`.
    """
    return {key: value for key, value in settings.items() if key not in _THREAD_ONLY}


#: What a Codex somebody else settled the rules for says when a call names a setting its
#: requirements forbid -- an enterprise policy delivered with the account, a
#: `requirements.toml` or `managed_config.toml` under `/etc/codex`, a profile a Mac's device
#: management put there. It refuses the whole call rather than running it otherwise, in one
#: of two sentences, word for word what codex-cli 0.163.0 says: ``invalid value for
#: `approval_policy`: `never` is not in the allowed set [...] (set by <where>)``, the same of
#: `sandbox_mode`, and ``\`approval_policy = "never"\` cannot be used because requirements do
#: not allow \`sandbox_mode = "danger-full-access"\` ...``, which is the sandbox refused.
_DISALLOWED = re.compile(
    r"invalid value for `(approval_policy|sandbox_mode)`: `([^`]+)` is not in the allowed set"
    r"|requirements do not allow `(sandbox_mode) = \"([^\"]+)\"`"
)

#: Where a refusal says the requirement came from.
_SET_BY = re.compile(r"\(set by ([^)]+)\)")

#: What each setting a refusal names is called in a call.
_SETTINGS = {"approval_policy": "approvalPolicy", "sandbox_mode": "sandbox"}


#: Each value a call may name, by what is left of it once a refusal's spelling is set aside:
#: a refusal may name a value as Codex's own code does, where `untrusted` is `UnlessTrusted`.
_NAMED = {re.sub(r"[^a-z]", "", one): one for one in (*_WIDTHS, *_ASKING, "never")} | {
    "unlesstrusted": "untrusted"
}


#: The feature that is Codex's own memory across sessions -- the summary of what it noted read
#: into every thread's instructions, and notes drawn out of each turn and consolidated into
#: `memories/` under its home, which in a virtual home is the user's own -- by both names it
#: answers to, the second its older spelling. Off by default on codex-cli 0.177.4, and said off
#: by both for an agent that keeps the CLI's memory out
#: (:attr:`~hmz.coganchor.agents.config.AgentConfig.memory`): Codex reads its `features` table
#: in the order of its keys, so a `memory_tool = true` in any layer was seen to turn memory
#: back on over `--disable memories` alone. What outranks both -- a requirement pinning it, a
#: managed config -- is asked of the server as it starts
#: (:func:`~hmz.harnessdrivers.builtin.codex.settled.memory_left`).
_MEMORIES = ("memories", "memory_tool")

#: The setting that writes each thread down as one no memory is drawn from: its rollout kept
#: where the CLI's own sessions are -- on a machine set to keep sessions out of the epic -- is
#: then never read into a memory by a Codex of the user's that has the feature on. Said off
#: with :data:`_MEMORIES`; true unless it is told, since 0.153.4.
_DRAWN = "memories.generate_memories"


#: What lets Codex run agents of its own, by codex-cli 0.177.4's own rule: `agents.enabled`,
#: true unless it is told otherwise, and the `multi_agent_v2` feature, under which it runs them
#: whatever `agents.enabled` says. A server started with both off runs none. Said off for an
#: agent that keeps them out (`CodexAgentConfig.own_agents`), and what outranks the command
#: line is asked of the server as it starts
#: (:func:`~hmz.harnessdrivers.builtin.codex.settled.agents_left`).
_AGENTS = "agents.enabled"
_MULTI_AGENT = "multi_agent_v2"

#: The features under which Codex runs a model of its own beside the turn's that it reports to
#: no client, each off unless told (0.177.4): the one that compacts a thread's context in the
#: background, by a request the thread's totals do not count and no item need say, and Guardian
#: v2 and v3, which score the agent's tools on a model of their own. Said off with
#: :data:`_AGENTS` and :data:`_MULTI_AGENT`, by flags a workspace's own layer cannot outrank.
_ASIDE = ("async_compaction", "guardianv2", "guardianv3")

#: The setting that runs Guardian v2 whatever its feature says, unless a requirement pins the
#: feature off.
_GUARDIAN_PROVIDER = "guardian_model_provider"


def _plain(value: str) -> str:
    """A setting's value as a call names it, however a refusal spelled it."""
    return _NAMED.get(re.sub(r"[^a-z]", "", value.lower()), value)


@dataclass
class _Requirements:
    """What the requirements a Codex runs under let a thread be opened at.

    Read from the server itself as it starts (`configRequirements/read`, which reads no file
    and runs no model), and added to by whatever a call is refused after: a Codex too old to
    be asked, or requirements that changed under a running server.

    Attributes:
      allowed: The values each setting -- `approvalPolicy`, `sandbox`, `approvalsReviewer` --
        may take, or None for one the requirements say nothing of.
      refused: The values of each a call was refused, as :func:`_plain` says them.
      source: Where the requirements come from, where something said.
      reviews: Whether this Codex was asked them, and so is new enough to be told who
        reviews a request (:data:`_REVIEWER`): one that predates the asking is not told.
      pinned: The features they pin on, by name, which nothing a server is started with
        turns off.
    """

    allowed: dict[str, frozenset[str] | None] = field(
        default_factory=dict[str, "frozenset[str] | None"]
    )
    refused: collections.defaultdict[str, set[str]] = field(
        default_factory=lambda: collections.defaultdict(set)
    )
    source: str = ""
    reviews: bool = False
    pinned: frozenset[str] = frozenset()

    @classmethod
    def read(cls, answer: object) -> _Requirements:
        """What `configRequirements/read` answered, which is None where nothing is required.

        Args:
          answer: The answer's result.

        Returns:
          What they allow.
        """
        said: object = (
            cast("dict[str, Any]", answer).get("requirements")
            if isinstance(answer, dict)
            else None
        )
        if not isinstance(said, dict):
            return cls(reviews=True)
        said = cast("dict[str, Any]", said)
        profiles: object = said.get("allowedPermissionProfiles")
        sandboxes = (
            [
                mode
                for mode, name in _PROFILES.items()
                if cast("dict[str, Any]", profiles).get(name)
            ]
            if isinstance(profiles, dict)
            else said.get("allowedSandboxModes")
        )

        def named(values: object) -> frozenset[str] | None:
            if not isinstance(values, list):
                return None
            # A granular policy is a table rather than a name, and nothing this asks for.
            return frozenset(
                _plain(one)
                for one in cast("list[object]", values)
                if isinstance(one, str)
            )

        features: object = said.get("featureRequirements")
        return cls(
            allowed={
                "approvalPolicy": named(said.get("allowedApprovalPolicies")),
                "sandbox": named(sandboxes),
                "approvalsReviewer": named(said.get("allowedApprovalsReviewers")),
            },
            source="configRequirements/read",
            reviews=True,
            pinned=frozenset(
                str(name)
                for name, on in cast("dict[str, object]", features).items()
                if on is True
            )
            if isinstance(features, dict)
            else frozenset(),
        )

    def allows(self, settings: Mapping[str, Any]) -> bool:
        """Whether a thread may be opened under these settings.

        Args:
          settings: What it would be opened under.

        Returns:
          Whether none of them is forbidden.
        """
        for key, value in settings.items():
            allowed = self.allowed.get(key)
            if allowed is not None and value not in allowed:
                return False
            if value in self.refused.get(key, ()):
                return False
        return True

    def learns(self, refused: Failed) -> bool:
        """Notes what a refused call says these requirements forbid.

        Args:
          refused: The refusal.

        Returns:
          Whether it said something not known already -- and so whether the call is worth
          making again under what is left.
        """
        try:
            said = str(json.loads(str(refused.stderr or "{}")).get("message", ""))
        except (ValueError, AttributeError):
            return False
        learnt = False
        for found in _DISALLOWED.finditer(said):
            setting, value = (str(one) for one in found.groups() if one)
            held = self.refused[_SETTINGS[setting]]
            learnt |= _plain(value) not in held
            held.add(_plain(value))
        if learnt and (by := _SET_BY.search(said)) is not None:
            self.source = by.group(1)
        return learnt

    def choose(
        self, wanted: Mapping[str, Any], outside: Callable[[str], bool]
    ) -> dict[str, Any] | None:
        """The most a thread asked for at `wanted` may be opened at, where nothing reviews it.

        The sandbox asked for where it is allowed, else the next wider -- only where a fence
        around Codex holds it rather than Codex's own sandbox, which a wider one would hold
        less of -- and then the next narrower. In each, `never` first, then :data:`_ASKING`,
        whose requests this client grants (:meth:`CodexAgent.grants`). But asking first in a
        sandbox narrower than asked for, where what the agent asks for is what the narrowing
        took from it -- and only where it is granted; and `never` there only where a fence
        holds that sandbox, Codex's own then being left out of its turns (:data:`_EXTERNAL`):
        elsewhere either is writes the fence grants refused. Not `untrusted` where the agent's
        requests are refused, which would be every command refused; and where a hook hung on
        `PERMISSION_REQUEST` asks for it, only ever something that also asks: a hook that is
        never asked is a hook nothing obeys.

        Args:
          wanted: What :func:`sandboxing` says, with the policy the agent asks for.
          outside: Whether a fence around Codex, rather than its own sandbox, holds the
            agent at a sandbox (:meth:`CodexAgent.outside`).

        Returns:
          The settings, or None where nothing allowed will do -- and for an agent with no
          fence, which names nothing to forbid, `wanted` as it stands.
        """
        sandbox = wanted.get("sandbox")
        if sandbox not in _WIDTHS:
            return dict(wanted)
        policy = str(wanted.get("approvalPolicy") or "never")
        at = _WIDTHS.index(sandbox)
        granting = outside(sandbox)
        wider = [one for one in _WIDTHS[at + 1 :] if outside(one)]
        for one in [sandbox, *wider, *reversed(_WIDTHS[:at])]:
            if policy != "never":
                policies: tuple[str, ...] = (
                    policy,
                    *(p for p in _ASKING if p != policy),
                )
            elif _WIDTHS.index(one) < at:
                policies = (*(_ASKING if granting else ()),) + (
                    ("never",) if outside(one) else ()
                )
            elif granting:
                policies = ("never", *_ASKING)
            else:
                policies = ("never", _ASKING[0])
            for asked in policies:
                settings = {"sandbox": one, "approvalPolicy": asked}
                if asked != "never" and self.reviews:
                    settings |= _REVIEWER
                if self.allows(settings):
                    return dict(wanted) | settings
        return None

    def forbidding(self, wanted: Mapping[str, Any]) -> str:
        """Why no thread asked for at `wanted` can be opened, in a line a person can act on.

        Args:
          wanted: What was asked for.

        Returns:
          The line.
        """

        def listed(key: str) -> str:
            allowed = self.allowed.get(key)
            said = "any" if allowed is None else ", ".join(sorted(allowed)) or "none"
            refused = sorted(self.refused.get(key, ()))
            return said + (f" (refused: {', '.join(refused)})" if refused else "")

        return (
            f"codex: the requirements this machine's Codex runs under"
            f" ({self.source or 'requirements'}) allow approval policies"
            f" {listed('approvalPolicy')}, sandboxes {listed('sandbox')} and approvals"
            f" reviewers {listed('approvalsReviewer')}; none of them runs an agent asked"
            f" for sandbox {wanted.get('sandbox')} with approval"
            f" {wanted.get('approvalPolicy')} within its permission, with no model"
            " reviewing what it asks"
        )
