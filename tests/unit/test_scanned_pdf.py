"""``read_file`` reads a PDF whose pages are only pictures, as a scanner makes them (item 4461): macOS's Vision reads
the words of made-up letters in Finnish, Turkish and English here, drawn grey, a little soft, noisy and slightly turned.
How a scan is paged, and what is said of it, is tested without macOS in ``test_read_pdf_pages.py``."""

import random
import re
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from dotagent.tools import files

pytestmark = pytest.mark.macos

_FONT: Path = Path("/System/Library/Fonts/Supplemental/Arial.ttf")
_LETTERS: dict[str, str] = {
    "Finnish": """Jokirannan palvelutoimisto
Päiväys 12.11.2026
Hyvä asiakas
Olemme käsitelleet hakemuksenne, joka saapui meille marraskuussa. Päätös on
myönteinen, ja korvaus maksetaan tilillenne viimeistään 28.11.2026. Päätöksen
perustelut löytyvät tämän kirjeen kääntöpuolelta.
Tarkistakaa, että osoitteenne ja tilinumeronne ovat oikein. Jos tiedoissa on
virheitä, ilmoittakaa niistä meille kirjallisesti ennen kuin määräaika päättyy.
Myöhässä tulleita ilmoituksia ei voida ottaa huomioon. Säilyttäkää tämä päätös,
sillä tarvitsette sitä, kun täytätte ensi vuoden veroilmoituksen.
Jos olette tyytymätön päätökseen, voitte hakea siihen muutosta kolmenkymmenen
päivän kuluessa. Liittäkää mukaan jäljennös tästä päätöksestä.
Ystävällisin terveisin
Äänekoski Hyvönen""",
    "Turkish": """Irmak Hizmet Ofisi
Tarih 12.11.2026
Sayın ilgili
Kasım ayında bize ulaşan başvurunuzu inceledik. Karar olumludur ve ödeme en geç
28.11.2026 tarihinde hesabınıza yatırılacaktır. Kararın gerekçeleri bu mektubun
arka yüzünde yer almaktadır.
Adresinizin ve hesap numaranızın doğru olduğunu kontrol ediniz. Bilgilerde
yanlışlık varsa süre dolmadan önce bize yazılı olarak bildiriniz. Geç gelen
bildirimler dikkate alınamaz. Bu kararı saklayınız, çünkü gelecek yılın vergi
beyannamesini doldururken ona ihtiyacınız olacaktır.
Karardan memnun değilseniz, kararı öğrendiğiniz günden başlayarak otuz gün
içinde itiraz edebilirsiniz. Bu kararın bir örneğini ekleyiniz.
Saygılarımızla
Çiğdem Üğüdücü""",
    "English": """Riverbank Service Office
Date 12 November 2026
Dear customer
We have dealt with the application that reached us in November. The decision is
in your favour, and the payment will be made to your account by 28 November at
the latest. The reasons for the decision are on the back of this letter.
Please check that your address and your account number are correct. If there is a
mistake, tell us in writing before the time limit ends. Notices that arrive late
cannot be taken into account. Keep this decision, since you will need it when you
fill in next year's tax return.
If you are not satisfied with the decision, you may appeal within thirty days.
Enclose a copy of this decision.
Yours sincerely
Abigail Whitcombe""",
}


@pytest.fixture(autouse=True)
def nothing_kept() -> Iterator[None]:
    files._PDF_KEPT.clear()
    yield
    files._PDF_KEPT.clear()


def _scan(rows: list[list[str]], dpi: int, turned: float) -> Image.Image:
    """An A4 page with the cells of ``rows`` side by side as a scanner of 150 or 300 ``dpi`` gives it, ``turned`` by
    that many degrees; the same at each call."""
    page: Image.Image = Image.new("L", (2480, 3508), 248)
    pen: ImageDraw.ImageDraw = ImageDraw.Draw(page)
    font: ImageFont.FreeTypeFont = ImageFont.truetype(str(_FONT), 46)
    for down, row in enumerate(rows):
        for across, cell in enumerate(row):
            pen.text((240 + across * 1560, 300 + down * 63), cell, font=font, fill=30)
    page = page.rotate(turned, resample=Image.Resampling.BICUBIC, fillcolor=248).reduce(300 // dpi)
    noise: Image.Image = Image.frombytes("L", page.size, random.Random(4461).randbytes(page.width * page.height))
    return Image.blend(page.filter(ImageFilter.GaussianBlur(dpi / 375)), noise, 0.03)


def _pdf(path: Path, dpi: int, pages: list[Image.Image]) -> Path:
    pages[0].save(path, "PDF", resolution=dpi, quality=70, save_all=True, append_images=pages[1:])
    return path


def _lines(path: Path) -> list[str]:
    """What ``read_file`` shows of the file, its line numbers and its last word left out."""
    told: str = files._read_blocking(path, 1, 2000, 100_000, 1568, 80).text
    return [line.split("\t", 1)[1] for line in told.splitlines()[:-1]]


@pytest.mark.parametrize(("dpi", "turned"), [(150, 1.5), (300, -0.8)])
@pytest.mark.parametrize("language", list(_LETTERS))
def test_a_scanned_letter_comes_back_with_its_words(tmp_path: Path, language: str, dpi: int, turned: float) -> None:
    letter: str = _LETTERS[language]
    read: list[str] = _lines(
        _pdf(tmp_path / "letter.pdf", dpi, [_scan([[row] for row in letter.splitlines()], dpi, turned)])
    )
    assert read[:1] == ["[read from the picture of page 1: a letter may be wrong]"]
    meant: Counter[str] = Counter(letter.split())
    lost: Counter[str] = meant - Counter(" ".join(read[1:]).split())
    assert lost.total() <= 0.05 * meant.total(), (sorted(lost), read)


@pytest.mark.parametrize("later", [0, 1])
@pytest.mark.parametrize("turned", [0.0, 2.0, -2.0])
def test_an_amount_stands_beside_its_words_on_a_turned_page(tmp_path: Path, turned: float, later: int) -> None:
    """Vision gives a table column by column, and a page turned by two degrees has its amounts a row off. Where they
    begin a row ``later`` than the words, under a heading, and end a row after them, as many rows would fill if each
    went up by one."""
    words: list[str] = [*(f"Maksu {number}" for number in range(1, 13)), *[""] * later]
    amounts: list[str] = [*[""] * later, *(f"{number * 11},50 euroa" for number in range(1, 13))]
    table: list[list[str]] = [list(row) for row in zip(words, amounts, strict=True)]
    read: list[str] = _lines(_pdf(tmp_path / "table.pdf", 150, [_scan(table, 150, turned)]))
    assert [re.findall(r"\d+", row) for row in read[1:]] == [re.findall(r"\d+", " ".join(row)) for row in table], read


@pytest.mark.parametrize("quarters", [1, 2, 3])
def test_a_page_scanned_on_its_side_or_its_head_is_read_from_its_first_line(tmp_path: Path, quarters: int) -> None:
    letter: list[str] = ["Dear customer", "The decision is in your favour", "Yours sincerely"]
    page: Image.Image = _scan([[row] for row in letter], 150, 0.5).rotate(90 * quarters, expand=True)
    assert _lines(_pdf(tmp_path / "turned.pdf", 150, [page]))[1:] == letter
