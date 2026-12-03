# hmz-update(1)

The Humanize Protocol: the command `hmz update`. Normative; cited by the tag [HMZ-UPDATE]. The
conventions of every page of protocol/cli/ are those of Section 3.1 of [HMZ].

## 1. NAME

hmz-update - update hmz to its newest release

## 2. SYNOPSIS

```text
hmz update
hmz update -h
```

**2.1** `hmz update` MUST take no argument but `-h` and `--help`.

## 3. DESCRIPTION

### 3.1. Choosing the installer

**3.1.1** Where hmz is not installed as a distribution, `hmz update` MUST write `hmz update: hmz is
not installed here, only run from its source` to standard error and exit with status 1.

**3.1.2** Where hmz was installed from a URL or a local directory, `hmz update` MUST write
`hmz update: hmz was installed from <url>, not PyPI; update it there` to standard error and exit
with status 1, `<url>` written as Section 3.7.3 of [HMZ] requires of a URL, and further without its
query and its fragment; a URL that cannot be read MUST be written as `a URL that could not be read`.

**3.1.3** Where hmz was installed by `uv tool`, `hmz update` MUST run `uv tool upgrade hmz`.

**3.1.4** Where hmz was installed by `pipx`, `hmz update` MUST run `pipx upgrade hmz`.

**3.1.5** Otherwise, where pip is importable by the interpreter running hmz, `hmz update` MUST run
`<python> -m pip install --upgrade hmz[<extras>]`, and where it is not, `uv pip install --python
<python> --upgrade hmz[<extras>]`, `<python>` being that interpreter and `<extras>` every extra of
hmz, joined by `,`, that requires a distribution other than hmz and whose required distributions
other than hmz are all installed; the brackets MUST be omitted where there is none.

**3.1.6** Where the installer Section 3.1.3 to Section 3.1.5 chose is `uv` or `pipx` and is not on
`PATH`, `hmz update` MUST write `hmz update: <installer> installed hmz but is not on PATH` to
standard error and exit with status 1.

**3.1.7** The `<installer>` Section 3.2 writes MUST be the first word of the command run: the path
of `uv` or `pipx` found on `PATH`, or `<python>`.

### 3.2. Updating

**3.2.1** After Section 3.1, `hmz update` MUST ask PyPI, or the source the setting `releases` names
(Section 4.7 of [CLI-RUNTIME]), for the newest release of hmz, excluding pre-releases (Section 7.2 of [CLI-RUNTIME]). Where standard
error is a terminal and escapes are allowed (Section 3.6 of [HMZ]), `hmz update` MUST draw a spinner
saying `asking PyPI for the newest release` on standard error while it asks, and MUST take it down
once answered.

**3.2.2** Where no answer comes, `hmz update` MUST write `hmz update: PyPI could not be asked for
the newest release` to standard error and exit with status 1.

**3.2.3** Where the running version is the newest or newer, `hmz update` MUST write `hmz <version>
is the newest release` to standard output, run nothing, and exit with status 0.

**3.2.4** Otherwise `hmz update` MUST write `Updating hmz <old> to <new>: <command>` to standard
output, `<command>` being the words of the command run joined by single spaces, and then run the
installer (Section 8.6 of [CLI-RUNTIME]), letting it write to the same streams.

**3.2.5** Where the installer exits with a non-zero status, `hmz update` MUST write `hmz update:
<installer> exited <status>` to standard error and exit with status 1.

**3.2.6** Where the version installed afterwards is not the newest release, `hmz update` MUST write
`hmz update: <installer> left hmz at <version>, not <new>` to standard error and exit with status 1,
`<version>` being `an unknown version` where no version of hmz can be read.

**3.2.7** Otherwise `hmz update` MUST write `Updated hmz to <new>` to standard output and exit with
status 0.

**3.2.8** Where a daemon runs on this machine and answers within 1 second, `hmz update` MUST make
the statement of Section 3.2.8 of [HMZ-UPDATE] by writing `Epics running on this machine keep hmz
<old> until they end; the daemon (pid <pid>) moves to hmz <new> once it restarts` to standard output
after Section 3.2.7.

**3.2.9** `hmz update` MUST NOT stop, restart or signal any running process of hmz, a daemon among
them, and MUST NOT start a daemon (Section 6.1.6 of [CLI-RUNTIME]); a process keeps running the
release it started under.

**3.2.10** `hmz update` MUST ask for the newest release whatever release this machine keeps as the
newest, and MUST keep the answer (Section 5.6 and Section 7.2 of [CLI-RUNTIME]).

## 4. OPTIONS

### 4.1. `-h`, `--help`

**4.1.1** `-h` and `--help` MUST write the help of `hmz update` to standard output and exit with
status 0, as Section 3.4.1 of [HMZ] states for every command, and MUST update nothing.

## 5. EXIT STATUS

| Status | Condition |
| --- | --- |
| 0 | hmz is the newest release, after updating or already; or `-h` or `--help` was given |
| 1 | No installer can update hmz (Section 3.1), PyPI did not answer (Section 3.2.2), or the installer failed or left another version (Section 3.2.5, Section 3.2.6) |
| 2 | A usage error |

## 6. ENVIRONMENT

| Variable | Effect |
| --- | --- |
| `PATH` | Where `uv` and `pipx` are found (Section 3.6.1 of [CLI-RUNTIME]) |
| `NO_COLOR`, `FORCE_COLOR`, `TERM` | Whether the spinner of Section 3.2.1 is drawn (Section 3.5.1 of [CLI-RUNTIME]) |

## 7. FILES

| Path | Read or written | Clause |
| --- | --- | --- |
| `<mdir>/releases.json` | written with the newest release learned | Section 5.6 of [CLI-RUNTIME] |
| `<config>/settings.toml` | read, for `releases` alone | Section 4.7 of [CLI-RUNTIME] |
| `<mdir>/daemon.json`, `<mdir>/daemon.sock` | read and connected to, for Section 3.2.8 | Section 6.1.6 of [CLI-RUNTIME] |

## 8. STANDARD STREAMS

**8.1** `hmz update` MUST write to standard output only the lines of Section 3.2.3, Section 3.2.4,
Section 3.2.7 and Section 3.2.8, and what the installer it runs writes there.

**8.2** `hmz update` MUST write the diagnostics of Section 3 to standard error, beside what the
installer writes there.

## 9. EXAMPLES

```text
$ hmz update
Updating hmz 1.4.0 to 1.5.0: /home/me/.local/bin/uv tool upgrade hmz
...
Updated hmz to 1.5.0
Epics running on this machine keep hmz 1.4.0 until they end; the daemon (pid 4242) moves to hmz 1.5.0 once it restarts
```

> Informative: a `uv tool` install updated while a daemon runs; the lines between are `uv`'s own.

## 10. SEE ALSO

[hmz(1)](hmz.1.md), [hmz-daemon(1)](hmz-daemon.1.md)

## 11. REFERENCES

- **[HMZ]** "The Humanize Protocol: the program `hmz`", [`hmz.1.md`](hmz.1.md).
- **[CLI-RUNTIME]** "The Humanize Protocol: Command-Line Runtime", [`runtime.md`](runtime.md).
