import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import CompareView from './CompareView'

afterEach(() => vi.unstubAllGlobals())

const reports = [
  {
    company_code: '600519', company_name: '贵州茅台', yoy_pct: '-1.21',
    revenue: [
      { year: 2024, amount_yuan: '170899152276.34', page: 5, source_url: '/compare/revenue/reports/600519-2024#page=5' },
      { year: 2025, amount_yuan: '168838102514.79', page: 6, source_url: '/compare/revenue/reports/600519-2025#page=6' },
    ],
    cash_flow_yoy_pct: '-33.46',
    operating_cash_flow: [
      { year: 2024, amount_yuan: '92463692168.43', page: 5, source_url: '/compare/revenue/reports/600519-2024#page=5' },
      { year: 2025, amount_yuan: '61522204989.35', page: 6, source_url: '/compare/revenue/reports/600519-2025#page=6' },
    ],
    sales_receipts_yoy_pct: '0.74',
    sales_receipts: [
      { year: 2024, amount_yuan: '182645203339.89', page: 66, source_url: '/compare/revenue/reports/600519-2024#page=66' },
      { year: 2025, amount_yuan: '183990403487.80', page: 64, source_url: '/compare/revenue/reports/600519-2025#page=64' },
    ],
    cash_flow_note: { kind: 'company_explanation', text: '不可随时支取的同业存款增加。', year: 2025, page: 6, source_url: '/compare/revenue/reports/600519-2025#page=6' },
    cash_flow_breakdown: {
      total_yuan: '-30941487179.08', other_yuan: '-148895554.76',
      items: [
        { label: '存放中央银行和同业款项净增加额', impact_yuan: '-17432511513.01', year: 2025, page: 65, source_url: '/compare/revenue/reports/600519-2025#page=65' },
        { label: '客户存款和同业存放款项净增加额', impact_yuan: '-16159477748.97', year: 2025, page: 64, source_url: '/compare/revenue/reports/600519-2025#page=64' },
        { label: '收到其他与经营活动有关的现金', impact_yuan: '1454197489.75', year: 2025, page: 65, source_url: '/compare/revenue/reports/600519-2025#page=65' },
        { label: '销售商品、提供劳务收到的现金', impact_yuan: '1345200147.91', year: 2025, page: 64, source_url: '/compare/revenue/reports/600519-2025#page=64' },
      ],
    },
  },
  {
    company_code: '000858', company_name: '五粮液', yoy_pct: '-54.55',
    revenue: [
      { year: 2024, amount_yuan: '89175178322.70', page: 7, source_url: '/compare/revenue/reports/000858-2024#page=7' },
      { year: 2025, amount_yuan: '40528509770.23', page: 7, source_url: '/compare/revenue/reports/000858-2025#page=7' },
    ],
    cash_flow_yoy_pct: '-12.47',
    operating_cash_flow: [
      { year: 2024, amount_yuan: '33939755192.78', page: 7, source_url: '/compare/revenue/reports/000858-2024#page=7' },
      { year: 2025, amount_yuan: '29706259919.13', page: 7, source_url: '/compare/revenue/reports/000858-2025#page=7' },
    ],
    sales_receipts_yoy_pct: '-10.28',
    sales_receipts: [
      { year: 2024, amount_yuan: '101868590728.87', page: 64, source_url: '/compare/revenue/reports/000858-2024#page=64' },
      { year: 2025, amount_yuan: '91400295974.06', page: 59, source_url: '/compare/revenue/reports/000858-2025#page=59' },
    ],
    cash_flow_note: { kind: 'reported_figures', text: '经营活动现金流入同比下降 10.00%。', year: 2025, page: 17, source_url: '/compare/revenue/reports/000858-2025#page=17' },
  },
]

it('shows both companies, the year-on-year change, and a source link for each amount', async () => {
  vi.stubGlobal('fetch', async (url: string) => url === '/compare/revenue'
    ? Response.json({ years: [2024, 2025], rows: reports })
    : new Response(null, { status: 404 }))

  render(<CompareView backend="cloud" apiKey="" forceAgent={false} />)
  const table = within(await screen.findByRole('table', { name: '同业营收与经营现金流对比' }))
  expect(table.getByText('贵州茅台')).toBeInTheDocument()
  expect(table.getByText('五粮液')).toBeInTheDocument()
  expect(table.getByText('-1.21%')).toBeInTheDocument()
  expect(table.getByText('-54.55%')).toBeInTheDocument()
  expect(table.getByText('-33.46%')).toBeInTheDocument()
  expect(table.getByText('-12.47%')).toBeInTheDocument()
  for (const row of reports) {
    const group = within(table.getByRole('rowgroup', { name: row.company_name }))
    for (const [metric, cells] of [['营业收入', row.revenue], ['经营现金流净额', row.operating_cash_flow]] as const) {
      const metricRow = within(group.getByRole('row', { name: new RegExp(`^${metric} `) }))
      expect(metricRow.getAllByRole('link').map(link => link.getAttribute('href'))).toEqual(cells.map(c => c.source_url))
    }
    const receipts = within(group.getByRole('row', { name: /销售收款/ }))
    expect(receipts.getByText(`${row.sales_receipts_yoy_pct}%`)).toBeInTheDocument()
    expect(receipts.getAllByRole('link').map(link => link.getAttribute('href'))).toEqual(
      row.sales_receipts.map(cell => cell.source_url),
    )
    expect(group.getByText(row.cash_flow_note.text)).toBeInTheDocument()
    expect(group.getByText(row.cash_flow_note.kind === 'company_explanation' ? '公司解释' : '年报数据')).toBeInTheDocument()
    expect(group.getByRole('link', { name: new RegExp('^2025 年报第 ' + row.cash_flow_note.page + ' 页$') }))
      .toHaveAttribute('href', row.cash_flow_note.source_url)
    const toggle = group.getByText('查看原文片段')
    expect(toggle.closest('details')).not.toHaveAttribute('open')
    fireEvent.click(toggle)
    const image = group.getByRole('img', { name: `${row.company_name} ${row.cash_flow_note.year} 年报第 ${row.cash_flow_note.page} 页经营现金流披露原文` })
    expect(image).toHaveAttribute('src', expect.stringContaining(`${row.company_code}-2025-p${row.cash_flow_note.page}`))
    expect(image.closest('a')).toHaveAttribute('href', image.getAttribute('src'))
  }
  expect(table.getByRole('link', { name: /贵州茅台.*经营现金流净额.*615\.22/ })).toBeInTheDocument()
  expect(table.getByRole('link', { name: /贵州茅台 2025 年销售收款 1,839\.90/ })).toBeInTheDocument()
  expect(table.getByRole('link', { name: /五粮液 2025 年销售收款 914\.00/ })).toBeInTheDocument()
  expect(table.getByRole('link', { name: /405\.29/ })).toBeInTheDocument()
  const moutai = within(table.getByRole('rowgroup', { name: '贵州茅台' }))
  const breakdownToggle = moutai.getByText('经营现金流变动明细')
  expect(breakdownToggle.closest('details')).not.toHaveAttribute('open')
  fireEvent.click(breakdownToggle)
  expect(breakdownToggle.closest('details')).toHaveAttribute('open')
  const breakdown = within(moutai.getByRole('table', { name: '贵州茅台经营现金流变动明细' }))
  const bankDeposits = within(breakdown.getByRole('row', { name: /存放中央银行和同业款项/ }))
  expect(bankDeposits.getByText('−174.33')).toBeInTheDocument()
  expect(bankDeposits.getByRole('link')).toHaveAttribute('href', '/compare/revenue/reports/600519-2025#page=65')
  expect(breakdown.getByRole('row', { name: /销售商品.*\+13\.45/ })).toBeInTheDocument()
  expect(breakdown.getByRole('row', { name: /其他项目合计.*−1\.49/ })).toBeInTheDocument()
  expect(breakdown.getByRole('row', { name: /经营现金流净额变动.*−309\.41/ })).toBeInTheDocument()
})

it('lets the user retry when the comparison request fails', async () => {
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(new Response(null, { status: 503 }))
    .mockResolvedValueOnce(Response.json({ years: [2024, 2025], rows: [] })))

  render(<CompareView backend="cloud" apiKey="" forceAgent={false} />)
  await screen.findByRole('alert')
  fireEvent.click(screen.getByRole('button', { name: '重试' }))
  expect(await screen.findByRole('table')).toBeInTheDocument()
})

it('copies the comparison as numeric cells with shareable report links and reports clipboard errors', async () => {
  const moutai2024 = 'https://static.cninfo.com.cn/finalpage/2025-04-03/1222993920.PDF'
  const moutai2025 = 'https://static.cninfo.com.cn/finalpage/2026-04-17/1225114741.PDF'
  const wuliangye2024 = 'https://pdf.dfcfw.com/pdf/H2_AN202504251662335463_1.pdf'
  const wuliangye2025 = 'https://pdf.dfcfw.com/pdf/H2_AN202604301821851584_1.pdf'
  const rows = reports.map(row => {
    const publicReports = row.company_code === '600519' ? [moutai2024, moutai2025] : [wuliangye2024, wuliangye2025]
    const addPublicSources = (cells: typeof row.revenue) => cells.map((cell, i) => ({
      ...cell, public_source_url: `${publicReports[i]}#page=${cell.page}`,
    }))
    return {
      ...row,
      revenue: addPublicSources(row.revenue),
      operating_cash_flow: addPublicSources(row.operating_cash_flow),
      sales_receipts: addPublicSources(row.sales_receipts),
    }
  })
  const clipboard = { writeText: vi.fn<(text: string) => Promise<void>>().mockRejectedValueOnce(new Error('Denied')).mockResolvedValueOnce(undefined) }
  const previousClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard')
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: clipboard })
  vi.stubGlobal('fetch', async () => Response.json({ years: [2024, 2025], rows }))

  try {
    render(<CompareView backend="cloud" apiKey="" forceAgent={false} />)
    const copy = await screen.findByRole('button', { name: '复制到 Excel' })
    fireEvent.click(copy)
    expect(await screen.findByRole('alert')).toHaveTextContent('复制失败')
    fireEvent.click(copy)
    expect(await screen.findByText('已复制，可直接粘贴到 Excel。')).toBeInTheDocument()
    expect(clipboard.writeText.mock.lastCall?.[0].split('\n').map(line => line.split('\t'))).toEqual([
      ['公司', '指标', '2024 年（亿元）', '2025 年（亿元）', '同比', '2024 年年报出处', '2025 年年报出处'],
      ['贵州茅台', '营业收入', '1708.99', '1688.38', '-1.21%', moutai2024 + '#page=5', moutai2025 + '#page=6'],
      ['贵州茅台', '经营现金流净额', '924.64', '615.22', '-33.46%', moutai2024 + '#page=5', moutai2025 + '#page=6'],
      ['贵州茅台', '销售收款', '1826.45', '1839.90', '0.74%', moutai2024 + '#page=66', moutai2025 + '#page=64'],
      ['五粮液', '营业收入', '891.75', '405.29', '-54.55%', wuliangye2024 + '#page=7', wuliangye2025 + '#page=7'],
      ['五粮液', '经营现金流净额', '339.40', '297.06', '-12.47%', wuliangye2024 + '#page=7', wuliangye2025 + '#page=7'],
      ['五粮液', '销售收款', '1018.69', '914.00', '-10.28%', wuliangye2024 + '#page=64', wuliangye2025 + '#page=59'],
    ])
  } finally {
    if (previousClipboard) Object.defineProperty(navigator, 'clipboard', previousClipboard)
    else Reflect.deleteProperty(navigator, 'clipboard')
  }
})

it('keeps the revenue table readable when a running server still has the older data', async () => {
  vi.stubGlobal('fetch', async () => Response.json({ years: [2024, 2025], rows: [{
    company_code: '600519', company_name: '贵州茅台', yoy_pct: '-1.21',
    revenue: [
      { year: 2024, amount_yuan: '170899152276.34', page: 5, source_url: '/compare/revenue/reports/600519-2024#page=5' },
      { year: 2025, amount_yuan: '168838102514.79', page: 6, source_url: '/compare/revenue/reports/600519-2025#page=6' },
    ],
  }] }))
  render(<CompareView backend="cloud" apiKey="" forceAgent={false} />)
  const table = within(await screen.findByRole('table'))
  expect(table.getByRole('link', { name: /营业收入.*1,688.38/ })).toBeInTheDocument()
  expect(table.getByText('当前数据仅含营业收入。')).toBeInTheDocument()
  expect(table.queryByRole('row', { name: /销售收款/ })).not.toBeInTheDocument()
  expect(table.queryByText('经营现金流变动明细')).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '复制到 Excel' })).not.toBeInTheDocument()
})
