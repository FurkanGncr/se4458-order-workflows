"""Errors that map to the HTTP status contract (README, HTTP status contract)."""


class AppError(Exception):
    status = 500
    code = "INTERNAL_ERROR"

    def __init__(self, message: str, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code


class ContractError(AppError):
    """The request breaks the contract: a bug, not a business rejection."""

    status = 400
    code = "INVALID_REQUEST"


class PaymentDeclinedError(AppError):
    status = 402
    code = "PAYMENT_DECLINED"


class StateConflictError(AppError):
    """The order does not exist or is not in the state this step expects."""

    status = 409
    code = "INVALID_ORDER_STATE"


class TransientError(AppError):
    """Temporary failure: safe to retry."""

    status = 503
    code = "TEMPORARILY_UNAVAILABLE"
