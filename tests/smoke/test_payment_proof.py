"""A payment's yes needs the owner's own proof (item 2339, the owner's yes of 2026-12-01), on a served daemon: a phone
registers its Face ID key with its own key, a passkey answers once a phone confirmed it, and a yes without a proof
that holds is refused on the decision route, from the Mac's token and a phone's key alike, in free mode too. No network
and no model service is used."""

import asyncio
import base64
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from phone_stand_ins import MAC, TAILNET_NAME, own_home_of, pair_phone, served

from dotagent.agent.manager import RunManager
from dotagent.agent.parking import KEPT_SEND_KEY
from dotagent.core.errors import PaymentNotProven, RunConflict
from dotagent.evals.runner import SCRIPTED_MODEL
from dotagent.payments.keys import FACE_ID_NOT_TRUSTED, key_message
from dotagent.payments.proof import PaymentProof, b64url, passkey_message, payment_challenge, payment_message
from dotagent.runtime import Runtime
from dotagent.store.models import ApprovalRecord, EventRecord, RunRecord

pytestmark = pytest.mark.asyncio


@pytest.fixture
def own_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return own_home_of(tmp_path, monkeypatch)


async def _next_of(queue: asyncio.Queue[EventRecord], kind: str) -> EventRecord:
    while True:
        event: EventRecord = await queue.get()
        if event.kind == kind:
            return event


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _sign(key: ec.EllipticCurvePrivateKey, message: bytes) -> str:
    return _b64(key.sign(message, ec.ECDSA(hashes.SHA256())))


async def _payment_card(runtime: Runtime, severity: str, flags: list[str]) -> ApprovalRecord:
    thread = await runtime.store.create_thread("Shop", "ui")
    run: RunRecord = await runtime.store.create_run(
        thread.id, "Buy it.", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "yolo", False, None,
        None,
    )  # fmt: skip
    return await runtime.store.create_approval(run.id, "browser_click", "Pay 12 EUR", severity, {"flags": flags})


def _yes(proof: dict[str, str] | None) -> dict[str, object]:
    return {"approve": True, "note": "", **({"proof": proof} if proof is not None else {})}


async def test_a_payments_yes_is_refused_without_the_owners_proof_on_every_key_and_in_free_mode(
    own_home: Path,
) -> None:
    async with served(own_home) as (client, _, runtime):
        _, phone = await pair_phone(client)
        face = ec.generate_private_key(ec.SECP256R1())
        point: bytes = face.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        # The Mac's token registers no key that answers a payment.
        refused: httpx.Response = await client.post("/phone/payment-key", json={"public_key": _b64(point)}, headers=MAC)
        assert refused.status_code == 403
        registered: httpx.Response = await client.post(
            "/phone/payment-key", json={"public_key": _b64(point)}, headers=phone
        )
        assert registered.status_code == 200, registered.text
        phone_id: str = registered.json()["phones"][0]

        card: ApprovalRecord = await _payment_card(runtime, "high", ["financial"])
        decision: str = f"/approvals/{card.id}/decision"
        runtime.approvals.switch_free(True)
        for headers in (MAC, phone):
            plain: httpx.Response = await client.post(decision, json=_yes(None), headers=headers)
            assert plain.status_code == 403 and "Face ID" in plain.text, plain.text
        wrong: dict[str, str] = {
            "kind": "phone", "key_id": phone_id, "signature": _sign(face, payment_message("apr_other")),
            "client_data": "", "authenticator_data": "",
        }  # fmt: skip
        assert (await client.post(decision, json=_yes(wrong), headers=MAC)).status_code == 403
        assert (await runtime.store.get_approval(card.id)).status == "pending", "a refused yes leaves the card open"
        proof: dict[str, str] = {**wrong, "signature": _sign(face, payment_message(card.id))}
        proven: httpx.Response = await client.post(decision, json=_yes(proof), headers=MAC)
        assert proven.status_code == 200 and proven.json()["status"] == "approved", proven.text

        # The yes kept for the owner of a step that waits (items 483, 484) is held to the same proof.
        kept: ApprovalRecord = await _payment_card(runtime, "high", ["financial"])
        with pytest.raises(PaymentNotProven):
            await runtime.approvals.grant(kept, "ui", "", 1e12, None)
        assert (await runtime.store.get_approval(kept.id)).status == "pending"
        # A no needs no proof; a card that is no payment needs none; a hand-off's yes (the owner paid) needs none.
        other: ApprovalRecord = await _payment_card(runtime, "high", ["financial"])
        no: httpx.Response = await client.post(f"/approvals/{other.id}/decision", json={"approve": False}, headers=MAC)
        assert no.json()["status"] == "denied"
        send: ApprovalRecord = await _payment_card(runtime, "medium", ["message_send"])
        assert (await client.post(f"/approvals/{send.id}/decision", json=_yes(None), headers=MAC)).status_code == 200
        handoff: ApprovalRecord = await _payment_card(runtime, "handoff", ["financial"])
        handed: httpx.Response = await client.post(f"/approvals/{handoff.id}/decision", json=_yes(None), headers=MAC)
        assert handed.status_code == 200, handed.text


async def test_a_passkey_answers_a_payment_only_once_a_phone_confirmed_it_after_face_id(own_home: Path) -> None:
    async with served(own_home) as (client, port, runtime):
        _, phone = await pair_phone(client)
        face = ec.generate_private_key(ec.SECP256R1())
        point: bytes = face.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        await client.post("/phone/payment-key", json={"public_key": _b64(point)}, headers=phone)
        origin: str = f"http://127.0.0.1:{port}"
        passkey = ec.generate_private_key(ec.SECP256R1())
        spki: bytes = passkey.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        # A passkey made with the Mac's token, as a run that reads it could: it waits for a phone.
        added: httpx.Response = await client.post(
            "/payments/passkeys",
            json={"credential_id": "cred_1", "public_key": _b64(spki), "label": "This Mac"},
            headers={**MAC, "Origin": origin},
        )
        assert added.status_code == 200, added.text
        passkey_id: str = added.json()["id"]
        card: ApprovalRecord = await _payment_card(runtime, "high", ["financial"])
        client_data: bytes = json.dumps(
            {"type": "webauthn.get", "challenge": b64url(payment_challenge(card.id)), "origin": origin}
        ).encode()
        rp: str = urlsplit(origin).hostname or ""
        auth: bytes = hashlib.sha256(rp.encode()).digest() + bytes([0x05]) + (7).to_bytes(4, "big")
        proof: dict[str, str] = {
            "kind": "passkey", "key_id": "cred_1",
            "signature": _sign(passkey, auth + hashlib.sha256(client_data).digest()),
            "client_data": b64url(client_data), "authenticator_data": b64url(auth),
        }  # fmt: skip
        decision: str = f"/approvals/{card.id}/decision"
        assert (await client.post(decision, json=_yes(proof), headers=MAC)).status_code == 403, "not confirmed yet"
        confirm: str = f"/payments/passkeys/{passkey_id}/confirm"
        good: dict[str, str] = {"signature": _sign(face, passkey_message(passkey_id))}
        assert (await client.post(confirm, json=good, headers=MAC)).status_code == 403, "only a phone confirms"
        forged: dict[str, str] = {"signature": _sign(passkey, passkey_message(passkey_id))}
        assert (await client.post(confirm, json=forged, headers=phone)).status_code == 422, "the phone's own key"
        assert (await client.post(confirm, json=good, headers=phone)).status_code == 200
        proven: httpx.Response = await client.post(decision, json=_yes(proof), headers=MAC)
        assert proven.status_code == 200 and proven.json()["status"] == "approved", proven.text


def _point(key: ec.EllipticCurvePrivateKey) -> str:
    return _b64(
        key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    )


async def test_a_phone_paired_with_the_token_alone_approves_nothing_until_the_owners_face_approves_it(
    own_home: Path,
) -> None:
    """Item 2342, the independent security review's probe of item 2339: the installation's token pairs a phone; that
    phone's key sends a Face ID key of the run's own, signs a payment and confirms a passkey. Every step is refused
    while the owner's phone's Face ID has not approved its key, and the trust on first use does not open again when the
    owner's phone is removed."""
    async with served(own_home) as (client, _, runtime):
        _, owners = await pair_phone(client)
        owners_face = ec.generate_private_key(ec.SECP256R1())
        first: httpx.Response = await client.post(
            "/phone/payment-key", json={"public_key": _point(owners_face)}, headers=owners
        )
        assert first.json()["sent"] == "trusted"
        owners_id: str = first.json()["phones"][0]

        # From here on, what a run that reads the installation's token can do.
        fake_id, fake = await pair_phone(client)
        runs_face = ec.generate_private_key(ec.SECP256R1())
        sent: httpx.Response = await client.post(
            "/phone/payment-key", json={"public_key": _point(runs_face)}, headers=fake
        )
        assert sent.json()["sent"] == "pending" and sent.json()["phones"] == [owners_id], sent.text
        card: ApprovalRecord = await _payment_card(runtime, "high", ["financial"])
        forged: dict[str, str] = {
            "kind": "phone", "key_id": fake_id, "signature": _sign(runs_face, payment_message(card.id)),
            "client_data": "", "authenticator_data": "",
        }  # fmt: skip
        decided: httpx.Response = await client.post(f"/approvals/{card.id}/decision", json=_yes(forged), headers=MAC)
        assert decided.status_code == 403, decided.text
        # A passkey the run makes, confirmed by the fake phone: refused.
        passkey = ec.generate_private_key(ec.SECP256R1())
        spki: bytes = passkey.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        added: httpx.Response = await client.post(
            "/payments/passkeys",
            json={"credential_id": "cred_run", "public_key": _b64(spki), "label": "Mine"},
            headers={**MAC, "Origin": f"https://{TAILNET_NAME}", "Host": TAILNET_NAME},
        )
        confirm: dict[str, str] = {"signature": _sign(runs_face, passkey_message(added.json()["id"]))}
        confirmed = await client.post(f"/payments/passkeys/{added.json()['id']}/confirm", json=confirm, headers=fake)
        assert confirmed.status_code == 422, confirmed.text
        # The fake phone approves its own key: refused; only a registered key's Face ID does.
        own: dict[str, str] = {"signature": _sign(runs_face, key_message(fake_id, _point(runs_face)))}
        assert (await client.post(f"/payments/phone-keys/{fake_id}/approve", json=own, headers=fake)).status_code == 422
        # The owner's phone was removed with the token: the trust on first use stays closed.
        assert (await client.delete(f"/phone/phones/{owners_id}", headers=MAC)).status_code == 204
        again: httpx.Response = await client.post(
            "/phone/payment-key", json={"public_key": _point(runs_face)}, headers=fake
        )
        assert again.json()["sent"] == "pending" and again.json()["phones"] == [], again.text
        assert (await client.post(f"/approvals/{card.id}/decision", json=_yes(forged), headers=MAC)).status_code == 403


async def test_the_owners_face_approves_a_new_devices_key(own_home: Path) -> None:
    async with served(own_home) as (client, _, runtime):
        _, owners = await pair_phone(client)
        owners_face = ec.generate_private_key(ec.SECP256R1())
        await client.post("/phone/payment-key", json={"public_key": _point(owners_face)}, headers=owners)
        new_id, new = await pair_phone(client)
        new_face = ec.generate_private_key(ec.SECP256R1())
        await client.post("/phone/payment-key", json={"public_key": _point(new_face)}, headers=new)
        approve: dict[str, str] = {"signature": _sign(owners_face, key_message(new_id, _point(new_face)))}
        done: httpx.Response = await client.post(f"/payments/phone-keys/{new_id}/approve", json=approve, headers=owners)
        assert done.status_code == 200 and new_id in done.json()["phones"], done.text
        card: ApprovalRecord = await _payment_card(runtime, "high", ["financial"])
        proof: dict[str, str] = {
            "kind": "phone", "key_id": new_id, "signature": _sign(new_face, payment_message(card.id)),
            "client_data": "", "authenticator_data": "",
        }  # fmt: skip
        assert (await client.post(f"/approvals/{card.id}/decision", json=_yes(proof), headers=MAC)).status_code == 200


async def test_a_payments_yes_by_a_key_that_waits_is_refused_in_words_that_say_where_to_trust_it(
    own_home: Path,
) -> None:
    """Item 3947: the owner removed their one phone and paired it again. No phone is left to approve its key, so its
    yes is refused as before, now with a code and the way to Dot Pair."""
    async with served(own_home) as (client, _, runtime):
        old_id, old = await pair_phone(client)
        old_face = ec.generate_private_key(ec.SECP256R1())
        await client.post("/phone/payment-key", json={"public_key": _point(old_face)}, headers=old)
        assert (await client.delete(f"/phone/phones/{old_id}", headers=MAC)).status_code == 204
        new_id, new = await pair_phone(client)
        new_face = ec.generate_private_key(ec.SECP256R1())
        sent: httpx.Response = await client.post(
            "/phone/payment-key", json={"public_key": _point(new_face)}, headers=new
        )
        assert sent.json()["sent"] == "pending", sent.text
        card: ApprovalRecord = await _payment_card(runtime, "high", ["financial"])
        proof: dict[str, str] = {
            "kind": "phone", "key_id": new_id, "signature": _sign(new_face, payment_message(card.id)),
            "client_data": "", "authenticator_data": "",
        }  # fmt: skip

        answered: httpx.Response = await client.post(f"/approvals/{card.id}/decision", json=_yes(proof), headers=MAC)

        assert answered.status_code == 403, answered.text
        assert answered.json()["context"]["code"] == FACE_ID_NOT_TRUSTED, answered.text
        assert "open Dot Pair on your Mac" in answered.json()["message"], answered.text
        assert (await runtime.store.get_approval(card.id)).status == "pending"


async def test_a_payments_yes_stored_without_its_proof_is_not_used(own_home: Path) -> None:
    """Item 2342: the yes is judged again where it is used. A row decided in the database with no proof kept (another
    process, or a write that bypassed the broker) reaches the waiting run as a no, and a kept step's permit is not
    spent."""
    async with served(own_home) as (_, _, runtime):
        thread = await runtime.store.create_thread("Shop", "ui")
        run: RunRecord = await runtime.store.create_run(
            thread.id, "Buy it.", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "yolo", False,
            None, None,
        )  # fmt: skip
        async with runtime.bus.subscribe(run.id) as events:
            waiting = asyncio.create_task(
                runtime.approvals.request(run.id, "browser_click", "Pay", "high", {"flags": ["financial"]})
            )
            asked = await asyncio.wait_for(_next_of(events.queue, "approval_requested"), 5.0)
        approval_id: str = str(asked.data["approval_id"])
        await runtime.store.decide_approval(approval_id, "approved", "ui", "")
        await runtime.approvals.take_stored_decisions()
        outcome = await asyncio.wait_for(waiting, 5.0)
        assert outcome.status == "denied", outcome
        assert not await runtime.approvals.still_proven(await runtime.store.get_approval(approval_id))


async def test_a_kept_payment_answered_yes_without_proof_starts_nothing(own_home: Path) -> None:
    """Item 2498 (the deep review of 2026-12-01, L20): a yes to a payment the run kept for the owner is proven before
    the work is carried on, so one without the owner's proof is refused with no run started from it, and the card
    stays kept."""
    async with served(own_home) as (client, _, runtime):
        thread = await runtime.store.create_thread("Shop", "ui")
        run: RunRecord = await runtime.store.create_run(
            thread.id, "Buy it.", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "yolo", False, None,
            None,
        )  # fmt: skip
        await runtime.store.finish_run(run.id, "done", "Kept the payment for you.")
        kept: ApprovalRecord = await runtime.store.create_kept_approval(
            run.id, "browser_click", "Pay 12 EUR", "high", {"flags": ["financial"], KEPT_SEND_KEY: True, "exact": True},
            "digest_1", time.time() + 3600, thread.id, None,
        )  # fmt: skip
        refused: httpx.Response = await client.post(f"/approvals/{kept.id}/decision", json=_yes(None), headers=MAC)
        assert refused.status_code == 403 and "Face ID" in refused.text, refused.text
        assert (await runtime.store.get_approval(kept.id)).status == "left"
        assert [listed.id for listed in await runtime.store.list_runs(10, thread.id)] == [run.id]


async def test_a_kept_payments_yes_is_judged_once_and_stored_before_the_work_is_carried_on(own_home: Path) -> None:
    """Item 2498 (the independent security review): a kept payment's proof is judged once, as its yes is stored, and
    only then is the work carried on. Judged before the work and again as it was stored, a proof that held the first
    time and not the second (a payment key taken back meanwhile) started a run and then had its yes refused."""
    judged: list[str] = []

    async def holds_once(record: ApprovalRecord, proof: PaymentProof) -> bool:
        judged.append(record.id)
        return len(judged) == 1

    async with served(own_home) as (client, _, runtime):
        runtime.approvals.prove_payments_with(holds_once)
        thread = await runtime.store.create_thread("Shop", "ui")
        run: RunRecord = await runtime.store.create_run(
            thread.id, "Buy it.", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "yolo", False, None,
            None,
        )  # fmt: skip
        await runtime.store.finish_run(run.id, "done", "Kept the payment for you.")
        kept: ApprovalRecord = await runtime.store.create_kept_approval(
            run.id, "browser_click", "Pay 12 EUR", "high", {"flags": ["financial"], KEPT_SEND_KEY: True, "exact": True},
            "digest_1", time.time() + 3600, thread.id, None,
        )  # fmt: skip
        proof: dict[str, str] = {
            "kind": "phone", "key_id": "phone_1", "signature": "c2ln", "client_data": "", "authenticator_data": "",
        }  # fmt: skip
        answered: httpx.Response = await client.post(f"/approvals/{kept.id}/decision", json=_yes(proof), headers=MAC)
        assert answered.status_code == 200, answered.text
        assert judged[:1] == [kept.id]
        assert (await runtime.store.get_approval(kept.id)).status == "approved"


async def _kept_payment_send(runtime: Runtime) -> tuple[str, str, ApprovalRecord]:
    """A payment a run that ended kept for the owner, its answer carrying the work on: the chat, the run, the card."""
    thread = await runtime.store.create_thread("Shop", "ui")
    run: RunRecord = await runtime.store.create_run(
        thread.id, "Buy it.", "task", SCRIPTED_MODEL, None, "ui", "medium", "standard", None, "yolo", False, None,
        None,
    )  # fmt: skip
    await runtime.store.finish_run(run.id, "done", "Kept the payment for you.")
    kept: ApprovalRecord = await runtime.store.create_kept_approval(
        run.id, "browser_click", "Pay 12 EUR", "high", {"flags": ["financial"], KEPT_SEND_KEY: True, "exact": True},
        "digest_1", time.time() + 3600, thread.id, None,
    )  # fmt: skip
    return thread.id, run.id, kept


_ANY_PROOF: dict[str, str] = {
    "kind": "phone", "key_id": "phone_1", "signature": "c2ln", "client_data": "", "authenticator_data": "",
}  # fmt: skip


async def _holds(record: ApprovalRecord, proof: PaymentProof) -> bool:
    return True


async def test_a_kept_payment_that_cannot_be_delivered_is_answered_again_and_delivered_once(own_home: Path) -> None:
    """Item 3724: a run of another process works on the chat, so the yes reaches nobody: the card stays open, its proof
    dropped, no page told and no run started. Answered again once that run ended, twice at the same moment (the phone
    and the web), it is delivered once."""
    async with served(own_home) as (client, _, runtime):
        runtime.approvals.prove_payments_with(_holds)
        thread_id, run_id, kept = await _kept_payment_send(runtime)
        other: RunRecord = await runtime.store.create_run(
            thread_id, "Elsewhere.", "task", SCRIPTED_MODEL, None, "cli", "medium", "standard", None, "yolo", False,
            None, None,
        )  # fmt: skip
        decision: str = f"/approvals/{kept.id}/decision"

        refused: httpx.Response = await client.post(decision, json=_yes(_ANY_PROOF), headers=MAC)

        assert refused.status_code == 409 and "another process" in refused.text, refused.text
        opened: ApprovalRecord = await runtime.store.get_approval(kept.id)
        assert (opened.status, opened.decided_by, opened.decided_at) == ("left", None, None)
        assert await runtime.store.payment_proof(kept.id) is None
        assert await runtime.store.last_event(run_id, "approval_decided") is None
        assert [listed.id for listed in await runtime.store.list_runs(10, thread_id)] == [other.id, run_id]

        await runtime.store.finish_run(other.id, "done", "Done elsewhere.")
        answers: list[httpx.Response] = list(
            await asyncio.gather(*(client.post(decision, json=_yes(_ANY_PROOF), headers=MAC) for _ in range(2)))
        )

        assert sorted(answer.status_code for answer in answers) == [200, 409], [answer.text for answer in answers]
        assert (await runtime.store.get_approval(kept.id)).status == "approved"
        assert await runtime.store.payment_proof(kept.id) is not None
        assert await runtime.store.last_event(run_id, "approval_decided") is not None
        # The first run and the one the yes started. That one has no model to answer it and fails at once, and Dot may
        # go on from it by itself in a run of its own (its source is "resume").
        started: list[str] = [run.source for run in await runtime.store.list_runs(10, thread_id)]
        assert started.count("ui") == 2, started


async def test_a_kept_payment_that_loses_its_chat_to_another_start_stays_open(own_home: Path) -> None:
    """Item 3724: the chat is claimed by something else as the yes is carried on (here a deletion, which claims it as a
    start does): the yes reaches nobody and the card stays open."""
    async with served(own_home) as (_, _, runtime):
        runtime.approvals.prove_payments_with(_holds)
        thread_id, run_id, kept = await _kept_payment_send(runtime)
        manager: RunManager = RunManager(runtime)
        proof: PaymentProof = PaymentProof.model_validate(_ANY_PROOF)

        with manager.deleting_threads([thread_id]), pytest.raises(RunConflict):
            await manager.decide(kept.id, True, "ui", "", proof)

        assert (await runtime.store.get_approval(kept.id)).status == "left"
        assert await runtime.store.payment_proof(kept.id) is None
        assert [listed.id for listed in await runtime.store.list_runs(10, thread_id)] == [run_id]


async def test_the_same_yes_to_a_kept_payment_is_stored_once(own_home: Path) -> None:
    """Item 3819: a second yes with the same source and note, given for the card as it was before the first, is refused,
    so it carries nothing on. A card opened again takes a new one, and none without its proof."""
    async with served(own_home) as (_, _, runtime):
        runtime.approvals.prove_payments_with(_holds)
        _, _, kept = await _kept_payment_send(runtime)
        proof: PaymentProof = PaymentProof.model_validate(_ANY_PROOF)

        approved: ApprovalRecord = await runtime.approvals.approve_kept_payment(kept, "ui", "", proof)
        kept_with: str | None = await runtime.store.payment_proof(kept.id)
        other: PaymentProof = PaymentProof.model_validate({**_ANY_PROOF, "signature": "b3RoZXI="})
        with pytest.raises(RunConflict, match="decided meanwhile"):
            await runtime.approvals.approve_kept_payment(kept, "ui", "", other)
        assert kept_with is not None and await runtime.store.payment_proof(kept.id) == kept_with

        assert (await runtime.approvals.reopen(approved)).status == "left"
        assert await runtime.store.payment_proof(kept.id) is None
        assert (await runtime.approvals.approve_kept_payment(kept, "ui", "", proof)).status == "approved"
