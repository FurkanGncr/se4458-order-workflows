"""Structured logs: one JSON object per line. Never log payment tokens or e-mails."""

import json
import logging

_logger = logging.getLogger("order_functions")


def log_event(
    function: str,
    outcome: str,
    *,
    order_id: str | None = None,
    workflow_run_id: str | None = None,
    level: int = logging.INFO,
    exc_info: bool = False,
    **details: str | int | None,
) -> None:
    record = {
        "function": function,
        "outcome": outcome,
        "orderId": order_id,
        "workflowRunId": workflow_run_id,
        **details,
    }
    _logger.log(level, json.dumps(record), exc_info=exc_info)
