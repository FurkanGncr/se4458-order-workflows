"""Turns a request into a function call and the result into the HTTP status contract."""

import json
import logging
from collections.abc import Callable
from typing import Any

import azure.functions as func
from pydantic import ValidationError

from shared.errors import AppError, ContractError
from shared.log import log_event
from shared.models import Result, RunRequest


def _response(status: int, body: dict[str, Any]) -> func.HttpResponse:
    return func.HttpResponse(json.dumps(body), status_code=status, mimetype="application/json")


def _error(status: int, code: str, message: str) -> func.HttpResponse:
    return _response(status, {"error": {"code": code, "message": message}})


def describe_errors(error: ValidationError) -> list[str]:
    """Field and reason only. The rejected value is left out because it may be sensitive."""
    details = error.errors(include_url=False, include_context=False, include_input=False)
    return [f"{'.'.join(str(p) for p in d['loc']) or 'request'}: {d['msg']}" for d in details]


def run[T: RunRequest](
    function: str,
    model: type[T],
    handle: Callable[[T], Result],
    req: func.HttpRequest,
) -> func.HttpResponse:
    order_id = run_id = None
    try:
        try:
            request = model.model_validate_json(req.get_body())
        except ValidationError as error:
            raise ContractError("; ".join(describe_errors(error))) from None
        order_id = getattr(request, "order_id", None)
        run_id = request.workflow_run_id
        result = handle(request)
        log_event(
            function,
            result.outcome,
            order_id=result.order_id or order_id,
            workflow_run_id=run_id,
            status=200,
        )
        return _response(200, result.body)
    except AppError as error:
        # The cause of a transient error is logged; the caller gets the general message only.
        log_event(
            function,
            error.code,
            order_id=order_id,
            workflow_run_id=run_id,
            level=logging.WARNING,
            exc_info=error.__cause__ is not None,
            status=error.status,
            message=error.message,
        )
        return _error(error.status, error.code, error.message)
    except Exception:
        log_event(
            function,
            "INTERNAL_ERROR",
            order_id=order_id,
            workflow_run_id=run_id,
            level=logging.ERROR,
            exc_info=True,
            status=500,
        )
        return _error(500, "INTERNAL_ERROR", "An unexpected error occurred.")
