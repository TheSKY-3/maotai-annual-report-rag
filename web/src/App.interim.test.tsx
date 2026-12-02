import { fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import App from './App'

afterEach(() => vi.unstubAllGlobals())

it('从首页补齐中报，对比和复制同期间证据，并带报告期进入追问', async () => {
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
    if (url === '/ask') return Response.json(meta)
    if (url === '/conversations') return Response.json({ conversations: [] })
    return Response.json({ backend: 'ollama' })
  })
  const writeText = vi.fn().mockResolvedValue(undefined)
  vi.stubGlobal('fetch', fetchMock)
  vi.stubGlobal('navigator', { clipboard: { writeText } })

  render(<App />)
  expect(screen.getByRole('heading', { name: '财报对比' })).toBeVisible()
  expect(await screen.findByText('缺少中报')).toBeVisible()
  const compare = screen.getByRole('button', { name: '查看现金流对比' })
  expect(compare).toBeDisabled()

  fireEvent.change(screen.getByRole('textbox', { name: '巨潮资讯 PDF 直链' }), {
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
  expect(within(table).getByRole('link', { name: '五粮液中报原文 P42' }))
    .toHaveAttribute('href', '/reports/interim/wuliangye/pdf#page=42')

  fireEvent.click(screen.getByRole('button', { name: '复制到 Excel' }))
  expect(await screen.findByText('已复制，可直接粘贴到 Excel。')).toBeVisible()
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining('2025 年上半年（亿元）'))
  expect(writeText).toHaveBeenCalledWith(expect.stringContaining(evidence))

  fireEvent.click(screen.getByRole('button', { name: '继续问现金流' }))
  expect(screen.getByRole('textbox', { name: '输入财报问题' }))
    .toHaveValue('贵州茅台和五粮液 2026 年中报的经营现金流净额分别比上年同期多或少多少亿元？')
})
