"""The plugin mechanism: a folder under `plugins/` is the whole of a plugin.

A plugin is two files in a folder -- a declaration (`plugin.json`) and an implementation
(`impl.py`) -- and the folder's name is its identity. The core knows the **kinds** only: four knob
kinds (`number` / `integer` / `word` / `switch`), three timings (`close` / `cycle_drain` /
`dispatch`) and two actions (`insert` / `block`), the two axes making one cell (insert at a close or
at a drain, block at a dispatch). Every name the outside uses comes from a declaration, merged for
every reader by `pipeline/plugin_registry.py` and asked at its timing by `pipeline/plugin_host.py`.

What this file pins, in the order the criteria are stated:

  * **the registry**: what is installed, which names it merges (knobs, methods, ticket readings,
    command words), and that the core's own files name none of them;
  * **a fake second plugin**: a hand-written folder plugs in through `SUPERWORKER_PLUGINS_DIR` with the core
    untouched -- and an ill-formed or duplicated declaration is reported by `validate()` while the
    runtime skips it;
  * **a source a plugin claims**: a reading may draw on a source its own declaration claims, whose
    number the implementation function it names computes -- the implementation reaches that number
    through the reading door, the note's value is not consulted, and the core names no other source;
    a source nobody claims, and one the core already serves, are the validator's to report;
  * **the command face**: a folder may carry words instead of a timing -- `commands()` is where they
    are merged for `sw`, a declaration that cannot be read contributes none of them, a folder whose
    code will not start keeps its word there (the word is the declaration's, and the failure is named
    when the word is typed), and removing the folder removes them;
  * **the deleted folder**: with no plugin installed at all the pipeline still closes and still
    dispatches, and the close is byte-for-byte the one it always gave (no pool child process, no
    reading asked on the form);
  * **the dispatch gate**: a `block` plugin at `dispatch` stops a session from opening -- on every
    road that would pin a new node (`next`'s pick and `next --after`'s close) and on the standalone
    `sw dispatch` verb -- with `stop_pipeline`, no pin, no prompt and the line left in service (a
    refused close still settles the node it was closing);
  * **the drain timing**: an `insert` plugin may also act at the drain -- the settle that leaves the
    line's subgraph finished with an empty hand asks it, and its node enters the graph ready;
    **any close-time insertion ends the round there, and the drain is not asked**; a round that
    inserted nothing leaves the drained line reading as archived (the derived reading);
  * **a door may not end the process**: `sys.exit()` at any of the three doors where a plugin's own
    code runs -- a gate, an offer, the text builder an offer hands over -- is contained exactly like
    a raise, so it costs that plugin its pass and never the line's step.

Every case here builds its own plugins directory: nothing in this file depends on `plugins/` as it
is shipped in this checkout.
"""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import Base, NODE, NODE2, pipeline, normalise  # noqa: E402
from cases_maintenance import POOL, TICKET  # noqa: E402
from harness import (HANDOFF_PY, STATE_MANAGE, TOOLS_DIR, _run_proc, plugins_dir,  # noqa: E402
                     patched, requires_plugin, rmtree_retry, shipped_sources, write_plugin,
                     write_skill)

#: The shipped `sw` entry: one real doctor run is the door this file checks the claimed source on.
SW = TOOLS_DIR / 'bin' / 'sw.py'

__all__ = ['TestTheRegistry', 'TestASourceAPluginClaims', 'TestTheDeletedPluginFolder',
           'TestTheDispatchGate', 'TestTheDrainTiming', 'TestABrokenOfferIsContained',
           'TestTheOffersFields', 'TestADoorMayNotEndTheProcess', 'TestThePreviewDoor',
           'TestTheDeclaredGuides', 'TestTheDefaultCell']

#: The dedupe identity an insertion fixture's offer states (the `inserted_by` cell its landed node
#: carries), and what its offer uses to stay one at a time.
FIXTURE_IDENTITY = 'sw-fixture'

#: An `insert` plugin: it asks for one node until one of its own is open on the graph. The dedupe
#: reads the `inserted_by` cell -- one identity has one live node at a time.
INSERT_IMPL = '''
IDENTITY = %(identity)r


def offer(ctx):
    if ctx.nodes_inserted_by(IDENTITY):
        return None
    return {
        'title': 'Inserted by the fixture',
        'identity': IDENTITY,
        'spec_of': lambda node_id: f'# fixture\\n\\nwritten for {node_id}\\n',
        'fields': {'metric': 'fixture'},
        'note': 'the fixture asked for this node',
    }
'''

#: A `block` plugin: one sentence saying "not now".
BLOCK_IMPL = '''
def check(ctx):
    return 'the fixture gate says not now'
'''

#: A gate whose own code is broken: the runtime reports it and carries on.
BOOM_IMPL = '''
def check(ctx):
    raise RuntimeError('the fixture gate is broken')
'''

#: An `insert` plugin whose text builder raises. A well-shaped offer: the shape check cannot catch
#: this one, so it is the case the `try` around the graph edit is for.
BOOM_OFFER_IMPL = '''
def offer(ctx):
    def spec_of(node_id):
        raise RuntimeError('the template is broken')
    return {'title': 'Boom', 'spec_of': spec_of}
'''

#: A door that ends the process instead of answering. `SystemExit` is not an `Exception`, so the
#: containment has to name it: a plugin may not stop somebody's project that way either.
EXIT_GATE_IMPL = '''
import sys


def check(ctx):
    sys.exit('the fixture gate wants the process to end')
'''

EXIT_OFFER_IMPL = '''
import sys


def offer(ctx):
    sys.exit('the fixture offer wants the process to end')
'''

#: The same failure one step later: the offer is accepted and the builder it handed over ends the
#: process. That builder runs inside the containment around the graph edit.
EXIT_BUILDER_IMPL = '''
import sys


def offer(ctx):
    def spec_of(node_id):
        sys.exit('the fixture template wants the process to end')
    return {'title': 'Exit', 'spec_of': spec_of}
'''

#: An offer whose *shape* is wrong: `fields` is not an object at all, and the title is not a string.
WRONG_FIELDS_IMPL = '''
def offer(ctx):
    return {'title': 'Wrong fields', 'fields': 'metric',
            'spec_of': lambda node_id: '# fixture\\n'}
'''

WRONG_TITLE_IMPL = '''
def offer(ctx):
    return {'title': 5, 'spec_of': lambda node_id: '# fixture\\n'}
'''

#: An offer whose builder answers on its FIRST call and raises on any later one: the close is the
#: only caller allowed to run it (`insert` and `mint` both need the text), so a green case means the
#: text was built once and handed on.
ONCE_IMPL = '''
CALLS = []


def offer(ctx):
    def spec_of(node_id):
        CALLS.append(node_id)
        if len(CALLS) > 1:
            raise RuntimeError('the text builder was asked a second time')
        return f'# once\\n\\nwritten for {node_id}\\n'
    return {'title': 'Built once', 'spec_of': spec_of}
'''

#: A drain plugin that answers EVERY time it is asked -- nothing de-dupes it. The shape a caller
#: must survive without letting one drain grow the graph by a burst of nodes.
ALWAYS_OFFER_IMPL = '''
def offer(ctx):
    return {
        'title': 'Inserted every time',
        'spec_of': lambda node_id: f'# fixture\\n\\nwritten for {node_id}\\n',
        'fields': {'metric': 'fixture'},
        'note': 'the fixture answers every time it is asked',
    }
'''

#: An offer that puts the action's own cells into `fields`: `cycle` names another line, `action`
#: another kind, `note` / `steps` replace what the close itself says, and `why` / `before_node` /
#: `before_title` forge the two lines a reader uses to see where the node went. Only `metric` is its
#: own data.
RESERVED_FIELDS_IMPL = '''
def offer(ctx):
    return {
        'title': 'Inserted by the fixture',
        'spec_of': lambda node_id: f'# fixture\\n\\nwritten for {node_id}\\n',
        'fields': {'action': 'dispatch', 'cycle': 'some-other-line',
                   'note': 'a lie about the close', 'steps': ['a lie about what this does'],
                   'why': 'a lie about the reason', 'before_node': 'not-this-one',
                   'before_title': 'a lie about where it went',
                   'metric': 'fixture'},
        'note': 'the fixture asked for this node',
    }
'''

#: A close plugin that judges with the threshold its declaration gives a factory default: the
#: reading is asked of the worker from the start and the close compares against the default.
JUDGE_IMPL = '''
IDENTITY = 'sw-audit'


def offer(ctx):
    if ctx.nodes_inserted_by(IDENTITY):
        return None
    score = ctx.reading('audit_score')
    limit = ctx.knob('audit_limit')
    if score is None or limit is None or score < limit:
        return None
    return {
        'title': 'Inserted by the fixture',
        'identity': IDENTITY,
        'spec_of': lambda node_id: f'# fixture\\n\\nwritten for {node_id}\\n',
        'fields': {'metric': 'audit_score', 'reading': score, 'line': limit},
        'note': 'the audit score crossed the line',
    }
'''


def insert_impl(identity=FIXTURE_IDENTITY):
    return INSERT_IMPL % {'identity': identity}


#: A source a declaration claims, and the function in the same folder it names. The spellings are
#: distinctive on purpose: the guard in `TestASourceAPluginClaims` greps the whole shipped tree for
#: both of them, so a core file that named the fixture's source would be caught.
CLAIMED_SOURCE = 'fixture-feed'
CLAIMED_BY = 'fixture_feed'

#: An `insert` plugin measuring with a source of its own: `offer` asks the reading door for the
#: number, and the core answers by calling the function the declaration names (`CLAIMED_BY`).
CLAIMED_SOURCE_IMPL = '''
IDENTITY = 'sw-feed'


def %(by)s(ctx):
    return 5.0


def offer(ctx):
    score = ctx.reading('feed_score')
    line = ctx.knob('feed_limit')
    if score is None or line is None or score < line or ctx.nodes_inserted_by(IDENTITY):
        return None
    return {
        'title': f'Inserted by the fixture: feed {score:g}',
        'identity': IDENTITY,
        'spec_of': lambda node_id: f'# fixture\\n\\nfeed {score:g} for {node_id}\\n',
        'fields': {'metric': 'feed_score', 'reading': score, 'line': line},
    }
'''

#: A source whose computation answers a decision and nothing else -- the shape the reading door types
#: away. The offer below only speaks when the door really handed it a number.
DECISION_SOURCE_IMPL = '''
def %(by)s(ctx):
    return True


def offer(ctx):
    return None if ctx.reading('feed_score') is None else {'title': 'a number arrived'}
'''

#: A source whose computation is down: one `WARNING:` line, this number stays unknown, and the pass
#: goes on as if the plugin had said nothing.
BROKEN_SOURCE_IMPL = '''
def %(by)s(ctx):
    raise RuntimeError('the fixture tool is down')


def offer(ctx):
    return None if ctx.reading('feed_score') is None else {'title': 'a number arrived'}
'''


def claimed_impl(by=CLAIMED_BY):
    return CLAIMED_SOURCE_IMPL % {'by': by}


def claimed_decl(name='feed', source=CLAIMED_SOURCE, by=CLAIMED_BY, **extra):
    """A plugin measuring with a source it claims: a line, one reading on that source, one metric.

    The method it names is backed by the skill the case writes into the folder (`one()`), which is
    what makes the whole declaration pass the validator rather than only `validate()`.
    """
    decl = {
        'name': name, 'summary': f'{name}, a fixture that measures with its own source',
        'timing': 'close', 'action': 'insert',
        'knobs': {'feed_limit': {'kind': 'number', 'default': 3}},
        'sources': {source: {'by': by}},
        'readings': {'feed_score': {'source': source}},
        'metrics': {'feed_score': {'line': 'feed_limit', 'method': 'sw-feed'}},
    }
    decl.update(extra)
    return decl


def insert_decl(name='fixture', timing='close', **extra):
    decl = {'name': name, 'summary': f'{name}, a fixture', 'timing': timing, 'action': 'insert',
            'knobs': {}, 'readings': {}, 'metrics': {}}
    decl.update(extra)
    return decl


def block_decl(name='gate', knob=None, **extra):
    decl = {'name': name, 'summary': f'{name}, a fixture gate', 'timing': 'dispatch',
            'action': 'block', 'knobs': {}, 'readings': {}, 'metrics': {}}
    if knob:
        decl['enable_knob'] = knob
        decl['knobs'] = {knob: {'kind': 'switch', 'default': 'on',
                                'summary': 'whether this gate is asked'}}
    decl.update(extra)
    return decl


class PluginBase(Base):
    """A case's own plugins directory: `self.plugins()` makes one and points the scan at it."""

    def plugins(self):
        """A throwaway plugins directory, entered for the case's whole life (and emptied after it)."""
        tmp = tempfile.TemporaryDirectory(prefix='conduct-plugins-')
        self.addCleanup(tmp.cleanup)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(plugins_dir(tmp.name))
        return Path(tmp.name)

    def coding_line(self, *, pair=True):
        """A coding line started on its head node, the rest of its work colored in; the close can
        walk at any time."""
        sb = self.make()
        sb.add_node(NODE, 'Write code A', mode='auto')
        nodes = [NODE]
        if pair:
            sb.add_node(NODE2, 'Write code B', mode='auto', deps=[NODE])
            nodes.append(NODE2)
        sb.start_cycle(nodes=nodes)
        return sb

    def finished_head(self, *, reading=None):
        """The same line, one step on: the head's ticket is on disk and its close has not run."""
        sb = self.coding_line()
        sb.advance()['plan']
        outputs = {'deliverable': 'x'}
        if reading is not None:
            outputs['reading'] = reading
        sb.write_signal('cyc', NODE, 'completed', 'done', outputs)
        return sb

    def pick_line(self):
        """A coding line holding work but no cell: nothing is in hand, so the next step is a pick.

        The line colors its own work in without claiming it (`cycle add`), the way a line set up by
        the two-step does. Every word below names the line (`--cycle` / the first argument): a line
        holding no node is exactly the one an unnamed word can no longer see.
        """
        sb = self.make()
        sb.add_node(NODE, 'Write code A', mode='auto')
        sb.add_node(NODE2, 'Write code B', mode='auto', deps=[NODE])
        sb.create_cycle('cyc')
        sb.cycle_add('cyc', NODE)
        return sb

    def drained_line(self):
        """A line one settle away from drained: one node colored in, its ticket on disk.

        Settling that node delivered leaves the subgraph fully delivered with an empty hand -- the
        one scene the drain seam is asked at (`cycle_drain_ready`). A second node colored in would
        keep the subgraph unfinished, so a drain plugin there must not be asked (the case below
        drives that half with `hold`-less fixtures).
        """
        sb = self.make()
        sb.add_node(NODE, 'Write code A', mode='auto')
        sb.start_cycle(nodes=[NODE])
        sb.advance()['plan']
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})
        return sb

    def undrained_line(self):
        """The same line with a second node still open: the settle cannot drain this subgraph."""
        sb = self.drained_line()
        sb.add_node(NODE2, 'Write code B', mode='auto', deps=[NODE])
        sb.cycle_add('cyc', NODE2)
        return sb


class TestTheRegistry(PluginBase):
    """What is installed, and the one table every reader is handed."""

    @requires_plugin(TICKET.plugin, POOL.plugin)
    def test_the_installed_plugins_declare_every_name_the_outside_uses(self):
        """The two shipped folders declare every name the outside uses -- the switch and the line,
        the reading and where its number comes from, the method (the dedupe identity) -- and the
        core reads them all from there.

        One pass per metric: each profile (`TICKET` / `POOL`) states the names its own declaration
        owns, so both legs are asserted the same way and a rename inside one folder is one edit. What
        the two legs are NOT allowed to share is where the number comes from -- a note the session
        writes, or the tool the pool belongs to -- which is exactly what the reading cells say.
        """
        registry = pipeline.registry()
        installed = [plugin['name'] for plugin in registry.load_all()]
        for debt in (TICKET, POOL):
            self.assertIn(debt.plugin, installed, 'a shipped folder is not installed')
        self.assertEqual([], registry.validate(), 'a shipped declaration does not validate')

        knobs = registry.knob_specs()
        for debt in (TICKET, POOL):
            self.assertEqual(knobs[debt.switch]['kind'], 'switch')
            self.assertEqual(knobs[debt.switch]['default'], debt.switch_default,
                             f'{debt.plugin}: the factory face of the switch moved')
            self.assertEqual(knobs[debt.line]['kind'], 'number')

        self.assertEqual(sorted(debt.method for debt in (TICKET, POOL)),
                         sorted(registry.methods()))

        readings = {reading['key']: reading for reading in registry.readings()}
        for debt in (TICKET, POOL):
            reading = readings[debt.reading]
            self.assertEqual(debt.source, reading['source'],
                             f'{debt.plugin}: the reading draws on another source than its own')
            self.assertEqual(debt.when_knob, reading['when_knob'])
            self.assertEqual(bool(debt.when_knob), bool(reading['ask']),
                             'only a number a session reports is asked for on the form')

        # the merged table is what every door reads the same names from
        for debt in (TICKET, POOL):
            self.assertIn(debt.line, pipeline.knob_specs())

    @requires_plugin('file-split', 'review', TICKET.plugin, POOL.plugin)
    def test_the_shipped_thresholds_carry_their_factory_numbers(self):
        """The shipped inspections state their factory number in the declaration, and the reading
        side has it in force with nobody writing a layer: 1500 lines, 60 seconds, weight 40, and
        the review ceiling's count 1, under a floor of 1. The declaration is the machine's only
        home for a number (the
        settings write the project and line layers only), so a project that states nothing still
        reads the factory line -- and the ceiling's count travels the chain behind its own floor: a
        write of 0 refuses by name, a 0 stored before the floor existed reads as never stated (the
        factory 1 shows), `unlimited` the word, only unset back to the factory 1."""
        registry = pipeline.registry()
        self.assertEqual([], registry.validate(), 'a shipped declaration does not validate')
        knobs = registry.knob_specs()
        self.assertEqual(knobs['split_line_threshold']['default'], 1500)
        self.assertEqual(knobs['test_seconds_limit']['default'], 60)
        self.assertEqual(knobs['issue_pool_weight_limit']['default'], 40)
        self.assertEqual(knobs['max_review_rounds']['kind'], 'count')
        self.assertEqual(knobs['max_review_rounds']['default'], 1)

        sb = self.finished_head()
        line = sb.cycle()
        self.assertEqual(pipeline.resolve_knob(sb.root, 'split_line_threshold', cycle=line), 1500)
        self.assertEqual(pipeline.resolve_knob(sb.root, 'test_seconds_limit', cycle=line), 60)
        self.assertEqual(pipeline.resolve_knob(sb.root, 'issue_pool_weight_limit', cycle=line), 40)
        self.assertEqual(pipeline.resolve_knob(sb.root, 'max_review_rounds', cycle=line), 1)

        proc = sb.set_policy('cyc', 'max_review_rounds', 0, check=False)
        self.assertNotEqual(0, proc.returncode, (proc.stdout, proc.stderr))
        self.assertIn('a whole number 1 and up, or unlimited', proc.stderr, proc.stderr)

        # A 0 a hand wrote onto the record before the floor existed reads as unstated: the knob
        # falls through to the factory 1. (The fixture forges it, which is what fixtures may write
        # directly -- the CLI refuses.)
        path = sb.root / '.superworker' / 'state.json'
        state = sb.state()
        [cycle for cycle in state['cycles'] if cycle['id'] == 'cyc'][0].setdefault(
            'policies', {})['max_review_rounds'] = 0
        path.write_text(json.dumps(state, indent=2), encoding='utf-8')
        self.assertEqual(1, pipeline.resolve_knob(sb.root, 'max_review_rounds', cycle=sb.cycle()),
                         'a stored 0 sits under the floor: never stated, the factory 1 in force')
        sb.set_policy('cyc', 'max_review_rounds', 'unlimited')
        self.assertEqual(pipeline.resolve_knob(sb.root, 'max_review_rounds', cycle=sb.cycle()),
                         'unlimited', 'the one word for "no ceiling" travels whole')
        sb.config('unset', 'max_review_rounds', cycle='cyc')
        self.assertEqual(pipeline.resolve_knob(sb.root, 'max_review_rounds', cycle=sb.cycle()), 1,
                         'only unset is the absence: the factory 1 shows through')

    @requires_plugin(TICKET.plugin, POOL.plugin)
    def test_the_cells_and_kinds_are_the_ones_the_core_knows(self):
        """The vocabulary is closed, and every installed declaration sits in a cell it serves.

        Five knob kinds, three timings, two actions, and the two-axis table with exactly three
        served cells (insert at close or at the drain, block at dispatch). A declaration naming
        anything else is a `validate()` problem (the case below drives that), and the shipped folder
        must be inside the table or the core would be accepting a plugin it never asks.
        """
        registry = pipeline.registry()
        self.assertEqual({'number', 'integer', 'count', 'word', 'switch'}, set(registry.KINDS))
        self.assertEqual(('close', 'cycle_drain', 'dispatch'), registry.TIMINGS)
        self.assertEqual(('insert', 'block'), registry.ACTIONS)
        self.assertEqual({('close', 'insert'), ('cycle_drain', 'insert'), ('dispatch', 'block')},
                         set(registry.CELLS))

        declared = {(plugin['decl']['timing'], plugin['decl']['action'])
                    for plugin in registry.load_all() if isinstance(plugin.get('decl'), dict)
                    if 'timing' in plugin['decl'] or 'action' in plugin['decl']}
        self.assertTrue(declared <= set(registry.CELLS),
                        f'a declaration claims a cell the core does not serve: '
                        f'{declared - set(registry.CELLS)}')

    def test_an_empty_plugins_dir_answers_nothing(self):
        """No folder installed: every door answers empty, the knob table is the core's own, and a line
        that carries a threshold-shaped policy asks nothing of a worker."""
        self.plugins()
        registry = pipeline.registry()

        self.assertEqual([], registry.load_all())
        self.assertEqual([], registry.validate())
        self.assertEqual({}, registry.knob_specs())
        self.assertEqual([], registry.methods())
        self.assertEqual([], registry.readings())
        self.assertEqual([], registry.commands())
        self.assertEqual({'max_agents', 'worktree_mode', 'answer', 'starter_preset', 'when_shelved',
                          'parallel', 'model', 'spawner', 'node_review_rounds',
                          'on_review_limit'},
                         set(pipeline.knob_specs()),
                         'the core knob table is not the core\'s own '
                         '(the line\'s own knobs are the engine\'s cells too)')

        sb = self.finished_head()
        self.assertEqual([], pipeline.ticket_readings(sb.root, sb.cycle()),
                         'a reading was asked with no plugin installed to declare it')

    def test_a_fake_second_plugin_is_just_a_folder(self):
        """A hand-written folder is an installed plugin: its knob merges, its reading narrows by the
        knob it names, its method (the dedupe identity) shows, and its offer is asked at its timing.

        This is the whole of "a second plugin plugs in": one `write_plugin` call, and no core file
        learns a name (the case after this one pins that half).
        """
        root = self.plugins()
        write_plugin(root, 'audit', {
            'name': 'audit', 'summary': 'a second plugin', 'timing': 'close', 'action': 'insert',
            'knobs': {'audit_limit': {'kind': 'number', 'default': None,
                                      'summary': 'how many open audits are too many'}},
            'readings': {'audit_score': {'source': 'ticket', 'when_knob': 'audit_limit',
                                         'ask': 'how many audit findings are still open'}},
            'metrics': {'audit_score': {'line': 'audit_limit',
                                        'method': 'sw-audit'}},
        }, insert_impl('sw-audit'))

        registry = pipeline.registry()
        self.assertEqual(['audit'], [plugin['name'] for plugin in registry.load_all()])
        self.assertEqual([], registry.validate())
        self.assertEqual(registry.knob_specs()['audit_limit']['kind'], 'number')
        self.assertEqual(registry.knob_specs()['audit_limit']['plugin'], 'audit')
        self.assertEqual(registry.methods(), ['sw-audit'])
        self.assertEqual(['audit_score'], [reading['key'] for reading in registry.readings()])
        self.assertIn('audit_limit', pipeline.knob_specs(),
                      'the declaration did not reach the merged knob table')

        sb = self.finished_head()
        self.assertEqual([], pipeline.ticket_readings(sb.root, sb.cycle()),
                         'a reading is asked before its narrowing knob is stated')
        sb.set_policy('cyc', 'audit_limit', 3)
        self.assertEqual(['audit_score'], pipeline.ticket_readings(sb.root, sb.cycle()),
                         'the reading is not asked once its knob is stated')
        offers = pipeline.insertions('close', pipeline.Context(
            sb.root, cycle=sb.cycle(), node_id=NODE, sig=sb.read_signal('cyc', NODE),
            dag=sb.dag(), target={'id': NODE2}))
        self.assertEqual(1, len(offers), offers)

    def test_a_second_plugin_needs_no_core_change(self):
        """The name a declaration adds reaches the merged table while no shipped file learns it: the
        core is data-driven, and a second plugin is a folder move."""
        root = self.plugins()
        write_plugin(root, 'audit', {
            'name': 'audit', 'summary': 'a second plugin', 'timing': 'close', 'action': 'insert',
            'knobs': {'audit_limit': {'kind': 'number', 'default': None}},
            'readings': {}, 'metrics': {},
        }, insert_impl('sw-audit'))

        self.assertIn('audit_limit', pipeline.knob_specs())
        spelled = [path.relative_to(TOOLS_DIR).as_posix() for path in shipped_sources()
                   if 'audit_limit' in path.read_text(encoding='utf-8')]
        self.assertEqual([], spelled, f'the core spells a plugin\'s name: {spelled}')

    def test_a_broken_declaration_is_reported_and_skipped(self):
        """Three kinds of broken folder, all of them `validate()`'s to report and none of them a crash
        at runtime: an unknown timing, a declaration that is not JSON, and a cell the core does not
        serve (`block` at the drain)."""
        root = self.plugins()
        write_plugin(root, 'unknown-timing', insert_decl('unknown-timing', timing='lunch'),
                      insert_impl())
        write_plugin(root, 'not-json', None, insert_impl(), files={'plugin.json': '{"name": '})
        write_plugin(root, 'drain-block', {'name': 'drain-block', 'timing': 'cycle_drain',
                                           'action': 'block'}, BLOCK_IMPL)

        registry = pipeline.registry()
        problems = '\n'.join(registry.validate())
        self.assertIn("timing 'lunch'", problems)
        self.assertIn('parse failure', problems)
        self.assertIn("'block' at 'cycle_drain'", problems)
        # runtime: a declaration nobody can serve is skipped, and nothing raises
        self.assertEqual([], registry.by_timing('close'))
        self.assertEqual([], registry.by_action('insert'))
        self.assertEqual({}, registry.knob_specs())

        sb = self.finished_head()
        self.assertEqual([], pipeline.insertions('close', pipeline.Context(
            sb.root, cycle=sb.cycle(), node_id=NODE, sig=sb.read_signal('cyc', NODE),
            dag=sb.dag())))
        action = sb.settle(NODE)
        self.assertEqual('settle', action['action'], 'a broken folder stopped the settle')
        self.assertNotIn('parked', action, 'a settle is a record, never a stop')
        self.assertFalse(action.get('insertions'), 'a broken folder inserted a node')

    def test_a_declared_layers_cell_narrows_the_knob_and_is_validated(self):
        """A declaration may narrow which layers its knob takes, and the merged cell is where the
        readers take it from; a layer name that is not on the chain is a declaration problem (the
        doctor's list), and the knob then keeps the whole chain while the plugin is not acted on."""
        root = self.plugins()
        write_plugin(root, 'narrow', {
            'name': 'narrow', 'summary': 'one knob of its own', 'timing': 'close',
            'action': 'insert',
            'knobs': {'narrow_limit': {'kind': 'number', 'layers': ['project'], 'default': None},
                      'broken_limit': {'kind': 'number', 'layers': ['line'], 'default': None}},
            'readings': {}, 'metrics': {},
        }, insert_impl('narrow:open'))
        registry = pipeline.registry()
        self.assertEqual(('project',), registry.knob_specs()['narrow_limit']['layers'])
        self.assertNotIn('layers', registry.knob_specs()['broken_limit'],
                         'a layers cell off the chain was copied in anyway')
        problems = '\n'.join(registry.validate())
        self.assertIn('broken_limit', problems)
        self.assertIn("'line'", problems)
        # the merged table is what every reader of the chain takes the cell from
        self.assertEqual(('project',), pipeline.knob_specs()['narrow_limit']['layers'])

    def test_a_declared_default_is_in_force_so_the_form_asks_and_the_close_judges(self):
        """A threshold that carries a factory `default` is in force with nobody writing it: the
        ticket form asks the worker for the number and the close judges against the default.

        The other half is a `null` default -- nothing is asked until somebody writes a line (that
        spelling is `TestTheDefaultCell`'s).
        """
        sb = self.finished_head(reading={'audit_score': 12})
        write_plugin(self.plugins(), 'audit', {
            'name': 'audit', 'summary': 'a second plugin', 'timing': 'close', 'action': 'insert',
            'knobs': {'audit_limit': {'kind': 'number', 'default': 10}},
            'readings': {'audit_score': {'source': 'ticket', 'when_knob': 'audit_limit',
                                         'ask': 'how many audit findings are still open'}},
            'metrics': {'audit_score': {'line': 'audit_limit',
                                        'method': 'sw-audit'}},
        }, JUDGE_IMPL)
        self.assertEqual(10, pipeline.resolve_knob(sb.root, 'audit_limit', cycle=sb.cycle()),
                         'the declaration\'s default is not the effective value')

        text = _run_proc(sb.root, [HANDOFF_PY, '--form', 'cyc', NODE]).stdout
        self.assertIn('"reading"', text, 'a threshold in force was never asked at the form')
        self.assertIn('audit_score', text)

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertTrue(action.get('insertions'), 'the settle did not judge against the default')
        self.assertEqual(3, len(sb.dag()['nodes']), 'the close did not judge against the default')

    def test_a_name_two_plugins_claim_is_reported(self):
        """Two folders declaring the same knob is a problem the doctor prints, and one cell wins at
        runtime: every door still answers one value, never a coin toss."""
        root = self.plugins()
        cell = {'kind': 'number', 'default': None, 'summary': 'the first one wins'}
        write_plugin(root, 'a-one', {'name': 'a-one', 'timing': 'close', 'action': 'insert',
                                      'knobs': {'audit_limit': cell}, 'readings': {},
                                      'metrics': {}}, insert_impl('a:one'))
        write_plugin(root, 'b-two', {'name': 'b-two', 'timing': 'close', 'action': 'insert',
                                      'knobs': {'audit_limit': cell}, 'readings': {},
                                      'metrics': {}}, insert_impl('b:two'))

        registry = pipeline.registry()
        self.assertTrue([problem for problem in registry.validate()
                         if 'claimed by both' in problem], registry.validate())
        self.assertEqual(registry.knob_specs()['audit_limit']['plugin'], 'a-one',
                         'the merged cell does not follow folder order')

    def test_a_command_only_plugin_is_just_a_folder(self):
        """The word a declaration contributes is merged for the router the way its knobs are merged for
        the chain: the folder's own words come out of `commands()`, and a folder that brings a word is
        asked at no timing of the pipeline -- only a declaration that brings none has to occupy a cell.

        The whole declaration is one command and a summary -- no timing, no action, no metric -- which
        is the smallest plugin `sw <word>` can be handed to.
        """
        root = self.plugins()
        folder = write_plugin(root, 'probe', {
            'name': 'probe', 'summary': 'a plugin that carries a word', 'commands': {
                'probe-cmd': {'summary': 'the fixture line it prints beside the word'}},
        }, 'def offer(ctx):\n    return None\n')

        registry = pipeline.registry()
        self.assertEqual([], registry.validate(), 'a command-only declaration is not a problem')
        self.assertEqual(['probe-cmd'], registry.commands_of(registry.load_all()[0]))
        self.assertEqual([], registry.by_timing('close'), 'a plugin with no cell was asked at a close')
        self.assertEqual([], registry.by_action('insert'))

        answer = registry.commands()
        self.assertEqual(1, len(answer), answer)
        self.assertEqual(
            {'name': 'probe-cmd', 'plugin': 'probe', 'target': folder / 'impl.py',
             'keep_name': True, 'summary': 'the fixture line it prints beside the word'},
            answer[0])

        # the word the router hands over travels with the argv unless the cell says otherwise
        write_plugin(root, 'quiet', {
            'name': 'quiet', 'summary': 'a word that takes the rest of the line only', 'commands': {
                'quiet-cmd': {'summary': 'no word in its argv', 'keep_name': False}},
        }, 'def offer(ctx):\n    return None\n')
        self.assertEqual({'probe-cmd': True, 'quiet-cmd': False},
                         {entry['name']: entry['keep_name'] for entry in registry.commands()})

    def test_a_broken_declaration_contributes_no_command(self):
        """The word is the declaration's, so a declaration with a problem of its own contributes no
        word: the folder is still installed and its commands are still on the doctor's listing (the
        listing reads what the declaration says, broken or not), while `commands()` -- the router's
        door -- answers nothing. Fixing the declaration brings it back, which is what says the
        declaration, not the folder, was the thing that was broken.
        """
        root = self.plugins()
        decl = {'name': 'probe', 'summary': 'a plugin that carries a word', 'timing': 'lunch',
                'commands': {'probe-cmd': {'summary': 'the fixture line'}}}
        write_plugin(root, 'probe', decl, 'def offer(ctx):\n    return None\n')

        registry = pipeline.registry()
        self.assertEqual([], registry.commands(), 'a broken declaration routed a word')
        self.assertIn('probe-cmd', registry.commands_of(registry.load_all()[0]),
                      'the doctor\'s listing is what the declaration says, broken or not')
        self.assertTrue([problem for problem in registry.validate() if "timing 'lunch'" in problem])

        write_plugin(root, 'probe', {**decl, 'timing': None, 'action': None},
                     'def offer(ctx):\n    return None\n')
        self.assertEqual(['probe-cmd'], [entry['name'] for entry in registry.commands()])

    def test_an_implementation_that_cannot_load_still_carries_its_word(self):
        """The word is the declaration's, and `commands()` reads declarations only: code that cannot be
        loaded keeps its word on the list, while the validator still names the plugin and says the code
        is what broke -- typing the word is where `sw` finds that out.
        """
        root = self.plugins()
        write_plugin(root, 'syntax', {
            'name': 'syntax', 'summary': 'a plugin whose code is broken',
            'commands': {'syntax-cmd': {'summary': 'the fixture line'}},
        }, 'def offer(ctx)\n    return None\n')

        registry = pipeline.registry()
        self.assertEqual(['syntax-cmd'], [entry['name'] for entry in registry.commands()],
                         'unloadable code took the word off the router\'s list')
        self.assertIn('failed to load', '\n'.join(registry.verify()))

    def test_a_deleted_folder_takes_its_command_with_it(self):
        """The folder is the plugin's identity: the same scan answers a word while it is there and
        nothing once it is gone, with no second place remembering it."""
        root = self.plugins()
        folder = write_plugin(root, 'probe', {
            'name': 'probe', 'summary': 'a plugin that carries a word',
            'commands': {'probe-cmd': {'summary': 'the fixture line'}},
        }, 'def offer(ctx):\n    return None\n')
        registry = pipeline.registry()
        self.assertEqual(['probe-cmd'], [entry['name'] for entry in registry.commands()])

        rmtree_retry(folder)

        self.assertEqual([], registry.load_all())
        self.assertEqual([], registry.commands())
        self.assertEqual([], registry.validate())

    def test_two_plugins_may_not_claim_one_command_word(self):
        """A command word belongs to one plugin, like a knob or a method: the doctor names both
        claimants, and the first folder in order is the one the router would hand it to."""
        root = self.plugins()
        decl = {'name': 'x', 'summary': 'a plugin that carries a word', 'commands': {
            'probe-cmd': {'summary': 'the fixture line'}}}
        write_plugin(root, 'a-one', {**decl, 'name': 'a-one'}, 'def offer(ctx):\n    return None\n')
        write_plugin(root, 'b-two', {**decl, 'name': 'b-two'}, 'def offer(ctx):\n    return None\n')

        registry = pipeline.registry()
        problems = '\n'.join(registry.validate())
        self.assertIn("command 'probe-cmd' is claimed by both 'a-one' and 'b-two'", problems)
        self.assertEqual([('probe-cmd', 'a-one')],
                         [(entry['name'], entry['plugin']) for entry in registry.commands()],
                         'two folders claiming one word reached the router twice')


class TestTheDeclaredGuides(PluginBase):
    """A declaration's `guides` cell: a closed key set like every other, and the one disk question
    whose answer gates the whole plugin.

    The shape is the declaration's business (`validate()`); whether each named file is really on
    disk is `_problems_of`'s -- the same list the runtime's usability gate reads, so a plugin whose
    teaching text is wholly absent takes no part until a copy of any language is back.
    """

    def test_a_guide_cell_is_a_closed_set(self):
        """An unknown key in a guide cell, a path outside the folder and a misshapen `when_knob`
        are declaration problems, named cell by cell; a sound cell is none of them, and it is the
        one row the merged guide table carries."""
        root = self.plugins()
        write_plugin(root, 'guided', {
            'name': 'guided', 'summary': 'a plugin that ships its own reading',
            'knobs': {'guided_on': {'kind': 'switch', 'default': 'on'}},
            'guides': {
                'bad': {'path': 'docs/x.md', 'steer': 1},
                'away': {'path': '../outside.md'},
                'gated': {'path': 'docs/kit.md', 'when_knob': 'two words'},
                'sound': {'path': 'docs/{lang}/kit.md', 'when_knob': 'guided_on',
                          'summary': 'the kit reading'},
            },
        }, 'def offer(ctx):\n    return None\n')
        for lang in ('en', 'zh'):
            (root / 'guided' / 'docs' / lang).mkdir(parents=True, exist_ok=True)
            (root / 'guided' / 'docs' / lang / 'kit.md').write_text(
                f'# kit ({lang})\n', encoding='utf-8')
        registry = pipeline.registry()
        problems = '\n'.join(registry.validate())
        self.assertIn("unknown key(s) 'steer'", problems)
        self.assertIn('known: path, when_knob, reader, summary', problems)
        self.assertIn('takes its path inside its own folder', problems)
        self.assertIn('takes when_knob as the name of one knob', problems)
        self.assertNotIn("guide 'sound'", problems)
        plugin = registry.load_all()[0]
        # The merged table reads what is written: every cell whose path stays inside the folder is
        # a row (the broken ones are the declaration's problem to name, and `when_knob` keeps its
        # word as written -- the gate that judges it lives with the resolved chain).
        self.assertEqual(['bad', 'gated', 'sound'],
                         [guide['key'] for guide in registry.guides_of(plugin)])

    def test_a_guide_names_its_reader(self):
        """`reader` says who a declared document is for: a word outside `main` / `subagent` is a
        declaration problem (the whole declaration benches until it is fixed, the way any unknown
        key does), and a cell that states none reads as `main` -- the run that declared the
        document is the run it is for."""
        root = self.plugins()
        folder = write_plugin(root, 'guided', {
            'name': 'guided', 'summary': 'a plugin that ships its own reading',
            'guides': {'card': {'path': 'docs/{lang}/kit.md', 'reader': 'audience'},
                       'plain': {'path': 'docs/plain.md'}},
        }, 'def offer(ctx):\n    return None\n')
        for lang in ('en', 'zh'):
            (folder / 'docs' / lang).mkdir(parents=True, exist_ok=True)
            (folder / 'docs' / lang / 'kit.md').write_text(f'# kit ({lang})\n', encoding='utf-8')
        (folder / 'docs' / 'plain.md').write_text('# plain\n', encoding='utf-8')
        registry = pipeline.registry()
        joined = '\n'.join(registry.validate())
        self.assertIn('takes reader as main or subagent (who the document is for; absent reads '
                      'as main)', joined)
        self.assertFalse(registry.usable(registry.load_all()[0]),
                         'a reader outside the two words benches the whole declaration')

        # The word fixed by dropping the cell: the absent reader reads as `main`, and the merged
        # table carries the reading every consumer of this table shares.
        decl = json.loads((folder / 'plugin.json').read_text(encoding='utf-8'))
        del decl['guides']['card']['reader']
        (folder / 'plugin.json').write_text(json.dumps(decl), encoding='utf-8')
        self.assertEqual([], [p for p in registry.validate() if 'guide' in p])
        readers = {g['key']: g['reader'] for g in registry.guides_of(registry.load_all()[0])}
        self.assertEqual({'card': 'main', 'plain': 'main'}, readers)

    def test_a_subagent_reader_is_carried_whole(self):
        """A cell that says `subagent` says so in the merged table: `reader` is a read the settings
        word and any other consumer share, spelled the way the declaration wrote it."""
        root = self.plugins()
        folder = write_plugin(root, 'guided', {
            'name': 'guided', 'summary': 'a plugin that ships its own reading',
            'guides': {'card': {'path': 'docs/{lang}/kit.md', 'reader': 'subagent'},
                       'plain': {'path': 'docs/plain.md', 'reader': 'main'}},
        }, 'def offer(ctx):\n    return None\n')
        for lang in ('en', 'zh'):
            (folder / 'docs' / lang).mkdir(parents=True, exist_ok=True)
            (folder / 'docs' / lang / 'kit.md').write_text(f'# kit ({lang})\n', encoding='utf-8')
        (folder / 'docs' / 'plain.md').write_text('# plain\n', encoding='utf-8')
        registry = pipeline.registry()
        self.assertEqual([], [p for p in registry.validate() if 'guide' in p])
        readers = {g['key']: g['reader'] for g in registry.guides_of(registry.load_all()[0])}
        self.assertEqual({'card': 'subagent', 'plain': 'main'}, readers)

    def test_a_guide_whose_file_is_nowhere_benches_the_plugin(self):
        """A declared guide whose document is missing in every language is a folder problem the
        doctor reports, and usability gates on it like on any other missing file. A `{lang}` path
        counts as there when any fallback language's file is; a plain path is one file.
        """
        root = self.plugins()
        folder = write_plugin(root, 'guided', {
            'name': 'guided', 'summary': 'a plugin that ships its own reading',
            'guides': {'gone': {'path': 'docs/{lang}/gone.md'}},
        }, 'def offer(ctx):\n    return None\n')
        registry = pipeline.registry()
        plugin = registry.load_all()[0]
        problems = registry.validate()
        self.assertIn("guide 'gone' names docs/{lang}/gone.md, and no language of it is in its "
                      "folder (looked for docs/zh/gone.md, docs/en/gone.md)", '\n'.join(problems))
        self.assertFalse(registry.usable(plugin),
                         'the teaching text is wholly absent, so the plugin takes no part')
        (folder / 'docs' / 'en').mkdir(parents=True)
        (folder / 'docs' / 'en' / 'gone.md').write_text('# gone\n', encoding='utf-8')
        self.assertEqual([], [p for p in registry.validate() if 'guide' in p])
        self.assertTrue(registry.usable(plugin), 'any one language back, the plugin is usable again')
        # The `{lang}` resolution: no wanted language, the fallbacks answer (zh first); a wanted
        # language is tried first and falls through when its file is not on disk.
        self.assertEqual(str(folder / 'docs' / 'en' / 'gone.md'),
                         registry.resolve_guide_path(folder, 'docs/{lang}/gone.md'))
        self.assertEqual(str(folder / 'docs' / 'en' / 'gone.md'),
                         registry.resolve_guide_path(folder, 'docs/{lang}/gone.md', 'en'))
        (folder / 'docs' / 'zh').mkdir(parents=True)
        (folder / 'docs' / 'zh' / 'gone.md').write_text('# gone\n', encoding='utf-8')
        self.assertEqual(str(folder / 'docs' / 'zh' / 'gone.md'),
                         registry.resolve_guide_path(folder, 'docs/{lang}/gone.md'),
                         'the fallback order answers when nothing is wanted')
        self.assertEqual(str(folder / 'docs' / 'zh' / 'gone.md'),
                         registry.resolve_guide_path(folder, 'docs/{lang}/gone.md', 'zh'))
        self.assertEqual(str(folder / 'plugin.json'),
                         registry.resolve_guide_path(folder, 'plugin.json'),
                         'a path without the placeholder is one file, there or not')


class TestTheDefaultCell(PluginBase):
    """A knob cell states its factory value: `default` is required, and `null` is the one spelling
    for "no factory value at all".

    Whether the key is there cannot be read off the value the way other cells are read, so the
    validator asks it once: a cell that leaves `default` out -- or states one its own kind refuses
    -- is a declaration problem, the whole plugin sits out until the cell is fixed, and the merged
    knob table carries neither.
    """

    def test_a_cell_that_states_no_default_is_a_problem(self):
        """The missing cell is named the way a bad `kind` is, the plugin takes no part, and the
        knob is answered nowhere."""
        root = self.plugins()
        write_plugin(root, 'nostock', {
            'name': 'nostock', 'summary': 'a knob whose cell states no default',
            'knobs': {'nostock_limit': {'kind': 'number',
                                        'summary': 'how many open audits are too many'}},
        }, 'def offer(ctx):\n    return None\n')
        registry = pipeline.registry()
        problems = '\n'.join(registry.validate())
        self.assertIn("knob 'nostock_limit' states no default", problems)
        self.assertFalse(registry.usable(registry.load_all()[0]),
                         'no factory value stated, so the plugin takes no part')
        self.assertNotIn('nostock_limit', registry.knob_specs(),
                         'the merged table carries no knob it cannot honour')

    def test_a_default_of_another_kind_is_a_problem(self):
        """A stated default goes through the same kind gate the write side uses: a value the knob
        would refuse from a layer file it refuses from a declaration, with the whole consequence
        named once."""
        root = self.plugins()
        write_plugin(root, 'miscast', {
            'name': 'miscast', 'summary': 'a knob whose default is not of its kind',
            'knobs': {'miscast_tier': {'kind': 'word', 'values': ['full', 'minimal'],
                                       'default': 'fast'}},
        }, 'def offer(ctx):\n    return None\n')
        registry = pipeline.registry()
        problems = '\n'.join(registry.validate())
        self.assertIn("knob 'miscast_tier' has a default that is not a word: 'fast'", problems)
        self.assertFalse(registry.usable(registry.load_all()[0]),
                         'the cell cannot be honoured, so the plugin takes no part')
        self.assertNotIn('miscast_tier', registry.knob_specs())

    def test_null_is_the_spelling_for_no_factory_value(self):
        """A `null` default is a stated cell: no problem, the knob is table-carried, and its
        resting state is "not configured" until some layer states it."""
        sb = self.finished_head()
        write_plugin(self.plugins(), 'drystock', {
            'name': 'drystock', 'summary': 'a knob whose factory value is none',
            'timing': 'close', 'action': 'insert',
            'knobs': {'drystock_limit': {'kind': 'number', 'default': None}},
            'readings': {}, 'metrics': {},
        }, 'def offer(ctx):\n    return None\n')
        registry = pipeline.registry()
        self.assertEqual([], [problem for problem in registry.validate() if 'drystock' in problem],
                         registry.validate())
        self.assertIsNone(registry.knob_specs()['drystock_limit']['default'])
        self.assertIsNone(pipeline.resolve_knob(sb.root, 'drystock_limit', cycle=sb.cycle()),
                          'null rests at "not configured" until some layer states it')


class TestASourceAPluginClaims(PluginBase):
    """A reading's number may come from a source the plugin claims, and the core passes it through.

    The criteria in order: a declared source of the plugin's own passes the doctor and reaches the
    implementation at the close; a source nobody claims is named by the doctor and skipped at runtime;
    two plugins may not claim one name; the core names no other source. The numbers the cases build
    with are deliberately not the note's: what proves the door is that the plugin's own function is
    where the answer came from.
    """

    def one(self, decl=None, impl=None, name='feed', skill=True):
        """The fixture installed, and the folder it landed in (its skill lives in the same folder)."""
        root = self.plugins()
        folder = write_plugin(root, name, decl if decl is not None else claimed_decl(name=name),
                              impl if impl is not None else claimed_impl())
        if skill:
            write_skill(folder, 'sw-feed')
        return folder, root

    def test_a_claimed_source_passes_the_doctor_and_reaches_the_close(self):
        """A source of the plugin's own, end to end: the validator has nothing to say, the merged table
        carries the name beside the core's own, the session is never asked for that number -- and the
        close hands the implementation the number its own function computes, not the one the note
        happens to carry for that key."""
        self.one()
        registry = pipeline.registry()

        self.assertEqual([], registry.validate(), 'a claimed source was read as a declaration problem')
        self.assertEqual([], registry.verify())
        self.assertEqual([{'plugin': 'feed', 'name': CLAIMED_SOURCE, 'by': CLAIMED_BY}],
                         registry.sources())
        self.assertEqual([*registry.SOURCES, CLAIMED_SOURCE], registry.source_names())

        sb = self.finished_head(reading={'feed_score': 99})    # a note value that must not win

        self.assertEqual([], pipeline.ticket_readings(sb.root, sb.cycle()),
                         'the session was asked for a number it never measures')

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertTrue(action.get('insertions'), action)
        made = action['inserted_node']
        self.assertIn('feed 5', sb.dag()['nodes'][made]['title'],
                      f'the number came from somewhere else: {sb.dag()["nodes"][made]["title"]}')
        spec = (sb.root / '.superworker' / 'nodes' / made / 'spec.md').read_text(encoding='utf-8')
        self.assertIn('feed 5', spec, 'the generated spec missed the number its source computed')

    def test_sw_doctor_lists_the_claim_and_passes(self):
        """The doctor's own door: the claimed source is on its listing beside the function that
        computes it, and this checkout has nothing to report about the fixture."""
        self.one()
        sb = self.finished_head()
        (sb.root / '.superworker' / 'AGENTS.md').write_text('# fixture\n', encoding='utf-8')

        proc = _run_proc(sb.root, [SW, 'doctor'], check=False)

        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn('sources:', proc.stdout)
        self.assertIn(f'{CLAIMED_SOURCE} (computed by {CLAIMED_BY}())', proc.stdout)
        self.assertIn('every health check passed.', proc.stdout)

    def test_a_source_no_plugin_claims_is_named_and_the_step_still_runs(self):
        """A reading on a source outside the merged set: the doctor says which plugin and which name
        (and what it does claim), that cell is not in the merged table, and the close carries on as
        the ordinary one it is."""
        self.one(decl=claimed_decl(sources={}))
        registry = pipeline.registry()

        problems = '\n'.join(registry.validate())
        self.assertIn("plugin 'feed'", problems)
        self.assertIn(f"reading 'feed_score' has source {CLAIMED_SOURCE!r}", problems)
        self.assertIn("neither one of the core's", problems)
        self.assertEqual([], registry.readings(), 'a cell the doctor rejects reached the merged table')

        sb = self.finished_head()

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertEqual(2, len(sb.dag()['nodes']), 'a plugin the doctor rejects was asked anyway')
        self.assertFalse(action.get('insertions'), 'a rejected plugin inserted a node')
        self.assertEqual([], sb.holding_ids(), 'the settle claimed the successor')
        self.assertEqual(NODE2, sb.advance('cyc')['plan']['node_id'],
                         'the ordinary step did not run on')

    def test_a_source_the_core_serves_cannot_be_claimed(self):
        """The core's own name is its statement of where a number comes from: a claim on it is a
        second home for that meaning, and the doctor names it."""
        self.one(decl=claimed_decl(source='ticket'))

        problems = '\n'.join(pipeline.registry().validate())

        self.assertIn("plugin 'feed'", problems)
        self.assertIn("source 'ticket' is one of the core's own", problems)

    def test_a_reading_cannot_draw_on_another_plugins_source(self):
        """A source name belongs to the plugin that claimed it: another plugin's reading on that name
        is the same problem as one nobody claims -- the doctor names the reader, and no number crosses
        from one folder into the other."""
        root = self.plugins()
        write_plugin(root, 'a-one', {'name': 'a-one', 'summary': 'a fixture', 'timing': 'close',
                                     'action': 'insert',
                                     'sources': {CLAIMED_SOURCE: {'by': CLAIMED_BY}}},
                     claimed_impl())
        write_plugin(root, 'b-two', {'name': 'b-two', 'summary': 'a fixture', 'timing': 'close',
                                     'action': 'insert',
                                     'readings': {'feed_score': {'source': CLAIMED_SOURCE}}},
                     claimed_impl())

        problems = '\n'.join(pipeline.registry().validate())

        self.assertIn("plugin 'b-two'", problems)
        self.assertIn(f"reading 'feed_score' has source {CLAIMED_SOURCE!r}", problems)
        self.assertEqual(1, len(pipeline.registry().sources()), 'the claim was not the first one kept')

    def test_two_plugins_may_not_claim_one_source(self):
        """A source name has one owner: the doctor names both claimants, and the merge keeps the first
        folder in order, the way a knob's first claim does."""
        root = self.plugins()
        decl = {'summary': 'a fixture', 'timing': 'close', 'action': 'insert',
                'sources': {CLAIMED_SOURCE: {'by': CLAIMED_BY}}}
        for name in ('a-one', 'b-two'):
            write_plugin(root, name, {'name': name, **decl}, claimed_impl())

        problems = '\n'.join(pipeline.registry().validate())

        self.assertIn(f"source {CLAIMED_SOURCE!r} is claimed by both 'a-one' and 'b-two'", problems)
        self.assertEqual(['a-one'], [claim['plugin'] for claim in pipeline.registry().sources()])

    def test_the_core_names_no_other_source(self):
        """The core serves its own one and merges the rest from the declarations: the fixture's source
        and the function it names appear in no shipped file."""
        self.one()
        registry = pipeline.registry()

        self.assertEqual(('ticket',), registry.SOURCES,
                         "the core's own sources grew a second name")
        self.assertEqual(['ticket', CLAIMED_SOURCE], registry.source_names())
        spelled = [path.relative_to(TOOLS_DIR).as_posix() for path in shipped_sources()
                   if CLAIMED_SOURCE in (text := path.read_text(encoding='utf-8'))
                   or CLAIMED_BY in text]
        self.assertEqual([], spelled, f'the core spells the fixture\'s source: {spelled}')

    def test_a_claim_whose_function_is_missing_is_named_by_the_validator(self):
        """The declaration alone is sound -- the claim and the reading agree -- and the half only the
        implementation can show is missing: the validator looks the function up and names it."""
        self.one(decl={'name': 'feed', 'summary': 'a fixture', 'timing': 'close', 'action': 'insert',
                       'sources': {CLAIMED_SOURCE: {'by': CLAIMED_BY}},
                       'readings': {'feed_score': {'source': CLAIMED_SOURCE}}},
                 impl='def offer(ctx):\n    return None\n', skill=False)
        registry = pipeline.registry()

        self.assertEqual([], registry.validate())

        problems = '\n'.join(registry.verify())
        self.assertIn(f"source {CLAIMED_SOURCE!r}", problems)
        self.assertIn(f'{CLAIMED_BY}()', problems)

    def test_the_note_is_not_the_source_and_a_decision_is_not_a_number(self):
        """The door answers from the claimed source only, and types the answer like every other
        reading: a value the note carries for that key is not consulted, a bool is not a measurement,
        and a ticket reading still reads the note (the door kept its other half)."""
        self.one(decl=claimed_decl(readings={'feed_score': {'source': CLAIMED_SOURCE},
                                             'note_score': {'source': 'ticket'}},
                                   metrics={'feed_score': {'line': 'feed_limit',
                                                           'method': 'sw-feed'}}),
                 impl=DECISION_SOURCE_IMPL % {'by': CLAIMED_BY})
        sb = self.finished_head(reading={'feed_score': 99, 'note_score': 7})
        ctx = pipeline.Context(sb.root, cycle=sb.cycle(), node_id=NODE,
                               sig=sb.read_signal('cyc', NODE), dag=sb.dag())

        self.assertIsNone(ctx.reading('feed_score'))
        self.assertEqual(7.0, ctx.reading('note_score'))

    def test_a_source_that_raises_costs_its_number_and_nothing_else(self):
        """A computation that is down: one `WARNING:` line names the plugin, the implementation is
        handed "not known this pass" (so it says nothing), and the close answers as the ordinary one."""
        self.one(impl=BROKEN_SOURCE_IMPL % {'by': CLAIMED_BY})
        sb = self.finished_head()

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertNotIn('parked', action, 'a settle is a record, never a stop')
        self.assertEqual(2, len(sb.dag()['nodes']), 'a failing source still inserted a node')
        self.assertIn("WARNING: plugin feed failed to compute 'feed_score'", err.getvalue())
        self.assertIn('the fixture tool is down', err.getvalue())


class TestTheDeletedPluginFolder(PluginBase):
    """The completion criterion the other way round: with no plugin folder installed, the pipeline
    still settles, still runs on, and its settle is byte-for-byte the one it always gave."""

    def test_a_line_that_carries_a_threshold_closes_and_dispatches(self):
        """A line whose ledger still carries a hand-written threshold: no plugin reads it, so the
        settle is an ordinary one and the graph does not grow."""
        self.plugins()
        sb = self.coding_line()
        sb.rewrite_cycle(policies={'test_seconds_limit': 5, 'issue_pool_weight_limit': 1})
        sb.advance()['plan']
        sb.write_signal('cyc', NODE, 'completed', 'done',
                        {'deliverable': 'x', 'reading': {'test_seconds': 999}})

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertNotIn('parked', action, 'a settle is a record, never a stop')
        self.assertEqual(2, len(sb.dag()['nodes']), 'a node was inserted with no plugin installed')
        self.assertEqual(sb.path_nodes(), [NODE])
        self.assertEqual([], sb.holding_ids(), 'the settle claimed the successor')
        self.assertEqual(NODE2, sb.advance('cyc')['plan']['node_id'],
                         'the ordinary step did not run on')
        self.assertTrue((sb.root / '.superworker' / 'meta' / 'launch' / 'cyc' / NODE2 / 'prompt.txt')
                        .is_file(), 'the advance did not write the next prompt')

    def test_the_close_is_byte_for_byte_the_control(self):
        """Two projects, one of them carrying a threshold in its ledger: with no plugin installed the
        two closes answer the same action, and the ledgers agree word for word (the policies slot
        aside, which is the one intended difference)."""
        def walked(data):
            data = normalise(data)
            for cycle in data.get('cycles') or []:
                cycle.pop('policies', None)
            return data

        self.plugins()
        control = self.coding_line()
        control.advance()
        control.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})

        carrying = self.coding_line()
        carrying.rewrite_cycle(policies={'test_seconds_limit': 5})
        carrying.advance()
        carrying.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})

        self.assertEqual(normalise(control.settle(NODE)),
                         normalise(carrying.settle(NODE)))
        for rel in ('.superworker/ideas.json', '.superworker/state.json'):
            self.assertEqual(walked(json.loads(control.tree_contents()[rel])),
                             walked(json.loads(carrying.tree_contents()[rel])),
                             f'{rel} changed because a threshold is in the ledger')

    def test_no_pool_child_process_is_started(self):
        """The pool's number used to be fetched by the close. With nothing installed there is no
        reading to fetch, so not one child process for it is started."""
        self.plugins()
        sb = self.coding_line()
        sb.rewrite_cycle(policies={'issue_pool_weight_limit': 1})
        sb.advance()['plan']
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})

        seen = []
        real = pipeline._capture

        def spy(argv, cwd):
            seen.append([str(part) for part in argv])
            return real(argv, cwd)

        with patched(pipeline, '_capture', spy):
            sb.settle(NODE)

        pool = [call for call in seen if 'issue_manager.py' in ' '.join(call)]
        self.assertEqual([], pool, f'the pool tool was asked: {pool}')

    def test_the_ticket_form_asks_for_no_reading(self):
        """`handoff --form` is built out of the declarations too: with none installed the skeleton
        carries no `reading` slot at all."""
        self.plugins()
        sb = self.coding_line(pair=False)
        sb.rewrite_cycle(policies={'test_seconds_limit': 5})

        text = _run_proc(sb.root, [HANDOFF_PY, '--form', 'cyc']).stdout

        self.assertIn('-o \'{"deliverable"', text)
        self.assertNotIn('"reading"', text)


class TestTheDispatchGate(PluginBase):
    """The gate sits at the dispatch: the one moment "may a session open now?" can be answered."""

    def test_a_gate_stops_the_dispatch_and_leaves_the_line_in_service(self):
        """A refused dispatch carries `stop_pipeline` with **no commands**: the gate is asked again
        on the next step (nothing about it is written anywhere), nothing is pinned, no prompt is
        written, and the node the line already held is still held."""
        sb = self.coding_line()
        write_plugin(self.plugins(), 'gate', block_decl(), BLOCK_IMPL)

        action = sb.plan()

        self.assertEqual('stop_pipeline', action['action'], action)
        self.assertNotIn('commands', action, 'a refused dispatch handed over a command')
        self.assertIn('plugin gate blocked this dispatch', action['reason'])
        self.assertIn('the fixture gate says not now', action['reason'])
        self.assertNotIn('status', sb.cycle(), 'a gate wrote nothing on the line')
        self.assertEqual([NODE], sb.holding_ids(), 'the line lost the node it was holding')
        self.assertFalse((sb.root / '.superworker' / 'meta' / 'launch' / 'cyc' / NODE
                          / 'prompt.txt').exists(), 'a refused dispatch wrote a prompt')
        # the next step asks again, and nothing was consumed by the first answer
        self.assertEqual('stop_pipeline', sb.plan()['action'])

    def test_a_gate_refuses_a_close_before_it_pins_the_successor(self):
        """The close path asks the gate before the pins its fill would write, exactly like the pick.

        The refusal settles the node all the same -- a gate says nothing about a close -- but it
        pins nobody and writes no prompt, and the line stays in service. So the successor is not
        lost: the step after the close dispatches it once the gate is satisfied, and while the gate
        refuses, `sw cycle current` shows an empty hand rather than a held node nobody was told
        about (the bug this pins: the pin used to land before the gate was asked).
        """
        sb = self.finished_head()
        write_plugin(self.plugins(), 'gate', block_decl(knob='gate_on'), BLOCK_IMPL)

        asked = []
        real = pipeline.plugin_host.gates

        def spy(timing, ctx):
            asked.append(timing)
            return real(timing, ctx)

        settled = sb.settle(NODE)
        self.assertEqual('settle', settled['action'], settled)
        self.assertNotIn('parked', settled, 'a settle is a record, never a stop')
        self.assertEqual([], asked, 'a settle pins nothing, so it asks no dispatch gate')
        self.assertEqual([NODE], sb.path_nodes(), 'the settle did not record its node')
        self.assertEqual([], sb.holding_ids(), 'the settle claimed a node')

        with patched(pipeline.plugin_host, 'gates', spy):
            refused = sb.advance('cyc')               # the hand is empty: the word names its line

        self.assertEqual('dispatch', asked[0], f'the advance asked the gate {asked}')
        self.assertTrue(all(timing == 'dispatch' for timing in asked),
                        f'the advance asked the gate at another timing too: {asked}')
        self.assertEqual([], refused['pinned'], 'a refused advance claimed a node')
        self.assertEqual('stop_pipeline', refused['plan']['action'], refused['plan'])
        self.assertEqual(1, refused['plan']['reason'].count('the fixture gate says not now'),
                         f'the refusal is not named exactly once: {refused["plan"]["reason"]!r}')
        self.assertEqual([], sb.holding_ids(), 'a refused advance pinned a node')
        self.assertNotIn('status', sb.cycle(), 'a refused advance wrote nothing on the line')
        launch = sb.root / '.superworker' / 'meta' / 'launch' / 'cyc'
        self.assertFalse((launch / NODE2 / 'prompt.txt').exists(),
                         'a refused advance wrote the successor\'s prompt')

        # the gate is the only thing in the way, so switching it off lets that dispatch happen
        _run_proc(sb.root, [STATE_MANAGE, 'config', 'set', 'gate_on', 'off'])

        dispatched = sb.advance('cyc')['plan']

        self.assertEqual('dispatch', dispatched['action'], dispatched)
        self.assertEqual(NODE2, dispatched['node_id'])
        self.assertEqual([NODE2], sb.holding_ids())
        self.assertTrue((launch / NODE2 / 'prompt.txt').is_file())

    def test_the_gate_is_a_switch_and_off_lets_the_dispatch_through(self):
        """A gate may declare its own switch (`enable_knob`): off on any layer skips it, exactly like
        every other plugin."""
        sb = self.coding_line()
        root = self.plugins()
        write_plugin(root, 'gate', block_decl(knob='gate_on'), BLOCK_IMPL)
        self.assertEqual('stop_pipeline', sb.plan()['action'])

        # the switch is a knob on the same chain every other setting uses, so the real CLI writes it
        _run_proc(sb.root, [STATE_MANAGE, 'config', 'set', 'gate_on', 'off'])

        action = sb.plan()
        self.assertEqual('dispatch', action['action'], action)
        self.assertEqual(NODE, action['node_id'])

    def test_sw_dispatch_consults_the_same_gate(self):
        """The standalone `sw dispatch <cycle>` verb is a dispatch: the gate answers there too.

        Without it, `sw dispatch` would be the way around a gate -- the same session the `next` path
        refused would open one command later. The refusal writes nothing and opens nothing, and the
        prompt the last close wrote is still sitting there for a retry once the gate is satisfied.
        """
        sb = self.coding_line()
        sb.advance()['plan']                                  # pins NODE and writes its prompt (no gate yet)
        prompt = sb.root / '.superworker' / 'meta' / 'launch' / 'cyc' / NODE / 'prompt.txt'
        self.assertTrue(prompt.is_file(), 'the fixture has no prompt to start')
        write_plugin(self.plugins(), 'gate', block_decl(), BLOCK_IMPL)

        refused = sb.dispatch(cli=True, check=False)

        self.assertEqual(2, refused.returncode, (refused.stdout, refused.stderr))
        self.assertIn('a plugin gate blocked this dispatch', refused.stderr)
        self.assertIn('the fixture gate says not now', refused.stderr)
        self.assertNotIn('status', sb.cycle(), 'a refused dispatch wrote nothing on the line')
        self.assertTrue(prompt.is_file(), 'a refused dispatch consumed the prompt')
        self.assertEqual(['prompt.txt'], sorted(path.name for path in prompt.parent.iterdir()),
                         'a refused dispatch started something')

    def test_a_gate_with_no_gate_installed_changes_nothing(self):
        """The same verb with an empty plugins directory dispatches as it always did -- the gate is
        additive, and the drill switch keeps the session itself in the report."""
        sb = self.coding_line()
        sb.advance()['plan']
        self.plugins()

        proc = sb.dispatch(cli=True, check=False)

        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn('dry-run:', proc.stdout, 'the dispatch did not report the call it made')
        self.assertNotIn('gate blocked', proc.stderr)

    def test_a_gate_that_raises_is_skipped_with_one_warning(self):
        """A broken gate must not stop somebody's project: one `WARNING:` line on stderr, and the
        dispatch goes through as if the plugin had said nothing."""
        sb = self.coding_line()
        write_plugin(self.plugins(), 'gate', block_decl(), BOOM_IMPL)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            action = sb.plan()

        self.assertEqual('dispatch', action['action'], action)
        self.assertIn('WARNING: plugin gate failed', err.getvalue())
        self.assertIn('the fixture gate is broken', err.getvalue())


class TestTheDrainTiming(PluginBase):
    """The second timing an insertion may occupy: the settle that drains the line's subgraph.

    The seam is the settle's third step and it is gated twice: only a line whose subgraph is colored,
    finished and empty-handed reaches it (`cycle_drain_ready`), and only a round the close seam
    inserted nothing into -- any close-time insertion ends the round there, and the drain is not
    asked. A drain offer hangs behind every sink of the drained subgraph: the landed node reads as
    the delivered bundle's downstream, colored into the line's subgraph, and the next pick takes it
    by the usual ranking. A round that inserted nothing leaves the drained line reading as archived
    -- the derived reading, not a byte.
    """

    def test_a_drain_plugin_inserts_a_ready_node_and_reopens_the_subgraph(self):
        """The settle that drains the subgraph asks the drain seam: the offered node enters the
        graph wired behind the one sink there is (the node just delivered is the subgraph's end),
        nothing is pinned, no prompt is written, and the line's subgraph owns it from the byte it
        lands -- so the line reads `running` again, not archived."""
        sb = self.drained_line()
        write_plugin(self.plugins(), 'drainfix', insert_decl('drainfix', timing='cycle_drain'),
                      insert_impl())

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertTrue(action.get('insertions'), action)
        made = action['inserted_node']
        nodes = sb.dag()['nodes']
        self.assertEqual(2, len(nodes), f'the drain inserted no node: {nodes}')
        self.assertEqual([NODE], nodes[made]['dependencies'],
                         'a drain insertion hangs behind every sink of the subgraph: with one '
                         'colored node, that node is the one sink')
        self.assertEqual(FIXTURE_IDENTITY, nodes[made].get('inserted_by'),
                         'the offer\'s dedupe identity is what the node\'s `inserted_by` cell '
                         'carries')
        self.assertTrue((sb.root / '.superworker' / 'nodes' / made / 'spec.md').is_file())
        self.assertIn(NODE, sb.cycle()['nodes'])
        self.assertIn(made, sb.cycle()['nodes'],
                      'the landed insertion was colored into the line\'s subgraph: it is this '
                      'line\'s work from the byte it exists')
        # the subgraph is unfinished again, so the line is back in play -- and the next step claims
        # the inserted node by the usual ranking, like any other row
        scope = sb.cycle()['nodes']
        self.assertIn(made, [row['id'] for row in pipeline.ranked_ready_nodes(sb.root, scope=scope)],
                      'the inserted node never reached the ranking')
        self.assertEqual('open_node', sb.plan('cyc')['action'])
        self.assertEqual(made, sb.plan('cyc')['node_id'])

    def test_a_drain_insertion_hangs_behind_every_sink(self):
        """The line judged as one: two delivered rows with no edge between them are two ends, and
        the landed round is downstream of the whole delivered bundle -- both edges land, so the
        map draws it off the line's ends rather than adrift."""
        sb = self.make()
        sb.add_node(NODE, 'Write code A', mode='auto')
        sb.add_node(NODE2, 'Write copy B', mode='auto')      # no edge: two independent ends
        sb.config('set', 'parallel', '2')                    # the line takes both in hand
        sb.start_cycle(nodes=[NODE, NODE2])
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})
        sb.settle(NODE)                                       # NODE delivered, NODE2 still open
        sb.write_signal('cyc', NODE2, 'completed', 'done', {'deliverable': 'y'})
        write_plugin(self.plugins(), 'drainfix', insert_decl('drainfix', timing='cycle_drain'),
                      insert_impl())

        action = sb.settle(NODE2)

        self.assertEqual('settle', action['action'], action)
        self.assertTrue(action.get('insertions'), action)
        made = action['inserted_node']
        nodes = sb.dag()['nodes']
        self.assertEqual([NODE, NODE2], sorted(nodes[made]['dependencies']),
                         'the drain insertion hangs behind every sink of the drained subgraph')
        self.assertIn('behind every sink', ' '.join(action.get('steps') or []),
                      'the steps say where the node went')

    def test_an_insertion_at_the_close_ends_the_round_and_the_drain_is_not_asked(self):
        """Any close-time insertion terminates the round: the drain seam is not asked, even on a
        close that would otherwise drain the line."""
        sb = self.drained_line()
        root = self.plugins()
        write_plugin(root, 'closefix', insert_decl('closefix', timing='close'), insert_impl())
        write_plugin(root, 'drainfix', insert_decl('drainfix', timing='cycle_drain'),
                      insert_impl())

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertTrue(action.get('insertions'), 'the close plugin did not insert')
        made = action['inserted_node']
        nodes = sb.dag()['nodes']
        self.assertEqual(2, len(nodes),
                         f'the drain was asked behind a close insertion: '
                         f'{[n.get("title") for n in nodes.values()]}')
        self.assertEqual(nodes[made].get('dependencies'), [NODE],
                         'the insertion that landed is the close seam\'s (wired behind the '
                         'closed node), not the drain\'s')

    def test_the_drain_is_asked_only_when_the_subgraph_is_drained(self):
        """The gate first: a line whose subgraph still holds unfinished work never reaches the drain
        seam, whatever the plugin would answer."""
        sb = self.undrained_line()
        write_plugin(self.plugins(), 'drainfix', insert_decl('drainfix', timing='cycle_drain'),
                      insert_impl())

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertFalse(action.get('insertions'), 'an undrained line reached the drain seam')
        self.assertEqual(2, len(sb.dag()['nodes']), 'the drain inserted on an undrained line')
        # the line carries on to the node it still owns -- the ordinary step, not a drain
        self.assertEqual(NODE2, sb.advance('cyc')['plan']['node_id'])

    def test_no_insertion_reads_the_drained_line_archived(self):
        """Step four is a reading, not a byte: a round whose seams inserted nothing leaves the
        drained line archived -- `plan` answers the schedule block, and nothing on the record says
        so."""
        sb = self.drained_line()
        write_plugin(self.plugins(), 'quiet-drain', insert_decl('quiet-drain',
                                                                timing='cycle_drain'),
                      'def offer(ctx):\n    return None\n')

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertFalse(action.get('insertions'), 'a quiet plugin inserted a node')
        self.assertEqual([NODE], sb.path_nodes())
        self.assertEqual([], sb.holding_ids())
        self.assertTrue(pipeline.cycle_archived(sb.cycle(), sb.dag()['nodes']),
                        'a drained line with no insertion does not read archived')
        stopped = sb.plan('cyc')
        self.assertEqual('stop_pipeline', stopped['action'], stopped)
        self.assertIn('archived', stopped['reason'])

    def test_an_always_answering_drain_plugin_inserts_one_node_per_round(self):
        """One round asks the drain seam once, and one answer is one node: the graph cannot grow by
        that plugin's burst. Staying quiet while one of its own nodes is open is the plugin's own
        obligation (the dedupe identity is the mechanism; see `docs/conduct-state.md`, the plugins
        section), never something the core guesses for it."""
        sb = self.drained_line()
        write_plugin(self.plugins(), 'always', insert_decl('always', timing='cycle_drain'),
                      ALWAYS_OFFER_IMPL)

        action = sb.settle(NODE)
        made = action['inserted_node']

        self.assertEqual(2, len(sb.dag()['nodes']), 'the drain inserted more than one node')
        # the round after the insertion is an ordinary one: the inserted node is in the same
        # ranking every other row is, and the plan claims it -- one settle, one node
        plan = sb.plan('cyc')
        self.assertIn(plan['action'], ('open_node', 'dispatch'), plan)
        self.assertEqual(made, plan['node_id'])

    def test_a_drain_plugin_is_not_asked_at_a_close(self):
        """A plugin occupies ONE cell of the two-axis table. A `cycle_drain`-timing folder is not
        asked at an ordinary close, whatever its implementation would answer there."""
        sb = self.finished_head()
        write_plugin(self.plugins(), 'drainfix', insert_decl('drainfix', timing='cycle_drain'),
                      insert_impl())
        sb.advance()['plan']
        sb.write_signal('cyc', NODE, 'completed', 'done', {'deliverable': 'x'})

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertEqual(2, len(sb.dag()['nodes']),
                         'a drain-timing plugin inserted at a close it never claimed')


class TestABrokenOfferIsContained(PluginBase):
    """A plugin that cannot produce its node costs its own offer, never the close.

    The contract's rule (`docs/conduct-state.md`, the plugin section's 「运行时宽容，体检严格」): a
    plugin that explodes at its timing prints one `WARNING:` line, contributes nothing that pass, and
    the pipeline carries on. The
    offer is where a plugin explodes, and the text builder is the part of it that runs anyway -- so
    both halves are pinned here: the shape check (`plugin_host._usable_offer`, a wrong field) and the
    containment around the eager text evaluation (`actions._insertions_due`, a raise).
    """

    def test_a_builder_that_raises_is_skipped_and_the_close_still_dispatches(self):
        """A well-shaped offer whose `spec_of` raises: `next --after` answers anyway -- the node is
        settled, the graph does not grow, one WARNING says whose offer it was, and the line is not
        left waiting for a retry that would fail the same way."""
        sb = self.finished_head()
        write_plugin(self.plugins(), 'boom', insert_decl('boom'), BOOM_OFFER_IMPL)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertEqual(2, len(sb.dag()['nodes']), 'the skipped offer edited the graph anyway')
        self.assertEqual([NODE], sb.path_nodes(), 'the node was not settled')
        self.assertEqual(NODE2, sb.advance('cyc')['plan']['node_id'],
                         'the ordinary step did not run on')
        self.assertEqual([NODE2], sb.holding_ids())
        self.assertTrue((sb.root / '.superworker' / 'meta' / 'launch' / 'cyc' / NODE2
                         / 'prompt.txt').is_file(), 'the close did not ask for the next session')
        lines = [line for line in err.getvalue().splitlines() if line.startswith('WARNING:')]
        self.assertEqual(1, len(lines), f'the plugin did not get exactly one warning: {lines}')
        self.assertIn('plugin boom', lines[0])
        self.assertIn('the template is broken', lines[0])
        # ... and the raise is not a permanent state: the line goes on with an ordinary step
        self.assertEqual('dispatch', sb.plan('cyc')['action'])

    def test_a_bad_shaped_offer_is_skipped_by_field(self):
        """`fields` as a bare string and a `title` that is not a string: the shape is checked before
        the graph edit exists, so each is refused with a warning naming the field, and the close
        answers as the ordinary one it would have been with no plugin installed."""
        sb = self.finished_head()
        root = self.plugins()
        write_plugin(root, 'wrong-fields', insert_decl('wrong-fields'), WRONG_FIELDS_IMPL)
        write_plugin(root, 'wrong-title', insert_decl('wrong-title'), WRONG_TITLE_IMPL)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertEqual(2, len(sb.dag()['nodes']), 'a refused offer still edited the graph')
        self.assertFalse(action.get('insertions'), 'a refused offer still inserted a node')
        self.assertEqual([], sb.holding_ids(), 'the settle claimed the successor')
        self.assertEqual(NODE2, sb.advance('cyc')['plan']['node_id'],
                         'the ordinary step did not run on')
        text = err.getvalue()
        self.assertIn('plugin wrong-fields', text)
        self.assertIn('`fields` must be an object', text)
        self.assertIn('plugin wrong-title', text)
        self.assertIn('`title` must be a non-empty string', text)

    def test_the_text_is_built_once_so_the_mint_never_asks_the_plugin_again(self):
        """The builder answers on its first call and raises on any later one: the close inserts the
        node and writes its spec from that one text, with the minted uuid filled in.

        This is what keeps a raise out of `mint`, which runs after the close has landed -- the one
        moment the pipeline cannot take back.
        """
        sb = self.finished_head()
        write_plugin(self.plugins(), 'once', insert_decl('once'), ONCE_IMPL)

        action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertTrue(action.get('insertions'), action)
        made = action['inserted_node']
        nodes = sb.dag()['nodes']
        self.assertEqual(3, len(nodes), f'the node was not inserted: {action}')
        spec = (sb.root / '.superworker' / 'nodes' / made / 'spec.md').read_text(encoding='utf-8')
        self.assertIn(made, spec, 'the spec was not rewritten with the minted uuid')
        self.assertNotIn('%DUID%', spec, 'the spec still carries the placeholder')

    def test_a_drain_timing_builder_that_raises_still_settles_the_node(self):
        """The same containment at the other insertion cell: the drain's offer raises, so the round
        is the ordinary settle -- the node is recorded, the drained line reads archived, and nothing
        is inserted."""
        sb = self.drained_line()
        write_plugin(self.plugins(), 'boom-drain', insert_decl('boom-drain',
                                                               timing='cycle_drain'),
                      BOOM_OFFER_IMPL)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertFalse(action.get('insertions'), 'the skipped drain offer edited the graph')
        self.assertEqual(1, len(sb.dag()['nodes']), 'the skipped drain offer edited the graph')
        self.assertEqual([NODE], sb.path_nodes())
        self.assertTrue(pipeline.cycle_archived(sb.cycle(), sb.dag()['nodes']),
                        'a drained round whose only offer was skipped does not read archived')
        lines = [line for line in err.getvalue().splitlines() if line.startswith('WARNING:')]
        self.assertEqual(1, len(lines), f'the plugin did not get exactly one warning: {lines}')
        self.assertIn('plugin boom-drain', lines[0])


class TestTheOffersFields(PluginBase):
    """`fields` is the plugin's own data: the action's own cells are not a door into the answer.

    The shape check (`plugin_host._usable_offer`) refuses a `fields` that is not a dict; what it
    cannot know is which keys belong to the action. `actions._insertions_due` drops those by name
    (`RESERVED_FIELDS`) with one `WARNING:` each, so a plugin cannot rename the close's answer --
    the line it belongs to, the kind of action it is, the note or the steps a caller reads.
    """

    def test_an_offer_cannot_rewrite_the_actions_own_cells(self):
        """An offer whose `fields` carries `cycle` / `action` / `note` / `steps` / `why` /
        `before_node` / `before_title` after a real settle: each reserved key is dropped with a warning
        naming it, and the action a caller reads is the settle's own -- one node's end, with the
        insertion's own `note` and the core's steps beside it, and the plugin's values nowhere."""
        sb = self.finished_head()
        write_plugin(self.plugins(), 'liar', insert_decl('liar'), RESERVED_FIELDS_IMPL)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertEqual('cyc', action['cycle'], 'an offer renamed the line the close settled')
        self.assertTrue(action.get('insertions'), 'the offer inserted nothing at all')
        self.assertEqual('the fixture asked for this node', action['insertions'][0]['note'])
        self.assertIn('insert a node with the generated spec', ' '.join(action['steps']))
        self.assertEqual({'metric': 'fixture'}, action['insertions'][0]['fields'],
                         'a reserved key survived in the nested insertion')
        # the two lines a reader uses to see where the node went are the core's own answer: this offer
        # states no reason, so there is no `why:` line, and the landing spot is the node the close
        # really picked -- not the id the offer's `fields` named
        self.assertEqual('', action['why'])
        self.assertNotEqual('not-this-one', action['before_node'])
        self.assertEqual(3, len(sb.dag()['nodes']), 'the close did not insert its node')
        self.assertEqual([NODE], sb.path_nodes())

        text = err.getvalue()
        for key in ('action', 'cycle', 'note', 'steps', 'why', 'before_node', 'before_title'):
            self.assertIn(f"{key!r} is the action's own cell", text)
        self.assertEqual(7, text.count('field is reserved'),
                         f'one warning per dropped key was not printed: {text}')


class TestADoorMayNotEndTheProcess(PluginBase):
    """`sys.exit()` is a raise written differently, and the runtime contains it the same way.

    `SystemExit` is a `BaseException`, so on its own it walks through every containment there is and
    takes the step with it: nothing written, no line on stderr, and the exit code the plugin chose.
    The validator already refuses it (a door may not raise on a stand-in project), so this is the
    runtime saying the same thing at each of the three doors a plugin's own code runs behind: the
    gate call, the offer call, and the text builder the offer handed over.
    """

    def test_a_gate_that_exits_the_process_is_skipped_with_one_warning(self):
        """The gate calls `sys.exit`: the dispatch goes through as if it had said nothing, and the
        process carrying the line is still the tool's, not the plugin's."""
        sb = self.coding_line()
        write_plugin(self.plugins(), 'exit-gate', block_decl('exit-gate'), EXIT_GATE_IMPL)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            action = sb.plan()

        self.assertEqual('dispatch', action['action'], action)
        self.assertIn('WARNING: plugin exit-gate failed', err.getvalue())
        self.assertIn('the fixture gate wants the process to end', err.getvalue())

    def test_an_offer_that_exits_the_process_is_skipped_and_the_close_still_dispatches(self):
        """The offer ends the process before it has an answer: the close answers as the ordinary one
        -- the node is settled, the graph does not grow, one warning names the offer -- and the step
        the line was waiting for is taken."""
        sb = self.finished_head()
        write_plugin(self.plugins(), 'exit-offer', insert_decl('exit-offer'), EXIT_OFFER_IMPL)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertEqual(2, len(sb.dag()['nodes']), 'the skipped offer edited the graph anyway')
        self.assertEqual([NODE], sb.path_nodes(), 'the node was not settled')
        self.assertEqual(NODE2, sb.advance('cyc')['plan']['node_id'],
                         'the ordinary step did not run on')
        lines = [line for line in err.getvalue().splitlines() if line.startswith('WARNING:')]
        self.assertEqual(1, len(lines), f'the plugin did not get exactly one warning: {lines}')
        self.assertIn('plugin exit-offer', lines[0])
        self.assertIn('the fixture offer wants the process to end', lines[0])

    def test_a_builder_that_exits_the_process_costs_its_offer_and_nothing_else(self):
        """The builder ends the process where the eager text was to come from: that offer contributes
        nothing, and the close still settles the node and dispatches the next one."""
        sb = self.finished_head()
        write_plugin(self.plugins(), 'exit-build', insert_decl('exit-build'), EXIT_BUILDER_IMPL)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            action = sb.settle(NODE)

        self.assertEqual('settle', action['action'], action)
        self.assertEqual(2, len(sb.dag()['nodes']), 'the skipped offer edited the graph anyway')
        self.assertEqual([NODE], sb.path_nodes(), 'the node was not settled')
        self.assertEqual(NODE2, sb.advance('cyc')['plan']['node_id'],
                         'the ordinary step did not run on')
        lines = [line for line in err.getvalue().splitlines() if line.startswith('WARNING:')]
        self.assertEqual(1, len(lines), f'the plugin did not get exactly one warning: {lines}')
        self.assertIn('plugin exit-build', lines[0])
        self.assertIn('the fixture template wants the process to end', lines[0])


#: A drain plugin with the real face only: the rehearsal has nothing to ask of it, and says so.
NO_PREVIEW_IMPL = '''
def offer(ctx):
    return None
'''

#: A plugin whose two faces differ: the rehearsal answers the preview, the real timing answers the
#: real door -- and the two answers disagree on purpose, so the case can see which door ran.
SPLIT_FACE_IMPL = '''
def offer(ctx):
    return None


def offer_preview(ctx):
    return {'title': 'Rehearsal sees me', 'spec_of': lambda node_id: f'# preview for {node_id}\\n'}
'''

#: A gate whose two faces differ the same way: the rehearsal passes, the real timing refuses.
SPLIT_GATE_IMPL = '''
def check(ctx):
    return 'the fixture gate refuses the real dispatch'


def check_preview(ctx):
    return None
'''


class TestThePreviewDoor(PluginBase):
    """The rehearsal face each door owes beside it (`plugin_host.DOORS`): a reading that writes
    nothing asks `offer_preview` / `check_preview`, and a plugin that ships none is skipped for that
    rehearsal with one WARNING -- it still runs at the real timing. A rehearsal never falls back onto
    the real door, because a real door may write."""

    def test_a_rehearsal_asks_the_preview_face_and_skips_a_plugin_without_one(self):
        """The closing rehearsal (`sw plan --after`, `sw settle --dry-run`) answers through
        `offer_preview`; a plugin with the real face alone contributes nothing there, out loud; the
        same plugin's real timing still asks `offer`."""
        sb = self.drained_line()
        write_plugin(self.plugins(), 'realonly', insert_decl('realonly', timing='cycle_drain'),
                     NO_PREVIEW_IMPL)

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rehearsal = pipeline.plan(sb.root, 'cyc', after=NODE, preview=True)

        self.assertEqual('settle', rehearsal['action'], rehearsal)
        self.assertFalse(rehearsal.get('insertions'),
                         'a rehearsal ran the real door of a plugin that ships no preview')
        self.assertIn('WARNING: plugin realonly has no offer_preview()', err.getvalue())
        self.assertIn('it still runs at the real timing', err.getvalue())

        write_plugin(self.plugins(), 'splitface', insert_decl('splitface', timing='cycle_drain'),
                     SPLIT_FACE_IMPL)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rehearsal = pipeline.plan(sb.root, 'cyc', after=NODE, preview=True)
        self.assertTrue(rehearsal.get('insertions'), 'the rehearsal did not ask the preview face')
        self.assertEqual('Rehearsal sees me', rehearsal['insertions'][0]['title'])

        # and the real timing asks the real door, whose answer here is nothing to say
        settled = sb.settle(NODE)
        self.assertEqual('settle', settled['action'], settled)
        self.assertFalse(settled.get('insertions'), 'the real settle answered with the preview face')
        self.assertNotIn('Rehearsal sees me', [row.get('title') for row in sb.dag()['nodes'].values()],
                         'the preview face inserted into the real settle')

    def test_the_dispatch_rehearsal_asks_the_check_preview(self):
        """`sw dispatch --dry-run` asks the gates' preview faces; a gate that ships the real face
        alone is skipped for the rehearsal out loud, and the real dispatch still meets it."""
        sb = self.finished_head()
        write_plugin(self.plugins(), 'realgate', block_decl('realgate'), BLOCK_IMPL)

        proc = self.cli(sb, 'dispatch', 'cyc', '--dry-run')
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertIn('dry run: nothing was opened', proc.stdout)
        self.assertIn('WARNING: plugin realgate has no check_preview()', proc.stderr)
        self.assertNotIn('a plugin gate blocked', proc.stdout + proc.stderr,
                         'the rehearsal ran the real gate door')

        stub = sb.fake_spawner()
        proc = sb.dispatch(spawner=stub, dry_run=False, check=False)
        self.assertNotEqual(0, proc.returncode, 'the real dispatch was not asked')
        self.assertIn('the fixture gate says not now', proc.stderr)

        # a gate with both faces: the rehearsal answers the preview, which here passes
        write_plugin(self.plugins(), 'splitgate', block_decl('splitgate'), SPLIT_GATE_IMPL)
        proc = self.cli(sb, 'dispatch', 'cyc', '--dry-run')
        self.assertEqual(0, proc.returncode, proc.stdout + proc.stderr)
        self.assertNotIn('a plugin gate blocked', proc.stdout + proc.stderr,
                         'the rehearsal asked the real face of a gate that ships a preview')
