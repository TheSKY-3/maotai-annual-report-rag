import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import App from './App'

afterEach(() => vi.unstubAllGlobals())

it('在首页提问后让用户选择估值假设，计算结果留在对话里', async () => {
  const baseline = {
    company_code: '000858', company_name: '五粮液', year: 2026, report_id: 'quarter',
    actual_revenue_yuan: '32858473964.34', actual_profit_yuan: '9710647471.03',
    prior_q4_revenue_yuan: '9890782115.26', prior_q4_profit_yuan: '2479705410.33', prior_q4_margin_pct: '25.07',
    shares: '3881608005', sources: [{ id: 'shares', label: '三季报股本', page: 6 }],
  }
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/conversations') {
      return Response.json(init?.method === 'POST' ? { id: 'chat' } : { conversations: [] })
    }
    if (url === '/conversations/chat/research') return Response.json({ ok: true })
    if (url.startsWith('/reports/scenarios/baseline')) return Response.json(baseline)
    if (url === '/reports/scenarios/calculate') {
      const inputs = JSON.parse(String(init?.body))
      return Response.json({ baseline, inputs, rows: [], notes: [], range: { low_yuan: '42.43', high_yuan: '80.94' } })
    }
    return Response.json([])
  })
  vi.stubGlobal('fetch', fetchMock)
  render(<App />)
  fireEvent.change(screen.getByRole('textbox', { name: '输入财报问题' }), {
    target: { value: '帮我测一下五粮液2026年的估值' },
  })
  fireEvent.click(screen.getByRole('button', { name: '发送' }))
  const choice = await screen.findByRole('button', { name: '用示例假设' })
  expect(fetchMock.mock.calls.some(([url]) => url === '/reports/scenarios/calculate')).toBe(false)
  fireEvent.click(choice)
  expect(await screen.findByText(/42\.43.*80\.94.*元\/股/)).toBeVisible()
  const details = screen.getByText('展开测算与财报出处').closest('details')!
  expect(details).not.toHaveAttribute('open')
  await waitFor(() => expect(fetchMock.mock.calls.some(([url, init]) =>
    url === '/conversations/chat/research' && String(init?.body).includes('42.43'))).toBe(true))
  expect(fetchMock.mock.calls.some(([url]) => url === '/ask/stream')).toBe(false)
})

it('复核缺少原预测时在对话里问并接受输入框回复，沿用上文的公司和年份', async () => {
  const source = { page: 8, report_url: '/report#page=8', public_source_url: 'https://example.com/report.pdf#page=8' }
  const fetchMock = vi.fn(async (url: string) => {
    if (url === '/reports/forecasts/preview') return Response.json({
      required_q4_yuan: '5393352528.97', required_q4_yoy_pct: '117.50',
      actual_yuan: '9710647471.03', prior_ytd_yuan: '6474551792.18',
      prior_q4_yuan: '2479705410.33', prior_annual_yuan: '8954257202.51',
      flat_annual_yuan: '12190352881.36', flat_gap_yuan: '-2913647118.64',
      latest_source: source, annual_source: source, suggestion: '核查假设', next_step: '查看销量',
    })
    if (url === '/conversations') return Response.json({ conversations: [{ id: 'chat', title: '上一次问答' }] })
    if (url === '/conversations/chat') return Response.json({ messages: [
      { role: 'user', content: '五粮液2026年中报经营现金流如何？', meta: {} },
      { role: 'assistant', content: '请查看公司中报。', meta: {} },
    ] })
    if (url === '/conversations/chat/research') return Response.json({ ok: true })
    return Response.json([])
  })
  vi.stubGlobal('fetch', fetchMock)
  render(<App />)
  await screen.findByText('请查看公司中报。')
  fireEvent.change(screen.getByRole('textbox', { name: '输入财报问题' }), {
    target: { value: '那要达到原归母净利润预测，四季度还要赚多少？' },
  })
  fireEvent.click(screen.getByRole('button', { name: '发送' }))
  const prompt = await screen.findByRole('group', { name: '五粮液 2026 年盈利预测复核' })
  expect(screen.getByText(/你原先预计五粮液 2026 年全年归母净利润是多少/)).toBeVisible()
  expect(within(prompt).queryByRole('combobox', { name: '预测指标' })).toBeNull()
  const amount = within(prompt).getByRole('textbox', { name: '原先预计的全年金额（亿元）' })
  expect(amount).toBeVisible()
  fireEvent.click(within(prompt).getByRole('button', { name: '填入研报示例 151.04 亿元' }))
  expect(amount).toHaveValue('151.04')
  expect(fetchMock.mock.calls.some(([url]) => url === '/reports/forecasts/preview')).toBe(false)
  fireEvent.change(screen.getByRole('textbox', { name: '输入财报问题' }), { target: { value: '151.04 亿元' } })
  fireEvent.click(screen.getByRole('button', { name: '发送' }))
  expect(await screen.findByText(/53\.93 亿元.*117\.50%/)).toBeVisible()
})
