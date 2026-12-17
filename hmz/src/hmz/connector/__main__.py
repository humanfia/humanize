"""`python -m hmz.connector [<spec>...]`: the network connector, as `hmz daemon serve` runs it."""

import sys

from hmz.connector import main

raise SystemExit(main(sys.argv[1:]))
