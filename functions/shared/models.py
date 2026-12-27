"""Request models and shared field types. All models are strict: no type coercion."""

import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    field_validator,
    model_validator,
)
from pydantic.alias_generators import to_camel

_MONEY = re.compile(r"[0-9]{1,8}\.[0-9]{2}")


def _parse_money(value: Any) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, str) and _MONEY.fullmatch(value):
        return Decimal(value)
    raise ValueError("must be a string with two decimals, such as '25.00'")


def format_money(value: Decimal) -> str:
    return f"{value:.2f}"


# Money travels in JSON as a string with two decimals and is a Decimal in Python.
Money = Annotated[
    Decimal, BeforeValidator(_parse_money), PlainSerializer(format_money, return_type=str)
]
# The digit limit keeps the identifiers inside their database columns.
OrderId = Annotated[str, Field(pattern=r"^ORD-[0-9]{1,20}$")]
CustomerId = Annotated[str, Field(pattern=r"^CUST-[0-9]{1,20}$")]
# No whitespace: SQL Server ignores trailing spaces when it compares strings.
ProductId = Annotated[str, Field(pattern=r"^\S{1,50}$")]
Quantity = Annotated[int, Field(ge=1, le=100)]
PaymentMethod = Literal["CREDIT_CARD", "DEBIT_CARD"]
DeliveryType = Literal["STANDARD", "EXPRESS"]
# Simulation only (README, assumption 19).
PaymentToken = Literal["tok_success", "tok_transient_failure", "tok_declined"]
RejectReason = Literal[
    "INVALID_ORDER",
    "CUSTOMER_NOT_FOUND",
    "CUSTOMER_BLOCKED",
    "PRODUCT_NOT_FOUND",
    "INSUFFICIENT_STOCK",
    "PAYMENT_DECLINED",
    "PAYMENT_UNAVAILABLE",
    "SYSTEM_ERROR",
]
ReportPeriod = Literal["FIVE_MINUTES", "DAILY"]


@dataclass(frozen=True)
class Result:
    """A 200 response. `outcome` and `order_id` are for the log."""

    outcome: str
    body: dict[str, Any] = field(default_factory=dict)
    order_id: str | None = None


class _Model(BaseModel):
    model_config = ConfigDict(
        strict=True,
        extra="forbid",
        alias_generator=to_camel,
        validate_by_name=True,
        validate_by_alias=True,
        hide_input_in_errors=True,
    )


def _reject_repeated_products(items: list[Any]) -> list[Any]:
    ids = [item.product_id for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError("a product may appear only once")
    return items


# --- The uploaded order file -------------------------------------------------


class OrderItem(_Model):
    model_config = ConfigDict(extra="ignore")

    product_id: ProductId
    quantity: Quantity


class OrderFile(_Model):
    model_config = ConfigDict(extra="ignore")

    order_id: OrderId
    customer_id: CustomerId
    items: Annotated[list[OrderItem], Field(min_length=1, max_length=50)]
    payment_method: PaymentMethod
    payment_token: PaymentToken | None = None
    delivery_type: DeliveryType

    _no_repeats = field_validator("items")(_reject_repeated_products)


# --- Function requests -------------------------------------------------------


class RunRequest(_Model):
    workflow_run_id: Annotated[str, Field(min_length=1, max_length=100)]


class OrderRequest(RunRequest):
    order_id: OrderId


class ValidateOrderRequest(RunRequest):
    # The subject of the Event Grid event.
    subject: Annotated[str, Field(min_length=1, max_length=2048)]


class RegisterOrderRequest(OrderRequest):
    source_blob: Annotated[str, Field(min_length=1, max_length=1024)]
    # Null when the value in the file is not valid.
    customer_id: CustomerId | None
    payment_method: PaymentMethod | None
    payment_token: PaymentToken | None
    delivery_type: DeliveryType | None


class CheckCustomerRequest(OrderRequest):
    customer_id: CustomerId


class CheckProductRequest(OrderRequest):
    product_id: ProductId
    quantity: Quantity


class CalculateTotalRequest(OrderRequest):
    items: Annotated[list[OrderItem], Field(min_length=1, max_length=50)]
    delivery_type: DeliveryType

    _no_repeats = field_validator("items")(_reject_repeated_products)


class PricedItem(_Model):
    product_id: ProductId
    quantity: Quantity
    unit_price: Money
    line_total: Money


class ReserveInventoryRequest(OrderRequest):
    priced_items: Annotated[list[PricedItem], Field(min_length=1, max_length=50)]
    subtotal: Money
    discount_amount: Money
    delivery_fee: Money
    total_amount: Money

    _no_repeats = field_validator("priced_items")(_reject_repeated_products)

    @model_validator(mode="after")
    def _amounts_add_up(self) -> "ReserveInventoryRequest":
        if any(i.unit_price * i.quantity != i.line_total for i in self.priced_items):
            raise ValueError("a line total does not match its unit price and quantity")
        if sum(i.line_total for i in self.priced_items) != self.subtotal:
            raise ValueError("subtotal does not match the line totals")
        if self.subtotal - self.discount_amount + self.delivery_fee != self.total_amount:
            raise ValueError("totalAmount does not match the other amounts")
        return self


class ProcessPaymentRequest(OrderRequest):
    pass


class ReleaseInventoryRequest(OrderRequest):
    pass


class FinalizeOrderRequest(OrderRequest):
    # Required, so that a forgotten field cannot confirm an order.
    # The workflow variable starts as an empty string, which means "not rejected".
    reject_reason: RejectReason | Literal[""] | None


class SendNotificationRequest(OrderRequest):
    pass


class GenerateReportRequest(RunRequest):
    period: ReportPeriod
    # The scheduled trigger time, not the current time: a retry must report the same period.
    reference_time: AwareDatetime
