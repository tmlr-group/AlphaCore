"""Historical entry bytes and caller scopes survive the ownership change."""

import hashlib

from alphacore.memory import MemoryEntry, MemoryScope, WorkingMemory

# Saved version-1 record, before the implementation moved out of Apollo.
SAVED = (
    '{"kind":"result","content":"approved public result",'
    '"scope":{"namespace_id":"owner-a","task_id":"task","run_id":"run"},'
    '"provenance":{"actor_id":"actor","source_event_id":"event","artifact_ids":[]},'
    '"lifetime":"run"}'
)


def test_saved_entry_replays_identically_and_scope_is_checked_before_ranking():
    entry = MemoryEntry.model_validate_json(SAVED)
    assert entry.model_dump_json() == SAVED
    memory = WorkingMemory()
    assert memory.write(entry) == hashlib.sha256(SAVED.encode()).hexdigest()
    assert memory.query("approved public result", reader=entry.scope) == (entry,)
    for field in ("namespace_id", "task_id", "run_id"):
        values = entry.scope.model_dump()
        values[field] = "other"
        assert memory.query("approved public result", reader=MemoryScope(**values)) == ()
