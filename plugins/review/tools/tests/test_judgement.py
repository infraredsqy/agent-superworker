"""The review plugin's judgement chain: one round, walked branch by branch.

The five questions the drain seam hands this plugin, in the order the implementation asks them --
`none` line, passed round, ceiling, fork grounds, the insert -- with the fork grounds read through
hand-built doors over a temp project (the same two files the engine's doors read, `meta/host.json`
and `meta/routes/<line>.json`, written by hand). No session is ever opened: what is pinned is the
criterion, never the wording.

Before the five stands the switch: this tree's declaration ships it off at the factory, so a code
line that states nothing is never asked at all -- the code-line scenes below state it on at the
line, which is where a real line's own switch word lands. The knob door reads the declaration's own
`default` as the chain's last layer, the way the real resolution chain does: a scene that states
nothing readable for `max_review_rounds` passes an explicit `None`.

How to run (either works):

    python -m unittest discover -s plugins/review/tools/tests -t plugins/review/tools
    python plugins/review/tools/tests/test_judgement.py
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMPL = HERE.parents[1] / 'impl.py'

_SPEC = importlib.util.spec_from_file_location('pf_review_impl_under_test', IMPL)
review = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(review)

#: The dedupe identity this plugin hangs on a node -- its own name, as the landed `inserted_by` reads.
IDENTITY = 'review'

#: The declaration beside the implementation, read once: the knob door's last layer, and the face
#: the factory ships.
DECLARATION = json.loads((HERE.parents[1] / 'plugin.json').read_text(encoding='utf-8'))


class Ctx:
    """A drain context, hand-built: the line, the graph, and the few doors the judgement knocks on.

    `node_id` is the node the settle just closed -- the fact the drain seam names because the
    record's `path` step has not landed yet. Nothing here reads a project behind the scene: the
    grounds files are read under `project` through the same two doors the engine hands a plugin,
    which the tests fill with hand-written bytes. An explicit `None` handed for a knob is the
    chain stating nothing readable for it; anything unstated falls to the declaration's own
    `default`, the chain's last layer.
    """

    def __init__(self, root: Path, cycle: dict, nodes: dict, node_id: str | None = None,
                 knobs: dict | None = None):
        self.project = root
        self.cycle = cycle
        self.dag = {'nodes': nodes}
        self.node_id = node_id
        self.sig = None
        self.target = None
        self.preview = False
        self._knobs = dict(knobs or {})

    def knob(self, name):
        if name in self._knobs:
            return self._knobs[name]
        return DECLARATION['knobs'].get(name, {}).get('default')

    def declaration(self, impl_path):
        return DECLARATION

    def host_capability(self) -> dict:
        path = self.project / '.superworker' / 'meta' / 'host.json'
        try:
            stated = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            stated = {}
        return {'path': path.as_posix(), 'fork': isinstance(stated, dict)
                and stated.get('fork') is True}

    def read_route_session(self, cycle_id: str) -> dict:
        path = self.project / '.superworker' / 'meta' / 'routes' / f'{cycle_id}.json'
        try:
            anchor = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            anchor = {}
        session = anchor.get('session') if isinstance(anchor, dict) else None
        session = session if isinstance(session, str) and session else None
        return {'path': path.as_posix(), 'session': session}

    def nodes_inserted_by(self, identity: str) -> list:
        return sorted(uid for uid, node in self.dag['nodes'].items()
                      if node.get('inserted_by') == identity and node.get('status') == 'todo')

    def spec_path(self, node_id: str) -> str:
        return str(self.project / '.superworker' / 'nodes' / node_id / 'spec.md')


class JudgementCase(unittest.TestCase):
    """A temp project root, a drained code line, and the fork grounds written by hand."""

    WORK = 'work-node'

    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='review-judgement-'))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)

    # ── the scene ────────────────────────────────────────────────────────────

    def grounds(self, fork: bool = True, anchor: bool = True, cycle: str = 'c1') -> None:
        """Write the two machine-local files the grounds live in, either one left out by name."""
        meta = self.root / '.superworker' / 'meta'
        meta.mkdir(parents=True, exist_ok=True)
        (meta / 'host.json').write_text(
            json.dumps({'v': 1, 'host': 'dsh', 'fork': fork}), encoding='utf-8')
        if anchor:
            routes = meta / 'routes'
            routes.mkdir(parents=True, exist_ok=True)
            (routes / f'{cycle}.json').write_text(
                json.dumps({'v': 1, 'session': 'session-route', 'at': '2020-01-01T00:00:00Z'}),
                encoding='utf-8')

    def scene(self, *, policies: dict | None = None, rounds: int = 0,
              closed: str | None = None, open_review: bool = False,
              knobs: dict | None = None, cycle_id: str = 'c1',
              moments: dict | None = None) -> Ctx:
        """The drained line: `rounds` completed review rounds walked, ordinary work just closed.

        Each round leaves its follow-up node behind (walked and delivered), which is the shape a
        real line carries below the ceiling: the review's defects became the line's own work.
        `moments` states a round's `completed_at` by node id; a round left out never completed and
        carries no such cell.
        """
        nodes = {self.WORK: {'status': 'completed', 'title': 'the work'}}
        subgraph = [self.WORK]
        for round_no in range(1, rounds + 1):
            rid = f'review-{round_no}'
            fix = f'fix-{round_no}'
            node = {'status': 'completed', 'inserted_by': IDENTITY,
                    'title': f'Review round {round_no}: cycle {cycle_id}'}
            if moments and rid in moments:
                node['completed_at'] = moments[rid]
            nodes[rid] = node
            nodes[fix] = {'status': 'completed', 'title': f'the follow-up {round_no}'}
            subgraph += [rid, fix]
        if open_review:
            live = 'review-open'
            nodes[live] = {'status': 'todo', 'inserted_by': IDENTITY, 'title': 'an open round'}
            subgraph.append(live)
        cycle = {'id': cycle_id, 'title': f'cycle {cycle_id}',
                 'policies': policies, 'nodes': subgraph,
                 'path': [{'node': self.WORK, 'started_at': None,
                           'ended_at': '2020-01-01T00:00:03Z', 'result': 'completed'}]}
        return Ctx(self.root, cycle, nodes, node_id=closed or self.WORK, knobs=knobs)

    #: The switch stated on at the line: the way a real line opens the door now that the factory
    #: ships it off (`sw config set review_auto on --cycle <line>` writes exactly this cell).
    SWITCH_ON = {'review_auto': 'on'}

    def offer(self, ctx: Ctx):
        return review.offer(ctx)


class TestTheJudgementChain(JudgementCase):

    def test_a_plain_code_line_ships_silent_the_factory_default_is_off(self):
        """This tree ships the switch off at the factory: a code line that states nothing resolves
        the host's one gate to off, so the judgement is never asked and the drain reads as an
        archive -- no review node, no WARNING, the line gone quiet. The gate and the chain it reads
        are the core's (conduct's own suite drives them at every layer); what is pinned here is
        this plugin's own half of that silence, the declaration beside this implementation."""
        self.assertEqual(DECLARATION['enable_knob'], 'review_auto',
                         'the factory cell pinned here is not the live switch')
        cell = DECLARATION['knobs']['review_auto']
        self.assertEqual(cell['kind'], 'switch')
        self.assertEqual(cell['default'], 'off', 'the factory ships the switch on again')

    def test_the_rounds_run_one_after_another_and_a_passed_one_ends_the_job(self):
        """A fresh drain names round 1; the next drain names round 2 and the node it follows. When
        the just-closed node is one of this plugin's own, the work was judged and passed -- the
        drain without a new insert is the archive. (The scenes state a ceiling of 2 so the rounds
        stand below it; at the factory 1 the first round is already the last allowed one, which the
        count case below walks.)"""
        self.grounds()
        first = self.offer(self.scene(policies=self.SWITCH_ON, knobs={'max_review_rounds': 2}))
        self.assertTrue(first, 'a drained line with grounds got no round')
        self.assertEqual(f'Review round 1: cycle c1', first['title'])
        self.assertIn('acceptance review round 1', first['why'])
        one = first['spec_of']('uuid-1')
        self.assertIn('`method: sw-review`', one)
        self.assertIn('sw dag add <title> --cycle c1', one)
        self.assertIn('hand in `completed` **without adding any node**', one)
        # the defect exits: a small localized bug goes to a subagent inside this round, larger
        # defects become nodes the normal close-out dispatches -- and the session keeps its context
        # for the judgement by delegating the bulk reading
        self.assertIn('dispatch a subagent to fix and verify it inside this round', one)
        self.assertIn('do not manually `sw hold` or `sw dispatch`', one)
        self.assertIn('delegate bulk investigation', one)
        # the offer carries no explicit identity: the node's `inserted_by` lands as the plugin's
        # name, which is what the dedupe question reads back
        self.assertNotIn('identity', first)

        second = self.offer(self.scene(rounds=1, policies=self.SWITCH_ON,
                                       knobs={'max_review_rounds': 2}))
        self.assertTrue(second, 'a second drain got no round')
        self.assertEqual('Review round 2: cycle c1', second['title'])
        two = second['spec_of']('uuid-2')
        self.assertIn('node review-1', two)
        self.assertIn('report.md', two)

        # an open round of this identity still blocks the next one (the belt to the suspenders)
        blocked = self.scene(open_review=True, policies=self.SWITCH_ON)
        self.assertIsNone(self.offer(blocked), 'a round was offered while one is still open')

        # and the passed round: the node the settle just closed is one of this plugin's own
        passed = self.scene(rounds=1, closed='review-1', policies=self.SWITCH_ON)
        self.assertIsNone(self.offer(passed), 'a passed round asked for another one')

    def test_the_previous_round_is_the_one_whose_completion_is_latest(self):
        """`previous` is the already-inserted round with the latest `completed_at` -- a round that
        never completed sorts lowest, the subgraph's own order breaking ties -- so the spec names
        the round whose report carries the newest conclusions, not merely the one inserted last."""
        self.grounds()
        made = self.offer(self.scene(
            rounds=3, policies=self.SWITCH_ON, knobs={'max_review_rounds': 'unlimited'},
            moments={'review-1': '2026-03-01T00:00:00Z', 'review-2': '2026-02-01T00:00:00Z'}))
        self.assertTrue(made, 'a drained line with grounds got no round')
        text = made['spec_of']('uuid-1')
        # the subgraph's first round completed last and wins; the last-inserted round carries no
        # moment and sorts lowest
        self.assertIn('node review-1', text)
        self.assertNotIn('node review-2', text)
        self.assertNotIn('node review-3', text)

        # no round carries a moment: the subgraph's own order breaks the tie
        plain = self.offer(self.scene(rounds=2, policies=self.SWITCH_ON,
                                      knobs={'max_review_rounds': 'unlimited'}))
        self.assertIn('node review-2', plain['spec_of']('uuid-2'))

    def test_the_ceiling_is_a_count_at_a_floor_of_one(self):
        """`max_review_rounds` is a count that reads 1 and up (its cell carries `floor: 1`) or the
        one word `unlimited`: the factory 1 (the declaration's own `default`, the chain's last
        layer) runs one round and it is the last allowed one, `unlimited` runs on with every round
        free to add nodes, and a chain that states nothing this declaration spells -- the kind's 0
        included, which the floor took out of the vocabulary -- is no line at all: the drain stays
        silent, no factory fallback invents a line."""
        self.grounds()
        self.assertEqual(DECLARATION['knobs']['max_review_rounds']['kind'], 'count')
        self.assertEqual(DECLARATION['knobs']['max_review_rounds']['default'], 1,
                         'the factory face of the ceiling moved')
        self.assertEqual(DECLARATION['knobs']['max_review_rounds']['floor'], 1,
                         'the ceiling lost its floor')

        # the factory 1, reached by stating nothing: round 1 offered, and it is the last allowed
        factory = self.offer(self.scene(policies=self.SWITCH_ON))
        self.assertTrue(factory, 'the factory 1 did not run the first round')
        self.assertIn('the last allowed round', factory['why'])
        self.assertIn('the ceiling is in force: **1 of 1**', factory['spec_of']('u1'))

        # a stored 0: a count the declaration no longer spells -- the chain itself reads it as
        # never stated (the knob gate), and the judge refuses it either way: silent drain
        spent = self.scene(rounds=0, knobs={'max_review_rounds': 0}, policies=self.SWITCH_ON)
        self.assertIsNone(self.offer(spent), 'the written 0 ran a round')

        # `unlimited`: the round runs on, and the spec says no ceiling is in force
        free = self.scene(rounds=1, knobs={'max_review_rounds': 'unlimited'},
                          policies=self.SWITCH_ON)
        made = self.offer(free)
        self.assertTrue(made, '`unlimited` stopped the rounds')
        self.assertNotIn('last allowed', made['why'])
        text = made['spec_of']('u2')
        self.assertIn('no ceiling is in force', text)
        self.assertNotIn('a ceiling may be in force', text)

        # no readable count anywhere: the drain stays silent, the 0 answer
        for unreadable in (None, 'plenty', 1.5):
            quiet = self.scene(rounds=0, knobs={'max_review_rounds': unreadable},
                               policies=self.SWITCH_ON)
            with self.subTest(unreadable=unreadable):
                self.assertIsNone(self.offer(quiet),
                                  'a chain without a readable count judged anyway')

    def test_the_ceiling_and_the_last_allowed_round(self):
        """A line that has had its last allowed round archives; the round AT the cap is offered, and
        it says so -- in the title, the why, and a completion rule that forbids adding nodes."""
        self.grounds()
        spent = self.scene(rounds=1, knobs={'max_review_rounds': 1},
                           policies=self.SWITCH_ON)
        self.assertIsNone(self.offer(spent), 'the ceiling did not stop the line')

        at_cap = self.scene(rounds=0, knobs={'max_review_rounds': 1},
                            policies=self.SWITCH_ON)
        made = self.offer(at_cap)
        self.assertTrue(made, 'the cap round itself was not offered')
        self.assertIn('the last allowed round', made['why'])
        text = made['spec_of']('uuid-1')
        self.assertIn('may **not add any node**', text)
        self.assertIn('hand in `failed`', text)

    def test_missing_fork_grounds_let_the_line_archive_out_loud(self):
        """The switch stated on at the line -- the only way the door opens now -- and no capability
        file, or no anchor for this line: the plugin raises, so the door prints the one WARNING a
        skip has, and the line archives. The sentence names the piece that is missing."""
        ctx = self.scene(policies=self.SWITCH_ON)
        with self.assertRaises(RuntimeError) as raised:
            self.offer(ctx)
        self.assertIn('host.json', str(raised.exception))

        self.grounds(fork=True, anchor=False)
        ctx = self.scene(policies=self.SWITCH_ON)
        with self.assertRaises(RuntimeError) as raised:
            self.offer(ctx)
        self.assertIn('routes/c1.json', str(raised.exception))

    def test_an_anchor_carrying_the_host_cell_judges_the_same(self):
        """The anchor the other implementation writes may carry a `host` cell beside the session
        (the host it binds the line to). This tree's lenient read takes the session and skips
        unknown cells, so an anchor with the cell and one without answer the grounds the same."""
        self.grounds()
        plain = self.offer(self.scene(policies=self.SWITCH_ON))
        self.assertTrue(plain, 'the plain anchor lost its round')

        routes = self.root / '.superworker' / 'meta' / 'routes'
        (routes / 'c1.json').write_text(
            json.dumps({'v': 1, 'session': 'session-route', 'host': 'dsh',
                        'at': '2020-01-01T00:00:00Z'}), encoding='utf-8')
        carried = self.offer(self.scene(policies=self.SWITCH_ON))
        self.assertTrue(carried, 'the anchor carrying `host` lost its round')
        self.assertEqual(carried['title'], plain['title'])
        self.assertEqual(carried['spec_of']('u1'), plain['spec_of']('u1'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
