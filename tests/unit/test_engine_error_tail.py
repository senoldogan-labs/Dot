"""A run drains its engine's errors, retaining only the diagnostic tail."""

import asyncio

import pytest

from dotagent.claude_code.session import read_error_tail


class CountedStream(asyncio.StreamReader):
    """Report unbounded reads separately from what a bounded reader returns."""

    def __init__(self, chunks: list[bytes]) -> None:
        super().__init__()
        self.chunks = list(chunks)
        self.requests: list[int] = []

    async def read(self, n: int = -1) -> bytes:
        self.requests.append(n)
        if n < 0:
            rest = b"".join(self.chunks)
            self.chunks.clear()
            return rest
        if not self.chunks:
            return b""
        chunk = self.chunks.pop(0)
        if len(chunk) > n:
            self.chunks.insert(0, chunk[n:])
        return chunk[:n]


@pytest.mark.parametrize("suffix", [("🟠" * 3996 + "hata").encode(), b"x" * 3995 + b"bad\xff!"])
async def test_error_pipe_is_drained_in_bounded_reads_and_keeps_the_last_4000_characters(suffix: bytes) -> None:
    chunks = [b"old diagnostic\n" * 1000] * 8 + [b"\xff", suffix[:1], suffix[1:-1], suffix[-1:]]
    stream = CountedStream(chunks)
    assert await read_error_tail(stream) == suffix.decode(errors="replace")
    assert not stream.chunks
    assert all(0 < n <= 65536 for n in stream.requests), stream.requests
