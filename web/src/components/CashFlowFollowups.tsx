import { useEffect, useState, type FormEvent } from 'react'
import {
  createCashFlowFollowup, generateCashFlowAdvice, importQuarterlyReport, listCashFlowFollowups, saveCashFlowDecision,
  type CashFlowFollowup, type FollowupAction, type FollowupAdvice, type FollowupDecision, type FollowupEvidence,
  type FollowupMetric, type InterimReport, type ReviewModelSettings,
} from '../api'
import { ACTIONS, METRICS, amount, cashFlowReportHtml, downloadCashFlowReport, rate } from '../cashFlowReport'
import CopyTextButton from './CopyTextButton'
import AnswerText from './AnswerText'

const STATUS = {
  awaiting_report: '待导入同年三季报',
  awaiting_decision: '有新证据，待记录决定',
  reviewed: '已记录决定',
}
function reviewSummary(item: CashFlowFollowup, latest: FollowupEvidence, decision?: FollowupDecision) {
  return [
    [item.company_name, item.year + ' 年', METRICS[item.metric] + '跟踪复核'].join(' '),
    '待验证问题　' + item.question,
    '上半年　' + amount(item.baseline.current_yuan) + ' 亿元，上年同期 ' + amount(item.baseline.previous_yuan)
      + ' 亿元，同比 ' + rate(item.baseline),
    '中报原文　' + item.baseline.public_source_url,
    '前三季度累计　' + amount(latest.current_yuan) + ' 亿元，上年同期 ' + amount(latest.previous_yuan)
      + ' 亿元，同比 ' + rate(latest),
    '三季报原文　' + latest.public_source_url,
    ...(item.disclosure ? [
      '公司对经营现金流净额的说明　' + item.disclosure.text,
      '说明原文　' + item.disclosure.public_source_url,
    ] : []),
    ...(decision ? ['负责人决定　' + ACTIONS[decision.action], '决定依据　' + decision.reason] : ['待负责人复核']),
  ].join('\n')
}

function EvidenceRow({ period, evidence }: { period: string; evidence: FollowupEvidence }) {
  return (
    <tr>
      <th scope="row">{period}</th>
      <td>{amount(evidence.current_yuan)}</td>
      <td>{amount(evidence.previous_yuan)}</td>
      <td>{rate(evidence)}</td>
      <td><a href={evidence.report_url} target="_blank" rel="noopener noreferrer">
        {period}原文 P{evidence.page}
      </a></td>
    </tr>
  )
}

type SaveDecision = (itemId: string, reportId: string, action: FollowupAction, reason: string) => Promise<void>

function AdviceDraft({ draft, onApply }: { draft: FollowupAdvice; onApply: () => void }) {
  return (
    <section className="followup-disclosure followup-advice" aria-label="复核建议草稿" aria-live="polite">
      <h4>复核建议草稿 · {draft.action ? ACTIONS[draft.action] : '证据不足'}</h4>
      <dl>
        <div><dt>依据</dt><dd><AnswerText text={draft.reason} /></dd></div>
        <div><dt>下一步核查</dt><dd><AnswerText text={draft.next_step} /></dd></div>
        <div><dt>何时重审</dt><dd><AnswerText text={draft.reassess_when} /></dd></div>
      </dl>
      <p className="interim-note">
        三季度单季推算 {amount(draft.quarter_delta.current_yuan)} 亿元，上年同期 {amount(draft.quarter_delta.previous_yuan)} 亿元，
        同比 {rate(draft.quarter_delta)}。使用前请核对两期报表口径。
      </p>
      <ul className="interim-actions followup-advice-links">{draft.evidence.map(source => (
        <li key={source.id}><a href={source.report_url} target="_blank" rel="noopener noreferrer">
          {source.label} P{source.page}
        </a></li>
      ))}</ul>
      {draft.action && <button className="interim-secondary" type="button" onClick={onApply}>带入决定表单</button>}
    </section>
  )
}

function ReviewReport({ item, latest, draft, decision, onEdit, onClose }: {
  item: CashFlowFollowup
  latest: FollowupEvidence
  draft: FollowupAdvice | null
  decision?: FollowupDecision
  onEdit: (draft: FollowupAdvice) => void
  onClose: () => void
}) {
  const [editing, setEditing] = useState(false)
  const html = cashFlowReportHtml(item, latest, draft, decision)
  const filename = item.company_name + '-' + item.year + '年' + METRICS[item.metric] + '复核.html'
  return (
    <section className="followup-report" aria-label="一页报告">
      <div className="interim-result-head">
        <h4>一页报告</h4>
        <div className="interim-actions">
          {!decision && draft && (
            <button type="button" className="interim-secondary" aria-expanded={editing}
              onClick={() => setEditing(open => !open)}>编辑报告草稿</button>
          )}
          <button type="button" className="interim-secondary" onClick={() => downloadCashFlowReport(html, filename)}>
            下载 HTML
          </button>
          <button type="button" className="interim-secondary" onClick={onClose}>收起报告</button>
        </div>
      </div>
      {editing && !decision && draft && (
          <div className="followup-form">
            <label>报告建议采取什么行动？
              <select value={draft.action ?? ''} onChange={event => onEdit({
                ...draft, action: (event.target.value || null) as FollowupAdvice['action'],
              })}>
                <option value="">证据不足</option>
                {Object.entries(ACTIONS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
            <label className="followup-wide">哪条财报数据支持这条建议？
              <textarea rows={2} maxLength={120} value={draft.reason} placeholder="例如 前三季度累计回款仍低于上年同期"
                onChange={event => onEdit({ ...draft, reason: event.target.value })} />
            </label>
            <label className="followup-wide">下一步要查什么？
              <textarea rows={2} maxLength={120} value={draft.next_step} placeholder="例如 等年报发布后核对四季度回款"
                onChange={event => onEdit({ ...draft, next_step: event.target.value })} />
            </label>
            <label className="followup-wide">什么情况下要重新评估？
              <textarea rows={2} maxLength={120} value={draft.reassess_when} placeholder="例如 四季度回款同比转为下降时"
                onChange={event => onEdit({ ...draft, reassess_when: event.target.value })} />
            </label>
          </div>
      )}
      <iframe className="followup-report-preview" title="一页报告预览" srcDoc={html}
        sandbox="allow-popups allow-popups-to-escape-sandbox"
        referrerPolicy="no-referrer" />
    </section>
  )
}

function ReviewDecision({ item, latest, busy, onSave, modelSettings }: {
  item: CashFlowFollowup
  latest: FollowupEvidence
  busy: string | null
  onSave: SaveDecision
  modelSettings: ReviewModelSettings
}) {
  const saved = item.decisions.find(decision => decision.report_id === latest.report_id)
  const [action, setAction] = useState<FollowupAction | ''>(saved?.action ?? '')
  const [reason, setReason] = useState(saved?.reason ?? '')
  const [error, setError] = useState('')
  const [draft, setDraft] = useState<FollowupAdvice | null>(null)
  const [generating, setGenerating] = useState(false)
  const [adviceError, setAdviceError] = useState('')
  const [showReport, setShowReport] = useState(false)

  async function generateAdvice(openReport = false) {
    if (busy || generating) return
    setGenerating(true)
    setAdviceError('')
    try {
      const result = await generateCashFlowAdvice(item.id, latest.report_id, modelSettings)
      if (result.report_id !== latest.report_id) throw new Error('三季报证据已更新，请刷新后重新生成。')
      setDraft(result)
      if (openReport) setShowReport(true)
    } catch (problem) {
      setAdviceError(problem instanceof Error ? problem.message : '无法生成复核建议，请重试。')
    } finally {
      setGenerating(false)
    }
  }

  function openReport() {
    if (saved || draft) setShowReport(true)
    else void generateAdvice(true)
  }

  function applyAdvice() {
    if (!draft?.action) return
    setAction(draft.action)
    setReason([draft.reason, '下一步核查　' + draft.next_step, '何时重审　' + draft.reassess_when].join('\n'))
    setError('')
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!action || !reason.trim() || busy) return
    setError('')
    try {
      await onSave(item.id, latest.report_id, action, reason.trim())
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : '无法保存决定，请重试。')
    }
  }

  return (
    <>
      {saved && <p className="followup-decision"><strong>{ACTIONS[saved.action]}</strong> · <AnswerText text={saved.reason} /></p>}
      <div className="interim-actions">
        <button className="compare-run" type="button" disabled={busy !== null || generating}
          aria-expanded={showReport} onClick={openReport}>生成一页报告</button>
        <button className="interim-secondary" type="button" disabled={busy !== null || generating}
          onClick={() => void generateAdvice()}>
          {generating ? '正在生成复核建议…' : '生成复核建议'}
        </button>
      </div>
      {adviceError && <p className="error" role="alert">{adviceError}</p>}
      {draft && <AdviceDraft draft={draft} onApply={applyAdvice} />}
      {showReport && <ReviewReport item={item} latest={latest} draft={draft} decision={saved}
        onEdit={setDraft} onClose={() => setShowReport(false)} />}
      <form className="followup-form" onSubmit={event => void submit(event)}>
        <label>负责人决定
          <select required value={action} disabled={busy !== null}
            onChange={event => setAction(event.target.value as FollowupAction | '')}>
            <option value="">选择继续跟踪、重审预测或结束</option>
            {Object.entries(ACTIONS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select>
        </label>
        <label className="followup-wide">决定依据
          <textarea required rows={2} maxLength={500} value={reason} disabled={busy !== null}
            placeholder="例如 回款降幅有所收窄，等年报再看能否持续"
            onChange={event => setReason(event.target.value)} />
        </label>
        <div className="interim-actions followup-wide">
          <button className="interim-secondary" disabled={busy !== null || !action || !reason.trim()}>
            {busy === item.id ? '正在保存…' : '保存决定'}
          </button>
          <CopyTextButton key={saved ? 'reviewed' : 'pending'} label={saved ? '复制复核摘要' : '复制待复核摘要'}
            successMessage="已复制复核摘要。" getText={() => reviewSummary(item, latest, saved)} />
        </div>
        {error && <p className="error followup-wide" role="alert">{error}</p>}
      </form>
    </>
  )
}

function FollowupReview({ item, busy, onSave, modelSettings }: {
  item: CashFlowFollowup; busy: string | null; onSave: SaveDecision; modelSettings: ReviewModelSettings
}) {
  const { latest, disclosure } = item
  const history = item.decisions.filter(decision => decision.report_id !== latest?.report_id)
  return (
    <article className="followup-item" aria-labelledby={'followup-' + item.id}>
      <div className="interim-result-head">
        <div>
          <h3 id={'followup-' + item.id}>{item.question}</h3>
          <p className="interim-note">{item.company_name} · {item.year} 年 · {METRICS[item.metric]}</p>
        </div>
        <span className={item.status === 'awaiting_decision' ? 'interim-missing' : 'interim-note'}>
          {STATUS[item.status]}
        </span>
      </div>
      <div className="interim-table-scroll" tabIndex={0} role="region" aria-label={item.question + '的证据'}>
        <table className="interim-table" aria-label={item.question + '的财报对照'}>
          <thead><tr>
            <th scope="col">期间</th><th scope="col">本期（亿元）</th><th scope="col">上年同期（亿元）</th>
            <th scope="col">同比</th><th scope="col">报表出处</th>
          </tr></thead>
          <tbody>
            <EvidenceRow period="上半年" evidence={item.baseline} />
            {latest && <EvidenceRow period="前三季度" evidence={latest} />}
          </tbody>
        </table>
      </div>
      {latest && <p className="interim-note">两行均为累计数据，各自与上年同期对比。</p>}
      {[item.baseline, latest].some(evidence => evidence && Number(evidence.previous_yuan) <= 0) &&
        <p className="interim-note">上年同期为负时，以其绝对值为分母。为零时，同比显示为「—」。</p>}
      {disclosure && (
        <div className="followup-disclosure">
          <strong>公司对经营现金流净额的说明</strong>
          <blockquote>{disclosure.text}</blockquote>
          <a href={disclosure.report_url} target="_blank" rel="noopener noreferrer">说明原文 P{disclosure.page}</a>
        </div>
      )}
      {latest && <ReviewDecision key={latest.report_id} item={item} latest={latest} busy={busy}
        onSave={onSave} modelSettings={modelSettings} />}
      {history.length > 0 && (
        <details className="followup-history">
          <summary>旧版三季报的决定</summary>
          <ul>{history.map(decision => <li key={decision.report_id}>
            <strong>{ACTIONS[decision.action]}</strong> · {decision.reason}{' '}
            <a href={decision.evidence_url} target="_blank" rel="noopener noreferrer">当时的报表出处</a>
          </li>)}</ul>
        </details>
      )}
    </article>
  )
}

export default function CashFlowFollowups({ candidates, modelSettings }: {
  candidates: InterimReport[]; modelSettings: ReviewModelSettings
}) {
  const [items, setItems] = useState<CashFlowFollowup[]>([])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState<string | null>(null)
  const [selected, setSelected] = useState('')
  const [metric, setMetric] = useState<FollowupMetric>('sales_cash')
  const [question, setQuestion] = useState('')
  const [url, setUrl] = useState('')
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const reportId = candidates.find(report => report.id === selected)?.id ?? candidates[0]?.id ?? ''

  useEffect(() => {
    const controller = new AbortController()
    void listCashFlowFollowups(controller.signal)
      .then(list => {
        if (!Array.isArray(list)) throw new Error('跟踪事项格式不正确')
        if (!controller.signal.aborted) setItems(list)
      })
      .catch(() => { if (!controller.signal.aborted) setError('无法读取跟踪事项，请重试。') })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [])

  function updateItem(item: CashFlowFollowup) {
    setItems(current => current.some(existing => existing.id === item.id)
      ? current.map(existing => existing.id === item.id ? item : existing)
      : [item, ...current])
  }

  async function save(itemId: string, reportId: string, action: FollowupAction, reason: string) {
    setBusy(itemId)
    try {
      updateItem(await saveCashFlowDecision(itemId, reportId, action, reason))
    } finally {
      setBusy(null)
    }
  }

  async function add(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!reportId || !question.trim() || busy || loading) return
    setBusy('create')
    setError('')
    setNotice('')
    try {
      updateItem(await createCashFlowFollowup(reportId, metric, question.trim()))
      setQuestion('')
      setNotice('已保存跟踪事项。')
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : '保存跟踪事项失败，请重试。')
    } finally {
      setBusy(null)
    }
  }

  async function refresh(quarterUrl?: string) {
    if (loading || busy) return
    setBusy(quarterUrl ? 'import' : 'refresh')
    setError('')
    setNotice('')
    try {
      if (quarterUrl) {
        const report = await importQuarterlyReport(quarterUrl)
        setUrl('')
        setNotice(report.company_name + ' ' + report.year + ' 年三季报已导入。')
      }
      const list = await listCashFlowFollowups()
      if (!Array.isArray(list)) throw new Error('无法读取跟踪事项，请重试。')
      setItems(list)
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : '更新跟踪事项失败，请重试。')
    } finally {
      setBusy(null)
    }
  }

  return (
    <section className="interim-card interim-results" aria-labelledby="followups-heading">
      <div className="interim-result-head">
        <div>
          <h2 id="followups-heading">跟踪与复核</h2>
          {candidates.length === 0 && items.length === 0 && !loading &&
            <p className="interim-note">完成中报对比后，可以保存要用三季报验证的问题。</p>}
        </div>
        {(items.length > 0 || error) && <button className="interim-secondary" type="button"
          disabled={loading || busy !== null} onClick={() => void refresh()}>刷新跟踪证据</button>}
      </div>
      {loading && <p className="interim-note" role="status">正在读取跟踪事项…</p>}
      {candidates.length > 0 && (
        <form className="followup-form" onSubmit={event => void add(event)}>
          <label>从哪份中报开始跟踪？
            <select value={reportId} onChange={event => setSelected(event.target.value)} disabled={busy !== null}>
              {candidates.map(report => <option key={report.id} value={report.id}>
                {report.company_name} · {report.year} 年中报
              </option>)}
            </select>
          </label>
          <label>想持续观察哪项数据？
            <select value={metric} onChange={event => setMetric(event.target.value as FollowupMetric)} disabled={busy !== null}>
              {Object.entries(METRICS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label className="followup-wide">要验证的问题
            <input required maxLength={240} value={question} disabled={busy !== null}
              onChange={event => setQuestion(event.target.value)} placeholder="例如，销售回款能否改善？" />
          </label>
          <div className="followup-wide">
            <button className="interim-secondary" disabled={loading || busy !== null || !question.trim()}>
              {busy === 'create' ? '正在保存…' : '保存跟踪事项'}
            </button>
          </div>
        </form>
      )}
      {items.length > 0 && (
        <form className="interim-import" onSubmit={event => { event.preventDefault(); if (url.trim()) void refresh(url.trim()) }}>
          <p className="form-hint followup-wide">在巨潮资讯打开跟踪公司同年的三季报完整版，复制浏览器地址栏，用新一期的数据验证上面的问题。</p>
          <label>三季报 PDF 链接
            <input type="url" required value={url} disabled={busy !== null} onChange={event => setUrl(event.target.value)}
              placeholder="粘贴以 .PDF 结尾的链接" />
          </label>
          <button className="interim-secondary" disabled={loading || busy !== null || !url.trim()}>
            {busy === 'import' ? '正在导入…' : '导入三季报'}
          </button>
        </form>
      )}
      {notice && <p className="interim-available" role="status">{notice}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {items.map(item => <FollowupReview key={item.id} item={item} busy={busy} onSave={save} modelSettings={modelSettings} />)}
    </section>
  )
}
