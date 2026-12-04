import { render, screen } from '@testing-library/react'
import { expect, it } from 'vitest'
import AnswerText from './AnswerText'
import AnswerBody from './AnswerBody'

it('渲染重点金额和标题，保留出处，并把模型返回的标签当作普通文字', () => {
  const { container } = render(<AnswerText text={'## 营收变化\n**减少了 2,089,898,067.34 元** [来源: 2024年报 P63]\n<img src=x onerror=alert(1)>'} />)
  expect(screen.getByText('减少了 2,089,898,067.34 元').tagName).toBe('STRONG')
  expect(screen.getByText('营收变化').tagName).toBe('STRONG')
  expect(screen.getByText(/2024年报 P63/)).toHaveClass('cite-pill')
  expect(container.querySelector('img')).toBeNull()
  expect(container).not.toHaveTextContent('**')
})

it('流式回答缺闭合标记时也不显示格式星号，保留公式中的乘号', () => {
  const { container, rerender } = render(<AnswerText text="**减少了 2,089" />)
  expect(container).toHaveTextContent('减少了 2,089')
  expect(container).not.toHaveTextContent('**')
  rerender(<AnswerText text="* 单年营收\n*计算口径*\n公式 20 * 3" />)
  expect(container).toHaveTextContent('• 单年营收')
  expect(screen.getByText('计算口径').tagName).toBe('EM')
  expect(container).toHaveTextContent('20 * 3')
})

it('恢复旧回答里连在出处后的表格行，并用实际图表替代字符图', () => {
  const text = ['## 营收对比', '| 年份 | 金额 |', '| --- | --- |',
    '| 2024 年 | **174,144.00** | [来源: 2024年报 P63]| 2025 年 | 172,054.00 | [来源: 2025年报 P61]**减少额**：2,090 元。 [来源: 2025年报 P61]### 图表',
    '```', '营业总收入（亿元）', '2024 ███████', '```', '正常说明。'].join('\n')
  const { container } = render(<AnswerBody text={text} hasChart />)
  expect(screen.getByRole('table')).toBeVisible()
  expect(screen.getAllByRole('row')).toHaveLength(3)
  expect(screen.getByRole('cell', { name: /174,144.00.*2024年报 P63/ })).toBeVisible()
  expect(screen.getByText('减少额')).toBeVisible()
  expect(screen.getByText('正常说明。')).toBeVisible()
  expect(container).not.toHaveTextContent('███████')
})
