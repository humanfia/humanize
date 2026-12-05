# The Humanize Protocol: The Flow API

## Abstract

This document specifies the flow API `hmz.flows`, the Python module against which a flow is
written: how a flow is declared, defined, loaded, called and resumed, what a flow observes of its
agents, sessions, turns, hooks and environments, the budget a flow runs under, the grammar and
resolution of a flow ref, the sources flows are found in, and the exceptions the module defines.

## Status of This Document

This document is one of the documents of the Humanize Protocol, which README lists. It is
normative. It is cited by the tag [FLOWS].

## Table of Contents

- [1. Introduction](#1-introduction)
- [2. Terminology](#2-terminology)
- [3. Module surface](#3-module-surface)
- [4. Defining a flow](#4-defining-a-flow)
- [5. Flow context, state and resumption](#5-flow-context-state-and-resumption)
- [6. Agents](#6-agents)
- [7. Permissions and approval](#7-permissions-and-approval)
- [8. Sessions and turns](#8-sessions-and-turns)
- [9. Hooks](#9-hooks)
- [10. Outworlder](#10-outworlder)
- [11. Environments](#11-environments)
- [12. Budgets and usage](#12-budgets-and-usage)
- [13. Calling another flow](#13-calling-another-flow)
- [14. Flow sources](#14-flow-sources)
- [15. Exceptions](#15-exceptions)
- [16. Security Considerations](#16-security-considerations)
- [17. References](#17-references)
  - [17.1. Normative References](#171-normative-references)

## 1. Introduction

This document specifies the behaviour of the Python module `hmz.flows`. The signature of every
name the module exports is stated by the stub files under `protocol/flow/hmz/` [FLOW-STUBS]: the
empty `protocol/flow/hmz/__init__.pyi` and `protocol/flow/hmz/flows/__init__.pyi`. The stubs follow
PEP 484 [PEP484] and are normative for every signature: every exported name, every class with its
bases, every method, property and attribute, every parameter with its name, kind and default, every
return type, and `__all__`. This document cites a name of the stubs by its dotted path, as
`hmz.flows.Agent.run`, and states the behaviour behind it.

Where a clause of this document says `protocol`, it means a class that the stubs declare as a
`typing.Protocol`.

The following are out of scope of this document and are specified where cited:

- How an epic is started, with its roles, params and budget, and how it is resumed and stopped:
  [DAEMON] and [METHODS].
- The `hmz.sdk` package, which runs flows as a client of the daemon and holds the in-memory fakes
  for testing a flow: it is a component of its own, which depends on this one.
- The processes a flow runs in, and what they read, write and start: those of the daemon, which
  runs every epic ([DAEMON-PROCESSES]); the flow API reads and writes nothing beyond what this
  document states.
- The layout and format of files hmz writes, including the progress record of a resumable epic, kept
  conversations, flowverse clones and installed flows: Section 4, Section 6 and Section 7 of
  [DAEMON-FILES].
- How a permission is enforced on a harness (the fence, and what the harness is told of it), the
  harness configuration layering, and each harness's accepted models and efforts: Section 4 of
  [CONCEPTS].
- Accounts a turn runs as: Section 16 of [DAEMON-AGENTS].
- How a harness is started and works on the machine a turn's harness choice (Section 8.2) names,
  and mirrors: Section 6 of [DAEMON].
- Environment backends, runtimes, and how resources size a container or job: Section 7 of [DAEMON].
- Which epic a resume picks up, and what an epic records: Section 5 of [DAEMON].
- The behaviour of a chat, which is not a flow: Section 17 of [DAEMON-AGENTS].

The key words "MUST", "MUST NOT" and "MAY" in this document are to be interpreted as described in
BCP 14 [RFC2119] [RFC8174] when, and only when, they appear in all capitals, as shown here.

The conventions for numbering and citation, and every term of the shared glossary, are those of
Section 3 of the README.

## 2. Terminology

Terms defined in [CONCEPTS] (among them **hmz**, **user**, **machine**, **this machine**, **home**,
**workspace**, **flow**, **flow author**, **epic**, **role**, **agent**, **harness**, **harness
machine**, **env**, **env machine**, **mirror**, **mirrored session**, **native harness**,
**carried harness**, **harness choice**, **runtime**, **account**, **session**, **side question**)
are used with the meaning given there.

**2.1** **Flow function**: the `async` function to which the decorator returned by `flow` (Section
4.1) is applied.

**2.2** **Flow object**: an object satisfying the `Flow` protocol (Section 4.3), as returned by
`flow` or by `load`.

**2.3** **Flow call**: one awaited invocation of a flow object. The **top call** of an epic is the
flow call hmz makes to start the epic; every other flow call is made by a flow function and is a
**nested call**. For a nested call, the flow call whose flow function made it is the **caller** and
the nested call is the **callee**.

**2.4** **Role type**: the class annotating one key of an `AgentCollection` or `EnvCollection`
subclass.

**2.5** **Mixin**: a class exported by `hmz.flows` whose name ends in `AgentMixin` or `EnvMixin`.
A role type **declares** a mixin when the mixin is among the role type's bases, directly or through
another mixin. A **common set** is a mixin whose only bases are other mixins and `Protocol`; declaring
it declares exactly those mixins.

**2.6** **Harness protocol**: one of the classes that are values of `HARNESS_AGENTS` (Section
6.4).

**2.7** **Runtime-filled role**: an agent role whose role type is `Outworlder` or a subclass of
it, or an environment role whose role type is `LocalEnv` or a subclass of it.

**2.8** **Handed object**: an object hmz passes to a flow function or hook as an agent, an
environment, a session, a flow context or a flow state. A handed object satisfies the corresponding
protocol of `hmz.flows` structurally and is not an instance of that protocol.

**2.9** **Grant**: the set of mixins, the `Permission`, the skills, the fake tools and the fake
command lines that a handed agent or environment allows a flow to use.

**2.10** **Turn**: one awaited call of `Agent.run` (Section 8.2), from the moment it is called
until it returns or raises.

**2.11** **Moment**: a point in a session at which a hook is called; one member of `HookKind`
(Section 9.1).

**2.12** **Hook**: an `async` callable that hmz calls at one moment of every session of one agent.

**2.13** **Ref**: a string naming a flow, of the grammar in Section 13.2.

**2.14** **Flow source**: one place hmz finds flows in: `local`, `user`, `official`, or another
flowverse (Section 14).

**2.15** **Flowverse**: a named flow source. A flowverse other than `local` and `user` is backed
by an **index**: a git repository of release manifests (Section 14.4).

**2.16** **Resumable flow**: a flow defined with `resumable=True`.

**2.17** **Resumed call**: a flow call that picks up a flow call of an earlier epic (Section
5.4).

**2.18** **Kept session**: a session written into a flow state (Section 5.3).

**2.19** **Effective budget**: the limits a flow call or turn is held to, combining its own budget
with every budget above it (Section 12.2).

**2.20** **Away**: the state of an outworlder in which no person answers it (Section 10.2).

**2.21** **The epic's workspace environment**: the environment whose workdir is the workspace the
epic was started in, on this machine.

**2.22** **Default environment**: the environment a turn given no environment works in, at a point
of a flow call, as Section 11.9 specifies.

## 3. Module surface

### 3.1. Importing

**3.1.1** `hmz.flows` MUST be importable without importing any module of hmz outside `hmz.flows`
and its submodules, save the modules that define `FakeTool`, `FakeCli` and `FakeCommand` (Section
3.2.2).

**3.1.2** `hmz.flows.__all__` MUST list exactly the names of `__all__` of the stubs, and each
MUST be importable from `hmz.flows`.

**3.1.3** Every class that the stubs declare as a `typing.Protocol` MUST be a `typing.Protocol`
at run time. A handed object MUST satisfy its protocol and every mixin of its grant
structurally.

**3.1.4** A handed agent or environment MUST allow exactly its grant. An operation that needs a
mixin absent from the grant MUST raise `CapabilityNotGranted`, whether or not the harness or machine
underneath supports the operation.

**3.1.5** The message of an exception raised by hmz is informative. No paragraph of this
document constrains the wording of such a message unless the paragraph quotes the message.

### 3.2. Exported names

**3.2.1** The exported names of Section 3.1.2, grouped by the section that specifies them, are:

| Group | Names | Section |
| --- | --- | --- |
| Defining | `flow`, `Flow`, `FlowFn`, `PooledFlowFn`, `FlowParams`, `FlowContext`, `FlowState`, `load` | Section 4, Section 5, Section 13 |
| Agents | `AgentCollection`, `Agent`, `Session`, `Outworlder`, `HarnessKind`, `HARNESS_AGENTS` | Section 6, Section 8, Section 10 |
| Asking | `Markdown`, `Code`, `Diff`, `Table`, `Image`, `Json`, `Chart`, `Block`, `Face`, `FACE_GUIDE` | Section 10.5, Section 10.7 |
| Harness protocols | `ClaudeCodeAgent`, `CodexAgent`, `CursorAgent`, `OpenCodeAgent`, `MiMoCodeAgent`, `MiniMaxCodeAgent`, `QwenCodeAgent`, `KimiCodeAgent`, `GrokBuildAgent`, `PiAgent`, `OhMyPiAgent`, `AntigravityAgent`, `DeepSeekHarnessAgent`, `LiteLLMAgent`, `AcpAgent` | Section 6.4 |
| Agent mixins | `FakeToolAgentMixin`, `GoalCommandAgentMixin`, `LoopCommandAgentMixin`, `SteeringAgentMixin`, `PermissionRequestHookAgentMixin`, `SubagentStartHookAgentMixin`, `SubagentStopHookAgentMixin`, `AskUserHookAgentMixin`, `ForkInPlaceAgentMixin`, `ForkAgentMixin`, `BlockingPreToolUseHookAgentMixin` | Section 6.5 |
| Common sets of agent mixins | `SubagentHookAgentMixin`, `InteractiveAgentMixin`, `SupervisedAgentMixin` | Section 6.5 |
| Fake tools and command lines | `FakeTool`, `FakeCli`, `FakeCommand` | Section 6.6 |
| Permissions | `Permission`, `PRESETS`, `Access`, `Rule`, `allow`, `read_only`, `deny` | Section 7 |
| Budgets | `Budget`, `Graceful`, `Usage` | Section 12 |
| Environments | `EnvCollection`, `Env`, `Machine`, `EnvBackendKind`, `SequenceNotStr`, `ExecResult`, `Deriving`, `current_env` | Section 11 |
| Backend types | `LocalEnv`, `SshEnv`, `DockerEnv`, `SwarmEnv`, `AppleContainerEnv`, `SlurmEnv`, `ENV_BACKENDS`, `SshEnvPool`, `DockerEnvPool`, `SwarmEnvPool`, `AppleContainerEnvPool`, `SlurmEnvPool`, `ENV_POOL_BACKENDS` | Section 11.3, Section 11.10 |
| Pools | `EnvPoolCollection`, `EnvPool`, `Acquiring`, `CPUEnvPoolMixin`, `MemoryEnvPoolMixin`, `GPUEnvPoolMixin` | Section 11.10 |
| Common sets of environment and pool mixins | `WorkspaceEnvMixin`, `RepoEnvMixin`, `ComputeEnvMixin`, `AcceleratedEnvMixin`, `ComputeEnvPoolMixin`, `AcceleratedEnvPoolMixin` | Section 11.11 |
| Environment mixins | `ShellEnvMixin`, `BashEnvMixin`, `FilesEnvMixin`, `SubdirEnvMixin`, `GitWorktreeEnvMixin`, `TemporaryClonedDirEnvMixin`, `ScratchDirEnvMixin`, `RewindableEnvMixin`, `GitEnvMixin`, `CPUEnvMixin`, `MemoryEnvMixin`, `GPUEnvMixin`, `ImageEnvMixin` | Section 11.5 to Section 11.8 |
| Hooks | `HookKind`, `HookFn`, `HookParams`, `HookResult`, `HOOK_TYPES`, and `<Moment>HookParams`, `<Moment>HookResult` for each of the eleven moments | Section 9 |
| Exceptions | `FlowException` and every class under it | Section 15 |

**3.2.2** `FakeTool`, `FakeCli` and `FakeCommand` MUST be importable from `hmz.flows` alone; this
protocol states no other import path for them.

## 4. Defining a flow

### 4.1. `flow`

**4.1.1** `flow` applied to a flow function (`@flow`) MUST return a flow object. `flow` called
with keyword arguments only MUST return a decorator, which applied to a flow function MUST return
a flow object.

**4.1.2** The flow's agent roles, environment roles, pool roles and params model are its four
declarations. Each MUST be read from `flow`'s keyword of its name (`agents`, `envs`, `pools`,
`params`), from the flow function's parameters, or from both. A parameter other than the first
declares by its annotation:

1. a subclass of `AgentCollection`, `EnvCollection` or `EnvPoolCollection`: every role of that
   kind, as that collection;
2. a subclass of `FlowParams`: the params model;
3. `FlowContext`: the parameter the flow call's context is passed as;
4. a subclass of `Agent`, of `Env`, or `EnvPool[E]` or a subclass of it: one role of that kind,
   named as the parameter, required; and the same type or `None`, with the default `None`: one
   such role that MAY be left out.

A parameter whose annotation declares none of these, or that has no annotation, and that is named
`agents`, `envs`, `pools`, `params` or `ctx`, MUST be read as what its name says. Where `flow` is
given a keyword and a parameter annotation declares the same thing, the two MUST be one class. A
flow that declares no agent or environment roles has none; one that declares no params model takes
`FlowParams`; one that declares no pools declares none.

**4.1.3** The flow's name MUST be `name` where `name` is not `None`, and the flow function's
`__name__` otherwise. The flow's name MUST match the regular expression
`[A-Za-z0-9_][A-Za-z0-9_.-]*`.

**4.1.4** The flow's description MUST be `description` where it is not `None`; otherwise the first
line of the flow function's docstring where the function has one; otherwise `None`.

**4.1.5** A flow defined with `hidden=True` MUST NOT be listed by any list of flows an interface of
hmz shows. It MUST still be loadable by its ref and runnable.

**4.1.6** A flow defined with `resumable=True` MUST be given a flow state (Section 5.2) and MUST
be eligible for resumption (Section 5.4). A flow defined with `resumable=False` MUST NOT be given
a flow state and MUST NOT be eligible for resumption.

**4.1.7** The decorator MUST raise `FlowDefinitionError` when any of the following holds, and MUST
NOT return a flow object:

1. The function is not a coroutine function.
2. The function's signature cannot be read.
3. The function has no positional first parameter, or another positional-only one.
4. `flow` is given `agents`, `envs`, `params` or `pools`, and the function takes it neither as a
   parameter (Section 4.1.2) nor through `**kwargs`.
5. The function has a parameter other than the first that declares nothing (Section 4.1.2) and
   has no default.
6. `agents` is not a subclass of `AgentCollection`.
7. `envs` is not a subclass of `EnvCollection`.
8. `params` is not a subclass of `FlowParams`.
9. `params` declares a field or an alias named `budget`.
10. The flow's name does not match the expression of Section 4.1.3.
11. `pools` is neither `None` nor a subclass of `EnvPoolCollection`.
12. `flow`'s keyword and a parameter's annotation declare one thing as two classes.
13. One kind of role is declared both as a collection and as roles of their own, or two parameters
    declare one collection, the params model, or the context.
14. A parameter declares a role that MAY be left out and its default is not `None`.

**4.1.8** hmz MUST resolve the flow function's annotations as the decorator runs where they
resolve then, and the role annotations of the collections no earlier than the first time the flow
is called or described, against the global and local namespaces in which `flow` was called; a
function annotation that does not resolve as the decorator runs MUST be resolved then. Item 12 of
Section 4.1.9 MUST be raised where one still does not resolve, unless its parameter is read by its
name (Section 4.1.2). Annotations written as strings, `from __future__ import annotations`, and collections
declared inside a function MUST resolve. `NotRequired`, `Required`, `ReadOnly` and `Annotated`
wrappers MUST be read through.

**4.1.9** On resolving the role annotations, hmz MUST raise `FlowDefinitionError` when any of the
following holds:

1. An annotation is a string that does not resolve.
2. An annotation is not a class.
3. An agent role type is not a subclass of `Agent`.
4. An environment role type is not a subclass of `Env`.
5. An agent role type declares an environment mixin, or an environment role type declares an agent
   mixin.
6. An agent role type derives from two distinct harness protocols.
7. An `Outworlder` role type derives from a harness protocol or declares a mixin.
8. An agent role type's `permission` is not a `Permission`.
9. An agent role type's `skills` is not a tuple or list of non-empty strings.
10. An agent role type's `tools` is not a tuple or list of `FakeTool`, names two tools of one name,
    or is non-empty on a role type that does not declare `FakeToolAgentMixin`.
11. An agent role type's `clis` is not a tuple or list of `FakeCli`, names two command lines of one
    name, or is non-empty on a role type that is `LiteLLMAgent`, a subclass of it, or an
    `Outworlder`.
12. An environment role type's `cpu_count`, `memory`, `gpu_count` or `gpu_memory`, where its
    mixin is declared, is not an `int` of at least 0, or is a `bool`.
13. An environment role type's `image`, where `ImageEnvMixin` is declared, is not a string without
    whitespace.
14. A pool role type is neither `EnvPool[E]` nor a class deriving from it, for an `E` that is a
    subclass of `Env`.
15. A pool role's `E` is `LocalEnv` or a subclass of it, or breaks item 5, 12, 13 or 22, or is
    bound to another backend than its pool role type (Section 11.10.10).
16. A pool role type's `max_cpu_count`, `total_cpu_count`, `max_memory`, `total_memory`,
    `max_gpu_count`, `total_gpu_count` or `max_gpu_memory`, where its mixin is declared, is neither
    `None` nor an `int` of at least 0, or is a `bool`, or is less than the amount `E` declares.
17. An environment role and a pool role have one name.
18. A class of a role type sets a field of Section 6.2.1 or Section 11.8.1 both under its name and
    under its earlier name, to two values that are not equal.
19. A class of a role type, other than a class of `hmz.flows`, sets a class attribute that is
    neither a dunder name nor callable, nor a property, static method or class method, and that
    no class of `hmz.flows` it derives from declares.
20. A collection declares a role named `get`, `items`, `keys` or `values`, or a role annotated as
    a type or `None` whose default is not `None`.
21. A function annotation does not resolve (Section 4.1.8).
22. An environment role type derives from two distinct backend environment types, or derives from
    `AppleContainerEnv` and declares `GPUEnvMixin`.
23. A pool role type derives from two distinct backend pool types.

**4.1.10** Where one module defines two flows of one name, hmz MUST raise `FlowDefinitionError`
when the module's flows are enumerated. Where two flow functions of one module bind one Python name,
the later binding MUST replace the earlier.

### 4.2. `FlowFn`

**4.2.1** hmz MUST call a flow function with the task as its first positional argument and
everything else as keyword arguments, one per parameter that declares something (Section 4.1.2):
each collection as an instance of its class, the params, the context, and each role of its own as
what fills it, `None` for one left out. A function that takes `**kwargs` MUST also be passed,
under the names `agents`, `envs`, `params`, `ctx`, and `pools` where it declares pools, each of
these it takes no parameter for.

**4.2.2** A collection MUST be a mapping from role name to what fills the role, holding one entry
per role that was given or that hmz filled, and MUST give each of these as an attribute of the
role's name; a role that MAY be left out and was neither given nor filled MUST be absent from the
mapping and MUST read as `None` as an attribute. A collection MUST NOT be changed.

**4.2.3** `params` MUST be an instance of the flow's params model. `ctx` MUST be the flow call's
`FlowContext`.

**4.2.4** The value the flow function returns MUST be the value of the flow call.

### 4.3. `Flow`

**4.3.1** `description` MUST be the flow's description (Section 4.1.4). `expected_agents`,
`expected_envs`, `expected_params` and `expected_pools` MUST be the values passed to `flow` as
`agents`, `envs`, `params` and `pools`. `resumable` MUST be the value passed to `flow` as
`resumable`.

**4.3.2** Calling a flow object is specified in Section 13.4.

### 4.4. `FlowParams`

**4.4.1** A flow author MUST declare a flow's params as fields of a subclass of `FlowParams`.

**4.4.2** Validation of a params model MUST refuse a key the model does not declare.

**4.4.3** Serialization of a params model MUST write an infinite or NaN float as the string
`"Infinity"`, `"-Infinity"` or `"NaN"`.

**4.4.4** Where hmz is given params for a flow call, it MUST read them as follows, in order:

1. An instance of the flow's own params model MUST be used as it is.
2. An instance of another `pydantic.BaseModel` MUST be dumped and validated into the model.
3. A mapping MUST be validated into the model. Where validation fails, each value that is a `str`
   and whose field failed MUST be parsed as JSON where it is JSON, and the mapping MUST be validated
   once more.
4. Any other value MUST raise `ParamsError`.

**4.4.5** A params value that fails validation under Section 4.4.4 MUST raise `ParamsError`.

## 5. Flow context, state and resumption

### 5.1. `FlowContext`

**5.1.1** Each flow call MUST have a context of its own.

**5.1.2** `flow` MUST be the flow object being called.

**5.1.3** `budget` MUST be the flow call's effective budget (Section 12.2) as of the moment it
is read.

**5.1.4** `usage` MUST be what the flow call and every flow call under it have spent, as of the
moment it is read.

**5.1.5** `state` MUST be the flow call's `FlowState` for a resumable flow, and `None` otherwise.

**5.1.6** `resumed` MUST be `True` where the flow call is a resumed call, and `False` otherwise.

### 5.2. `FlowState`

**5.2.1** `state[key] = value` MUST raise `StateNotSerializable` where `key` is not a `str`, and
where `value` cannot be serialized as JSON with infinities and NaN allowed. A refused write MUST
leave the state unchanged.

**5.2.2** What `state[key]` returns after `state[key] = value` MUST be the JSON round trip of
`value`, so that a fresh epic and a resumed one read identical values.

**5.2.3** Every write and every deletion MUST be durable before `__setitem__` or `__delitem__`
returns, so that an epic stopped or killed afterwards and then resumed reads the state as it was at
that write.

**5.2.4** `state[key]` and `del state[key]` MUST raise `KeyError` where nothing is kept under
`key`. `key in state` MUST be `True` exactly where something is kept under `key`.

**5.2.5** Mutating a value read from the state MUST NOT change the state. A flow MUST assign the
value again for the change to be kept.

**5.2.6** A resumable flow called where no progress is recorded (a nested call under a top call of
a flow that is not resumable) MUST be given a state held only for the epic's lifetime.

### 5.3. Sessions in state

**5.3.1** A flow MUST be able to write a `Session` into its state, alone or anywhere inside a
value. Such a write MUST keep the session's conversation as it stands at the write, and MUST NOT be
affected by any turn the session takes afterwards.

**5.3.2** The write of Section 5.3.1 MUST raise `StateNotSerializable`, and MUST write nothing,
where any of the following holds:

1. The session has taken no turn.
2. A turn of the session is under way.
3. The session is closed.
4. The session belongs to an agent handed to a flow call other than the one whose state is written.
5. The session is an outworlder's.
6. The session's harness does not fork (Section 6.4).
7. The session's harness does not keep its conversations as files (`opencode`, `mimo`).
8. The harness of the session's last turn ran on a machine other than this machine.

**5.3.3** Every read of a key whose value holds a kept session MUST return a new session of the
reading call's agent of the same role. The first turn of that new session MUST carry the kept
conversation on, from where it stood when written, as a fork.

**5.3.4** A kept session MUST be readable, and carried on, in the epic that wrote it and in every
epic that resumes that epic. More than one epic MUST be able to carry on one kept session, each
independently.

**5.3.5** The first turn of a session read back under Section 5.3.3 MUST raise
`UnsupportedOperation`, before its harness is started and before anything is copied, where any of
the following holds:

1. The role's agent is of a harness other than the one that kept the conversation.
2. The turn's harness choice puts its harness on a machine other than this machine.
3. The turn's harness is carried on this machine, its env machine is not this machine, its harness
   forks only in place (Section 6.4), and the turn's environment backend is `docker`, `swarm`,
   `slurm` or `apple-container`.

**5.3.6** The first turn of a session read back under Section 5.3.3 MUST raise `SessionError`
where the kept conversation no longer exists, or where the epic already holds a different copy of
that conversation that carrying this one on would replace.

**5.3.7** A session read back under Section 5.3.3 and written into the state again before it
takes a turn MUST be written as the kept conversation it carries on, without copying anything.

### 5.4. Resumption

**5.4.1** An epic MUST be resumable exactly where its top call is of a resumable flow. How a resume
is asked for, and which epic is picked up, is specified in Section 5 of [DAEMON] and by the method
`epic.start` ([METHODS]). **5.4.2** A resumed epic MUST be a new epic. The top call of a resumed epic
MUST be a resumed call of the earlier epic's top call, unconditionally.

**5.4.3** A nested call made under a resumed call MUST be a resumed call of the earlier epic's
nested call that has the same caller, the same callee ref, the same task, the same agents, the same
environments and the same params, taking such calls in the order they were made. Where no earlier
call remains unclaimed, the nested call MUST start afresh with an empty state.

**5.4.4** For Section 5.4.3, two agents MUST be the same where they have the same harness,
account, model, effort, permission and skills, and two environments MUST be the same where they were
derived by the same chain of derivations (Section 11.6) from the same backend, provider and
workdir. An outworlder made with `Outworlder.new()` MUST NOT be the same as the epic's own
outworlder.

**5.4.5** A resumed call of a resumable flow MUST see the state its earlier call had when that
epic ended. A flow that is not resumable MUST have no state, and its nested calls MUST still be
eligible for resumption.

**5.4.6** Temporary copies and scratch directories (Section 11.6) made by an epic whose top call
is of a resumable flow MUST be kept when the epic ends, and a resumed call that derives one by the
same id MUST be given the same directory.

## 6. Agents

### 6.1. `AgentCollection`

**6.1.1** A flow author MUST declare a flow's agent roles as Section 4.1.2 states: as parameters
of the flow function, or as the annotated attributes of a subclass of `AgentCollection`, each
annotated with its role type. The annotations of a collection's base classes, other than the
classes of `hmz.flows`, MUST be read too.

**6.1.2** A role annotated as its type or `None`, with the default `None`, or annotated
`NotRequired[...]`, MAY be left out by whoever runs or calls the flow. Every other role that is not
runtime-filled MUST be given.

**6.1.3** An `Outworlder` role MUST be filled by hmz (Section 10.1) and MUST NOT be given on the
command line.

### 6.2. `Agent`

**6.2.1** The class attributes `permission`, `skills`, `tools` and `clis` are part of the public
API. A flow author MUST declare a role's permission (Section 7), skills (Section 6.7), fake tools
and fake command lines (Section 6.6) by setting these attributes on the role type. Each MAY be set
under its earlier name, `_permission`, `_skills`, `_tools` and `_clis`, which hmz MUST read as it
reads the field: the first class of the role type's method resolution order, other than the
classes of `hmz.flows`, that sets the field under either name gives it. A role type that sets none
of them MUST have `permission` equal to `Permission()`, and `skills`, `tools` and `clis` empty.

**6.2.2** A handed agent's sessions MUST run under exactly its role type's `permission`, MUST be
given exactly its role's skills, MUST offer exactly its role's `tools`, and MUST put exactly its
role's `clis` on the agent's `PATH`.

**6.2.3** `role` MUST be the key of the `AgentCollection` the agent fills.

**6.2.4** `harness` MUST be the agent's `HarnessKind`.

**6.2.5** `model` MUST be the model as it was given.

**6.2.6** `effort` MUST be the effort in the harness's own words, and `""` where none was given or
the effort given was `auto`.

**6.2.7** `provider` MUST be the name of the account the agent's turns run as, and `""` where the
turns run as the account the harness is already signed into on the harness machine.

**6.2.8** `spawn` and `run` are specified in Section 8, `derive` in Section 7.3, and
the `on_*` methods in Section 9.

### 6.3. `HarnessKind`

**6.3.1** `HarnessKind` MUST have exactly the members and values of the stubs. Each value MUST be
the name by which the command line names that harness.

**6.3.2** `LITELLM` MUST denote a model called directly, one chat completion per turn over the
session's history, with no tools, no shell and no filesystem.

**6.3.3** `ACP` MUST denote a harness that a user added by hand and that hmz drives over the Agent
Client Protocol.

### 6.4. Harness protocols and `HARNESS_AGENTS`

**6.4.1** `HARNESS_AGENTS` MUST be a read-only mapping from every `HarnessKind` to its harness
protocol, as in the table of Section 6.4.2.

**6.4.2** Each harness protocol MUST derive from `Agent` and from exactly the mixins marked for it
below, and every harness MUST serve exactly the mixins marked for it:

| Kind | Protocol | Goal | Loop | Steer | Perm. request | Subagent start/stop | Ask user | Fake tools | Fork | Blocking pre-tool |
| --- | --- | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: | :-: |
| `claude` | `ClaudeCodeAgent` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | anywhere | ✓ |
| `codex` | `CodexAgent` | ✓ | | ✓ | ✓ | ✓ | ✓ | ✓ | anywhere | |
| `cursor-agent` | `CursorAgent` | | | | | ✓ | | | | |
| `opencode` | `OpenCodeAgent` | | | | | | | ✓ | in place | |
| `mimo` | `MiMoCodeAgent` | | | | | | | ✓ | in place | |
| `mcode` | `MiniMaxCodeAgent` | | | | | ✓ | | | | |
| `qwen` | `QwenCodeAgent` | | | | | | | ✓ | in place | ✓ |
| `kimi` | `KimiCodeAgent` | ✓ | | ✓ | ✓ | | ✓ | | anywhere | |
| `grok` | `GrokBuildAgent` | | | | | | | ✓ | in place | |
| `pi` | `PiAgent` | | | ✓ | | | ✓ | ✓ | in place | |
| `omp` | `OhMyPiAgent` | | | ✓ | | | ✓ | ✓ | in place | |
| `agy` | `AntigravityAgent` | | | | | | | ✓ | | |
| `dsh` | `DeepSeekHarnessAgent` | ✓ | | | | | | ✓ | | |
| `litellm` | `LiteLLMAgent` | | | | | | | | anywhere | |
| `acp` | `AcpAgent` | | | | | | | | in place | |

The columns are, in order, `GoalCommandAgentMixin`, `LoopCommandAgentMixin`, `SteeringAgentMixin`,
`PermissionRequestHookAgentMixin`, `SubagentStartHookAgentMixin` together with
`SubagentStopHookAgentMixin`, `AskUserHookAgentMixin`, `FakeToolAgentMixin`, then
`ForkAgentMixin` ("anywhere", which brings `ForkInPlaceAgentMixin` with it) or
`ForkInPlaceAgentMixin` alone ("in place"), and `BlockingPreToolUseHookAgentMixin`.

**6.4.3** A harness MUST fork sessions into any workdir on the same machine where it serves
`ForkAgentMixin`, only into the same workdir where it serves `ForkInPlaceAgentMixin` alone, and not
at all where it serves neither.

**6.4.4** A role typed as a harness protocol asks for that harness and every mixin marked for it.
Where such a role is given an agent of another harness, hmz MUST refuse: before an epic starts, as
the daemon's refusal to start it ([METHODS]), and in a nested call with `HarnessMismatch`.

**6.4.5** A role typed as `Agent` with mixins MAY be filled by any harness that serves every mixin
it declares.

**6.4.6** On a `grok` agent whose role offers any fake tool, each of the following turns MUST
raise `HarnessUnrecoverable`: a turn with an `output_schema`, the first turn of a fork, a turn whose
permission has `network` `False`, and a turn whose permission does not let it write the workdir.

### 6.5. Agent mixins

**6.5.1** `GoalCommandAgentMixin` MUST grant `run` of a prompt that, with leading whitespace
removed, is `/goal` or starts with `/goal` followed by whitespace. Such a turn MUST hand the
objective to the harness's own goal command, which pursues it until the harness decides it is met.

**6.5.2** `LoopCommandAgentMixin` MUST grant `run` of a prompt that, with leading whitespace
removed, starts with `/loop`. Such a prompt MUST be passed to the harness as written.

**6.5.3** `run` of a prompt of Section 6.5.1 or Section 6.5.2 on an agent whose grant lacks
the mixin MUST raise `CapabilityNotGranted` before anything is sent. hmz MUST pass every other
prompt to the harness unchanged and MUST NOT interpret any other slash command.

**6.5.4** `SteeringAgentMixin` MUST grant `steer` (Section 8.4).

**6.5.5** `PermissionRequestHookAgentMixin`, `SubagentStartHookAgentMixin`,
`SubagentStopHookAgentMixin` and `AskUserHookAgentMixin` MUST grant `on_permission_request`,
`on_subagent_start`, `on_subagent_stop` and `on_ask_user` respectively. Calling one of these on an
agent whose grant lacks its mixin MUST raise `CapabilityNotGranted`.

**6.5.6** `FakeToolAgentMixin` MUST permit a role type to declare a non-empty `tools`.

**6.5.7** `ForkInPlaceAgentMixin` MUST grant `fork` (Section 8.5) and the turns of Section 8.5.4
that cut a fork in the workdir its parent last worked in. `ForkAgentMixin` derives from
`ForkInPlaceAgentMixin` and MUST further grant a fork's first turn, and a later turn
(Section 8.2.9), in another workdir on the same machine.

**6.5.8** `BlockingPreToolUseHookAgentMixin` grants no method. A role declaring it MUST be filled
only by a harness that serves it, on which a `PRE_TOOL_USE` result refuses the tool (Section
9.2.5).

**6.5.9** The common sets MUST derive from exactly these mixins, and from `Protocol`:

| Common set | Mixins |
| --- | --- |
| `SubagentHookAgentMixin` | `SubagentStartHookAgentMixin`, `SubagentStopHookAgentMixin` |
| `InteractiveAgentMixin` | `SteeringAgentMixin`, `AskUserHookAgentMixin` |
| `SupervisedAgentMixin` | `InteractiveAgentMixin`, `GoalCommandAgentMixin`, `PermissionRequestHookAgentMixin` |

### 6.6. Fake tools and fake command lines

**6.6.1** Every session of an agent MUST offer each `FakeTool` of its role's `tools` to the
harness as a tool named `name`, described by `about`, taking the JSON Schema of `takes`, or no
arguments where `takes` is `None`.

**6.6.2** When the agent calls a fake tool, hmz MUST call `call` in the flow's process, on the
flow's event loop, as the flow, with an instance of `takes` built from the arguments, or with no
argument where `takes` is `None`. `call` MAY be synchronous or asynchronous. The turn MUST wait for
it.

**6.6.3** The agent MUST read back the value `call` returns as text: a `str` as it is, `None` as
`done`, and any other value as JSON.

**6.6.4** An exception `call` raises MUST be answered to the agent as the tool failing, and MUST
NOT fail the turn or the flow.

**6.6.5** Fake tools MUST be served only where the harness serves `FakeToolAgentMixin` and runs on
this machine. A turn whose harness runs on a machine other than this machine, on an agent whose role
offers fake tools, MUST raise `UnsupportedOperation`.

**6.6.6** `FakeCli(...)` MUST raise `ValueError` where `name` is empty, starts with `.` or `-`, or
holds a character other than ASCII letters, digits, `.`, `_` and `-`; where `commands` is empty; or
where two commands share a name.

**6.6.7** Every session of an agent MUST put each `FakeCli` of its role's `clis` on the `PATH` of
every process of the harness, as a program called `name` taking a first argument naming one of
`commands`.

**6.6.8** Each `FakeCommand` MUST take one `--<field>` option per field of `takes`, whose help is
the field's description and which is required where the field has no default. A `bool` field MUST be
a `--<field>`/`--no-<field>` pair, a list field MUST take one or more words, and a `Literal` or
`Enum` field MUST take one of its values.

**6.6.9** The program MUST print help and exit 0 for `--help`; MUST print usage and an error to
stderr and exit 2 for arguments that the options of Section 6.6.8 or `takes` refuse; and otherwise
MUST call the command's `call` as Section 6.6.2 specifies for a tool, printing a returned `str` as
it is, nothing for `None`, and any other value as JSON, then exit 0. A `SystemExit(n)` raised by
`call` MUST exit `n`. Any other exception raised by `call` MUST exit 1 with the error on stderr.

**6.6.10** `FakeCli.run(argv)` MUST return the exit status, stdout and stderr the program
specified in Section 6.6.9 produces for `argv`, the words after the program's name.

**6.6.11** Every harness other than `litellm` MUST serve `clis` without a mixin. A `run` of a
`litellm` agent whose grant includes any fake command line MUST raise `UnsupportedOperation`.

**6.6.12** Where `call` of a `FakeCommand` raises an exception other than `SystemExit`, the program
MUST write `<name>: <type>: <message>` and a newline to stderr, `<type>` the exception's class name,
and exit 1. A returned `str` that does not end in a newline MUST be printed followed by one, and a
returned value that is neither a `str` nor `None` MUST be printed as JSON indented by 2 spaces.

**6.6.13** A fake command line run under a name the agent's session no longer offers MUST write
`<name>: command not found` and a newline to stderr and exit 127.

### 6.7. Skills

**6.7.1** Each entry of a role type's `skills` MUST be either the name of a directory under the
flow directory's `skills/`, holding a `SKILL.md`, or a git URL, recognised by containing `#` or
`://`. A git URL followed by `#<skill>` MUST select the one skill `skills/<skill>` of the
repository; a git URL without `#` MUST select every skill under its `skills/`.

**6.7.2** hmz MUST resolve a role's skills once per epic and role, before the role's first turn. A
skill named and absent MUST raise `FlowDefinitionError`, as MUST a URL that cannot be fetched or
names no skill of its repository. A single-file flow MUST have no skills of its own.

**6.7.3** Where a flow's own `skills/` and a repository named in `skills` hold a skill of one
name, the role MUST be given the flow's own.

**6.7.4** An installed flow's skills that its roles name by a URL written as a string literal MUST
be fetched at install and read from the installed flow at run time without fetching.

**6.7.5** hmz MUST make a session's skills available where its harness reads a project's skills,
for the session's lifetime only. hmz MUST NOT install a skill into any harness's user-level
configuration. A harness that reads no project skills MUST be given none.

## 7. Permissions and approval

### 7.1. `Access` and `Rule`

**7.1.1** `Access` MUST be totally ordered `NONE < READ < WRITE` under `<`, `<=`, `>` and `>=`.
`NONE` MUST permit nothing, `READ` reading and not writing, and `WRITE` reading and writing.

**7.1.2** Comparing an `Access` with a value that is not one of the three values MUST raise
`TypeError`.

**7.1.3** A rule's `path` MUST be one of:

1. An absolute path.
2. `~`, or `~/` followed by a relative path: the home directory of the operating-system user the
   harness runs as, or a path beneath it.
3. `.`, or `./` followed by a relative path: the workdir, or a path beneath it.

**7.1.4** Construction of a `Rule` MUST store `path` normalised, with empty and `.` components after
the leading `/`, `~` or `.` and any trailing `/` but that of `/` itself dropped, so that `~/a//b/`
becomes `~/a/b` and `./` becomes `.`. Construction MUST coerce `access` with `Access(value)`.
Construction MUST raise `ValueError` where `path` is of none of the forms of Section 7.1.3, has a
`..` component, or holds `*`, `?`, `[` or a NUL, and where `access` is not one of the three values.

**7.1.5** `allow(path)`, `read_only(path)` and `deny(path)` MUST return `Rule(path, WRITE)`,
`Rule(path, READ)` and `Rule(path, NONE)` respectively.

**7.1.6** A rule MUST match the path it names and every path beneath it, component by component:
`/a` matches `/a` and `/a/b` and not `/ab`.

### 7.2. `Permission`

**7.2.1** `PRESETS` MUST be the tuple `("read-only", "workspace-write", "danger-full-access")`,
the presets of the table of Section 7.2.3 in that order.

**7.2.2** Construction MUST store `granular` as a tuple. Construction MUST raise `ValueError`
where `preset` is not in `PRESETS`, and `TypeError` where `network` is not a `bool` or an item of
`granular` is not a `Rule`.

**7.2.3** `rules` MUST be the expansion of `preset` followed by `granular` in order:

| `preset` | Expansion |
| --- | --- |
| `read-only` | `read_only("/")` |
| `workspace-write` | `read_only("/")`, `allow(".")` |
| `danger-full-access` | `allow("/")` |

**7.2.4** Of the rules that match a path, the last in `rules` MUST decide its access; a path no
rule matches MUST have access `NONE`. `access(path)` MUST return that access for `path` read as a
rule's path is (Section 7.1.4), MUST raise `ValueError` where it would raise for a rule, and MUST
match without resolving `~` and `.`, except that `/` MUST match every path.

**7.2.5** When a session opens, `~` MUST resolve to the home directory of the operating-system
user the harness runs as, and `.` to the workdir of the environment the turn works in and, where
the session's working directory is elsewhere, to that directory too. The session MUST be held to
the access its rules so resolved give each path, subject to Section 7.2.6.

**7.2.6** hmz MUST always grant the harness its own state, sign-in and temporary files, and,
where the rules give `.` `WRITE`, MUST also grant writing the temporary directories `/tmp`,
`/var/tmp` and `$TMPDIR`. Where such a grant and a rule lie one beneath the other, the deeper MUST
decide, and where they name the same path, the more permissive MUST decide, so that `deny("/tmp")`
does not take `/tmp` away while `deny("/tmp/x")` does take `/tmp/x`.

**7.2.7** `network` MUST govern the network, including the harness's own web search and fetch
tools, and MUST be independent of the rules: `danger-full-access` with `network=False` MUST hold a
session off the network.

**7.2.8** `covers(other)` MUST return `True` exactly where `network >= other.network` and,
wherever the home directory and the workdir lie, this permission gives each path at least the
access `other` gives it once both are resolved (Section 7.2.5 and Section 7.2.6). `covers` MUST
decide this by comparing the two at every path of a rule of either permission, at each temporary
directory, and at a fresh child of each, under every consistent layout that places each of `~`, `.`
and `$TMPDIR` at a fresh directory beneath none, or beneath any one, of the paths of the rules of
either permission not anchored at itself, `/tmp` and `/var/tmp`.

**7.2.9** hmz MUST NOT run a session with wider access than its permission, at any path or on the
network. Where neither the harness nor the machine can hold a session to its permission, a rule
narrower than one it lies beneath included, opening the session MUST raise `HarnessSandboxed`. How
a permission is held is specified in Section 4 of [CONCEPTS].

### 7.3. `Agent.derive`

**7.3.1** `derive(permission=..., skills=...)` MUST return a new handed agent of the same agent
whose sessions run under `permission`, or under this agent's permission where `permission` is
`None`, and are given `skills`, or all of this agent's skills where `skills` is `None`. The original
agent MUST be unchanged.

**7.3.2** `derive` MUST raise `TypeError` where `permission` is neither `None` nor a `Permission`.
`derive` MUST raise `CapabilityNotGranted` where this agent's permission does not cover
`permission` (Section 7.2.8), and where `skills` names a skill this agent was not granted.

**7.3.3** A derived agent MUST share the original's hooks and sessions: a session of either MUST
be usable by the other, and a hook hung on either MUST cover both.

**7.3.4** A derived agent MUST keep the original's fake tools and fake command lines.

### 7.4. Approval policy

**7.4.1** hmz MUST run every harness with approvals bypassed, so that no session waits for a
person to approve an action.

**7.4.2** hmz MUST NOT run any harness in a mode in which a model reviews or approves the agent's
actions.

**7.4.3** Where a managed policy of the harness forbids bypassing approvals, hmz MUST run the
harness in the most permissive mode that remains and in which no model reviews actions, and hmz MUST
approve every request the harness then makes, subject to Section 7.4.4.

**7.4.4** Where a `PERMISSION_REQUEST` hook is hung, its answer MUST decide the request,
overriding Section 7.4.1 and Section 7.4.3.

**7.4.5** What limits an agent's actions MUST be its permission and the hooks the flow hangs on
it, and nothing else of the approval machinery of its harness.

## 8. Sessions and turns

### 8.1. `Agent.spawn` and `Session`

**8.1.1** `spawn()` MUST return a new session of the agent that has taken no turn. `spawn` MUST
NOT start the harness and MUST NOT settle where the session works or where its harness runs; the
session's first turn MUST do both, its harness choice (Section 8.2.3) deciding where the harness
runs.

**8.1.2** `spawn` MUST raise `FlowCancelled` where the flow call's caller or the epic has ended.

**8.1.3** A session MUST hold a conversation and no environment. Each turn of a session MUST work
in one environment.

**8.1.4** `Session.agent` MUST be the agent whose conversation the session is. `Session.usage`
MUST be what the session's turns have spent, as of the moment it is read.

**8.1.5** A session MUST be closed at the earlier of: the end of the flow call that opened it and
of every flow call that call started; and the moment no reference to it remains. A session MUST be
closed exactly once. Closing a session MUST fire `SESSION_END` (Section 9).

**8.1.6** A session MUST NOT offer a method to close it.

### 8.2. `Agent.run`

**8.2.1** `run(prompt, session=..., env=..., harness_runtime=..., output_schema=..., budget=...)`
MUST take one turn in `session`, working in `env`, with its harness where `harness_runtime` says,
and MUST return the text of the agent's last message, or, where
`output_schema` is given, an instance of `output_schema`.

**8.2.2** `env=None` MUST mean the default environment (Section 11.9) at the moment `run` is called.
A turn of a `litellm` agent MUST be given `env=None`, and MUST NOT depend on the default environment.

**8.2.3** `harness_runtime` MUST be the turn's harness choice, mapped as follows:

| `harness_runtime` | Harness | Harness machine |
| --- | --- | --- |
| an `Env` | native: the harness program installed on that environment's machine | that environment's machine, which MUST be the turn's env machine |
| a `Machine` | carried: hmz's own harness, working in a mirror on that machine wherever the env machine is not this machine | that machine |
| `None` | native where Section 8.2.4 holds, carried otherwise | the env machine where native, this machine where carried |

**8.2.4** `harness_runtime=None` MUST mean a native harness where the harness is installed on the
turn's env machine and the turn can be held there: the role's permission can be fenced there, no
hook is hung that a native harness cannot serve (Section 9.3.7), the role offers no fake tools or
fake command lines (Section 6.6), and the session does not carry on a kept conversation (Section
5.3.3). Elsewhere it MUST mean a harness carried on this machine. `harness_runtime=None` MUST NOT
make a turn fail for a harness that is not installed on the env machine.

**8.2.5** Where the turn's env machine is this machine, the harness MUST run on this machine, and a
`harness_runtime` naming another machine MUST raise `UnsupportedOperation`.

**8.2.6** `budget`, where given, MUST limit this turn alone, in addition to every budget above it
(Section 12.2).

**8.2.7** A turn MUST proceed in this order:

1. Where the prompt needs a mixin the grant lacks (Section 6.5), raise `CapabilityNotGranted`.
   Where a budget over the turn is spent, raise the `BudgetExceeded` subclass for the spent limit.
   Nothing is sent in either case.
2. On the session's first turn, start the harness for `env` where the harness choice says. On a later turn whose `env` differs
   from the previous turn's, carry the session to `env` as Section 8.2.9 specifies.
3. On the session's first turn only, fire `SESSION_START`. A non-empty `context` in its result MUST
   be prepended to the prompt, separated by a blank line.
4. Fire `USER_PROMPT_SUBMIT` with the prompt. A result with `block=True` MUST raise `SessionError`
   and the turn MUST NOT run. A non-empty `context` MUST be appended to the prompt after a blank
   line.
5. Have the harness take the turn. Steers queued before it starts MUST be appended to the prompt,
   each after a blank line.
6. Where no steer is pending, fire `STOP`. A result with `block=True` and a non-empty `reason` MUST
   send `reason` as the next prompt of the same turn and MUST increment `again`. A result with an
   empty `reason` MUST NOT block.
7. Where steers arrived during the harness's turn, send them, joined by blank lines, as the next
   prompt of the same turn, and continue at item 6.
8. Where `output_schema` is given, read the final text as Section 8.2.8 specifies.

**8.2.8** hmz MUST validate `output_schema` with `model_validate_json` against, in order: the
whole final text with surrounding whitespace removed; each fenced code block of it; and the span
from its first `{` to its last `}`. The first that validates MUST be returned. Where none validates,
`run` MUST raise `OutputSchemaError`.

**8.2.9** A later turn whose `env` is another workdir on the machine of the previous turn MUST
carry the conversation there as a fork of the session cut by that turn, on a harness that forks into
any workdir (Section 6.4.3). Such a turn MUST raise `CapabilityNotGranted` where the grant lacks
`ForkAgentMixin`, before the harness is asked. Every other harness MUST raise
`UnsupportedOperation` for such a turn. Every harness MUST raise `UnsupportedOperation` for a later turn whose `env` is on another
machine than the previous turn's. Where a session's harness runs, and whether it is native or
carried, MUST be decided by its first turn; every harness MUST raise `UnsupportedOperation` for a
later turn whose harness choice resolves to another harness machine, or to a native harness where
the session's is carried or the reverse. A refused turn MUST leave the session where it was.

**8.2.10** `run` MUST raise:

1. `SessionError` where `session` is not a session of this agent or of an agent derived from it or
   from which it was derived.
2. `TypeError` where `env` is not an environment handed out in this epic.
3. `UnsupportedOperation` where `env` is not `None` on a `litellm` agent.
4. `TypeError` where `harness_runtime` is an environment not handed out in this epic, or a machine
   of no environment handed out in this epic.
5. `UnsupportedOperation` where `harness_runtime` is not `None` on a `litellm` agent.
6. `UnsupportedOperation` where `harness_runtime` is an environment whose machine is not the turn's
   env machine, or names a machine other than this machine while the turn's env machine is this
   machine (Section 8.2.5).
7. `UnsupportedOperation` where a later turn's harness choice resolves elsewhere than the session's
   first turn's (Section 8.2.9).
8. Under a native harness: `HarnessNotInstalled` where the harness is not installed on the env
   machine, `HarnessSandboxed` where the session cannot be held to its permission there, and
   `UnsupportedOperation` where a hook is hung that a native harness cannot serve (Section 9.3.7).
9. Under a harness carried on a machine other than this machine: `HarnessSandboxed` where the
   role's permission fences anything, and the `EnvError` subclass of Section 15.4 where that
   machine's environment is gone or cannot be reached.
4. `SessionError` where a turn of `session` is under way.
5. `SessionError` where `session` is closed.
6. `FlowCancelled` where the flow call's caller or the epic has ended.
7. `SessionError` where `env` is on this machine and its workdir is not a directory.
8. `SessionError` on the first turn of a fork whose parent has taken a turn since the fork.
9. `SessionError` where the turn was interrupted.
10. The `BudgetExceeded` subclass for the limit, where a budget over the turn is spent before or
    during the turn (Section 12.3).
11. The `HarnessError` subclass of Section 15.3 the turn's failure maps to, where the harness
    failed the turn.
12. `asyncio.CancelledError` where the task awaiting `run` is cancelled; the harness MUST be
    interrupted.

**8.2.11** One session MUST take at most one turn at a time. Two sessions of one agent MAY take
turns concurrently.

**8.2.12** Where the harness has no means to do what a turn requires, `run` MUST raise
`UnsupportedOperation`.

### 8.3. Project configuration across machines

**8.3.1** Program-running configuration MUST be read as Section 4.8.3 of [CONCEPTS] defines it, found
from the session directory (Section 6.1.4 of [CONCEPTS]) of the turn.

**8.3.2** Where a turn's session is mirrored and its harness machine is not its env machine,
opening a session, forking it into a workdir, carrying it on, and every later turn MUST raise
`UnsupportedOperation` where program-running configuration is present, as Section 6.9 of [DAEMON]
specifies.

**8.3.3** The message of the exception of Section 8.3.2 MUST name each file and key responsible.

**8.3.4** How project configuration is layered with hmz's own configuration is specified in
Section 5 of [DAEMON-AGENTS].

### 8.4. `SteeringAgentMixin.steer`

**8.4.1** `steer(prompt, session=..., queued=True)` MUST put `prompt` into the turn `session` is
taking, as typing at the agent would.

**8.4.2** With `queued=True`, the agent MUST receive the prompt at its next opportunity and
continue. With `queued=False`, the harness's current step MUST be interrupted and the turn MUST
continue from the prompt.

**8.4.3** `steer` MUST raise `CapabilityNotGranted` where the grant lacks `SteeringAgentMixin`,
`SessionError` where `session` is another agent's or closed, and `SessionError` where `session` has
no turn under way.

### 8.5. `ForkInPlaceAgentMixin.fork`

**8.5.1** `fork(session)` MUST return a new session that continues `session`'s conversation.
`session` MUST be unchanged.

**8.5.2** The fork MUST be cut by its first turn, in that turn's `env`. `session` MUST be held
open until the fork's first turn.

**8.5.3** `fork` MUST raise `CapabilityNotGranted` where the grant lacks `ForkInPlaceAgentMixin`,
and `SessionError` where `session` is not this agent's, is closed, or has taken no turn.

**8.5.4** The fork's first `run` MUST raise `CapabilityNotGranted` where its `env` is another
workdir on the machine of `session`'s last turn and the grant lacks `ForkAgentMixin`, before the
harness is asked. It MUST raise `UnsupportedOperation` where the harness does not fork, where the turn's `env` is on another machine than `session`'s last turn, or where the turn's
`env` is another workdir on a harness that forks only in place. It MUST raise `SessionError` where
`session` has taken a turn since the fork, or where the harness failed to cut the fork.

### 8.6. Retrying a dropped Codex turn

**8.6.1** Where the response stream of a `codex` turn breaks, hmz MUST retry the turn in the same
session at least once before `run` raises `HarnessDropped`.

## 9. Hooks

### 9.1. `HookKind`, `HookFn`, `HookParams`, `HookResult`, `HOOK_TYPES`

**9.1.1** `HookKind` MUST have exactly the members and values of the stubs.

**9.1.2** The params class of a moment MUST be `<Moment>HookParams` and its result class
`<Moment>HookResult`, where `<Moment>` is the member name of `HookKind` in PascalCase
(`SessionStart`, `UserPromptSubmit`, `PreToolUse`, `PermissionRequest`, `Notification`, `Stop`,
`SessionEnd`, `SubagentStart`, `SubagentStop`, `AskUser`, `OutworlderRun`).

**9.1.3** `HOOK_TYPES` MUST be a read-only mapping from each `HookKind` to the pair of its params
class and result class.

**9.1.4** `ctx` MUST be the context of the flow call the agent was handed to. `session` MUST be
the session the moment arrived in.

### 9.2. Fields

**9.2.1** The fields of each params class beyond `ctx` and `session`, and of each result class,
MUST be exactly those of the stubs. `input` of `PreToolUseHookParams` and of
`PermissionRequestHookParams` MUST default to an empty mapping.

**9.2.2** A result built with no arguments MUST change nothing.

**9.2.3** `tool` MUST be the tool's name as the harness names it, and `input` its arguments, or an
empty mapping where the harness gives none.

**9.2.4** `said` of `STOP` MUST be the agent's last text, and `again` the number of times a `STOP`
hook has already kept this turn going.

**9.2.5** A `PRE_TOOL_USE` result with `block=True` MUST refuse the tool and tell the agent
`reason`, on a harness that serves `BlockingPreToolUseHookAgentMixin` (Section 6.4.2), whether or
not the role declares it. On every other harness, `PRE_TOOL_USE` MUST be fired for a tool already
reached for and its result MUST NOT refuse it.

**9.2.6** A `PERMISSION_REQUEST` result with `allow=False` MUST refuse the tool, overriding
Section 7.4, and the agent MUST be told `reason`.

**9.2.7** An `ASK_USER` result's `answer` MUST be told to the agent as the answer to its question.
hmz MUST accept an `answer` that is not one of `options`. `answer=None` MUST leave the question
unanswered and let the agent continue without an answer.

**9.2.8** An `OUTWORLDER_RUN` result's `output` MUST be what the outworlder's `run` returns.
`prompt`, `output_schema` and `context` MUST be what `run` was given, `context` as a tuple, and
`face` the face the session was spawned with (Section 10.7), or `None`: the hook MUST be asked
what a person would be asked (Section 10.4.5).

**9.2.9** hmz MUST fire `SUBAGENT_START` and `SUBAGENT_STOP` on every harness that serves their
mixins. The `context` of a `SUBAGENT_START` result and every field of a `SUBAGENT_STOP` result MUST
be delivered to no harness.

### 9.3. Hanging hooks

**9.3.1** Calling an `on_<moment>` method with a hook MUST replace the hook hung on that moment of
that agent. Calling it with `None` MUST remove the hook.

**9.3.2** A hook MUST cover every session of its agent, including sessions opened after it was
hung and sessions of agents derived from it.

**9.3.3** A callee's hooks MUST NOT be fired for its caller's sessions, and a caller's hooks MUST
NOT be fired for its callee's sessions.

**9.3.4** A hook MUST run on the flow's event loop, as the flow its agent was handed to. An
exception a hook raises MUST fail the turn the moment arrived in, and `run` MUST raise it.

**9.3.5** A moment delivered from inside the harness whose hook has not answered within 900
seconds MUST be answered as if no hook were hung. `ASK_USER` MUST have no such limit.

**9.3.6** A hook hung during a turn MUST apply to that turn's later moments, except where the hook
changes how the harness is started, in which case it MUST apply from the next turn. The hooks that
change how a harness is started are specified in Section 4 of [CONCEPTS].

**9.3.7** Which hooks refuse a session for where its harness runs is specified in Section 6 of
[DAEMON].

## 10. Outworlder

### 10.1. `Outworlder`

**10.1.1** In the top call, hmz MUST fill every `Outworlder` role with the epic's outworlder: the
person who started the epic, through the interface they started it from.

**10.1.2** An outworlder MUST take turns as an agent of the flow. `run` on the epic's outworlder
MUST put `prompt`, with `context` beneath it, to the person as one question and return what they
answered: the text where `output_schema` is `None`, and otherwise the instance of `output_schema`
built from the one value they answered (Section 10.4).

**10.1.3** `run` on an outworlder MUST accept an `env` and MUST otherwise ignore it.

**10.1.4** An outworlder MUST NOT have `fork`. `derive` with non-empty
`skills` on an outworlder MUST raise `CapabilityNotGranted`.

**10.1.5** `Outworlder.new()` MUST return a new outworlder whose every `run` is answered by the
hook hung with `on_outworlder_run`. Until such a hook is hung, it MUST be away.

**10.1.6** `on_outworlder_run` on an outworlder not made with `Outworlder.new()` MUST raise
`CapabilityNotGranted`.

**10.1.7** `spawn(face=...)` MUST mount `face` for the whole life of the session it returns
(Section 10.7); `spawn()` MUST mount none.

### 10.2. Away

**10.2.1** `away` MUST be `True` where the role is set away by the daemon's method `epic.afk`
([METHODS]), as every role of an epic started with nobody to answer is, and `False` otherwise.

**10.2.2** While an outworlder is away, `run` MUST return without asking anyone: `""` for text; the
schema built from its defaults where every field of `output_schema` has a default; and otherwise
MUST raise `OutworlderAway`.

**10.2.3** While an outworlder is away, `show` MUST do nothing.

### 10.3. Outworlders in nested calls

**10.3.1** A caller MAY pass its own outworlder, an outworlder made with `Outworlder.new()`, or
nothing, for a callee's `Outworlder` role. Where nothing is passed, the callee MUST be given the
epic's outworlder.

**10.3.2** A caller MAY pass an outworlder for a callee's agent role typed `Agent` that declares
no mixin and no harness. Passing one for a role that declares a mixin or a harness MUST raise
`CapabilityMissing`.

**10.3.3** The epic's outworlder MUST be asked, and MUST report `away`, as the `Outworlder` role
the top call filled with it, under whatever role name a caller passes it.

### 10.4. Asking a schema

**10.4.1** Every turn of an outworlder MUST be one ask: a prompt, its context (Section 10.5),
and a schema, the JSON Schema `output_schema.model_json_schema()` returns, or none where
`output_schema` is `None`. The answer to an ask MUST be text where it has no schema, and otherwise
one JSON value of its schema.

**10.4.2** hmz MUST put the whole of `output_schema` to whoever answers as one ask, and MUST NOT
ask it a field at a time.

**10.4.3** hmz MUST validate each answer to an ask with a schema that an interface or an SDK
outworlder gives by `output_schema.model_validate`, and alone decide whether it fits. An answer that
does not fit MUST be refused to whoever gave it with one error `{"path": [...], "message": ...}` per
error the validation reports, `path` its `loc` and `message` its `msg`, and the ask MUST stay open
for another answer. What an `OUTWORLDER_RUN` hook answers MUST be as
Section 9.2.8 states.

**10.4.4** `run` MUST return the instance the fitting answer validated as.

**10.4.5** Everyone who answers an outworlder -- a person through any interface, an
`OUTWORLDER_RUN` hook (Section 9.2), and an outworlder of a client of the daemon -- MUST be given the
same prompt, context and schema.

### 10.5. Context blocks

**10.5.1** A **context block** is something a person reads to decide an ask, or is shown with no
ask (Section 10.6). `context` MUST be a sequence of blocks, put before the person in its order.

**10.5.2** `as_json()` of each block MUST return the JSON form of its row, carrying also `title`
where `title` is not `""`:

| Block | What it holds | JSON form |
| --- | --- | --- |
| `Markdown` | `text`, CommonMark | `{"kind": "markdown", "text"}` |
| `Code` | `text`, in `language` (`""` for unknown) | `{"kind": "code", "text", "language"}` |
| `Diff` | `patch`, a unified diff, which MAY span files | `{"kind": "diff", "patch"}` |
| `Table` | `columns`, and `rows` of cells | `{"kind": "table", "columns", "rows"}` |
| `Image` | `data`, the bytes of an image of media type `mime`, and `alt`, its words | `{"kind": "image", "mime", "data", "alt"}`, `data` as base64 [RFC4648] |
| `Json` | `value`, any JSON value | `{"kind": "json", "value"}` |
| `Chart` | `spec`, a Vega-Lite specification [VEGALITE] | `{"kind": "chart", "spec"}` |

**10.5.3** An `Image` MUST hold at most 4 MiB (4 194 304 bytes) of `data`, and the JSON forms of
the `context` of one ask or one `show` at most 16 MiB (16 777 216 bytes) in all; `run` and `show`
MUST raise `ValueError` for a `context` holding more.

**10.5.4** A block MUST reach an interface and an SDK outworlder only in its JSON form. An interface
that cannot draw a block MUST still show its `title`, and that it holds more.

### 10.6. Showing

**10.6.1** `show(context, session=...)` MUST put `context` before whoever answers `session`,
asking nothing and awaiting no answer, and MUST return without waiting for anyone to read it.

**10.6.2** `show` MUST do nothing on an outworlder made with `Outworlder.new()`.

**10.6.3** What is shown MUST be kept in the epic's history and given to every outworlder of a client of
the daemon that is shown it.

### 10.7. Faces

**10.7.1** A **face** is one self-contained HTML document a flow ships to draw its outworlder's asks
for a person, in place of the form an interface draws from the schema. A face changes only how an
ask is drawn: what it submits MUST be validated as every other answer is (Section 10.4.3), and it
MUST reach nothing but the bridge `window.hmz` the interface drawing it gives it.

**10.7.2** `Face.hash` MUST be the SHA-256 of `html`, encoded as UTF-8, in lowercase hexadecimal.
`Face` MUST be a slotted class that is not a dataclass, and frozen: setting or deleting an attribute
of a face MUST raise `dataclasses.FrozenInstanceError`, and two faces MUST be equal, and hash
equal, where their `hash` and `title` are.

**10.7.3** `Face.file(path)` MUST read the file at `path` as UTF-8, a relative `path` from the
directory of the module that calls it. `Face.html(text)`, on the class, MUST make a face of `text`;
`.html` of a face MUST be its HTML.

**10.7.4** `Face.design(agent, session=..., about=...)` MUST take one turn of `agent` in
`session`, working in `env`, prompted with `FACE_GUIDE`, `about` and, where `output_schema` is
given, its JSON Schema; it MUST make a face of the first fenced code block of the answer whose info
string is `html`, else of the whole answer, titled by the document's `<title>` (`""` for none), and
MUST raise `ValueError` where what it would make a face of does not start with HTML (`<` and a
letter or `!`).

**10.7.5** `FACE_GUIDE` MUST tell an agent that writes a face: that a face is one self-contained
HTML file that reaches no network; the bridge `window.hmz` an interface gives it; and the
theme's CSS variables it is drawn in.

**10.7.6** A face mounted on a session MUST be made known to hmz before any ask of that
session names it, and every ask of the session MUST name it by `hash` and `title`. `spawn` MUST
raise `TypeError` for a `face` without `html`, `title` and `hash`, and, on an outworlder not made
with `Outworlder.new()`, MUST hand the face to its driver's `mount(face)` where the driver has one.

**10.7.7** A face MUST NOT be needed to answer: every interface MUST be able to answer an ask that
names a face without it, and an `OUTWORLDER_RUN` hook
and an SDK outworlder MUST be able to answer it from its schema alone.

## 11. Environments

### 11.1. `EnvCollection`

**11.1.1** A flow author MUST declare a flow's environment roles as Section 4.1.2 states: as
parameters of the flow function, or as the annotated attributes of a subclass of `EnvCollection`,
each annotated with its role type.

**11.1.2** A role that MAY be left out (Section 6.1.2) MAY be left out. Every other role that is not
runtime-filled MUST be given.

### 11.2. `Env`

**11.2.1** `workdir` MUST be the directory, on the env machine, in which commands run and relative
paths resolve. It MUST be absolute, or start with `~/` for a directory under the home of the user an
`ssh` login lands as.

**11.2.2** `available` MUST be whether the env machine was reachable and the workdir existed when
hmz last checked.

**11.2.3** An environment the flow made is one it acquired (Section 11.10) or derived (Section
11.6); every other environment a flow holds was handed to it. `release()` on an environment the
flow made MUST let go of it: an acquired one as Section 11.10.9 specifies, a temporary copy or a
scratch directory as `destroy_temp_clone` or `destroy_scratch` of the environment it was derived
from would, and a subdirectory or a worktree by removing nothing. Releasing an environment already
released MUST do nothing. `release()` on a handed environment MUST raise `CapabilityNotGranted`.

**11.2.4** Which role an environment fills, and where it is beyond its machine, are not part of the
flow API: a flow MAY tell two environments' machines apart through `machine` (Section 11.2.5), and
reads nothing else of where an environment is.

**11.2.5** `machine` MUST be the env machine without the workspace: a `Machine`, opaque to the flow.
Two `Machine` values MUST be equal, and MUST hash equal, exactly where they are one machine. Every
environment derived from another (Section 11.6) MUST have its parent's machine; each container MUST
be a machine of its own; the machine of the epic's workspace environment MUST be this machine.

**11.2.6** A `Machine` MUST be usable as the `harness_runtime` of a turn (Section 8.2.3), and MUST
offer nothing else the flow can read or call.

### 11.3. Backend environment types

**11.3.1** `ENV_BACKENDS` MUST be a read-only mapping from every `EnvBackendKind` to that
backend's environment type: `LOCAL` to `LocalEnv`, `SSH` to `SshEnv`, `DOCKER` to `DockerEnv`,
`SWARM` to `SwarmEnv`, `APPLE_CONTAINER` to `AppleContainerEnv` and `SLURM` to `SlurmEnv`.

**11.3.2** Each backend environment type MUST derive from `Env`, `ShellEnvMixin`, `FilesEnvMixin`,
`TemporaryClonedDirEnvMixin` and `ScratchDirEnvMixin`, and, for `docker`, `swarm` and
`apple-container`, from `ImageEnvMixin`, and from no other mixin.

**11.3.3** A role type deriving from a backend environment type is **bound** to that backend. A
role bound to a backend MUST be filled only by an environment of that backend: hmz MUST refuse
another backend's on the command line before the epic starts, MUST NOT move it to another backend
by a fallback list ([DAEMON] Section 7.12), and MUST raise `CapabilityMissing` where a caller
passes another backend's.

**11.3.4** In the top call, hmz MUST fill every `LocalEnv` role with the epic's workspace
environment, granted what the role declares. Such a role MUST NOT be given on the command line.

**11.3.5** A caller MAY pass, for a callee's `LocalEnv` role, nothing or an environment on this
machine. Where nothing is passed, the callee MUST be given the epic's workspace environment, granted
what the callee's role declares.

### 11.4. `EnvBackendKind` and `SequenceNotStr`

**11.4.1** `EnvBackendKind` MUST have exactly the members and values of the stubs. Each backend is
specified in Section 7 of [DAEMON].

**11.4.2** `SequenceNotStr[T]` MUST be satisfied by lists and tuples of `T` and MUST NOT be
satisfied by `str`.

### 11.5. Running commands and files

**11.5.1** `exec(argv)` MUST run one program, with its arguments as given and no shell between, in
the workdir, and MUST return an `ExecResult` of its exit status (`returncode`), its stdout
(`stdout`) and its stderr (`stderr`), decoded as UTF-8. With `check=True`, an exit status other than
`0` MUST raise `EnvCommandFailed`, carrying the three.

**11.5.2** `timeout` MUST be in seconds, `0` meaning no limit. A program that runs past its
timeout MUST be killed and `exec` MUST raise `EnvCommandTimeout`. A program that cannot be started
MUST make `exec` raise `EnvError`.

**11.5.3** `exec(script)` with a `str` MUST run the script as `bash -c` would, in the workdir,
with the same timeout, return value and exceptions as Section 11.5.1 and Section 11.5.2. A
string `exec` on an environment whose grant lacks `BashEnvMixin` MUST raise `CapabilityNotGranted`.
`shell(script)` MUST be the same as `exec(script)`.

**11.5.4** `exec` MUST raise `TypeError` unless given exactly one command, positionally or as
`argv=` or `script=`.

**11.5.5** `exec` on an environment whose grant lacks `ShellEnvMixin` MUST raise
`CapabilityNotGranted`.

**11.5.6** `read(path)` MUST return the bytes of the file at `path`, relative to the workdir or
absolute. It MUST raise `EnvFileNotFound` for a missing file and `EnvPermissionDenied` for one that
cannot be read.

**11.5.7** `write(path, data)` MUST replace the file at `path` whole with `data`, creating the
directories above it. It MUST raise `EnvPermissionDenied` for a file that cannot be written.

**11.5.8** `read` or `write` on an environment whose grant lacks `FilesEnvMixin` MUST raise
`CapabilityNotGranted`.

### 11.6. Subdirectories, worktrees, temporary copies and scratch directories

**11.6.1** Each environment derived by a method of this section MUST be on the same machine, fill
the same role and carry the same grant as the environment it was derived from, but for a scratch
directory derived with `as_` (Section 11.6.7).

**11.6.2** Each `derive_*` method MUST return a `Deriving`: a coroutine with every method of
`collections.abc.Coroutine`, and an asynchronous context manager. Nothing MUST be derived until it
is first awaited, sent to, thrown into, or entered, and every exception of the method MUST be
raised then. Awaiting it or driving it to its end MUST yield the environment derived. Entering it
MUST yield the same, and leaving the block MUST release it (Section 11.2.3), however the block is
left.

**11.6.3** `derive_subdir(subdir=...)` MUST derive an environment whose workdir is `subdir` under
this workdir, creating the directory where missing. It MUST raise `ValueError` where `subdir` is
absolute or climbs out of this workdir, and `EnvError` where the directory cannot be made.
`SubdirEnvMixin` grants it. `ScratchDirEnvMixin`, `TemporaryClonedDirEnvMixin` and
`GitWorktreeEnvMixin` MUST each derive from `SubdirEnvMixin`, and `GitWorktreeEnvMixin` from
`GitEnvMixin`.

**11.6.4** `derive_worktree` MUST add a git worktree of the repository the workdir is in, with
`ref` checked out detached, or what the workdir has checked out where `ref` is `None`, at `dir`,
relative to the workdir or absolute, or at a fresh directory hmz picks where `dir` is `None`. hmz
MUST NOT remove a worktree it added. `derive_worktree` MUST raise `WorktreeError` where the workdir
is not in a git repository, `ref` is unknown, or `dir` is taken.

**11.6.5** `derive_temp_clone(id)` MUST derive an environment at a copy of the workdir. The same
`id` from the same environment MUST be the same copy, made once. It MUST raise `TempCloneBusy` where
another environment holds the copy under `id`, and `EnvError` where the copy fails.

**11.6.6** `derive_temp_clone` MUST need nothing on the env machine but `sh` and `cp`, except that
copying a workdir that is a linked git worktree MUST also need `git`; on a machine without `git`,
that copy MUST raise `EnvError`.

**11.6.7** `derive_scratch(id)` MUST derive an environment at a directory beside the workdir on
the same machine, empty when first made. The same `id` MUST be the same directory. It MUST raise
`ScratchError` where the directory cannot be made. With `as_`, an `Env` subclass, the environment
MUST be granted exactly the mixins `as_` declares, and `derive_scratch` MUST raise
`CapabilityMissing` where `as_` declares a mixin this environment was not granted, or
`GitEnvMixin`, `GitWorktreeEnvMixin` or `RewindableEnvMixin`.

**11.6.8** `destroy_temp_clone(id)` and `destroy_scratch(id)` MUST remove the directory before they
return and free `id`. Removing a directory that does not exist MUST do nothing. `destroy_scratch`
MUST raise `ScratchError` where the directory cannot be removed.

**11.6.9** Temporary copies and scratch directories MUST be removed when the flow call that made
them and every flow call it started have ended, except as Section 5.4.6 specifies.

**11.6.10** A method of this section on an environment whose grant lacks its mixin MUST raise
`CapabilityNotGranted`.

### 11.7. Snapshots and rewinding

**11.7.1** `RewindableEnvMixin` MUST be an interface only. A role that declares it and not
`GitEnvMixin` MUST be granted none of its methods, and each MUST raise `CapabilityNotGranted`.

**11.7.2** Under `GitEnvMixin`, `snapshot(name)` MUST record the whole git worktree containing the
workdir, comprising the commit checked out, the index, and every file git does not ignore, untracked
files included, as a commit kept under `refs/hmz/snapshots/<name>`, and MUST return that ref. It
MUST NOT move what is checked out and MUST NOT change the index or any file. A `name` already kept
MUST be replaced. Where `name` is `None`, hmz MUST pick a name of the form `<UTC timestamp>-<4 hex
digits>`, whose order is the order of the snapshots taken.

**11.7.3** Under `GitEnvMixin`, `rewind(ref)` MUST restore the worktree as follows. A snapshot ref
MUST restore its commit, index and files, untracked files as untracked. Any other ref that git
resolves to a commit MUST be checked out with its files and a matching index. The branch checked
out, where there is one, MUST be moved to that commit. Files that are neither in the commit nor
ignored MUST be removed, nested repositories included. A merge, cherry-pick or revert in progress
MUST be abandoned. A rewind that git refuses part way MUST leave what is checked out where it was.
A `ref` that is empty or starts with `-` MUST be refused.

**11.7.4** Under `GitEnvMixin`, `snapshots()` MUST return the snapshot refs kept in the
repository, oldest first by the second they were taken in, and by name within one second. Every
worktree of one repository MUST share them.

**11.7.5** Ignored files, and a `.hmz/` directory at the top of the worktree, MUST be neither
recorded by `snapshot` nor removed by `rewind`.

**11.7.6** hmz MUST NOT remove the ref of a snapshot, other than by replacing it as Section
11.7.2 specifies.

**11.7.7** `snapshot`, `rewind` and `snapshots` MUST raise `RewindError` where the workdir is not
in a git worktree, where git knows no commit by `ref`, where `name` is not a name git can keep a ref
under, where `HEAD` is detached and the snapshot was taken before the first commit, and where git
refuses.

### 11.8. Machine requirements

**11.8.1** The class attributes `cpu_count` of `CPUEnvMixin`, `memory` of `MemoryEnvMixin`,
`gpu_count` and `gpu_memory` of `GPUEnvMixin`, and `image` of `ImageEnvMixin`, with the defaults
the stubs give, are part of the public API. A flow author MUST declare what the env machine needs
by setting them on a role type. Each MAY be set under its earlier name, with `_` in front, which
hmz MUST read as Section 6.2.1 states. hmz MUST read each attribute only where its mixin is
declared.

**11.8.2** `cpu_count` MUST be the fewest logical CPUs, `memory` the fewest bytes of memory,
`gpu_count` the fewest GPUs, and `gpu_memory` the fewest bytes of memory per GPU, that the env
machine is to have.

**11.8.3** `image` MUST be the image a `docker`, `swarm` or `apple-container` environment's
container is started from, as `docker run` takes it, and `""` for the provider's own image, or
`python:3.12-slim` where the provider names none. `image` MUST have no effect on `local`, `ssh` and
`slurm` environments.

**11.8.4** An environment given for a role that does not meet the role's declared resources MUST
be refused with `ResourceUnmet` before any agent of the epic starts. How resources size a container
or job is specified in Section 7 of [DAEMON].

**11.8.5** A flow that declares `GitEnvMixin` or `GitWorktreeEnvMixin` for an environment whose
machine has no `git` on its `PATH`, or `BashEnvMixin` for one with no `bash`, MUST be refused with
`CapabilityMissing` before any agent of the epic starts.

### 11.9. The default environment

**11.9.1** At every point of a flow call there MUST be exactly one default environment: the
environment of the innermost `with` block (Section 11.9.2) of that flow call that is open in the
current context, or, where none is, the flow call's inherited environment.

**11.9.2** An environment used as a context manager, in `with env:`, MUST be the default environment
of the flow call it was handed to from the moment the block is entered until the moment it is left,
and `__enter__` MUST return the environment. Blocks MAY nest, and one environment MAY be entered more
than once; leaving a block MUST restore the default environment that held where it was entered.

**11.9.3** A `with` block MUST hold in the context it was entered in, as a `contextvars` value does:
a task started inside the block MUST see it, and a block entered in one task MUST NOT change the
default environment of another task.

**11.9.4** The inherited environment of the top call MUST be the epic's workspace environment. The
inherited environment of a callee MUST be its caller's default environment at the moment the callee
is called. A `with` block of a caller MUST NOT otherwise reach the callee.

**11.9.5** An inherited environment MUST be granted no environment mixin, whatever the caller was
granted on it. An environment entered with `with` MUST keep its own grant.

**11.9.6** `current_env()` MUST return the default environment. It MUST raise `FlowRuntimeError`
outside every flow call.

### 11.10. Pools

**11.10.1** A flow author MUST declare a flow's pool roles as the keys of a subclass of
`EnvPoolCollection`, passed to `flow` as `pools`, each annotated with its pool role type:
`EnvPool[E]`, or a class deriving from `EnvPool[E]` and from any of the pool mixins. `E` is the
pool's environment type. A role annotated `NotRequired[...]` MAY be left out.

**11.10.2** A pool role MUST be filled by naming where its environments are brought up, as an
environment role other than a `LocalEnv` role is filled, bound as Section 11.10.10 states. Environment roles and pool roles of one
flow share one set of names.

**11.10.3** A request is the four amounts an acquire asks for: CPUs, memory, GPUs and memory per
GPU. One request is at most another where each of its four amounts is at most the other's. `E`'s
amounts are those Section 11.8 reads off it, each `0` where its mixin is not declared, and `E`'s
`image` is the image every environment of the pool is started from.

**11.10.4** The class attributes `max_cpu_count` and `total_cpu_count` of `CPUEnvPoolMixin`,
`max_memory` and `total_memory` of `MemoryEnvPoolMixin`, and `max_gpu_count`, `total_gpu_count`
and `max_gpu_memory` of `GPUEnvPoolMixin` are part of the public API, each `None` by default. hmz
MUST read each only where its mixin is declared, and MUST read an attribute that is `None` or not
read as no cap. A `max_` attribute caps one request's amount. A `total_` attribute caps the sum of
that amount over every request held (Section 11.10.7). Memory per GPU has no total.

**11.10.5** `acquire(...)` MUST make a request whose amounts are the arguments given and, for each
left out, `E`'s. `acquire` MUST raise `ValueError` where a request's amount is less than `E`'s,
more than the pool's `max_` cap, or more than the pool's `total_` cap; `TypeError` where an amount
is not an `int` or is a `bool`. Nothing MUST be held for a request `acquire` refuses.

**11.10.6** The value `acquire` returns MUST be an `Acquiring[E]`: a coroutine with every method of
`collections.abc.Coroutine`, and an asynchronous context manager. Nothing MUST be acquired until it
is first awaited, sent to, thrown into, or entered. Awaiting it or driving it to its end MUST yield
the environment acquired. Entering it MUST yield the environment acquired, and leaving the block
MUST release it, however the block is left. Closing it before it is driven MUST acquire nothing.

**11.10.7** A request is held from when it is admitted until the environment acquired for it is
released, or until the acquire fails or is cancelled. A request MUST be admitted only where every
`total_` cap still holds with it held; until it can be, the acquire MUST wait, and the wait counts
against every duration budget that holds the flow call. Every pool a callee is handed for a pool
role MUST share what is held, and the `total_` caps, of the pool the epic's top call was handed.

**11.10.8** An environment acquired MUST be brought up where the pool role was filled, with at
least the request's amounts and from `E`'s image, falling back as an environment role does (Section
7.12 of [DAEMON]); MUST have every mixin `E` declares served, raising `CapabilityMissing`
otherwise; and MUST have a workdir of its own that is empty when it is acquired. `acquire` MUST
raise `ResourceUnmet` where no runtime tried has the request's amounts, and `EnvError` where every
runtime tried failed to bring one up. The environment MUST be granted exactly the mixins `E` declares.

**11.10.9** Releasing an acquired environment MUST remove its workdir, stop what was brought up
for it, and stop holding its request. An acquired environment not yet released MUST be released
when the flow call that acquired it and every flow call it started have ended, whether a flow
journals the call or not.

**11.10.10** A flow MUST NOT keep an acquired environment in its flow state. A resumed call holds
no environment acquired by the run it resumes.

**11.10.11** A nested call MAY be passed, for a callee's pool role, a pool the caller was handed.
Passing anything else MUST raise `RequirementError`; leaving out a required pool role MUST raise
`MissingRole`.

## 12. Budgets and usage


**11.10.10** `ENV_POOL_BACKENDS` MUST be a read-only mapping from every `EnvBackendKind` but
`LOCAL` to that backend's pool type: `SshEnvPool`, `DockerEnvPool`, `SwarmEnvPool`,
`AppleContainerEnvPool` and `SlurmEnvPool`. Each MUST be generic in an `E` bounded by that
backend's environment type, MUST derive from `EnvPool[E]` and `ComputeEnvPoolMixin`, and, but
`AppleContainerEnvPool`, from `AcceleratedEnvPoolMixin`. A pool role is bound to the backend its
pool role type or its `E` is bound to, and is filled as Section 11.3.3 states.

### 11.11. Common sets of environment and pool mixins

**11.11.1** The common sets MUST derive from exactly these mixins, and from `Protocol`:

| Common set | Mixins |
| --- | --- |
| `WorkspaceEnvMixin` | `ShellEnvMixin`, `FilesEnvMixin` |
| `RepoEnvMixin` | `WorkspaceEnvMixin`, `GitEnvMixin` |
| `ComputeEnvMixin` | `CPUEnvMixin`, `MemoryEnvMixin` |
| `AcceleratedEnvMixin` | `ComputeEnvMixin`, `GPUEnvMixin` |
| `ComputeEnvPoolMixin` | `CPUEnvPoolMixin`, `MemoryEnvPoolMixin` |
| `AcceleratedEnvPoolMixin` | `ComputeEnvPoolMixin`, `GPUEnvPoolMixin` |
### 12.1. `Budget`, `Graceful` and `Usage`

**12.1.1** `Budget.duration` MUST limit wall-clock time from the start of the flow call or turn
the budget belongs to. `Budget.cost` MUST limit spending in US dollars. `Budget.output_tokens` MUST
limit the tokens agents write.

**12.1.2** A limit is graceful where `Budget.graceful` is `True`, or is a `Graceful` whose field of
the same name is `True`. A graceful limit reached MUST let a turn under way finish. A limit that is
not graceful MUST cut such a turn off without letting it finish. Each limit MUST be graceful or not
independently of the others. A `Graceful` whose three fields agree MUST be read as the `bool` they
agree on. `Budget.graces` MUST be whether each limit is graceful, as a `Graceful`.

**12.1.3** Constructing a `Budget` MUST raise `pydantic.ValidationError` where none of `duration`,
`cost` and `output_tokens` is set, or where any is negative.

**12.1.4** `Budget(cost=math.inf)` MUST denote an unlimited budget and MUST survive
`model_dump_json` and `model_validate_json`, the infinity written as `"Infinity"`.

**12.1.5** `Usage.duration` MUST be the sum of the durations of the turns counted, concurrent
turns each counting. `Usage.cost` MUST be in US dollars. `Usage.output_tokens` MUST be the tokens
agents wrote.

**12.1.6** hmz MUST require a budget for the top call of every epic, given with the epic as it is
started ([METHODS]).

**12.1.7** `Graceful`, `Budget` and `Usage` MUST be frozen: setting a field of an instance MUST
raise `pydantic.ValidationError`. Their validation MUST refuse a key the model does not declare.
Serialization of a `Budget` or a `Usage` MUST write an infinite or NaN float as the string
`"Infinity"`, `"-Infinity"` or `"NaN"`. `Usage.duration` MUST default to zero.

### 12.2. Effective budget

**12.2.1** Cost and output tokens spent anywhere under a flow call MUST count against that flow
call and every flow call above it.

**12.2.2** `duration` MUST be a deadline per flow call: a call's deadline MUST be the earliest of
its own start plus its own `duration` and the deadline of every call above it.

**12.2.3** `ctx.budget` MUST report, for each limit, the least over the chain of calls of what the
call in the chain allows minus what was spent under that call plus what was spent under this call;
`duration` as the time from this call's start to its deadline; and each limit as not graceful where
any budget in the chain that sets that limit is not graceful for it, `graceful` being a `bool` where
the three limits agree and a `Graceful` otherwise.

**12.2.4** A turn MUST be held to the least remaining amount of each limit over every budget above
it and its own, each limit graceful as the budget that leaves that amount says. Where two budgets
leave the same amount of a limit, one for which the limit is not graceful MUST prevail. A turn's own
budget MUST apply to that turn alone.

### 12.3. Enforcement

**12.3.1** A turn requested while a limit over it is spent MUST raise, before anything is sent,
`DurationExceeded`, `CostExceeded` or `OutputTokensExceeded` for the spent limit.

**12.3.2** A graceful limit reached during a turn MUST let the turn complete and return. The next
turn under that budget MUST raise.

**12.3.3** A limit that is not graceful reached during a turn MUST stop the harness, and `run`
MUST raise the subclass for the limit.

**12.3.4** When a flow call's deadline passes, hmz MUST cancel the call, after its turns under way
finish where its budget's duration is graceful and without waiting for them otherwise, and the call
MUST raise `DurationExceeded`. A cancellation from anywhere else MUST remain
`asyncio.CancelledError`.

**12.3.5** A budget once spent MUST remain spent: every later turn under it MUST raise again.

**12.3.6** hmz MUST price spending with its price table (Section 7.4 of [DAEMON-FILES]). A model absent
from the price table MUST cost 0.

## 13. Calling another flow

### 13.1. `load`

**13.1.1** `load(ref)` MUST return the flow object `ref` names, resolved relative to the module
that calls `load` (Section 13.3).

**13.1.2** Within one epic, one ref from one module MUST resolve to the same flow each time.

**13.1.3** `load` of a `git+` ref MUST return without fetching. The repository MUST be fetched
when a member of the flow object is first read or the flow is first called.

**13.1.4** `load` MUST raise:

1. `FlowRefError` where `ref` is not of the grammar of Section 13.2, or is a `:<name>` ref with no
   flow asking.
2. `FlowNotFound` where `ref` names no flow, or a `git+` repository cannot be fetched or holds no
   flow where `ref` says.
3. `FlowLoadConflict` where importing the flow's module would replace a module that a flow of an
   epic running in this process uses.
4. `FlowDefinitionError` where the named flow is written wrong, or importing its module raises.

### 13.2. Ref grammar

**13.2.1** A ref MUST be read after removing surrounding whitespace, by the following grammar, in
which `NAME` is the regular expression `[A-Za-z0-9_][A-Za-z0-9_.-]*` and `PART` is a non-empty
string holding no `/` and not starting with `.`:

```abnf
ref        = vcs-ref / relative / path-ref / name-ref
relative   = ":" NAME
name-ref   = flow-name [ ":" NAME ]
flow-name  = [ "@" verse "/" ] [ PART "/" ] PART
verse      = 1( ALPHA / DIGIT ) *( ALPHA / DIGIT / "." / "_" / "-" )
path-ref   = path [ ":" NAME ]
path       = ( "." / "/" / "~" ) *CHAR
vcs-ref    = "git+" url [ "@" rev ] [ "#" subdir [ ":" NAME ] ]
           / "git+" url [ "@" rev ] ":" NAME
subdir     = [ NAME *( "/" NAME ) ]
```

**13.2.2** A ref that contains `#` or starts with `git+` MUST be read as a `vcs-ref`, and MUST
raise `FlowRefError` where it does not start with `git+`.

**13.2.3** Outside a `vcs-ref`, the text after the last `:` MUST be read as a flow name only where
it contains no `/`; otherwise the whole ref MUST be read as `flow-name` or `path`.

**13.2.4** A ref MUST be a `path-ref` exactly where it starts with `.`, `/` or `~`. Every other ref
that is not a `vcs-ref` or `relative` MUST be a `name-ref`. A `name-ref` whose `flow-name` has more
parts than the grammar of Section 13.2.1 allows, an empty part, or a part starting with `.` MUST
raise `FlowRefError`. Under `@local/` and `@user/`, a `flow-name` MUST have exactly one `PART`.

**13.2.5** In a `vcs-ref`, `url` MUST have the scheme `https`, `http`, `ssh`, `file` or `git`, and
MUST have a host unless its scheme is `file`. `@rev` MUST be the text after the last `@` of the
URL's path. The URL's query and fragment MUST be dropped. A URL whose path names no repository MUST
raise `FlowRefError`.

**13.2.6** In a `vcs-ref` without `#`, a final `:NAME` MUST be read as a flow name where the text
before it holds a path after `://`, and as a port otherwise.

**13.2.7** A `subdir` with a part starting with `.` MUST raise `FlowRefError`.

### 13.3. Ref resolution

**13.3.1** `:NAME` MUST name the flow `NAME` of the module whose code calls `load`.

**13.3.2** A `name-ref` without `@` and with one `PART` MUST be resolved, for a flow asking, in
the directory of flows the asking flow is in, and, for an asking flow installed from a flowverse,
among the flows installed from that flowverse; and otherwise in the flow sources in lookup order
(Section 14.2).

**13.3.3** A `name-ref` without `@` and with two `PART`s (`<user>/<flow>`) MUST be resolved, for
an asking flow installed from a flowverse, among the flows installed from that flowverse; and
otherwise in the `official` flowverse only.

**13.3.4** A `name-ref` with `@<verse>/` MUST be resolved in flowverse `<verse>` only.

**13.3.5** A `path-ref` MUST be resolved, after expanding `~`, to the first file that exists of
`<path>/__init__.py`, `<path>`, `<path>.py`.

**13.3.6** A `vcs-ref` MUST be resolved to the module at `<subdir>/__init__.py` of the repository
checked out at `rev`, or at the repository root's `__init__.py` without `#`. An absent `rev` MUST
mean the repository's default branch. Each epic MUST fetch a given URL and `rev` at most once.

**13.3.7** Within the resolved module, a ref with `:NAME` MUST name the flow called `NAME`, and
MUST raise `FlowNotFound` where none is. A ref without `:NAME` MUST name the flow whose name is the
module's directory name or file stem; where there is none, the module's only flow that is not
hidden; and otherwise MUST raise `FlowNotFound`.

**13.3.8** A module's flows MUST be exactly the flow objects defined in files inside its
directory. A flow imported into the module from elsewhere MUST NOT be one of its flows.

**13.3.9** Files beside a flow's `__init__.py` MUST be importable from the flow by their plain
module names.

**13.3.10** A module whose files changed MUST be imported afresh by the next epic in which no
running epic shares it. An epic MUST import a module at most once.

**13.3.11** Two flow directories of one directory name MUST NOT both be loaded by one running
epic; the second MUST raise `FlowLoadConflict`.

**13.3.12** A flow named by a `vcs-ref` MUST be fixed, for the whole epic, to the commit the ref
resolved to when the epic first fetched it.

**13.3.13** An epic MUST load a flow as its files are when the epic starts: a change to those files
after the epic started MUST NOT affect that epic.

### 13.4. Calling a `Flow`

**13.4.1** `await flow_object(task, agents=..., envs=..., params=..., budget=...)` MUST run the
flow as a nested call of the flow call whose code awaits it, and MUST return what the flow function
returns.

**13.4.2** `agents` and `envs` MUST be mappings keyed by the callee's role names. `params` MUST be
read as Section 4.4.4 specifies. `budget` MUST be `None` or exactly a `Budget`, and MUST raise
`TypeError` otherwise. A given `budget` MUST apply in addition to what remains of the caller's.

**13.4.3** An exception the callee raises MUST reach the caller with the class and message it was
raised with, without wrapping.

**13.4.4** A flow object awaited outside every epic MUST raise `FlowRuntimeError`.

**13.4.5** A nested call made after its caller, any call above it, or the epic has ended MUST
raise `FlowCancelled`.

**13.4.6** A nested call that would make flow calls nest more than 64 deep MUST raise
`FlowDepthExceeded`.

**13.4.7** hmz MUST check what a caller passes before the callee starts. A refusal MUST mean that
nothing of the callee ran and nothing was spent. hmz MUST raise:

1. `MissingRole` where a required agent or environment role that is not runtime-filled is not given.
2. `CapabilityMissing` where an agent or environment given lacks a mixin its role declares.
3. `PermissionTooNarrow` where an agent given holds a permission that does not cover its role's
   `permission` (Section 7.2.8).
4. `HarnessMismatch` where a role typed as a harness protocol is given an agent of another harness.
5. `CapabilityMissing` where a role typed `Outworlder` is given an agent that is not an outworlder.
6. `ResourceUnmet` where an environment given does not meet its role's declared resources.
7. `RequirementError` where a value given is not an agent or environment handed out in this epic, or
   where a role is given that the callee does not declare.

**13.4.8** A callee MUST be given exactly its declaration: each agent re-granted the callee role's
mixins, `permission`, `skills`, `tools` and `clis`, and each environment the callee role's
mixins.

**13.4.9** A callee's hooks and sessions MUST be its own. A session the caller opened MUST NOT be
usable by the callee.

### 13.5. Concurrency and cancellation

**13.5.1** A flow function MUST be able to use `asyncio.gather`, `asyncio.TaskGroup`,
`asyncio.timeout` and `except*` as in any coroutine. A callee's exception MUST reach `except*` with
its own class.

**13.5.2** Cancelling a task awaiting a turn MUST interrupt that turn's harness.

**13.5.3** When an epic is stopped, hmz MUST cancel the flow at its current `await`, MUST close
every session, and MUST remove every temporary copy and scratch directory except as Section 5.4.6
specifies. How an epic is stopped is specified in Section 5 of [DAEMON].

## 14. Flow sources

### 14.1. Flow shapes

**14.1.1** A flow module MUST be either a directory holding `__init__.py`, or a single `.py` file.
Where both exist under one name, the directory MUST be used.

**14.1.2** A name starting with `_`, and a directory without `__init__.py`, MUST NOT be a flow
module.

### 14.2. Sources and lookup order

**14.2.1** hmz MUST offer the following flow sources:

| Source | Holds |
| --- | --- |
| `local` | `.hmz/flows/` under the current directory |
| `user` | `<data>/flows/` (Section 4.9 of [DAEMON-FILES]) |
| `official` | the flows installed from the official index |
| any other flowverse | the flows installed from its index |

The directories holding installed flows are specified in Section 4.8 of [DAEMON-FILES].

**14.2.2** A bare flow name MUST be looked up in `local`, then `user`, then `official`, then every
other flowverse in alphabetical order, and the first match MUST be used.

**14.2.3** hmz MUST find only flows that are installed, or in `local` or `user`. A flow
that an index lists and that is not installed MUST NOT be found, and naming it MUST raise
`FlowNotFound`.

### 14.3. Flows in the package

**14.3.1** hmz MUST NOT ship a flow in the `hmz` package: every flow MUST come from a flow source
of Section 14.2.1, and where none holds a flow hmz MUST offer no flow.

**14.3.2** Every flow MUST be granted exactly what its roles declare. A chat is not a flow, and
is specified in Section 17 of [DAEMON-AGENTS], as an Ai-chan conversation is in Section 20 of [DAEMON-AGENTS].

### 14.4. Flowverses

**14.4.1** A flowverse index MUST be a git repository of manifests. A flow listed bare MUST have
its manifests at `flows/<flow>/<version>/flow.yaml`; a flow listed under a GitHub user or
organisation `<user>` MUST have them at `flows/<user>/<flow>/<version>/flow.yaml`, `<user>` matching
`[a-z0-9][a-z0-9-]*`. In the `official` index, the flows of `humanfia` MUST be listed bare.

**14.4.2** A manifest MUST be a YAML mapping with the keys below. hmz MUST ignore other keys.

| Key | Required | Value |
| --- | :-: | --- |
| `name` | ✓ | `[a-z][a-z0-9_]*`, equal to the `<flow>` directory |
| `version` | ✓ | SemVer 2.0.0, equal to the `<version>` directory |
| `description` | | one line |
| `repo` | ✓ | `owner/repo` on GitHub, or a URL with scheme `https`, `http`, `ssh`, `git` or `file` |
| `ref` | | the tag or branch the release was cut from; informative |
| `commit` | ✓ | 40 hexadecimal digits; what is installed |
| `subdir` | | the directory of the repository holding the flow; `""` or `.` for the root |
| `license` | | an SPDX identifier |
| `dependencies` | | a mapping from index name to a version range of flows of the same flowverse |

**14.4.3** A manifest that cannot be read or breaks a rule of Section 14.4.2 MUST be skipped and
listed with the reason, and MUST NOT raise.

**14.4.4** Installing a flow MUST install the release named, or where none is named the newest
release that is not a prerelease, or the newest prerelease where every release is one, together with
every dependency at a release within its range. Installing MUST be refused with `ValueError` where
no such set of releases exists, where dependencies form a cycle, or where the install would put
another installed flow's dependency out of its range.

**14.4.5** Installing a flow MUST copy the flow's directory from the repository at `commit`, and
MUST NOT execute any of it.

**14.4.6** Uninstalling a flow MUST be refused with `ValueError` where another flow installed from
the same flowverse lists it among its `dependencies`.

**14.4.7** The `official`, `local` and `user` flowverses MUST NOT be removable. How flowverses are
added, fetched and removed is specified by the `flowverses.*` methods of [METHODS].

## 15. Exceptions

### 15.1. Hierarchy

**15.1.1** Every exception class of `hmz.flows` MUST derive from `FlowException`, with exactly the
bases the stubs give, which Section 15.2 to Section 15.4 repeat.

**15.1.2** Every exception class of `hmz.flows` MUST be constructed with its message as its only
argument, and MUST pickle and copy as an instance of its own class.

**15.1.3** An exception raised by a flow's own code that is not of `hmz.flows` MUST NOT be
converted into a `FlowException`.

**15.1.4** `FlowException` MUST be raised by hmz only through one of its subclasses.

### 15.2. Runtime exceptions

**15.2.1** `FlowRuntimeError(FlowException)` MUST be raised where a flow object is awaited outside
every epic (Section 13.4.4), and is the base of every exception hmz raises for what it refused or
what ran out.

**15.2.2** `FlowNotFound(FlowRuntimeError)` MUST be raised where a ref names no flow (Section
13.1.4, Section 13.3.7, Section 14.2.3).

**15.2.3** `FlowRefError(FlowRuntimeError, ValueError)` MUST be raised where a ref is not of the
grammar of Section 13.2, or is relative with no flow asking.

**15.2.4** `FlowDefinitionError(FlowRuntimeError)` MUST be raised where a flow is written wrong
(Section 4.1.7, Section 4.1.9, Section 4.1.10), where importing a flow's module raises, and
where a skill a role names cannot be found (Section 6.7.2).

**15.2.5** `FlowLoadConflict(FlowRuntimeError)` MUST be raised where loading a flow would replace
a module that a running epic uses (Section 13.1.4, Section 13.3.11).

**15.2.6** `RequirementError(FlowRuntimeError)` MUST be raised, as itself or a subclass, where
what a flow call is given does not meet its declaration, before anything of the callee runs (Section
13.4.7).

**15.2.7** `MissingRole(RequirementError)` MUST be raised where a required role is not given.

**15.2.8** `CapabilityMissing(RequirementError)` MUST be raised where an agent or environment
given lacks a declared mixin, including a mixin whose program the env machine lacks (Section
11.8.5); where a `LocalEnv` role is given an environment on another machine; and where an
outworlder is given for a role it cannot fill, or an agent for an `Outworlder` role.

**15.2.9** `PermissionTooNarrow(RequirementError)` MUST be raised where an agent given holds a
permission that does not cover its role's (Section 7.2.8).

**15.2.10** `ResourceUnmet(RequirementError)` MUST be raised where an environment given cannot
provide the resources its role declares.

**15.2.11** `HarnessMismatch(RequirementError)` MUST be raised where a role typed as a harness
protocol is given an agent of another harness.

**15.2.12** `CapabilityNotGranted(FlowRuntimeError)` MUST be raised where a flow uses an operation
outside the grant of the handed object (Section 3.1.4), where `derive` would widen a grant, and
where `on_outworlder_run` is called on an outworlder not made with `Outworlder.new()`.

**15.2.13** `ParamsError(FlowRuntimeError, ValueError)` MUST be raised where params do not
validate against the flow's params model (Section 4.4).

**15.2.14** `FlowDepthExceeded(FlowRuntimeError, RecursionError)` MUST be raised where a nested
call would nest more than 64 deep.

**15.2.15** `BudgetExceeded(FlowRuntimeError)` MUST be raised only through one of its subclasses,
where a budget of the flow call or turn, or of a flow call above it, is spent (Section 12.3).

**15.2.16** `DurationExceeded(BudgetExceeded, TimeoutError)` MUST be raised where `duration` is
spent. `CostExceeded(BudgetExceeded)` MUST be raised where `cost` is spent.
`OutputTokensExceeded(BudgetExceeded)` MUST be raised where `output_tokens` are spent.
`BudgetExceeded.own` MUST be `True` where `run` raises it because the turn's own
`budget` (Section 8.2.6) is spent while no budget above the turn is, and MUST be `False`
otherwise. Where a budget above the turn is also spent, `run` MUST raise for that budget.

**15.2.17** `FlowCancelled(FlowRuntimeError)` MUST be raised where an operation of a flow call is
attempted after its caller, a call above it, or the epic has ended.

**15.2.18** `StateNotSerializable(FlowRuntimeError, TypeError)` MUST be raised where a flow state
write is refused (Section 5.2.1, Section 5.3.2).

**15.2.19** `OutworlderAway(FlowRuntimeError)` MUST be raised where an away outworlder is asked
for an `output_schema` that has a field without a default.

### 15.3. Harness exceptions

**15.3.1** `HarnessError(FlowException)` MUST be raised, as one of its subclasses, where a harness
failed to take a turn or to do what it was asked.

**15.3.2** `HarnessNotInstalled(HarnessError)` MUST be raised where the harness, or the SDK it is
driven through, is not installed on the harness machine, including where the command that starts it
exits with status 127, and where a native harness is not installed on the env machine (Section
8.2.10).

**15.3.3** `HarnessContended(HarnessError)` MUST be raised where two turns reached one local store
of the harness in the same turn and this turn lost.

**15.3.4** `HarnessThrottled(HarnessError)` MUST be raised where the provider refused for its rate
limit or a spent quota.

**15.3.5** `HarnessRefused(HarnessError)` MUST be raised where the provider refused the
credential: expired, revoked, or not signed in.

**15.3.6** `ModelUnavailable(HarnessError)` MUST be raised where the model is not served to the
account, has been retired, or does not exist.

**15.3.7** `HarnessMissing(HarnessError)` MUST be raised where the harness would not start for a
reason other than not being installed.

**15.3.8** `HarnessSandboxed(HarnessError)` MUST be raised where a session cannot be held to its
permission by the harness or the machine (Section 7.2.9), including where the harness cannot set
up its own sandbox on the machine.

**15.3.9** `HarnessKilled(HarnessError)` MUST be raised where the harness died during a turn, by a
signal or an out-of-memory kill, rather than answering.

**15.3.10** `HarnessDropped(HarnessError)` MUST be raised where the connection to the harness or
to its provider broke during a turn, after the retry of Section 8.6.1 where it applies.

**15.3.11** `HarnessUnrecoverable(HarnessError)` MUST be raised where a turn failed in a way no
retry can change and no other subclass of `HarnessError` names, including where the harness cannot
be configured as the session requires (Section 6.4.6).

**15.3.12** `OutputSchemaError(HarnessError, ValueError)` MUST be raised where the agent's answer
cannot be read as the `output_schema` asked for (Section 8.2.8).

**15.3.13** `SessionError(HarnessError)` MUST be raised where a session cannot take a turn or is
used in a way it cannot be: closed, another agent's, busy, steered with no turn under way,
interrupted, a fork whose parent moved on, a prompt a hook refused, and the conditions of Section
5.3.6, Section 8.2.10 and Section 8.5.3.

**15.3.14** `UnsupportedOperation(HarnessError)` MUST be raised where the harness cannot do what
was asked at all: the conditions of Section 5.3.5, Section 6.6.5, Section 6.6.11, Section
8.2.5, Section 8.2.9, Section 8.2.10, Section 8.2.12, Section 8.3.2, Section 8.5.4 and Section 10.1.4.

**15.3.15** hmz MUST classify each failed turn into exactly one subclass of `HarnessError` by the
conditions of Section 15.3.2 to Section 15.3.14.

**15.3.16** A turn that fails after its retries and fallbacks are exhausted MUST raise in the flow
the subclass the following table names for its fault class (Section 4.10 of [CONCEPTS]):

| Fault class | Error |
| --- | --- |
| `contended` | `HarnessContended` |
| `spent`, `throttled` | `HarnessThrottled` |
| `refused` | `HarnessRefused` |
| `unlisted`, `retired` | `ModelUnavailable` |
| `missing` | `HarnessNotInstalled` for exit status 127, `HarnessMissing` otherwise |
| `sandboxed` | `HarnessSandboxed` |
| `killed` | `HarnessKilled` |
| `dropped` | `HarnessDropped` |
| `fenced`, `unmirrored`, unclassified | `HarnessUnrecoverable` |

**15.3.17** The message of the error of Section 15.3.16 MUST carry what the harness said and, for a
classified failure, the fault class and what the user can do about it.

### 15.4. Environment exceptions

**15.4.1** `EnvError(FlowException)` MUST be raised, as itself or one of its subclasses, where an
environment failed to do what it was asked.

**15.4.2** `EnvUnavailable(EnvError)` MUST be raised where the env machine is gone or the workdir
does not exist.

**15.4.3** `EnvConnectionError(EnvError, ConnectionError)` MUST be raised where the connection to
an env machine other than this machine failed to open, or broke.

**15.4.4** `EnvCommandTimeout(EnvError, TimeoutError)` MUST be raised where `exec` ran past its
`timeout` (Section 11.5.2).

**15.4.5** `EnvFileNotFound(EnvError, FileNotFoundError)` MUST be raised where `read` names a
missing file.

**15.4.6** `EnvPermissionDenied(EnvError, PermissionError)` MUST be raised where the environment
refused a read, a write or a command for want of permission.

**15.4.7** `WorktreeError(EnvError)` MUST be raised where `derive_worktree` fails (Section
11.6.2).

**15.4.8** `TempCloneBusy(EnvError)` MUST be raised where `derive_temp_clone` asks for an id
another environment holds.

**15.4.9** `ScratchError(EnvError)` MUST be raised where a scratch directory cannot be made or
removed.

**15.4.10** `RewindError(EnvError)` MUST be raised where `snapshot`, `rewind` or `snapshots` fails
(Section 11.7.7).

**15.4.11** `EnvError` MUST be raised, as itself, for every failure of an environment that Section
15.4.2 to Section 15.4.10 do not name.

**15.4.12** The message of an `EnvError` about an environment on a saved runtime MUST name it
`<backend>@<runtime>`, and one about an environment on a default provider `<backend>` alone.

**15.4.13** `EnvCommandFailed(EnvError)` MUST be raised where a command run with
`check=True` exited with a status other than `0` (Section 11.5.1); its `returncode`, `stdout` and
`stderr` MUST be the command's.

## 16. Security Considerations

This section states no requirement of its own. It names the properties stated elsewhere in this
document on which the security of a user's machine, credentials and work depends.

- A handed agent or environment allows a flow exactly its grant, an operation outside the grant
  raises `CapabilityNotGranted` whatever the harness or machine supports, and a callee is re-granted
  exactly what its own roles declare (Section 3.1.4 and Section 13.4.8).
- A session never runs with wider access than its role's `Permission`, at any path or on the
  network, and opening a session that neither the harness nor the machine can hold to its
  permission, a deny or read-only rule beneath a wider one included, raises `HarnessSandboxed`
  (Section 6.2.2 and Section 7.2.9).
- `hmz.flows.Agent.derive` narrows and never widens: a permission the agent's own does not cover at
  any path or on the network, or a skill the agent was not granted, raises `CapabilityNotGranted`
  (Section 7.3.2).
- A nested call given an agent whose permission does not cover the callee role's `permission` is
  refused with `PermissionTooNarrow` before anything of the callee runs (Section 13.4.7).
- Every harness runs with approvals bypassed and with no model reviewing its actions, so an agent
  is limited only by its permission and by the hooks the flow hangs on it, and a
  `PERMISSION_REQUEST` hook that answers `allow=False` refuses the tool (Section 7.4 and Section
  9.2.6).
- A `PRE_TOOL_USE` hook refuses a tool only on `claude` and `qwen`, which serve
  `BlockingPreToolUseHookAgentMixin`, and on every other harness it is fired for a tool already
  reached for and refuses nothing; a role declaring the mixin is filled only by those two (Section
  9.2.5).
- When an agent calls a fake tool or a fake command line, its `call` runs in the flow's process, on
  the flow's event loop, as the flow (Section 6.6.2 and Section 6.6.9).
- Loading a flow imports and so executes its module, whether the ref names a local path, an
  installed flow or a `git+` repository fetched on first use, whereas installing a flow from a
  flowverse copies its directory at the manifest's `commit` and executes none of it (Section
  13.1.3, Section 13.3 and Section 14.4.5).
- A face is HTML the flow, or an agent of it, wrote, and it is put before a person: it changes only
  how an ask is drawn, its answer is validated as any other is, and it reaches nothing but the
  bridge `window.hmz` (Section 10.7.1); an answer to an ask with a schema is taken only where the
  hmz finds it fits (Section 10.4.3).

## 17. References

### 17.1. Normative References

- **[RFC2119]** Bradner, S., "Key words for use in RFCs to Indicate Requirement Levels", BCP 14, RFC
  2119, March 1997, <https://www.rfc-editor.org/info/rfc2119>.
- **[RFC8174]** Leiba, B., "Ambiguity of Uppercase vs Lowercase in RFC 2119 Key Words", BCP 14, RFC
  8174, May 2017, <https://www.rfc-editor.org/info/rfc8174>.
- **[RFC4648]** Josefsson, S., "The Base16, Base32, and Base64 Data Encodings", RFC 4648, October
  2006, <https://www.rfc-editor.org/info/rfc4648>.
- **[PEP484]** van Rossum, G., Lehtosalo, J. and Langa, Ł., "PEP 484 -- Type Hints", September
  2014, <https://peps.python.org/pep-0484/>.
- **[VEGALITE]** "Vega-Lite: A Grammar of Interactive Graphics", version 5,
  <https://vega.github.io/vega-lite/docs/spec.html>.
- **[DAEMON]** "The Humanize Protocol: The Daemon", [`daemon.md`](../daemon/daemon.md).
- **[METHODS]** "The Humanize Protocol: The Daemon's Methods", [`methods.md`](../daemon/methods.md).
- **[CONCEPTS]** "The Humanize Protocol: Concepts", [`../concepts.md`](../concepts.md).
- **[DAEMON-AGENTS]** "The Humanize Protocol: Agents, Accounts, Chats and Ai-chan in the Daemon", [`../daemon/agents.md`](../daemon/agents.md).
- **[DAEMON-FILES]** "The Humanize Protocol: Daemon Files", [`../daemon/files.md`](../daemon/files.md).
- **[DAEMON-PROCESSES]** "The Humanize Protocol: Daemon Processes", [`../daemon/processes.md`](../daemon/processes.md).
- **[FLOW-STUBS]** "The stub files of hmz.flows", [`hmz`](hmz).
