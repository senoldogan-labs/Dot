"""Private review adapter. No route or model may mint an owner decision or serialize the held draft."""

import asyncio
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from secrets import token_urlsafe
from time import time as _now

from dotagent.core.errors import InvalidValueError, StoreError
from dotagent.core.text import redact_known
from dotagent.core.types import FrozenModel
from dotagent.memory.correction import (
    CorrectionDraft,
    CorrectionRefusal,
    CorrectionWriteRefused,
    ObservedFact,
    OwnerConfirmation,
    review_target,
)
from dotagent.memory.service import checked_text, normalize_text
from dotagent.policy.elements import looks_like_key
from dotagent.secrets import known_secrets, mask_filled
from dotagent.store.correction_receipts import (
    CORRECTION_UNDONE_PREFIX,
    CorrectionReceipt,
    _fingerprint,
    correction_version,
)
from dotagent.store.db import Store

_OFFER_S = 60


class CorrectionParty(FrozenModel):
    owner: str
    device: str
    thread: str


class VerifiedCorrectionPress(FrozenModel):
    """Only the future paired owner-proof boundary may construct this, never a request body or tool."""

    party: CorrectionParty
    event_id: str
    digest: str
    at: float


class CorrectionPreview(FrozenModel):
    event_id: str
    expires_at: float
    target: str
    old: str
    new: str
    digest: str = ""


@dataclass(frozen=True, repr=False)
class HeldCorrection:
    # The future transport may show only preview, never this snapshot.
    preview: CorrectionPreview
    party: CorrectionParty
    draft: CorrectionDraft
    facts: tuple[ObservedFact, ...]
    prior: str | None


def _strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    else:
        entries = value.values() if isinstance(value, dict) else value if isinstance(value, (tuple, list)) else ()
        for entry in entries:
            yield from _strings(entry)


def _forbidden(text: str, known: Sequence[str]) -> bool:
    return any(looks_like_key(words) or redact_known(words, known) != words for words in (text, normalize_text(text)))


async def _canonical(draft: CorrectionDraft, prior: str | None, max_chars: int) -> str | CorrectionRefusal:
    known = await asyncio.to_thread(known_secrets, filled=False)
    old = (draft.previous.note.model_dump(), draft.scope.model_dump(), prior)
    if any(_forbidden(word, known) or mask_filled(word) != word for word in _strings(old)):
        return CorrectionRefusal.UNAVAILABLE  # An exact old snapshot containing sensitive data cannot be reviewed here.
    if _forbidden(draft.content, known):
        return CorrectionRefusal.SECRET
    try:
        # Filled values are masked, not used to refuse guesses. Review only the text that could actually be saved.
        return mask_filled(checked_text(draft.content, max_chars))
    except InvalidValueError:
        return CorrectionRefusal.INVALID_TEXT


def _binding(hold: HeldCorrection) -> str:
    shown = hold.preview.model_dump(exclude={"digest"})
    scope = hold.draft.scope.model_dump()
    mark = correction_version(hold.draft.previous.note)
    return _fingerprint(
        ("memory-correction:v1", hold.party.model_dump(), shown, scope, mark, hold.draft.content, hold.prior)
    )


async def prepare_correction(
    store: Store,
    party: CorrectionParty,
    draft: CorrectionDraft,
    facts: Sequence[ObservedFact],
    *,
    prior: str | None,
    max_chars: int,
) -> HeldCorrection | CorrectionRefusal:
    """Prepare a preview of the owner's exact selection and independently scoped candidates, not a match search."""
    if not all(word.strip() for word in (party.owner, party.device, party.thread)):
        return CorrectionRefusal.NO_CONFIRMATION
    rows = {note.id: note for note in await store.get_memories([fact.note.id for fact in facts])}
    current = tuple(fact.model_copy(update={"note": rows[fact.note.id]}) for fact in facts if fact.note.id in rows)
    event, now = token_urlsafe(24), _now()
    earlier = None
    if prior is not None and await store.kv_get(CORRECTION_UNDONE_PREFIX + prior) is None:
        earlier = await store.memory_correction_receipt(prior)
    canonical = await _canonical(draft, prior, max_chars)
    if isinstance(canonical, CorrectionRefusal):
        return canonical
    safe = draft.model_copy(update={"content": canonical})
    target = review_target(safe, current, now=now, prior=earlier, prior_id=prior, event_id=event)
    if isinstance(target, CorrectionRefusal):
        return target
    preview = CorrectionPreview(
        event_id=event,
        expires_at=now + _OFFER_S,
        target=target.id,
        old=target.content,
        new=canonical,
    )
    hold = HeldCorrection(preview, party, safe, current, prior)
    return replace(hold, preview=preview.model_copy(update={"digest": _binding(hold)}))


async def confirm_correction(
    store: Store, hold: HeldCorrection, press: VerifiedCorrectionPress, *, max_chars: int
) -> CorrectionReceipt | CorrectionRefusal:
    if (
        press.party != hold.party
        or press.event_id != hold.preview.event_id
        or press.digest != hold.preview.digest
        or not hold.preview.expires_at - _OFFER_S <= press.at < hold.preview.expires_at
        or not press.at <= _now()
        or _binding(hold) != press.digest
    ):
        return CorrectionRefusal.NO_CONFIRMATION
    proof = OwnerConfirmation(event_id=press.event_id, at=press.at, draft=hold.draft, prior_correction_id=hold.prior)

    async def guard() -> None:
        canonical = await _canonical(hold.draft, hold.prior, max_chars)
        if isinstance(canonical, CorrectionRefusal):
            raise CorrectionWriteRefused(canonical, press.event_id)
        if canonical != hold.draft.content:
            raise CorrectionWriteRefused(CorrectionRefusal.NOT_CURRENT, press.event_id)
        if _now() >= hold.preview.expires_at:
            raise CorrectionWriteRefused(CorrectionRefusal.EXPIRED, press.event_id)

    try:
        # The store reads an exact historic receipt first; mutable write checks cannot erase its result.
        return await store.commit_memory_correction(
            proof, hold.facts, None, max_chars=max_chars, run_tainted=False, guard=guard
        )
    except CorrectionWriteRefused as refused:
        return refused.reason
    except (InvalidValueError, StoreError):
        return CorrectionRefusal.UNKNOWN_RESULT  # A failed readback is not proof that no write happened.
