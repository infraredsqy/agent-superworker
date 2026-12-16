"""Everything behind `state-manage.py`, split by responsibility.

`state-manage.py` is the entry point: the CLI a launcher runs (through `sw`, which also reaches it
by path) and the module the test harness loads in process. It owns the argument
parser and nothing else; the machinery is here:

    store.py             one root -- `.superworker/` -- and the four kinds of thing under it, and how
                         they are read: where it is, how it is read, how it is written
    pipeline_loader.py   how `conduct_pipeline.py` is loaded by path
    presets.py           the starter presets: the two field tables a new workspace is born with,
                         the machine knob naming the default one, and one project's standing
                         against the preset in force
    knobs.py             the settings table: the four kinds, the one chain (node -> cycle -> project
                         -> global -> factory default), and what came from which layer
    cycles.py            the `cycle` group: one line of work -- create / start / add / pause /
                         resume / rename / list / current / show / close / retry / rm -- the
                         line's own subgraph readings, the coloring gates, the default-line
                         pointer, and the claim write (`claim_nodes`) the `hold` word lands
    instruct.py          the `instruction` group: the standing-instructions account, and what is
                         visible from where
    plancmd.py           the pipeline's front door: `plan` (read), `hold` (claim), `settle` (one
                         node's end), `advance` (claim + material + session) and `dispatch`
                         (sessions only); also the by-node resolution a closing call uses
    levers.py            the tidy levers (clean-temp)
    initledger.py        `init` -- the one setup act: write the four layout files under
                         `.superworker/`; and `register`, which wires the merge driver into a
                         project's git config (init does it too)
    migrate.py           `migrate` -- move a workspace's records out of the old `.pf/`, and carry the
                         attachments (ignore line, driver, machine layer) along
    fork.py              the parallel-mode fork: `fork-worktree`, one worktree per node, and the
                         FORK record the close gates on
    config.py            the settings command: list / get / set / unset / describe over the knob
                         chain, and the layer the value is written to
    session.py           the `session` group: which conversation produced a node, and which ones ran
                         it -- read from `.superworker/meta/sessions/`, plus the one-shot import of the
                         ids an older record left behind

This package is loaded by PATH, never by name: `state-manage.py` registers it under `pf_state`
on every load, so a caller that loads a fresh `state-manage.py` per project -- the test harness does
exactly that -- gets its own `store` (and its own `bind_paths`) with it. See the bootstrap at the top
of `state-manage.py` for why that matters.
"""

from . import store  # noqa: F401
from . import pipeline_loader  # noqa: F401
from . import presets  # noqa: F401
from . import knobs  # noqa: F401
from . import cycles  # noqa: F401
from . import instruct  # noqa: F401
from . import plancmd  # noqa: F401
from . import levers  # noqa: F401
from . import initledger  # noqa: F401
from . import migrate  # noqa: F401
from . import fork  # noqa: F401
from . import config  # noqa: F401
from . import session  # noqa: F401

#: Everything `state-manage.py` re-exports: one flat surface, exactly what this file had at module
#: scope before the split. A command that is not in this list is not reachable from the module a
#: caller loads.
#:
#: The two roots are deliberately NOT here. They are `store`'s and are read at call time;
#: re-exporting them would hand a caller a snapshot that `bind_paths` cannot move.
__all__ = [
    # the layers themselves, for a caller that wants to poke at one of them
    'store', 'pipeline_loader', 'presets', 'knobs', 'cycles', 'instruct', 'plancmd', 'levers',
    'initledger', 'fork', 'config', 'session',

    # store: the read/write layer over the ledger (`.superworker/`) and the doors off it
    'VALID_NODE_RESULTS', 'ISO_FMT', 'LEDGER_NAME', 'INIT_MARKERS',
    'ledger_dir_for', 'meta_dir_for', 'nodes_dir_for', 'require_initialized',
    '_now', '_atomic_write', '_read_json', '_read_state', '_read_dag', '_write_state',
    '_normalize_state',
    '_find_cycle', '_instructions_path', '_read_instructions', '_write_instructions',
    '_signal_path', '_read_signal', '_write_signal', 'bind_paths', '_cycles_holding_node',
    '_closed_steps_of_node', '_holding_of', '_holding_ids', '_set_holding',

    # pipeline_loader: the by-path load of conduct_pipeline.py
    '_load_pipeline',

    # knobs: the one table, the four kinds, the chain, and the effective value + its layer
    'BUILTIN', 'LAYERS', 'LAYER_LABELS', 'specs', 'parse', 'default_of', 'source_label',
    'resolve', 'resolve_knob', 'knob_sources', 'ticket_readings', 'cycle_record',
    'write_layer', 'write_node_layer', 'global_config_path', 'project_config_path',
    'node_config_path', 'layer_path', 'read_layer',

    # presets: the starter presets and the standing of one project against the preset in force
    'STARTER_PRESET_NAMES', 'DEFAULT_STARTER_PRESET', 'STARTER_PRESET_KNOB', 'STARTER_PRESETS',
    'starter_preset_name_of', 'global_starter_preset', 'starter_preset_body',
    'starter_fields_body', 'effective_global_starter_fields', 'match_starter_preset',
    'starter_preset_standing',

    # cycles: the `cycle` group, the line's own subgraph readings, and the policies a line carries
    'POLICY_SPECS', 'POLICY_DEFAULTS', 'POLICY_VALUES', 'POLICY_NUMBERS', 'POLICY_COUNTS',
    'POLICY_WORDS', 'POLICY_WORD_CHOICES', 'POLICY_KEYS', 'cycle_policy',
    'cycle_nodes_of', 'cycle_unfinished', 'cycle_archived', 'cycle_paused',
    'cycle_schedule_block', 'cycle_drain_ready', 'cycle_sink_ids', 'cycle_empty_subgraph_reason',
    'drop_node_from_cycles', 'color_conflict', 'assigned_node_ids',
    'default_cycle_id', 'resolve_default_cycle', '_set_nodes', '_split_nodes',
    'cmd_cycle_create', 'cmd_cycle_start', 'cmd_cycle_add', 'cmd_cycle_pause', 'cmd_cycle_resume',
    'cmd_cycle_rename', 'cmd_cycle_remove',
    'cmd_cycle_list', 'cmd_cycle_current', 'cmd_cycle_show',
    'claim_nodes', 'cmd_cycle_hold', 'cmd_cycle_close', 'cmd_cycle_retry',
    'write_cycle_policy', '_parse_policy_value',

    # plancmd: the closing call's by-node resolution, and the pipeline's five words
    'resolve_cycle_for_node', 'describe_holders',

    # instruct: the instruction account, the scope vocabulary, and what is visible from where
    'LIVE_STATE', 'VALID_INSTRUCTION_STATES', 'valid_scopes', 'VALID_TARGETS', '_scope_rules',
    '_scope_from_flag', '_retired', '_is_live', '_cycle_of_node', '_position', '_fold',
    '_instruct_empty_lines', '_nothing_visible_lines', 'SCOPE_WORDS', '_render_constraints',
    '_malformed_line',
    'cmd_instruction_add', 'cmd_instruction_list', 'cmd_instruction_resolve',
    'cmd_instruction_rm', 'cmd_instruction_revive',

    # plancmd / levers / init
    'cmd_plan', 'cmd_hold', 'cmd_settle', 'cmd_advance', 'cmd_dispatch', 'cmd_clean_temp',
    'cmd_init', 'cmd_register',

    # migrate: the move out of the old record directory, and the reading of whether it may run
    'cmd_migrate', 'migration_preconditions', 'refusal_sentence', 'KNOWN_GENERATIONS',

    # fork: the parallel-mode fork, its worktree, and the record the close gates on
    'node_short_id', 'worktree_path', 'worktree_branch', 'fork_record_path',
    'cmd_fork_worktree', 'gate_close_on_fork',

    # config: the settings command -- one resolved reading, exactly one layer per write, and the
    # describe word's per-knob face with the guides that hold
    'CONFIG_NAME', 'resolve_config', 'config_sources', 'write_value',
    'cmd_config_list', 'cmd_config_get', 'cmd_config_set', 'cmd_config_unset',
    'cmd_config_describe',

    # session: the node's own conversations -- the note under `.superworker/meta/sessions/`, and the import
    'cmd_session_show', 'cmd_session_list', 'cmd_session_import',
]


def bind_paths(ledger_dir) -> None:
    """Point this copy of the tool at one project's `.superworker/` (in-process callers only).

    Everything the tool writes for a project lives under that one directory. The CLI's paths come
    from `Path.cwd()` at import, because it is started with the cwd set to the project. A caller that
    loads this module in process instead has to say which project it means, and this is that one
    sentence: `store` reads its bindings at call time, so one call moves the whole module.
    """
    store.bind_paths(ledger_dir)


# One list, resolved here: every name above is taken from whichever layer defines it (the layer
# modules are already in this namespace from the `from . import` lines at the top, so they are
# skipped). Writing the `from .x import y` lines out instead would be a second list to keep in step
# with `__all__`, and a name that appears in one and not the other is exactly the drift this split
# has to avoid -- so a name nobody defines is a loud ImportError at load time, not a missing
# attribute later.
_LAYERS = (store, pipeline_loader, presets, knobs, cycles, instruct, plancmd, levers, initledger,
           migrate, fork, config, session)

for _name in __all__:
    if _name in globals():
        continue
    for _layer in _LAYERS:
        if hasattr(_layer, _name):
            globals()[_name] = getattr(_layer, _name)
            break
    else:
        raise ImportError(f'state.__all__ names {_name!r}, which no layer defines')
