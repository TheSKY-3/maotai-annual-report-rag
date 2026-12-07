export interface Source {
  year: number
  page: number
  score?: number
  snippet?: string
  direct?: boolean
  company_code?: string
  report_url?: string | null
  highlight_url?: string | null
  report_type?: 'interim' | null
  public_source_url?: string | null
}

export interface Step {
  tool: string
  args: Record<string, unknown>
  n_hits: number
}

/** 查证记录的一条：流式阶段只有后端给的文字，答完才有结构化 step。 */
export interface TraceItem {
  label: string
  step?: Step
}

export interface AskMeta {
  question: string
  answer: string
  refused: boolean
  sources: Source[]
  citations: string[]
  route: string
  model: string
  latency_ms?: number
  cost_cny?: number | null
  steps?: Step[]
  followups?: string[]
  comparison?: PeerComparison | null
  chart_comparison?: PeerComparison | null
}

export type StreamEvent =
  | { event: 'status'; data: { label: string } }
  | { event: 'delta'; data: { text: string } }
  | { event: 'replace'; data: { text: string } }
  | { event: 'done'; data: { meta: AskMeta } }
  | { event: 'error'; data: { message: string } }

/** 把 SSE 字节流缓冲切成完整事件；不完整尾部留在 rest 里等下一块。 */
export function parseSSE(buffer: string): { events: StreamEvent[]; rest: string } {
  const events: StreamEvent[] = []
  let rest = buffer
  let idx: number
  while ((idx = rest.indexOf('\n\n')) >= 0) {
    const block = rest.slice(0, idx)
    rest = rest.slice(idx + 2)
    let ev = 'message'
    let data = ''
    for (const line of block.split('\n')) {
      if (line.startsWith('event:')) ev = line.slice(6).trim()
      else if (line.startsWith('data:')) data += line.slice(5).trim()
    }
    if (!data) continue
    events.push({ event: ev, data: JSON.parse(data) } as StreamEvent)
  }
  return { events, rest }
}

export type ModelBackend = 'cloud' | 'ollama' | 'mimo'

export interface AskOpts {
  year?: number
  api_key?: string
  agent?: boolean
  history?: { role: string; content: string }[]
  backend?: ModelBackend
  conversation_id?: string
}

export async function streamAsk(
  question: string,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
  opts?: AskOpts,
): Promise<void> {
  const resp = await fetch('/ask/stream', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, ...opts }),
    signal,
  })
  if (!resp.ok || !resp.body) throw new Error(`HTTP ${resp.status}`)
  const reader = resp.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buf = (buf + decoder.decode(value, { stream: true })).replace(/\r\n/g, '\n')
    const { events, rest } = parseSSE(buf)
    buf = rest
    for (const e of events) onEvent(e)
  }
}

export function cropUrl(year: number, page: number, numbers: string[], companyCode?: string): string {
  const params = new URLSearchParams({ year: String(year), page: String(page) })
  if (companyCode === '000858') params.set('company_code', companyCode)
  numbers.slice(0, 40).forEach(number => params.append('number', number))
  return '/cite_crop?' + params
}

const fmtArg = (v: unknown) => (Array.isArray(v) ? `[${v.join(', ')}]` : String(v))

/** 与后端 agent status 同格式：调用 tool（k: v、…），取回 N 个片段。 */
export function stepLabel(s: Step): string {
  if (s.tool === 'plot_metric' && s.n_hits > 0) {
    const type = s.args.chart_type === 'line' ? '折线图' : '柱状图'
    return `绘制${type}（${s.args.metric}）`
  }
  const args = Object.entries(s.args).map(([k, v]) => `${k}: ${fmtArg(v)}`).join('、')
  return `调用 ${s.tool}（${args}），取回 ${s.n_hits} 个片段`
}

const LIST_MARK_RE = /^[ \t]*\d{1,2}[.、)][ \t]+/gm
const NUM_RE = /(?<![\d.])[−-]?(?:\d{1,3}(?:[,，]\d{3})+|\d+)(?:\.\d+)?(?:[ \t]*(?:万亿元|亿元|百万元|千万元|千元|万元|元|亿|万|千|%|％))?/g

function citesPage(citation: string, source: Source) {
  const reports = [...citation.matchAll(/(贵州茅台|茅台|五粮液)?\s*(20\d{2})\s*年(?:年)?报/g)]
  return reports.some((match, index) => {
    const [, company, year] = match
    const code = company === '五粮液' ? '000858' : company ? '600519' : null
    if (Number(year) !== source.year || (code && source.company_code && code !== source.company_code)) return false
    const pages = citation.slice(match.index + match[0].length, reports[index + 1]?.index)
    return [...pages.matchAll(/[Pp]\s*(\d+)|第\s*(\d+)\s*页/g)]
      .some(page => Number(page[1] ?? page[2]) === source.page)
  })
}

/** 只把引用该页的报表数字送去定位。计算结果、约数、年份和页码不作为定位目标。 */
export function answerNumbers(answer: string, source?: Source): string[] {
  const segments = splitCitations(answer)
  const cited = segments.some(segment => segment.type === 'cite')
  const chunks = segments.filter((segment, index) => segment.type === 'text' &&
    (!source || !cited || (segments[index + 1]?.type === 'cite' && citesPage(segments[index + 1].value, source))))
  const body = chunks.map(segment => segment.value).join('\n').replace(LIST_MARK_RE, '')
  const seen = new Set<string>()
  for (const m of body.matchAll(NUM_RE)) {
    const raw = m[0].replace(/^−/, '-')
    if (/^20\d{2}$/.test(raw)) continue
    const before = body.slice(Math.max(0, m.index - 10), m.index)
    if (/(?:约|大约|近|[Pp]|第)[ \t]*$/.test(before)) continue
    const end = m.index + m[0].length
    const tail = body.slice(end, end + 40).split(/[\d\n。；]/)[0]
    if (/计算得出|计算所得/.test(tail)) continue
    // A change computed from two reported amounts is not a reported figure.
    const clause = body.slice(end).split(/[\n。；]/)[0]
    if (/(?:减少|增加|相差|差额|减少额|增加额)(?:了|为)?[：:\s*]*$/.test(before)
      && /^[\s*]*[（(]\s*约/.test(clause) && /计算得出|计算所得/.test(clause)) continue
    seen.add(raw)
  }
  return [...seen]
}

export const YEARS = [2022, 2023, 2024, 2025]

interface ReportPage {
  year: number
  page: number
  source_url: string
}

interface ReportAmount extends ReportPage {
  amount_yuan: string
  public_source_url?: string
}

export interface ComparisonExportRow {
  company_name: string
  metric: string
  yoy_pct: string | null
  cells: { amount_yuan: string; public_source_url?: string }[]
}

export interface PeerComparison {
  years: number[]
  period?: 'interim' | null
  chart_type?: 'bar' | 'line' | null
  disclosures?: {
    company_code: string
    page: number
    text: string
    report_url: string
    public_source_url: string
  }[] | null
  rows: (Omit<ComparisonExportRow, 'cells'> & {
    report_id?: string | null
    company_code: string
    cells: { year: number; page: number; amount_yuan: string; public_source_url: string }[]
  })[]
  conclusion: string
}

export interface RevenueComparisonData {
  years: number[]
  rows: {
    company_code: string
    company_name: string
    yoy_pct: string
    revenue: ReportAmount[]
    operating_cash_flow?: ReportAmount[]
    cash_flow_yoy_pct?: string
    sales_receipts?: ReportAmount[]
    sales_receipts_yoy_pct?: string
    cash_flow_note?: ReportPage & { kind: 'company_explanation' | 'reported_figures'; text: string }
    cash_flow_breakdown?: {
      items: (ReportPage & { label: string; impact_yuan: string })[]
      other_yuan: string
      total_yuan: string
    } | null
  }[]
}

export async function fetchRevenueComparison(signal: AbortSignal): Promise<RevenueComparisonData> {
  const response = await fetch('/compare/revenue', { signal })
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return response.json()
}

export interface ReadyInfo {
  status: string
  years: number[]
  model: string
  backend: string
  api_key_configured: boolean
  mimo_api_key_configured?: boolean
}

/** 就绪探活：失败返回 null，不阻塞界面。 */
export async function fetchReady(): Promise<ReadyInfo | null> {
  try {
    const resp = await fetch('/ready')
    return resp.ok ? await resp.json() : null
  } catch {
    return null
  }
}

/** 非流式问答（对比模式两列各调一次）。 */
export async function askOnce(
  question: string,
  opts?: AskOpts,
  signal?: AbortSignal,
): Promise<AskMeta> {
  const resp = await fetch('/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, ...opts }),
    signal,
  })
  if (!resp.ok) throw new Error(`HTTP ${resp.status}`)
  return resp.json()
}

export type AnswerSegment = { type: 'text' | 'cite'; value: string }

const CITE_TAG_RE = /\[来源[:：]\s*([^\]]+)\]/g

/** 把答案切成文本段与出处段（与 Streamlit fmt_answer 同一正则）。 */
export function splitCitations(text: string): AnswerSegment[] {
  const out: AnswerSegment[] = []
  let last = 0
  for (const m of text.matchAll(CITE_TAG_RE)) {
    const i = m.index ?? 0
    if (i > last) out.push({ type: 'text', value: text.slice(last, i) })
    out.push({ type: 'cite', value: m[1] })
    last = i + m[0].length
  }
  if (last < text.length) out.push({ type: 'text', value: text.slice(last) })
  return out
}

export interface ConversationSummary {
  id: string
  title: string
  created_at: number
  updated_at: number
}

export interface StoredMessage {
  role: 'user' | 'assistant'
  content: string
  meta: Record<string, unknown>
  created_at: number
}

const JSON_HEADERS = { 'Content-Type': 'application/json' }

export interface InterimReport {
  id: string
  company_code: string
  company_name: string
  year: number
  source_url: string
}

export async function listInterimReports(signal: AbortSignal): Promise<InterimReport[]> {
  const resp = await fetch('/reports/interim', { signal })
  if (!resp.ok) throw new Error('暂时无法加载已导入的中报。')
  const reports = await resp.json()
  if (!Array.isArray(reports)) throw new Error('中报列表格式不正确。')
  return reports
}

export async function importInterimReport(url: string): Promise<InterimReport> {
  const resp = await fetch('/reports/interim', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ url }),
  })
  if (!resp.ok) {
    const body = await resp.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : '导入失败，请检查链接后重试。')
  }
  return resp.json()
}

export type FollowupMetric = 'sales_cash' | 'operating_cash_flow'
export type FollowupAction = 'review_forecast' | 'monitor' | 'close'
export type ReviewModelSettings = Pick<AskOpts, 'backend' | 'api_key'>

export interface FollowupCitation {
  page: number
  report_url: string
  public_source_url: string
}

export interface FollowupEvidence extends FollowupCitation {
  report_id: string
  current_yuan: string
  previous_yuan: string
  yoy_pct: string | null
}

export interface FollowupDecision {
  report_id: string
  action: FollowupAction
  reason: string
  saved_at: string
  evidence_url: string
}

export interface FollowupAdvice {
  report_id: string
  action: FollowupAction | null
  reason: string
  next_step: string
  reassess_when: string
  evidence: (FollowupCitation & { id: string; label: string })[]
  quarter_delta: Pick<FollowupEvidence, 'current_yuan' | 'previous_yuan' | 'yoy_pct'>
}

export interface CashFlowFollowup {
  id: string
  company_code: string
  company_name: string
  year: number
  metric: FollowupMetric
  question: string
  baseline: FollowupEvidence
  latest: FollowupEvidence | null
  disclosure: (FollowupCitation & { text: string }) | null
  status: 'awaiting_report' | 'awaiting_decision' | 'reviewed'
  decisions: FollowupDecision[]
}

const FOLLOWUP_ROOT = '/reports/followups'

async function followupRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(FOLLOWUP_ROOT + path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : '暂时无法更新跟踪事项，请重试。')
  }
  return response.json()
}

export function listCashFlowFollowups(signal?: AbortSignal): Promise<CashFlowFollowup[]> {
  return followupRequest('', { signal })
}

export function createCashFlowFollowup(reportId: string, metric: FollowupMetric, question: string): Promise<CashFlowFollowup> {
  return followupRequest('', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ report_id: reportId, metric, question }),
  })
}

export function importQuarterlyReport(url: string): Promise<InterimReport> {
  return followupRequest('/quarterly', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ url }),
  })
}

export function saveCashFlowDecision(itemId: string, reportId: string, action: FollowupAction, reason: string): Promise<CashFlowFollowup> {
  return followupRequest('/' + encodeURIComponent(itemId) + '/decision', {
    method: 'PUT', headers: JSON_HEADERS, body: JSON.stringify({ report_id: reportId, action, reason }),
  })
}

export function generateCashFlowAdvice(itemId: string, reportId: string, settings: ReviewModelSettings): Promise<FollowupAdvice> {
  return followupRequest('/' + encodeURIComponent(itemId) + '/advice', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ report_id: reportId, ...settings }),
  })
}

export type ForecastMetric = 'revenue' | 'net_profit'
export type ForecastAction = 'maintain' | 'revise' | 'investigate'

export interface ForecastInput {
  company_code: '600519' | '000858'
  year: 2025 | 2026
  metric: ForecastMetric
  target_yuan: string
  source: string
  forecast_date: string
  assumptions: string
}

export interface ForecastReview {
  report_id: string
  actual_yuan: string
  prior_ytd_yuan: string
  prior_annual_yuan: string
  prior_q4_yuan: string
  required_q4_yuan: string
  required_q4_yoy_pct: string | null
  flat_annual_yuan: string
  flat_gap_yuan: string
  latest_source: FollowupCitation
  annual_source: FollowupCitation
  annual_revision?: FollowupCitation & { text: string }
  suggestion: string
  next_step: string
}

export interface ForecastDecisionInput {
  report_id: string
  action: ForecastAction
  revised_yuan: string | null
  reason: string
}

export interface ForecastDecision extends ForecastDecisionInput {
  saved_at: string
  review: ForecastReview
}

export interface ForecastItem extends ForecastInput {
  id: string
  company_name: string
  review: ForecastReview | null
  evidence_error: string | null
  decisions: ForecastDecision[]
}

async function forecastRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch('/reports/forecasts' + path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    throw new Error(typeof body?.detail === 'string' ? body.detail : '暂时无法更新盈利预测，请重试。')
  }
  return response.json()
}

export async function listForecasts(signal?: AbortSignal): Promise<ForecastItem[]> {
  const items = await forecastRequest<ForecastItem[]>('', { signal })
  if (!Array.isArray(items)) throw new Error('盈利预测列表格式不正确。')
  return items
}

export function createForecast(data: ForecastInput): Promise<ForecastItem> {
  return forecastRequest('', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(data) })
}

export function previewForecast(data: Pick<ForecastInput, 'company_code' | 'year' | 'metric' | 'target_yuan'>) {
  return forecastRequest<ForecastReview>('/preview', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(data),
  })
}

export function saveForecastDecision(id: string, data: ForecastDecisionInput): Promise<ForecastItem> {
  return forecastRequest('/' + encodeURIComponent(id) + '/decision', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(data),
  })
}

/** P1 会话持久化客户端；cookie 同源自动带，失败由调用方兜底。 */
export async function listConversations(): Promise<ConversationSummary[]> {
  const r = await fetch('/conversations')
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return (await r.json()).conversations
}

export async function createConversation(title = ''): Promise<string> {
  const r = await fetch('/conversations', {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ title }),
  })
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return (await r.json()).id
}

export async function getConversation(id: string): Promise<StoredMessage[]> {
  const r = await fetch(`/conversations/${id}`)
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
  return (await r.json()).messages
}

export async function saveResearchExchange(id: string, question: string, answer: string, research: object) {
  const response = await fetch(`/conversations/${encodeURIComponent(id)}/research`, {
    method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ question, answer, research }),
  })
  if (!response.ok) throw new Error('分析已完成，暂时无法保存到对话历史。')
}

export async function deleteConversation(id: string): Promise<void> {
  const r = await fetch(`/conversations/${id}`, { method: 'DELETE' })
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
}

export async function renameConversation(id: string, title: string): Promise<void> {
  const r = await fetch(`/conversations/${id}`, {
    method: 'PATCH', headers: JSON_HEADERS, body: JSON.stringify({ title }),
  })
  if (!r.ok) throw new Error(`HTTP ${r.status}`)
}
export type ScenarioName = 'bear' | 'base' | 'bull'
export interface ScenarioEvidence extends FollowupCitation {
  id: string
  label: string
  quote?: string
}
export interface ScenarioBaseline {
  company_code: ForecastInput['company_code']
  company_name: string
  year: ForecastInput['year']
  report_id: string
  actual_revenue_yuan: string
  actual_profit_yuan: string
  prior_q4_revenue_yuan: string
  prior_q4_profit_yuan: string
  prior_q4_margin_pct: string | null
  shares: string | null
  sources: ScenarioEvidence[]
  annual_revision?: FollowupCitation & { text: string }
}
export interface ScenarioAssumption {
  name: ScenarioName
  volume_pct: string
  price_pct: string
  margin_pct: string
  pe: string
  rationale: string
}
export interface ScenarioInputs {
  company_code: ForecastInput['company_code']
  year: ForecastInput['year']
  report_id: string
  shares: string
  share_source: string
  market_price: string | null
  market_date: string | null
  market_source: string | null
  target_profit_yuan: string | null
  target_revenue_yuan: string | null
  forecast_source: string | null
  scenarios: ScenarioAssumption[]
}
export interface ScenarioRow {
  name: ScenarioName
  q4_revenue_yuan: string
  q4_profit_yuan: string
  annual_revenue_yuan: string
  annual_profit_yuan: string
  eps_yuan: string
  valuation_yuan: string | null
  upside_pct: string | null
  profit_gap_yuan: string | null
  revenue_gap_yuan: string | null
}
export interface ScenarioResult {
  baseline: ScenarioBaseline
  inputs: ScenarioInputs
  rows: ScenarioRow[]
  notes: string[]
  range: { low_yuan: string | null; high_yuan: string | null }
}
export interface ScenarioAdvice {
  analysis: {
    summary: string
    assumption_checks: { claim: string; evidence_ids: string[] }[]
    risks: string[]
    next_steps: string[]
  }
  evidence: (ScenarioEvidence & { quote: string })[]
}

async function scenarioRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch('/reports/scenarios' + path, options)
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = body?.detail
    const message = typeof detail === 'string' ? detail : Array.isArray(detail)
      ? detail.map((issue: { msg?: string }) => issue.msg || '').filter(Boolean).join('；') : ''
    throw new Error(message || '情景测算暂不可用，请重试。')
  }
  return response.json()
}
export function fetchScenarioBaseline(company: ForecastInput['company_code'], year: ForecastInput['year'], signal?: AbortSignal) {
  return scenarioRequest<ScenarioBaseline>(`/baseline?company_code=${company}&year=${year}`, { signal })
}
export function calculateScenario(inputs: ScenarioInputs) {
  return scenarioRequest<ScenarioResult>('/calculate', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify(inputs) })
}
export function generateScenarioAdvice(inputs: ScenarioInputs, settings: ReviewModelSettings) {
  return scenarioRequest<ScenarioAdvice>('/advice', { method: 'POST', headers: JSON_HEADERS, body: JSON.stringify({ ...inputs, ...settings }) })
}
