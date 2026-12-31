"""What macOS makes for a call on a worker thread goes as the call ends (item 4448). It stayed for the life of the
daemon: half a gigabyte an hour while the pairing window, which has its code drawn every third second, was open.

Each call is measured in a process of its own (this file, run as a script): one takes what another gave back."""

import asyncio
import gc
import io
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from PIL import Image

from dotagent.core.photos import drawn_by_macos
from dotagent.memory_watch import footprint_mb

_PAGES: int = 40


def _pdf() -> bytes:
    """A made-up PDF whose pages have 45 lines of text each."""
    font: str = "/Resources << /Font << /F1 3 0 R >> >>"
    objects: list[str] = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {_PAGES} /Kids [{' '.join(f'{4 + 2 * page} 0 R' for page in range(_PAGES))}] >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for page in range(_PAGES):
        lines: str = " ".join(f"(Page {page} line {line} harbour ledger meadow signal) Tj T*" for line in range(45))
        text: str = f"BT /F1 11 Tf 14 TL 60 760 Td {lines} ET"
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {5 + 2 * page} 0 R {font} >>")
        objects.append(f"<< /Length {len(text)} >>\nstream\n{text}\nendstream")
    made: bytes = b"%PDF-1.4\n"
    places: list[int] = []
    for number, body in enumerate(objects, start=1):
        places.append(len(made))
        made += f"{number} 0 obj\n{body}\nendobj\n".encode()
    table: str = "".join(f"{place:010d} 00000 n \n" for place in places)
    end: str = f"trailer\n<< /Root 1 0 R /Size {len(objects) + 1} >>\nstartxref\n{len(made)}\n%%EOF\n"
    return made + f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}{end}".encode()


def _pairing_code(_folder: Path) -> Callable[[], object]:
    from dotagent.qr import qr_png

    return lambda: qr_png("dotnext://pair?host=https%3A%2F%2Fmade-up.example&code=7KQ2-M9XD")


def _pdf_shown(folder: Path) -> Callable[[], object]:
    from dotagent.previews.pdfpages import pdf_text

    path: Path = folder / "made-up.pdf"
    path.write_bytes(_pdf())
    return lambda: pdf_text(path, 200_000)


def _pdf_fetched(_folder: Path) -> Callable[[], object]:
    from dotagent.web.pdf import pdf_to_text_cut

    data: bytes = _pdf()
    return lambda: pdf_to_text_cut(data, "https://example.com/a.pdf", 200_000)


def _photo(_folder: Path) -> Callable[[], object]:
    drawn: io.BytesIO = io.BytesIO()
    Image.new("RGB", (900, 600), "white").save(drawn, "TIFF")
    return lambda: drawn_by_macos(drawn.getvalue())


# Each with the calls that left 30 to 100 MB behind before.
_CALLS: dict[str, tuple[Callable[[Path], Callable[[], object]], int]] = {
    "pairing code": (_pairing_code, 80),
    "PDF shown": (_pdf_shown, 5),
    "PDF fetched": (_pdf_fetched, 5),
    "photo": (_photo, 40),
}


async def _left_by(name: str, folder: Path) -> int:
    """The MB that stay after the calls ``name`` on a worker thread, as the daemon makes them."""
    made, calls = _CALLS[name]
    work: Callable[[], object] = made(folder)
    await asyncio.to_thread(work)  # what macOS loads once
    gc.collect()
    before: int = footprint_mb()
    for _ in range(calls):
        await asyncio.to_thread(work)
    gc.collect()
    return footprint_mb() - before


@pytest.mark.macos
@pytest.mark.parametrize("name", list(_CALLS))
def test_what_macos_makes_on_a_worker_thread_goes_with_the_call(tmp_path: Path, name: str) -> None:
    ran = subprocess.run([sys.executable, __file__, name, str(tmp_path)], capture_output=True, text=True, check=True)
    assert int(ran.stdout) < 15


if __name__ == "__main__":
    print(asyncio.run(_left_by(sys.argv[1], Path(sys.argv[2]))))
