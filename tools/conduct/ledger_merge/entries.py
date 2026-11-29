"""The one rule that has no domain: a record the driver cannot name, merged by the shape it does
have -- one collection key, every entry carrying its own `id` -- joined on that id.

Why a rule with no domain is right here
--------------------------------------
The four engines beside this file each know one record's fields: a node's `status`, an instruction's
resolution group, a ticket's terminal words. A record written by a plugin the driver has never heard
of has none of that, and the driver must not guess at it -- it cannot even spell the record's name,
because a name the core carries is a name the core branches on (`cases_guards`' scan). What such a
record does say is its own shape: one table, and every entry of it carrying an `id`. That is enough
for one honest rule and no more:

  * one side has the entry      -> take it as it is (an addition, or the other side's side of a
                                   deletion the driver cannot see: it has no owner's vocabulary to
                                   tell them apart)
  * both sides have it          -> field by field: agree, take it; one side changed, take that side;
                                   both sides changed it to two different values, a person decides

What it deliberately does not do: it propagates no deletions (no owner's command says an entry was
taken away), it orders no two writes (no timestamp of its own), and it knows no vocabulary (`status`
is just a field). So two machines each editing the same entry is a conflict rather than a quiet coin
toss between them -- and an entry only one machine ever added comes back in the merged record, which
loses nobody's work.

Which table it walks is the shape the three sides agree on (`generic._entry_shape_of`): a list, or a
table keyed by that same id. Two such collections, none, a table whose key is not the id its entry
carries, or two sides naming two different keys are not this shape, and the driver refuses those
before ever getting here.
"""

from .generic import (_MISSING, _UNDECIDED, _as_dict, _entry_shape_of, _get, _merge_collection,
                      _merge_mapping, _plain_field, _three_way)


def merge_by_entry(base, ours, theirs, rep) -> dict:
    """One record the driver cannot name, merged by the rule above."""
    shape = _entry_shape_of(base, ours, theirs)
    key = shape.key
    if key is None:
        # Unreachable through the driver (the shape is asked before an engine is picked), and said
        # plainly anyway: a table nobody could name is a person's call, not a quiet "both sides
        # added this".
        rep.conflict('(the whole record)', '(the collection)', ours, theirs,
                     'no single collection of id-carrying entries could be found on any side')
        return {}
    return _merge_collection(rep.path, key, base, ours, theirs, rep,
                             resolve_entry=_merge_entry,
                             index_of=_index_by_own_id,
                             as_list=_lands_as_list(key, ours, theirs, base))


def _lands_as_list(key, ours, theirs, base) -> bool:
    """Whether the merged collection goes back as a list.

    The shape of the side the result is written into decides; the other two only stand in when this
    one does not carry the collection at all. The driver owns none of this record, so it does not
    reshape it either.
    """
    for side in (ours, theirs, base):
        collection = _get(side, key)
        if collection is _MISSING:
            continue
        if isinstance(collection, list):
            return True
        if isinstance(collection, dict):
            return False
    return True


def _index_by_own_id(items) -> dict:
    """One side's collection read as "the id an entry carries -> entry", keeping the on-disk order.

    Both spellings read the same way: the identity is the entry's own `id`, whether it sits in a
    list or under a table key that repeats it."""
    if isinstance(items, list):
        out = {}
        for entry in items:
            entry_id = _own_id(entry)
            if entry_id is not None and entry_id not in out:
                out[entry_id] = entry
        return out
    if isinstance(items, dict):
        return dict(items)
    return {}


def _own_id(entry):
    if isinstance(entry, dict):
        entry_id = entry.get('id')
        if isinstance(entry_id, str) and entry_id:
            return entry_id
    return None


def _merge_entry(label, base_value, ours_value, theirs_value, rep):
    """One entry present on both sides: field by field under the ordinary rule, so the conflict lines
    land on the fields that really disagree ("which record, which entry, which field, what each side
    says"). One side's entry that is not an object (a hand-written file) is judged whole: two objects
    cannot be compared field by field."""
    if isinstance(ours_value, dict) and isinstance(theirs_value, dict):
        def resolve(key, base_field, ours_field, theirs_field):
            return _plain_field(label, key, base_field, ours_field, theirs_field, rep)
        return _merge_mapping(_as_dict(base_value), ours_value, theirs_value, rep, label, resolve)
    got = _three_way(base_value, ours_value, theirs_value)
    if got is not _UNDECIDED:
        return got
    rep.conflict(label, '(the whole entry)', ours_value, theirs_value,
                 'both sides changed this entry, and one of them is not an object')
    return _MISSING
