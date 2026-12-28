"""How a page names the fields of a payment card, as JavaScript both of Dot's browsers read (items 4156 and 4378)."""

# How a field of a payment card is named: its number's and its code's. Read by the script below and by the fill of a
# login typed on a card (item 4378, :func:`dotagent.browser.driver.payment_field`).
CARD_FIELD_PATTERNS: str = r"""
  // What a page calls the field of a card's number and of its code, in the owner's languages, with the word before the
  // card; and the words before a card that pays for nothing: an identity card's, a driving licence's ("ajokortti").
  const CARD_NUMBER = new RegExp(
    "(\\p{L}*)[-_ ]?(?:card|kart[i\\u0131]?|kortti|kortin|kort|karten)[-_ ]?" +
    "(?:#|numb|nbr|numar|numer|numm|(?:no|num|nro|nr)(?!\\p{L}))", "gu");
  const CARD_WORDS = new RegExp(
    "(^|[^a-z])cc[-_ ]?num|^(?:debit|credit|bank|kredi|banka|luotto|pankki)[-_ ]?(?:card|kart[i\\u0131]?|kortti)$|" +
    "n[u\\u00fa]m[e\\u00e9]ro de (?:la )?(?:carte|tarjeta)", "u");
  // The short names of a card's code count wherever they stand ("txtcvv", "cvcnummer", "CVCode"), but in the one word
  // that holds one: "cvCoverLetter" (item 4156).
  const CARD_CODE = new RegExp(
    "cvv|cvc(?!over)|csc|cv[-_ ]code|security code|card code|g\\u00fcvenlik kodu|turvakoodi|pr\\u00fcfnummer|" +
    "cryptogramme", "u");
  const PAYS_NOTHING = new RegExp(
    "^(?:id|sim|dis|post|score|flash|kela)$|(?:identity|residence|permit|insurance|health|member|membership|loyalty|" +
    "library|student|kimlik|\\u00f6\\u011frenci|sigorta|henkil\\u00f6|ajo|kirjasto|j\\u00e4sen|asiakas|lupa|" +
    "medlems|ausweis|versicherten)$", "u");
  const namesCardNumber = (one) => CARD_WORDS.test(one) ||
    Array.from(one.matchAll(CARD_NUMBER)).some((found) => !PAYS_NOTHING.test(found[1]));
"""
