hmz-version(1)

# NAME

hmz-version - print the version of hmz and its installed packages

# SYNOPSIS

*hmz version* [*--json*] [*--no-color*] [*-q* | *-v*]

# DESCRIPTION

*hmz version* prints the version of *hmz* to standard output and exits 0. It
asks no controller and starts none.

Without *--json*, it writes *hmz* _VERSION_ followed by a line feed; with
*-v*/*--verbose*, it also lists each installed first-party *hmz-* package and
its version, plus Python and platform information.

With *--json*, it writes one JSON object with *version* (string), *python*
(string), *platform* (string), and *packages* (object mapping installed *hmz-*
distribution names to their version strings).

# OPTIONS

*--json*
	Write version and installed package versions as one JSON document.

*--no-color*
	Disable ANSI escapes.

*-q*, *--quiet*
	Print only the bare version string without the *hmz* prefix.

*-v*, *--verbose*
	Include installed *hmz-* packages, Python version, and platform details.

*-h*, *--help*
	Write the help and exit 0.

# EXIT STATUS

*0*
	Version or help written.

*2*
	Usage error.

*130*
	Interrupted.

# ENVIRONMENT

*NO_COLOR*, *FORCE_COLOR*, *TERM*
	Whether escapes are written.

# FILES

None.

# EXAMPLES

```
hmz version
hmz version --verbose
hmz version --json
```
