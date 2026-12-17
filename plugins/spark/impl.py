"""The spark plugin's implementation: the one entry point its declaration names.

This folder owns one record -- `.superworker/sparks.json` -- and one word of the command surface,
`spark`, with the five verbs the pool has. The declaration states the word and the files, and states
neither timing nor action: a plugin with only commands occupies no cell of the two-axis table (the
spared branch of the registry's declaration rules), so there is no close-time door here to ask. A
spark never enters the graph, and nothing in this folder writes `ideas.json`.

The verb surface lives in `tools/surface.py` (the mechanics), `tools/commands.py` (the pool's own
words) and `tools/storage.py` (the record layer), all beside this file; `sw` runs THIS file as a
script and hands the rest of the line over (`keep_name: false` takes the word off).

**A spark is not graph work** -- it carries no dependencies, buys no scheduling, and never enters
the ideas pool: `add` parks one, `promote` records what it turned into (a node id or a cycle name,
the caller's word stored verbatim -- creating that node or line is the caller's separate move),
`done` records that the idea was finished outside the pipeline, `drop` sets it aside, `list` reads
the pool, the open sparks by default.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
#: This file sits at `<checkout>/plugins/spark/`, so the tree's shared loader is two levels up --
#: a plugin lives inside a checkout and reads that checkout's shared libraries.
_SHARED = _HERE.parents[1] / 'tools' / 'shared'


def _tools():
    """`tools/`, loaded by path as the package it is (the verbs share one record layer through
    relative imports). Kept out of the import time, so loading this module -- the doctor's scan, the
    validator -- runs nothing and answers nothing."""
    loader_spec = importlib.util.spec_from_file_location('sw_shared_loader', _SHARED / 'loader.py')
    loader = importlib.util.module_from_spec(loader_spec)
    loader_spec.loader.exec_module(loader)
    return loader.load_by_path('pf_spark_tools', _HERE / 'tools' / '__init__.py',
                               package_dir=_HERE / 'tools', register=True, reuse=True)


def main(argv=None) -> int:
    """`spark <verb> [options]`: this folder's own command surface, with the rest of the line as it
    came. The exit code is the answer: 0 for everything that ran, 2 for a line that cannot be read
    (a usage error, answered with the usage page) or a record that cannot be read (one
    `Nothing was run` sentence, not one byte moved), 1 for a line that ran into a state the pool
    refuses (a spark not found, already promoted, already done, already dropped) or any other
    failure."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    rest = list(sys.argv[1:] if argv is None else argv)
    return _tools().commands.main(rest, project=Path.cwd())


if __name__ == '__main__':
    sys.exit(main())
