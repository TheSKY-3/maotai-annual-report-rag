import json
from types import SimpleNamespace

from fastapi.testclient import TestClient
import pytest

from src import api


MOUTAI = "https://static.cninfo.com.cn/finalpage/2026-08-15/1225475868.PDF"
WULIANGYE = "https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF"


@pytest.fixture
def client(monkeypatch, tmp_path):
    from src import interim_reports

    monkeypatch.setattr(interim_reports, "REPORT_DIR", tmp_path)
    monkeypatch.delenv("RAG_API_TOKEN", raising=False)

    def download(url):
        return b"%PDF-" + url.encode() + b"\n%%EOF"

    def reader(content):
        raw = content.read()
        wuliangye = b"122553125" in raw
        cover = "宜宾五粮液股份有限公司" if wuliangye else "贵州茅台酒股份有限公司"
        values = "-2,153,568,792.32 31,136,736,628.58" if wuliangye else "70,690,750,119.06 13,119,061,031.33"
        if wuliangye:
            notes = "注 1：主要系利润基数较低。\n注 2：主要系调整了收款政策、银行承兑\n汇票到期额度同比减少。"
            if b"1225531253" in raw:
                notes = "注 1：主要系利润基数较低。"
            overview = f"经营活动产生的现金流量净额（元） {values} -106.92%（注2）\n{notes}"
        else:
            overview = (f"经营活动产生的现金流量净额 {values} 438.84\n"
                        "经营活动产生的现金流量净额增加主要是本期财务公司吸\n"
                        "收集团成员单位存款增加及同业存款减少。")
        pages = [
            f"{cover}\n2026 年半年度报告",
            "经营活动产生的现金流量净额 20.00 10.00\n"
            "经营活动产生的现金流量净额增加主要是母公司收款增加。",
            overview,
            "5、合并现金流量表\n单位：元\n项目 2026 年半年度 2025 年半年度",
            f"经营活动产生的现金流量净额 {values}",
            "母公司现金流量表\n经营活动产生的现金流量净额 90.00 80.00",
        ]
        return SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda page=page: page) for page in pages])

    def unavailable(*args, **kwargs):
        pytest.fail("中报标准问答不应初始化年报检索或调用生成模型")

    monkeypatch.setattr(interim_reports, "_download", download)
    monkeypatch.setattr(interim_reports, "PdfReader", reader)
    monkeypatch.setattr(api, "_get_search", unavailable)
    monkeypatch.setattr(api, "_resolve", unavailable)
    return TestClient(api.app)


def ask(client, path, question, **options):
    res = client.post(path, json={"question": question, **options})
    assert res.status_code == 200, res.text
    if path == "/ask/stream":
        return next(json.loads(line[6:])["meta"] for line in res.text.splitlines()
                    if line.startswith('data: {"type": "done"'))
    return res.json()


@pytest.mark.parametrize("path", ["/ask", "/ask/stream"])
def test_import_and_compare_same_period(client, path):
    question = "2026年中报，两家的经营现金流同比有没有改善？"
    first = client.post("/reports/interim", json={"url": MOUTAI})
    assert first.status_code == 200, first.text
    assert first.json()["company_code"] == "600519"
    assert first.json()["year"] == 2026
    missing = ask(client, path, question)
    assert missing["refused"] and "五粮液" in missing["answer"] and not missing["sources"]
    second = client.post("/reports/interim", json={"url": WULIANGYE})
    assert second.status_code == 200, second.text
    assert client.post("/reports/interim", json={"url": MOUTAI}).json() == first.json()
    assert len(client.get("/reports/interim").json()) == 2

    meta = ask(client, path, question)
    assert meta["route"] == "interim_cash_flow" and not meta["refused"]
    assert "438.84%" in meta["answer"] and "106.92%" in meta["answer"]
    assert "由正转负" in meta["answer"] and "2025 年上半年" in meta["answer"]
    comparison = meta["comparison"]
    assert comparison["period"] == "interim" and comparison["years"] == [2025, 2026]
    assert [(row["company_code"], row["yoy_pct"]) for row in comparison["rows"]] == [
        ("600519", "438.84"), ("000858", "-106.92"),
    ]
    for row in comparison["rows"]:
        assert row["report_id"] in {report["id"] for report in client.get("/reports/interim").json()}
        assert row["cells"][0]["public_source_url"] == row["cells"][1]["public_source_url"]
    assert [cell["amount_yuan"] for cell in comparison["rows"][1]["cells"]] == [
        "31136736628.58", "-2153568792.32",
    ]
    assert {source["company_code"] for source in meta["sources"]} == {"600519", "000858"}
    for source in meta["sources"]:
        assert source["report_type"] == "interim"
        path, _, page = source["report_url"].partition("#")
        assert page == "page=5"
        assert client.get(path).headers["content-type"] == "application/pdf"
        assert source["public_source_url"].endswith(".PDF#page=5")


def test_interim_can_follow_up_on_the_amount_of_change(client):
    assert client.post("/reports/interim", json={"url": MOUTAI}).status_code == 200
    meta = ask(client, "/ask", "贵州茅台2026年中报经营现金流净额比上年同期多了多少？")
    assert not meta["refused"]
    assert "同比增加 575.72 亿元" in meta["answer"]
    assert meta["sources"][0]["page"] == 5


@pytest.mark.parametrize("path", ["/ask", "/ask/stream"])
def test_interim_cause_quotes_matching_consolidated_disclosure(client, path):
    for url in [MOUTAI, WULIANGYE]:
        assert client.post("/reports/interim", json={"url": url}).status_code == 200
    meta = ask(client, path, "茅台和五粮液2026年中报经营现金流净额变化的原因是什么？")
    assert not meta["refused"]
    assert "438.84%" in meta["answer"] and "106.92%" in meta["answer"]
    assert "母公司收款" not in meta["answer"] and "利润基数" not in meta["answer"]
    disclosures = meta["comparison"]["disclosures"]
    assert [(item["company_code"], item["page"], item["text"]) for item in disclosures] == [
        ("600519", 3, "经营活动产生的现金流量净额增加主要是本期财务公司吸收集团成员单位存款增加及同业存款减少。"),
        ("000858", 3, "主要系调整了收款政策、银行承兑汇票到期额度同比减少。"),
    ]
    for item in disclosures:
        assert item["public_source_url"].endswith(".PDF#page=3")
        assert item["report_url"].endswith("/pdf#page=3")
    assert {(source["company_code"], source["page"]) for source in meta["sources"]} == {
        ("600519", 3), ("600519", 5), ("000858", 3), ("000858", 5),
    }


def test_interim_cause_with_missing_note_keeps_figures_and_verified_disclosure(client):
    for url in [MOUTAI, WULIANGYE.replace("1225531252", "1225531253")]:
        assert client.post("/reports/interim", json={"url": url}).status_code == 200
    meta = ask(client, "/ask", "茅台和五粮液2026年中报经营现金流为何变化？")
    assert not meta["refused"]
    assert "五粮液中报中暂未定位到可核对的说明" in meta["answer"]
    assert len(meta["comparison"]["rows"]) == 2
    assert [item["company_code"] for item in meta["comparison"]["disclosures"]] == ["600519"]


def test_import_rejects_other_urls_and_period_conflicts(client, monkeypatch):
    from src import interim_reports

    def unavailable(*args):
        pytest.fail("不合规链接不应尝试下载")

    monkeypatch.setattr(interim_reports, "_download", unavailable)
    for url in [MOUTAI.replace("https://", "http://"), MOUTAI.replace(".cn/", ".cn.invalid/"),
                MOUTAI.replace(".cn/", ".cn@127.0.0.1/")]:
        assert client.post("/reports/interim", json={"url": url}).status_code == 422
    assert client.get("/reports/interim").json() == []
    for question, options in [
        ("茅台2026年上半年和2025年年报的经营现金流分别是多少？", {}),
        ("茅台2026年上半年经营现金流同比多少？", {"year": 2025}),
        ("茅台2026年上半年母公司经营现金流为何上涨？", {}),
        ("茅台2026年中报净利润是多少？", {}),
    ]:
        failure = ask(client, "/ask", question, **options)
        assert failure["refused"] and not failure["sources"]
