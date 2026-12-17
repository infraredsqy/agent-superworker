"""The landing spot of the spark pool, its vocabulary, and the read and write of its own record:
this plugin's own record layer.

The pool lives with the rest of this project's records, at `<project root>/.superworker/sparks.json`
-- resolved from where the command runs, the way every tool here resolves it (a linked worktree
resolves to the main tree it was forked from), so a spark parked from inside a node's worktree lands
in the project's one pool. Clearing `temp/` does not touch it, and it travels with the project.

**The record's shape is the one the merge driver can merge without knowing whose it is**: a top-level
`version` beside one collection (`sparks`), every entry carrying its own `id` under it -- the shape
`.superworker/.gitattributes` sends through the entry-wise merge (`sparks.json merge=superworker`),
so two machines' sparks come back together one entry at a time and the layout file carries one line
for it. A spark's `id` is a uuid, minted here, so two machines never mint the same one and an entry
that survives a merge is always the entry that side wrote.

The bytes are `tools/shared/jsonio`'s, with the keys sorted -- the same writer, format and atomic
landing every record here uses. The moment a record carries (`created_at`) is the shared clock's
seconds shape -- the pool keeps no clock of its own.

Writes go through the project's one ledger lock -- the same lock every record writer here holds,
the merge driver included -- so a `spark add` on one machine (or one worktree) can never erase a
`spark promote` running beside it. A read takes no lock: a write lands atomically, so a reader sees
all of it or none of it.
"""

from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

# This file sits at `<checkout>/plugins/spark/tools/`, so the tree's shared pieces are four levels
# up -- a plugin lives inside a checkout and reads that checkout's shared libraries.
_SHARED = Path(__file__).resolve().parents[3] / 'tools' / 'shared'


def _shared(name: str):
    """One module of `tools/shared/`, loaded by path through the tree's one loader."""
    spec = importlib.util.spec_from_file_location(f'sw_shared_{name}', _SHARED / f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resolve_root(cwd) -> Path:
    """This command's project root: where the caller stands, or the main tree behind a linked
    worktree -- the same resolution every tool of this tree makes."""
    return _shared('ledger').resolve_project_root(Path(cwd))


def sparks_path(root: Path) -> Path:
    return root / '.superworker' / 'sparks.json'


#: What a spark stands at: not turned into graph work yet, turned into a node or a line, finished
#: outside the pipeline, or set aside. The four words are the record's own; a hand-edited word
#: outside them is read by the listing as `open` -- nobody has closed it.
VALID_STATUSES = ('open', 'promoted', 'done', 'dropped')


def new_spark(title: str, note: str) -> dict:
    """One parked spark, as the record carries it: the id is minted here, the moment is the
    shared clock's."""
    return {
        'id': str(uuid.uuid4()),
        'title': title,
        'note': note if isinstance(note, str) else '',
        'status': 'open',
        'promoted_to': None,
        'created_at': _shared('clock').now_seconds(),
    }


class SparkError(Exception):
    """A state the record is already in (`not found`, `already promoted`, `already done`,
    `already dropped`), or a record that does not read: the line was well formed, the pool says
    no -- exit 1."""


class RecordUnreadable(Exception):
    """The pool's own record does not read (bad bytes, unparsable text, not the pool's shape): the
    word this run carries was well formed, the record under it says no. The runner answers this
    with the record-refusal's own exit code (2) and one `Nothing was run` sentence -- the word
    never touched a byte. A state refusal (`SparkError`) stays exit 1: there the record read fine
    and refused the move."""


def missing_spark(spark_id: str) -> SparkError:
    return SparkError(f'spark "{spark_id}" not found')


def _require_initialized(ledger: Path) -> None:
    """A `.superworker/` nobody init'ed may hold no write at all: the lock's `mkdir` is the one thing
    that would conjure it. The judgement and the one sentence a refused write is told live in
    `tools/shared/ledger.py`; the gate raises before the lock's directory is touched."""
    ledger_mod = _shared('ledger')
    if not ledger_mod.is_initialized(ledger):
        raise SparkError(ledger_mod.init_message(ledger))


def pool_lock(root: Path):
    """Hold the project's ledger lock across one verb's read-modify-write -- the same
    `.superworker/meta/ledger.lock` every record writer here holds, the merge driver included, so a
    `spark add` racing a pull's write-back waits instead of erasing. The gate runs first, so a
    refused write leaves nothing on disk."""
    ledger = root / '.superworker'
    return _shared('ledgerlock').ledger_lock(ledger, gate=lambda: _require_initialized(ledger))


def read_sparks(root: Path) -> dict:
    """Read the pool: absent means an empty pool. A file that exists but does not read -- bad bytes,
    unparsable text, an object that carries no `sparks` table -- raises `RecordUnreadable`: the
    record is this pool's own shape, and a reader that guessed at it would park a spark into
    something else. The runner answers it with exit 2 and one `Nothing was run` sentence."""
    path = sparks_path(root)
    jsonio = _shared('jsonio')
    try:
        data = jsonio.read_json_strict(path, 'sparks.json')
    except jsonio.JsonReadError as e:
        raise RecordUnreadable(f'the record does not read ({e}).') from e
    if data is None:
        return {'version': 1, 'sparks': {}}
    if not isinstance(data, dict):
        raise RecordUnreadable('sparks.json is not an object (one pool per file).')
    sparks = data.get('sparks')
    if sparks is None:
        data['sparks'] = {}
    elif not isinstance(sparks, dict):
        raise RecordUnreadable('sparks.json holds no "sparks" table.')
    return data


def write_sparks(root: Path, data: dict) -> None:
    """Land the whole pool: the shared jsonio's atomic landing (temp file, fsync, a replace that
    tolerates a live reader), keys sorted -- the pool's byte habit, the same one the merge driver
    writes the merged record with. The caller holds the pool lock (the writing verbs run under it);
    this is the landing and nothing else."""
    _shared('jsonio').atomic_write_json(sparks_path(root), data, sort_keys=True)
