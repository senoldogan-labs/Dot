"""Which words of a query are used to find notes, on fixed sentences."""

from dotagent.memory.words import lowercase, search_terms


def test_a_long_query_is_cut_to_its_first_words() -> None:
    terms: tuple[str, ...] = search_terms(" ".join(f"word{number}" for number in range(40)))
    assert terms == tuple(f"word{number}" for number in range(24))


def test_the_turkish_dotted_capital_i_becomes_a_plain_i() -> None:
    assert lowercase("ŞEKER İÇİN") == "şeker için"
    assert lowercase("İstanbul") == "istanbul"
    assert "̇" not in lowercase("İİİ")
