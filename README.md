<div align="center">

# 茅台财报 RAG 问答系统

**面向白酒行业研究和竞品跟踪团队的财报分析工具**

从贵州茅台和五粮液中报发现现金流变化，用三季报验证。保存新财报发布前的盈利预测，核对达标所需的四季度业绩，把预测差额和财报原文一起交给研究负责人。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Retrieval](https://img.shields.io/badge/Retrieval-Local-success)
![Embedding](https://img.shields.io/badge/Embedding-BGE--small--zh--v1.5-orange)
![LLM](https://img.shields.io/badge/LLM-MiMo_Flash_%7C_DeepSeek_%7C_Qwen3-orange)
![UI](https://img.shields.io/badge/UI-React_%2B_Vite_%7C_Streamlit-61DAFB?logo=react&logoColor=black)
![Docker](https://img.shields.io/badge/Docker-compose_up_--build-2496ED?logo=docker&logoColor=white)
![API](https://img.shields.io/badge/API-FastAPI-009688?logo=fastapi&logoColor=white)
![eval-gate](https://github.com/TheSKY-3/maotai-annual-report-rag/actions/workflows/eval-gate.yml/badge.svg)

<img src="docs/screenshots/mimo_flash_annual_agent.png" width="800" alt="小米 MiMo Flash 查找贵州茅台年报第 6 页并展示答案和出处"/>

*小米 MiMo Flash 实测，按页查年报并展示工具调用和财报出处*

</div>

---

## 目录

- [这是什么](#这是什么)
- [分析结果怎么用于决策](#分析结果怎么用于决策)
- [中报现金流对比](#中报现金流对比)
- [跟踪与复核](#跟踪与复核)
- [盈利预测复核](#盈利预测复核)
- [情景分析与估值](#情景分析与估值)
- [功能一览](#功能一览)
- [系统架构](#系统架构)
- [快速开始：Docker / 源码 / API](#快速开始)
- [用 API 试跑中报对比](#用-api-试跑中报对比)
- [小米 MiMo Flash 实测](#小米-mimo-flash-实测)
- [效果如何：可复现评测](#效果如何可复现评测)
- [仓库结构](#仓库结构)
- [技术报告](#技术报告)
- [边界与免责声明](#边界与免责声明)

---

## 这是什么

研究员或研究助理用工具整理同期间、同口径的财报数据，作为财报快评或竞品周报的底稿。主分析师或研究负责人据此决定优先调查哪项变化、下期跟踪哪些数据，以及什么情况下需要调整预测。

React 首页是统一的对话入口。可直接问年报、比较两年数据、对比中报现金流、复核盈利预测或测算估值。研究员可以在对话里补充原预测金额，或选择示例假设、填写自己的估值参数。结果先显示结论，表格与财报原文可展开。左侧「财报工具」提供导入财报、保存预测、记录决策等操作。年报问答覆盖贵州茅台 2022–2025 年报和五粮液 2024–2025 年报。[同业对比开发记录](docs/同业对比开发记录.md)

例如先问「对比茅台和五粮液 2026 年中报的经营现金流」，然后输入「复核五粮液 2026 年归母净利润预测」，在对话里补充「151.04 亿元」。预测复核和估值计算复用本地财报及确定性计算，无需大模型 API。

## 分析结果怎么用于决策

以五粮液 2026 年中报为例，报告显示合并经营现金流净额从上年同期的 311.37 亿元降至 −21.54 亿元。研究员可沿出处回到中报，核对公司提到的上年同期基数较高、调整收款政策后收取的现金减少，以及银行承兑汇票到期额度同比减少。[现金流量表第 42 页](https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF#page=42) · [公司说明第 7 页](https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF#page=7)

**负责人可以指定用三季报验证「销售回款有没有改善」。** 根据两期合并现金流量表，五粮液 2026 年上半年销售收款同比下降 63.31%，前三季度累计同比下降 57.33%。公司在三季报中继续提到收款政策和银行承兑汇票到期额度的影响。研究负责人可以据此安排重审现金流预测，或记录希望继续核查的证据。 [中报第 41 页](https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF#page=41) · [三季报第 9 页](https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF#page=9) · [公司说明第 2 页](https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF#page=2)

**收益落在出稿、交接、复核和预测更新上。** 研究员可以接着上次的问题做分析，少翻旧周报、少抄数，也能把证据和页码直接交给负责人。负责人可以先看哪些事项有新证据，并把为什么重审预测或继续跟踪写回记录。实际能节省多少工时、能否帮助团队更早调整预测，仍待真实试用测量。 [开发与验收记录](docs/同业对比开发记录.md#第十六步-从中报的问题跟到三季报的决定)

## 中报现金流对比

1. 可在首页直接问中报经营现金流，或展开侧栏「财报工具」并打开「财报对比」，查看每家公司是否已导入。
2. 缺报时点「补充财报」，粘贴巨潮资讯的半年度报告完整版 PDF 直链。下面两份 2026 年中报可用于试跑。 [贵州茅台 2026 年中报](https://static.cninfo.com.cn/finalpage/2026-08-15/1225475868.PDF) · [五粮液 2026 年中报](https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF)
3. 两家最新同年中报已导入时，「财报对比」页自动展示现金流表。变更范围后点「查看现金流对比」。表格列出本期金额、上年同期金额、同比和原文页。「复制到 Excel」会带上报告期及公开出处。点「继续问现金流」可以追问同比具体增加或减少了多少钱。
4. 点「查看变化原因」，可在表格下查看公司披露的说明和原文页。程序会核对说明旁的指标和两期金额。暂时定位不到可核对的说明时，页面会按公司提示。
5. 点「复制周报摘要」，将本期金额、同比、公司说明和公开出处一起复制成纯文本，可直接粘贴到周报草稿。

系统从中报的合并现金流量表取数，按元计算同比。这一步只需下载并解析 PDF，无需生成模型或 API Key。导入的 PDF 保存在本机 `data/raw_pdfs/interim/`。换电脑时可按上述链接重新导入。[同业对比开发记录](docs/同业对比开发记录.md#第十三步-把中报对比做成可试用的首页)

## 跟踪与复核

1. 查出中报对比后，在「跟踪与复核」选择公司和指标，写下要验证的问题并保存。例如，选择五粮液的「销售收款」，保存「回款有没有改善」。
2. 粘贴同年三季报完整版的巨潮资讯 PDF 直链。页面自动匹配公司和年份，展示上半年和前三季度各自的累计同比，并附各自报表页。能核对到经营现金流净额的公司说明时，也会展示原文。 [贵州茅台 2026 年三季报](https://static.cninfo.com.cn/finalpage/2026-10-31/1225649896.PDF) · [五粮液 2026 年三季报](https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF)
3. 可展开侧栏的「生成模型」，选择小米 MiMo Flash、云端 DeepSeek 或本地 Ollama，再点「生成复核建议」。草稿列出建议、依据、下一步查什么和何时值得重审，引用可以打开原文。点击「带入决定表单」后，可以修改并保存。
4. 复制待复核摘要给负责人。根据反馈记录「重审预测」「继续跟踪」或「结束跟踪」，再复制带决定的摘要到周报。
5. 点「生成一页报告」可以预览、编辑并下载 HTML。已有建议草稿时直接复用，已保存的决定会作为报告结论。下载后可用浏览器打开和转发，表内链接指向公开财报原页。

首版覆盖贵州茅台和五粮液同年中报到三季报，支持销售收款和经营现金流净额。生成草稿可使用 MiMo、DeepSeek 或本地 Ollama。取数、计算、复制摘要和手动记录决定可直接使用。跟踪事项和决定保存在本机 SQLite，通过同一浏览器会话恢复。

五粮液 2026 年实测中，上半年销售收款同比下降 63.31%，前三季度累计同比下降 57.33%，以累计额相减推算的第三季度单季同比增长 0.91%。MiMo 给出「继续跟踪」草稿，提示研究员在年报发布后验证单季改善是否延续。负责人可以查看公开报表，再决定是否重审现金流预测。 [网页复核截图](docs/screenshots/mimo_flash_cash_flow_review.png) · [中报第 41 页](https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF#page=41) · [三季报第 9 页](https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF#page=9)

![五粮液销售收款复核的一页 HTML 报告，含期间对照、公开原文和核查方案](docs/screenshots/mimo_flash_html_report.png)

## 盈利预测复核

研究员在新财报发布前保存全年盈利预测。三季报发布后，系统核对实际已完成金额，计算要达到原预测还需要多少四季度业绩，以及与去年四季度相比要增长多少。负责人可以判断是否需要重审销量、价盘、费用等经营假设，并保存维持预测、调整预测或继续核查的决定。

1. 打开「盈利预测复核」，选择贵州茅台或五粮液、预测年度（2025 或 2026）和指标（营业收入或归母净利润），输入原全年预测、来源、日期和已知经营假设。
2. 导入同一公司同年的三季报巨潮资讯 PDF 直链。已导入的三季报可直接使用。系统同时需要上年年报原件，可通过数据准备脚本取得。
3. 查看前三季度累计实际值、四季度达标所需金额及同比、四季度同比持平时的全年情景和与原预测的差额，点击财报出处核对。
4. 记录负责人决定及理由。选择调整预测时填写新的全年金额。历史决定和相应财报证据一并保存，刷新后可找回。

例：东吴证券在五粮液 2026 年中报点评里预测全年归母净利润 151.04 亿元。三季报实际完成 97.11 亿元，达标要求四季度达到 53.93 亿元，比上年四季度增长 117.50%。在四季度同比持平情景中，全年归母净利润约 121.90 亿元，比原预测少 29.14 亿元。后来同一机构下调全年归母净利润预测至 124.75 亿元。该历史案例可用来试验复核流程，最终全年实际业绩尚未披露，建议的参考情景也会随用户输入变化。[旧预测](https://pdf.dfcfw.com/pdf/H3_AP202608301828740969_1.pdf#page=1) · [三季报](https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF#page=8) · [新预测](https://pdf.dfcfw.com/pdf/H3_AP202610281831091421_1.pdf#page=1) · [完整案例核对](docs/同业对比开发记录.md#第二十步-用真实研报验证预测复核的价值)

复核计算和核查建议根据已确认的财报金额生成，在本机运行，无需大模型 API。用户输入的预测和负责人决定保存在本机 SQLite。可用于研究团队更新自己的盈利预测，真实试用的工时与决策效果仍待测量。

## 情景分析与估值

从左侧打开「情景与估值」，也可以在盈利预测复核卡片进入并带入原预测。选择公司和年份，系统读取三季报累计营收、归母净利润及上年四季度实际，核对财报披露的总股数。研究员可编辑悲观、基准、乐观三种情景的销量同比、价格同比、四季度归母净利率、市盈率和假设依据，并输入带日期及来源的市场参考价。

系统按固定业务结构测算四季度量价变化，将估算的四季度营收及归母净利润与前三季度实际相加，再用总股数计算情景每股收益。以研究员设定的市盈率计算每股估值，比较各情景与原预测的差额、估值区间及相对参考价的变化。全年亏损或利润为零的情景不适用市盈率估值。

计算使用 Decimal，无需模型 API。可选的证据分析通过本地或云端模型选择需要核查的主题，检索已导入三季报与往年年报的相关段落，再给出假设核查、风险与后续研究问题，附原文出处。结果可复制或下载为独立 HTML 报告。

当前覆盖贵州茅台和五粮液 2025、2026 年三季报和相应上一年年报。销量、价格、利润率、市盈率以及参考价由研究员提供，页面预填的是可编辑的示例假设。该结果用于讨论估值对经营假设的敏感程度和核查重点。

五粮液 2026 年演示使用东吴证券原归母净利润预测及网页示例假设，测得每股估值区间为 42.43–80.94 元，三种情景的全年利润均低于原预测。MiMo 根据财报证据提示优先核查四季度动销、价格和利润率。测算和证据分析可一起下载为带原文链接的 HTML。 [情景测算与证据分析截图](docs/screenshots/mimo_flash_scenario_evidence.png) · [原预测](https://pdf.dfcfw.com/pdf/H3_AP202608301828740969_1.pdf#page=1) · [三季报](https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF)

## 功能一览

### 💬 对话问答，出处跟着答案走

直接用自然语言提问；每条答案下方自动挂出**出处档案卡**（年份、页码），
点开即可看到所引用的原文片段，十秒内完成核对。

<div align="center">
<img src="docs/screenshots/source_card.png" width="720" alt="出处档案卡"/>
</div>

回答之后系统还会推荐 3 个**接着问**的问题（追问），点击即问，不用想
下一句怎么措辞。另外，问题里直接写"P6"或"第6页"会触发**页码直达**：
跳过语义检索，取该页原文回答。

### 🧠 追问有记忆

问过"2024年末国内经销商有多少家？"之后，直接追问**"那净利润呢？"**——
系统自动把追问补全成"2024年净利润是多少？"，继承上一问的年份与主体，
不用每次都问完整句子：

<div align="center">
<img src="docs/screenshots/chat_memory.png" width="720" alt="多轮追问记忆"/>
</div>

### 🤖 复杂题自动进 Agent 模式（Function Calling）

跨年对比、多指标组合这类复杂题，一次检索装不下所有证据。系统按问题特征
自动路由到 **Function Calling 工具循环**：大模型自己决定调哪个工具——
`search_reports` 按年检索、`page_direct` 整页直读、`compare_years` 跨年
分别取证——分多轮取齐证据后再作答；简单题仍走原有直通管线，不白花
延迟与费用。答案下方的**查证记录**可展开，Agent 每一步调了什么
工具、取回多少片段完全透明：

<div align="center">
<img src="docs/screenshots/agent_trace.png" width="720" alt="查证记录：每一步调用的工具、参数与取回片段数"/>
</div>

### ⚡ 边生成边显示（流式输出）

答案像打字机一样逐字蹦出，不用盯着转圈等全文：回答时上方实时显示当前阶段
（正在检索 → 开始生成 → 数字接地校验），答案流出过程直接可见，完成后出处
卡片自动挂出。下图是**生成中途**的真实截图——答案写到第 4 条、还没收尾：

<div align="center">
<img src="docs/screenshots/streaming.png" width="720" alt="流式输出进行中"/>
</div>

底层是 SSE 流式协议：FastAPI 暴露 `POST /ask/stream` 端点，事件流含
`status`（阶段进展）/`delta`（答案增量）/`replace`（整体替换）/`done`
（最终元信息）四类——拒答重试或数字接地修正会替换已流出内容，流式显示
与答案质量校验互不牺牲。

### 🔑 自带 Key 即用，也能完全离线

在「对话问答」的侧边栏选择生成模型。小米 MiMo Flash 使用服务端配置的 `MIMO_API_KEY`，云端 DeepSeek 可使用网页填写的 Key。选择本地 Ollama 时，先安装并启动 Ollama，再用 `ollama pull qwen3:4b` 下载默认模型。三种模式都使用本地年报索引检索资料。

<div align="center">
<img src="docs/screenshots/settings_key.png" width="300" alt="侧边栏模型设置"/>
</div>

### 🔀 双年报对比模式

页面上方可以对照贵州茅台和五粮液的营业收入与经营现金流，点金额或说明即可查看年报对应页。问答也支持逐家公司查五粮液 2024、2025 年报，例如“2025 年五粮液的直销模式有哪些？”，答案附原文页链接。[同业对比开发记录](docs/同业对比开发记录.md)

在 React 网页的「对话问答」里，可以直接问「对比茅台和五粮液 2025 年的营收和经营现金流，分别哪项降得更多？」系统用两家公司 2024、2025 年报已核对的数据按元计算同比。同业年报对比和中报现金流对比会在回答下自动显示柱状图，点金额即可打开财报对应页。展开「对比出处与数据」可将数字、同比、结论和原文链接一起复制到 Excel。

也可以直接输入「比较贵州茅台 2024 年和 2025 年的营业总收入，画成柱状图」或「把贵州茅台 2022、2023、2024、2025 年的营业总收入画成折线图」。Agent 调用作图工具，从财报取数并把图放在回答下面。点金额可以查看原文。

同一问题在两份年报里并排回答，看变化不用来回切换文件：

<div align="center">
<img src="docs/screenshots/compare_mode.png" width="720" alt="对比模式"/>
</div>

### 🔒 查不到就明说

问年报里没有的事，系统不编造、不硬答，明确告知查不到并列出检索依据：

<div align="center">
<img src="docs/screenshots/refusal.png" width="720" alt="拒答示意"/>
</div>

### ⚖️ 财务口径硬约束（不靠提示词求模型自觉）

- **默认合并报表**：问题没明确问"母公司"时，直接在证据层剔除母公司报表块，
  模型没得选。实测软提示压不住模型对"母公司表更权威"的偏好，硬过滤才确定性
  修好口径混淆题。
- **合计行保真**：切块去页脚只删"页码/总页数"那一行，保留表格空单元格"/"与
  合计行；问"合计/总额/共计"不再因合计行被误删而假拒答。
- **折旧/摊销核对资产类别**：固定资产、使用权资产、投资性房地产等各有
  "累计折旧/本期增加/计提"，强制核对表头资产类别，防止跨类别取数。

### 💾 会话持久化与历史对话（刷新不丢）

对话不再只存在浏览器内存里：后端为每个浏览器会话（匿名 cookie，**无需登录**）
维护一个会话库，**刷新页面、关掉重开都能找回之前的问答**。侧边栏「历史对话」
列出多条会话，可新建、切换、删除；每条会话的问答与出处完整落库：

<div align="center">
<img src="docs/screenshots/history_full.png" width="720" alt="历史对话侧栏与持久化会话"/>
</div>

存储走 `ConversationStore` 接口（当前 SQLite 实现，`src/conversations.py`），
后续换 Redis 等实现不动调用方；问答核心保持无状态，不影响冻结评测。

## 系统架构

*先查资料，再回答：离线建库做一次，在线问答每次提问。下图为当前架构（GitHub
直接渲染 mermaid，只画稳定结构；带实时数字的交互看板在本地 `docs/dashboard.html`，
可再生、不入库）。*

```mermaid
flowchart TB
  subgraph OFF["离线建库（一次性 · 产物落盘）"]
    A["年报 PDF（4 份）"] --> B["切块"]
    B --> C["语境句生成（E5）"]
    C --> D["向量索引 + BM25"]
  end
  subgraph ON["在线问答（每次提问）"]
    Q["用户提问"] --> R["零成本路由"]
    R --> H["混合检索（向量+BM25）+ 年份过滤"]
    H --> S["口径硬过滤（合并 vs 母公司）"]
    S --> T["结构化答案 + 相邻页 P+1 续接"]
    T --> N["数字接地校验"]
    N --> P["页级引用出处"]
  end
  D --> H
```

> 生产管线**无精排阶段**：E5 语境句已取代精排（见 `src/pipeline.py` 模块说明）。

## 快速开始

首次用 Git 下载时，在终端执行以下命令。

```bash
git clone https://github.com/TheSKY-3/maotai-annual-report-rag.git
cd maotai-annual-report-rag
```

已有仓库时，在 `main` 分支的仓库目录执行 `git pull --ff-only origin main`。

### 方式一：Docker 一键起（网页 + API）

```bash
docker compose up --build
```

- 网页界面：http://localhost:8000 （React 版，首次启动自动补齐年报和嵌入模型）
- API 文档：http://localhost:8000/docs
- 注：镜像构建时会用 Node 构建 `web/`，由 FastAPI 单端口同时交付网页与 API。
- （可选）云端生成：在项目根目录建 `.env` 写入 `DEEPSEEK_API_KEY=sk-…`，
  或启动后直接在网页**侧边栏粘贴自己的 Key**。不配 Key 也可配合
  本地 Ollama 使用（需自行安装并映射模型目录进容器）。

### 方式二：源码运行

使用 Python 3.12。构建 React 网页还需 Node.js 20.19 及以上的 20.x，或 Node.js 22.12 及以上。只试 API 时可以跳过 `web/` 的构建。

Windows PowerShell 安装后端依赖。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Linux 或 macOS 安装后端依赖。

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

要使用 React 首页，在仓库根目录构建前端。

```bash
cd web
npm ci
npm run build
cd ..
```

用下列命令启动服务。Linux 或 macOS 使用 `.venv/bin/python -m uvicorn src.api:app --port 8000`。

```powershell
.\.venv\Scripts\python.exe -m uvicorn src.api:app --port 8000
```

要试年报检索和生成问答，先用虚拟环境里的 Python 执行 `scripts/prepare_data.py`，下载年报 PDF 和本地嵌入模型。然后在侧栏填写 DeepSeek Key 或选择本地 Ollama。中报现金流试跑可以直接导入下方的两份 PDF。[React 网页](http://localhost:8000/) · [交互式 API 文档](http://localhost:8000/docs)

#### 复现实验

```bash
# 3. 重建茅台语境增强索引（可选，需 DeepSeek Key，约 3 元）
python scripts/build_index.py
python scripts/build_contextual_chunks.py

# 4. 复现茅台单库时期的评测
python scripts/ci_retrieval_gate.py                    # 检索层·生产管线（应显示 hit@5 86%，低于 84% 报错）
python scripts/evaluate_retrieval.py                   # 检索层·E1 基线对照（历史实验口径 30%）
python scripts/evaluate_answers.py --name final_local  # 答案层（本地模型）
```

历史评测包含把五粮液问题当成库外问题的用例。五粮液接入后的问答验收见 [开发记录](docs/同业对比开发记录.md#第八步-让问答能查五粮液年报)。

### 用 API 试跑中报对比

启动服务后，可在 `/docs` 依次执行 `POST /reports/interim` 和 `POST /ask`。下面的 PowerShell 命令导入两家公司并取回结构化对比结果。

```powershell
$base = 'http://localhost:8000'
$contentType = 'application/json; charset=utf-8'
$reports = @(
  'https://static.cninfo.com.cn/finalpage/2026-08-15/1225475868.PDF'
  'https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF'
)
foreach ($url in $reports) {
  Invoke-RestMethod -Method Post -Uri "$base/reports/interim" `
    -ContentType $contentType -Body (@{ url = $url } | ConvertTo-Json)
}
$body = @{ question = '对比贵州茅台和五粮液 2026 年中报的经营现金流净额同比' } | ConvertTo-Json
$result = Invoke-RestMethod -Method Post -Uri "$base/ask" `
  -ContentType $contentType -Body $body
$result.comparison.rows | Select-Object company_name, yoy_pct
```

返回的 `comparison.rows` 中，贵州茅台同比为 `438.84`，五粮液为 `-106.92`，单位均为百分比。`sources` 提供原文页码和链接。`GET /reports/interim` 可查看已导入报告。[贵州茅台中报第 34 页](https://static.cninfo.com.cn/finalpage/2026-08-15/1225475868.PDF#page=34) · [五粮液中报第 42 页](https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF#page=42)

#### 用 API 试年报问答

使用本地 Ollama 时，安装好模型并启动服务。使用 DeepSeek 时，在启动 FastAPI 的终端设置 `DEEPSEEK_API_KEY`，或在单次请求中传 `api_key`。

使用小米 MiMo 时，在服务端设置 `MIMO_API_KEY`，或将密钥单独保存到 Git 忽略的本机文件 `data/db/mimo_api.key`。网页可以切换到「小米 MiMo Flash」，API 请求可显式传 `"backend": "mimo"`。选择后使用 `mimo-v2.6-flash`，覆盖年报问答、Agent 工具调用、现金流复核建议和情景证据分析。情景测算、财报取数和出处核对仍使用本地程序。[小米 MiMo 开放平台](https://mimo.mi.com/)

```bash
# 单轮问答
curl -X POST localhost:8000/ask -H "Content-Type: application/json" \
  -d '{"question": "2024年末国内经销商有多少家？"}'

# 多轮追问：回传 history，"那净利润呢？"自动补全为"2024年净利润是多少？"
curl -X POST localhost:8000/ask -H "Content-Type: application/json" \
  -d '{"question": "那净利润呢？", "history": [{"role": "user", "content": "2024年末国内经销商有多少家？"}, {"role": "assistant", "content": "2024年末国内经销商有2,143家。"}]}'
```

返回 `answer`（含出处标注）、`sources`（页码级出处数组）、`refused`
（是否拒答）与 `standalone_question`（多轮改写结果）；请求带 `"api_key"`
字段即可用你自己的 DeepSeek Key。

```bash
# 流式问答（SSE）：status/delta/replace/done 事件边生成边推送，参数与 /ask 相同
curl -N -X POST localhost:8000/ask/stream -H "Content-Type: application/json" \
  -d '{"question": "2024年末国内经销商有多少家？"}'
```

#### 健康检查与可观测性

`GET /ready` 是给容器/负载均衡用的就绪探针（判断服务能不能接流量）。
它不加载嵌入模型，只检查索引文件、年份覆盖、坏行与模型配置，返回：

```json
{
  "status": "ready",
  "loaded": false,
  "index": {"kind": "contextual", "chunks": 1778, "years": [2022, 2023, 2024, 2025],
            "missing_years": [], "chunks_file_info": {"exists": true}},
  "embedding": {"model": "BAAI/bge-small-zh-v1.5", "local_files": true},
  "model": "deepseek-flash", "backend": "cloud", "api_key_configured": true,
  "reasons": []
}
```

- `ready`：索引完整；`degraded`：能回答但退到基线索引或年份不全；
  `not_ready`：缺文件/零块，返回 HTTP 503，`reasons` 里写清缺什么。
- `/health` 是轻量存活检查，保留 `index`/`index_status` 摘要。
- `/ask` 响应新增 `request_id`、`usage`（prompt/completion tokens 与调用次数）、
  `cost_cny`（按 DeepSeek 高峰/非高峰单价估算）、`latency_ms`；流式 `done`
  事件的 `meta` 含同样字段，响应头带 `X-Request-ID`。
- 每次问答只输出一条 JSON 日志到 stderr（`event=ask`），含 request_id、
  耗时、token、成本、路由、拒答/降级与出处数量，可直接接 Loki/CloudWatch：

```json
{"event":"ask","status":200,"request_id":"…","latency_ms":6710,
 "prompt_tokens":1868,"completion_tokens":66,"calls":1,
 "cost_cny":0.002271,"cost_peak":false,"route":"direct",
 "structured":true,"refused":false,"sources":5,"citations":1}
```

成本是估算值（不是账单）：按 DeepSeek 官方单价与当前时段计算，便于在
压测/评测时设预算上限；真实账单以服务商为准。

### 在 Claude Desktop 或 Cursor 里查财报和复核预测

已有 MCP 客户端可以连接这个本地服务，直接调用年报问答和盈利预测复核工具。

```json
{
  "mcpServers": {
    "maotai-annual-report": {
      "command": "<项目路径>/.venv/Scripts/python.exe",
      "args": ["<项目路径>/src/mcp_server.py"]
    }
  }
}
```

`ask_annual_report` 返回带年报页码的文字回答。首次使用问答时加载检索模型，生成模型可通过项目 `.env` 配置。

`review_earnings_forecast` 支持贵州茅台和五粮液 2025、2026 年的营业收入或归母净利润。传入 `company_code`、`year`、`metric` 和 `target_yuan`（人民币元的十进制字符串）。助手可以直接读取前三季度实际、四季度达标金额和同比、同比持平时距目标的差额、核查建议及公开原文链接。工具仅从本机财报计算，无需大模型 API 密钥，可先在网页导入对应三季报并准备上年年报。 [盈利预测复核](#盈利预测复核)

在 MCP 客户端里可以问「用五粮液 2026 年三季报复核全年归母净利润 151.04 亿元的预测，告诉我四季度要完成多少，附上财报原文。」同一项计算也能通过 `POST /reports/forecasts/preview` 接入内部系统。

在项目根目录可以运行以下命令，直接看到五粮液案例的结构化结果。

```powershell
.\.venv\Scripts\python.exe scripts/test_mcp_client.py --forecast
```

这个案例算出四季度需实现 **53.93 亿元**归母净利润，较上年同期增长 **117.50%**。返回的三季报与年报链接均直达依据所在页。[五粮液 2026 年三季报第 8 页](https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF#page=8) · [五粮液 2025 年报第 7 页](https://pdf.dfcfw.com/pdf/H2_AN202604301821851584_1.pdf#page=7)

## 小米 MiMo Flash 实测

2026 年 12 月 4 日，用真实小米 API 和当前检索链路复跑 50 道历史调参题与 150 道冻结留出题。模型为 `mimo-v2.6-flash`，本轮问答共 200 题，API 请求均完成。 [冻结题集清单](data/gold/holdout_manifest.json)

| 指标 | 50 题调参集 | 150 题留出集 |
| --- | ---: | ---: |
| 检索前 5 个片段找到至少一个标准出处页（有答案题） | 40/45（88.9%） | **114/135（84.4%）** |
| 检索前 5 个片段覆盖全部标准出处页（有答案题） | 31/45（68.9%） | 99/135（73.3%） |
| 回答匹配全部标准数字（有答案题） | 35/45（77.8%） | **129/135（95.6%）** |
| 回答引用至少一个标准出处页（有答案题） | 43/45（95.6%） | **117/135（86.7%）** |
| 标准数字与出处页同时命中（有答案题） | 35/45（77.8%） | 116/135（85.9%） |
| 按当前资料范围正确拒答 | 4/4（100%） | **11/14（78.6%）** |

数字匹配使用仓库的自动评分，先从标准答案去掉出处引文，再检查关键数字是否全在回答中出现。该指标按题统计，完整语义和逐条引用仍需人工核对。按历史全题口径，检索命中率分别为 43/50（86.0%）和 116/150（77.3%）。 [答案评分脚本](scripts/evaluate_answers.py) · [去除出处的评分方法](scripts/rescore_holdout_answers.py) · [检索评分](src/evalcore.py)

两套题各有一道旧拒答题，问的是后来入库的五粮液 2024 年营收或利润。保持题集原样，按现有资料范围汇报时剔除这两道。原始拒答分分别为 4/5 和 11/15。留出集有 3 道真实误答，问泸州老窖、山西汾酒或洋河股份时，系统误用了茅台年报数字。另有缺年份的题取了其他年份，且有一道题把工具调用文本当成答案返回。 [五粮液营收原文 P7](https://pdf.dfcfw.com/pdf/H2_AN202504251662335463_1.pdf#page=7) · [利润原文 P62](https://pdf.dfcfw.com/pdf/H2_AN202504251662335463_1.pdf#page=62) · [开发记录](docs/同业对比开发记录.md#第二十四步-复测-mimo-flash-和-rag-准确率)

逐题明细 [50 题检索](results/mimo_v26_flash_20261204_standard_retrieval.json) · [50 题问答](results/mimo_v26_flash_20261204_answers.json) · [150 题检索](results/mimo_v26_flash_20261204_holdout_retrieval.json) · [150 题问答](results/mimo_v26_flash_20261204_holdout_answers.json)

<details>
<summary>用 PowerShell 复跑答案评测</summary>

```powershell
$env:RAG_BASE_URL = 'https://api.xiaomimimo.com/v1'
$env:RAG_MODEL = 'mimo-v2.6-flash'
$env:RAG_API_KEY = $env:MIMO_API_KEY
if (-not $env:RAG_API_KEY) {
    $env:RAG_API_KEY = (Get-Content -Raw data/db/mimo_api.key).Trim()
}
.\.venv\Scripts\python.exe -X utf8 scripts/evaluate_answers.py --router --name mimo_flash_rerun
.\.venv\Scripts\python.exe -X utf8 scripts/evaluate_answers.py --router --name mimo_flash_rerun_holdout --gold data/gold/holdout.jsonl
Remove-Item Env:RAG_API_KEY, Env:RAG_MODEL, Env:RAG_BASE_URL
```

两次运行都会在 `results/` 保存逐题答案。表中的数字匹配使用 `scripts/rescore_holdout_answers.py` 中的 `clean_numbers` 口径。

</details>

## 效果如何：可复现评测

**此前的 DeepSeek 与检索实验（150 题冻结留出集，从未参与调参）。** 检索出处页命中
hit@5 **77.3%**、答案层修正口径 **91.9%**、无答案题拒答 **100%**。下文先讲在
50 题调参集上如何一步步改进（每步有对照实验），最后用留出集验收并披露调参溢价；
逐题归因见[留出集验证](#留出集验证2026-11-11)。

自建 50 题评测集（30 事实题 / 10 跨页题 / 5 跨年对比 / 5 无答案题），
检索是否命中出处页由程序判定，全部数字可复现（脚本在 `scripts/`，
原始结果在 `results/`）。每一步改进都有对照实验；**每次推送 GitHub
都会自动免费复跑检索层评测**（`eval-gate` 工作流，hit@5 低于 84% 直接
失败亮红灯），防止改动悄悄打漏水位：

<div align="center">
<a href="https://github.com/TheSKY-3/maotai-annual-report-rag/actions/runs/42233681733"><img src="docs/screenshots/ci_gate.png" width="720" alt="eval-gate 的 retrieval job 在 GitHub Actions 上通过"/></a>
</div>

### 检索层：出处页命中率 hit@5 从 30% 提升到 86%（旧口径；修正口径 34%→86%）

| 实验 | 改动 | hit@5 | 增益 |
|---|---|---|---|
| 基线 | 500字窗口切块 + 纯向量检索 | 30% | — |
| E1 | 更小块/结构化切块 | 22~26% | ❌ 更细反而更差 |
| E2 | 混合检索（BM25+向量 RRF）+ 年份识别过滤 | 56% | 年份正则 +16pp，性价比最高 |
| E3 | bge-reranker 精排 | 62% | +6pp，代价约 2 秒/次 |
| E5 | 语境增强索引：大模型给每块写"说明书" | **66%** | +4pp，取代精排，建库约 3 元 |
| E7 | 表格感知解析：pdfplumber 键值句线性化 | 58% | ❌ 不敌语境句（详见报告） |
| B1 | min-max 融合（CAND_DEPTH=50, α=0.5）+ 年份过滤 | **86%** | +10pp（对 E5 修正口径 76%） |

> **口径说明（2026-11-06）**：金标出处里“2024年报 P9、P16”这类写法原先只解析出第一页，
> 修正后同一批实验的 hit@5 整体上移（基线 30%→**34%**，E5 66%→**76%**，跨页题 40%→90%）。
> 上表保留旧口径以对应历史报告；修正后的全量数值、逐题对账与复现脚本见
> [review/phase_a_metrics.md](review/phase_a_metrics.md)。CI 阈值已同步调到 84%。
> B1 的 α=0.5 是在同一套 50 题 gold 上扫出来的，86% 不是留出集数字。
> **150 题冻结留出集复测：检索 hit@5 77.3%（有答案题 84.4%），86% 含约 9pp
> 调参溢价**；答案层与逐题归因见下文[留出集验证](#留出集验证2026-11-11)与
> [review/holdout_outcome.md](review/holdout_outcome.md)。B2/B3/B4 见
> [review/phase_b_outcome.md](review/phase_b_outcome.md)。

<div align="center">
<img src="report/figures/fig_experiments.png" width="720" alt="检索策略对比"/>
</div>

### B 组：出处、指标工具与可观测性（2026-11-06）

出处逐页归属、21 指标×4 年 curated 字典、重复评测置信区间、/ready 与成本日志等
工程加固；完整数字、逐题对账与残余风险见
[review/phase_b_outcome.md](review/phase_b_outcome.md)。

### 答案层：拒答自动重试 + 数字接地校验

| 配置 | 完整答案率 | 误拒答率 | 无答案题拒答正确率 |
|---|---|---|---|
| 本地 Qwen3-4B | 33.3% → **37.8%** | 22.2% → **8.9%** | 100% |
| 云端 DeepSeek-Flash | 35.6% → **42.2%** | 35.6% → **13.3%** | 100% |

<div align="center">
<img src="report/figures/fig_e6_retry.png" width="720" alt="E6 拒答重试对比"/>
</div>

两个值得一看的发现：**误拒答**（明明查到了却说"无法回答"）是大模型在
财报问答里的头号失分，一次"扩充检索再问一遍"的重试就能砍掉三分之二；
而对答错题目的归因显示，**六成错题的答案其实已经在检索资料里**——瓶颈
在模型抄写而非检索，数字接地校验因此被用来定位可疑数字。

### 答案层 2.0：复杂题路由到 Agent 工具循环

一次检索的 top-5 装不下"两个年份""两个指标"的全部证据——这正是跨年题
（40%）与跨页多指标题（20%）失分的根因。把这类题路由到 Function Calling
工具循环、分轮取齐证据后再答，同一套 50 题复测（云端 DeepSeek-Flash）：

| 题型 | 直通管线 | Agentic 路由 | 增益 |
|---|---|---|---|
| 跨年对比（5 题） | 40% | **80%** | +40pp |
| 跨页多指标（10 题） | 20% | **50%** | +30pp |
| 事实题（30 题） | 50% | 56.7% | +6.7pp |
| **整体完整答案率（45 有答案题）** | 42.2% | **57.8%** | **+15.6pp** |
| 无答案题拒答正确率 | 100% | 100% | 持平 |

直通题行为一行未改（`answer_question` 向后兼容），检索层 hit@5 66% 零回退；
路由是零成本正则（≥2 个年份 / 对比词 / 多问号 / "分别是"句式），50 题里
23 题进 agent、27 题保持直通。结果文件：`results/agentic_cloud_answers.json`。

**这个提升是统计显著的，不是运气**：45 题配对样本中 7 次不一致全部是
新管线获胜（0 次反例），McNemar 精确检验 **p=0.016**；提升量 +15.6pp 的
bootstrap 95% 置信区间 **[+6.7pp, +26.7pp]**，不含 0。复现命令：

```bash
python scripts/stat_significance.py \
  --baseline results/final_e8_cloud_answers.json \
  --treatment results/agentic_cloud_answers.json
```

### 生成质量：忠实度评测（LLM-as-judge）

数字比对能判"标准答案里的数有没有出现"，判不了"答案里的每个论断是否
真有原文依据"。参考 RAGAS 的 faithfulness 口径，用 DeepSeek-Flash 当
判卷员，对照**作答时实际看到的检索原文**给每份答案打忠实度与相关性分
（1-5 分）并摘录无依据论点（脚本 `scripts/evaluate_faithfulness.py`）：

- 41 份非拒答答案：**忠实度均分 5.0 / 相关性均分 5.0，无依据论点 0 条**
- 判卷员经过对抗校验：喂编造数字的答案判 3 分并精确摘录该论点，喂
  只答一半的答案相关性判 3 分——不是盖橡皮章
- 全 5.0 与 E8 的归因互相印证：数字接地校验在源头修掉了"抄错数"，
  剩余失分是检索未送达与评测匹配口径，而非编造

结果文件：`results/agentic_cloud_faithfulness.json`。

### 口径与表格修复（2026-11-11，轴1/轴2）

- **轴1 默认合并口径**：证据层硬剔母公司报表块，确定性修好口径混淆题（id169），
  拒答 100% 与跨页/跨年零回退。
- **轴2 合计行保真**：修切块误删表格行病根 + 重建索引，合计 3 题（id175/191/219）
  由假拒答转正常作答。
- **折旧资产类别核对**：修 id190 误取使用权资产折旧，单题稳定 2/2 答对。

逐题明细与复跑命令见 [review/holdout_outcome.md](review/holdout_outcome.md)。

### 坐标级引用（2026-11-12，轴4）

- 引用从「页码」升级到「页面坐标」：答案里的每个指标数字定位到年报页面上的框，
  渲染整行横带高亮图（行首标签与数字同框），界面出处面板直接展示，把「信我」
  变成「你自己看」。
- 同页多处出现时按被引片段的行首标签消歧；无信号整组高亮并标记歧义，不猜。
- 130 条非拒答答案的 369 个指标数字：**90.2% 定位成功**（333/369）；22 处歧义整组
  高亮；36 处不猜不框（答案单位与页面声明无法互证、或数字不在出处页）。
- 纯附加层：不改检索与生成，留出 hit@5 77.33% 与 CI 门禁 86% 不变。

<div align="center">
<img src="docs/screenshots/citation_crop.png" width="720" alt="坐标级引用：答案数字被红框定位到年报原文页"/>
</div>

复现：`scripts/make_citation_crops.py`（零 API）；逐数字明细
`results/citation_crops.json`。

### 工程闭环（2026-11-12，阶段1–4）

- **阶段1 本地 Linux 部署**：WSL2 Ubuntu-24.04 原生 venv 一键起服务
  （`scripts/start_local_linux.sh`，与 docker/start.sh 同构），/health、/ready、
  /ask、网页四项真跑验收；不上公网。留痕见
  [docs/deploy_local_linux.md](docs/deploy_local_linux.md)。
- **阶段2 前后端分离前端**：`web/` 为 React + Vite + TypeScript 手搓界面，
  消费 FastAPI 的 SSE 流式问答与 `/cite_crop` 坐标高亮接口；出处卡片展开即见
  整行红框图。`npm run build` 后 FastAPI 单端口交付（根路径服务前端、API 优先）。
  前端 14 条 vitest、后端新增 6 条 pytest，全绿。
- **阶段3 公网预备护栏**：可选 Bearer 鉴权（`RAG_API_TOKEN`）与每 IP 每分钟
  限流（`RAG_RATE_LIMIT`，429 + Retry-After），不设则本地行为不变；
  并发压测 96 请求 / 16 并发 0 错误（p50 608ms / p95 2.8s，单 worker），
  明细 `results/load_test.json`。仍不上公网。
- **阶段4 数据自包含 + 零 sudo 守护**：首次启动 `scripts/prepare_data.py`
  自动备齐模型/PDF/解析文本（在线下载带重试，失败回落仓库种子，SHA256 校验），
  索引与表格增强页随仓库分发，克隆即可跑、不依赖 Windows 盘符号链接；
  `scripts/supervise.sh` 崩溃自动重启（kill -9 后秒级拉起复验通过）+
  Windows 启动项冷启动复验通过（WSL 用户 systemd 总线缺失，改监督进程路线，
  systemd 单元文件保留作真服务器备选）。17 条踩坑记录（现象/根因/处置/状态）
  见 [docs/deploy_local_linux.md](docs/deploy_local_linux.md)。
- **工程化补强（2026-12-18）**：模型与检索分别加并发闸门
  （`RAG_LLM_MAX_CONCURRENCY` 默认 4、`RAG_RETRIEVE_MAX_CONCURRENCY` 默认 2、
  `RAG_GATE_WAIT_SECONDS` 默认 3s），超限返回 429 或 SSE error；模型调用统一
  超时与有限重试（`RAG_LLM_TIMEOUT` 默认 60s、`RAG_LLM_MAX_RETRIES` 默认 1），
  整次问答总时限 `RAG_ASK_TIMEOUT` 默认 120s（超时 504）；流式断开时关闭上游
  生成器并释放闸门。18 条 pytest 用假慢模型与本地慢 HTTP 服务验证，不调真实 API。

### 留出集验证（2026-11-11）

86% 是在同一套 50 题上扫参得到的，会不会"考前知道考题"？为此造了
**150 题从未参与调参的冻结留出集**（90 事实 / 30 跨页 / 15 跨年 / 15 无答案）：
调参集用过的 32 个出处页全部排除，答案数字按原文 verbatim，程序校验
（数字须在所标页原文出现 + 查重 + 页级隔离）一次通过，SHA256 冻结
（`data/gold/holdout_manifest.json`），此后不在其上调整任何参数。

**检索层**（纯本地复跑生产管线，`scripts/eval_holdout.py`）：

| 题型 | 调参 50 题 | 留出 150 题 |
|---|---|---|
| 整体 hit@5 | 86.0% | **77.3%** |
| 事实题 | 90.0% | 83.3% |
| 跨页题 | 90.0% | 90.0% |
| 跨年题 | 80.0% | 80.0% |

86% 含约 9pp 调参溢价，可外推水平约 77%（有答案题 84.4%）；跨页/跨年
零回退，说明结构化检索改进是真实的。

> **口径桥接**：上文答案层各表（42.2%/57.8% 等）为**调参 50 题·旧口径**（把出处
> 引文里的数字也当必答数字）；本节 91.9% 为**留出 150 题·修正口径**（先剥出处再比）。
> 集合与口径都不同，差值不能直接归因于某一项改进；同口径对照见"调参集同口径 66.7%"。

**答案层**（150 题 DeepSeek-Flash 全跑通，0 错误）：

- **无答案题拒答正确率 100%（15/15）**，3 倍样本复现调参集 100%，零编造。
- 完整答案率：原始打分 67.4%，修正打分口径后 **91.9%**（124/135，重建索引 +
  折旧修复后最新复跑 `holdout_v3`；调参集同口径 66.7%）。修正的是 `gold_numbers`
  把出处引文里的表格数字/页码误当必答数字的偏差——对两套题同样重打，双口径并列，
  未单方面美化。
- 修正口径下仍错的 11 题：6 题检索未送达、2 题正文 vs 附注真歧义（决定不强修）、
  3 题生成端/跑间波动。**"合计"行假拒答（3 题）与折旧指标混淆（id190）已修复**；
  瓶颈仍在检索送达，不是生成端编造。逐题归因见
  [review/holdout_outcome.md](review/holdout_outcome.md)。

逐题明细 `results/holdout_retrieval.json`、`results/holdout_v2_answers.json`（重建后）、
`results/holdout_v3_answers.json`（折旧修复后）、`results/holdout_answer_rescore.json`；
完整报告与复现命令见
[review/holdout_outcome.md](review/holdout_outcome.md)。

## 仓库结构

```
src/          检索、问答、财报导入与计算、FastAPI、Streamlit 和 MCP 服务
web/          React 财报对比和问答界面，构建后的 dist/ 由 FastAPI 提供
scripts/      下载、建索引、评测（答案层/忠实度）、画图等一次性脚本
docker/       容器入口脚本（Dockerfile 与 docker-compose.yml 在根目录）
data/gold/    50 题黄金评测集 + 150 题冻结留出集（问题+标准答案+出处页码）
results/      全部评测结果 JSON（每个数字都出自这里）
report/       通俗中文技术报告（LaTeX 源码 + 图表）
docs/         界面截图
```

> 前后端**同仓不分裂**（monorepo）：`web/` 前端与 `src/` 后端靠 HTTP 接口通信、
> 各自独立构建——「前后端分离」指代码解耦，不等于分两个仓库。

## 技术报告

完整的项目报告（含实验设计、badcase 逐例分析、经验教训）见
`report/report.tex`，用 [tectonic](https://tectonic-typesetting.github.io/) 编译：

```bash
tectonic -o report/_build report/report.tex
```

## 边界与免责声明

<details>
<summary>点击展开</summary>

本项目数据来自[巨潮资讯网](http://www.cninfo.com.cn)依法公开披露的上市公司
年度报告和半年度报告，**仅用于学习和技术研究，不构成任何投资建议**。本项目与贵州茅台酒
股份有限公司无任何关联；相关商标归其权利人所有。请勿将本仓库中的语料处理
方式用于未经授权的商业场景。

</details>

## License

[MIT](LICENSE)
