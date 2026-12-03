"""Carry a cash-flow research question from an interim filing to a Q3 review."""
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from decimal import Decimal
import json
import sqlite3
from uuid import uuid4

from src import interim_reports
from src.config import PROJECT


DB_PATH = PROJECT / "data" / "db" / "cash_flow_followups.sqlite3"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS followups (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    company_code TEXT NOT NULL,
    company_name TEXT NOT NULL,
    year INTEGER NOT NULL,
    report_id TEXT NOT NULL,
    metric TEXT NOT NULL,
    question TEXT NOT NULL,
    baseline TEXT NOT NULL,
    UNIQUE(session_id, report_id, metric, question)
);
CREATE TABLE IF NOT EXISTS followup_decisions (
    followup_id TEXT NOT NULL REFERENCES followups(id),
    report_id TEXT NOT NULL,
    action TEXT NOT NULL,
    reason TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    evidence_url TEXT NOT NULL,
    PRIMARY KEY(followup_id, report_id)
);
"""


class NotFound(ValueError):
    pass


class EvidenceChanged(ValueError):
    pass


@contextmanager
def _database():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB_PATH)) as connection, connection:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(_SCHEMA)
        yield connection


def _evidence_link(report, page: int, *, quarterly: bool) -> dict:
    root = "/reports/followups/quarterly" if quarterly else "/reports/interim"
    return {
        "page": page,
        "report_url": f"{root}/{report.id}/pdf#page={page}",
        "public_source_url": f"{report.source_url}#page={page}",
    }


def _metric_evidence(report, metric: str, *, quarterly: bool) -> dict | None:
    line = (interim_reports.sales_cash(report) if metric == "sales_cash"
            else interim_reports.CashLine(report.page, report.current_yuan, report.previous_yuan))
    if line is None:
        return None
    current, previous = Decimal(line.current_yuan), Decimal(line.previous_yuan)
    rate = (current - previous) * 100 / abs(previous) if previous else None
    return {
        "report_id": report.id,
        "current_yuan": line.current_yuan,
        "previous_yuan": line.previous_yuan,
        "yoy_pct": f"{rate:.2f}" if rate is not None else None,
        **_evidence_link(report, line.page, quarterly=quarterly),
    }


def _latest_reports() -> dict:
    reports = interim_reports.list_reports(quarterly=True)
    return {(report.company_code, report.year): report for report in reversed(reports)}


def _result(connection, row, reports) -> dict:
    report = reports.get((row["company_code"], row["year"]))
    latest = _metric_evidence(report, row["metric"], quarterly=True) if report else None
    disclosure = None
    if latest and (found := interim_reports.find_disclosure(report, quarterly=True)):
        page, quote = found
        disclosure = {"text": quote, **_evidence_link(report, page, quarterly=True)}
    decisions = [dict(decision) for decision in connection.execute(
        "SELECT report_id, action, reason, saved_at, evidence_url FROM followup_decisions "
        "WHERE followup_id = ? ORDER BY saved_at DESC",
        (row["id"],),
    )]
    status = "awaiting_report"
    if latest:
        reviewed = any(decision["report_id"] == latest["report_id"] for decision in decisions)
        status = "reviewed" if reviewed else "awaiting_decision"
    return {
        **{key: row[key] for key in ("id", "company_code", "company_name", "year", "metric", "question")},
        "baseline": json.loads(row["baseline"]),
        "latest": latest,
        "disclosure": disclosure,
        "status": status,
        "decisions": decisions,
    }


def list_items(session_id: str) -> list[dict]:
    reports = _latest_reports()
    with _database() as connection:
        items = connection.execute("SELECT * FROM followups WHERE session_id = ? ORDER BY rowid DESC",
                                   (session_id,)).fetchall()
        return [_result(connection, item, reports) for item in items]


def _owned_item(connection, session_id: str, item_id: str):
    row = connection.execute("SELECT * FROM followups WHERE id = ? AND session_id = ?",
                             (item_id, session_id)).fetchone()
    if row is None:
        raise NotFound("未找到该跟踪事项。")
    return row


def item_for_review(session_id: str, item_id: str, report_id: str) -> dict:
    with _database() as connection:
        row = _owned_item(connection, session_id, item_id)
        item = _result(connection, row, _latest_reports())
    if not item["latest"] or item["latest"]["report_id"] != report_id:
        raise EvidenceChanged("三季报证据尚未就绪或已更新，请刷新跟踪证据。")
    return item


def create_item(session_id: str, report_id: str, metric: str, question: str) -> dict:
    report = interim_reports.find_report(report_id)
    if report is None:
        raise NotFound("未找到所选中报。")
    baseline = _metric_evidence(report, metric, quarterly=False)
    if baseline is None:
        raise ValueError("中报中暂未定位到可核对的销售收款数据。")
    reports = _latest_reports()
    with _database() as connection:
        connection.execute(
            "INSERT INTO followups VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(session_id, report_id, metric, question) DO NOTHING",
            (uuid4().hex, session_id, report.company_code, report.company_name, report.year,
             report_id, metric, question, json.dumps(baseline, ensure_ascii=False)),
        )
        row = connection.execute(
            "SELECT * FROM followups WHERE session_id = ? AND report_id = ? AND metric = ? AND question = ?",
            (session_id, report_id, metric, question),
        ).fetchone()
        return _result(connection, row, reports)


def record_decision(session_id: str, item_id: str, report_id: str, action: str, reason: str) -> dict:
    with _database() as connection:
        row = _owned_item(connection, session_id, item_id)
        reports = _latest_reports()
        report = reports.get((row["company_code"], row["year"]))
        if report is None or report.id != report_id:
            raise EvidenceChanged("三季报证据尚未就绪或已更新，请重新查看后再保存。")
        evidence = _metric_evidence(report, row["metric"], quarterly=True)
        if evidence is None:
            raise EvidenceChanged("三季报中暂未定位到该指标的可核对证据。")
        connection.execute(
            """
            INSERT INTO followup_decisions VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(followup_id, report_id) DO UPDATE SET
                action = excluded.action, reason = excluded.reason, saved_at = excluded.saved_at
            WHERE followup_decisions.action != excluded.action OR followup_decisions.reason != excluded.reason
            """,
            (item_id, report_id, action, reason, datetime.now(timezone.utc).isoformat(),
             evidence["report_url"]),
        )
        return _result(connection, row, reports)
