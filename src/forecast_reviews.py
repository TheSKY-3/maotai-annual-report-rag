"""Save annual forecasts and a versioned record of reviews against company filings."""
from contextlib import closing, contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
import json
import sqlite3
from uuid import uuid4

from src import forecast_evidence
from src.config import PROJECT
from src.peer_reports import COMPANY_NAMES


DB_PATH = PROJECT / "data" / "db" / "forecast_reviews.sqlite3"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS forecasts (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    company_code TEXT NOT NULL,
    year INTEGER NOT NULL,
    metric TEXT NOT NULL,
    target_yuan TEXT NOT NULL,
    source TEXT NOT NULL,
    forecast_date TEXT NOT NULL,
    assumptions TEXT NOT NULL,
    UNIQUE(session_id, company_code, year, metric, target_yuan, source, forecast_date, assumptions)
);
CREATE TABLE IF NOT EXISTS forecast_decisions (
    id INTEGER PRIMARY KEY,
    forecast_id TEXT NOT NULL REFERENCES forecasts(id),
    report_id TEXT NOT NULL,
    action TEXT NOT NULL,
    revised_yuan TEXT,
    reason TEXT NOT NULL,
    saved_at TEXT NOT NULL,
    review TEXT NOT NULL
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


def _amount(value: str, metric: str) -> str:
    amount = Decimal(value)
    if metric == "revenue" and amount < 0:
        raise ValueError("营业收入预测金额不能为负。")
    return f"{amount:.2f}" if amount else "0.00"


def _result(connection, row) -> dict:
    review, evidence_error = None, None
    try:
        review = forecast_evidence.review(row["company_code"], row["year"], row["metric"], row["target_yuan"])
        if review and date.fromisoformat(review["report_id"][:10]) <= date.fromisoformat(row["forecast_date"]):
            review = None
            evidence_error = "原预测日期须早于用于复核的三季报披露日，请补录此前的预测版本。"
    except ValueError as error:
        evidence_error = str(error)
    decisions = []
    for decision in connection.execute(
        "SELECT report_id, action, revised_yuan, reason, saved_at, review "
        "FROM forecast_decisions WHERE forecast_id = ? ORDER BY id DESC", (row["id"],)
    ):
        decisions.append({**dict(decision), "review": json.loads(decision["review"])})
    return {
        **{key: row[key] for key in ("id", "company_code", "year", "metric",
                                     "target_yuan", "source", "forecast_date", "assumptions")},
        "company_name": COMPANY_NAMES[row["company_code"]],
        "review": review,
        "evidence_error": evidence_error,
        "decisions": decisions,
    }


def list_items(session_id: str) -> list[dict]:
    with _database() as connection:
        rows = connection.execute("SELECT * FROM forecasts WHERE session_id = ? ORDER BY rowid DESC",
                                  (session_id,)).fetchall()
        return [_result(connection, row) for row in rows]


def create_item(session_id: str, company_code: str, year: int, metric: str, target_yuan: str,
                source: str, forecast_date: date, assumptions: str) -> dict:
    values = (session_id, company_code, year, metric, _amount(target_yuan, metric),
              source.strip(), forecast_date.isoformat(), assumptions.strip())
    with _database() as connection:
        connection.execute(
            "INSERT INTO forecasts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(session_id, company_code, year, metric, target_yuan, source, forecast_date, assumptions) "
            "DO NOTHING", (uuid4().hex, *values),
        )
        row = connection.execute(
            "SELECT * FROM forecasts WHERE session_id = ? AND company_code = ? AND year = ? AND metric = ? "
            "AND target_yuan = ? AND source = ? AND forecast_date = ? AND assumptions = ?", values,
        ).fetchone()
        return _result(connection, row)


def record_decision(session_id: str, item_id: str, report_id: str, action: str,
                    revised_yuan: str | None, reason: str) -> dict:
    with _database() as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT * FROM forecasts WHERE id = ? AND session_id = ?",
                                 (item_id, session_id)).fetchone()
        if row is None:
            raise NotFound("未找到该原预测。")
        item = _result(connection, row)
        review = item["review"]
        if not review or review["report_id"] != report_id:
            raise EvidenceChanged("三季报证据尚未就绪或已更新，请刷新后重新复核。")
        if action == "revise":
            if revised_yuan is None:
                raise ValueError("请填写修订后的全年预测金额。")
            revised_yuan = _amount(revised_yuan, item["metric"])
            if revised_yuan == item["target_yuan"]:
                raise ValueError("修订金额与原预测相同，请选择维持预测。")
        elif revised_yuan is not None:
            raise ValueError("只有调整预测时才需要填写修订金额。")
        if action not in ("revise", "maintain", "investigate"):
            raise ValueError("无效的复核决定。")
        previous = item["decisions"][0] if item["decisions"] else None
        reason = reason.strip()
        if previous and all(
            previous[key] == value for key, value in {
                "report_id": report_id, "action": action, "revised_yuan": revised_yuan,
                "reason": reason, "review": review,
            }.items()
        ):
            return item
        connection.execute(
            "INSERT INTO forecast_decisions "
            "(forecast_id, report_id, action, revised_yuan, reason, saved_at, review) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (item_id, report_id, action, revised_yuan, reason, datetime.now(timezone.utc).isoformat(),
             json.dumps(review, ensure_ascii=False)),
        )
        return _result(connection, row)
