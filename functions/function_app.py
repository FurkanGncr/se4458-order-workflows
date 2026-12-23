"""HTTP routes only. The logic of each function is in order_functions/."""

import azure.functions as func

from order_functions import (
    calculate_total,
    check_customer,
    check_product,
    finalize_order,
    generate_report,
    process_payment,
    register_order,
    release_inventory,
    reserve_inventory,
    send_notification,
    validate_order,
)
from shared import models
from shared.http import run

app = func.FunctionApp(http_auth_level=func.AuthLevel.FUNCTION)


@app.function_name("validate-order")
@app.route("validate-order", methods=["POST"])
def validate_order_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("validate-order", models.ValidateOrderRequest, validate_order.handle, req)


@app.function_name("register-order")
@app.route("register-order", methods=["POST"])
def register_order_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("register-order", models.RegisterOrderRequest, register_order.handle, req)


@app.function_name("check-customer")
@app.route("check-customer", methods=["POST"])
def check_customer_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("check-customer", models.CheckCustomerRequest, check_customer.handle, req)


@app.function_name("check-product")
@app.route("check-product", methods=["POST"])
def check_product_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("check-product", models.CheckProductRequest, check_product.handle, req)


@app.function_name("calculate-total")
@app.route("calculate-total", methods=["POST"])
def calculate_total_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("calculate-total", models.CalculateTotalRequest, calculate_total.handle, req)


@app.function_name("reserve-inventory")
@app.route("reserve-inventory", methods=["POST"])
def reserve_inventory_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("reserve-inventory", models.ReserveInventoryRequest, reserve_inventory.handle, req)


@app.function_name("process-payment")
@app.route("process-payment", methods=["POST"])
def process_payment_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("process-payment", models.ProcessPaymentRequest, process_payment.handle, req)


@app.function_name("release-inventory")
@app.route("release-inventory", methods=["POST"])
def release_inventory_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("release-inventory", models.ReleaseInventoryRequest, release_inventory.handle, req)


@app.function_name("finalize-order")
@app.route("finalize-order", methods=["POST"])
def finalize_order_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("finalize-order", models.FinalizeOrderRequest, finalize_order.handle, req)


@app.function_name("send-notification")
@app.route("send-notification", methods=["POST"])
def send_notification_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("send-notification", models.SendNotificationRequest, send_notification.handle, req)


@app.function_name("generate-report")
@app.route("generate-report", methods=["POST"])
def generate_report_route(req: func.HttpRequest) -> func.HttpResponse:
    return run("generate-report", models.GenerateReportRequest, generate_report.handle, req)
