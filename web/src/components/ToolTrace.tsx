import type { TraceItem } from '../api'

const argValues = (args: Record<string, unknown>) =>
  Object.values(args).flatMap(v => (Array.isArray(v) ? v : [v])).map(String)

export default function ToolTrace({ items, running }: { items: TraceItem[]; running: boolean }) {
  return <details className="trace" open>
    <summary>
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M21 5.5a5.2 5.2 0 0 1-7.1 6.6l-7.8 7.8a2.1 2.1 0 0 1-3-3l7.8-7.8A5.2 5.2 0 0 1 17.5 2l-2.8 2.8.5 3 3 .5Z" />
      </svg>
      <span>查证记录 · {items.length} 步</span>
      {running && <span className="trace-status" role="status">处理中</span>}
    </summary>
    <ol>
      {items.map((item, index) => (
        <li key={index} className={running && index === items.length - 1 ? 'active' : undefined}>
          <span className="trace-index">{index + 1}</span>
          {item.step
            ? <>
              <span className="trace-tool">{item.step.tool}</span>
              {argValues(item.step.args).map((value, i) => (
                <span key={i} className="trace-arg">{value}</span>
              ))}
              <span className="trace-hits">取回 {item.step.n_hits} 段</span>
            </>
            : <span>{item.label}</span>}
        </li>
      ))}
    </ol>
  </details>
}
