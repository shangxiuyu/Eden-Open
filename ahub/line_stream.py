"""Line reading for subprocess streams, without asyncio's line-length ceiling.

``StreamReader.readline`` refuses to return a line longer than the stream's
``limit`` -- 64 KiB unless the stream was created with another one -- and raises
``ValueError`` instead. A CLI that prints a large tool result as a single NDJSON
record (a fetched page, a search payload: one real grok turn carried a 355 KB
line) therefore kills its own reader task mid-turn, and the child is left
blocking forever on a full stdout pipe with nothing alive to drain it.

Reading in fixed-size chunks sidesteps the limit entirely: ``read(n)`` is not
bounded by it, and the newline split happens here instead of inside asyncio.
"""

from __future__ import annotations

from typing import Any

CHUNK_SIZE = 65536


class LineReader:
    """Read newline-delimited bytes from a stream of any line length."""

    def __init__(self, stream: Any, chunk_size: int = CHUNK_SIZE) -> None:
        self._stream = stream
        self._chunk_size = chunk_size
        self._buffer = bytearray()

    async def readline(self) -> bytes:
        """Return the next line including its newline, or ``b""`` at end of stream.

        Bytes left over when the stream ends are returned as a final line: a CLI
        that exits without a trailing newline still has its last record parsed.
        """
        while True:
            newline = self._buffer.find(b"\n")
            if newline != -1:
                return self._take(newline + 1)
            chunk = await self._stream.read(self._chunk_size)
            if not chunk:
                return self._take(len(self._buffer))
            self._buffer.extend(chunk)

    def _take(self, length: int) -> bytes:
        if length <= 0:
            return b""
        line = bytes(self._buffer[:length])
        del self._buffer[:length]
        return line

    def take_buffered(self) -> bytes:
        """Hand back everything read past the last returned line.

        A caller that switches from this reader back to reading the stream
        directly has to take these bytes first; they are already out of the
        stream and would otherwise be dropped.
        """
        return self._take(len(self._buffer))
