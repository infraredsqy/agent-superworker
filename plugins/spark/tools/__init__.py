"""The spark plugin's own tools: `surface.py` (the command surface's mechanics), `commands.py` (the
pool's verbs and words) and `storage.py` (the record layer). A package, because the verbs share one
record layer through relative imports -- loaded by path with this directory as the package, the way
every file here is. The command face hangs off `commands`, imported here so one load wires the whole
folder."""

from . import commands          # noqa: F401 -- the one load that wires the folder

