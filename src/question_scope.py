"""问题主体范围守卫：库外公司问题在检索/生成前确定性拒答。

当前资料只覆盖贵州茅台（2022–2025 年报 + 2026 中报/三季报工作流）与
五粮液（2024–2025 年报）。`peer_reports.mentioned_companies` 只认识这两家，
库外公司会被当成“未指定公司”而默认走茅台检索，导致把茅台数字答给泸州
老窖、山西汾酒、洋河股份等。这里只做高精度识别：命中明确库外公司名或
股票代码才拒答；题干里的关联方（如“贵州茅台持有贵州银行股份”“公司在
贵州银行存款”）不按库外主体处理，避免误伤。
"""
from __future__ import annotations

import re

# 常见库外上市公司：名称/别名与股票代码。只列确定是公司主体的写法。
_OUT_OF_SCOPE: list[tuple[str, re.Pattern[str]]] = [
    ("泸州老窖", re.compile(r"泸州老窖|(?<!\d)000568(?!\d)")),
    ("山西汾酒", re.compile(r"山西汾酒|汾酒|(?<!\d)600809(?!\d)")),
    ("洋河股份", re.compile(r"洋河股份|洋河|(?<!\d)002304(?!\d)")),
    ("古井贡酒", re.compile(r"古井贡酒|古井贡|(?<!\d)000596(?!\d)")),
    ("今世缘", re.compile(r"今世缘|(?<!\d)603369(?!\d)")),
    ("口子窖", re.compile(r"口子窖|(?<!\d)603589(?!\d)")),
    ("水井坊", re.compile(r"水井坊|(?<!\d)600779(?!\d)")),
    ("舍得酒业", re.compile(r"舍得酒业|(?<!\d)600702(?!\d)")),
    ("酒鬼酒", re.compile(r"酒鬼酒|(?<!\d)000799(?!\d)")),
    ("迎驾贡酒", re.compile(r"迎驾贡酒|(?<!\d)603198(?!\d)")),
    ("老白干酒", re.compile(r"老白干酒|老白干|(?<!\d)600559(?!\d)")),
    ("顺鑫农业", re.compile(r"顺鑫农业|(?<!\d)000860(?!\d)")),
    ("伊力特", re.compile(r"伊力特|(?<!\d)600197(?!\d)")),
    ("金种子酒", re.compile(r"金种子酒|(?<!\d)600199(?!\d)")),
    ("青岛啤酒", re.compile(r"青岛啤酒|(?<!\d)600600(?!\d)")),
    ("燕京啤酒", re.compile(r"燕京啤酒|(?<!\d)000729(?!\d)")),
    ("重庆啤酒", re.compile(r"重庆啤酒|(?<!\d)600132(?!\d)")),
    ("华润啤酒", re.compile(r"华润啤酒")),
    ("贵州银行", re.compile(r"贵州银行")),
    ("招商银行", re.compile(r"招商银行|(?<!\d)600036(?!\d)")),
    ("工商银行", re.compile(r"工商银行|(?<!\d)601398(?!\d)")),
    ("建设银行", re.compile(r"建设银行|(?<!\d)601939(?!\d)")),
    ("农业银行", re.compile(r"农业银行|(?<!\d)601288(?!\d)")),
    ("中国银行", re.compile(r"中国银行|(?<!\d)601988(?!\d)")),
    ("中国平安", re.compile(r"中国平安|(?<!\d)601318(?!\d)")),
    ("中信证券", re.compile(r"中信证券|(?<!\d)600030(?!\d)")),
    ("比亚迪", re.compile(r"比亚迪|(?<!\d)002594(?!\d)")),
    ("宁德时代", re.compile(r"宁德时代|(?<!\d)300750(?!\d)")),
    ("格力电器", re.compile(r"格力电器|(?<!\d)000651(?!\d)")),
    ("美的集团", re.compile(r"美的集团|(?<!\d)000333(?!\d)")),
    ("伊利股份", re.compile(r"伊利股份|(?<!\d)600887(?!\d)")),
    ("海天味业", re.compile(r"海天味业|(?<!\d)603288(?!\d)")),
]

_IN_SCOPE_RE = re.compile(r"贵州茅台|茅台集团|茅台|五粮液|本公司|公司")
_RELATION_RE = re.compile(
    r"持有|持股|股份|股东|存款|存入|余额|贷款|借款|授信|关联|投资|交易|承兑|质押")


def detect_out_of_scope(question: str) -> set[str]:
    """返回问题中点名的库外公司 canonical 名称集合（有则需拒答）。"""
    text = question or ""
    found: set[str] = set()
    for name, pattern in _OUT_OF_SCOPE:
        for match in pattern.finditer(text):
            window = text[max(0, match.start() - 30):match.end() + 30]
            # “贵州茅台持有贵州银行股份”“公司在贵州银行存款”问的是茅台与
            # 关联方的往来，主体不是库外公司，不拒答。
            related = bool(_IN_SCOPE_RE.search(window)
                           and _RELATION_RE.search(window))
            if name == "贵州银行" and related:
                continue
            # 其他库外公司即使出现在关联句里，只要明确问的是该公司本身
            # （如“对比泸州老窖和茅台”），也应拒答。
            found.add(name)
    return found


def scope_refusal(question: str) -> str | None:
    """命中库外主体时返回范围说明文本；未命中返回 None。"""
    names = sorted(detect_out_of_scope(question))
    if not names:
        return None
    return (f"无法回答：当前资料仅覆盖贵州茅台（2022–2025 年报）与"
            f"五粮液（2024–2025 年报），不包含{'、'.join(names)}的年报数据。")
