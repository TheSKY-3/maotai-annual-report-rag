"""轴4 坐标图 HTTP 接口：前端出处面板消费 /cite_crop 取高亮 PNG。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

from src.api import app

client = TestClient(app)

_RAW_PDFS = Path(__file__).resolve().parent.parent / "data" / "raw_pdfs"
pytestmark = pytest.mark.skipif(
    not all((_RAW_PDFS / f"{name}.pdf").exists() for name in (
        "moutai_2022", "moutai_2023", "moutai_2024", "moutai_2025",
        "wuliangye_2024", "wuliangye_2025")),
    reason="需要 data/raw_pdfs 原始年报（scripts/prepare_data.py 下载，CI 不拉取）",
)


def test_cite_crop_returns_png():
    r = client.get("/cite_crop", params={"year": 2024, "page": 26,
                                         "numbers": "680.93"})
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_cite_crop_absent_number_is_404():
    r = client.get("/cite_crop", params={"year": 2024, "page": 26,
                                         "numbers": "12345.67"})
    assert r.status_code == 404


def test_cite_crop_preserves_grouped_money_in_distinct_query_values():
    r = client.get("/cite_crop", params=[
        ("year", "2024"), ("page", "63"),
        ("number", "174,144,069,958.25 元"), ("number", "2,089,898,067.34 元"),
    ])
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"


def test_cite_crop_uses_the_requested_company_report():
    r = client.get("/cite_crop", params={
        "year": 2025, "page": 7, "company_code": "000858", "number": "40,528,509,770.23 元",
    })
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"


def test_cite_crop_bad_year_is_400():
    r = client.get("/cite_crop", params={"year": 1999, "page": 26,
                                         "numbers": "680.93"})
    assert r.status_code == 400


def test_cite_crop_empty_numbers_is_400():
    r = client.get("/cite_crop", params={"year": 2024, "page": 26,
                                         "numbers": ""})
    assert r.status_code == 400
