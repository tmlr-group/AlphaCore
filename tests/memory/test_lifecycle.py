from datetime import date, timedelta

import pytest

from alphacore.memory import (
    Mem0MemoryAdapter,
    Mem0MemoryError,
    MemoryEntry,
    MemoryKind,
    MemoryProvenance,
    MemoryScope,
    TieredMemory,
    WorkingMemory,
    canonical_entry_id,
)


def test_working_expiration_preserves_identity_and_task_isolation(monkeypatch):
    from alphacore.memory import working_memory

    today = date(2026, 11, 13)
    monkeypatch.setattr(working_memory, "_utc_date", lambda: today)
    entry = MemoryEntry(
        kind=MemoryKind.RESULT,
        content="verified result",
        scope=MemoryScope(namespace_id="owner", task_id="one", run_id="run"),
        provenance=MemoryProvenance(actor_id="agent", source_event_id="event"),
    )
    other = entry.model_copy(update={"scope": entry.scope.model_copy(update={"task_id": "two"})})
    memory = TieredMemory(persistent=WorkingMemory(), default_tiers=("semantic", "lexical"))
    assert memory.write(entry, expires_on=today) == canonical_entry_id(entry)
    memory.write(other)
    memory.write(entry)
    assert memory.query("result", reader=entry.scope) == (entry,)
    today += timedelta(days=1)
    assert memory.query("result", reader=entry.scope) == ()
    assert memory.snapshot(reader=entry.scope) == ()
    assert not memory.dedup(entry)
    assert memory.query("result", reader=other.scope) == (other,)
    assert memory.delete(other)
    assert not memory.delete(other)
    assert memory.query("result", reader=other.scope) == ()


def test_mem0_close_only_releases_owned_resources():
    class Client:
        closed = 0

        def add(self):
            raise AssertionError("unexpected write")

        def search(self):
            raise AssertionError("unexpected search")

        def close(self):
            self.closed += 1

    client = Client()
    with Mem0MemoryAdapter(client) as borrowed:
        pass
    assert client.closed == 0
    with pytest.raises(Mem0MemoryError, match="closed"):
        borrowed.query("result", reader=MemoryScope(namespace_id="n", task_id="t", run_id="r"))
    with Mem0MemoryAdapter(client, owns_client=True) as owned:
        pass
    owned.close()
    assert client.closed == 1
