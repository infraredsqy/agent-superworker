"""The starter presets: the two field tables a new workspace is born with, the machine knob naming
the default one, and the read-only standing of one project against the preset in force.

- **Two presets, written out whole.** `code` is the code-engineering starter, `general` the office /
  general one (the factory default: see `DEFAULT_STARTER_PRESET`). The tables are the one spelling of
  "what a starter carries": `init` lands them, the standing reads them, and a caller that shows the
  choices (`STARTER_PRESET_NAMES`) reads them here. Each names the fields that say how the project's
  work runs -- `code` (the kit switch) and `node_review_rounds` (the per-node review ceiling) -- and
  `general` also sets `worktree_mode` to `off` so office tasks work on the main tree without
  per-node worktrees; every other knob keeps its own cell or factory default.
- **`init` lands the fields explicitly, once.** A fresh `.superworker/config.json` carries the
  preset's fields as ordinary settings, so the project is decoupled from the machine's default from
  birth: later switching it never reaches back into an existing project. An existing `config.json`
  is never touched by the landing -- `config set` is the only writer afterwards.
- **The machine's own default is one knob.** `starter_preset` (word: `code` / `general`, the factory
  default: see `DEFAULT_STARTER_PRESET`) takes the machine layer alone; reading it for the landing
  tolerates a machine layer that cannot be read -- `init` is the bottom line and does not refuse
  over it, so the raw read answers the factory default instead of throwing. This is the one file
  where that tolerance is a rule of its own: the settings chain's own file-layer reads stay strict
  (`knobs.read_layer`), and this one is the bottom-line reader that must answer.

The two paths this file reads -- the machine layer's config and the project's -- come from the same
doors every other reader uses (`store`'s, which `knobs.layer_path` wraps); the tables and the reads
live here so the knob table can carry the factory name without a second spelling of it.
"""

from __future__ import annotations

from pathlib import Path

from .store import _ledger, _loader, ledger_dir_for, record_bytes

#: The names of the two starter presets, in display order (`code` first); the factory default: see
#: `DEFAULT_STARTER_PRESET`.
STARTER_PRESET_NAMES = ('code', 'general')

#: The starter preset a new workspace gets when nobody named one: the factory default (`general`).
DEFAULT_STARTER_PRESET = 'general'

#: The knob that names the machine's starter preset for new workspaces
#: (`sw config set starter_preset <name> --global`).
STARTER_PRESET_KNOB = 'starter_preset'

#: The migration hint for a project config that states no explicit `code` setting. Fixed sentence
#: (the one wording every reader of that state hands over: the doctor's `config-code` cell and the
#: tail notice `sw config describe` adds), and a hint, not a red: an old record reads fine (unknown
#: keys are skipped) and the chain answers from the factory cells until the project states its own.
MISSING_CODE_HINT = ('Project config has no explicit "code" setting; set "code" (on/off) or apply '
                     'a starter preset to decouple from global defaults.')

#: The two starter presets, verbatim: what `init` lands into a fresh project config, and what the
#: standing compares the project's explicit fields against. Key order here is the order the fields
#: land in.
STARTER_PRESETS = {
    'code': {'code': 'on', 'node_review_rounds': 'unlimited'},
    'general': {'code': 'off', 'node_review_rounds': 0, 'worktree_mode': 'off'},
}


def starter_preset_name_of(raw) -> str:
    """The preset name a raw value stands for: one of the two words, or the factory default for
    anything else."""
    if raw == 'general':
        return 'general'
    if raw == 'code':
        return 'code'
    return DEFAULT_STARTER_PRESET


def starter_preset_body(name: str) -> bytes:
    """The document a fresh `.superworker/config.json` lands with: the preset's fields, in the
    record writers' byte rule (`store.record_bytes` -- indent-2 JSON, LF, no trailing newline)."""
    return record_bytes(STARTER_PRESETS[name])


def starter_fields_body(fields: dict) -> bytes:
    """Serialize an arbitrary starter-field map into the `.superworker/config.json` byte format."""
    return record_bytes(fields)


def _is_switch(value) -> bool:
    return value in ('on', 'off')


def _is_rounds(value) -> bool:
    # A boolean is never a number (JSON's spelling of a decision is not 1 -- the knob chain's rule).
    return value == 'unlimited' or (isinstance(value, int) and not isinstance(value, bool)
                                    and value >= 0)


def _is_worktree_mode(value) -> bool:
    return value in ('off', 'fork', 'reuse')


def _raw_document(path: Path) -> tuple:
    """The JSON object a config file states, with the reading's own third state: `(document,
    unreadable)`. `document` is None when the file is absent or states no object; `unreadable` is
    True only when the file is there but no document could be taken from it -- unparsable bytes,
    JSON that is not an object, or a read that failed. The distinction is the whole point: an
    absent file is the legacy shape a migration hint may name, while a file that is there and
    cannot be read is a state over which no hint is honest.

    Unlike the settings chain's own file-layer reads this one never exits: both callers of it
    (`init`'s landing, the doctor's hints) must answer over a machine or project layer they cannot
    read, not refuse.
    """
    jsonio = _loader().load_shared('jsonio')
    if not Path(path).exists():
        return None, False
    try:
        value = jsonio.read_json_strict(path, str(path))
    except jsonio.JsonReadError:
        return None, True
    if not isinstance(value, dict):
        # There, but not an object: the file answers, and it names no fields.
        return None, True
    return value, False


def global_starter_preset() -> str:
    """The machine's starter preset for new workspaces: the `starter_preset` word of the machine
    layer's config (`~/.superworker/config.json`), factory default: see `DEFAULT_STARTER_PRESET`.
    A machine layer that is absent, cannot be read, or does not parse states nothing here -- the
    factory default answers -- because the callers of this read (`init` above all) must not refuse
    over the machine layer's own state."""
    raw, _unreadable = _raw_document(_ledger().home_config_path())
    if raw is not None and STARTER_PRESET_KNOB in raw:
        return starter_preset_name_of(raw[STARTER_PRESET_KNOB])
    return DEFAULT_STARTER_PRESET


def effective_global_starter_fields() -> dict:
    """Read the machine's effective starter fields from `~/.superworker/config.json`.

    Starts from the named `starter_preset` (or factory `general`), overlays any valid explicit
    global starter fields (`code`, `node_review_rounds`, `worktree_mode`), and omits
    `worktree_mode` when `code` is `on` and `worktree_mode` is not explicitly pinned -- a workspace
    doing code work follows the conditional `worktree_mode` default, and pinning `off` under it
    would contradict the table the matcher reads.
    """
    raw, _unreadable = _raw_document(_ledger().home_config_path())
    base = (starter_preset_name_of(raw[STARTER_PRESET_KNOB])
            if raw is not None and STARTER_PRESET_KNOB in raw else DEFAULT_STARTER_PRESET)
    fields = dict(STARTER_PRESETS[base])
    if raw is not None:
        if _is_switch(raw.get('code')):
            fields['code'] = raw['code']
        rounds = raw.get('node_review_rounds')
        if _is_rounds(rounds):
            fields['node_review_rounds'] = rounds
        mode = raw.get('worktree_mode')
        if _is_worktree_mode(mode):
            fields['worktree_mode'] = mode
        elif fields.get('code') == 'on':
            fields.pop('worktree_mode', None)
        else:
            fields['worktree_mode'] = 'off'
    return fields


def match_starter_preset(fields: dict):
    """Match a field map against the two built-in starter presets, or None when custom.

    The matcher reads the tables whole and answers the one whose every field the map states equal --
    the single matcher both sides of the standing go through (the guard that keeps a table carrying
    `worktree_mode` out of the code preset lives here, so a global field map and a project config
    give the same fields the same answer). A field the map does not state is a field that differs:
    the tables are written out whole, and so must the map be to match one.
    """
    for name in STARTER_PRESET_NAMES:
        table = STARTER_PRESETS[name]
        if any(fields.get(key) != value for key, value in table.items()):
            continue
        if name == 'code' and 'worktree_mode' in fields:
            continue
        return name
    return None


def starter_preset_standing(project=None) -> dict:
    """The read-only standing of one project: the global starter preset in force, the preset this
    project's config states (if either), and the facts a host acts on -- the project's explicit
    preset fields differing from that global starter fields, the project config lacking an explicit
    `code` setting (the legacy shape, the one the migration hint names), and whether the config file
    is there but unreadable (the state over which no hint is honest). Nothing is written; a project
    config that is absent, unreadable, or not an object reads as one stating nothing.

    The answer is one flat reading:

        global_preset         the preset the machine's effective starter fields match, or None
                              when customized
        global_fields         the machine's effective starter fields new workspaces inherit
        project_preset        the preset whose whole field table this project's config states
                              exactly; None when it states none
        differs_from_global   the project's explicit preset fields differ from the global starter
                              fields -- a field the project does not state differs too
        missing_code          the config carries no explicit `code` setting: no key, or a value
                              the switch kind does not take (`on` / `off` are the two)
        config_unreadable     the config file is there, but no object document could be taken
                              from it
    """
    global_fields = effective_global_starter_fields()
    global_preset = match_starter_preset(global_fields)
    document, unreadable = _raw_document(_ledger().config_path_of(ledger_dir_for(project)))
    code = (document or {}).get('code')
    missing_code = not (code == 'on' or code == 'off')
    differs_from_global = (document is None
                           or any(document.get(key) != value for key, value in global_fields.items()))
    project_preset = match_starter_preset(document) if document is not None else None
    return {'global_preset': global_preset, 'global_fields': global_fields,
            'project_preset': project_preset, 'differs_from_global': differs_from_global,
            'missing_code': missing_code, 'config_unreadable': unreadable}
