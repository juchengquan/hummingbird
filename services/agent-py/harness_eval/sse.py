"""Server-sent events, as agent-py's run streams frame them.

`RUN_EVENTS.md` § 6.1: each message is an optional `id: <cursor>` line and
one `data: <compact JSON>` line, then a blank line; no `event:` field;
comment lines (`: keep-alive`) may come at any time and carry nothing.
The parser follows the SSE rules anyway (several `data:` lines join with
`\\n`, a field without a colon is a field with an empty value, one leading
space after the colon is dropped) so it reads any conforming stream.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

__all__ = ["SseMessage", "SseParser", "iter_sse", "parse_sse_text"]


@dataclass(frozen=True)
class SseMessage:
    """One dispatched message: its cursor (`id`, None when absent) and the
    AG-UI event its data decodes to."""

    id: str | None
    event: dict[str, Any]


class SseParser:
    """Incremental: feed it lines (without their line ending) as they
    arrive; it yields each message once its blank line is seen. A message
    whose data isn't a JSON object is skipped (agent-py never sends one)."""

    def __init__(self) -> None:
        self._data: list[str] = []
        self._id: str | None = None

    def feed(self, line: str) -> SseMessage | None:
        if line == "":
            return self._dispatch()
        if line.startswith(":"):
            return None
        field, sep, value = line.partition(":")
        if sep and value.startswith(" "):
            value = value[1:]
        if field == "data":
            self._data.append(value)
        elif field == "id" and "\0" not in value:
            self._id = value
        return None

    def close(self) -> SseMessage | None:
        """End of stream: a message without its blank line is dispatched
        too (a server that closes right after the last line)."""
        return self._dispatch()

    def _dispatch(self) -> SseMessage | None:
        if not self._data:
            self._id = None
            return None
        raw = "\n".join(self._data)
        cursor, self._data, self._id = self._id, [], None
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            return None
        if not isinstance(event, dict):
            return None
        return SseMessage(id=cursor, event=event)


def iter_sse(lines: Iterable[str]) -> Iterator[SseMessage]:
    parser = SseParser()
    for line in lines:
        message = parser.feed(line.rstrip("\r"))
        if message is not None:
            yield message
    last = parser.close()
    if last is not None:
        yield last


def parse_sse_text(body: str) -> list[SseMessage]:
    """A whole recorded stream (e.g. a `.sse` fixture)."""
    return list(iter_sse(body.split("\n")))
