"""Pure helpers extracted from ``dotagent.agent.executor._run_checked`` (item 3283)."""

from dotagent.agent.executor import _decorate_result, _failure_result, _retry_error_text, _taints_on_error
from dotagent.agent.gate import hold_note
from dotagent.core import errors
from dotagent.policy.types import ActionInfo
from dotagent.tools.base import RegisteredTool, ToolResult, ok
from dotagent.tools.meta import build_meta_tools


def test_decorate_result_and_taints_on_error() -> None:
    base: ToolResult = ok("Snapshot body")
    assert _decorate_result(base, "", "", 0.0) == base
    decorated: ToolResult = _decorate_result(base, "[fallback] act failed", "only inspect", 2.4)
    assert decorated.text.startswith("[fallback] act failed\n\nSnapshot body\n\n")
    assert decorated.text.index("only inspect") < decorated.text.index(hold_note(2.4))
    network = ActionInfo(tool="web_fetch", kind="network", risk="safe", summary="", target="", flags=())
    local = ActionInfo(tool="read_file", kind="read", risk="safe", summary="", target="", flags=())
    assert _taints_on_error(network, errors.WebError("search snippet", {}))
    assert _taints_on_error(network, errors.McpError("remote message", {}))
    assert not _taints_on_error(network, errors.WebTransportError("reset", {}))
    assert not _taints_on_error(local, errors.WebError("search snippet", {}))
    assert not _taints_on_error(None, errors.McpError("remote message", {}))


def test_failure_result_and_retry_error_text() -> None:
    tool: RegisteredTool = build_meta_tools()[0]
    handed: ToolResult = _failure_result(errors.HandedOff("done manually", {}), tool, 5.0, "keep going")
    assert not handed.is_error and not handed.refused and "keep going" in handed.text
    denied: ToolResult = _failure_result(errors.PolicyDenied("blocked host", {}), tool, 5.0, "")
    assert denied.is_error and denied.refused
    rejected: ToolResult = _failure_result(errors.ApprovalRejected("denied", {}), tool, 5.0, "")
    assert rejected.is_error and not rejected.refused
    steered: ToolResult = _failure_result(errors.ToolSteer("pick another tool", {}), tool, 5.0, "")
    assert steered.is_error and steered.steered
    secret = "ghp_1234567890abcdefghijklmnopqrstuvwxyzABCD"
    assert secret not in _retry_error_text(errors.McpError(f"bad token {secret}", {}), tool, 5.0)
