import { useEffect, useState, type FormEvent } from 'react'
import {
  createForecast, importQuarterlyReport, listForecasts, saveForecastDecision,
  type FollowupCitation, type ForecastAction, type ForecastDecision,
  type ForecastDecisionInput, type ForecastInput, type ForecastItem,
  type ForecastMetric, type ForecastReview,
} from '../api'
import CopyTextButton from './CopyTextButton'
import { FORECAST_EXAMPLE, FORECAST_METRICS as METRICS } from '../research'

const ACTIONS = { maintain: '维持预测', revise: '调整预测', investigate: '继续核查' }

// Convert 亿元 to yuan (precision: one cent) without passing the amount through a JS number.
function toYuan(value: string, metric: ForecastMetric | ''): string | null {
  const parts = /^(-?)(\d+)(?:\.(\d{1,10}))?$/.exec(value.trim())
  if (!parts) return null
  const cents = BigInt(parts[2] + (parts[3] ?? '').padEnd(10, '0'))
  if (parts[1] && metric === 'revenue' && cents !== 0n) return null
  const sign = parts[1] && cents !== 0n ? '-' : ''
  const fraction = cents % 100n
  return sign + (cents / 100n).toString() + (fraction ? '.' + fraction.toString().padStart(2, '0') : '')
}

// Round the display to two decimal places in 亿元, retaining exact yuan in the tooltip.
function amount(yuan: string) {
  const negative = yuan.startsWith('-')
  const [whole, fraction = ''] = yuan.replace(/^[+-]/, '').split('.')
  const cents = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0').slice(0, 2))
  const rounded = (cents + 50000000n) / 100000000n
  const displayWhole = (rounded / 100n).toLocaleString('zh-CN')
  return (negative && rounded !== 0n ? '-' : '') + displayWhole + '.' + (rounded % 100n).toString().padStart(2, '0')
}

function rate(value: string | null) {
  return value === null ? '无法计算' : (Number(value) > 0 ? '+' : '') + value + '%'
}

function safeUrl(value: string) {
  if (/^\/(?!\/)[^\\]/.test(value)) return value
  try {
    const url = new URL(value)
    if (url.protocol === 'https:' && !url.username && !url.password) return url.href
  } catch { /* keep an invalid URL out of the link */ }
  return undefined
}

function Citation({ source, label }: { source: FollowupCitation; label: string }) {
  const local = safeUrl(source.report_url)
  const publicUrl = safeUrl(source.public_source_url)
  const caption = label + ' P' + source.page
  return (
    <span className="forecast-citation">
      {local || publicUrl
        ? <a href={local || publicUrl} target="_blank" rel="noopener noreferrer">{caption}</a>
        : <span>{caption}</span>}
      {local && publicUrl && <a href={publicUrl} target="_blank" rel="noopener noreferrer" aria-label={caption + ' 公开链接'}>公开链接</a>}
    </span>
  )
}

function ReviewTable({ review }: { review: ForecastReview }) {
  const rows = [
    ['本年前三季度累计实际', review.actual_yuan],
    ['上年前三季度累计（按本年三季报同期口径）', review.prior_ytd_yuan],
    ['上年全年实际', review.prior_annual_yuan],
    ['上年四季度实际', review.prior_q4_yuan],
    ['四季度达标所需金额', review.required_q4_yuan],
    ['四季度同比持平情景下的全年金额', review.flat_annual_yuan],
    ['持平情景与原预测的差额', review.flat_gap_yuan],
  ]
  return (
    <div className="forecast-table-wrap">
      <table className="forecast-table" aria-label="达标所需金额测算">
        <thead><tr><th scope="col">测算与对照</th><th scope="col">金额（亿元）/ 同比</th></tr></thead>
        <tbody>
          {rows.slice(0, 5).map(([label, value], index) => (
            <tr key={label} className={index === 4 ? 'forecast-pressure' : undefined}>
              <th scope="row">{label}</th><td title={value + ' 元'}>{amount(value)}</td>
            </tr>
          ))}
          <tr className="forecast-pressure">
            <th scope="row">四季度达标所需同比</th>
            <td>{rate(review.required_q4_yoy_pct)}</td>
          </tr>
          {rows.slice(5).map(([label, value]) => (
            <tr key={label}><th scope="row">{label}</th><td title={value + ' 元'}>{amount(value)}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function ReviewEvidence({ review }: { review: ForecastReview }) {
  return (
    <>
      <ReviewTable review={review} />
      <p className="forecast-note">达标所需金额 = 原预测 − 前三季度实际。持平情景假设四季度金额与上年一致。</p>
      <div className="forecast-evidence">
        <Citation source={review.latest_source} label="三季报原文" />
        <Citation source={review.annual_source} label="上年年报原文" />
      </div>
      {review.annual_revision && <aside className="forecast-revision">
        <strong>会计口径调整</strong>
        <p>{review.annual_revision.text}</p>
        <Citation source={review.annual_revision} label="年报调整说明" />
      </aside>}
      <div className="forecast-advice">
        <h4>{review.suggestion}</h4>
        <p>{review.next_step}</p>
      </div>
    </>
  )
}

function DecisionHistory({ decisions }: { decisions: ForecastDecision[] }) {
  if (!decisions.length) return null
  return (
    <section className="forecast-history" aria-label="复核决定历史">
      <h4>复核决定历史 · {decisions.length} 次</h4>
      <ol>
        {decisions.map((decision, index) => (
          <li key={decision.saved_at + '-' + index}>
            <div className="forecast-history-head">
              <strong>{ACTIONS[decision.action]}</strong>
              <time dateTime={decision.saved_at}>{decision.saved_at.slice(0, 10)}</time>
            </div>
            {decision.revised_yuan !== null && <strong title={decision.revised_yuan + ' 元'}>{amount(decision.revised_yuan)} 亿元</strong>}
            <p>{decision.reason}</p>
            <details>
              <summary>当时的测算与财报证据</summary>
              <ReviewEvidence review={decision.review} />
            </details>
          </li>
        ))}
      </ol>
    </section>
  )
}

function sameCitation(left: FollowupCitation, right: FollowupCitation) {
  return left.page === right.page && left.report_url === right.report_url && left.public_source_url === right.public_source_url
}

function sameEvidence(current: ForecastReview, previous: ForecastReview) {
  const fields = [
    'report_id', 'actual_yuan', 'prior_ytd_yuan', 'prior_annual_yuan', 'prior_q4_yuan',
    'required_q4_yuan', 'required_q4_yoy_pct', 'flat_annual_yuan', 'flat_gap_yuan',
  ] as const
  return fields.every(field => current[field] === previous[field])
    && sameCitation(current.latest_source, previous.latest_source)
    && sameCitation(current.annual_source, previous.annual_source)
    && (current.annual_revision && previous.annual_revision
      ? sameCitation(current.annual_revision, previous.annual_revision)
        && current.annual_revision.text === previous.annual_revision.text
      : current.annual_revision === previous.annual_revision)
}

function DecisionForm({ item, review, busy, save }: {
  item: ForecastItem; review: ForecastReview; busy: boolean
  save: (id: string, data: ForecastDecisionInput) => Promise<boolean>
}) {
  const [action, setAction] = useState<ForecastAction | ''>('')
  const [revised, setRevised] = useState('')
  const [reason, setReason] = useState('')
  const revisedYuan = toYuan(revised, item.metric)
  const valid = action && reason.trim() && (action !== 'revise' || revisedYuan !== null)

  async function submit(event: FormEvent) {
    event.preventDefault()
    if (busy || !valid || !action) return
    if (await save(item.id, {
      report_id: review.report_id, action,
      revised_yuan: action === 'revise' ? revisedYuan : null, reason: reason.trim(),
    })) {
      setAction(''); setRevised(''); setReason('')
    }
  }

  return (
    <form className="forecast-form forecast-decision-form" onSubmit={event => void submit(event)}>
      <label>负责人决定
        <select value={action} onChange={event => setAction(event.target.value as ForecastAction | '')} required>
          <option value="">请选择</option>
          {Object.entries(ACTIONS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      {action === 'revise' && <label>调整后全年预测（亿元）
        <input aria-label="调整后全年预测（亿元）" value={revised} inputMode="decimal" required placeholder="填你现在预计的全年金额" onChange={event => setRevised(event.target.value)} />
        {revised && revisedYuan === null && <span className="forecast-input-error">请输入有效金额，最多 10 位小数{item.metric === 'revenue' && '，营收不可为负'}。</span>}
      </label>}
      <label className="forecast-wide">决定理由
        <textarea value={reason} onChange={event => setReason(event.target.value)} rows={2} required placeholder="例如 四季度需要大幅增长，先核对销量和售价" />
      </label>
      <div className="forecast-wide">
        <button className="forecast-primary" disabled={busy || !valid}>保存复核决定</button>
      </div>
    </form>
  )
}

function ForecastCard({ item, busy, save, onScenario }: {
  item: ForecastItem; busy: boolean
  save: (id: string, data: ForecastDecisionInput) => Promise<boolean>
  onScenario?: (item: ForecastItem) => void
}) {
  const heading = item.company_name + ' ' + item.year + ' 年 ' + METRICS[item.metric]
  const latest = item.decisions[0]
  const review = item.review
  const stale = latest && (!review || !!item.evidence_error || !sameEvidence(review, latest.review))
  const decided = !!latest && !stale
  const summary = review && [
    heading, '原全年预测 ' + amount(item.target_yuan) + ' 亿元',
    '预测来源 ' + item.source + '（' + item.forecast_date + '）',
    ...(item.assumptions ? ['关键经营假设 ' + item.assumptions] : []),
    '前三季度累计实际 ' + amount(review.actual_yuan) + ' 亿元',
    '四季度达标所需 ' + amount(review.required_q4_yuan) + ' 亿元，同比 ' + rate(review.required_q4_yoy_pct),
    '四季度持平情景全年 ' + amount(review.flat_annual_yuan) + ' 亿元，较原预测 ' + amount(review.flat_gap_yuan) + ' 亿元',
    review.suggestion, review.next_step,
    '三季报 ' + review.latest_source.public_source_url, '上年年报 ' + review.annual_source.public_source_url,
    ...(review.annual_revision ? ['会计口径调整 ' + review.annual_revision.text, review.annual_revision.public_source_url] : []),
    ...(decided && latest ? [
      '负责人决定 ' + ACTIONS[latest.action],
      ...(latest.revised_yuan !== null ? ['调整后全年预测 ' + amount(latest.revised_yuan) + ' 亿元'] : []),
      '决定理由 ' + latest.reason,
    ] : ['待负责人复核']),
  ].join('\n')
  return (
    <article className="forecast-card" aria-label={heading}>
      <div className="forecast-card-heading">
        <div>
          <h3>{heading}</h3>
          <p className="forecast-source">{item.source} <span>· {item.forecast_date}</span></p>
        </div>
        <div className="forecast-target">
          <span>原全年预测</span>
          <strong title={item.target_yuan + ' 元'}>{amount(item.target_yuan)} <small>亿元</small></strong>
        </div>
      </div>
      {item.assumptions && <p className="forecast-assumptions"><strong>关键经营假设</strong> {item.assumptions}</p>}
      {onScenario && <button className="interim-secondary" type="button" onClick={() => onScenario(item)}>进入情景与估值</button>}
      {item.evidence_error && <p className="forecast-notice" role="status">{item.evidence_error}</p>}
      {!review && !item.evidence_error && <p className="forecast-notice" role="status">待导入同年三季报</p>}
      {stale && <p className="forecast-notice" role="status">历史决定基于旧版财报，请复核新证据。</p>}
      {review && !item.evidence_error && <>
        <ReviewEvidence review={review} />
        <div className="forecast-card-heading forecast-decision-heading">
          <h4>{decided ? '再次记录决定' : '记录复核决定'}</h4>
          {summary && <CopyTextButton label="复制复核摘要" getText={() => summary} successMessage="已复制复核摘要。" />}
        </div>
        <DecisionForm key={review.report_id} item={item} review={review} busy={busy} save={save} />
      </>}
      <DecisionHistory decisions={item.decisions} />
    </article>
  )
}

export default function ForecastReviews({ onScenario }: { onScenario?: (item: ForecastItem) => void }) {
  const [items, setItems] = useState<ForecastItem[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState('')
  const [company, setCompany] = useState<ForecastInput['company_code'] | ''>('')
  const [year, setYear] = useState<ForecastInput['year'] | ''>('')
  const [metric, setMetric] = useState<ForecastMetric | ''>('')
  const [target, setTarget] = useState('')
  const [source, setSource] = useState('')
  const [forecastDate, setForecastDate] = useState('')
  const [assumptions, setAssumptions] = useState('')
  const [quarterUrl, setQuarterUrl] = useState('')
  const targetYuan = toYuan(target, metric)
  const formReady = company && year && metric && targetYuan !== null && source.trim() && forecastDate

  useEffect(() => {
    const controller = new AbortController()
    void listForecasts(controller.signal).then(setItems).catch(err => {
      if (!controller.signal.aborted) setError(String(err.message ?? err))
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [])

  async function update(operation: () => Promise<void>) {
    if (busy || loading) return false
    setBusy(true); setError(''); setStatus('')
    try {
      await operation()
      return true
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      return false
    } finally { setBusy(false) }
  }

  async function add(event: FormEvent) {
    event.preventDefault()
    if (!formReady || !company || !year || !metric || targetYuan === null) return
    await update(async () => {
      const item = await createForecast({
        company_code: company, year, metric, target_yuan: targetYuan,
        source: source.trim(), forecast_date: forecastDate, assumptions: assumptions.trim(),
      })
      setItems(previous => previous.some(existing => existing.id === item.id)
        ? previous.map(existing => existing.id === item.id ? item : existing)
        : [item, ...previous])
      setTarget(''); setAssumptions('')
      setStatus('盈利预测已保存。')
    })
  }

  async function importReport(event: FormEvent) {
    event.preventDefault()
    if (!quarterUrl.trim()) return
    await update(async () => {
      const report = await importQuarterlyReport(quarterUrl.trim())
      setQuarterUrl('')
      setStatus(report.company_name + ' ' + report.year + ' 年三季报已导入。')
      setItems(await listForecasts())
    })
  }

  async function save(id: string, data: ForecastDecisionInput) {
    return update(async () => {
      const saved = await saveForecastDecision(id, data)
      setItems(previous => previous.map(item => item.id === id ? saved : item))
      setStatus('复核决定已记录。')
    })
  }

  return (
    <main className="forecast-page">
      <div className="forecast-entry">
        <section className="forecast-panel" aria-labelledby="forecast-create-heading">
          <div className="forecast-card-heading">
            <h2 id="forecast-create-heading">录入原盈利预测</h2>
            <button type="button" className="interim-secondary" disabled={busy} onClick={() => {
              setCompany('000858')
              setYear(2026)
              setMetric('net_profit')
              setTarget(FORECAST_EXAMPLE.target)
              setSource(FORECAST_EXAMPLE.source + '第 1 页 ' + FORECAST_EXAMPLE.url)
              setForecastDate(FORECAST_EXAMPLE.date)
              setAssumptions('')
            }}>填入五粮液研报案例</button>
          </div>
          <p className="form-hint">填三季报发布前已有的全年预测。系统会算四季度还差多少才能达到这个金额。</p>
          <form className="forecast-form" onSubmit={event => void add(event)}>
            <label>公司
              <select required value={company} onChange={event => setCompany(event.target.value as typeof company)}>
                <option value="">请选择公司</option><option value="600519">贵州茅台</option><option value="000858">五粮液</option>
              </select>
            </label>
            <label>预测年度
              <select required value={year} onChange={event => setYear(event.target.value ? Number(event.target.value) as typeof year : '')}>
                <option value="">请选择年度</option><option value="2025">2025 年</option><option value="2026">2026 年</option>
              </select>
            </label>
            <label>预测的是哪项数据？
              <select required value={metric} onChange={event => setMetric(event.target.value as typeof metric)}>
                <option value="">请选择指标</option>
                {Object.entries(METRICS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
            <label>原全年预测（亿元）
              <input aria-label="原全年预测（亿元）" required inputMode="decimal" value={target} placeholder="例如 151.04" onChange={event => setTarget(event.target.value)} />
              {target && targetYuan === null && <span className="forecast-input-error">请输入有效金额，最多 10 位小数{metric === 'revenue' && '，营收不可为负'}。</span>}
            </label>
            <label>谁做的预测？
              <input required value={source} placeholder="填研报名称、链接或研究员姓名" onChange={event => setSource(event.target.value)} />
            </label>
            <label>预测发布或记录的日期
              <input required type="date" value={forecastDate} onChange={event => setForecastDate(event.target.value)} />
            </label>
            <label className="forecast-wide">关键经营假设（选填）
              <textarea value={assumptions} rows={2} placeholder="例如 四季度销量持平，平均售价下降 5%" onChange={event => setAssumptions(event.target.value)} />
            </label>
            <div className="forecast-wide">
              <button className="forecast-primary" disabled={!formReady || busy || loading}>保存盈利预测</button>
            </div>
          </form>
        </section>
        <aside className="forecast-panel forecast-quarter">
          <h2>导入三季报</h2>
          <p className="forecast-note">在巨潮资讯打开该公司同年的三季报完整版，复制浏览器地址栏。系统会用前三季度实绩核对这份预测。</p>
          <form className="forecast-form" onSubmit={event => void importReport(event)}>
            <label className="forecast-wide">三季报 PDF 链接
              <input type="url" required placeholder="粘贴以 .PDF 结尾的链接" value={quarterUrl}
                onChange={event => setQuarterUrl(event.target.value)} />
            </label>
            <div className="forecast-wide">
              <button className="interim-secondary" disabled={!quarterUrl.trim() || busy || loading}>导入三季报</button>
            </div>
          </form>
          <a href="https://www.cninfo.com.cn/" target="_blank" rel="noopener noreferrer">查找巨潮资讯公告 ↗</a>
        </aside>
      </div>
      <section className="forecast-library" aria-labelledby="forecast-library-heading">
        <div className="forecast-card-heading">
          <h2 id="forecast-library-heading">预测及复核记录</h2>
          <button className="interim-secondary" type="button" disabled={busy || loading}
            onClick={() => void update(async () => setItems(await listForecasts()))}>刷新财报证据</button>
        </div>
        {status && <p className="forecast-status" role="status">{status}</p>}
        {error && <p className="error" role="alert">{error}</p>}
        {loading ? <p role="status" className="forecast-note">正在读取盈利预测…</p>
          : !items.length && !error && <p className="forecast-empty">尚未保存盈利预测。</p>}
        {items.map(item => <ForecastCard key={item.id} item={item} busy={busy || loading} save={save} onScenario={onScenario} />)}
      </section>
    </main>
  )
}
