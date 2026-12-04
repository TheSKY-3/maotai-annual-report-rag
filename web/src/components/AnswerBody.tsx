import type { ReactNode } from 'react'
import AnswerText from './AnswerText'

function tableCells(line: string) {
  const row = line.trim()
  if (!row.startsWith('|')) return null
  const trailingCitations = /\|\s*((?:\[来源[:：][^\]]+\]\s*)+)$/.exec(row)
  const body = trailingCitations ? row.slice(1, trailingCitations.index) : row.slice(1).replace(/\|$/, '')
  const cells = body.split(/(?<!\\)\|/).map(cell => cell.trim().replace(/\\\|/g, '|'))
  if (trailingCitations) cells[cells.length - 1] += ` ${trailingCitations[1].trim()}`
  return cells.length > 1 ? cells : null
}

export default function AnswerBody({ text, hasChart = false }: { text: string; hasChart?: boolean }) {
  let formatted = text.replace(/(\[来源[:：][^\]]+\])[ \t]*(?=\|[^\n]*\||#{1,6}[ \t]|\*\*[^*\n]+\*\*[：:]|```)/g, '$1\n')
  if (hasChart) {
    // Older replies sometimes contain an entire chart as fenced text.
    formatted = formatted.replace(/^(?:[ \t]*#{1,6}[ \t]+(?:图表|柱状图|折线图)[ \t]*\r?\n)?[ \t]*```[^\n]*\n([\s\S]*?)```/gm,
      (block, body: string) => /[█▇▆▅▄▃▂▁▓▒░│─┬┤└]{3,}|(?:^|\n)[ │]*│[^\n]*\n[ \t]*[▼↓]/.test(body) ? '' : block)
  }

  const lines = formatted.split(/\r?\n/)
  const blocks: ReactNode[] = []
  let prose: string[] = []
  const flushProse = () => {
    const content = prose.join('\n').trim()
    if (content) blocks.push(<div key={blocks.length}><AnswerText text={content} /></div>)
    prose = []
  }

  for (let index = 0; index < lines.length; index++) {
    const heading = tableCells(lines[index])
    const divider = heading && tableCells(lines[index + 1] ?? '')
    const first = divider && tableCells(lines[index + 2] ?? '')
    if (!heading || divider?.length !== heading.length
      || !divider.every(cell => /^:?-{3,}:?$/.test(cell)) || first?.length !== heading.length) {
      prose.push(lines[index])
      continue
    }
    flushProse()
    const rows = [first]
    index += 2
    for (let next = tableCells(lines[index + 1] ?? ''); next?.length === heading.length; next = tableCells(lines[index + 1] ?? '')) {
      rows.push(next)
      index++
    }
    blocks.push(
      <div className="answer-table-scroll" key={blocks.length}>
        <table className="answer-table">
          <thead><tr>{heading.map((cell, column) => <th key={column} scope="col"><AnswerText text={cell} /></th>)}</tr></thead>
          <tbody>{rows.map((row, rowIndex) => <tr key={rowIndex}>
            {row.map((cell, column) => <td key={column}><AnswerText text={cell} /></td>)}
          </tr>)}</tbody>
        </table>
      </div>,
    )
  }
  flushProse()
  return <>{blocks}</>
}
