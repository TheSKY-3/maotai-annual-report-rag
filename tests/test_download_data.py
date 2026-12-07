"""PDF 下载：urllib 被反爬挑战页拦截时用 curl 兜底。"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

import download_data as dd

CHALLENGE = b"<script>var _0x649a=1;setTimeout(_0x649a('0xa'),0x4b0);</script>"
PDF = b"%PDF-1.7\n" + b"0" * 200 + b"\n%%EOF\n"
URL = "https://pdf.dfcfw.com/pdf/H2_AN202504251662335463_1.pdf"


def _download(tmp_path, monkeypatch, fetch, curl):
    monkeypatch.setattr(dd, "RAW_DIR", tmp_path)
    monkeypatch.setattr(dd, "_fetch", fetch)
    monkeypatch.setattr(dd, "_fetch_with_curl", curl)
    dd.download("wuliangye_2024.pdf", "五粮液2024年年度报告", URL)
    return (tmp_path / "wuliangye_2024.pdf").read_bytes()


def test_falls_back_to_curl_when_urllib_gets_challenge(tmp_path, monkeypatch):
    called = []

    def curl(url):
        called.append(url)
        return PDF

    assert _download(tmp_path, monkeypatch, lambda url: CHALLENGE, curl) == PDF
    assert called == [URL]


def test_keeps_urllib_result_when_it_is_a_pdf(tmp_path, monkeypatch):
    def curl(url):
        raise AssertionError("urllib 已拿到 PDF 时不该调用 curl")

    assert _download(tmp_path, monkeypatch, lambda url: PDF, curl) == PDF


def test_raises_when_curl_also_fails(tmp_path, monkeypatch):
    with pytest.raises(SystemExit) as excinfo:
        _download(tmp_path, monkeypatch, lambda url: CHALLENGE, lambda url: CHALLENGE)
    assert str(len(CHALLENGE)) in str(excinfo.value)
    assert not (tmp_path / "wuliangye_2024.pdf").exists()
