import type { CashFlowFollowup, FollowupAdvice, FollowupDecision, FollowupEvidence } from './api'
import reportPalette from './reportPalette.css?raw'

export const METRICS = {
  sales_cash: '销售收款',
  operating_cash_flow: '经营现金流净额',
}
export const ACTIONS = {
  review_forecast: '重审预测',
  monitor: '继续跟踪',
  close: '结束跟踪',
}
const amountFormat = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export function amount(value: string) {
  return amountFormat.format(Number(value) / 100_000_000)
}

export function rate(evidence: Pick<FollowupEvidence, 'yoy_pct'>) {
  return evidence.yoy_pct === null ? '—' : evidence.yoy_pct + '%'
}

function text(value: string) {
  return value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;').replaceAll("'", '&#39;')
}

function sourceLink(publicUrl: string, label: string) {
  try {
    const url = new URL(publicUrl)
    if (url.protocol === 'https:' && !url.username && !url.password) {
      return `<a href="${text(url.href)}" target="_blank" rel="noopener noreferrer">${text(label)}</a>`
    }
  } catch {
    // An invalid or missing source stays visible as a page label.
  }
  return text(label)
}

function evidenceRow(period: string, evidence: FollowupEvidence, label: string) {
  return `<tr><th scope="row">${period}</th><td>${amount(evidence.current_yuan)}</td>
    <td>${amount(evidence.previous_yuan)}</td><td>${text(rate(evidence))}</td>
    <td>${sourceLink(evidence.public_source_url, label + ' P' + evidence.page)}</td></tr>`
}

export function cashFlowReportHtml(
  item: CashFlowFollowup,
  latest: FollowupEvidence,
  draft: FollowupAdvice | null,
  decision?: FollowupDecision,
) {
  const currentDraft = draft?.report_id === latest.report_id ? draft : null
  const currentDecision = decision?.report_id === latest.report_id ? decision : undefined
  const status = currentDecision ? '负责人决定' : currentDraft ? '建议草稿 · 待复核' : '待复核'
  const action = currentDecision?.action ?? currentDraft?.action
  const headline = action ? ACTIONS[action] : currentDraft ? '证据不足' : '待形成建议'
  const reason = currentDecision?.reason ?? currentDraft?.reason
  const title = item.company_name + ' ' + item.year + ' 年' + METRICS[item.metric] + '复核'
  const quarter = currentDecision ? undefined : currentDraft?.quarter_delta
  const disclosure = item.disclosure
  const previousNonPositive = [item.baseline, latest, quarter].some(
    evidence => evidence && Number(evidence.previous_yuan) <= 0,
  )

  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>${text(title)}</title>
<style>
${reportPalette}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--text);font:14px/1.65 Inter,"Microsoft YaHei",system-ui,sans-serif}
main{max-width:760px;margin:24px auto;padding:34px;background:var(--card);border-top:3px solid var(--text)}
header{padding-bottom:16px;border-bottom:1px solid var(--line)}
h1,h2,p{margin:0}
h1{margin:4px 0;font-family:var(--heading-font);font-size:clamp(23px,5vw,33px);line-height:1.22}
h2{font-size:17px;margin-bottom:6px}
section{margin-top:19px}
.status{font-size:13px;font-weight:700;color:var(--text)}
.question,.note{color:var(--muted);font-size:13px}
.summary{background:var(--wash);border-left:3px solid var(--line);padding:13px 16px}
.summary p,dd{white-space:pre-wrap;overflow-wrap:anywhere}
.table{overflow:auto}
table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}
th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--line);white-space:nowrap}
:is(th,td):nth-child(n+2):nth-child(-n+4){text-align:right}
thead{background:var(--paper);border-top:2px solid var(--text)}
a{color:var(--accent);text-underline-offset:3px}
.note{margin-top:6px}
dl{margin:0;display:grid;gap:6px}
dt{font-weight:700} dd{margin:0}
@media(max-width:600px){main{margin:0;padding:18px}th,td{padding:5px}}
@media print{@page{size:A4;margin:14mm}body,main{background:white}main{margin:0;max-width:none;padding:0;border:0}section{break-inside:avoid}}
</style>
</head>
<body><main>
<header><p class="status">${status}</p><h1>${text(title)}</h1>
<p class="question">${text(item.question)}</p></header>
<section class="summary"><h2>${headline}</h2>${reason ? `<p>${text(reason)}</p>` : ''}</section>
<section><h2>财报依据</h2>
<div class="table"><table aria-label="现金流对照（亿元）">
<thead><tr><th scope="col">期间</th><th scope="col">本期（亿元）</th><th scope="col">上年同期（亿元）</th>
<th scope="col">同比</th><th scope="col">公开原文</th></tr></thead>
<tbody>
${evidenceRow('上半年累计', item.baseline, '中报')}
${evidenceRow('前三季度累计', latest, '三季报')}
${quarter ? `<tr><th scope="row">三季度单季推算</th><td>${amount(quarter.current_yuan)}</td>
<td>${amount(quarter.previous_yuan)}</td><td>${text(rate(quarter))}</td><td>见两期报表</td></tr>` : ''}
</tbody></table></div>
${quarter ? '<p class="note">按两期累计金额相减推算单季，使用前需核对报表口径。</p>' : ''}
${previousNonPositive ? '<p class="note">上年同期为负时以其绝对值为分母，为零时同比显示为「—」。</p>' : ''}
${disclosure ? `<p class="note">公司对经营现金流净额的说明
${sourceLink(disclosure.public_source_url, '三季报 P' + disclosure.page)}</p>` : ''}
</section>
${!currentDecision && currentDraft ? `<section><h2>核查方案</h2>
<dl><div><dt>下一步核查</dt><dd>${text(currentDraft.next_step)}</dd></div>
<div><dt>何时重审</dt><dd>${text(currentDraft.reassess_when)}</dd></div></dl></section>` : ''}
</main></body></html>`
}

export function downloadCashFlowReport(html: string, filename: string) {
  const url = URL.createObjectURL(new Blob([html], { type: 'text/html;charset=utf-8' }))
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
