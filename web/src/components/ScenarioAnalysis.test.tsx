import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import App from '../App'
import { scenarioReportHtml } from './scenarioReport'
import type { ScenarioResult } from '../api'

const baseline = {
  company_code: '000858', company_name: '五粮液', year: 2026, report_id: 'q3',
  actual_revenue_yuan: '40000000000.00', actual_profit_yuan: '10000000000.00',
  prior_q4_revenue_yuan: '20000000000.00', prior_q4_profit_yuan: '5000000000.00',
  prior_q4_margin_pct: '25', shares: '4000000000',
  sources: [{ id: 's1', label: '三季报', page: 7, report_url: '/reports/q3/pdf#page=7', public_source_url: 'https://example.com/report.pdf#page=7' }],
}
const row = {
  q4_revenue_yuan: '20000000000', q4_profit_yuan: '5000000000', annual_revenue_yuan: '60000000000',
  annual_profit_yuan: '15000000000', eps_yuan: '3.75', valuation_yuan: '75.00', upside_pct: null,
  profit_gap_yuan: null, revenue_gap_yuan: null,
}

afterEach(() => vi.unstubAllGlobals())

function stubFetch(handle?: (url: string, init?: RequestInit) => Response | undefined) {
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const response = handle?.(url, init)
    if (response) return response
    if (['/reports/interim', '/reports/followups', '/reports/forecasts'].includes(url)) return Response.json([])
    if (url === '/conversations') return Response.json({ conversations: [] })
    if (url === '/ready') return Response.json({ backend: 'ollama' })
    if (url === '/reports/scenarios/baseline?company_code=000858&year=2026') return Response.json(baseline)
    if (url === '/reports/scenarios/calculate') return Response.json({ baseline, inputs: JSON.parse(String(init?.body)), rows: ['bear', 'base', 'bull'].map(name => ({ ...row, name })), notes: ['测算说明'], range: { low_yuan: '75.00', high_yuan: '75.00' } })
    throw new Error('Unexpected URL ' + url)
  }))
  render(<App />)
}

it('导航进入情景页，展示证据并按编辑后的假设测算，模型失败后保留结果', async () => {
  let volume = ''
  stubFetch((url, init) => {
    if (url === '/reports/scenarios/calculate') {
      const inputs = JSON.parse(String(init?.body))
      volume = inputs.scenarios[0].volume_pct
      return Response.json({ baseline, inputs, rows: ['bear', 'base', 'bull'].map(name => ({ ...row, name })), notes: ['测算说明'], range: { low_yuan: '75.00', high_yuan: '75.00' } })
    }
    if (url === '/reports/scenarios/advice') return Response.json({ detail: '模型暂不可用' }, { status: 503 })
  })
  fireEvent.click(screen.getByText('财报工具'))
  fireEvent.click(screen.getByRole('button', { name: '情景与估值' }))
  expect(await screen.findByRole('link', { name: '三季报 P7' })).toHaveAttribute('href', baseline.sources[0].report_url)
  expect(screen.getByText('示例假设', { exact: false })).toBeVisible()
  fireEvent.change(screen.getByLabelText('悲观 销量同比（%）'), { target: { value: '-12' } })
  fireEvent.click(screen.getByRole('button', { name: '计算情景估值' }))
  const table = await screen.findByRole('table', { name: '情景估值结果' })
  expect(within(table).getAllByText('3.75')).toHaveLength(3)
  expect(within(table).queryByText('相对参考价变化')).not.toBeInTheDocument()
  expect(volume).toBe('-12')
  fireEvent.click(screen.getByRole('button', { name: '生成证据分析' }))
  expect(await screen.findByRole('alert')).toHaveTextContent('模型暂不可用')
  expect(table).toBeVisible()
  expect(screen.getByRole('button', { name: '下载 HTML 报告' })).toBeEnabled()
})

it('从盈利预测复核进入情景页并继承可编辑的原全年预测与来源', async () => {
  let submitted: Record<string, string | null> = {}
  stubFetch((url, init) => {
    if (url === '/reports/forecasts') return Response.json([{
      id: 'f1', company_code: '000858', company_name: '五粮液', year: 2026, metric: 'net_profit', target_yuan: '15104000000',
      source: '东吴证券中报点评', forecast_date: '2026-08-30', assumptions: '', review: null, evidence_error: null, decisions: [],
    }])
    if (url === '/reports/scenarios/calculate') submitted = JSON.parse(String(init?.body))
  })
  fireEvent.click(screen.getByText('财报工具'))
  fireEvent.click(screen.getByRole('button', { name: '盈利预测复核' }))
  fireEvent.click(await screen.findByRole('button', { name: '进入情景与估值' }))
  expect(screen.getByLabelText('原全年归母净利润预测（亿元）')).toHaveValue('151.04')
  expect(screen.getByLabelText('原预测来源')).toHaveValue('东吴证券中报点评（2026-08-30）')
  await screen.findByRole('link', { name: '三季报 P7' })
  fireEvent.change(screen.getByLabelText('原全年归母净利润预测（亿元）'), { target: { value: '' } })
  fireEvent.click(screen.getByRole('button', { name: '计算情景估值' }))
  await screen.findByRole('table', { name: '情景估值结果' })
  expect(submitted).toMatchObject({ target_profit_yuan: null, forecast_source: null })
})

it('输入带日期和来源的市场价后，展示估值相对参考价的变化', async () => {
  let submitted: Record<string, string> = {}
  stubFetch((url, init) => {
    if (url === '/reports/scenarios/calculate') {
      const inputs = JSON.parse(String(init?.body))
      submitted = inputs
      return Response.json({
        baseline, inputs, rows: ['bear', 'base', 'bull'].map(name => ({ ...row, name, upside_pct: '25.00' })),
        notes: ['公式一', '公式二', '公式三', '公式四', '公式五', '公式六', '可估情景的估值都高于参考价。'],
        range: { low_yuan: '75.00', high_yuan: '75.00' },
      })
    }
  })
  fireEvent.click(screen.getByText('财报工具'))
  fireEvent.click(screen.getByRole('button', { name: '情景与估值' }))
  await screen.findByRole('link', { name: '三季报 P7' })
  const optionalPrice = screen.getByText('和某天的股价比较（选填）')
  expect(screen.getByLabelText('市场参考价（元/股）')).not.toBeVisible()
  fireEvent.click(optionalPrice)
  fireEvent.change(screen.getByLabelText('市场参考价（元/股）'), { target: { value: '60' } })
  expect(screen.getByRole('button', { name: '计算情景估值' })).toBeDisabled()
  fireEvent.change(screen.getByLabelText('参考价日期'), { target: { value: '2026-10-30' } })
  fireEvent.change(screen.getByLabelText('参考价来源'), { target: { value: '收盘价' } })
  fireEvent.click(screen.getByRole('button', { name: '计算情景估值' }))
  const table = await screen.findByRole('table', { name: '情景估值结果' })
  expect(within(table).getAllByText('+25.00%')).toHaveLength(3)
  expect(screen.getByText('市场参考价 · 2026-10-30')).toBeVisible()
  expect(screen.getByText('可估情景的估值都高于参考价。')).toBeVisible()
  expect(submitted).toMatchObject({ market_price: '60', market_date: '2026-10-30', market_source: '收盘价' })
})

it('独立 HTML 报告包含测算依据、安全的公开证据和可打印样式', () => {
  const result = {
    baseline: { ...baseline, company_name: '<script>bad()</script>', sources: [
      ...baseline.sources, { id: 'bad', label: '不可信链接', page: 9, report_url: '/report', public_source_url: 'javascript:bad()' },
    ] },
    inputs: {
      company_code: '000858', year: 2026, report_id: 'q3', shares: '4000000000', share_source: '<img src=bad>',
      market_price: '60', market_date: '2026-10-30', market_source: '收盘价',
      target_profit_yuan: null, target_revenue_yuan: null, forecast_source: null,
      scenarios: ['bear', 'base', 'bull'].map(name => ({ name, volume_pct: '0', price_pct: '0', margin_pct: '25', pe: '20', rationale: '示例<&>' })),
    },
    rows: ['bear', 'base', 'bull'].map(name => ({ ...row, name, upside_pct: '25.00' })), notes: ['测算说明'], range: { low_yuan: '75.00', high_yuan: '75.00' },
  } as ScenarioResult
  const html = scenarioReportHtml(result, null)
  const doc = new DOMParser().parseFromString(html, 'text/html')
  expect(doc.body.textContent).toContain('示例<&>')
  expect(doc.body.textContent).toContain('四季度营收 = 上年同期营收')
  expect(doc.body.textContent).toContain('+25.00%')
  expect(doc.querySelector('script, img, a[href^="javascript:"]')).toBeNull()
  expect(doc.querySelector('a[href="https://example.com/report.pdf#page=7"]')).not.toBeNull()
  expect(html).toContain('@media print')
})
