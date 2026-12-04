import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import SourceCard from './SourceCard'

describe('SourceCard', () => {
  it('显示五粮液现金流原文的专用红框图，即使答案没有可直接定位的数字', () => {
    const highlightUrl = '/cite_crop/cash-flow/000858-2025/17'
    render(<SourceCard source={{ company_code: '000858', year: 2025, page: 17, highlight_url: highlightUrl }}
      numbers={[]} defaultOpen />)
    expect(screen.getByAltText('坐标高亮：五粮液 2025年报 P17')).toHaveAttribute('src', highlightUrl)
    expect(screen.getByText('红框标出年报原文和计算用的报表数据')).toBeVisible()
  })
  it('显示五粮液年报出处和原文链接', () => {
    const link = 'https://pdf.dfcfw.com/pdf/H2_AN202604301821851584_1.pdf#page=7'
    render(<SourceCard source={{ company_code: '000858', year: 2025, page: 7, report_url: link }}
      numbers={['40,528,509,770.23']} defaultOpen />)
    expect(screen.getByText(/五粮液 2025年报 P7/)).toBeVisible()
    expect(screen.getByRole('link', { name: '查看年报原文' })).toHaveAttribute('href', link)
    const image = screen.getByAltText(/坐标高亮/) as HTMLImageElement
    expect(new URL(image.src).searchParams.get('company_code')).toBe('000858')
    expect(new URL(image.src).searchParams.get('number')).toBe('40,528,509,770.23')
  })

  it('中报证据链接到中报页，并跳过年报坐标图', () => {
    const reportUrl = '/reports/interim/test/pdf#page=34'
    const publicUrl = 'https://static.cninfo.com.cn/finalpage/2026-08-15/1225475868.PDF#page=34'
    render(<SourceCard source={{ company_code: '600519', year: 2026, page: 34,
      report_type: 'interim', report_url: reportUrl, public_source_url: publicUrl }}
      numbers={['706.91']} defaultOpen />)
    expect(screen.getByText(/贵州茅台 2026年中报 P34/)).toBeVisible()
    expect(screen.getByRole('link', { name: '查看中报原文' })).toHaveAttribute('href', reportUrl)
    expect(screen.getByRole('link', { name: '巨潮资讯披露' })).toHaveAttribute('href', publicUrl)
    expect(screen.queryByAltText(/坐标高亮/)).toBeNull()
  })

  it('显示出处标签与坐标高亮图地址', () => {
    render(<SourceCard source={{ year: 2024, page: 26 }} numbers={['680.93']} />)
    expect(screen.getByText(/证据 1 · 2024年报 P26/)).toBeInTheDocument()
    const img = screen.getByAltText(/坐标高亮/) as HTMLImageElement
    expect(img.src).toContain('/cite_crop?year=2024&page=26&number=680.93')
  })

  it('图加载失败时给出灰字说明并保留出处', () => {
    render(<SourceCard source={{ year: 2024, page: 26 }} numbers={['680.93']} />)
    fireEvent.error(screen.getByAltText(/坐标高亮/))
    expect(screen.queryByAltText(/坐标高亮/)).toBeNull()
    expect(screen.getByText(/这页暂时无法标出数字/)).toBeInTheDocument()
    expect(screen.getByText(/证据 1 · 2024年报 P26/)).toBeInTheDocument()
  })

  it('无数字时不请求坐标图', () => {
    render(<SourceCard source={{ year: 2024, page: 26 }} numbers={[]} />)
    expect(screen.queryByAltText(/坐标高亮/)).toBeNull()
  })

  it('defaultOpen 时不点击即见坐标核验说明与横带图', () => {
    render(<SourceCard source={{ year: 2024, page: 26 }} numbers={['680.93']} defaultOpen />)
    expect(screen.getByText('坐标核验 · 红框 = 答案引用的数字')).toBeVisible()
    expect(screen.getByAltText(/坐标高亮/)).toBeVisible()
    expect(screen.getByText('2024年报 P26 原文横带')).toBeVisible()
  })

  it('默认折叠时说明与图不可见', () => {
    render(<SourceCard source={{ year: 2024, page: 26 }} numbers={['680.93']} />)
    expect(screen.getByText('坐标核验 · 红框 = 答案引用的数字')).not.toBeVisible()
    expect(screen.getByAltText(/坐标高亮/)).not.toBeVisible()
  })

  it('页码直达命中显示徽章', () => {
    render(<SourceCard source={{ year: 2024, page: 26, direct: true }} numbers={[]} />)
    expect(screen.getByText('页码直达')).toBeInTheDocument()
    expect(screen.queryByText('最佳匹配')).toBeNull()
  })

  it('首张非直达显示最佳匹配', () => {
    render(<SourceCard source={{ year: 2024, page: 26 }} numbers={[]} />)
    expect(screen.getByText('最佳匹配')).toBeInTheDocument()
  })

  it('第二张非直达无徽章且序号为证据 2', () => {
    render(<SourceCard source={{ year: 2024, page: 34 }} numbers={[]} index={1} />)
    expect(screen.getByText(/证据 2 · 2024年报 P34/)).toBeInTheDocument()
    expect(screen.queryByText('最佳匹配')).toBeNull()
    expect(screen.queryByText('页码直达')).toBeNull()
  })

  it('默认展开的坐标图立即加载（eager），折叠时懒加载（lazy）', () => {
    const { rerender } = render(
      <SourceCard source={{ year: 2024, page: 26 }} numbers={['680.93']} defaultOpen />,
    )
    expect(screen.getByAltText(/坐标高亮/).getAttribute('loading')).toBe('eager')
    rerender(<SourceCard source={{ year: 2024, page: 26 }} numbers={['680.93']} />)
    expect(screen.getByAltText(/坐标高亮/).getAttribute('loading')).toBe('lazy')
  })
})
