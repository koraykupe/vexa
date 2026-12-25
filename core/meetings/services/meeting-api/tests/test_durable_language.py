"""A language name longer than ``transcriptions.language`` (VARCHAR(10)) must not keep a transcript
out of the durable store: one such row fails its whole flush batch, and the db-writer then retries
that batch every tick for ever."""
from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")  # the store builds its statement with it

from meeting_api.collector.adapters import SqlAlchemyTranscriptStore, _durable_language


class _VarcharSession:
    """The one column rule that matters here, enforced as Postgres does: too long is an error."""

    def __init__(self, rows):
        self._rows = rows
        self._pending = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def execute(self, _stmt, row):
        if row["lang"] is not None and len(row["lang"]) > 10:
            raise ValueError("value too long for type character varying(10)")
        self._pending.append(row)

    async def commit(self):
        self._rows.extend(self._pending)


def _seg(segment_id, language):
    return {"segment_id": segment_id, "start": 1.0, "end": 2.0, "text": "söz", "language": language}


async def test_a_long_language_name_does_not_lose_the_batch():
    rows: list[dict] = []
    store = SqlAlchemyTranscriptStore(session_factory=lambda: _VarcharSession(rows), redis_client=None)

    await store.upsert_segments(29, [_seg("a", "turkish"), _seg("b", "azerbaijani"), _seg("c", None)])

    assert [(r["segid"], r["lang"]) for r in rows] == [("a", "turkish"), ("b", "az"), ("c", None)]
    assert all(r["text"] == "söz" for r in rows)


@pytest.mark.parametrize("value, stored", [
    ("tr", "tr"),
    ("indonesian", "indonesian"),  # exactly 10 characters
    ("Luxembourgish", "lb"),
    ("haitian creole", "ht"),
    ("some unknown language", None),
    (None, None),
])
def test_durable_language(value, stored):
    assert _durable_language(value) == stored
