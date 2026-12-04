export default function ToolTrace({ steps, running }: { steps: string[]; running: boolean }) {
  return <details className="trace" open={running}>
    <summary>
      <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor"
        strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M21 5.5a5.2 5.2 0 0 1-7.1 6.6l-7.8 7.8a2.1 2.1 0 0 1-3-3l7.8-7.8A5.2 5.2 0 0 1 17.5 2l-2.8 2.8.5 3 3 .5Z" />
      </svg>
      <span>过程 · {steps.length} 步</span>
      {running && <span className="trace-status" role="status">处理中</span>}
    </summary>
    <ol>
      {steps.map((step, index) => (
        <li key={index} className={running && index === steps.length - 1 ? 'active' : undefined}>
          <svg className="trace-terminal" width="19" height="16" viewBox="0 0 19 16" fill="none"
            stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
            <path d="m4.5 5 2.5 2.5L4.5 10M9.5 10h4.5" />
          </svg>
          <span>{step}</span>
        </li>
      ))}
    </ol>
  </details>
}
