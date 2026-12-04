import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import CashFlowFollowups from './CashFlowFollowups'

afterEach(() => vi.unstubAllGlobals())

it('保存中报的问题，导入三季报，记录决定并复制带出处的摘要', async () => {
  const reports = [{
    id: 'half', company_code: '000858', company_name: '五粮液',
    year: 2026, source_url: 'https://example.com/half.pdf',
  }]
  const quarterUrl = 'https://example.com/q3.pdf'
  let items: unknown[] = []
  const baseline = {
    report_id: 'half', page: 41, report_url: '/half.pdf#page=41',
    public_source_url: reports[0].source_url + '#page=41',
    current_yuan: '4000000000.00', previous_yuan: '10000000000.00', yoy_pct: '-60.00',
  }
  const latest = {
    report_id: 'q3', page: 9, report_url: '/q3.pdf#page=9',
    public_source_url: quarterUrl + '#page=9',
    current_yuan: '16000000000.00', previous_yuan: '20000000000.00', yoy_pct: '-20.00',
  }
  const base = {
    ...reports[0], id: 'item', metric: 'sales_cash', question: '回款能否改善？', baseline, disclosure: null,
  }
  const item = { ...base, latest: null, status: 'awaiting_report', decisions: [] }
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === '/reports/followups' && init?.method === 'POST') {
      expect(JSON.parse(String(init.body))).toEqual({
        report_id: 'half', metric: 'sales_cash', question: '回款能否改善？',
      })
      items = [item]
      return Response.json(item)
    }
    if (url === '/reports/followups') return Response.json(items)
    if (url === '/reports/followups/quarterly') {
      expect(JSON.parse(String(init?.body))).toEqual({ url: quarterUrl })
      items = [{ ...item, latest, status: 'awaiting_decision' }]
      return Response.json({ ...reports[0], id: 'q3' })
    }
    if (url === '/reports/followups/item/decision') {
      const body = JSON.parse(String(init?.body))
      expect(body).toEqual({ report_id: 'q3', action: 'review_forecast', reason: '回款仍低于上年同期。' })
      const saved = { ...item, latest, status: 'reviewed', decisions: [{
        ...body, saved_at: '2026-12-03T00:00:00Z', evidence_url: latest.public_source_url,
      }] }
      items = [saved]
      return Response.json(saved)
    }
    if (url === '/reports/followups/item/advice') {
      expect(JSON.parse(String(init?.body))).toEqual({ report_id: 'q3', backend: 'ollama' })
      return Response.json({
        report_id: 'q3', action: 'monitor',
        reason: '累计回款仍偏弱。',
        next_step: '核对年报中的销售收款。',
        reassess_when: '回款重新下滑时复核预测。',
        evidence: [{ ...latest, id: 'q3-cash-flow', label: '三季报合并现金流量表' }],
        quarter_delta: { current_yuan: '12000000000.00', previous_yuan: '10000000000.00', yoy_pct: '20.00' },
      })
    }
    throw new Error('Unexpected URL ' + url)
  })
  vi.stubGlobal('fetch', fetchMock)
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('navigator', { clipboard: { writeText } })

  const { unmount } = render(<CashFlowFollowups candidates={reports} modelSettings={{ backend: 'ollama' }} />)
  fireEvent.change(screen.getByRole('textbox', { name: '要验证的问题' }), { target: { value: '回款能否改善？' } })
  fireEvent.click(await screen.findByRole('button', { name: '保存跟踪事项' }))
  expect(await screen.findByText('待导入同年三季报')).toBeVisible()
  expect(screen.queryByRole('button', { name: '保存决定' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '生成复核建议' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: '生成一页报告' })).not.toBeInTheDocument()

  fireEvent.change(screen.getByRole('textbox', { name: '三季报 PDF 链接' }), { target: { value: quarterUrl } })
  fireEvent.click(screen.getByRole('button', { name: '导入三季报' }))
  const table = await screen.findByRole('table', { name: '回款能否改善？的财报对照' })
  expect(within(table).getByText('-60.00%')).toBeVisible()
  expect(within(table).getByText('-20.00%')).toBeVisible()
  expect(within(table).getByRole('link', { name: '前三季度原文 P9' })).toHaveAttribute('href', latest.report_url)
  fireEvent.click(screen.getByRole('button', { name: '复制待复核摘要' }))
  expect(await screen.findByText('已复制复核摘要。')).toBeVisible()
  expect(writeText).toHaveBeenLastCalledWith(expect.stringContaining('待负责人复核'))
  expect(writeText).toHaveBeenLastCalledWith(expect.stringContaining(latest.public_source_url))
  expect(writeText).toHaveBeenLastCalledWith(expect.stringContaining('上年同期 100.00 亿元'))
  expect(writeText).toHaveBeenLastCalledWith(expect.stringContaining('上年同期 200.00 亿元'))

  fireEvent.click(screen.getByRole('button', { name: '生成一页报告' }))
  const draft = await screen.findByRole('region', { name: '复核建议草稿' })
  expect(within(draft).getByText('核对年报中的销售收款。')).toBeVisible()
  expect(within(draft).getByRole('link', { name: /三季报合并现金流量表/ })).toHaveAttribute('href', latest.report_url)
  expect(screen.getByRole('combobox', { name: '负责人决定' })).toHaveValue('')
  const reportEditor = screen.getByRole('region', { name: '一页报告' })
  const preview = within(reportEditor).getByTitle('一页报告预览')
  expect(preview.getAttribute('srcdoc')).toContain('建议草稿')
  expect(preview.getAttribute('srcdoc')).toContain(latest.public_source_url)
  const plan = '核对年报 <四季度> 销售收款。'
  fireEvent.click(within(reportEditor).getByRole('button', { name: '编辑报告草稿' }))
  fireEvent.change(within(reportEditor).getByRole('textbox', { name: '下一步要查什么？' }), { target: { value: plan } })
  expect(preview.getAttribute('srcdoc')).toContain('核对年报 &lt;四季度&gt; 销售收款。')
  expect(fetchMock.mock.calls.filter(([url]) => url.endsWith('/advice'))).toHaveLength(1)
  fireEvent.click(within(draft).getByRole('button', { name: '带入决定表单' }))
  expect(screen.getByRole('combobox', { name: '负责人决定' })).toHaveValue('monitor')
  expect((screen.getByRole('textbox', { name: '决定依据' }) as HTMLTextAreaElement).value)
    .toContain('回款重新下滑时复核预测。')
  expect(fetchMock.mock.calls.some(([url]) => url.endsWith('/decision'))).toBe(false)

  fireEvent.change(screen.getByRole('combobox', { name: '负责人决定' }), { target: { value: 'review_forecast' } })
  fireEvent.change(screen.getByRole('textbox', { name: '决定依据' }), { target: { value: '回款仍低于上年同期。' } })
  fireEvent.click(screen.getByRole('button', { name: '保存决定' }))
  expect(await screen.findByText('已记录决定')).toBeVisible()
  expect(preview.getAttribute('srcdoc')).toContain('负责人决定')
  expect(preview.getAttribute('srcdoc')).toContain('回款仍低于上年同期。')
  expect(preview.getAttribute('srcdoc')).not.toContain('建议草稿')
  const confirmedHtml = preview.getAttribute('srcdoc')
  fireEvent.click(screen.getByRole('button', { name: '复制复核摘要' }))
  expect(await screen.findByText('已复制复核摘要。')).toBeVisible()
  expect(writeText).toHaveBeenLastCalledWith(expect.stringContaining('重审预测'))
  expect(writeText).toHaveBeenLastCalledWith(expect.stringContaining(latest.public_source_url))

  unmount()
  render(<CashFlowFollowups candidates={[]} modelSettings={{ backend: 'ollama' }} />)
  expect(await screen.findByText('已记录决定')).toBeVisible()
  expect(screen.getByText('回款仍低于上年同期。', { selector: '.followup-decision span' })).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '生成一页报告' }))
  expect(screen.getByTitle('一页报告预览').getAttribute('srcdoc')).toBe(confirmedHtml)
  expect(fetchMock.mock.calls.filter(([url]) => url.endsWith('/advice'))).toHaveLength(1)
})
