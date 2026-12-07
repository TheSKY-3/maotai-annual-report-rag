"""下载贵州茅台和五粮液公开披露的年度报告。

用法: 在项目根目录运行  python scripts/download_data.py
输出: data/raw_pdfs/{moutai,wuliangye}_{年份}.pdf
"""
import json
from pathlib import Path
import subprocess
from tempfile import NamedTemporaryFile
import urllib.request

BASE_URL = "https://static.cninfo.com.cn/"
RAW_DIR = Path("data/raw_pdfs")
REPORT_CATALOG = Path(__file__).resolve().parents[1] / "src" / "peer_revenue.json"

# 年份 -> (公告标题, adjunctUrl)，均为巨潮"中文完整版年报"
REPORTS = {
    2022: ("贵州茅台2022年年度报告", "finalpage/2023-03-31/1216281757.PDF"),
    2023: ("贵州茅台2023年年度报告", "finalpage/2024-04-03/1219506510.PDF"),
    2024: ("贵州茅台2024年年度报告", "finalpage/2025-04-03/1222993920.PDF"),
    2025: ("贵州茅台2025年年度报告", "finalpage/2026-04-17/1225114741.PDF"),
}


def peer_reports() -> list[tuple[str, str, str]]:
    catalog = json.loads(REPORT_CATALOG.read_text(encoding="utf-8"))
    return [(report["filename"], f"五粮液{year}年年度报告", report["url"])
            for company in catalog["companies"] if company["company_code"] == "000858"
            for year, report in company["reports"].items()]


def _is_pdf(data: bytes) -> bool:
    return data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]


def _fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=300) as response:
        return response.read()


def _fetch_with_curl(url: str) -> bytes:
    """pdf.dfcfw.com 的 EdgeOne WAF 按 TLS 指纹拦 Python 客户端，下发 JS 挑战页；curl 能通过。"""
    return subprocess.run(
        ["curl", "-sSL", "--fail", "--max-time", "300", url],
        capture_output=True, check=True).stdout


def download(filename: str, title: str, url: str) -> None:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    dest = RAW_DIR / filename
    if dest.is_file() and dest.stat().st_size > 100_000:
        with dest.open("rb") as existing:
            if existing.read(5) == b"%PDF-":
                print(f"{dest.name} 已存在，跳过")
                return
    print(f"下载 {title} ...")
    data = _fetch(url)
    if not _is_pdf(data):
        data = _fetch_with_curl(url)
    if not _is_pdf(data):
        raise SystemExit(
            f"{url} 返回的不是 PDF（{len(data)} 字节，首字节 {data[:8]!r}），"
            "接口可能已变更或被反爬拦截")
    pending = None
    try:
        with NamedTemporaryFile(dir=RAW_DIR, delete=False) as temp:
            pending = Path(temp.name)
            temp.write(data)
        pending.replace(dest)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)
    print(f"  -> {dest.name} ({len(data) / 1e6:.1f} MB)")


if __name__ == "__main__":
    for year, (title, adjunct) in sorted(REPORTS.items()):
        download(f"moutai_{year}.pdf", title, BASE_URL + adjunct)
    for filename, title, url in peer_reports():
        download(filename, title, url)
    print("全部完成")
