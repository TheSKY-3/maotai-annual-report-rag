import { useId } from 'react'
import type { PeerComparison } from '../api'

const amountFormat = new Intl.NumberFormat('zh-CN', {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
})

interface ChartPoint {
  key: string
  year: number
  company: string
  period: string
  value: number
  href: string
  source: string
}

function AmountLink({ point }: { point: ChartPoint }) {
  const amount = amountFormat.format(point.value)
  return <a className="chart-amount" href={point.href} target="_blank" rel="noopener noreferrer"
    aria-label={`${point.company} ${point.period} ${amount} 亿元，查看${point.source}原文`}
    title={`${point.source}原文`}>{amount}</a>
}

function ComparisonChart({ metric, points }: { metric: string; points: ChartPoint[] }) {
  const titleId = useId()
  const values = points.map(point => point.value)
  const minimum = Math.min(0, ...values)
  const maximum = Math.max(0, ...values)
  const span = maximum - minimum || 1
  const position = (value: number) => `${((value - minimum) / span) * 100}%`

  return (
    <figure className="comparison-chart" aria-labelledby={titleId}>
      <figcaption>
        <span id={titleId}>{metric}对比图</span>
        <span className="chart-unit">亿元</span>
      </figcaption>
      <ul className="chart-values">
        {points.map((point, index) => (
            <li key={point.key}>
              <span className="chart-label"><strong>{point.company}</strong><span>{point.period}</span></span>
              <div className="chart-track" aria-hidden="true">
                <span className="chart-bar" data-negative={point.value < 0}
                  style={{ left: position(Math.min(0, point.value)), width: `${Math.abs(point.value) / span * 100}%` }} />
                <span className="chart-axis" style={{ left: position(0) }}>
                  {index === points.length - 1 && <span className="chart-zero">0</span>}
                </span>
              </div>
              <AmountLink point={point} />
            </li>
        ))}
      </ul>
    </figure>
  )
}

function MetricLineChart({ metric, points }: { metric: string; points: ChartPoint[] }) {
  const titleId = useId()
  const values = points.map(point => point.value)
  const minimum = Math.min(0, ...values)
  const maximum = Math.max(0, ...values)
  const span = maximum - minimum || 1
  const firstYear = points[0].year
  const yearSpan = points[points.length - 1].year - firstYear || 1
  const y = (value: number) => 108 - ((value - minimum) / span) * 96
  const coordinates = points.map(point => ({ x: 8 + ((point.year - firstYear) / yearSpan) * 304, y: y(point.value) }))

  return (
    <figure className="comparison-chart metric-line-chart" aria-labelledby={titleId}>
      <figcaption>
        <span id={titleId}>{points[0].company}{metric}趋势图</span>
        <span className="chart-unit">亿元</span>
      </figcaption>
      <svg className="chart-line-plot" viewBox="0 0 320 120" aria-hidden="true">
        <line className="chart-line-zero" x1="8" x2="312" y1={y(0)} y2={y(0)} />
        <polyline className="chart-line-series" points={coordinates.map(point => `${point.x},${point.y}`).join(' ')} />
        {coordinates.map((point, index) => <circle key={points[index].year} cx={point.x} cy={point.y} r="3" />)}
      </svg>
      <ul className="chart-line-values">
        {points.map(point => <li key={point.key}><span>{point.period}</span><AmountLink point={point} /></li>)}
      </ul>
    </figure>
  )
}

export default function ComparisonCharts({ comparison }: { comparison: PeerComparison }) {
  const groups = new Map<string, ChartPoint[]>()
  const interim = comparison.period === 'interim'
  const latestYear = Math.max(...comparison.years)
  for (const row of comparison.rows) {
    const points = groups.get(row.metric) ?? []
    const cells = [...row.cells].sort((left, right) => left.year - right.year)
    for (const cell of cells) {
      if (!comparison.years.includes(cell.year) || !/^[+-]?\d+(?:\.\d+)?$/.test(cell.amount_yuan)
        || !/^https?:\/\//i.test(cell.public_source_url ?? '')) continue
      const value = Number(cell.amount_yuan) / 100_000_000
      if (!Number.isFinite(value)) continue
      points.push({
        key: `${row.company_code}-${cell.year}`,
        year: cell.year,
        company: row.company_name,
        period: `${cell.year} 年${interim ? '上半年' : ''}`,
        value,
        href: cell.public_source_url,
        source: `${interim ? latestYear : cell.year} 年${interim ? '中报' : '年报'} P${cell.page}`,
      })
    }
    groups.set(row.metric, points)
  }
  return [...groups].map(([metric, points]) => {
    if (points.length < 2) return null
    if (comparison.chart_type === 'line' && points.every(point => point.company === points[0].company)) {
      return <MetricLineChart key={metric} metric={metric} points={points} />
    }
    return <ComparisonChart key={metric} metric={metric} points={points} />
  })
}
