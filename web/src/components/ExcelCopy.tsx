import { useState } from 'react'
import type { ComparisonExportRow } from '../api'

interface ExcelCopyProps {
  years: number[]
  rows: ComparisonExportRow[]
  conclusion?: string
  label?: string
  period?: 'interim' | null
}

export default function ExcelCopy({ years, rows, conclusion, period, label = '复制到 Excel' }: ExcelCopyProps) {
  const [status, setStatus] = useState<'idle' | 'pending' | 'copied' | 'failed'>('idle')
  if (!rows.length || rows.some(row => row.cells.length !== years.length
    || row.cells.some(cell => !cell.public_source_url))) return null

  async function copyToExcel() {
    setStatus('pending')
    const showYoy = period === 'interim' || rows.some(row => row.yoy_pct !== null)
    const dateLabel = (year: number) => year + (period === 'interim' ? ' 年上半年' : ' 年')
    const reportYear = years[years.length - 1]
    const headings = ['公司', '指标', ...years.map(year => dateLabel(year) + '（亿元）')]
    if (showYoy) headings.push('同比')
    headings.push(...years.map(year => period === 'interim'
      ? dateLabel(year) + '数据出处（' + reportYear + ' 年中报）'
      : dateLabel(year) + '年报出处'))
    if (conclusion) headings.push('结论')

    const values = rows.map((row, index) => {
      const cells = [row.company_name, row.metric,
        ...row.cells.map(cell => (Number(cell.amount_yuan) / 100_000_000).toFixed(2))]
      if (showYoy) cells.push(row.yoy_pct === null ? '' : `${row.yoy_pct}%`)
      cells.push(...row.cells.map(cell => cell.public_source_url ?? ''))
      if (conclusion) cells.push(index === 0 ? conclusion : '')
      return cells
    })
    try {
      await navigator.clipboard.writeText([headings, ...values].map(row => row.join('\t')).join('\n'))
      setStatus('copied')
    } catch {
      setStatus('failed')
    }
  }

  return (
    <div>
      <button type="button" className="revenue-copy" disabled={status === 'pending'} onClick={copyToExcel}>
        {label}
      </button>
      {status === 'copied' && <p className="revenue-copy-status" role="status">已复制，可直接粘贴到 Excel。</p>}
      {status === 'failed' && <p className="revenue-copy-status" role="alert">复制失败。请检查浏览器的剪贴板权限后重试。</p>}
    </div>
  )
}
