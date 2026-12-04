import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import App from './App'

afterEach(() => vi.unstubAllGlobals())

it('补齐中报，对比并复制带原文的周报摘要，再进入追问', async () => {
  const moutai = {
    id: 'maotai', company_code: '600519', company_name: '贵州茅台', year: 2026,
    source_url: 'https://static.cninfo.com.cn/finalpage/2026-08-15/1225475868.PDF',
  }
  const wuliangye = {
    id: 'wuliangye', company_code: '000858', company_name: '五粮液', year: 2026,
    source_url: 'https://static.cninfo.com.cn/finalpage/2026-08-29/1225531252.PDF',
  }
  const evidence = wuliangye.source_url + '#page=42'
  const meta = {
    answer: '经营现金流对比', refused: false, route: 'interim_cash_flow',
    sources: [{ year: 2026, page: 42, company_code: '000858', report_type: 'interim',
      public_source_url: evidence, report_url: '/reports/interim/wuliangye/pdf#page=42' }],
    comparison: {
      period: 'interim', years: [2025, 2026], conclusion: '',
      rows: [{
        company_code: '600519', company_name: '贵州茅台', metric: '经营现金流净额', yoy_pct: '438.84',
        cells: [
          { year: 2025, page: 34, amount_yuan: '13119061031.33', public_source_url: moutai.source_url + '#page=34' },
          { year: 2026, page: 34, amount_yuan: '70690750119.06', public_source_url: moutai.source_url + '#page=34' },
        ],
      }, { company_code: '000858', company_name: '五粮液', metric: '经营现金流净额', yoy_pct: '-106.92',
        cells: [
          { year: 2025, page: 42, amount_yuan: '31136736628.58', public_source_url: evidence },
          { year: 2026, page: 42, amount_yuan: '-2153568792.32', public_source_url: evidence },
        ] }],
    },
  }
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/reports/interim') return Response.json(init?.method === 'POST' ? wuliangye : [moutai])
    if (url === '/ask') {
      const question = JSON.parse(String(init?.body)).question
      if (!question.includes('原因')) return Response.json(meta)
      return Response.json({
        ...meta,
        comparison: { ...meta.comparison, disclosures: [{
          company_code: '000858', page: 7, text: '主要系收款政策调整。',
          report_url: '/reports/interim/wuliangye/pdf#page=7',
          public_source_url: wuliangye.source_url + '#page=7',
        }] },
      })
    }
    if (url === '/conversations') return Response.json({ conversations: [] })
    if (url === '/reports/followups') return Response.json([])
    return Response.json({ backend: 'ollama' })
  })
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('navigator', { clipboard: { writeText } })

  render(<App />)
  fireEvent.click(screen.getByText('财报工具'))
  fireEvent.click(screen.getByRole('button', { name: '财报对比' }))
  expect(screen.getByRole('heading', { name: '财报对比' })).toBeVisible()
  expect(await screen.findByText('缺少中报')).toBeVisible()
  const compare = screen.getByRole('button', { name: '查看现金流对比' })
  expect(compare).toBeDisabled()
  expect(screen.queryByRole('textbox', { name: '半年度报告 PDF 链接' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '补充财报' }))

  fireEvent.change(screen.getByRole('textbox', { name: '半年度报告 PDF 链接' }), {
    target: { value: wuliangye.source_url },
  })
  fireEvent.click(screen.getByRole('button', { name: '导入中报' }))
  expect(await screen.findByText('五粮液 2026 年中报已导入。')).toBeVisible()
  expect(compare).toBeEnabled()
  fireEvent.click(compare)
  const table = await screen.findByRole('table')
  expect(within(table).getByText('+438.84%')).toBeVisible()
  expect(within(table).getByText('2025 年上半年')).toBeVisible()
  expect(within(table).getByText('-21.54')).toBeVisible()
  expect(within(table).getByText('-106.92%')).toBeVisible()
  expect(within(table).getByText('转负')).toBeVisible()
  expect(within(table).getByRole('link', { name: '五粮液中报原文 P42' }))
    .toHaveAttribute('href', '/reports/interim/wuliangye/pdf#page=42')

  expect(screen.queryByRole('region', { name: '公司披露的变化原因' })).not.toBeInTheDocument()
  const copySummary = screen.getByRole('button', { name: '复制周报摘要' })
  writeText.mockRejectedValueOnce(new Error('clipboard unavailable'))
  fireEvent.click(copySummary)
  expect(await screen.findByRole('alert')).toHaveTextContent('复制失败')
  fireEvent.click(copySummary)
  expect(await screen.findByText('周报摘要已复制。')).toBeVisible()
  expect(writeText).toHaveBeenLastCalledWith([
    '2026 年上半年，贵州茅台合并经营现金流净额为 706.91 亿元，同比增长 438.84%。',
    '中报中暂未定位到可核对的原因说明。',
    '金额原文（第 34 页） ' + moutai.source_url + '#page=34',
    '',
    '2026 年上半年，五粮液合并经营现金流净额为 -21.54 亿元，同比下降 106.92%，由正转负。',
    '公司披露「主要系收款政策调整。」',
    '金额原文（第 42 页） ' + evidence,
    '原因原文（第 7 页） ' + wuliangye.source_url + '#page=7',
  ].join('\n'))

  fireEvent.click(screen.getByRole('button', { name: '复制到 Excel' }))
  expect(await screen.findByText('已复制，可直接粘贴到 Excel。')).toBeVisible()
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining('2025 年上半年（亿元）'))
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining(evidence))

  fireEvent.click(screen.getByRole('button', { name: '查看变化原因' }))
  const disclosures = await screen.findByRole('region', { name: '公司披露的变化原因' })
  expect(within(disclosures).getByText('主要系收款政策调整。')).toBeVisible()
  expect(within(disclosures).getByText('中报中暂未定位到可核对的说明。')).toBeVisible()
  expect(within(disclosures).getByRole('link', { name: '五粮液披露原文 P7' }))
    .toHaveAttribute('href', '/reports/interim/wuliangye/pdf#page=7')
  expect(within(table).getByText('-106.92%')).toBeVisible()
  expect(fetchMock.mock.calls.filter(([url]) => url === '/ask')).toHaveLength(1)

  fireEvent.click(screen.getByRole('button', { name: '继续问现金流' }))
  expect(screen.getByRole('textbox', { name: '输入财报问题' }))
    .toHaveValue('贵州茅台和五粮液 2026 年中报的经营现金流净额分别比上年同期多或少多少亿元？')
})

it('已有两份最近中报时打开首页即展示现金流表', async () => {
  const reports = [
    { id: 'a', company_code: '600519', company_name: '贵州茅台', year: 2026 },
    { id: 'b', company_code: '000858', company_name: '五粮液', year: 2026 },
  ]
  const fetchMock = vi.fn(async (url: string) => {
    if (url === '/reports/interim') return Response.json(reports)
    if (url === '/reports/followups') return Response.json([])
    if (url === '/conversations') return Response.json({ conversations: [] })
    if (url === '/ask') return Response.json({
      refused: false, sources: [], comparison: { period: 'interim', years: [2025, 2026], rows: [] },
    })
    return Response.json({ backend: 'ollama' })
  })
  vi.stubGlobal('fetch', fetchMock)
  render(<App />)
  fireEvent.click(screen.getByText('财报工具'))
  fireEvent.click(screen.getByRole('button', { name: '财报对比' }))
  expect(await screen.findByRole('table', { name: '合并经营现金流净额' })).toBeVisible()
  expect(fetchMock.mock.calls.filter(([url]) => url === '/ask')).toHaveLength(1)
  expect(screen.queryByRole('button', { name: '云端 DeepSeek' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '生成模型' }))
  expect(screen.getByRole('button', { name: '云端 DeepSeek' })).toBeVisible()
})
