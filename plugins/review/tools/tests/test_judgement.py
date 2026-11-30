"""The review plugin's judgement chain: one round, walked branch by branch.

The five questions the drain seam hands this plugin, in the order the implementation asks them --
`none` line, passed round, ceiling, fork grounds, the insert -- with the fork grounds faked at the
file level (`meta/host.json` and `meta/routes/<line>.json` written by hand into a temp project).
No session is ever opened: what is pinned is the criterion, never the wording.

Before the five stands the switch: this tree's declaration ships it off at the factory, so a code
line that states nothing is never asked at all -- the code-line scenes below state it on at the
line, which is where a real line's own switch word lands.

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


class Ctx:
    """A drain context, hand-built: the line, the graph, and the few doors the judgement knocks on.

    `node_id` is the node the settle just closed -- the fact the drain seam names because the
    record's `path` step has not landed yet. Nothing here reads a project behind the scene: the
    grounds files are read under `project`, which the tests fill with hand-written bytes.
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
        return self._knobs.get(name)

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

    def scene(self, *, kind: str | None = None, policies: dict | None = None,
              rounds: int = 0, closed: str | None = None, open_review: bool = False,
              knobs: dict | None = None, cycle_id: str = 'c1') -> Ctx:
        """The drained line: `rounds` completed review rounds walked, ordinary work just closed.

        Each round leaves its follow-up node behind (walked and delivered), which is the shape a
        real line carries below the ceiling: the review's defects became the line's own work.
        """
        nodes = {self.WORK: {'status': 'completed', 'title': 'the work'}}
        subgraph = [self.WORK]
        for round_no in range(1, rounds + 1):
            rid = f'review-{round_no}'
            fix = f'fix-{round_no}'
            nodes[rid] = {'status': 'completed', 'inserted_by': IDENTITY,
                          'title': f'Review round {round_no}: cycle {cycle_id}'}
            nodes[fix] = {'status': 'completed', 'title': f'the follow-up {round_no}'}
            subgraph += [rid, fix]
        if open_review:
            live = 'review-open'
            nodes[live] = {'status': 'todo', 'inserted_by': IDENTITY, 'title': 'an open round'}
            subgraph.append(live)
        cycle = {'id': cycle_id, 'title': f'cycle {cycle_id}', 'kind': kind,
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

    def test_a_none_line_stays_silent_unless_the_line_itself_states_the_switch(self):
        """A pure-execution line gets no review round; the line naming `review_auto: on` in its own
        policies asks for one, and then the ordinary judgement runs."""
        self.grounds()
        silent = self.offer(self.scene(kind='none'))
        self.assertIsNone(silent, 'a none line without its own switch got a round')

        stated = self.scene(kind='none', policies=self.SWITCH_ON)
        made = self.offer(stated)
        self.assertTrue(made, 'a none line that states the switch on got no round')

    def test_a_plain_code_line_ships_silent_the_factory_default_is_off(self):
        """This tree ships the switch off at the factory: a code line that states nothing resolves
        the host's one gate to off, so the judgement is never asked and the drain reads as an
        archive -- no review node, no WARNING, the line gone quiet. The gate and the chain it reads
        are the core's (conduct's own suite drives them at every layer); what is pinned here is
        this plugin's own half of that silence, the declaration beside this implementation."""
        decl = review.declaration()
        self.assertEqual(decl['enable_knob'], 'review_auto',
                         'the factory cell pinned here is not the live switch')
        cell = decl['knobs']['review_auto']
        self.assertEqual(cell['kind'], 'switch')
        self.assertEqual(cell['default'], 'off', 'the factory ships the switch on again')

    def test_the_rounds_run_one_after_another_and_a_passed_one_ends_the_job(self):
        """A fresh drain names round 1; the next drain names round 2 and the node it follows. When
        the just-closed node is one of this plugin's own, the work was judged and passed -- the
        drain without a new insert is the archive."""
        self.grounds()
        first = self.offer(self.scene(policies=self.SWITCH_ON))
        self.assertTrue(first, 'a drained line with grounds got no round')
        self.assertEqual(f'Review round 1: cycle c1', first['title'])
        self.assertIn('acceptance review round 1', first['why'])
        one = first['spec_of']('uuid-1')
        self.assertIn('`method: sw-review`', one)
        self.assertIn('sw dag add <title> --cycle c1', one)
        self.assertIn('hand in `completed` **without adding any node**', one)
        # the offer carries no explicit identity: the node's `inserted_by` lands as the plugin's
        # name, which is what the dedupe question reads back
        self.assertNotIn('identity', first)

        second = self.offer(self.scene(rounds=1, policies=self.SWITCH_ON))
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


if __name__ == '__main__':
    unittest.main(verbosity=2)
