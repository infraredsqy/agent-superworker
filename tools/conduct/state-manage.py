#!/usr/bin/env python3
"""Manage the conduct pipeline's state: one directory, `.superworker/`, per project.

This is the tool's one writer: the cycle book, the signals and the standing instructions all go out
through here, so a session never reads or writes raw JSON itself. (The graph is `dag-manage.py`'s own
record, with its own writer.) Two gates come with that: the ledger lock, held across each mutating
command's read-modify-write, and `require_initialized` -- nothing writes a `.superworker/` this tool never
init'ed.

`--help` is the list of verbs, their flags and their values. This file owns the parser and the one
route from a parsed line to the call that answers it; the machinery behind each verb is the package
next door (`state/`, whose `__init__` names every layer).
"""

import argparse
import importlib.util
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent      # the conduct tool directory: the entry sits at its top
CONDUCT = HERE


# ═══════════════════════════════════════════════════════════════════════════════
#  Loading a neighbouring file, and the implementation package
# ═══════════════════════════════════════════════════════════════════════════════

# Bootstrap: the loader too is taken by path, so this passage has to travel with every file
# (see `shared/loader.py`).
SHARED = CONDUCT.parent / 'shared'

_LOADER = None


def _loader():
    """`tools/shared/loader.py`: the one loader, for the modules this tree keeps outside `shared/`."""
    global _LOADER
    if _LOADER is None:
        spec = importlib.util.spec_from_file_location('sw_shared_loader', SHARED / 'loader.py')
        _LOADER = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_LOADER)
    return _LOADER


def _tool_path(env_var: str, default):
    """`tools/shared/toolpath.py`: `<env var>` when it is set, else the neighbour this tree ships.

    One rule for every part of this tree a file points at, resolved by one implementation: a review
    draft or a drill copy names the part it wants with that part's variable, and no file grows a
    second search path of its own.
    """
    toolpath = _loader().load_shared('toolpath')
    return toolpath.tool_path(env_var, default)


#: The implementation package this file reads and writes: in the shipped tree it is the `state/`
#: next door, while a draft or a drill copy points `DSH_CONDUCT_STATE_DIR` at the real tool's copy.
STATE_PKG = _tool_path('DSH_CONDUCT_STATE_DIR', CONDUCT / 'state')


def _load_impl():
    """Load `state/` by path, fresh, and hand it back.

    By PATH, not by name, and with the name dropped from `sys.modules` first: this file is loaded
    more than once in a process -- the test harness loads a fresh copy per sandbox, so that two
    throwaway projects never share one `.superworker/` -- and a by-name import would hand the second copy
    the first copy's package, and its paths with it. Inside the package, `from . import store`
    resolves through the registration the load makes.

    Where the package IS comes from `STATE_PKG`: the neighbour of the shipped tree, or
    `DSH_CONDUCT_STATE_DIR` for a tree that keeps its conduct scripts somewhere else -- the same rule
    and the same variable the merge driver resolves its copy of this package with.
    """
    pkg = 'pf_state'
    return _loader().load_by_path(pkg, STATE_PKG / '__init__.py',
                                  package_dir=STATE_PKG, register=True, fresh=True)


_impl = _load_impl()

# Everything the package exports, reachable from here: `python state-manage.py <verb>` and a caller
# that loads this module in process see one flat surface -- exactly the one this file offered at
# module scope before the split. `.superworker/` itself is deliberately not among them: it belongs to
# `store` and is read at call time, and `bind_paths` is how a caller aims this copy at a project.
globals().update({name: getattr(_impl, name) for name in _impl.__all__})


class _PlanHelp(argparse.Action):
    """`plan --help`: the contract text on the tail of the help, which is only computable by really printing.

    `_render_contract` has to load the pipeline package by path (`_load_pipeline`), so it hangs off the
    printing moment -- building the parser would otherwise make every state-manage command carry that
    load for nothing. The judgement is that the parser itself picked this action: whichever `--help` was
    picked is the one printing.
    """

    def __init__(self, option_strings, dest, default=argparse.SUPPRESS,
                 help='Print `plan`\'s help (the tail carries the full set of actions)'):
        # `dest` is the one argparse computes for itself (`'help'`): a reader of the parser recognizes
        # this help action by it, and this action's whole job is to print the help.
        super().__init__(option_strings, dest, nargs=0, default=default, help=help)

    def __call__(self, parser, namespace, values, option_string=None):
        parser.epilog = _load_pipeline()._render_contract()
        parser.print_help()
        parser.exit()


def _target_layer(args) -> str:
    """Which layer a write names: `--global` / `--cycle` / `--node`, and the project layer otherwise.

    `set` and `unset` write exactly one layer, so the three flags are mutually exclusive on the
    parser: two of them at once would leave "which layer did I just write" without an answer.
    """
    if getattr(args, 'global_', False):
        return 'global'
    if getattr(args, 'cycle', None):
        return 'cycle'
    if getattr(args, 'node', None):
        return 'node'
    return 'project'


#: The one routing table: a parsed args object becomes one call, all of it here. The key is
#: `(top-level verb, subverb)` -- a leaf verb's subverb is None. Adding a verb means adding one line;
#: leaf verbs and the three groups of subverbs read the same table.
#:
#: Each line reads only the fields the parser hands over: defaults live on the parser (which flag of
#: which command is `--help` itself), and this table does not restate them -- restating is two sources
#: for one thing, and changing one while forgetting the other forks that command's behaviour from its
#: `--help`.
_ROUTES = {
    ('init', None): lambda a: cmd_init(a.project, a.own_repo, a.preset),
    ('register', None): lambda a: cmd_register(a.project),
    ('migrate', None): lambda a: cmd_migrate(a.generation, a.project, a.home),
    ('clean-temp', None): lambda a: cmd_clean_temp(a.project, a.node, a.yes, a.force),
    ('fork-worktree', None): lambda a: cmd_fork_worktree(a.node),
    ('plan', None): cmd_plan,
    ('hold', None): cmd_hold,
    ('settle', None): cmd_settle,
    ('advance', None): cmd_advance,
    ('dispatch', None): cmd_dispatch,

    ('cycle', 'create'): lambda a: cmd_cycle_create(a.id, a.title),
    ('cycle', 'start'): lambda a: cmd_cycle_start(a.id, a.title, a.nodes, a.parallel),
    ('cycle', 'add'): lambda a: cmd_cycle_add(a.id, a.node),
    ('cycle', 'pause'): lambda a: cmd_cycle_pause(a.id),
    ('cycle', 'resume'): lambda a: cmd_cycle_resume(a.id),
    ('cycle', 'rename'): lambda a: cmd_cycle_rename(a.id, a.title),
    ('cycle', 'list'): lambda a: cmd_cycle_list(),
    ('cycle', 'current'): lambda a: cmd_cycle_current(),
    ('cycle', 'show'): lambda a: cmd_cycle_show(a.id, a.node),
    ('cycle', 'close'): lambda a: cmd_cycle_close(a.id, a.node, a.result),
    ('cycle', 'retry'): lambda a: cmd_cycle_retry(a.id, a.node, a.summary, a.drop),
    ('cycle', 'rm'): lambda a: cmd_cycle_remove(a.id),

    ('instruction', 'add'): lambda a: cmd_instruction_add(a.text, a.scope, a.target, a.said_by,
                                                          a.note, a.cycle),
    ('instruction', 'list'): lambda a: cmd_instruction_list(a.json, a.live, a.project, a.scope,
                                                            a.all_entries, a.node),
    ('instruction', 'resolve'): lambda a: cmd_instruction_resolve(a.ins_id, a.state, a.note,
                                                                  a.project),
    ('instruction', 'rm'): lambda a: cmd_instruction_rm(a.ins_id, a.project),
    ('instruction', 'revive'): lambda a: cmd_instruction_revive(a.ins_id, a.project),

    ('config', 'list'): lambda a: cmd_config_list(a.project, a.cycle, a.node, a.global_),
    ('config', 'get'): lambda a: cmd_config_get(a.key, a.project, a.cycle, a.node, a.global_),
    ('config', 'set'): lambda a: cmd_config_set(a.key, a.value, _target_layer(a), a.project,
                                                a.cycle, a.node),
    ('config', 'unset'): lambda a: cmd_config_unset(a.key, _target_layer(a), a.project,
                                                    a.cycle, a.node),
    ('config', 'describe'): lambda a: cmd_config_describe(a.key, a.project, a.cycle, a.node,
                                                          a.global_, a.all, a.verbose),

    ('session', 'show'): lambda a: cmd_session_show(a.node, a.project, a.json),
    ('session', 'list'): lambda a: cmd_session_list(a.project, a.json),
    ('session', 'import'): lambda a: cmd_session_import(a.project, a.dry_run),
}


def route(args) -> None:
    """One command line becomes one call -- this tool's only dispatch.

    `args.command` is the top-level verb and `<verb>_command` is that group's subverb (a leaf verb has
    none). Not finding it in the table has exactly two cases: a group with no subverb, or a word the
    parser does not know at all -- both are reported from here, with one wording.
    """
    verb = getattr(args, 'command', None)
    sub = getattr(args, f'{verb}_command', None) if verb else None
    fn = _ROUTES.get((verb, sub))
    if fn is not None:
        fn(args)
        return
    subs = [s for (v, s) in _ROUTES if v == verb and s]
    if subs:
        print(f'usage: state-manage.py {verb} {{{"|".join(subs)}}} ...', file=sys.stderr)
    else:
        print('usage: state-manage.py <verb> ... (verbs, flags and values: --help)', file=sys.stderr)
    sys.exit(1)


def main(argv=None) -> None:
    # stdout is for a caller to parse and stderr is the error text a human reads. Both streams go by
    # UTF-8: otherwise the console code page (GBK by default on this machine) writes the bytes wrong,
    # and a parent process decoding them as UTF-8 blows up on its read thread.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    argv = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description='Manage conduct pipeline state')
    sub = parser.add_subparsers(dest='command')

    p_cyc = sub.add_parser(
        'cycle',
        help='One line of work: create / start / add / pause / resume / rename / list / current '
             '/ show / close / retry / rm',
        description='A cycle is one line of work over an explicitly colored subgraph: the nodes it '
                    'owns live in its `nodes` set, it schedules only inside that set by DAG '
                    'dependency order, and it records each step it walks. This group owns the line '
                    'itself -- its identity, its policies, and the path it has walked. Which nodes '
                    'it holds is the `hold` '
                    'word\'s business; which nodes it owns is `cycle add` (and, on one line at a '
                    'time, the claim itself). A line runs while it holds nodes and waits while a '
                    'stop gate stands -- `cycle pause` / `cycle resume` is the one stored state '
                    'word, everything else is derived. Claiming a node is not here: `sw hold` is '
                    'its own word.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    cyc_sub = p_cyc.add_subparsers(dest='cycle_command')

    p_cc = cyc_sub.add_parser('create', help='Create a line, coloring nothing in yet')
    p_cc.add_argument('id')
    p_cc.add_argument('--title', help='Cycle title (auto-generated if omitted)')

    p_cst_ = cyc_sub.add_parser(
        'start',
        help='Create a line, color its opening nodes in, pin the ready ones (one command for the '
             'launcher). Refuses when nothing among --nodes can be pinned')
    p_cst_.add_argument('id')
    p_cst_.add_argument('--title', default=None, help='The user\'s words, verbatim')
    p_cst_.add_argument('--nodes', required=True, metavar='ID1,ID2,…',
                        help='The nodes to color into this line -- its first subgraph, and the '
                             'only nodes it will ever schedule. Required: ownership is explicit '
                             'from birth. The ready ones among them are pinned (todo, every '
                             'dependency delivered, held by no other line), up to the line\'s '
                             'width; a start that cannot pin one refuses, and no line stands')
    p_cst_.add_argument('--parallel', default=None,
                        help='How many nodes this line holds and runs at once: pin that many of '
                             'the ready set right here, and write it down as the line\'s '
                             '`parallel` knob (same slot `sw config set parallel <n> --cycle <id>` '
                             'writes). A positive integer, or `off` to read the width off the '
                             'chain (the project layer, then the machine layer, then 1)')

    p_cad = cyc_sub.add_parser(
        'add',
        help='Color nodes into one line\'s subgraph -- the way an unassigned node is taken in')
    p_cad.add_argument('id')
    p_cad.add_argument('node', nargs='+', metavar='NODE',
                       help='The node (or nodes) to color in; a delivered node is refused, and '
                            'one unfinished node belongs to one line at a time')

    p_cpa = cyc_sub.add_parser('pause',
                               help='Put one line on pause: it claims and opens nothing new (what '
                                    'it holds keeps settling). Idempotent')
    p_cpa.add_argument('id')
    p_cre = cyc_sub.add_parser('resume', help='Take one line off pause. Idempotent')
    p_cre.add_argument('id')

    p_crn = cyc_sub.add_parser('rename', help='Rename an existing cycle')
    p_crn.add_argument('id')
    p_crn.add_argument('--title', required=True, help='New title')

    cyc_sub.add_parser('list',
                       help='Show every line with its derived state (running / waiting / paused / '
                            'archived / idle)')
    cyc_sub.add_parser('current',
                       help='Show the lines running, paused, or waiting on a human, each with the '
                            'nodes in its hand (idle and archived lines are left out)')

    p_csh = cyc_sub.add_parser('show', help="One node's standing in a cycle: signal + path step")
    p_csh.add_argument('id')
    p_csh.add_argument('node')

    p_ccl = cyc_sub.add_parser('close',
                               help="Record the step on the cycle's path and let the node go")
    p_ccl.add_argument('id')
    p_ccl.add_argument('node')
    p_ccl.add_argument('--result', required=True, choices=sorted(VALID_NODE_RESULTS),
                       help='completed | failed | stopped (what the worker reported)')

    p_crt = cyc_sub.add_parser('retry',
                               help='Take a node signal out of the way (retries): rewrite it as '
                                    'pending, or --drop to leave no ticket at all')
    p_crt.add_argument('id')
    p_crt.add_argument('node')
    p_crt.add_argument('--summary', help='Why the node was restarted')
    p_crt.add_argument('--drop', action='store_true',
                       help='Leave no ticket at all. A `pending` ticket is a red light: `plan` '
                            'waits on it forever, so dropping it is what lets the retry be '
                            'dispatched')

    p_crm = cyc_sub.add_parser(
        'rm',
        help='Remove unstarted cycle(s) from state.json (all-or-nothing batch)',
        description='Remove one or more unstarted cycles from `state.json` (all-or-nothing '
                    'batch). Refuses any cycle holding nodes, carrying walked `path` history, '
                    'or already `archived`. Colored-but-unstarted nodes return to `unassigned`, '
                    '`current` is cleared if pointed at a removed cycle, and removed ids may be '
                    'reused.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_crm.add_argument('id', nargs='+', metavar='ID', help='Cycle id(s) to remove')

    # `--scope`'s candidate set comes from the same source as its judgement: `SCOPES` lives on the
    # pipeline's side, and taking it means loading that module by path once. That load tax cannot be
    # deferred -- argparse iterates `choices` at the `add_argument` step to build the metavar, so every
    # command pays it (a dozen milliseconds). What it buys is that the value list `--help` prints cannot
    # drift from the judgement; both `--scope` flags (`instruction add` and `list`) share this one copy.
    scope_choices = list(valid_scopes())

    p_ins = sub.add_parser(
        'instruction', help='Standing user instructions (one account, two states)',
        description='Two scopes. Whether an entry can be read is decided by WHERE it was recorded, '
                    'not by anyone remembering to resolve it: global = readable from any position '
                    'a reader can claim; cycle = readable from the sessions working the line it '
                    'was recorded on -- the reader says where it stands with --node -- and from '
                    'nowhere else. `add` binds '
                    'the line from the state, or takes the binding from `--cycle` when the state '
                    'cannot name one (two lines running side by side); a cycle entry with nothing '
                    'to bind to is refused, because an unbound entry is read as visible everywhere '
                    'and never goes out of sight. Nothing is injected into a dispatch prompt: '
                    '`list` is how a session reads the account, and running it among its first '
                    'commands is what makes an instruction reach it. The account has two states -- '
                    'in force and archived -- and only the owner moves an entry off it: `resolve` '
                    'archives one (the sentence stays on the account and stops being read), `rm` '
                    'takes one away text and all, and `revive` puts an archived one back. An entry '
                    'whose scope has run out goes out of sight on its own, with nothing to write. '
                    'An older account may still carry the retired `node` scope word: those rows '
                    'are kept on disk and counted in the account views, read by no view.')
    ins_sub = p_ins.add_subparsers(dest='instruction_command')
    p_ia = ins_sub.add_parser('add', help='Append one instruction, verbatim')
    p_ia.add_argument('--text', required=True, help='The sentence, EXACTLY as the user said it')
    p_ia.add_argument('--scope', dest='scope', default='global', choices=scope_choices,
                      help='Where this instruction is visible from (`instruction --help`): global = '
                           'everywhere; cycle = the line it is recorded on, out of sight once that '
                           'line stands empty. The line it binds to comes from the state, or from '
                           '--cycle when the state cannot name one; a cycle entry that nothing '
                           'binds is refused. (default: global -- the noisy side of a coin flip is '
                           'the safe one)')
    p_ia.add_argument('--cycle', default=None,
                      help='The line this entry belongs to. Needed while two lines run side by '
                           'side, where the state has no single current one; a cycle-scoped entry '
                           'with nothing to bind to is refused (it would be read as visible '
                           'everywhere, forever). Default: the single running line')
    p_ia.add_argument('--target', choices=list(VALID_TARGETS), default='stage',
                      help='stage = a constraint every worker must see; boundary = rhythm, read '
                           'only when a node closes (default: stage)')
    p_ia.add_argument('--said-by', default='user')
    p_ia.add_argument('--note', default=None)
    p_il = ins_sub.add_parser(
        'list', help='What the user asked for, as seen from where you stand (the instruction '
                     'channel: nothing is injected into a prompt)',
        description='This is how an instruction reaches a session: run it among your first commands '
                    'and read the answer. The default output is computed from where YOU stand -- '
                    'the node your dispatch named, said back with --node <id>: a cycle entry goes '
                    'to the line whose hand holds that node and to nobody else, and naming no node '
                    'reads as empty (the account invents no position, so a session the dispatch '
                    'never named carries not one byte) -- as plain sentences, with ids and '
                    'bookkeeping folded away. `--json` is the same answer for a machine (an empty '
                    'array when there is nothing). `--all`, `--live` and `--scope` ask for the '
                    'ACCOUNT instead: the raw rows (archived entries included when `--all` says '
                    'so), with rows carrying a retired scope word counted in one tail line -- the '
                    'owner\'s face, and no gate applies to it.')
    p_il.add_argument('--json', action='store_true')
    p_il.add_argument('--live', action='store_true',
                      help='Account view: only the entries whose state is live')
    p_il.add_argument('--all', dest='all_entries', action='store_true',
                      help='Account view: the whole account, archived entries included')
    p_il.add_argument('--scope', dest='scope', default=None, choices=scope_choices,
                      help='Account view narrowed to one scope. `--scope global` reads out the '
                           'global entries')
    p_il.add_argument('--project', default=None,
                      help='Project root. Default: the current directory. Pass it explicitly when '
                           'your cwd may not be the project root -- the ledger root is resolved at '
                           'import time, so a wrong cwd silently reads an empty account')
    p_il.add_argument('--node', default=None,
                      help='The DAG node you work -- what your dispatch named you. It pins the '
                           'line whose hand holds it (`cycle` entries go to that line only); a '
                           'node nobody holds pins nothing, and without the flag the read answers '
                           'empty. Default: not asked')
    p_ir = ins_sub.add_parser(
        'resolve', help='Archive one instruction (only the owner puts it out of force)')
    p_ir.add_argument('ins_id')
    p_ir.add_argument('--state', required=True, choices=['withdrawn'],
                      help='withdrawn = the entry is archived: it stays on the account and stops '
                           'being read, and the archive writes the state and the moment, nothing '
                           'else. It is the only move `resolve` has, and only the owner makes it -- '
                           'a live entry is not marked with an outcome, and a cycle entry goes '
                           'out of sight on its own when its line stops carrying work')
    p_ir.add_argument('--note', default=None)
    p_ir.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_irm = ins_sub.add_parser(
        'rm', help='Take one instruction off the account, text and all (only the owner removes one)',
        description='The owner takes an entry away: the sentence is printed first, then the entry and '
                    'its text leave the account. What stays is the id and the moment -- the trace the '
                    'ledger merge holds the removal on, so a pull from a machine that still has the '
                    'entry does not bring it back, and so the id is never handed out again. No view '
                    'of the account shows a trace, and this is not a third state. `resolve` is the '
                    'other move: an archived entry keeps its sentence and stops being read.')
    p_irm.add_argument('ins_id')
    p_irm.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_irv = ins_sub.add_parser(
        'revive', help='Put an archived instruction back in force (only the owner puts one back)',
        description='The owner undoes an archive: the entry goes back to `live`, and the moment the '
                    'archive wrote is cleared back to the shape an added entry has, so the merged '
                    'record stays one act. An entry that is already live is refused, and so is an id '
                    'the account does not have: a removed entry is off the account for good, and '
                    'putting one back is not how a removal is undone.')
    p_irv.add_argument('ins_id')
    p_irv.add_argument('--project', default=None, help='Project root (default: current directory)')

    p_cfg = sub.add_parser(
        'config',
        help="One knob on one chain: factory default, then global, project, this line and this "
             "node -- the narrowest layer that states it wins. The line's `when_shelved`, "
             "`parallel` and `worktree_mode` take the line layer and the two wide ones "
             "(`config set <key> <value> --cycle <id>` writes a line's own), while `model` takes "
             "the line layer and the project layer",
        description="Every setting is a knob with a kind, and one chain: this node -> this line -> "
                    'this project -> this machine -> factory default. Narrower layers cover wider '
                    'ones, and the same name may be stated on several layers at once: the '
                    'resolution is deterministic, and `list` says which layer each value in force '
                    'came from; `describe <key>` says the same for one knob, and `get` prints the '
                    'value alone. The table is the built-in settings plus every knob the '
                    'installed plugins declare -- `list` prints it as one JSON document, and a '
                    'name nobody declares is refused. Not every knob takes every layer, and '
                    'each cell names its own: `max_agents` and `answer` take '
                    'the two wide layers (project, global); `starter_preset` takes the global '
                    'layer alone; `when_shelved`, `parallel` and `worktree_mode` take cycle, '
                    'project, global -- a wide read answers what a line inherits and `--cycle '
                    '<id>` carries the line\'s own on top; `node_review_rounds` and '
                    '`on_review_limit` take all four; `model` takes cycle and project (the wide '
                    'read answers the route this line inherits); `spawner` takes only the line '
                    'layer (`--cycle <id>`). A plugin\'s knob takes all four by default unless its '
                    'declaration narrows the set. The two file '
                    'layers are `~/.superworker/config.json` (global: travels with the person and '
                    'the machine, never generated for you) and `<project>/.superworker/'
                    'config.json` (travels with the project; `init` lands the starter preset\'s '
                    'fields there); the '
                    'two narrow ones ride on the cycle record and on one node\'s own '
                    '`config.json`. `set` stores a value and `unset` drops that one layer\'s entry '
                    '-- a switch is turned off by setting `off`, while dropping its entry is '
                    '`unset`; for a number / integer / word whose vocabulary excludes `off`, `off` '
                    'is not a value, and `unset` is the only way off. `set` / `unset` write '
                    'exactly one layer: the project layer unless --global / --cycle / --node says '
                    'otherwise.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    cfg_sub = p_cfg.add_subparsers(dest='config_command')
    knob_choices = sorted(knobs.specs())
    p_cfg_list = cfg_sub.add_parser('list',
                                    help='Every knob\'s effective value and its source, as one '
                                         'JSON document')
    p_cfg_list.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_cfg_list.add_argument('--cycle', default=None,
                            help='Read this line\'s layer too (a cycle id): what that line sees, '
                                 'its own policies included')
    p_cfg_list.add_argument('--node', default=None,
                            help='Read this node\'s layer too (a node id): what that node\'s run '
                                 'sees')
    p_cfg_list.add_argument('--global', dest='global_', action='store_true',
                            help='Read the machine layer alone (~/.superworker/config.json): the '
                                 'person\'s own default, before any project states anything')
    p_cfg_get = cfg_sub.add_parser('get', help='Print one effective value, and nothing else')
    p_cfg_get.add_argument('key', choices=knob_choices)
    p_cfg_get.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_cfg_get.add_argument('--cycle', default=None,
                           help='Read this line\'s layer too (a cycle id)')
    p_cfg_get.add_argument('--node', default=None,
                           help='Read this node\'s layer too (a node id)')
    p_cfg_get.add_argument('--global', dest='global_', action='store_true',
                           help='Read the machine layer alone (~/.superworker/config.json)')
    p_cfg_set = cfg_sub.add_parser(
        'set',
        help='Write one value into exactly one layer (the project layer by default)',
        description='Write one value into exactly one layer: the project layer by default, or '
                    '--global / --cycle <id> / --node <id>. A key whose cell does not take the '
                    'target layer is refused by the write, naming the layers it does take -- '
                    'a line-only knob such as `spawner` needs `--cycle <id>`, and a global-only '
                    'one such as `starter_preset` needs `--global`.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_cfg_set.add_argument('key', choices=knob_choices)
    p_cfg_set.add_argument('value')
    set_layer = p_cfg_set.add_mutually_exclusive_group()
    set_layer.add_argument('--global', dest='global_', action='store_true',
                           help='Write the global layer (~/.superworker/config.json) instead of the project one')
    set_layer.add_argument('--cycle', default=None,
                           help='Write this line\'s layer instead (a cycle id): the value rides on '
                                'the cycle record, whose one writer takes it')
    set_layer.add_argument('--node', default=None,
                           help='Write this node\'s layer instead (a node id): '
                                '`.superworker/nodes/<id>/config.json`')
    p_cfg_set.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_cfg_unset = cfg_sub.add_parser(
        'unset',
        help='Drop one override, letting the next wider layer take over again',
        description='Drop one override from exactly one layer: the project layer by default, or '
                    '--global / --cycle <id> / --node <id>, letting the next wider layer take '
                    'over again. A key whose cell does not take the target layer is refused -- '
                    'a line-only knob such as `spawner` needs `--cycle <id>`, and a global-only '
                    'one such as `starter_preset` needs `--global`.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_cfg_unset.add_argument('key', choices=knob_choices)
    unset_layer = p_cfg_unset.add_mutually_exclusive_group()
    unset_layer.add_argument('--global', dest='global_', action='store_true',
                             help='Drop it from the global layer instead of the project one')
    unset_layer.add_argument('--cycle', default=None,
                             help='Drop it from this line\'s layer instead (a cycle id)')
    unset_layer.add_argument('--node', default=None,
                             help='Drop it from this node\'s layer instead (a node id)')
    p_cfg_unset.add_argument('--project', default=None, help='Project root (default: current directory)')

    p_cfg_desc = cfg_sub.add_parser(
        'describe',
        help='One scope\'s knobs in force (type, default, layers, value and source), plus the '
             'guides that hold; --verbose adds the meanings',
        description='One scope\'s knobs in force, and the guides that hold here. With no keys: '
                    'every knob active in the named scope -- its kind and legal values, default, '
                    'accepted layers, and the value in force with the layer it came from. A '
                    'knob\'s one-line meaning is the half a caller asking for a value already '
                    'has (the skill that sent the read carries it), so the default answer leaves '
                    'it out and `--verbose` adds it back, with the summaries beside the guides. '
                    'Dormant knobs stay out of it (a plugin whose `requires` '
                    'parent is off, so `code = off` silences the kit that hangs below it; '
                    '`on_review_limit` under `node_review_rounds = 0`), while the top switch '
                    'itself (`code`, `node_review_rounds`, `worktree_mode`) stays listed whatever '
                    'it reads. Naming keys answers exactly those; an unknown key is refused, and a '
                    'named key dormant here prints marked `(inactive: ...)`. `--all` lists every '
                     'known knob. The `guides:` block at the end names the absolute paths of the '
                     'guides in force for the session reading them (a role card declared for a '
                     'subagent is not among them); none in force, no block.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_cfg_desc.add_argument('key', nargs='*', metavar='KEY', choices=knob_choices,
                            help='The knob(s) to describe; unknown names are refused')
    p_cfg_desc.add_argument('--project', default=None, help='Project root (default: current directory)')
    desc_layers = p_cfg_desc.add_mutually_exclusive_group()
    desc_layers.add_argument('--cycle', default=None,
                             help='Read this line\'s layer too (a cycle id): what that line sees, '
                                  'its own policies included')
    desc_layers.add_argument('--node', default=None,
                             help='Read this node\'s layer too (a node id): what that node\'s run '
                                  'sees')
    desc_layers.add_argument('--global', dest='global_', action='store_true',
                             help='Read the machine layer alone (~/.superworker/config.json): the '
                                  'person\'s own default, before any project states anything')
    p_cfg_desc.add_argument('--all', action='store_true',
                            help='List every known knob, the dormant ones marked (inactive: ...)')
    p_cfg_desc.add_argument('--verbose', action='store_true',
                            help='Add each knob\'s one-line meaning, and the summaries beside '
                                 'the guides')

    p_sess = sub.add_parser(
        'session',
        help='Which conversation produced a node, and which ones ran it: show / list / import',
        description='A session id is machine-local -- a conversation lives on the machine that '
                    'opened it -- so the ids live in `.superworker/meta/sessions/<node id>.json` instead of '
                    'on the record: guaranteed dead on another machine, and impossible to tell apart '
                    'from "that session was deleted here". `show` reads one node\'s note, `list` '
                    'reads every note this machine holds (keyed by node id, for a panel), and '
                    '`import` folds the older `dsh_session` field into notes once per machine -- '
                    'writing notes and nothing else.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    sess_sub = p_sess.add_subparsers(dest='session_command')

    p_ss = sess_sub.add_parser('show', help='One node\'s note: its discussion, and the sessions that ran it')
    p_ss.add_argument('node', help='Node id, or as much of its start as names one node')
    p_ss.add_argument('--json', action='store_true', help='Print raw JSON')
    p_ss.add_argument('--project', default=None, help='Project root (default: current directory)')

    p_sl = sess_sub.add_parser('list', help='Every note this machine holds, keyed by node id')
    p_sl.add_argument('--json', action='store_true', help='Print raw JSON')
    p_sl.add_argument('--project', default=None, help='Project root (default: current directory)')

    p_si = sess_sub.add_parser('import',
                               help='Fold the older `dsh_session` field into notes (once per machine)')
    p_si.add_argument('--dry-run', dest='dry_run', action='store_true',
                      help='Say what would be noted; write nothing')
    p_si.add_argument('--project', default=None, help='Project root (default: current directory)')

    p_plan = sub.add_parser(
        'plan', help='Read the next pipeline step (writes nothing)',
        description='Read-only, and that is the whole of it: what the next step is, writing not one '
                    'byte. The answer is one action -- `dispatch` (a node is claimed: send it out), '
                    '`open_node` (the line holds no node: the head of the ranking is what `hold` '
                    'would claim), `stop_pipeline` (nothing left, or the line was stopped), `wait` '
                    '(a ticket is owed or a session is already out: read `note` / `close_with`, '
                    'never poll), `ask_user`, `no_cycle`. `--after <node>` asks the closing question '
                    'instead: that node\'s ticket is on disk, and settling it, where would the line '
                    'go. Carrying any of it out is `hold` + `dispatch` (the two single words) or '
                    '`advance` (all of it in one word).',
        # `-h` is this parser's own action because its help carries the action vocabulary
        # (`conduct_pipeline.ACTIONS`, the single source the contract is computed from) as an
        # epilog, computed at print time.
        add_help=False,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_plan.add_argument('-h', '--help', action=_PlanHelp)
    p_plan.add_argument('--cycle', default=None, help='Cycle id (default: the single running line)')
    p_plan.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_plan.add_argument('--json', action='store_true', help='Print raw JSON')
    p_plan.add_argument('--after', default=None, metavar='NODE_ID',
                        help='The closing rehearsal: this node has handed in its ticket, and '
                             'settling it, where would the line go. Read-only all the same -- the '
                             'writing half is `settle`')

    p_hld = sub.add_parser(
        'hold', help='Claim nodes for a line, coloring them into its subgraph in the same write',
        description='The claim step of the standard flow: `plan` names the head of the ranking, '
                    '`hold <node>` puts it in the line\'s hand, `dispatch <cycle>` lands its '
                    'material and opens its session. Several ids in one line are one write, all or '
                    'none. The claim is a claim on work: the node has to be on the graph and not '
                    'delivered, and one unfinished node belongs to one line at a time -- a node '
                    'another line colors or holds refuses the whole batch. Coloring on the claim '
                    'is what keeps the line\'s subgraph the one path to scheduling: a claimed node '
                    'joins the line\'s `nodes` right here. An id already in that hand is not an '
                    'error (nothing is written twice; re-claiming is the restart reading).',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_hld.add_argument('node', nargs='+', metavar='NODE',
                       help='The node (or nodes) to claim; a prefix of the id is enough')
    p_hld.add_argument('--cycle', default=None, help='Cycle id (default: the single running line)')
    p_hld.add_argument('--project', default=None, help='Project root (default: current directory)')

    p_set = sub.add_parser(
        'settle', help="Record one node's end: the step, the claim laid down, the graph mark",
        description='The write half of a worker\'s close, and the whole of it: read this node\'s '
                    'handoff ticket, put the verdict into the line\'s path, lay the claim down, mark '
                    'the graph node `completed` / `shelved`, and run the close-time plugin seam (an '
                    'offer there may put a maintenance node into the graph, wired in front of the '
                    'node this close would have opened next). It claims nothing, lands no prompt, '
                    'opens no session and stops no line of its own accord -- the next claim is '
                    '`hold`\'s, the session is `dispatch`\'s, and `advance` does both. A missing '
                    'ticket, or one still `pending`, is refused with nothing written. `--dry-run` is '
                    'the same gates and criteria with the effect shaped away: it reports the step, '
                    'the graph mark and what the seam would insert, and writes not one byte.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_set.add_argument('node', metavar='NODE',
                       help='The DAG node whose work just finished (a prefix is enough)')
    p_set.add_argument('--cycle', default=None,
                       help='Cycle id (default: read off the node -- a node belongs to one line)')
    p_set.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_set.add_argument('--json', action='store_true', help='Print raw JSON')
    p_set.add_argument('--dry-run', action='store_true',
                       help='Report the step, the mark and the seam, and write nothing')

    p_adv = sub.add_parser(
        'advance', help='Claim the free slots, land each cell\'s material, open the sessions',
        description='The composed word, and nothing new: claim the nodes the line has free slots '
                    'for (the head of the graph\'s ranking, as many as `parallel` allows), land each '
                    'one\'s prompt, then hand the cells in hand to the opener, which '
                    'opens one session per cell. It writes no status, on a node or on the line: a '
                    'stop is a reading (`plan` names the gate and the one move that clears it), so '
                    'the same stop simply answers again until a human clears it. Every move in it '
                    'is a word of its own (`hold`, `dispatch`), so the '
                    'same work can always be done one reading at a time. It settles nothing -- a '
                    'node whose work ended is recorded by `settle`.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_adv.add_argument('--cycle', default=None, help='Cycle id (default: the single running line)')
    p_adv.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_adv.add_argument('--json', action='store_true', help='Print raw JSON')
    p_adv.add_argument('--spawner', default=None, metavar='KIND|PATH',
                       help='Which spawner opens those sessions: `dsh`, `zcode`, or a path. '
                            'Default: whichever host this shell runs under.')

    p_disp = sub.add_parser(
        'dispatch',
        help='Open the sessions of the nodes this cycle holds (their prompts are already landed)',
        description='Dispatch and nothing else: read the nodes this cycle holds, then start one '
                    'session per cell whose prompt the step that prepared it already landed at '
                    '.superworker/meta/launch/<cycle>/<node>/prompt.txt. No bookkeeping and no state '
                    'change -- that is what makes "commit and push first, then dispatch" '
                    'expressible: the next session boots in the same worktree and pulls. '
                    '--dry-run is the rehearsal of this word\'s plugin gate: it asks the same gate '
                    'the real call asks, then prints what would be opened and opens nothing -- '
                    'a refused rehearsal exits non-zero without one byte written. The spawn drill '
                    '(`DSH_CONDUCT_SPAWN_DRY_RUN=1`) is a different switch: it makes the real call '
                    'answer without opening a session.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_disp.add_argument('id', help='Cycle id')
    p_disp.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_disp.add_argument('--json', action='store_true', help='Print raw JSON')
    p_disp.add_argument('--spawner', default=None, metavar='KIND|PATH',
                        help='Which spawner opens that session: `dsh`, `zcode`, or a path. '
                             'Default: whichever host this shell runs under.')
    p_disp.add_argument('--dry-run', action='store_true',
                        help='Rehearse the dispatch gate and print what would be opened; nothing '
                             'is opened and nothing is written')

    p_init = sub.add_parser(
        'init',
        help='Put `.superworker/` in place: the one setup act, run once per project',
        description='Write the four layout files, keep `.superworker/` out of the project repository '
                    'with one line in its `info/exclude` (a per-clone file, so no teammate ever sees '
                    'a line about a directory that does not exist for them), and register the merge '
                    'driver. The records belong to the machine that runs the pipeline: a record '
                    'directory the project\'s git already tracks is refused outright -- taking it '
                    'back out of history is a person\'s decision, not a flag. A `config.json` this '
                    'run lays down carries the workspace\'s starter preset fields explicitly '
                    '(`--preset code|general`; default: the machine\'s `starter_preset` setting, '
                    'factory `general`), so the project is decoupled from the global starter preset '
                    'from birth and later switching it never reaches back into this project. Gives '
                    '`.superworker/` its own repository unless `--no-own-repo`. Idempotent: '
                    're-running it never does anything twice, and an existing `config.json` is '
                    'never overwritten.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_init.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_init.add_argument('--preset', default=None, choices=list(STARTER_PRESET_NAMES),
                        metavar='PRESET',
                        help='Which starter preset a fresh config.json carries: the '
                             'code-engineering starter (`code`) or the general one (`general`). '
                             'Default: the machine\'s `starter_preset` setting (factory `general`); '
                             'an existing config.json is never overwritten')
    p_init.add_argument('--own-repo', dest='own_repo', action='store_true', default=True,
                        help='Give `.superworker/` a repository of its own (the default)')
    p_init.add_argument('--no-own-repo', dest='own_repo', action='store_false',
                        help='Leave `.superworker/` as plain ignored files')

    p_reg = sub.add_parser(
        'register',
        help='Write the ledger\'s git merge driver into this project\'s git config',
        description='Set `merge.superworker.name` and `merge.superworker.driver` in the project\'s git config. `init` '
                    'already does this as part of its one setup act; the verb is here so a project '
                    'can be brought forward, or a moved checkout re-pointed, without re-running '
                    'setup. `sw register` calls exactly this.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_reg.add_argument('--project', default=None, help='Project root (default: current directory)')

    p_mig = sub.add_parser(
        'migrate',
        help='Move a workspace\'s records out of the old `.pf/` into `.superworker/`',
        description='Move a workspace\'s records from `.pf/` to `.superworker/`, for the generation '
                    'named on the command line (`0.1.0`) -- the records 0.1.x wrote. The directory '
                    'rename comes first; then its attachments follow: the repository\'s ignore line, '
                    'the record directory\'s `.gitattributes`, its usage note, the merge driver\'s '
                    'registration, and the machine layer\'s settings (copied, never over a file '
                    'already at the new home). The records are then swept to LF. A stored `plan_path` '
                    'that still names the old directory is its owner\'s to repoint: whoever owns '
                    'that record is asked through its own door, and the report carries what it '
                    'answered -- a project whose plugins carry no door gets one warning naming the '
                    'step as undone. '
                    'A workspace whose records are already moved is empty work. Five states refuse '
                    'instead of guessing -- both locations occupied (a plain file at the record root '
                    'is occupied too), an old directory nobody init-ed, one the project\'s git '
                    'tracks, a run in flight, a parallel-mode worktree -- and each says to consult '
                    'an agent.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_mig.add_argument('generation', nargs='?', default=None, metavar='GENERATION',
                       help='Which writer laid these records down; without it, the known ones are '
                            'printed and nothing is moved')
    p_mig.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_mig.add_argument('--home', default=None,
                       help='The machine layer\'s home (default: the one `~` resolves to)')

    p_ct = sub.add_parser('clean-temp',
                          help='List (or with --yes, remove) every node\'s temp/ directory')
    p_ct.add_argument('--project', default=None, help='Project root (default: current directory)')
    p_ct.add_argument('--node', default=None, help='Only this node id (prefix is enough)')
    p_ct.add_argument('--yes', action='store_true',
                      help='Actually delete; without it, only list')
    p_ct.add_argument('--force', action='store_true',
                      help='Also clear a node a cycle is holding right now (its session is gone '
                           'and the claim was never released)')

    p_fork = sub.add_parser(
        'fork-worktree',
        help='Fork one node\'s parallel-mode worktree: `.superworker/worktrees/<short id>` on branch '
             '`sw/<short id>`',
        description='The parallel mode\'s fork, as one command: forks from committed `HEAD` even '
                    'when the main tree has unrelated uncommitted changes (never touching them). '
                    'Refuses on an in-progress git operation, unmerged index, detached HEAD, or '
                    'when the node\'s short id is already taken (worktree directory, registered '
                    'worktree, or branch `sw/<short id>` exists); otherwise `git worktree add`s '
                    'the checkout and writes `.superworker/meta/FORK-<short id>.json` -- the '
                    'record `settle` gates on, so a node whose merge-back never finished cannot '
                    'be settled. Works from a worktree cwd too: the main tree is resolved the '
                    'same way the record commands do it.',
        formatter_class=argparse.RawDescriptionHelpFormatter)
    p_fork.add_argument('node', help='The DAG node this worktree is for; its first 8 characters '
                                     'name the worktree directory and the branch')

    args = parser.parse_args(argv)
    route(args)


if __name__ == '__main__':
    main()
