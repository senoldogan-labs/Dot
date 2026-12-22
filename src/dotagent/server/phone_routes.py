"""Each daemon route's policy for a paired phone, by method and exact route template.

No prefix or method wildcard grants access. A conditional route's real condition stands in
:data:`PHONE_CONDITIONS`, checked against the declarations below; the handler keeps the existing decision and
response for the condition that depends on the validated request or stored data.
"""

from collections.abc import Iterator, Sequence
from enum import Enum

from fastapi.routing import RouteContext, iter_route_contexts
from starlette.routing import BaseRoute, Match, Mount, WebSocketRoute
from starlette.types import Scope


class PhoneAccess(Enum):
    PUBLIC = "public"  # Does not use the phone credential.
    PAIRED = "paired"
    MAC_AT_GUARD = "mac_at_guard"
    MAC_IN_HANDLER = "mac_in_handler"  # Keep the existing status and words after request validation.
    CONDITIONAL = "conditional"  # Its condition is in PHONE_CONDITIONS; the handler keeps its existing checks.


_DECLARATIONS: dict[PhoneAccess, str] = {
    PhoneAccess.PUBLIC: """
GET /api/health
GET /api/proof
GET /fonts/GeistMono-Variable.woff2
GET /fonts/InterVariable.woff2
GET /icons/favicon-64.png
GET /icons/plugins/{name}.svg
GET /looks/{drawing}/{name}
GET /oauth/callback
GET /pages/{page_id}
HEAD /fonts/GeistMono-Variable.woff2
HEAD /fonts/InterVariable.woff2
HEAD /icons/favicon-64.png
HEAD /icons/plugins/{name}.svg
MOUNT / ui
MOUNT /voice/static voice
POST /api/phone/pair
""",
    PhoneAccess.MAC_AT_GUARD: """
DELETE /api/phone/phones/{phone_id}
GET /api/phone/phones
POST /api/channels/imessage/code
POST /api/channels/imessage/confirm
POST /api/channels/imessage/remove
POST /api/channels/imessage/switch
POST /api/phone/pairing
""",
    PhoneAccess.MAC_IN_HANDLER: """
DELETE /api/providers/custom/{name}
GET /api/phone/pair-qr
POST /api/accounts/{provider}/start
POST /api/accounts/{provider}/{address}/drafts
POST /api/providers/custom/docs
POST /api/providers/custom/test
POST /api/rules/{rule_id}/move
POST /api/vault/connect
POST /api/vault/items/{item_id}/reveal
POST /api/vault/shown
POST /api/vault/token
POST /api/voice/allow
PUT /api/providers/custom/{name}
PUT /api/voice/talk
""",
    PhoneAccess.CONDITIONAL: """
DELETE /api/rules/{rule_id}
PATCH /api/rules/{rule_id}
POST /api/mcp/servers
POST /api/plugin-servers/{name}/approve
POST /api/rules
POST /api/skills/elsewhere/import
PUT /api/mcp/servers/{name}/read-only
PUT /api/policy/free
PUT /api/shell/sandbox
PUT /api/skills/elsewhere
""",
    PhoneAccess.PAIRED: """
DELETE /api/accounts/{provider}/{address}
DELETE /api/agents/{agent_id}
DELETE /api/browser/profiles/{name}
DELETE /api/desktop/hold/{hold_id}
DELETE /api/failsafe
DELETE /api/installed-plugins/{name}
DELETE /api/keys/{name}
DELETE /api/mcp/servers/{name}
DELETE /api/memories/trash/{memory_id}
DELETE /api/memories/{memory_id}
DELETE /api/payments/passkeys/{passkey_id}
DELETE /api/phone/apns
DELETE /api/phone/apns/activity
DELETE /api/phone/lease
DELETE /api/phone/live-start-token
DELETE /api/phone/self
DELETE /api/prompt/sections/{key}
DELETE /api/push/subscriptions
DELETE /api/queue/{message_id}
DELETE /api/runs/{run_id}/messages/{message}/reactions/{reaction}
DELETE /api/saved/{output_id}
DELETE /api/schedules/{schedule_id}
DELETE /api/skills/learned/{name}
DELETE /api/teach/{thread_id}
DELETE /api/teams/{team_id}
DELETE /api/themes/{theme_id}
DELETE /api/threads
DELETE /api/threads/{thread_id}/terminals/{session_id}
DELETE /api/vault
DELETE /api/vault/items/{item_id}
DELETE /api/voice/streams/{stream_id}
DELETE /api/watchers/{watcher_id}
DELETE /api/web/search/keys/{engine}
GET /api/access
GET /api/accounts
GET /api/activity
GET /api/activity/count
GET /api/agent-teams
GET /api/agent-templates
GET /api/agent-templates/catalogue
GET /api/agents
GET /api/agents/{agent_id}
GET /api/agents/{agent_id}/export
GET /api/approvals
GET /api/approvals/{approval_id}
GET /api/assistant
GET /api/assistant/first-steps
GET /api/attachments/{attachment_id}/download
GET /api/attachments/{attachment_id}/image
GET /api/attachments/{attachment_id}/look
GET /api/attachments/{attachment_id}/media
GET /api/attachments/{attachment_id}/preview
GET /api/away
GET /api/away/read
GET /api/brief
GET /api/browser
GET /api/browser/chrome-import
GET /api/browser/sign-in/screencast
GET /api/capabilities
GET /api/channels
GET /api/checkin
GET /api/completion
GET /api/connections
GET /api/desktop-app
GET /api/desktop/hold
GET /api/desktop/permissions
GET /api/diagnostics/daily
GET /api/diagnostics/disk
GET /api/diagnostics/health
GET /api/diagnostics/logs
GET /api/diagnostics/logs/{name}
GET /api/diagnostics/processes
GET /api/diagnostics/programs
GET /api/diagnostics/speed
GET /api/diagnostics/stalls
GET /api/doctor
GET /api/doctor/full
GET /api/drafts
GET /api/drafts/{draft_id}
GET /api/failsafe
GET /api/files/download # Download an item proven to belong to the requested chat.
GET /api/files/image # Show a file preview, or an image checked against this chat's Gallery.
GET /api/files/look
GET /api/files/media
GET /api/files/page
GET /api/files/preview
GET /api/files/thumbnail # Read the cached thumbnail of a verified Gallery item.
GET /api/files/web-page
GET /api/images/{name}
GET /api/initiative
GET /api/iphone
GET /api/judge
GET /api/keys
GET /api/licences
GET /api/mcp/left-out
GET /api/mcp/servers
GET /api/mcp/servers/{name}/offered
GET /api/memories
GET /api/memories/about-you
GET /api/memories/embeddings
GET /api/memories/owner
GET /api/memories/proposals
GET /api/memories/proposed
GET /api/memories/search
GET /api/memories/trash
GET /api/memories/waiting
GET /api/memories/{memory_id}
GET /api/models
GET /api/models/ollama/pulls
GET /api/outbox/receipt
GET /api/palette
GET /api/payments/keys
GET /api/phone
GET /api/phone/asks/next
GET /api/phone/lease
GET /api/phone/metrics
GET /api/phone/push-settings
GET /api/phone/qr/{code}
GET /api/plugin-gallery
GET /api/plugin-scout
GET /api/plugins
GET /api/policy/free
GET /api/prompt
GET /api/providers/custom
GET /api/push/key
GET /api/reactions/settings
GET /api/recon/runs-add-scopes
GET /api/repair
GET /api/rules
GET /api/rules/usage
GET /api/runs
GET /api/runs/{run_id}
GET /api/runs/{run_id}/actions
GET /api/runs/{run_id}/changes
GET /api/runs/{run_id}/chat-context
GET /api/runs/{run_id}/coding-work
GET /api/runs/{run_id}/events
GET /api/runs/{run_id}/messages/{message}/reactions
GET /api/runs/{run_id}/recap
GET /api/runs/{run_id}/rewind
GET /api/runs/{run_id}/screencast
GET /api/runs/{run_id}/stats
GET /api/runs/{run_id}/stream
GET /api/saved
GET /api/saved/{output_id}
GET /api/saved/{output_id}/file # Copy a file the owner kept in Saved.
GET /api/saved/{output_id}/image # Preview a photo the owner kept in Saved.
GET /api/saved/{output_id}/thumbnail # Draw a thumbnail for a photo in Saved.
GET /api/schedule-offers
GET /api/schedules
GET /api/schedules/results
GET /api/schedules/{schedule_id}
GET /api/schedules/{schedule_id}/firings
GET /api/screen/live
GET /api/shell/sandbox
GET /api/skills/elsewhere
GET /api/skills/learned
GET /api/skills/learned/{name}/versions
GET /api/skills/left-out
GET /api/snapshots
GET /api/standing-orders
GET /api/standing-orders/agenda
GET /api/standing-orders/unscheduled
GET /api/status
GET /api/stream
GET /api/system/backups
GET /api/system/restart/when-idle
GET /api/system/service
GET /api/system/stats
GET /api/teach/{thread_id}
GET /api/teach/{thread_id}/screencast
GET /api/team
GET /api/team-review
GET /api/teams
GET /api/teams/{team_id}
GET /api/tells
GET /api/themes
GET /api/threads
GET /api/threads/mentions
GET /api/threads/search
GET /api/threads/search/files
GET /api/threads/stream
GET /api/threads/view
GET /api/threads/{thread_id}/automations
GET /api/threads/{thread_id}/branched-from
GET /api/threads/{thread_id}/gallery # List this chat's attachments and tool-produced files.
GET /api/threads/{thread_id}/helpers
GET /api/threads/{thread_id}/queue
GET /api/threads/{thread_id}/reactions
GET /api/threads/{thread_id}/stream
GET /api/threads/{thread_id}/tasks
GET /api/threads/{thread_id}/terminals
GET /api/threads/{thread_id}/view
GET /api/tools
GET /api/updates
GET /api/usage
GET /api/vault
GET /api/vault/items
GET /api/vault/items/{item_id}
GET /api/voice
GET /api/voice/talk
GET /api/watchers
GET /api/watchers/options
GET /api/web/search
GET /api/work-orders
PATCH /api/memories/{memory_id}
PATCH /api/queue/{message_id}
PATCH /api/saved/{output_id}
PATCH /api/schedules/{schedule_id}
PATCH /api/threads/{thread_id}
PATCH /api/watchers/{watcher_id}
POST /api/agent-teams/{team_id}/use
POST /api/agent-templates/import
POST /api/agent-templates/match
POST /api/agent-templates/{template_id}/use
POST /api/agents
POST /api/agents/import
POST /api/agents/instructions
POST /api/agents/{agent_id}/fresh
POST /api/agents/{agent_id}/hide
POST /api/agents/{agent_id}/pause
POST /api/agents/{agent_id}/resume
POST /api/agents/{agent_id}/unhide
POST /api/agents/{agent_id}/welcome
POST /api/approvals/{approval_id}/decision
POST /api/approvals/{approval_id}/secret
POST /api/attachments
POST /api/away/read
POST /api/browser/chrome-import
POST /api/browser/debug-port
POST /api/browser/enabled
POST /api/browser/look
POST /api/browser/mode
POST /api/browser/profile
POST /api/browser/profiles
POST /api/browser/profiles/{name}/check
POST /api/browser/profiles/{name}/clear
POST /api/browser/raise
POST /api/browser/remote-input
POST /api/browser/sign-in
POST /api/browser/sign-in/done
POST /api/browser/sign-in/input
POST /api/channels/imessage/check
POST /api/channels/imessage/poll
POST /api/channels/progress
POST /api/connections/{app_id}
POST /api/desktop/hold
POST /api/desktop/hold/challenge
POST /api/desktop/hold/{hold_id}/input
POST /api/desktop/permissions
POST /api/desktop/permissions/open
POST /api/desktop/remote-input
POST /api/doctor/full
POST /api/drafts/{draft_id}/discard
POST /api/drafts/{draft_id}/send
POST /api/failsafe
POST /api/files/open
POST /api/files/reveal
POST /api/initiative/todos
POST /api/initiative/todos/{todo_id}/again
POST /api/initiative/todos/{todo_id}/drop
POST /api/keys/{name}
POST /api/keys/{name}/check
POST /api/mcp/prompts/expand
POST /api/mcp/servers/challenge
POST /api/mcp/servers/{name}/connect
POST /api/memories
POST /api/memories/proposals/forget
POST /api/memories/proposals/keep
POST /api/memories/trash/{memory_id}/restore
POST /api/memories/waiting/{run_id}/{index}/dismiss
POST /api/memories/waiting/{run_id}/{index}/save
POST /api/memories/{memory_id}/proposal/drop
POST /api/memories/{memory_id}/proposal/take
POST /api/memories/{memory_id}/unmerge
POST /api/memories/{memory_id}/vouch
POST /api/models/main
POST /api/models/ollama/pull
POST /api/payments/passkeys
POST /api/payments/passkeys/{passkey_id}/confirm
POST /api/payments/phone-keys/{phone_id}/approve
POST /api/phone/apns
POST /api/phone/apns/activity
POST /api/phone/asks/{ask_id}
POST /api/phone/awake
POST /api/phone/lease/{ask_id}
POST /api/phone/live-start-token
POST /api/phone/metrics
POST /api/phone/payment-key
POST /api/phone/tailnet
POST /api/phone/tailscale
POST /api/plugin-gallery/{plugin_id}
POST /api/plugin-gallery/{plugin_id}/revert
POST /api/plugin-scout/look
POST /api/plugin-scout/{plugin_id}/install
POST /api/plugin-scout/{plugin_id}/skip
POST /api/push/subscriptions
POST /api/queue/{message_id}/move
POST /api/queue/{message_id}/now
POST /api/queue/{message_id}/steer
POST /api/reactions/settings
POST /api/recon/scopes/remove-hosts
POST /api/repair/look
POST /api/reports
POST /api/rules/draft
POST /api/rules/preview
POST /api/runs
POST /api/runs/{run_id}/btw
POST /api/runs/{run_id}/cancel
POST /api/runs/{run_id}/handback
POST /api/runs/{run_id}/input
POST /api/runs/{run_id}/loop
POST /api/runs/{run_id}/messages/{message}/reactions
POST /api/runs/{run_id}/move
POST /api/runs/{run_id}/recap
POST /api/runs/{run_id}/restart
POST /api/runs/{run_id}/resume
POST /api/runs/{run_id}/rewind
POST /api/runs/{run_id}/skill
POST /api/runs/{run_id}/steer
POST /api/runs/{run_id}/stuck
POST /api/runs/{run_id}/takeover
POST /api/runs/{run_id}/takeover/screen
POST /api/runs/{run_id}/undo
POST /api/runs/{run_id}/wait/end
POST /api/saved
POST /api/saved/{output_id}/restore
POST /api/schedule-offers/{schedule_id}/dismiss
POST /api/schedule-offers/{schedule_id}/watch
POST /api/schedules
POST /api/schedules/{schedule_id}/disable
POST /api/schedules/{schedule_id}/enable
POST /api/schedules/{schedule_id}/run
POST /api/skills/learned/{name}/rest
POST /api/skills/learned/{name}/restore
POST /api/skills/learned/{name}/wake
POST /api/snapshots/claim
POST /api/snapshots/settings
POST /api/system/restart
POST /api/system/restart/when-idle
POST /api/teach
POST /api/teach/{thread_id}/draft
POST /api/teach/{thread_id}/repeat
POST /api/teach/{thread_id}/save
POST /api/teach/{thread_id}/stop
POST /api/team-review/proposals/{proposal_id}/accept
POST /api/team-review/proposals/{proposal_id}/skip
POST /api/team-review/run
POST /api/teams
POST /api/teams/{team_id}/fresh
POST /api/teams/{team_id}/hide
POST /api/teams/{team_id}/unhide
POST /api/tells/dismissed
POST /api/threads/{thread_id}/branch
POST /api/threads/{thread_id}/gallery/save # Save a verified item from an open chat message.
POST /api/threads/{thread_id}/gallery/{item_id}/save # Keep a verified Gallery item in Saved.
POST /api/threads/{thread_id}/queue
POST /api/threads/{thread_id}/queue/resume
POST /api/threads/{thread_id}/send-result
POST /api/threads/{thread_id}/stop
POST /api/updates/check
POST /api/vault/card-photo
POST /api/vault/items
POST /api/vault/items/import
POST /api/vault/items/remove
POST /api/voice/report
POST /api/voice/sessions
POST /api/voice/streams
POST /api/voice/streams/{stream_id}/audio
POST /api/voice/streams/{stream_id}/end
POST /api/watchers
POST /api/watchers/{watcher_id}/try
POST /api/web/search/keys/{engine}
POST /api/web/search/try/{engine}
POST /api/work-orders/{order_id}/answer
PUT /api/agent/resume
PUT /api/agents/{agent_id}
PUT /api/agents/{agent_id}/look
PUT /api/assistant
PUT /api/attachments/stream
PUT /api/brief
PUT /api/checkin
PUT /api/desktop-app
PUT /api/initiative
PUT /api/judge # The owner may switch the extra checker on or off from the phone (item 3191).
PUT /api/mcp/servers/{name}/allow
PUT /api/mcp/servers/{name}/switch
PUT /api/memories/embeddings
PUT /api/memories/owner
PUT /api/memories/{memory_id}/pin
PUT /api/phone/access
PUT /api/phone/push-settings
PUT /api/phone/take
PUT /api/prompt/sections/{key}
PUT /api/recon/runs-add-scopes
PUT /api/skills/learned/{name}
PUT /api/skills/learned/{name}/pin
PUT /api/team-review
PUT /api/teams/{team_id}
PUT /api/themes/{theme_id}
PUT /api/threads/{thread_id}/queue
PUT /api/vault/items/{item_id}
PUT /api/web/search/order
WS /api/voice/live
""",
}


def _phone_routes() -> dict[str, PhoneAccess]:
    routes: dict[str, PhoneAccess] = {}
    for access, declarations in _DECLARATIONS.items():
        for line in declarations.strip().splitlines():
            key = line.partition(" # ")[0]
            if key in routes:
                raise RuntimeError(f"duplicate phone access declaration: {key}")
            routes[key] = access
    return routes


PHONE_ROUTES: dict[str, PhoneAccess] = _phone_routes()

# What a paired phone may do on each conditional route, as its handler enforces it (item 3467): the narrowing
# half of a switch, a rule that asks, a skill rather than a connected app. The words grant nothing by
# themselves; they keep the declaration from claiming a condition nobody wrote down.
_CONDITIONS: dict[str, str] = {
    "DELETE /api/rules/{rule_id}": (
        "a phone may delete only an allow or pre-approved rule, and not an allow rule that an enabled "
        "pre-approved rule after it would stand in for"
    ),
    "PATCH /api/rules/{rule_id}": (
        "a phone may switch on only a rule that asks or hands the step to you, and switch off only an allow or "
        "pre-approved rule that no enabled pre-approved rule after it would stand in for"
    ),
    "POST /api/mcp/servers": (
        "a phone may add only a catalogue service that signs in with Dot's own client at its address, takes "
        "no key, does not move money and does not come back to this Mac alone, named alone with no key, "
        "client, name or address of its own, or a remote https server it signed for with Face ID over a "
        "one-use challenge for that name and address, with no key or client typed in, and not in place of "
        "a different server of that name"
    ),
    "POST /api/plugin-servers/{name}/approve": (
        "a phone may approve a plugin's server only with its own Face ID yes over what it was shown"
    ),
    "POST /api/rules": (
        "a phone may add only a rule that asks or hands the step to you, not one that lets steps through unasked"
    ),
    "POST /api/skills/elsewhere/import": "a phone may import only skills found elsewhere, never a connected app",
    "PUT /api/mcp/servers/{name}/read-only": "a phone may make the connected app read only, not let it write again",
    "PUT /api/policy/free": "a phone may switch free mode off, and on only with confirmed",
    "PUT /api/shell/sandbox": "a phone may switch the safe box of Dot's commands on, not off",
    "PUT /api/skills/elsewhere": (
        "a phone may add or take back a skill found elsewhere and take back a connected app, "
        "but not add a connected app"
    ),
}


def _phone_conditions() -> dict[str, str]:
    conditional: set[str] = {key for key, access in PHONE_ROUTES.items() if access is PhoneAccess.CONDITIONAL}
    if set(_CONDITIONS) != conditional or not all(condition.strip() for condition in _CONDITIONS.values()):
        raise RuntimeError("every conditional phone route carries its condition, and no other route does")
    return dict(_CONDITIONS)


PHONE_CONDITIONS: dict[str, str] = _phone_conditions()

# This old ingress family also refused unsupported methods and unregistered paths under it. Preserve those
# responses without giving that path-only rule any power to allow a newly registered route.
_MAIN_PREFIXES: tuple[str, ...] = ("/api/phone/phones/",)
_MAIN_PATHS: frozenset[str] = frozenset(
    key.partition(" ")[2]
    for key, access in PHONE_ROUTES.items()
    if access is PhoneAccess.MAC_AT_GUARD and "{" not in key
)


def main_token_path(path: str) -> bool:
    return path in _MAIN_PATHS or path.startswith(_MAIN_PREFIXES)


def route_keys(route: RouteContext) -> Iterator[str]:
    path: str = route.path or "/"
    if isinstance(route.original_route, Mount):
        yield f"MOUNT {path} {route.name}"
    elif isinstance(route.original_route, WebSocketRoute):
        yield f"WS {path}"
    else:
        for method in sorted(route.methods or ("ROUTE",)):
            yield f"{method} {path}"


def matched_phone_access(routes: Sequence[BaseRoute], scope: Scope) -> PhoneAccess | None:
    method: str = "WS" if scope["type"] == "websocket" else scope["method"]
    for route in iter_route_contexts(routes):
        match, _ = route.matches(scope)
        if match is Match.FULL:
            key: str = next(route_keys(route)) if isinstance(route.original_route, Mount) else f"{method} {route.path}"
            return PHONE_ROUTES.get(key)
    return None
