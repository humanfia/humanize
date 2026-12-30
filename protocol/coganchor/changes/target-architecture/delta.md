# Delta: target-architecture, unit coganchor

Every item is marked with the unit of the plan that applies it: "(unit 29)". A unit applies exactly its items and takes them out of this file; the mark itself does not go into the live files. In a pair of blocks, `old` is the text now in the file and `new` is what takes its place.

## Compatibility

- **Level:** breaking
- **Migration:** (unit 29) A virtual home with a non-empty `merges` is refused: say with `own`, `copies` and `files` what the merger did. Paths of a CLI's own state are no longer known to the cog: name each with `--local-path`. `info.version` keeps its major version, so that a client of the same major version still gets past `session.hello`.

## Inbound Contract Diff

### protocol/coganchor/coganchor.1.scd

#### `--home` without `merges` (unit 29)

In the entry `--home`:

- `*own*, *scoped*, *files*, *merges* and` becomes `*own*, *scoped*, *files* and`. (unit 29)
- `*scoped*, *files*, *merges* and *records* may be left out,` becomes `*scoped*, *files* and *records* may be left out,`. (unit 29)
- Appended to the entry: `A non-empty *merges*, of an earlier release, is refused.` (unit 29)

#### DESCRIPTION, a turn with a target (unit 29)

What a CLI keeps as its state is named by `--local-path` from then on.

```old
Paths the agent names inside the workspace are
	answered from the target through a mirror directory; paths outside it,
	*--local-path* paths and the harness's own state are answered locally.
```

```new
Paths the agent names inside the workspace are
	answered from the target through a mirror directory; paths outside it and
	*--local-path* paths are answered locally.
```

## Outbound Effects Diff

`protocol/coganchor/effects.yaml`. Every line is given whole.

### What the mergers did (unit 29)

Out of `filesystem.create` (unit 29):

```old
    - "{harness:home}/v2/sqlite/"  # the same: where its databases are, made where the home's v2 link led -- the harness's real home, or where its sessions are kept -- before that link is replaced
```

Out of `filesystem.delete` (unit 29):

```old
    - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/v2  # a virtual home of MiniMax Code's: the link to the real home's runtime state, replaced by a directory of the home's own
    - ${XDG_RUNTIME_DIR}/hmz/homes/hmz.*/hmz.*/v2/migration/migration.lock*  # the same: a migration lock copied in with the migrations
    - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/v2
    - ${TMPDIR}/hmz-{uid}/homes/hmz.*/hmz.*/v2/migration/migration.lock*
```

## ADDED Requirements

<!-- It goes before REQ-COGANCHOR-029. -->

### Requirement: REQ-COGANCHOR-028 No merger by name (unit 29)

IF a virtual home holds a non-empty `merges`, THEN the cog SHALL refuse the turn with error `400` that names `merges`.

#### Scenario: A home written for an earlier release
- **GIVEN** a home whose `merges` holds one pair
- **WHEN** a client calls `turns.start` with it
- **THEN** it is refused with `400`, and no program runs
