# Delta: target architecture, `sdk`

Every clause and every item ends with the number of the unit that applies it: 17, 22 or 30, in that order. An item quotes the text it replaces as the units before it left it. A scenario with a number of its own is applied, and tested, with that unit.

An item, clause or scenario with the comment `beyond the plan; approved with pull request 1827` under its heading is one that appendices A and B of the plan do not hold; where a second comment names "the part", only that part is. The comments go into no live file.

## Compatibility

- **Level:** `breaking`
- **Migration:** Every name that `hmz.sdk` offers today stays. A machine that the SDK provisions gets `hmz-daemon`, `hmz-connector` and `coganchor` and no `hmz` (unit 22): whoever types `hmz` there installs it there. A daemon that the SDK starts is no longer told of the caller's Python by `HMZ_PYTHON_FOUND` (unit 30): a flow that needs packages beside `hmz-flowrt` states them in `dependencies` of its `hmz.toml`, or `HMZ_PYTHON` names a Python that has them, which reaches the daemon as the rest of the caller's environment does. `hmz.sdk.frontend` may change in any release and is for `hmz` and `hmz-web` of the same version alone.

## Inbound Contract Diff

### `protocol/sdk/sdk/hmz/sdk/__init__.pyi` (unit 17)

What `flows.backends` of the daemon answers from that unit on.

- Replace, in `Hmz.adding` (unit 17)
  <!-- beyond the plan; approved with pull request 1827 -->

```python
        """What the daemon's machine is missing for `backend`, and the command that adds it.

        Raises:
```

  by

```python
        """What the daemon's machine is missing for `backend`, and how to install its CLI.

        It never names a command that changes the daemon's own Python environment, and says
        no way to install what the daemon installs itself.

        Raises:
```


## Outbound Effects Diff

All of it is of `protocol/sdk/effects.yaml`.

### The Python of the caller (unit 30)

- Remove (unit 30)
  <!-- beyond the plan; approved with pull request 1827 -->

```yaml
    - HMZ_PYTHON  # where it is set already, handed on as it is
```

- Remove (unit 30)

```yaml
    - HMZ_PYTHON_FOUND  # where this Python has hmz-flowrt and hmz-drivers and HMZ_PYTHON is not set
```

## REMOVED Requirements

### Requirement: REQ-SDK-007 Python of a daemon it starts (unit 30)
- **Reason:** the daemon makes its own Python. `HMZ_PYTHON` still reaches it, as the rest of the caller's environment does.
- **Migration:** none for a program that calls the SDK. A flow that used other packages of the caller's Python states them in `dependencies` of its `hmz.toml`, or `HMZ_PYTHON` names that Python.
