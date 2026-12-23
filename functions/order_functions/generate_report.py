"""generate-report: totals for one period, based on processed_at."""

from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from shared import db
from shared.models import GenerateReportRequest, ReportPeriod, Result, format_money

ISTANBUL = ZoneInfo("Europe/Istanbul")


def report_window(period: ReportPeriod, reference: datetime) -> tuple[datetime, datetime]:
    """Return the last full period before `reference` as a half-open UTC window [start, end)."""
    if period == "FIVE_MINUTES":
        utc = reference.astimezone(UTC)
        end = utc.replace(minute=utc.minute - utc.minute % 5, second=0, microsecond=0)
        return end - timedelta(minutes=5), end

    today = reference.astimezone(ISTANBUL).date()
    midnights = (
        datetime.combine(day, time.min, tzinfo=ISTANBUL)
        for day in (today - timedelta(days=1), today)
    )
    start, end = (midnight.astimezone(UTC) for midnight in midnights)
    return start, end


def _iso(value: datetime) -> str:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def handle(request: GenerateReportRequest) -> Result:
    start, end = report_window(request.period, request.reference_time)
    with db.transaction() as cursor:
        # COALESCE: an empty period still produces a report, with zeros.
        row = cursor.execute(
            """
            SELECT COUNT(*),
                COALESCE(SUM(CASE WHEN status = N'CONFIRMED' THEN 1 ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN status = N'REJECTED' THEN 1 ELSE 0 END), 0),
                COALESCE(SUM(CASE WHEN status = N'CONFIRMED' THEN total_amount ELSE 0 END), 0)
            FROM dbo.orders
            WHERE processed_at >= ? AND processed_at < ?
                AND status IN (N'CONFIRMED', N'REJECTED')
            """,
            (start.replace(tzinfo=None), end.replace(tzinfo=None)),
        ).fetchone()
    total, confirmed, rejected, revenue = row
    return Result(
        "GENERATED",
        {
            "periodStart": _iso(start),
            "periodEnd": _iso(end),
            "totalProcessedOrders": total,
            "successfulOrders": confirmed,
            "rejectedOrders": rejected,
            "totalRevenue": format_money(revenue),
            "generatedAt": _iso(datetime.now(UTC)),
        },
    )
