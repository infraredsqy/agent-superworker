"""The standing-instruction account: one account file, two scopes and one retired word, two targets,
two states.

Nothing is injected into a dispatch prompt any more, so `instruction list` IS the instruction channel
-- a session runs it among its first commands and reads where it stands. Where it stands is its own
dispatch claim: the node its dispatch named, said back with `--node`, and the read pins nothing the
account cannot vouch for -- naming no node is standing nowhere, and the answer is the silence. The
owner's views (`--all` / `--live` / `--scope`) see everything and carry no gate. Everything here is
about that account: what it keeps verbatim, which entries a reader can see from where, and what the
owner can take back. The `node` scope is retired: an older account's rows carrying that word stay on
disk, are read by no view, and are counted in the account views.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from cases_base import Base, NODE, NODE2, pipeline  # noqa: E402
from harness import run_dag, run_state_manage  # noqa: E402

__all__ = ['TestInstructionScope', 'TestInstructionTargets', 'TestInstructionAuthority',
           'TestInstructionClaimGate', 'TestInstructionRemoval', 'TestInstructionRevival',
           'TestInstructionMalformedRows']


class TestInstructionScope(Base):
    """Two scopes -- global and cycle -- and the one judgement they carry: where an entry was
    recorded decides who can read it. A third word exists only as retired data."""

    def with_cycle(self, count=1):
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        if count > 1:
            sb.add_node(NODE2, 'another line', mode='auto')
        return sb

    def forge_node_row(self, sb, ins_id='i-0099', node=NODE, text='an old node-scoped constraint',
                       target='stage'):
        """One `scope: node` row, written straight to the account: `add` no longer writes this
        scope, so the only way one exists is that an older tool left it there. Fixture data, never
        a pipeline step."""
        account = sb.read_instructions()
        account.setdefault('instructions', []).append({
            'id': ins_id, 'text': text, 'scope': 'node', 'target': target, 'state': 'live',
            'cycle': None, 'node': node, 'said_by': 'user', 'at': '2026-09-01T00:00:00Z',
            'resolved_at': None, 'note': None})
        (sb.root / '.superworker' / 'instructions.json').write_text(
            json.dumps(account, ensure_ascii=False, indent=2), encoding='utf-8')
        return ins_id

    def test_a_global_entry_is_readable_anywhere(self):
        """Anywhere a reader can claim a position: the read names the node it works, and the
        global reaches it there -- on this line, on another, on no line in particular."""
        sb = self.with_cycle()
        sb.instruct('a global constraint')

        visible = sb.instruct_visible_cli(node=NODE)
        self.assertEqual([i['text'] for i in visible], ['a global constraint'])

    def test_a_cycle_entry_is_readable_while_its_line_carries_work(self):
        """`cycle` is read where the reader names a node the line holds: the entry reaches that
        line's workers exactly, and the node leaving the hand is what takes it out of their
        sight. No status word is involved, because no record carries one."""
        sb = self.with_cycle()
        sb.instruct('a constraint for this line', scope='cycle')

        entry = sb.instruct_list()[0]
        self.assertEqual(entry['scope'], 'cycle')
        self.assertEqual(entry['cycle'], 'cyc')
        self.assertEqual([i['text'] for i in sb.instruct_visible_cli(node=NODE)],
                         ['a constraint for this line'])

        sb.write_signal('cyc', NODE, 'completed', 'done')
        sb.settle(NODE)
        self.assertEqual(sb.instruct_visible_cli(node=NODE), [],
                         'the node left the line\'s hand, and the entry went out of sight with it')

    def test_the_read_follows_the_hand_not_the_gate(self):
        """A line paused at its unapproved checkpoint holds nothing: nobody works a node of its,
        so the entry reaches no reader at all -- named or unnamed. The approval lets the line pin
        its next node, and THAT is what puts the row back within reach: of the next worker the
        line holds, not of the gate."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='checkpoint')
        sb.add_node(NODE2, 'what comes next', mode='auto', deps=[NODE])
        sb.start_cycle(nodes=[NODE, NODE2])
        sb.instruct('a constraint for this line', scope='cycle')

        self.assertEqual([i['text'] for i in sb.instruct_visible_cli(node=NODE)],
                         ['a constraint for this line'],
                         'while the line holds the node, its worker reads the entry')

        sb.write_signal('cyc', NODE, 'completed', 'done')
        sb.settle(NODE)
        self.assertEqual(sb.instruct_visible_cli(node=NODE), [],
                         'the hand is empty while the gate waits, so nobody stands on the line')
        self.assertEqual(sb.instruct_visible_cli(), [],
                         'and no unnamed read invents a position out of the waiting line')

        run_dag(sb.root, 'approve', NODE)
        sb.advance('cyc')
        self.assertEqual(sb.current_node(), NODE2)
        self.assertEqual([i['text'] for i in sb.instruct_visible_cli(node=NODE2)],
                         ['a constraint for this line'],
                         'the approval put the line back to work, and its worker reads again')

    def test_an_entry_records_the_node_the_line_held_as_provenance(self):
        """`add` still writes WHICH node the line held when the sentence was said -- provenance,
        for tracing the sentence back to its conversation. No scope is measured against it: the
        node cell is a fact about the moment, not a visibility level."""
        sb = self.with_cycle()
        sb.instruct('a constraint for this line', scope='cycle')

        entry = sb.instruct_list()[0]
        self.assertEqual(entry['node'], NODE)
        self.assertEqual(entry['scope'], 'cycle', 'the node cell carries no scope of its own')

    def test_add_refuses_the_retired_scope(self):
        """`--scope node` is not a vocabulary word any more: argparse stops the call right there,
        and nothing is written."""
        sb = self.make()
        proc = sb._tool('instruction', 'add', '--text', 'x', '--scope', 'node', check=False,
                        cli=True)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('invalid choice', proc.stderr)
        self.assertEqual(sb.instruct_list(), [])

    def test_a_retired_row_is_read_by_no_view(self):
        """A row an older account wrote with the retired word: skipped by the default view, absent
        from the machine's account view, kept byte for byte on disk."""
        sb = self.with_cycle()
        sb.instruct('a constraint this tool wrote', scope='cycle')
        ins_id = self.forge_node_row(sb)
        before = sb.read_instructions()

        self.assertEqual([i['text'] for i in sb.instruct_visible_cli(node=NODE)],
                         ['a constraint this tool wrote'],
                         'the retired row is not read out beside the live ones')
        self.assertNotIn(ins_id, [r['id'] for r in sb.instruct_list_cli()],
                         'the machine view of the account lists no retired row')
        self.assertEqual(before, sb.read_instructions(), 'a read left the account untouched')

    def test_the_account_views_count_the_retired_rows(self):
        """The one place their existence is said out loud: the human account view appends a tail
        line -- how many sit there, and the one move that takes one off."""
        sb = self.with_cycle()
        self.forge_node_row(sb, ins_id='i-0098', text='old one')
        self.forge_node_row(sb, ins_id='i-0099', text='old two')

        tail = ('(2 more entries on this account carry a retired scope word: kept, read by '
                'no view. sw instruction rm i-0098 takes one off.)')
        human_all = sb._tool('instruction', 'list', '--all', cli=True).stdout
        self.assertIn(tail, human_all)
        self.assertNotIn('old one', human_all.split('(2 more')[0],
                         'the rows themselves are not listed; only the count is')

        self.assertIn(tail,
                      sb._tool('instruction', 'list', '--scope', 'global', cli=True).stdout,
                      'every account view carries the same tail line')

    def test_rm_takes_a_retired_row_off(self):
        """The row is data like any other: the owner's removal works on it, and the tail line goes
        with the row."""
        sb = self.with_cycle()
        ins_id = self.forge_node_row(sb)

        proc = sb.instruct_rm(ins_id, cli=True)

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertNotIn('node', [e['scope'] for e in sb.instruct_list()])
        self.assertNotIn('retired scope word',
                         sb._tool('instruction', 'list', '--all', cli=True).stdout,
                         'nothing retired sits on the account any more')

    def test_a_scoped_list_read_refuses_the_retired_word(self):
        """The flag's vocabulary is the two live scopes: argparse stops the call right there, so
        the retired word cannot even name a view."""
        sb = self.make()

        proc = sb._tool('instruction', 'list', '--scope', 'node', check=False, cli=True)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('invalid choice', proc.stderr)
        self.assertRegex(proc.stderr, r"choose from (?:'global', 'cycle'|global, cycle)\)")

    def test_an_unnamed_read_stands_on_no_line_and_reads_no_lines_entries(self):
        """No name, no position: the read invents nothing out of the running book.

        With two lines running side by side and nothing naming the reader's node, no line is the
        reader's -- and a working rule of one line is nobody else's business, so it is held back
        rather than read out. Silence costs the outside reader nothing; a line's rule in a
        stranger's eyes is the leak. Naming the node pins the line down, and the read follows it."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'another line', mode='auto')
        sb.start_cycle('one', nodes=[NODE])
        sb.start_cycle('two', nodes=[NODE2])
        sb.instruct('constraint of one', scope='cycle', cycle='one')

        self.assertEqual(sb.instruct_visible_cli(), [])
        self.assertEqual([i['text'] for i in sb.instruct_visible_cli(node=NODE)], ['constraint of one'])
        self.assertEqual(sb.instruct_visible_cli(node=NODE2), [])

    def test_the_default_view_is_computed_from_where_the_reader_stands(self):
        """Both scopes at once, read from the node the reader names: the answer is the union of
        what is live from there."""
        sb = self.with_cycle()
        sb.instruct('the global constraint')
        sb.instruct('the constraint for this line', scope='cycle')

        self.assertEqual({i['text'] for i in sb.instruct_visible_cli(node=NODE)},
                         {'the global constraint', 'the constraint for this line'})

    def test_an_unbound_cycle_entry_is_refused(self):
        """An unbound cycle entry would be read as visible everywhere, forever -- the one failure
        the scope exists to prevent."""
        sb = self.make()
        proc = sb._tool('instruction', 'add', '--text', 'x', '--scope', 'cycle', check=False,
                        cli=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('bind', proc.stderr)
        self.assertEqual(sb.instruct_list(), [])

    def test_a_line_can_be_named_by_hand_when_two_are_running(self):
        """Two lines side by side: the state cannot say which one is asking, so the caller names
        the line. The entry is then read from there and from nowhere else."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'another line', mode='auto')
        sb.start_cycle('one', nodes=[NODE])
        sb.start_cycle('two', nodes=[NODE2])
        sb.instruct('only two has this constraint', scope='cycle', cycle='two')

        entry = sb.instruct_list()[0]
        self.assertEqual(entry['cycle'], 'two')
        # Naming the other line's node pins the position to that node (and the line holding it), so the
        # entry -- bound to `two` -- is not read here: the comparison is exact.
        self.assertEqual(sb.instruct_visible_cli(node=NODE), [])
        # `two` is pinned on NODE2 (the second pick), so reading from there lands on `two`.
        self.assertEqual([i['text'] for i in sb.instruct_visible_cli(node=NODE2)],
                         ['only two has this constraint'])

    def test_a_cycle_entry_reaches_its_own_line_only(self):
        """A cycle entry goes to the line it was recorded in. A reader on the other line sees the
        globals and its own cycle's entries, and this one is neither."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.add_node(NODE2, 'another line', mode='auto')
        sb.start_cycle('one', nodes=[NODE])
        sb.start_cycle('two', nodes=[NODE2])
        sb.instruct('constraint of one', scope='cycle', cycle='one')
        sb.instruct('a constraint everyone reads')

        seen_by_two = {i['text'] for i in sb.instruct_visible_cli(node=NODE2)}
        self.assertEqual(seen_by_two, {'a constraint everyone reads'})

    def test_the_account_view_shows_the_rows_and_the_default_view_folds_them(self):
        sb = self.with_cycle()
        sb.instruct('a global constraint')
        rows = sb.instruct_list_cli()
        folded = sb.instruct_visible_cli(node=NODE)

        self.assertEqual(rows[0]['text'], 'a global constraint')
        self.assertIn('id', rows[0])
        self.assertEqual(folded[0]['text'], 'a global constraint')
        self.assertIn('scope', folded[0])

class TestInstructionTargets(Base):
    """Two targets: a constraint every worker must see, and the rhythm read when a step closes."""

    def test_the_two_targets_reach_their_two_readers(self):
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.instruct('a constraint every stage reads', target='stage')
        sb.instruct('a constraint read only at the close', target='boundary')

        targets = {i['text']: i['target'] for i in sb.instruct_list()}
        self.assertEqual(targets, {'a constraint every stage reads': 'stage', 'a constraint read only at the close': 'boundary'})
        # Both are part of the same read: the target says WHO cares, not whether it is live.
        self.assertEqual({i['text'] for i in sb.instruct_visible_cli(node=NODE)},
                         {'a constraint every stage reads', 'a constraint read only at the close'})

    def test_a_target_outside_the_two_is_refused(self):
        sb = self.make()
        proc = sb._tool('instruction', 'add', '--text', 'x', '--target', 'round', check=False,
                        cli=True)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('invalid choice', proc.stderr)


class TestInstructionAuthority(Base):
    """Who may retire an entry, and what a retired one leaves behind."""

    def seeded(self, scope='global', text='a global constraint'):
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.instruct(text, scope=scope)
        return sb, sb.instruct_list()[0]['id']

    def test_resolving_retires_an_entry_without_deleting_it(self):
        sb, ins_id = self.seeded()
        sb.instruct_resolve(ins_id, 'withdrawn')

        self.assertEqual(sb.instruct_visible_cli(node=NODE), [])
        rows = sb.instruct_list_cli()
        self.assertEqual(rows[0]['state'], 'withdrawn')
        self.assertEqual(rows[0]['text'], 'a global constraint')

    def test_the_archive_is_the_state_and_the_moment_and_no_hand(self):
        """Only the owner archives an entry, so the record names no hand for it: the archive writes
        the state and the moment, and a recorded entry never carries the field at all."""
        sb, ins_id = self.seeded()
        self.assertNotIn('resolved_by', sb.instruct_list()[0])

        sb.instruct_resolve(ins_id, 'withdrawn')

        entry = sb.instruct_list()[0]
        self.assertEqual('withdrawn', entry['state'])
        self.assertTrue(entry['resolved_at'])
        self.assertNotIn('resolved_by', entry)

    def test_a_withdrawn_entry_is_still_readable_and_out_of_force(self):
        """Archiving is not deleting: the row stays on the account and stops being read.

        Withdrawing is the owner's move; a scoped entry goes out of sight on its own once its line
        is gone, so the archive keeps the sentence and no verdict about the work is written.
        """
        sb, ins_id = self.seeded(scope='cycle', text='a constraint for this line')
        sb.instruct('a new constraint', scope='cycle', cycle='cyc')
        sb.instruct_resolve(ins_id, 'withdrawn')

        rows = {r['id']: r for r in sb.instruct_list_cli()}
        self.assertEqual(rows[ins_id]['state'], 'withdrawn')
        self.assertEqual(rows[ins_id]['text'], 'a constraint for this line')
        self.assertEqual([i['text'] for i in sb.instruct_visible_cli(node=NODE)], ['a new constraint'])

    def test_the_account_has_only_one_move_left(self):
        """Two states, one of them written by the owner: anything else `resolve` is asked for is
        refused, and the refusal names the word that is left."""
        sb, ins_id = self.seeded()

        proc = sb._tool('instruction', 'resolve', ins_id, '--state', 'done', check=False, cli=True)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('withdrawn', proc.stderr)
        self.assertEqual(sb.instruct_list()[0]['state'], 'live')

    def test_a_resolved_instruction_leaves_the_next_read(self):
        sb, ins_id = self.seeded()
        sb.instruct('the constraint that stays')
        sb.instruct_resolve(ins_id, 'withdrawn')

        self.assertEqual([i['text'] for i in sb.instruct_visible_cli(node=NODE)],
                         ['the constraint that stays'])

    def test_a_prompt_carries_no_instruction_text(self):
        """The channel is `instruction list`, run by the session itself; a box assembled into the
        prompt would only ever be a staler copy of that answer, and a place where a constraint can
        look present while nobody reads it."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.instruct('a constraint that must never reach the prompt')

        action = sb.plan()

        self.assertNotIn('a constraint that must never reach the prompt', action['prompt_text'])
        self.assertNotIn('constraint', action['prompt_text'])

    def test_the_closing_call_leaves_the_account_alone(self):
        sb, ins_id = self.seeded()
        before = sb.read_instructions()
        sb.advance()['plan']
        sb.write_signal('cyc', NODE, 'completed', 'done')
        sb.settle(NODE)

        self.assertEqual(sb.read_instructions(), before)

    def test_the_command_reads_the_project_it_is_told_to(self):
        """`--project` is the whole point of the flag: a session that cd'd away must still read the
        account it means, because an empty wrong-project read looks like "nothing was asked"."""
        sb, ins_id = self.seeded()
        other = self.make()

        proc = run_state_manage(other.root, 'instruction', 'list', '--project', str(sb.root),
                                '--node', NODE)

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn('a global constraint', proc.stdout)
        self.assertTrue((sb.root / '.superworker' / 'instructions.json').exists())


class TestInstructionClaimGate(Base):
    """The visibility gate on the reader's view: an entry reaches the session its dispatch named,
    working the node its line holds, and saying so with `--node`. Nothing else reads out -- not to
    a reader that names no node, not on the strength of a note -- and the owner's views still see
    everything."""

    def with_line(self):
        """One line holding one node, with a standing rule and the line's own rule on the account."""
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.instruct('a rule the whole project counts by')
        sb.instruct('the working rule of this line', scope='cycle')
        return sb

    def test_a_reader_that_names_no_node_reads_empty(self):
        """No name, no position: the live read is the silence -- both scopes -- while the account
        holds live entries. The gate is the reader's, so `--json` answers the same empty."""
        sb = self.with_line()

        self.assertEqual(sb.instruct_visible_cli(), [])
        human = sb._tool('instruction', 'list', cli=True)
        self.assertEqual(human.returncode, 0, human.stderr)
        self.assertIn('No instruction is visible from this step.', human.stdout)
        self.assertIn('(The instruction record has 2 entries', human.stdout,
                      'the count is what keeps the silence from reading as a green light')

    def test_the_dispatched_reader_reads_its_line_and_the_globals(self):
        """The claim: naming the node the dispatch gave you -- and that the line holds -- is what
        opens the read, and it opens onto the globals and the line's own rule, exactly there."""
        sb = self.with_line()

        visible = sb.instruct_visible_cli(node=NODE)
        self.assertEqual([i['text'] for i in visible],
                         ['a rule the whole project counts by', 'the working rule of this line'])

    def test_a_note_claims_nothing(self):
        """The record's session notes are provenance, not claims: a node whose note names a birth
        conversation and a run still grants nothing to an unnamed read. Creating or talking about
        a node is not working it, and no note stands in for the name the read never got."""
        sb = self.with_line()
        pipeline.note_session(sb.root, NODE, 'discussion', 'sess-born')
        pipeline.note_session(sb.root, NODE, 'run', 'sess-run')
        noted = pipeline.session_note(sb.root, NODE)
        self.assertEqual(['sess-born'], [e['session'] for e in noted['discussion']])
        self.assertEqual(['sess-run'], [e['session'] for e in noted['run']])

        self.assertEqual(sb.instruct_visible_cli(), [],
                         'notes on the account open no read; only the name does')

    def test_the_owner_views_are_not_gated(self):
        """`--all`, `--live` and `--scope` are the account: raw rows with ids, everything in force
        -- while the reader's view beside them answers the silence."""
        sb = self.with_line()

        self.assertEqual(sb.instruct_visible_cli(), [])
        rows = sb.instruct_list_cli()
        self.assertEqual({r['text'] for r in rows},
                         {'a rule the whole project counts by', 'the working rule of this line'})
        live = json.loads(run_state_manage(sb.root, 'instruction', 'list', '--json',
                                           '--live').stdout)
        self.assertEqual(len(live), 2, '`--live` is an account view: every live row, gate or no gate')
        globals_ = json.loads(run_state_manage(sb.root, 'instruction', 'list', '--json',
                                               '--scope', 'global').stdout)
        self.assertEqual([r['text'] for r in globals_], ['a rule the whole project counts by'])


class TestInstructionRemoval(Base):
    """Taking an entry off the account: gone from every reading, and a trace the merge holds on."""

    def seeded(self, count=2):
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        for i in range(count):
            sb.instruct(f'constraint {i + 1}')
        return sb, [e['id'] for e in sb.instruct_list()]

    def account_bytes(self, sb) -> str:
        return (sb.root / '.superworker' / 'instructions.json').read_text(encoding='utf-8')

    def test_the_entry_and_its_text_are_gone_from_every_reading(self):
        """Archiving hides an entry from the default view; removal has to leave nothing at all --
        not in the account view, not in its machine twin, not on disk."""
        sb, ids = self.seeded()
        sb.instruct_rm(ids[0])

        self.assertEqual([e['id'] for e in sb.instruct_list()], [ids[1]])
        self.assertEqual([e['id'] for e in sb.instruct_list_cli()], [ids[1]])       # --all --json
        self.assertEqual([e['id'] for e in sb.instruct_visible_cli(node=NODE)], [ids[1]])  # the reader's view
        human_all = sb._tool('instruction', 'list', '--all', cli=True).stdout
        self.assertNotIn(ids[0], human_all)
        self.assertNotIn('constraint 1', human_all)
        self.assertNotIn('constraint 1', self.account_bytes(sb))

    def test_what_stays_is_the_id_and_the_moment_and_no_state_word(self):
        """A removal is not a third state: the trace is bookkeeping, and the account's own
        vocabulary is untouched by it."""
        sb, ids = self.seeded()
        sb.instruct_rm(ids[0])

        traces = sb.read_instructions()['removed']
        self.assertEqual([{'id': ids[0], 'at': traces[0]['at']}], traces)
        self.assertTrue(traces[0]['at'])
        self.assertEqual('live', [e for e in sb.instruct_list() if e['id'] == ids[1]][0]['state'])

    def test_the_id_of_a_removed_entry_is_not_minted_again(self):
        """The id is what tells one machine's account from another's across a merge. Counting the
        list would hand the number that just went away to the next entry added."""
        sb, ids = self.seeded()
        sb.instruct_rm(ids[1])

        sb.instruct('the next constraint recorded')

        self.assertEqual([e['id'] for e in sb.instruct_list()], [ids[0], 'i-0003'])

    def test_the_sentence_is_printed_before_it_goes(self):
        """After the write there is nothing left to compare against: the one reading that proves
        the caller and the tool meant the same entry has to come first."""
        sb, ids = self.seeded()

        proc = sb.instruct_rm(ids[0], cli=True)

        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn(ids[0], proc.stdout)
        self.assertIn('constraint 1', proc.stdout)

    def test_an_archived_entry_can_still_be_taken_off(self):
        """The two owner moves are independent: an archive that turned out to be the wrong call is
        not a reason to keep the sentence on the account."""
        sb, ids = self.seeded()
        sb.instruct_resolve(ids[0], 'withdrawn')

        sb.instruct_rm(ids[0], cli=True)

        self.assertEqual([e['id'] for e in sb.instruct_list()], [ids[1]])
        self.assertNotIn('constraint 1', self.account_bytes(sb))

    def test_an_id_the_account_never_had_is_refused(self):
        sb, ids = self.seeded()

        proc = sb.instruct_rm('i-9999', check=False, cli=True)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('no instruction', proc.stderr)
        self.assertIn('i-9999', proc.stderr)
        self.assertEqual([e['id'] for e in sb.instruct_list()], ids)

    def test_removing_one_that_is_already_off_names_the_trace(self):
        """A second removal is not "no such entry": the id is known, and the answer says which
        move already happened to it."""
        sb, ids = self.seeded()
        sb.instruct_rm(ids[0], cli=True)
        before = sb.read_instructions()

        proc = sb.instruct_rm(ids[0], check=False, cli=True)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('was removed', proc.stderr)
        self.assertIn(ids[0], proc.stderr)
        self.assertEqual(before, sb.read_instructions())


class TestInstructionRevival(Base):
    """Putting an archived entry back in force: the state moves, the record's shape does not."""

    def archived(self, text='a global constraint'):
        sb = self.make()
        sb.add_node(NODE, 'UI design', mode='auto')
        sb.start_cycle()
        sb.instruct(text)
        ins_id = sb.instruct_list()[0]['id']
        sb.instruct_resolve(ins_id, 'withdrawn', note='shelved it back then')
        return sb, ins_id

    def test_reviving_puts_an_archived_entry_back_in_force(self):
        sb, ins_id = self.archived()

        proc = sb.instruct_revive(ins_id, cli=True)

        self.assertEqual(proc.returncode, 0, proc.stderr)
        entry = sb.instruct_list()[0]
        self.assertEqual('live', entry['state'])
        self.assertIsNone(entry['resolved_at'])
        self.assertNotIn('resolved_by', entry)
        self.assertEqual([ins_id], [i['id'] for i in sb.instruct_visible_cli(node=NODE)])
        self.assertIn('a global constraint',
                      sb._tool('instruction', 'list', '--node', NODE, cli=True).stdout)

    def test_an_entry_that_is_already_live_is_refused(self):
        sb, ins_id = self.archived()
        sb.instruct_revive(ins_id, cli=True)
        before = sb.read_instructions()

        proc = sb.instruct_revive(ins_id, check=False, cli=True)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('already live', proc.stderr)
        self.assertEqual(before, sb.read_instructions())

    def test_an_id_the_account_never_had_is_refused(self):
        sb, ins_id = self.archived()

        proc = sb.instruct_revive('i-9999', check=False, cli=True)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('no instruction', proc.stderr)
        self.assertEqual('withdrawn', sb.instruct_list()[0]['state'])

    def test_a_removed_entry_is_not_brought_back_by_putting_it_back(self):
        """Removal is off the account, not archived on it: the trace has no sentence left, and
        reviving must not invent one."""
        sb, ins_id = self.archived()
        sb.instruct_rm(ins_id, cli=True)

        proc = sb.instruct_revive(ins_id, check=False, cli=True)

        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('was removed', proc.stderr)
        self.assertEqual(sb.instruct_list(), [])
        self.assertNotIn('a global constraint',
                         (sb.root / '.superworker' / 'instructions.json').read_text(encoding='utf-8'))


class TestInstructionMalformedRows(Base):
    """A row that is not an entry at all (a `null`, or not an object): every read skips it the way
    `locate` does -- no view dereferences it -- and the account views say out loud, in one tail
    line, that it sits there. An id it cannot carry never existed on this account.
    """

    def forge_malformed_rows(self, sb):
        """Two rows a hand-edited account can carry, written straight to the file: fixture data,
        never a pipeline step."""
        account = sb.read_instructions()
        account['instructions'].extend([None, 'a plain string row'])
        (sb.root / '.superworker' / 'instructions.json').write_text(
            json.dumps(account, ensure_ascii=False, indent=2), encoding='utf-8')

    def test_a_row_that_is_not_an_entry_is_skipped_and_counted(self):
        sb = self.make()
        sb.instruct('a global constraint')
        self.forge_malformed_rows(sb)

        account = run_state_manage(sb.root, 'instruction', 'list', '--all')
        self.assertEqual(0, account.returncode, account.stderr)
        self.assertIn('i-0001', account.stdout, 'the well-formed rows answer as they always did')
        self.assertIn('(2 rows on this account are not an entry at all -- a null or a non-object, '
                      'skipped by every read. No verb reaches it; clean the record by hand.)',
                      account.stdout)
        self.assertEqual(['a global constraint'],
                         [i['text'] for i in sb.instruct_visible_cli(node=NODE)],
                         'the reader\'s view weighs entries, not shapes')

        resolve = run_state_manage(sb.root, 'instruction', 'resolve', 'a plain string row',
                                   '--state', 'withdrawn', check=False)
        self.assertNotEqual(0, resolve.returncode)
        self.assertIn('no instruction', resolve.stderr,
                      'an id a malformed row cannot carry never existed on this account')
