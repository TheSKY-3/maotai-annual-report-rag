import { useEffect, useState } from 'react'
import { fetchRevenueComparison, type RevenueComparisonData } from '../api'
import ExcelCopy from './ExcelCopy'

const noteExcerpts = import.meta.glob<string>('../assets/report-notes/*.png', { eager: true, import: 'default' })

const amountFormatter = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})
const impactFormatter = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
  signDisplay: 'exceptZero',
})

function formatImpact(yuan: string) {
  return impactFormatter.format(Number(yuan) / 100_000_000).replace('-', '−')
}

function comparisonMetrics(row: RevenueComparisonData['rows'][number]) {
  const metrics = [{ name: '营业收入', cells: row.revenue, change: row.yoy_pct }]
  if (row.operating_cash_flow && row.cash_flow_yoy_pct !== undefined) {
    metrics.push({ name: '经营现金流净额', cells: row.operating_cash_flow, change: row.cash_flow_yoy_pct })
  }
  if (row.sales_receipts && row.sales_receipts_yoy_pct !== undefined) {
    metrics.push({ name: '销售收款', cells: row.sales_receipts, change: row.sales_receipts_yoy_pct })
  }
  return metrics
}

export default function RevenueComparison() {
  const [data, setData] = useState<RevenueComparisonData | null>(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    const controller = new AbortController()
    fetchRevenueComparison(controller.signal).then(result => {
      if (!controller.signal.aborted) setData(result)
    }).catch(() => {
      if (!controller.signal.aborted) setFailed(true)
    })
    return () => controller.abort()
  }, [attempt])

  function retry() {
    setFailed(false)
    setAttempt(n => n + 1)
  }

  const companyMetrics = data?.rows.map(row => ({ row, metrics: comparisonMetrics(row) })) ?? []
  const exportRows = companyMetrics.flatMap(({ row, metrics }) => metrics.map(metric => ({
    company_name: row.company_name, metric: metric.name, cells: metric.cells, yoy_pct: metric.change,
  })))

  const hasSalesReceipts = data?.rows.some(row => row.sales_receipts && row.sales_receipts_yoy_pct !== undefined)

  return (
    <section className="revenue-comparison" aria-labelledby="revenue-comparison-title">
      <div className="revenue-comparison-heading">
        <h2 id="revenue-comparison-title">同业营收与经营现金流对比</h2>
        {data && <ExcelCopy years={data.years} rows={exportRows} />}
      </div>
      {failed ? (
        <div className="revenue-comparison-error">
          <span role="alert">同业对比加载失败。</span>
          <button type="button" className="compare-run" onClick={retry}>重试</button>
        </div>
      ) : data ? (
        <div className="revenue-comparison-scroll">
          <table aria-labelledby="revenue-comparison-title">
            <caption>
              经营现金流净额是经营活动收到的钱减去付出的钱。
              {hasSalesReceipts && '销售收款指销售商品、提供劳务收到的现金。'}
              金额取自合并报表，单位为亿元，点击可看原文。
            </caption>
            <thead>
              <tr>
                <th scope="col">指标</th>
                {data.years.map(year => <th key={year} scope="col">{year} 年</th>)}
                <th scope="col">同比</th>
              </tr>
            </thead>
            {companyMetrics.map(({ row, metrics }) => {
              const note = row.cash_flow_note
              const excerpt = note && noteExcerpts[`../assets/report-notes/${row.company_code}-${note.year}-p${note.page}.png`]
              const breakdown = row.cash_flow_breakdown
              const columnCount = data.years.length + 2
              return (
                <tbody key={row.company_code} aria-label={row.company_name}>
                  <tr><th scope="rowgroup" colSpan={columnCount}>{row.company_name}</th></tr>
                  {metrics.map(metric => (
                    <tr key={metric.name}>
                      <th scope="row">{metric.name}</th>
                      {metric.cells.map(cell => {
                        const amount = amountFormatter.format(Number(cell.amount_yuan) / 100_000_000)
                        return (
                          <td key={cell.year}>
                            <a className="amount-link" href={cell.source_url} target="_blank" rel="noopener noreferrer"
                              aria-label={`${row.company_name} ${cell.year} 年${metric.name} ${amount} 亿元，查看年报第 ${cell.page} 页`}>
                              {amount}
                            </a>
                          </td>
                        )
                      })}
                      <td>{metric.change}%</td>
                    </tr>
                  ))}
                  <tr>
                    <td className="cash-flow-note" colSpan={columnCount}>
                      {note ? (
                        <>
                          <strong>{note.kind === 'company_explanation' ? '公司解释' : '年报数据'}</strong>
                          <span>{note.text}</span>{' '}
                          <a href={note.source_url} target="_blank" rel="noopener noreferrer">
                            {note.year} 年报第 {note.page} 页
                          </a>
                          {excerpt && (
                            <details className="cash-flow-excerpt">
                              <summary>查看原文片段</summary>
                              <a href={excerpt} target="_blank" rel="noopener noreferrer" aria-label={`放大${row.company_name}年报原文片段`}>
                                <img src={excerpt} loading="lazy" alt={`${row.company_name} ${note.year} 年报第 ${note.page} 页经营现金流披露原文`} />
                              </a>
                            </details>
                          )}
                        </>
                      ) : '当前数据仅含营业收入。'}
                    </td>
                  </tr>
                  {breakdown && (
                    <tr>
                      <td className="cash-flow-note" colSpan={columnCount}>
                        <details className="cash-flow-breakdown">
                          <summary>经营现金流变动明细</summary>
                          <table aria-label={`${row.company_name}经营现金流变动明细`}>
                            <caption>
                              {data.years[1]} 年比 {data.years[0]} 年。正数拉高净额，负数压低净额。
                              各项按元计算，显示时四舍五入。
                            </caption>
                            <thead>
                              <tr>
                                <th scope="col">项目</th>
                                <th scope="col">对净额的影响（亿元）</th>
                              </tr>
                            </thead>
                            <tbody>
                              {breakdown.items.map(item => (
                                <tr key={item.label}>
                                  <th scope="row">
                                    {item.label}
                                    {' '}
                                    <a href={item.source_url} target="_blank" rel="noopener noreferrer"
                                      aria-label={`${item.label}，查看 ${item.year} 年报第 ${item.page} 页`}>
                                      第 {item.page} 页
                                    </a>
                                  </th>
                                  <td>{formatImpact(item.impact_yuan)}</td>
                                </tr>
                              ))}
                              <tr>
                                <th scope="row">其他项目合计</th>
                                <td>{formatImpact(breakdown.other_yuan)}</td>
                              </tr>
                            </tbody>
                            <tfoot>
                              <tr>
                                <th scope="row">经营现金流净额变动</th>
                                <td>{formatImpact(breakdown.total_yuan)}</td>
                              </tr>
                            </tfoot>
                          </table>
                        </details>
                      </td>
                    </tr>
                  )}
                </tbody>
              )
            })}
          </table>
        </div>
      ) : <p role="status">正在加载同业对比…</p>}
    </section>
  )
}
