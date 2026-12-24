"""The cross-harness contract: `fixtures/cross-harness/` at the repository root -- the shared
`.superworker/` record schemas, one synthetic sample per record, and the public word list, vendored
byte for byte from the upstream repo -- and this suite pins that vendor to B itself. The analog of
the upstream repo's own `cross-harness-contract` suite, on the records B's writers really leave and
the words B's faces really serve.

Three arms, every invariant asserted, no snapshots:

  1. the fixture agrees with itself -- every vendored sample validates against its schema, and the
     Python checker (this tree's port of the vendor's `check.mjs`, kept beside it) refuses the
     mutations a shape drift would take;
  2. the fixture agrees with B's writers -- the node record (`dag add`), the line record (`cycle
     create` / `start` / the settle path), the handoff ticket (`signal.py`, the writer `handoff.py`
     itself calls), the session note (`tools/shared/session-note.py`), and the issue pool (the
     issue plugin's own tool) all validate against the vendored schemas and carry the record byte
     habits (LF, no trailing newline);
  3. the fixture agrees with B's faces -- `words.json`'s vocabulary is what `sw`'s tables and the
     tools' parsers answer, with B's platform words recorded, and nothing outside them may differ.

Every case builds its own temp project; nothing spawns a session.
"""

from __future__ import annotations

import argparse
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import Base, NODE  # noqa: E402
from harness import (  # noqa: E402
    DAG_MANAGE, PLUGINS_DIR, STATE_MANAGE, TOOLS_DIR, _fresh_module, requires_plugin, run_argv,
    run_dag,
)

__all__ = ['TestTheCrossHarnessContract']

#: The vendored contract, at this repository's root: where a tree whose tool lives under `tools/`
#: keeps a vendor that any external consumer can take whole.
FIXTURES = TOOLS_DIR.parent / 'fixtures' / 'cross-harness'

#: The issue tool behind `plugins/issue`: the pool's own writer, run as the real process.
ISSUE_MANAGE = PLUGINS_DIR / 'issue' / 'tools' / 'issue_manager.py'

#: B's platform words: what this checkout's faces serve beyond the shared list. Recorded here --
#: the tolerance is only as wide as this record, and the case asserts nothing outside it differs.
PLATFORM_VERBS = {'fork-worktree'}                    # the fork-worktree verb
PLATFORM_GROUPS = {'instruction'}                     # the instruction group
PLATFORM_GROUP_WORDS = {'session': {'import'}}        # the one-shot migration word

#: The shared list's own words this tree does not serve (yet) -- the mirror of the platform
#: record above. `hosts` is A's host-discovery verb, `preflight` is A's host-layer door
#: preflight and `roster` is A's host-routing word group: all live in A's host layer, which
#: a plain-shell checkout has no host to serve and never will.
SHARED_WORDS_NOT_SERVED_YET = {'hosts'}               # A's host-discovery verb
SHARED_GROUP_WORDS_NOT_SERVED_YET = {
    'cycle': {'preflight'},                            # A's door preflight step
    'roster': {'list', 'set', 'rm', 'policy'},         # A's host-routing roster group
}

_CHECK = None


def _checker():
    """The vendored folder's Python checker, loaded once for this process."""
    global _CHECK
    if _CHECK is None:
        _CHECK = _fresh_module('cross_harness_check', FIXTURES / 'check.py')
    return _CHECK


def _validate(schema_name, value):
    return _checker().validate(_json_of(FIXTURES / 'schemas' / f'{schema_name}.schema.json'), value)


def _json_of(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _sample_pairs():
    """Every vendored schema paired with its same-named sample -- the pairing `check.mjs`
    walks in its zero-argument mode, so a pair the upstream lands is pinned here the moment
    it is vendored, with no hand-kept table to fall behind; a schema whose sample is missing
    fails the case, which is the folder's own wholeness rule."""
    names = sorted(p.name[:-len('.schema.json')]
                   for p in (FIXTURES / 'schemas').glob('*.schema.json'))
    return tuple((name, name) for name in names)


class TestTheCrossHarnessContract(Base):
    """The vendored record and word contract, pinned to this tree's own writers and faces."""

    # ── arm 1: the fixture agrees with itself ────────────────────────────────

    def test_every_vendored_sample_validates_against_its_schema(self):
        """One synthetic sample per record, each valid against its schema, through the Python
        checker -- the folder is whole, and nothing in it needed Node to be read."""
        for sample_name, schema_name in _sample_pairs():
            sample = _json_of(FIXTURES / 'records' / f'{sample_name}.json')
            self.assertEqual([], _validate(schema_name, sample),
                             f'{sample_name} against {schema_name}')

    def test_the_python_checker_refuses_the_shapes_a_drift_would_take(self):
        """A closed shape's extra key, a word outside the vocabulary, the wrong timestamp shape,
        a constant that moved, and a bound model entry whose effort lost its model are all
        refused -- the checker enforces, it does not wave things through -- and its CLI face
        exits 1 where the `validate()` answer is not empty."""
        node = _json_of(FIXTURES / 'records' / 'node-record.json')
        cycle = _json_of(FIXTURES / 'records' / 'cycle-record.json')
        handoff = _json_of(FIXTURES / 'records' / 'handoff-record.json')
        drifts = (
            ('handoff-record', {**handoff, 'extra': 1}, 'extra'),
            ('node-record', {**node, 'status': 'doing'}, 'doing'),
            ('node-record', {**node, 'created_at': '2026-01-01T00:00:00Z'}, 'created_at'),
            ('cycle-record', {**cycle, 'paused': False}, 'paused'),
            ('cycle-record',
             {**cycle, 'policies': {**cycle['policies'],
                                    'model': {**cycle['policies']['model'],
                                              'dsh': {'effort': 'high'}}}},
             'model'),
        )
        for schema_name, value, marker in drifts:
            problems = _validate(schema_name, value)
            self.assertTrue(problems, f'{schema_name}: the drift was not refused')
            self.assertTrue(any(marker in line for line in problems),
                            f'{schema_name}: no refusal names {marker}: {problems}')
        self.assertEqual([], _validate('handoff-record', handoff))

        schema_path = FIXTURES / 'schemas' / 'handoff-record.schema.json'
        good = run_argv([FIXTURES / 'check.py', schema_path,
                         FIXTURES / 'records' / 'handoff-record.json'], check=False)
        self.assertEqual(0, good.returncode, good.stderr)
        drifted = self.make().root / 'drifted.json'
        drifted.write_text(json.dumps({**handoff, 'extra': 1}), encoding='utf-8')
        bad = run_argv([FIXTURES / 'check.py', schema_path, drifted], check=False)
        self.assertEqual(1, bad.returncode, bad.stdout)

    def test_the_python_checker_tracks_the_vendor_checkers_reading(self):
        """`check.py` is the port of `check.mjs`'s semantics, so the two faces answer one input
        alike: `minItems` bounds an array on its own (an item schema is not required to say it),
        and `enum` / `const` equality is structural -- a reordered object is the same value, key
        order is nothing, arrays stay positional."""
        checker = _checker()
        bounded = {'type': 'array', 'minItems': 2}
        self.assertNotEqual([], checker.validate(bounded, ['one']))
        self.assertEqual([], checker.validate(bounded, ['one', 'two']))
        vocabulary = {'type': 'object', 'enum': [{'a': 1, 'b': 2}]}
        self.assertEqual([], checker.validate(vocabulary, {'b': 2, 'a': 1}))
        self.assertNotEqual([], checker.validate(vocabulary, {'a': 1, 'b': 3}))
        self.assertNotEqual([], checker.validate({'const': {'a': 1}}, {'a': 1, 'extra': 0}))

    # ── arm 2: the fixture agrees with B's writers ───────────────────────────

    def _assert_record_bytes(self, path, label):
        """The record byte habits: LF on every platform, no trailing newline."""
        raw = path.read_bytes()
        self.assertNotIn(b'\r', raw, f'{label}: carries a carriage return')
        self.assertFalse(raw and raw[-1:] == b'\n', f'{label}: ends in a newline')
        return json.loads(raw.decode('utf-8'))

    def test_the_node_record_the_graph_writes_validates(self):
        """`dag add` (the real tool), then `status completed` and `approve`: the record that lands
        in `ideas.json` validates, the optional keys appear only under their own condition, and the
        document keeps the record's byte habits."""
        sb = self.make()
        made = run_dag(sb.root, 'add', 'Contract sample node', '--mode', 'checkpoint',
                       '--weight', 'light')
        uid = made.stdout.splitlines()[0].split(': ', 1)[1].strip()
        run_dag(sb.root, 'status', uid, 'completed')
        run_dag(sb.root, 'approve', uid)
        record = self._assert_record_bytes(sb.root / '.superworker' / 'ideas.json', 'ideas.json')
        record = record['nodes'][uid]
        self.assertEqual([], _validate('node-record', record))
        self.assertEqual('light', record['weight'])          # written only because it was asked for
        self.assertIn('completed_at', record)                # once completed
        self.assertIn('approved_at', record)                 # once approved
        self.assertNotIn('inserted_by', record)              # a person-added node carries none

    def test_the_line_record_the_cycle_writes_validates(self):
        """`cycle create` and `cycle start --parallel`, plus one line's own knob: the entry that
        lands in `state.json` validates, and the optional keys hold by their rule."""
        sb = self.make()
        uid = sb.add_node(NODE, 'Pinned node', mode='auto')
        sb.start_cycle('demo', 'Demo line', nodes=[uid], parallel=2)
        sb.set_policy('demo', 'when_shelved', 'continue')
        line = self._assert_record_bytes(sb.root / '.superworker' / 'state.json', 'state.json')
        line = next(entry for entry in line['cycles'] if entry['id'] == 'demo')
        self.assertEqual([], _validate('cycle-record', line))
        self.assertEqual({'when_shelved': 'continue', 'parallel': 2}, line['policies'])
        self.assertNotIn('paused', line)                     # only written once paused
        self.assertEqual([uid], [entry['id'] for entry in line['holding']],
                         'the start holds exactly the node it pinned')
        self.assertTrue(line['holding'][0]['since'])         # a claim stamps the moment it held

    def test_the_line_record_takes_the_bound_model_entries(self):
        """The vendored line schema takes A's bound model entries: one map under `policies.model`
        can carry both entry spellings side by side -- the older bare route string and the bound
        `{model, effort}` object -- and the record they land in still validates. The bare spelling
        goes through the real word (`config set model`); the bound one is patched onto `state.json`
        here because B's words deliberately cannot write it -- this tree's model knob is a single
        word and the session's model is answered on the spawner side, so a bound selection has no
        writer here (B's tolerant line-record read treats the map as not-written).
        """
        sb = self.make()
        uid = sb.add_node(NODE, 'Bound model node', mode='auto')
        sb.start_cycle('demo', 'Demo line', nodes=[uid])
        sb.set_policy('demo', 'model', 'provider/model')
        line = self._assert_record_bytes(sb.root / '.superworker' / 'state.json', 'state.json')
        line = next(entry for entry in line['cycles'] if entry['id'] == 'demo')
        self.assertEqual('provider/model', line['policies']['model'])
        self.assertEqual([], _validate('cycle-record', line))
        line['policies']['model'] = {'dsh': 'provider/model',
                                     'antigravity': {'model': 'hydrogen', 'effort': 'high'}}
        sb.rewrite_cycle(id='demo', policies=line['policies'])
        line = sb.cycle('demo')          # the forged write is fixture data, read back plainly
        self.assertEqual({'dsh': 'provider/model',
                          'antigravity': {'model': 'hydrogen', 'effort': 'high'}},
                         line['policies']['model'])
        self.assertEqual([], _validate('cycle-record', line))

    def test_the_handoff_ticket_and_its_settle_validate(self):
        """The settle path: the worker's ticket (`signal.py`, the writer `handoff.py` itself calls)
        and the step the settle appends to the line's path both validate against the vendor."""
        sb = self.make()
        uid = sb.add_node(NODE, 'Ticketed node', mode='auto')
        sb.start_cycle('demo', 'Demo line', nodes=[uid])
        sb.write_signal('demo', uid, 'completed', 'the contract sample ticket', {'done': True})
        ticket = self._assert_record_bytes(sb.signal_path('demo', uid), 'handoff ticket')
        self.assertEqual([], _validate('handoff-record', ticket))
        sb.settle(uid, cycle_id='demo')
        line = self._assert_record_bytes(sb.root / '.superworker' / 'state.json', 'state.json')
        line = next(entry for entry in line['cycles'] if entry['id'] == 'demo')
        self.assertEqual([], _validate('cycle-record', line))
        self.assertEqual(1, len(line['path']), 'the settle wrote the step it closed')
        self.assertEqual(uid, line['path'][0]['node'])
        self.assertEqual('completed', line['path'][0]['result'])
        self.assertEqual([], line['holding'], 'a settled node is no longer held')

    def test_the_session_note_the_writer_leaves_validates(self):
        """`tools/shared/session-note.py` -- the one writer every caller of the note shares: the
        file it leaves validates, with the host word this tree writes."""
        sb = self.make()
        uid = sb.add_node(NODE, 'Noted node', mode='auto')
        note = _fresh_module('session_note_contract', TOOLS_DIR / 'shared' / 'session-note.py')
        note.append(sb.root, uid, 'run', 'session-contract-run')
        landed = self._assert_record_bytes(
            sb.root / '.superworker' / 'meta' / 'sessions' / f'{uid}.json', 'session note')
        self.assertEqual([], _validate('session-note', landed))
        self.assertEqual(1, landed['v'])
        self.assertEqual(['session-contract-run'], [e['session'] for e in landed['run']])
        self.assertEqual('dsh', landed['run'][0]['host'])

    @requires_plugin('issue')
    def test_the_issue_pool_the_plugin_writes_validates(self):
        """The issue plugin's own tool, as the real process: the ledger document and the one record
        inside it both validate against the vendor."""
        sb = self.make()
        run_argv([ISSUE_MANAGE, 'add', '--id', 'probe-1', '--title', 'Probe', '--module', 'probe'],
                 cwd=sb.root)
        ledger = self._assert_record_bytes(sb.root / '.superworker' / 'issues' / 'issues.json',
                                           'issues.json')
        self.assertEqual([], _validate('issue-ledger', ledger))
        self.assertEqual([], _validate('issue-record', ledger['issues']['probe-1']))

    # ── arm 3: the fixture agrees with B's faces ─────────────────────────────

    def test_the_words_list_agrees_with_the_faces_sw_serves(self):
        """`words.json` against what `sw`'s tables and the tools' own parsers answer: the verbs,
        the groups and their verbs, the self verbs, the help words. B's platform words are recorded
        in this module, and nothing outside that record may differ; the groups' listing order is
        each face's own, so a group is pinned as the vocabulary it serves.

        The list's `prog` cell is the contract's product word (`superworker`); the command face
        this checkout serves is `sw` -- the help's own first line -- a per-harness face outside
        the shared vocabulary the list pins.
        """
        words = _json_of(FIXTURES / 'words.json')
        self.assertEqual('superworker', words['prog'])
        sw = _fresh_module('sw_words_probe', TOOLS_DIR / 'bin' / 'sw.py')
        self.assertTrue(sw._USAGE_SHAPE.startswith('sw --'),
                        'the checkout faces as `sw` at its own help')

        self.assertEqual([row[0] for row in sw.SELF_VERBS], words['self_verbs'])
        self.assertEqual(list(sw.HELP_WORDS), words['help_words'])

        verbs = [row[0] for row in sw.FORWARD_VERBS]
        self.assertEqual([v for v in verbs if v not in PLATFORM_VERBS],
                         [v for v in words['verbs'] if v not in SHARED_WORDS_NOT_SERVED_YET],
                         'the shared verbs, in the order both tables carry them')
        self.assertEqual(PLATFORM_VERBS, set(verbs) - set(words['verbs']),
                         'a verb outside the shared list must be a recorded platform word')
        self.assertEqual(SHARED_WORDS_NOT_SERVED_YET, set(words['verbs']) - set(verbs),
                         'a shared verb this tree does not serve must be recorded as pending')

        state = _fresh_module('state_words_probe', STATE_MANAGE)
        served = {}
        for verb, sub in state._ROUTES:
            if sub:
                served.setdefault(verb, []).append(sub)
        dag_parser = _fresh_module('dag_words_probe', DAG_MANAGE)._build_parser()
        action = next(a for a in dag_parser._actions if isinstance(a, argparse._SubParsersAction))
        served['dag'] = list(action.choices)

        groups = [row[0] for row in sw.FORWARD_GROUPS]
        self.assertEqual([g for g in groups if g not in PLATFORM_GROUPS],
                         [g for g in words['groups'] if g in served],
                         'the shared groups this tree serves, in the order both tables carry')
        self.assertEqual(PLATFORM_GROUPS, set(groups) - set(words['groups']),
                         'a group outside the shared list must be a recorded platform word')

        for group, shared in words['groups'].items():
            extra = PLATFORM_GROUP_WORDS.get(group, set())
            pending = SHARED_GROUP_WORDS_NOT_SERVED_YET.get(group, set())
            answered = served.get(group, [])
            self.assertEqual(set(answered) - extra, set(shared) - pending, f'group {group}')
            self.assertEqual(extra, set(answered) - set(shared),
                             f'group {group}: a word outside the shared list must be recorded')
            self.assertEqual(pending, set(shared) - set(answered),
                             f'group {group}: a shared word this tree does not serve must be '
                             f'recorded as pending')
        for group in set(served) - set(words['groups']):
            self.assertIn(group, PLATFORM_GROUPS, f'unrecorded group served: {group}')

    def test_the_roster_group_is_pinned_pending_and_unserved(self):
        """A's host-routing word group rides in `words.json` exactly as the vendor ships it, and
        is recorded as pending: this tree serves none of its words, and `sw roster` is no word
        here -- the group lives in A's host layer, which a plain-shell checkout has no host for."""
        words = _json_of(FIXTURES / 'words.json')
        self.assertEqual(['list', 'set', 'rm', 'policy'], words['groups']['roster'],
                         'the roster group, in the order the vendor lists it')
        self.assertEqual({'list', 'set', 'rm', 'policy'},
                         SHARED_GROUP_WORDS_NOT_SERVED_YET['roster'],
                         'the pending record is the group tolerance, not the top-level one')
        sw = _fresh_module('sw_roster_probe', TOOLS_DIR / 'bin' / 'sw.py')
        self.assertNotIn('roster', [row[0] for row in sw.FORWARD_GROUPS])
        refused = run_argv([TOOLS_DIR / 'bin' / 'sw.py', 'roster', 'list'], check=False)
        self.assertEqual(2, refused.returncode)
        self.assertIn('does not recognize', refused.stderr)


if __name__ == '__main__':
    unittest.main()
