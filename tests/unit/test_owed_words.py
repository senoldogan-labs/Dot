"""The words that make a run owe a page (item 2581), against a hand-labelled set of Turkish and English requests.

The set holds the owner's own requests from their store (read-only, 2026-12-03; the ones that asked for a plan, and
those that name a plan, a list or a page and ask for none), each marked ``owner``, and written ones for the forms the
store does not have yet: negation, a request for text, a subscription plan, quoted and bracketed text. Precision must be
1: a request read wrongly would hold back a run that answered as asked. The recall the set allows is asserted too.
"""

import pytest

from dotagent.agent.owed_words import owed_page_words, owners_words

# (request, owes a page, from the owner's store)
_LABELLED: tuple[tuple[str, bool, bool], ...] = (
    # The owner's requests that asked for a plan (runs mx7ya1vu, mx7yhfi3, mx45e18k, mx45exzt).
    ("Bir plan yap bakalım kısa", True, True),
    (
        "Bir sesli ajan yapmak isteseydik nasıl bir plan yapardık? Planı oluştur ve bana sun örnek olarak henüz bir "
        "işe başlama",
        True,
        True,
    ),
    ("Bundan sonrası için Plan ne olmalı", True, True),
    ("Bundan sonrası için Plan ne olmalı\n\n(Answer to a question of the run) Evet, her sabah 08:30", True, True),
    # The owner's requests that name a plan, a list, a page or a sort and ask for none.
    ("sayfalari tekrar ac giris yapmaya calisayim.", False, True),
    ("sayfa kapandi mikrofon izni verdim sorun ne", False, True),
    (
        "Yarınki toplantılarımı takvimden bakar mısın\n\n(Bu istek sesli konuşmadan geldi: cevabın sesli okunacak, en "
        "fazla iki kısa cümle, markdown ve liste olmadan; uzun sonucu sohbete yaz, sesle sadece kısa özetini söyle.)",
        False,
        True,
    ),
    ("Her zaman sadece web sitelerinde acik ariyoruz. Neden mesela mobil uygulamalar hedef almiyoruz", False, True),
    (
        "Kullanıcı “Alfabetik sırala” veya “Kategorilere göre düzenle” dediğinde simgeleri yeniden düzenleyen bir "
        "uygulama yapmak istiyorum.",
        False,
        True,
    ),
    ("X, Linkedindeki sayfamizda hergün zamanlayici kur ve projemiz hakkinda paylasimlar yap.", False, True),
    ("Senin yapman gerekenler (bende değil): Bildirimler: Apple TopicDisallowed diyor.", False, True),
    # Turkish, written.
    ("Önümüzdeki hafta için bir çalışma planı hazırla", True, False),
    ("taşınma planini olustur", True, False),
    ("Bana kısa bir plan çıkar", True, False),
    ("Göç için bir yol haritası çıkar", True, False),
    ("Bu adayları sıralı bir liste halinde ver", True, False),
    ("Kitapları önem sırasına göre sırala", True, False),
    ("Bunu sayfa olarak sun", True, False),
    ("Bir plan yap ama metin olarak yaz", False, False),
    ("Plan yap, sayfa yapma", False, False),
    ("Plan yapma, hemen başla", False, False),
    ("Plan yapmadan işe koyul", False, False),
    ("Claude plan limitim doldu mu?", False, False),
    ("Abonelik planımı yükselt", False, False),
    ("Dosyaları tarihe göre sırala", False, False),
    ("Dünkü planlama toplantısının notlarını özetle", False, False),
    ("Planlanmış işleri göster", False, False),
    ("Alışveriş listesine süt ekle", False, False),
    ("> plan yap\nBu alıntıdaki isteği çevir", False, False),
    ('Mesajında "bir plan yap" diyor, ona cevap yaz', False, False),
    # English, written.
    ("Make a plan for the migration", True, False),
    ("Can you write me a short launch plan?", True, False),
    ("What should the plan be for next week?", True, False),
    ("Put together a roadmap for the app", True, False),
    ("Give me a ranked list of the best laptops under 1000 euros", True, False),
    ("Shortlist the three strongest candidates", True, False),
    ("Show it as a page", True, False),
    ("Make a plan, as plain text please", False, False),
    ("Make a plan but no page", False, False),
    ("Upgrade my Claude plan", False, False),
    ("How much is the Pro plan?", False, False),
    ("I hit the plan limit again", False, False),
    ("The plan the team made is in notes.md; summarise it", False, False),
    ("Plan the shelves first, then read each shelf", False, False),
    ("Plan the week on the task board before Monday", False, False),
    ("What is the plan for tomorrow?", False, False),
    ("List the files in src", False, False),
    ("```\nmake a plan\n```\nwhat does this snippet print?", False, False),
)


@pytest.mark.parametrize(("request_text", "owes", "_owner"), _LABELLED)
def test_each_labelled_request(request_text: str, owes: bool, _owner: bool) -> None:
    assert (owed_page_words(request_text) is not None) == owes, owed_page_words(request_text)


def test_the_words_found_are_the_owners() -> None:
    assert owed_page_words("Bir plan yap bakalım kısa") == "plan yap"
    assert owners_words('say "plan it"') == "say  "
