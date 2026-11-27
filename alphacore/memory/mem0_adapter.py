"""Deterministic Mem0 persistence for immutable reasoning entries."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from datetime import date
from threading import RLock
from types import TracebackType
from typing import Any

from .interface import (
    MemoryEntry,
    MemoryLifetime,
    MemoryScope,
    _validate_expiration,
    canonical_entry_id,
)

_PERSISTENT_RUN_ID = "__persistent__"
_SCHEMA_VERSION = 1
_MAX_EXACT_LOOKUP = 10_000


class Mem0MemoryError(RuntimeError):
    """Raised when Mem0 cannot prove that an operation completed correctly."""


class Mem0MemoryAdapter:
    """Map caller-owned scopes onto Mem0's user/agent/run isolation fields.

    ``infer=False`` is mandatory: the caller has already selected the
    memory content, so a second LLM extraction would be lossy and
    non-replayable.
    """

    def __init__(self, client: Any, *, owns_client: bool = False) -> None:
        if not callable(getattr(client, "add", None)) or not callable(
            getattr(client, "search", None)
        ):
            raise TypeError("Mem0 client must provide add and search")
        self._client = client
        self._lock = RLock()
        self._closed = False
        self._shutdown: list[Callable[[], None]] = []
        if owns_client:
            close = getattr(client, "close", None)
            if not callable(close):
                raise TypeError("an owned Mem0 client must provide close")
            self._shutdown.append(close)

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> Mem0MemoryAdapter:
        try:
            from mem0 import Memory
        except ImportError as exc:  # pragma: no cover - exercised without optional extra
            raise Mem0MemoryError("Mem0 is unavailable; install alphacore[mem0]") from exc
        client = Memory.from_config(dict(config))
        adapter = cls(client, owns_client=True)
        # Mem0 closes its history database but leaves child clients open.
        seen = {id(client)}
        for name in ("embedding_model", "llm", "vector_store"):
            provider = getattr(client, name, None)
            child = getattr(provider, "client", None)
            close = getattr(child, "close", None)
            if callable(close) and id(child) not in seen:
                adapter._shutdown.append(close)
                seen.add(id(child))
        return adapter

    def close(self) -> None:
        """Disable this adapter and release resources it owns."""
        with self._lock:
            self._closed = True
            failure = None
            remaining = []
            for close in self._shutdown:
                try:
                    close()
                except Exception as exc:
                    remaining.append(close)
                    if failure is None:
                        failure = exc
            self._shutdown = remaining
            if failure is not None:
                raise Mem0MemoryError("could not close owned Mem0 resources") from failure

    def __enter__(self) -> Mem0MemoryAdapter:
        with self._lock:
            self._ensure_open()
            return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise Mem0MemoryError("Mem0 memory adapter is closed")

    def write(self, entry: MemoryEntry, *, expires_on: date | None = None) -> str:
        _validate_expiration(expires_on)
        with self._lock:
            self._ensure_open()
            return self._write(entry, expires_on=expires_on)

    def _write(self, entry: MemoryEntry, *, expires_on: date | None) -> str:
        entry_id = canonical_entry_id(entry)
        if expires_on is not None:
            records = self._matching_records(entry)
            if records:
                for record_id in records:
                    self._client.update(record_id, expiration_date=expires_on.isoformat())
                return entry_id
        elif callable(getattr(self._client, "get_all", None)) and self._matching_records(entry):
            return entry_id
        options = {"expiration_date": expires_on.isoformat()} if expires_on is not None else {}
        result = self._client.add(
            entry.model_dump_json(),
            user_id=entry.scope.namespace_id,
            agent_id=entry.scope.task_id,
            run_id=_run_filter(entry),
            metadata={
                "alphaapollo_schema_version": _SCHEMA_VERSION,
                "alphaapollo_entry_id": entry_id,
                "alphaapollo_lifetime": entry.lifetime.value,
            },
            infer=False,
            **options,
        )
        if not _write_was_acknowledged(result):
            raise Mem0MemoryError("Mem0 add did not acknowledge an ADD or UPDATE")
        return entry_id

    def delete(self, entry: MemoryEntry) -> bool:
        """Remove all provider copies of this exact entry from active recall."""
        if not isinstance(entry, MemoryEntry):
            raise TypeError("entry must be a MemoryEntry")
        with self._lock:
            self._ensure_open()
            records = self._matching_records(entry)
            for record_id in records:
                self._client.delete(record_id)
            if records and self._matching_records(entry):
                raise Mem0MemoryError("Mem0 still returns the deleted entry")
            return bool(records)

    def _matching_records(self, entry: MemoryEntry) -> tuple[str, ...]:
        get_all = getattr(self._client, "get_all", None)
        if not callable(get_all):
            raise Mem0MemoryError("Mem0 client does not support exact entry lookup")
        entry_id = canonical_entry_id(entry)
        filters = {
            "user_id": entry.scope.namespace_id,
            "agent_id": entry.scope.task_id,
            "run_id": _run_filter(entry),
            "alphaapollo_entry_id": entry_id,
        }
        limit = 100
        while True:
            rows = get_all(filters=filters, top_k=limit, show_expired=True)
            if isinstance(rows, Mapping):
                rows = rows.get("results", rows.get("data"))
            if not isinstance(rows, (list, tuple)) or any(
                not isinstance(row, Mapping)
                or not isinstance(row.get("memory"), str)
                or any(row.get(key) != filters[key] for key in ("user_id", "agent_id", "run_id"))
                for row in rows
            ):
                raise Mem0MemoryError("Mem0 returned an invalid exact entry lookup")
            if len(rows) < limit:
                break
            if limit >= _MAX_EXACT_LOOKUP:
                raise Mem0MemoryError("Mem0 exact entry lookup exceeded its record limit")
            limit = min(limit * 2, _MAX_EXACT_LOOKUP)
        ids: dict[str, None] = {}
        for row in rows:
            if _decode_entry(row) != entry:
                continue
            record_id = row.get("id")
            if not isinstance(record_id, str) or not record_id:
                raise Mem0MemoryError("Mem0 returned a matching entry without an ID")
            ids[record_id] = None
        return tuple(ids)

    def query(self, query: str, *, reader: MemoryScope, top_k: int = 5) -> tuple[MemoryEntry, ...]:
        with self._lock:
            self._ensure_open()
            return self._query(query, reader=reader, top_k=top_k)

    def _query(self, query: str, *, reader: MemoryScope, top_k: int) -> tuple[MemoryEntry, ...]:
        if not query.strip():
            raise ValueError("memory query must be non-empty")
        if top_k < 1:
            raise ValueError("top_k must be positive")
        records: list[tuple[float, str, MemoryEntry]] = []
        for run_id in (reader.run_id, _PERSISTENT_RUN_ID):
            result = self._client.search(
                query,
                filters={
                    "user_id": reader.namespace_id,
                    "agent_id": reader.task_id,
                    "run_id": run_id,
                },
                top_k=top_k,
            )
            for record in _search_records(result):
                entry = _decode_entry(record)
                if entry is None or not entry.visible_to(reader):
                    continue
                records.append((float(record.get("score", 0.0)), canonical_entry_id(entry), entry))
        best: dict[str, tuple[float, MemoryEntry]] = {}
        for score, entry_id, entry in records:
            if entry_id not in best or score > best[entry_id][0]:
                best[entry_id] = (score, entry)
        ranked = sorted(best.items(), key=lambda item: (-item[1][0], item[0]))
        return tuple(item[1][1] for item in ranked[:top_k])

    def dedup(self, entry: MemoryEntry, *, threshold: float = 0.95) -> bool:
        if not 0.0 <= threshold <= 1.0:
            raise ValueError("threshold must be between zero and one")
        entry_id = canonical_entry_id(entry)
        return any(
            canonical_entry_id(found) == entry_id or _same_kind_content(found, entry)
            for found in self.query(entry.content, reader=entry.scope, top_k=10)
        )


def _run_filter(entry: MemoryEntry) -> str:
    return entry.scope.run_id if entry.lifetime is MemoryLifetime.RUN else _PERSISTENT_RUN_ID


def _write_was_acknowledged(result: Any) -> bool:
    if isinstance(result, Mapping):
        values = result.get("results", result.get("data", []))
    else:
        values = result
    return any(
        isinstance(item, Mapping) and item.get("event") in {"ADD", "UPDATE"}
        for item in values or []
    )


def _search_records(result: Any) -> list[Mapping[str, Any]]:
    if isinstance(result, Mapping):
        result = result.get("results", result.get("data", []))
    return [item for item in result or [] if isinstance(item, Mapping)]


def _decode_entry(record: Mapping[str, Any]) -> MemoryEntry | None:
    raw = record.get("memory")
    if not isinstance(raw, str):
        return None
    try:
        entry = MemoryEntry.model_validate_json(raw)
    except (ValueError, TypeError):
        return None
    metadata = record.get("metadata")
    if not isinstance(metadata, Mapping):
        return None
    if metadata.get("alphaapollo_schema_version") != _SCHEMA_VERSION:
        return None
    if metadata.get("alphaapollo_entry_id") != canonical_entry_id(entry):
        return None
    if metadata.get("alphaapollo_lifetime") != entry.lifetime.value:
        return None
    return entry


def _same_kind_content(left: MemoryEntry, right: MemoryEntry) -> bool:
    return (
        left.kind is right.kind and left.content == right.content and left.visible_to(right.scope)
    )
