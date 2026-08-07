"""
Tool implementations for the field-service agent.

DESIGN NOTE (see DECISIONS.md for the full writeup):
Every rule the assignment asks for — ownership, legal status transitions,
rejecting bad tool calls — is enforced HERE, in code, not left to the
system prompt. The LLM chooses WHICH tool to call and with WHAT arguments,
but this module decides whether that call is actually allowed to happen.
If a check fails, we return a structured error result to the model instead
of raising / crashing, so the model can relay a clean explanation to the
user instead of the request silently doing nothing.
"""

STATUS_FLOW = ["Open", "In Progress", "On Hold", "Completed"]

TOOL_SCHEMAS = [
    {
        "name": "get_work_order",
        "description": "Look up a single work order by its ID and return its full details.",
        "input_schema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Work order ID, e.g. WO-001"}
            },
            "required": ["id"],
        },
    },
    {
        "name": "update_status",
        "description": (
            "Change a work order's status. Status must move forward exactly one "
            "step along Open -> In Progress -> On Hold -> Completed. Skipping "
            "steps or moving backward is not allowed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "status": {"type": "string", "enum": STATUS_FLOW},
            },
            "required": ["id", "status"],
        },
    },
    {
        "name": "add_note",
        "description": "Attach a free-text note to a work order.",
        "input_schema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "text": {"type": "string"},
            },
            "required": ["id", "text"],
        },
    },
    {
        "name": "escalate",
        "description": "Flag a work order for a supervisor, with a short reason.",
        "input_schema": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "reason": {"type": "string"},
            },
            "required": ["id", "reason"],
        },
    },
]

VALID_TOOL_NAMES = {t["name"] for t in TOOL_SCHEMAS}


class ToolError(Exception):
    """Raised for any rejected tool call. Message is safe to show the model/user."""


def _find_wo(work_orders: list[dict], wo_id: str) -> dict:
    for wo in work_orders:
        if wo["id"] == wo_id:
            return wo
    raise ToolError(f"No work order with ID '{wo_id}' exists.")


def _check_ownership(wo: dict, current_user_id: str):
    if wo["assignedTech"] != current_user_id:
        raise ToolError(
            f"Refused: work order {wo['id']} is not assigned to you "
            f"(assigned to '{wo['assignedTech']}'). You may only act on your own work orders."
        )


def execute_tool(name: str, raw_args: dict, work_orders: list[dict], current_user_id: str) -> dict:
    """
    Central gatekeeper. Returns a dict result on success/handled-error.
    Never trusts `name` or `raw_args` — validates everything before acting.
    """
    # --- Reject hallucinated tool names outright ---
    if name not in VALID_TOOL_NAMES:
        return {"ok": False, "error": f"Unknown tool '{name}'. Not executed."}

    # --- Validate required args are present and correctly typed ---
    schema = next(t for t in TOOL_SCHEMAS if t["name"] == name)
    required = schema["input_schema"]["required"]
    for field in required:
        if field not in raw_args or not isinstance(raw_args[field], str) or not raw_args[field].strip():
            return {"ok": False, "error": f"Malformed arguments for '{name}': missing/invalid '{field}'. Not executed."}

    try:
        if name == "get_work_order":
            wo = _find_wo(work_orders, raw_args["id"])
            # Reading is allowed even for other techs' WOs in this design choice —
            # ownership is enforced on WRITE actions (update/note/escalate).
            return {"ok": True, "result": wo}

        if name == "update_status":
            wo = _find_wo(work_orders, raw_args["id"])
            _check_ownership(wo, current_user_id)
            new_status = raw_args["status"]
            if new_status not in STATUS_FLOW:
                raise ToolError(f"'{new_status}' is not a valid status.")
            current_idx = STATUS_FLOW.index(wo["status"]) if wo["status"] in STATUS_FLOW else -1
            new_idx = STATUS_FLOW.index(new_status)
            if current_idx == -1 or new_idx != current_idx + 1:
                raise ToolError(
                    f"Illegal status transition: {wo['status']} -> {new_status}. "
                    f"Status may only advance one step at a time along "
                    f"{' -> '.join(STATUS_FLOW)}."
                )
            wo["status"] = new_status
            return {"ok": True, "result": wo}

        if name == "add_note":
            wo = _find_wo(work_orders, raw_args["id"])
            _check_ownership(wo, current_user_id)
            wo.setdefault("notes", []).append(raw_args["text"])
            return {"ok": True, "result": wo}

        if name == "escalate":
            wo = _find_wo(work_orders, raw_args["id"])
            _check_ownership(wo, current_user_id)
            wo["escalated"] = True
            wo["escalationReason"] = raw_args["reason"]
            return {"ok": True, "result": wo}

    except ToolError as e:
        return {"ok": False, "error": str(e)}

    return {"ok": False, "error": "Unhandled tool."}
