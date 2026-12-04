import type { ScenarioAdvice, ScenarioAssumption, ScenarioName, ScenarioResult, ScenarioRow } from '../api'
import { escapeHtml, formatAnswerHtml } from '../answerFormatting'
import reportPalette from '../reportPalette.css?raw'

export const SCENARIO_LABELS: Record<ScenarioName, string> = { bear: '悲观', base: '基准', bull: '乐观' }
export const DEMO_SCENARIOS: ScenarioAssumption[] = [
  { name: 'bear', volume_pct: '-10', price_pct: '-5', margin_pct: '15', pe: '15', rationale: '示例：动销延续承压，价格及利润率下行。' },
  { name: 'base', volume_pct: '0', price_pct: '0', margin_pct: '20', pe: '20', rationale: '示例：销量及单价与上年同期持平。' },
  { name: 'bull', volume_pct: '10', price_pct: '5', margin_pct: '25', pe: '25', rationale: '示例：动销改善，价格及利润率回升。' },
]
export const ASSUMPTION_FIELDS = [
  ['volume_pct', '销量同比（%）'], ['price_pct', '售价同比（%）'], ['margin_pct', '四季度归母净利率（%）'], ['pe', '市盈率（倍）'],
] as const
export const SCENARIO_FORMULA = '四季度营收 = 上年同期营收 × (1 + 销量同比) × (1 + 价格同比)，四季度归母净利润 = 四季度营收 × 四季度归母净利率。全年 EPS = 全年归母净利润 ÷ 股本，每股估值 = EPS × PE。'

// Move decimal point by eight places without using a floating-point number.
export function yuanToBillions(yuan: string) {
  const negative = yuan.startsWith('-')
  const [whole, fraction = ''] = yuan.replace(/^[+-]/, '').split('.')
  const padded = whole.padStart(9, '0')
  const decimals = (padded.slice(-8) + fraction).replace(/0+$/, '')
  return (negative ? '-' : '') + padded.slice(0, -8) + (decimals ? '.' + decimals : '')
}
export function billionsToYuan(value: string): string | null {
  const parts = /^(-?)(\d+)(?:\.(\d{1,10}))?$/.exec(value.trim())
  if (!parts) return null
  const cents = BigInt(parts[2] + (parts[3] ?? '').padEnd(10, '0'))
  const fraction = cents % 100n
  return (parts[1] && cents ? '-' : '') + (cents / 100n).toString() + (fraction ? '.' + fraction.toString().padStart(2, '0') : '')
}
export function displayAmount(value: string | null) {
  if (value === null) return '—'
  const [whole, fraction = ''] = yuanToBillions(value).replace(/^-/, '').split('.')
  const hundredths = BigInt(whole + fraction.padEnd(3, '0').slice(0, 2))
  const rounded = hundredths + (Number(fraction[2] ?? 0) >= 5 ? 1n : 0n)
  const sign = value.startsWith('-') && rounded ? '-' : ''
  return sign + (rounded / 100n).toLocaleString('zh-CN') + '.' + String(rounded % 100n).padStart(2, '0')
}
export function displayPercent(value: string | null) {
  return value === null ? '—' : (Number(value) > 0 ? '+' : '') + displayPrice(value) + '%'
}
export function displayPrice(value: string | null) {
  if (value === null) return '—'
  const [whole, fraction = ''] = value.split('.')
  return whole + '.' + fraction.replace(/0+$/, '').padEnd(2, '0')
}
export function safeScenarioUrl(value: string | null | undefined, local = true) {
  if (!value) return undefined
  if (local && value.startsWith('/') && !value.startsWith('//') && !value.includes('\\')
      && [...value].every(char => char.charCodeAt(0) >= 32)) return value
  try {
    const url = new URL(value)
    if (url.protocol === 'https:' && !url.username && !url.password) return url.href
  } catch { /* omit invalid links */ }
  return undefined
}

export function resultColumns(result: ScenarioResult) {
  const columns: { title: string; value: (row: ScenarioRow) => string }[] = [
    { title: '四季度营收（亿元）', value: row => displayAmount(row.q4_revenue_yuan) },
    { title: '四季度归母净利润（亿元）', value: row => displayAmount(row.q4_profit_yuan) },
    { title: '全年营收（亿元）', value: row => displayAmount(row.annual_revenue_yuan) },
    { title: '全年归母净利润（亿元）', value: row => displayAmount(row.annual_profit_yuan) },
    { title: 'EPS（元/股）', value: row => displayPrice(row.eps_yuan) },
    { title: 'PE 估值（元/股）', value: row => displayPrice(row.valuation_yuan) },
  ]
  if (result.inputs.market_price) columns.push({ title: '相对参考价变化', value: row => displayPercent(row.upside_pct) })
  if (result.inputs.target_profit_yuan) columns.push({ title: '与原归母净利润预测差额（亿元）', value: row => displayAmount(row.profit_gap_yuan) })
  if (result.inputs.target_revenue_yuan) columns.push({ title: '与原营收预测差额（亿元）', value: row => displayAmount(row.revenue_gap_yuan) })
  return columns
}

// The API returns six fixed calculation notes, followed by scenario-specific conclusions.
export function splitScenarioNotes(notes: string[]) {
  return { methodology: notes.slice(0, 6), conclusions: notes.slice(6) }
}

const cells = (values: unknown[]) => values.map(value => `<td>${escapeHtml(value)}</td>`).join('')
const headingCells = (values: unknown[]) => values.map(value => `<th scope="col">${escapeHtml(value)}</th>`).join('')
const bullets = (values: string[]) => `<ul>${values.map(value => `<li>${formatAnswerHtml(value)}</li>`).join('')}</ul>`

function reportLink(url: string, label: string) {
  const publicUrl = safeScenarioUrl(url, false)
  return publicUrl ? `<a href="${escapeHtml(publicUrl)}" rel="noopener noreferrer">${escapeHtml(label)}</a>` : escapeHtml(label)
}

export function scenarioReportHtml(result: ScenarioResult, advice: ScenarioAdvice | null) {
  const { baseline, inputs, notes, range } = result
  const title = `${baseline.company_name} ${baseline.year} 年情景与估值`
  const columns = resultColumns(result)
  const { methodology, conclusions } = splitScenarioNotes(notes)
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${escapeHtml(title)}</title><style>
  ${reportPalette}
  body{font:14px/1.65 system-ui,sans-serif;background:var(--paper);color:var(--text);max-width:1050px;margin:30px auto;padding:0 20px}h1{font:700 28px/1.4 var(--heading-font)}h2{font:700 18px/1.4 var(--heading-font);border-bottom:1px solid var(--line);padding-bottom:4px;color:var(--accent);margin-top:25px}table{border-collapse:collapse;width:100%;font-size:12px;background:var(--card)}th,td{padding:7px;border:1px solid var(--line);text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:var(--wash)}p,li{overflow-wrap:anywhere}a,strong{color:var(--accent)}small{color:var(--muted)}@media print{body{margin:0;padding:0;background:white}h2{break-after:avoid}tr{break-inside:avoid}a{color:inherit}table{font-size:10px}}</style></head><body>
  <h1>${escapeHtml(title)}</h1><p>按已披露三季报及示例假设测算（假设可由研究者编辑）。仅供研究。</p>
  <h2>财报基线</h2><p>前三季度营收 ${escapeHtml(displayAmount(baseline.actual_revenue_yuan))} 亿元，归母净利润 ${escapeHtml(displayAmount(baseline.actual_profit_yuan))} 亿元。上年四季度营收 ${escapeHtml(displayAmount(baseline.prior_q4_revenue_yuan))} 亿元，归母净利润 ${escapeHtml(displayAmount(baseline.prior_q4_profit_yuan))} 亿元，归母净利率 ${escapeHtml(baseline.prior_q4_margin_pct ?? '—')}%。</p>
  ${baseline.annual_revision ? `<p>${escapeHtml(baseline.annual_revision.text)} · ${reportLink(baseline.annual_revision.public_source_url, '上年年报 P' + baseline.annual_revision.page)}</p>` : ''}
  <ul>${baseline.sources.map(source => `<li>${reportLink(source.public_source_url, `${source.label} P${source.page}`)}</li>`).join('')}</ul>
  <h2>估值输入及来源</h2><p>股本 ${escapeHtml(inputs.shares)} 股。来源 ${escapeHtml(inputs.share_source)}</p>
  ${inputs.market_price ? `<p>参考价 ${escapeHtml(inputs.market_price)} 元/股，日期 ${escapeHtml(inputs.market_date)}，来源 ${escapeHtml(inputs.market_source)}</p>` : '<p>未填写市场参考价。</p>'}
  ${inputs.target_profit_yuan || inputs.target_revenue_yuan ? `<p>${inputs.target_profit_yuan ? `原全年归母净利润预测 ${escapeHtml(yuanToBillions(inputs.target_profit_yuan))} 亿元。` : ''}${inputs.target_revenue_yuan ? `原全年营收预测 ${escapeHtml(yuanToBillions(inputs.target_revenue_yuan))} 亿元。` : ''}来源 ${escapeHtml(inputs.forecast_source)}</p>` : ''}
  <h2>三种情景假设</h2><p>${escapeHtml(SCENARIO_FORMULA)}</p><table><thead><tr>${headingCells(['情景', '销量同比%', '价格同比%', '归母净利率%', 'PE（倍）', '依据'])}</tr></thead><tbody>${inputs.scenarios.map(assumption => `<tr>${cells([SCENARIO_LABELS[assumption.name], assumption.volume_pct, assumption.price_pct, assumption.margin_pct, assumption.pe, assumption.rationale])}</tr>`).join('')}</tbody></table>
  <h2>情景估值结果</h2><p>估值区间 ${escapeHtml(displayPrice(range.low_yuan))} 至 ${escapeHtml(displayPrice(range.high_yuan))} 元/股。</p><table><thead><tr>${headingCells(['情景', ...columns.map(column => column.title)])}</tr></thead><tbody>${result.rows.map(row => `<tr>${cells([SCENARIO_LABELS[row.name], ...columns.map(column => column.value(row))])}</tr>`).join('')}</tbody></table>${conclusions.length ? '<h3>测算结论</h3>' + bullets(conclusions) : ''}<h3>计算口径</h3>${bullets(methodology)}
  ${advice ? `<h2>模型证据分析</h2><p>${formatAnswerHtml(advice.analysis.summary)}</p><h3>假设核查</h3>${bullets(advice.analysis.assumption_checks.map(check => `${check.claim}（${check.evidence_ids.join('、')}）`))}<h3>风险</h3>${bullets(advice.analysis.risks)}<h3>后续核查</h3>${bullets(advice.analysis.next_steps)}<h3>证据原文</h3><ul>${advice.evidence.map(evidence => `<li>${reportLink(evidence.public_source_url, `${evidence.id} ${evidence.label} P${evidence.page}`)}<br>${escapeHtml(evidence.quote)}</li>`).join('')}</ul>` : ''}
  <small>基于报告及研究假设的估值测算，非投资建议。</small></body></html>`
}

export function downloadScenarioReport(result: ScenarioResult, advice: ScenarioAdvice | null) {
  const blob = new Blob([scenarioReportHtml(result, advice)], { type: 'text/html;charset=utf-8' })
  const url = URL.createObjectURL(blob)
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = `${result.baseline.company_code}-${result.baseline.year}-scenario.html`
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
}
