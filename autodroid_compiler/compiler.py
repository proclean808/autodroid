from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from .canonical import sha256_json

SCHEMA = "logic-lattice.action-manifest.v1"
SUPPORTED_ACTIONS = {"tap", "input_text", "swipe", "wait", "assert_text"}
SIDE_EFFECT_ACTIONS = {"tap", "input_text", "swipe"}
SENSITIVE_TOKENS = {
    "bank", "banking", "authenticator", "wallet", "crypto", "purchase", "payment"
}


class CompileError(ValueError):
    """A proposed script cannot be safely compiled."""


def _require_dict(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CompileError(f"{name} must be an object")
    return value


def _require_string(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CompileError(f"{name} must be a non-empty string")
    return value.strip()


def _selector_queue(element: dict[str, Any]) -> list[dict[str, str]]:
    selectors = element.get("selectors")
    if not isinstance(selectors, list) or not selectors:
        raise CompileError("element must contain at least one selector")
    result: list[dict[str, str]] = []
    for selector in selectors:
        selector = _require_dict(selector, "selector")
        kind = _require_string(selector.get("kind"), "selector.kind")
        value = _require_string(selector.get("value"), "selector.value")
        if kind not in {"resource_id", "content_description", "text", "xpath"}:
            raise CompileError(f"unsupported selector kind: {kind}")
        result.append({"kind": kind, "value": value})
    return result


def _element_index(app_doc: dict[str, Any]) -> dict[str, dict[str, Any]]:
    elements = app_doc.get("elements")
    if not isinstance(elements, list) or not elements:
        raise CompileError("app document must contain elements")
    index: dict[str, dict[str, Any]] = {}
    for item in elements:
        item = _require_dict(item, "element")
        element_id = _require_string(item.get("id"), "element.id")
        if element_id in index:
            raise CompileError(f"duplicate element id: {element_id}")
        index[element_id] = item
    return index


def _is_blocked(app_id: str, policy: dict[str, Any]) -> bool:
    terms = {str(v).lower() for v in policy.get("blocked_apps", [])}
    app_parts = set(app_id.lower().replace("-", ".").replace("_", ".").split("."))
    return bool(terms & app_parts) or bool(SENSITIVE_TOKENS & app_parts)


def compile_manifest(
    app_doc: dict[str, Any],
    script: dict[str, Any],
    policy: dict[str, Any],
    *,
    created_at: str | None = None,
) -> dict[str, Any]:
    app_doc = deepcopy(_require_dict(app_doc, "app_doc"))
    script = deepcopy(_require_dict(script, "script"))
    policy = deepcopy(_require_dict(policy, "policy"))

    app_id = _require_string(app_doc.get("app_id"), "app_doc.app_id")
    if _require_string(script.get("app_id"), "script.app_id") != app_id:
        raise CompileError("script app_id does not match app document")
    if _is_blocked(app_id, policy):
        raise CompileError(f"blocked application: {app_id}")

    goal_id = _require_string(script.get("goal_id"), "script.goal_id")
    goal = _require_string(script.get("goal"), "script.goal")
    steps = script.get("steps")
    if not isinstance(steps, list) or not steps:
        raise CompileError("script.steps must be a non-empty array")

    max_steps = int(policy.get("max_steps", 20))
    if len(steps) > max_steps:
        raise CompileError(f"script exceeds max_steps={max_steps}")

    elements = _element_index(app_doc)
    compiled_steps: list[dict[str, Any]] = []
    approval_actions = {str(v) for v in policy.get("require_confirm", [])}

    for position, raw_step in enumerate(steps, start=1):
        step = _require_dict(raw_step, f"steps[{position - 1}]")
        action = _require_string(step.get("action"), "step.action")
        if action not in SUPPORTED_ACTIONS:
            raise CompileError(f"unsupported action: {action}")

        target_id = step.get("target")
        selectors: list[dict[str, str]] = []
        target: dict[str, Any] | None = None
        if action not in {"wait"}:
            target_id = _require_string(target_id, "step.target")
            if target_id not in elements:
                raise CompileError(f"unknown target: {target_id}")
            target = elements[target_id]
            allowed = {str(v) for v in target.get("actions", [])}
            if action not in allowed:
                raise CompileError(f"action {action} is not allowed for {target_id}")
            selectors = _selector_queue(target)

        args = step.get("args", {})
        args = _require_dict(args, "step.args")
        if action == "input_text":
            _require_string(args.get("text"), "step.args.text")
        if action == "wait":
            milliseconds = args.get("milliseconds")
            if not isinstance(milliseconds, int) or not 0 <= milliseconds <= 10_000:
                raise CompileError("wait milliseconds must be an integer from 0 to 10000")

        impact = str((target or {}).get("impact", "none"))
        requires_approval = (
            action in approval_actions
            or impact in {"external_write", "communication", "financial", "destructive"}
        )
        compiled_steps.append({
            "step_id": f"{goal_id}:{position}",
            "position": position,
            "action": action,
            "target": target_id,
            "selectors": selectors,
            "args": args,
            "impact": impact,
            "requires_approval": requires_approval,
            "executor": "closepaw.native.v1" if action in SIDE_EFFECT_ACTIONS else "lattice.local.v1",
            "preconditions": list(step.get("preconditions", [])),
            "postconditions": list(step.get("postconditions", [])),
        })

    unsigned = {
        "schema": SCHEMA,
        "manifest_id": goal_id,
        "created_at": created_at or datetime.now(timezone.utc).isoformat(),
        "state": "proposed",
        "app": {"id": app_id, "version": app_doc.get("version")},
        "goal": goal,
        "policy": {
            "mode": "fail_closed",
            "max_steps": max_steps,
            "direct_model_execution": False,
        },
        "bindings": {
            "app_document_sha256": sha256_json(app_doc),
            "proposed_script_sha256": sha256_json(script),
            "policy_sha256": sha256_json(policy),
        },
        "steps": compiled_steps,
        "evidence_requirements": [
            "POLICY_DECISION", "APPROVAL", "EXECUTION_RESULT", "DEVICE_STATE", "RECEIPT"
        ],
    }
    manifest = deepcopy(unsigned)
    manifest["manifest_sha256"] = sha256_json(unsigned)
    return manifest


def verify_manifest(manifest: dict[str, Any]) -> bool:
    manifest = deepcopy(_require_dict(manifest, "manifest"))
    claimed = manifest.pop("manifest_sha256", None)
    return isinstance(claimed, str) and claimed == sha256_json(manifest)

