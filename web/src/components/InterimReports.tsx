import { useEffect, useState, type FormEvent } from 'react'
import {
  askOnce, importInterimReport, listInterimReports, type AskMeta, type InterimReport, type PeerComparison, type ReviewModelSettings,
} from '../api'
import CashFlowFollowups from './CashFlowFollowups'
import CopyTextButton from './CopyTextButton'
import ExcelCopy from './ExcelCopy'

const COMPANIES = [
  { code: '600519', name: '贵州茅台' },
  { code: '000858', name: '五粮液' },
]

const amountFormat = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

function weeklySummary(comparison: PeerComparison): string {
  return comparison.rows.map(row => {
    const [previous, current] = row.cells
    const previousAmount = Number(previous.amount_yuan)
    const currentAmount = Number(current.amount_yuan)
    const amount = amountFormat.format(currentAmount / 100_000_000)
    const rate = row.yoy_pct
    let change = '上年同期为零，同比百分比不适用'
    if (rate !== null) {
      const direction = currentAmount < previousAmount ? '下降' : currentAmount > previousAmount ? '增长' : '变动'
      change = '同比' + direction + ' ' + rate.replace(/^-/, '') + '%'
      if (previousAmount < 0) change += '（按上年同期净额绝对值计算）'
    }
    if (previousAmount > 0 && currentAmount < 0) change += '，由正转负'
    if (previousAmount < 0 && currentAmount > 0) change += '，由负转正'

    const disclosure = comparison.disclosures?.find(item => item.company_code === row.company_code)
    const lines = [
      current.year + ' 年上半年，' + row.company_name + '合并经营现金流净额为 ' + amount + ' 亿元，' + change + '。',
      disclosure ? '公司披露「' + disclosure.text + '」' : '中报中暂未定位到可核对的原因说明。',
      '金额原文（第 ' + current.page + ' 页） ' + current.public_source_url,
    ]
    if (disclosure) {
      lines.push('原因原文（第 ' + disclosure.page + ' 页） ' + disclosure.public_source_url)
    }
    return lines.join('\n')
  }).join('\n\n')
}

export default function InterimReports({ onAsk, modelSettings }: {
  onAsk: (question: string) => void; modelSettings: ReviewModelSettings
}) {
  const [reports, setReports] = useState<InterimReport[]>([])
  const [loading, setLoading] = useState(true)
  const [loadFailed, setLoadFailed] = useState(false)
  const [yearInput, setYearInput] = useState<string | null>(null)
  const [selected, setSelected] = useState(COMPANIES.map(company => company.code))
  const [url, setUrl] = useState('')
  const [importing, setImporting] = useState(false)
  const [notice, setNotice] = useState('')
  const [importError, setImportError] = useState('')
  const [comparing, setComparing] = useState(false)
  const [comparisonError, setComparisonError] = useState('')
  const [result, setResult] = useState<AskMeta | null>(null)
  const [showDisclosures, setShowDisclosures] = useState(false)

  useEffect(() => {
    const request = new AbortController()
    void listInterimReports(request.signal)
      .then(list => { if (!request.signal.aborted) setReports(list) })
      .catch(() => { if (!request.signal.aborted) setLoadFailed(true) })
      .finally(() => { if (!request.signal.aborted) setLoading(false) })
    return () => request.abort()
  }, [])

  const defaultYear = reports.length
    ? Math.max(...reports.map(report => report.year))
    : new Date().getFullYear()
  const year = yearInput ?? String(defaultYear)
  const validYear = /^20\d{2}$/.test(year)
  const companies = COMPANIES.map(company => ({
    ...company,
    report: reports.find(report => report.company_code === company.code && report.year === Number(year)),
  }))
  const subjects = companies.filter(company => selected.includes(company.code))
  const missing = subjects.filter(company => !company.report).map(company => company.name)
  const canCompare = validYear && subjects.length > 0 && !missing.length && !loading && !importing && !comparing
  const subject = subjects.map(company => company.name).join('和') + ' ' + year + ' 年中报'

  function clearResult() {
    setResult(null)
    setComparisonError('')
    setShowDisclosures(false)
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!url.trim() || loading || importing || comparing) return
    setImporting(true)
    setImportError('')
    setNotice('')
    try {
      const report = await importInterimReport(url.trim())
      setReports(current => [report, ...current.filter(item => item.id !== report.id)])
      setNotice(report.company_name + ' ' + report.year + ' 年中报已导入。')
      setUrl('')
      clearResult()
    } catch (problem) {
      setImportError(problem instanceof Error ? problem.message : '导入失败，请检查链接后重试。')
    } finally {
      setImporting(false)
    }
  }

  async function compare() {
    if (!canCompare) return
    clearResult()
    setComparing(true)
    try {
      const answer = await askOnce(subject + '的合并经营现金流净额同比变化的原因是什么？')
      if (answer.refused || !answer.comparison) {
        setComparisonError(answer.answer)
      } else {
        setResult(answer)
      }
    } catch {
      setComparisonError('暂时无法读取对比结果，请重试。')
    } finally {
      setComparing(false)
    }
  }

  const comparison = result?.comparison
  const candidates = (comparison?.rows ?? []).flatMap(row => {
    const latest = row.cells.at(-1)
    if (!row.report_id || !latest?.public_source_url) return []
    return [{
      id: row.report_id, company_code: row.company_code, company_name: row.company_name,
      year: latest.year, source_url: latest.public_source_url.split('#')[0],
    }]
  })
  return (
    <main className="interim-workbench">
      <div className="interim-setup">
        <section className="interim-card" aria-labelledby="coverage-heading">
          <h2 id="coverage-heading">选择对比范围</h2>
          <label className="interim-period">中报年份
            <input type="number" min="2000" max="2099" step="1" value={year} disabled={comparing}
              onChange={event => { setYearInput(event.target.value); clearResult() }} />
          </label>
          <fieldset className="interim-companies" disabled={comparing}>
            <legend>公司</legend>
            {companies.map(company => (
              <div className="interim-company" key={company.code}>
                <label>
                  <input type="checkbox" checked={selected.includes(company.code)}
                    onChange={event => {
                      setSelected(event.target.checked ? [...selected, company.code] : selected.filter(code => code !== company.code))
                      clearResult()
                    }} />
                  <span>{company.name}<small>{company.code}</small></span>
                </label>
                {validYear && (company.report
                  ? <span className="interim-available">已导入</span>
                  : <span className="interim-missing">{loading ? '查询中…' : loadFailed ? '状态待确认' : '缺少中报'}</span>)}
              </div>
            ))}
          </fieldset>
          <button className="compare-run" type="button" disabled={!canCompare} onClick={() => void compare()}>
            {comparing ? '正在对比…' : '查看现金流对比'}
          </button>
          {!loading && loadFailed && <p className="error" role="alert">无法读取已有中报，请刷新页面重试。</p>}
          {!loading && validYear && missing.length > 0 && !loadFailed && (
            <p className="interim-note">请导入{missing.join('、')}的 {year} 年中报。</p>
          )}
        </section>
        <section className="interim-card" aria-labelledby="import-heading">
          <h2 id="import-heading">补充财报</h2>
          <p className="interim-note">在巨潮资讯打开贵州茅台或五粮液的半年度报告完整版，复制 PDF 地址。</p>
          <form className="interim-import" onSubmit={event => void submit(event)}>
            <label>巨潮资讯 PDF 直链
              <input type="url" required value={url} onChange={event => setUrl(event.target.value)}
                placeholder="https://static.cninfo.com.cn/finalpage/…" />
            </label>
            <button className="interim-secondary" disabled={loading || importing || comparing || !url.trim()}>
              {importing ? '正在导入…' : '导入中报'}
            </button>
          </form>
          <a href="https://www.cninfo.com.cn/" target="_blank" rel="noopener noreferrer">查找巨潮资讯公告 ↗</a>
          {notice && <p className="interim-available" role="status">{notice}</p>}
          {importError && <p className="error" role="alert">{importError}</p>}
        </section>
      </div>

      {comparisonError && <p className="error" role="alert">{comparisonError}</p>}
      {comparison && (
        <section className="interim-card interim-results" aria-labelledby="results-heading">
          <div className="interim-result-head">
            <div>
              <h2 id="results-heading">合并经营现金流净额</h2>
              <p className="interim-note">金额单位为亿元。本期和上年同期数据均来自各公司 {year} 年中报。</p>
            </div>
            <div className="interim-actions">
              <CopyTextButton label="复制周报摘要" successMessage="周报摘要已复制。"
                getText={() => weeklySummary(comparison)} />
              <ExcelCopy years={comparison.years} rows={comparison.rows} period={comparison.period} />
            </div>
          </div>
          <div className="interim-table-scroll" tabIndex={0} role="region" aria-label="现金流对比表">
            <table className="interim-table" aria-labelledby="results-heading">
              <thead>
                <tr>
                  <th scope="col">公司</th>
                  {comparison.years.map(period => <th key={period} scope="col">{period} 年上半年</th>)}
                  <th scope="col">同比</th>
                  <th scope="col">报表出处</th>
                </tr>
              </thead>
              <tbody>
                {comparison.rows.map(row => {
                  const cell = row.cells[row.cells.length - 1]
                  const source = result?.sources.find(item => item.company_code === row.company_code && item.page === cell.page)
                  const yoy = row.yoy_pct === null ? null : Number(row.yoy_pct)
                  return (
                    <tr key={row.company_code}>
                      <th scope="row">{row.company_name}</th>
                      {row.cells.map(value => (
                        <td key={value.year}>{amountFormat.format(Number(value.amount_yuan) / 100_000_000)}</td>
                      ))}
                      <td className={yoy === null || yoy === 0 ? undefined : yoy < 0 ? 'interim-down' : 'interim-available'}>
                        {yoy === null ? '—' : (yoy > 0 ? '+' : '') + row.yoy_pct + '%'}
                      </td>
                      <td>
                        <a href={source?.report_url ?? cell.public_source_url} target="_blank" rel="noopener noreferrer"
                          aria-label={row.company_name + '中报原文 P' + cell.page}>中报原文 · P{cell.page}</a>
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          {comparison.rows.some(row => Number(row.cells[0].amount_yuan) <= 0) && (
            <p className="interim-note">上年同期为负时以其绝对值为分母，为零时同比显示为「—」。</p>
          )}
          <div className="interim-actions">
            <button className="interim-secondary" type="button" disabled={!canCompare}
              aria-expanded={showDisclosures} aria-controls="interim-disclosures"
              onClick={() => setShowDisclosures(visible => !visible)}>
              {showDisclosures ? '收起变化原因' : '查看变化原因'}
            </button>
            <button className="interim-secondary" type="button"
              onClick={() => onAsk(subject + '的经营现金流净额' + (subjects.length > 1 ? '分别' : '') + '比上年同期多或少多少亿元？')}>
              继续问现金流
            </button>
          </div>
          <section id="interim-disclosures" className="interim-disclosures"
            aria-labelledby="interim-disclosure-heading" hidden={!showDisclosures}>
            <h3 id="interim-disclosure-heading">公司披露的变化原因</h3>
            <div className="interim-disclosure-grid">
              {comparison.rows.map(row => {
                const disclosure = comparison.disclosures?.find(item => item.company_code === row.company_code)
                return (
                  <article key={row.company_code}>
                    <h4>{row.company_name}</h4>
                    {disclosure ? (
                      <>
                        <blockquote>{disclosure.text}</blockquote>
                        <a href={disclosure.report_url} target="_blank" rel="noopener noreferrer"
                          aria-label={row.company_name + '披露原文 P' + disclosure.page}>披露原文 · P{disclosure.page}</a>
                        {' · '}
                        <a href={disclosure.public_source_url} target="_blank" rel="noopener noreferrer">巨潮资讯</a>
                      </>
                    ) : <p className="interim-note">中报中暂未定位到可核对的说明。</p>}
                  </article>
                )
              })}
            </div>
          </section>
        </section>
      )}
      <CashFlowFollowups candidates={candidates} modelSettings={modelSettings} />
    </main>
  )
}
