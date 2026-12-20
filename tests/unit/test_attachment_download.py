"""A file attached to a message, given back as it was kept (item 3535): Edit from here and a Retry left in the box
put the message's files back in the phone's composer, and a document had no route that gave its bytes."""

import asyncio
from pathlib import Path

import pytest
from fastapi.responses import FileResponse

from dotagent.agent.attachments import StoredAttachment, store_attachment
from dotagent.core.errors import NotFoundError
from dotagent.server.routes_files import _attachment_download


async def test_a_document_comes_back_as_it_was_kept(tmp_path: Path) -> None:
    stored: StoredAttachment = store_attachment(tmp_path, "letter.txt", "text/plain", b"Tuesday suits me.\n")
    answer: FileResponse = await _attachment_download(tmp_path, tmp_path, stored.id)
    # A download, never inline under the file's own type; the phone takes the type from the name's ending.
    assert answer.media_type == "application/octet-stream"
    assert answer.headers["content-disposition"] == "attachment; filename*=UTF-8''letter.txt"
    assert await asyncio.to_thread(Path(answer.path).read_bytes) == b"Tuesday suits me.\n"
    with pytest.raises(NotFoundError):
        await _attachment_download(tmp_path, tmp_path, "att_missing")
