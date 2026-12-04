import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import App from '../App'

afterEach(() => vi.unstubAllGlobals())

const quarterUrl = 'https://static.cninfo.com.cn/finalpage/2026-10-28/1225630063.PDF'
const annualUrl = 'https://pdf.dfcfw.com/pdf/H2_AN202604301821851584_1.pdf'
const review = {
  report_id: 'q3', actual_yuan: '9711000000.00', prior_ytd_yuan: '12000000000.00',
  prior_annual_yuan: '14480000000.00', prior_q4_yuan: '2480000000.00',
  required_q4_yuan: '5393000000.00', required_q4_yoy_pct: '117.46',
  flat_annual_yuan: '12191000000.00', flat_gap_yuan: '-2913000000.00',
  latest_source: { page: 8, report_url: '/reports/followups/quarterly/q3/pdf#page=8', public_source_url: quarterUrl + '#page=8' },
  annual_source: { page: 7, report_url: '/reports/annual/000858/2025/pdf#page=7', public_source_url: annualUrl + '#page=7' },
  suggestion: '优先重审预测', next_step: '核查四季度销量、价盘和收入确认节奏。',
}
const input = {
  company_code: '000858', year: 2026, metric: 'net_profit', target_yuan: '15104000000',
  source: '东吴证券中报点评', forecast_date: '2026-08-30', assumptions: '预计销售回暖。',
}
const pending = {
  ...input, id: 'one', company_name: '五粮液', review: null, evidence_error: '待导入同年三季报', decisions: [],
}
const ready = { ...pending, review, evidence_error: null }

function stubAppFetch(handle: (url: string, init?: RequestInit) => Response | undefined) {
  const mocked = vi.fn(async (url: string, init?: RequestInit) => {
    const response = handle(url, init)
    if (response) return response
    if (['/reports/interim', '/reports/followups'].includes(url)) return Response.json([])
    if (url === '/conversations') return Response.json({ conversations: [] })
    if (url === '/ready') return Response.json({ backend: 'ollama' })
    throw new Error('Unexpected URL ' + url)
  })
  vi.stubGlobal('fetch', mocked)
  render(<App />)
  expect(screen.getByRole('heading', { name: '财报研究助手' })).toBeVisible()
  fireEvent.click(screen.getByText('财报工具'))
  fireEvent.click(screen.getByRole('button', { name: '盈利预测复核' }))
  return mocked
}

it('保存旧版盈利预测，导入三季报，显示达标压力并记录有据可查的修订', async () => {
  let items: unknown[] = []
  const decisionBody = { report_id: 'q3', action: 'revise', revised_yuan: '12475000000', reason: '四季度目标压力过大。' }
  stubAppFetch((url, init) => {
    if (url === '/reports/forecasts' && init?.method === 'POST') {
      expect(JSON.parse(String(init.body))).toEqual(input)
      items = [pending]
      return Response.json(pending)
    }
    if (url === '/reports/forecasts') return Response.json(items)
    if (url === '/reports/followups/quarterly') {
      expect(JSON.parse(String(init?.body))).toEqual({ url: quarterUrl })
      items = [ready]
      return Response.json({ id: 'q3', company_code: '000858', company_name: '五粮液', year: 2026 })
    }
    if (url === '/reports/forecasts/one/decision' && init?.method === 'POST') {
      expect(JSON.parse(String(init.body))).toEqual(decisionBody)
      const saved = { ...ready, decisions: [{ ...decisionBody, saved_at: '2026-10-30T00:00:00Z', review }] }
      items = [saved]
      return Response.json(saved)
    }
  })
  expect(screen.getByRole('heading', { name: '盈利预测复核' })).toBeVisible()
  expect(await screen.findByText('尚未保存盈利预测。')).toBeVisible()
  fireEvent.change(screen.getByLabelText('公司'), { target: { value: input.company_code } })
  fireEvent.change(screen.getByLabelText('预测年度'), { target: { value: String(input.year) } })
  fireEvent.change(screen.getByLabelText('预测的是哪项数据？'), { target: { value: input.metric } })
  fireEvent.change(screen.getByLabelText('原全年预测（亿元）'), { target: { value: '151.04' } })
  fireEvent.change(screen.getByLabelText('谁做的预测？'), { target: { value: input.source } })
  fireEvent.change(screen.getByLabelText('预测发布或记录的日期'), { target: { value: input.forecast_date } })
  fireEvent.change(screen.getByLabelText('关键经营假设（选填）'), { target: { value: input.assumptions } })
  fireEvent.click(screen.getByRole('button', { name: '保存盈利预测' }))
  expect(await screen.findByText('待导入同年三季报')).toBeVisible()
  expect(screen.queryByRole('button', { name: '保存复核决定' })).not.toBeInTheDocument()

  fireEvent.change(screen.getByLabelText('三季报 PDF 链接'), { target: { value: quarterUrl } })
  fireEvent.click(screen.getByRole('button', { name: '导入三季报' }))
  const card = await screen.findByRole('article', { name: '五粮液 2026 年 归母净利润' })
  const table = within(card).getByRole('table', { name: '达标所需金额测算' })
  for (const value of ['97.11', '53.93', '24.80', '+117.46%', '121.91', '-29.13']) {
    expect(within(table).getByText(value)).toBeVisible()
  }
  expect(within(card).getByRole('link', { name: '三季报原文 P8' })).toHaveAttribute('href', review.latest_source.report_url)
  expect(within(card).getByRole('link', { name: '上年年报原文 P7' })).toHaveAttribute('href', review.annual_source.report_url)
  expect(within(card).getByText(review.next_step)).toBeVisible()
  fireEvent.change(within(card).getByLabelText('负责人决定'), { target: { value: 'revise' } })
  expect(within(card).getByRole('button', { name: '保存复核决定' })).toBeDisabled()
  fireEvent.change(within(card).getByLabelText('调整后全年预测（亿元）'), { target: { value: '124.75' } })
  fireEvent.change(within(card).getByLabelText('决定理由'), { target: { value: decisionBody.reason } })
  fireEvent.click(within(card).getByRole('button', { name: '保存复核决定' }))
  expect(await within(card).findByText(decisionBody.reason)).toBeVisible()
  expect(within(card).getByText('124.75 亿元')).toBeVisible()
})

it('拒绝精度超过十位的小数，按原始数字无浮点误差地保存超大金额', async () => {
  const fetchMock = stubAppFetch((url, init) => {
    if (url === '/reports/forecasts' && init?.method === 'POST') {
      expect(JSON.parse(String(init.body)).target_yuan).toBe('9007199254740993.01')
      return Response.json({ ...pending, target_yuan: '9007199254740993.01' })
    }
    if (url === '/reports/forecasts') return Response.json([])
  })
  await screen.findByText('尚未保存盈利预测。')
  fireEvent.change(screen.getByLabelText('公司'), { target: { value: input.company_code } })
  fireEvent.change(screen.getByLabelText('预测年度'), { target: { value: String(input.year) } })
  fireEvent.change(screen.getByLabelText('预测的是哪项数据？'), { target: { value: input.metric } })
  fireEvent.change(screen.getByLabelText('谁做的预测？'), { target: { value: input.source } })
  fireEvent.change(screen.getByLabelText('预测发布或记录的日期'), { target: { value: input.forecast_date } })
  fireEvent.change(screen.getByLabelText('原全年预测（亿元）'), { target: { value: '0.00000000001' } })
  expect(screen.getByRole('button', { name: '保存盈利预测' })).toBeDisabled()
  fireEvent.change(screen.getByLabelText('原全年预测（亿元）'), { target: { value: '90071992.5474099301' } })
  fireEvent.click(screen.getByRole('button', { name: '保存盈利预测' }))
  expect(await screen.findByRole('article', { name: '五粮液 2026 年 归母净利润' })).toBeVisible()
  expect(fetchMock.mock.calls.filter(([url, init]) => url === '/reports/forecasts' && init?.method === 'POST')).toHaveLength(1)
})

it('新证据报告与已保存决定不匹配时标记旧版本，仍允许根据新证据记录决定', async () => {
  stubAppFetch(url => {
    if (url === '/reports/forecasts') return Response.json([{
      ...ready, review: { ...review, report_id: 'updated-q3', required_q4_yoy_pct: null },
      decisions: [{ report_id: 'q3', action: 'maintain', revised_yuan: null, reason: '暂维持。',
        saved_at: '2026-10-30T00:00:00Z', review }],
    }])
  })
  expect(await screen.findByText('历史决定基于旧版财报，请复核新证据。')).toBeVisible()
  expect(screen.getByText('无法计算')).toBeVisible()
  expect(screen.getByText('暂维持。')).toBeVisible()
  expect(screen.getByLabelText('负责人决定')).toHaveValue('')
})

it('按接口的新到旧顺序展示两条历史决定，复制最新的决定及公开出处', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })
  stubAppFetch(url => {
    if (url === '/reports/forecasts') return Response.json([{
      ...ready,
      decisions: [
        { report_id: 'q3', action: 'revise', revised_yuan: '12475000000.00', reason: '新决定：修订至124.75亿元。',
          saved_at: '2026-10-31T00:00:00Z', review },
        { report_id: 'old-q3', action: 'maintain', revised_yuan: null, reason: '旧决定：暂维持。',
          saved_at: '2026-10-30T00:00:00Z', review: { ...review, report_id: 'old-q3' } },
      ],
    }])
  })
  const history = await screen.findByRole('region', { name: '复核决定历史' })
  expect(within(history).getAllByRole('listitem')[0]).toHaveTextContent('新决定：修订至124.75亿元。')
  expect(within(history).getAllByRole('listitem')[1]).toHaveTextContent('旧决定：暂维持。')
  expect(screen.queryByText('历史决定基于旧版财报，请复核新证据。')).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: '复制复核摘要' }))
  expect(await screen.findByText('已复制复核摘要。')).toBeVisible()
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining('新决定：修订至124.75亿元。'))
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining(quarterUrl + '#page=8'))
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining(annualUrl + '#page=7'))
  expect(writeText).not.toHaveBeenCalledWith(expect.stringContaining('旧决定：暂维持。'))
})

it('三季报 ID 未变而年度证据发生变化时提示重新复核', async () => {
  stubAppFetch(url => {
    if (url === '/reports/forecasts') return Response.json([{
      ...ready, review: { ...review, annual_source: { ...review.annual_source, page: 8 } },
      decisions: [{ report_id: 'q3', action: 'maintain', revised_yuan: null, reason: '旧证据下维持。',
        saved_at: '2026-10-30T00:00:00Z', review }],
    }])
  })
  expect(await screen.findByText('历史决定基于旧版财报，请复核新证据。')).toBeVisible()
  expect(screen.getByRole('heading', { name: '记录复核决定' })).toBeVisible()
})

it('重复保存完全相同的预测时只显示服务端返回的一条记录', async () => {
  stubAppFetch(url => {
    if (url === '/reports/forecasts') return Response.json([pending])
  })
  await screen.findByRole('article', { name: '五粮液 2026 年 归母净利润' })
  // Simulate an idempotent server response to the duplicate input.
  const mock = fetch as unknown as ReturnType<typeof vi.fn>
  mock.mockResolvedValueOnce(Response.json(pending))
  fireEvent.change(screen.getByLabelText('公司'), { target: { value: input.company_code } })
  fireEvent.change(screen.getByLabelText('预测年度'), { target: { value: String(input.year) } })
  fireEvent.change(screen.getByLabelText('预测的是哪项数据？'), { target: { value: input.metric } })
  fireEvent.change(screen.getByLabelText('谁做的预测？'), { target: { value: input.source } })
  fireEvent.change(screen.getByLabelText('预测发布或记录的日期'), { target: { value: input.forecast_date } })
  fireEvent.change(screen.getByLabelText('关键经营假设（选填）'), { target: { value: input.assumptions } })
  fireEvent.change(screen.getByLabelText('原全年预测（亿元）'), { target: { value: '151.04' } })
  fireEvent.click(screen.getByRole('button', { name: '保存盈利预测' }))
  expect(await screen.findByText('盈利预测已保存。')).toBeVisible()
  expect(screen.getAllByRole('article', { name: '五粮液 2026 年 归母净利润' })).toHaveLength(1)
})
