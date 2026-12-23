"""Routes of the official sign-ins of Google and Microsoft (item 422): the providers, whether the owner's client is
set and the accounts signed in; a sign-in started for a browser on this Mac, and the one that allows an account drafts
and sending (item 2047); an account signed out. The browser comes
back to ``/oauth/callback`` (:mod:`dotagent.server.routes_mcp`), which hands it to the accounts first. No token, code
or address is logged."""

import time
from collections.abc import Mapping

from fastapi import APIRouter, Request
from pydantic import JsonValue

from dotagent.core.errors import PhoneRefused, SignInError
from dotagent.core.types import FrozenModel
from dotagent.oauth.accounts import ProviderView
from dotagent.oauth.providers import PROVIDERS, ProviderId
from dotagent.server.context import ServerContext
from dotagent.server.guard import DOT_PAIR, from_a_phone, mac_only_context
from dotagent.server.views import SignInLink


class SignedOutView(FrozenModel):
    """``DELETE /api/accounts/{provider}/{address}``: whether the provider ended the sign-in's grant, the sentence that
    says where to end it when it did not, and the providers as they stand now."""

    revoked: bool
    notice: str | None
    providers: list[ProviderView]


# The names of this Mac's own loopback address, which a provider sends the browser back to.
_LOOPBACK: frozenset[str] = frozenset({"127.0.0.1", "localhost", "[::1]"})


def on_this_mac(request: Request) -> bool:
    """Whether ``request`` came from this Mac: with the installation's token, not a phone's key (item 678: the Host
    header alone is what a client writes, and a phone's key over the tailnet may write a loopback one), to this Mac's
    loopback address (with or without the daemon's port)."""
    if from_a_phone(request.scope):
        return False
    host: str | None = request.headers.get("host")
    if host is None:
        return False
    name: str = host.split("]", 1)[0] + "]" if host.startswith("[") else host.rsplit(":", 1)[0]
    return name.lower() in _LOOPBACK


def refuse_unless_on_this_mac(request: Request, message: str, context: Mapping[str, JsonValue] | None = None) -> None:
    """Refuse what only this Mac's own page may ask (item 3288): a phone's key gets the one Mac-only shape, 403
    with ``code`` ``mac_only``; any other caller not on this Mac keeps the sign-in refusal it had, 422."""
    if on_this_mac(request):
        return
    if from_a_phone(request.scope):
        raise PhoneRefused(message, {**mac_only_context(DOT_PAIR), **(context or {})})
    raise SignInError(message, context or {})


def accounts_router(ctx: ServerContext) -> APIRouter:
    router: APIRouter = APIRouter(prefix="/api")

    @router.get("/accounts")
    async def accounts() -> list[ProviderView]:
        return list(await ctx.runtime.accounts.providers())

    @router.post("/accounts/{provider}/start")
    async def start(provider: ProviderId, request: Request) -> SignInLink:
        """The address of the provider's page that asks for a yes, for a browser on this Mac: the provider sends it
        back to this Mac's own address, which a phone does not reach."""
        refuse_unless_on_this_mac(
            request,
            "sign in in Dot Pair on your Mac: the sign-in comes back to the Mac's own address, which a phone does not "
            "reach",
            {"provider": provider},
        )
        return SignInLink(link=await ctx.runtime.accounts.start(provider, ctx.port, time.time()))

    @router.post("/accounts/{provider}/{address}/drafts")
    async def allow_drafts(provider: ProviderId, address: str, request: Request) -> SignInLink:
        """The address of the provider's page that asks the account ``address`` to allow drafts and sending (item
        2047), for a browser on this Mac as a sign-in: the account is signed in again with them, and keeps them until
        it is signed in again without."""
        refuse_unless_on_this_mac(
            request,
            "allow drafts in Dot Pair on your Mac: the sign-in comes back to the Mac's own address, which a phone "
            "does not reach",
            {"provider": provider},
        )
        return SignInLink(link=await ctx.runtime.accounts.start_drafts(provider, address, ctx.port, time.time()))

    @router.delete("/accounts/{provider}/{address}")
    async def sign_out(provider: ProviderId, address: str) -> SignedOutView:
        """Sign the account out (item 1312). It always succeeds here; ``revoked`` says whether the provider ended the
        grant too, and ``notice`` says where the owner does it when it did not (retried by the daemon for a week)."""
        revoked: bool = await ctx.runtime.accounts.forget(provider, address)
        return SignedOutView(
            revoked=revoked,
            notice=None
            if revoked
            else f"Signed out here; {PROVIDERS[provider].name} may still list Dot: remove it at "
            f"{PROVIDERS[provider].permissions}",
            providers=list(await ctx.runtime.accounts.providers()),
        )

    return router
