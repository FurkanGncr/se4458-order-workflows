"""validate-order: read the uploaded file and check it against the order rules. No database."""

import json
import os
from decimal import Decimal
from functools import lru_cache
from typing import Any

from azure.core.exceptions import (
    HttpResponseError,
    ResourceNotFoundError,
    ServiceRequestError,
    ServiceResponseError,
)
from azure.identity import DefaultAzureCredential
from azure.storage.blob import ContainerClient
from pydantic import TypeAdapter, ValidationError

from shared.errors import ContractError, TransientError
from shared.http import describe_errors
from shared.models import OrderFile, OrderId, Result, ValidateOrderRequest

CONTAINER = "orders"
FOLDER = "incoming/"
_SUBJECT_PREFIX = f"/blobServices/default/containers/{CONTAINER}/blobs/"
_ORDER_ID = TypeAdapter(OrderId)


def blob_name_from_subject(subject: str) -> str:
    """Return the blob name. Only .json files in orders/incoming/ may be read."""
    name = subject.removeprefix(_SUBJECT_PREFIX)
    allowed = (
        subject.startswith(_SUBJECT_PREFIX + FOLDER)
        and name.endswith(".json")
        and not {".", "..", ""} & set(name.split("/"))
    )
    if not allowed:
        raise ContractError(f"subject must point to a .json file in {CONTAINER}/{FOLDER}")
    return name


def _unreadable(error: str) -> dict[str, Any]:
    return {"orderIdReadable": False, "isValid": False, "errors": [error], "order": None}


def _reject_constant(name: str) -> None:
    raise ValueError(f"{name} is not valid JSON")


def validate_content(content: bytes) -> dict[str, Any]:
    """Pure validation of the file content (plan, section 8, rules 1 and 2)."""
    try:
        # Decimal keeps 2.0 distinct from 2, so it is not accepted as a quantity.
        data = json.loads(
            content.decode("utf-8-sig"), parse_float=Decimal, parse_constant=_reject_constant
        )
    except (ValueError, RecursionError):
        return _unreadable("The file is not readable JSON.")
    if not isinstance(data, dict):
        return _unreadable("The file is not a JSON object.")
    try:
        order_id = _ORDER_ID.validate_python(data.get("orderId"), strict=True)
    except ValidationError:
        return _unreadable("orderId is missing or does not match ORD-<digits>.")

    try:
        order = OrderFile.model_validate(data, by_alias=True, by_name=False)
    except ValidationError as error:
        # Keep the fields that are valid, so the rejected order is recorded as fully as possible.
        invalid = {e["loc"][0] for e in error.errors(include_input=False, include_url=False)}
        fields = ("customerId", "paymentMethod", "paymentToken", "deliveryType")
        partial = {name: None if name in invalid else data.get(name) for name in fields}
        return {
            "orderIdReadable": True,
            "isValid": False,
            "errors": describe_errors(error),
            "order": {"orderId": order_id, **partial, "items": []},
        }
    return {
        "orderIdReadable": True,
        "isValid": True,
        "errors": [],
        "order": order.model_dump(mode="json", by_alias=True),
    }


@lru_cache(maxsize=1)
def _container() -> ContainerClient:
    return ContainerClient(
        os.environ["ORDERS_STORAGE_ACCOUNT_URL"], CONTAINER, credential=DefaultAzureCredential()
    )


def _download(blob_name: str) -> bytes | None:
    try:
        return _container().download_blob(blob_name).readall()
    except ResourceNotFoundError as error:
        if error.error_code == "BlobNotFound":
            return None
        raise
    except (ServiceRequestError, ServiceResponseError) as error:
        raise TransientError("The order file is temporarily unavailable.") from error
    except HttpResponseError as error:
        if error.status_code in (408, 429, 500, 502, 503, 504):
            raise TransientError("The order file is temporarily unavailable.") from error
        raise


def handle(request: ValidateOrderRequest) -> Result:
    blob_name = blob_name_from_subject(request.subject)
    content = _download(blob_name)
    if content is None:
        body = _unreadable("The file no longer exists.")
    else:
        body = validate_content(content)
    body["sourceBlob"] = f"{CONTAINER}/{blob_name}"

    if not body["orderIdReadable"]:
        # The order is not stored, so the log is the only record of this file.
        return Result(f"ORDER_ID_UNREADABLE: {body['sourceBlob']}", body)
    return Result("VALID" if body["isValid"] else "INVALID", body, body["order"]["orderId"])
