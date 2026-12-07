import { useEffect, useRef, useState } from 'react'
import {
  answerNumbers, createConversation, deleteConversation, fetchReady,
  getConversation, listConversations, saveResearchExchange, stepLabel, streamAsk,
  type AskMeta, type ConversationSummary, type ReadyInfo, type StoredMessage,
  type StreamEvent, type ForecastItem, type TraceItem,
} from './api'
import AnswerText from './components/AnswerText'
import AnswerBody from './components/AnswerBody'
import CompareView from './components/CompareView'
import ComparisonCharts from './components/ComparisonCharts'
import ExcelCopy from './components/ExcelCopy'
import InterimReports from './components/InterimReports'
import ForecastReviews from './components/ForecastReviews'
import { ResearchPrompt, ResearchResultDetails } from './components/ResearchTurn'
import ScenarioAnalysis from './components/ScenarioAnalysis'
import Sidebar, { type Backend, type Mode } from './components/Sidebar'
import SourceCard from './components/SourceCard'
import ToolTrace from './components/ToolTrace'
import { COMPANIES, forecastQuestion, researchTask, runForecast, runValuation, type ResearchCard } from './research'
import { billionsToYuan } from './components/scenarioReport'

interface Msg {
  role: 'user' | 'assistant'
  text: string
  meta?: AskMeta
  error?: string
  trace: TraceItem[]
  research?: ResearchCard
}

const PRESETS = [
  '对比贵州茅台2024年和2025年的营业总收入，减少了多少？',
  '茅台2025年和2023年直销渠道的收入分别是多少？',
  '2024年茅台营业总收入是多少？',
  '五粮液2025年销售回款是多少？',
  '茅台和五粮液2025年各自的营收和经营现金流是多少？',
  '对比茅台和五粮液2026年中报的经营现金流',
  '复核五粮液2026年归母净利润预测',
  '测算五粮液2026年的情景估值',
]

/** 把后端存储的消息还原成界面 Msg（助手 meta 重建出处/步骤）。 */
function toMsg(m: StoredMessage): Msg {
  const research = m.role === 'assistant' ? m.meta?.research as ResearchCard | undefined : undefined
  const meta = m.role === 'assistant' && Array.isArray(m.meta?.sources) ? (m.meta as unknown as AskMeta) : undefined
  const legacyForecastPrompt = research?.kind === 'prompt' && research.task.tool === 'forecast'
    && m.content.endsWith('请确认原全年预测。')
  const text = legacyForecastPrompt ? forecastQuestion(research.task) : m.content
  return {
    role: m.role, text, meta, research,
    trace: meta?.steps?.map(step => ({ label: stepLabel(step), step })) ?? [],
  }
}

export default function App() {
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [apiKey, setApiKey] = useState('')
  const [year, setYear] = useState<number | null>(null)
  const [forceAgent, setForceAgent] = useState(false)
  const [backend, setBackend] = useState<Backend>('cloud')
  const [mode, setMode] = useState<Mode>('chat')
  const [scenarioForecast, setScenarioForecast] = useState<ForecastItem | null>(null)
  const [ready, setReady] = useState<ReadyInfo | null>(null)
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem('maotai.sideCollapsed') === '1' } catch { return false }
  })
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const composerRef = useRef<HTMLTextAreaElement | null>(null)
  const latestTurnRef = useRef<HTMLElement | null>(null)
  const abortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    latestTurnRef.current?.scrollIntoView?.({ block: 'nearest' })
  }, [msgs.length])

  const toggleSide = () => setCollapsed(v => {
    const next = !v
    try { localStorage.setItem('maotai.sideCollapsed', next ? '1' : '0') } catch { /* 隐私模式忽略 */ }
    return next
  })

  useEffect(() => {
    let live = true
    void fetchReady().then(r => {
      if (!live) return
      setReady(r)
      if (r?.backend === 'ollama') setBackend('ollama')
      if (r?.backend === 'mimo') setBackend('mimo')
    })
    return () => { live = false }
  }, [])

  // P1：挂载时恢复最近一条对话；会话 API 不可用则回退无持久化。
  useEffect(() => {
    let live = true
    void (async () => {
      try {
        const list = await listConversations()
        if (!live) return
        setConversations(list)
        if (list.length > 0) {
          const stored = await getConversation(list[0].id)
          if (!live) return
          setActiveId(list[0].id)
          setMsgs(stored.map(toMsg))
        }
      } catch { /* 无持久化兜底 */ }
    })()
    return () => { live = false }
  }, [])

  async function loadConversation(id: string) {
    try {
      const stored = await getConversation(id)
      setActiveId(id)
      setMsgs(stored.map(toMsg))
    } catch { /* ignore */ }
  }

  function newChat() {
    abortRef.current?.abort()
    setActiveId(null)
    setMsgs([])
    setMode('chat')
  }

  function switchChat(id: string) {
    if (busy) return
    abortRef.current?.abort()
    setMode('chat')
    void loadConversation(id)
  }

  function continueFromReport(question: string) {
    setYear(null)
    setInput(question)
    setMode('chat')
    requestAnimationFrame(() => composerRef.current?.focus())
  }

  function openScenario(item: ForecastItem) {
    setScenarioForecast(item)
    setMode('scenario')
  }

  async function deleteChat(id: string) {
    try {
      await deleteConversation(id)
      const list = await listConversations()
      setConversations(list)
      if (id === activeId) {
        if (list.length > 0) void loadConversation(list[0].id)
        else { setActiveId(null); setMsgs([]) }
      }
    } catch { /* ignore */ }
  }

  const patchLast = (fn: (m: Msg) => Msg) =>
    setMsgs(prev => prev.map((m, i) => (i === prev.length - 1 ? fn(m) : m)))

  async function addResearchTurn(cid: string | null, question: string, text: string, research: ResearchCard) {
    setMsgs(prev => [...prev, { role: 'user', text: question, trace: [] }, { role: 'assistant', text, research, trace: [] }])
    if (cid) {
      try { await saveResearchExchange(cid, question, text, research) }
      catch (error) {
        patchLast(m => ({ ...m, error: error instanceof Error ? error.message : '无法保存到对话历史。' }))
      }
      void listConversations().then(setConversations).catch(() => {})
    }
  }

  async function send(override?: string) {
    const q = (override ?? input).trim()
    if (!q || busy) return
    const history = msgs.filter(m => m.text).map(m => ({ role: m.role, content: m.text })).slice(-6)
    const previousResearch = msgs.at(-1)?.research
    let recent = msgs.findLast(m => m.role === 'user')?.text ?? ''
    if (previousResearch?.kind === 'forecast') {
      recent = COMPANIES[previousResearch.company] + ' ' + previousResearch.year + ' 年'
    } else if (previousResearch?.kind === 'scenario') {
      const { company_name, year } = previousResearch.result.baseline
      recent = company_name + ' ' + year + ' 年'
    }
    const task = researchTask(q, recent, previousResearch?.kind === 'prompt' ? previousResearch.task : undefined)
    setInput('')
    setBusy(true)
    abortRef.current?.abort()
    const ac = new AbortController()
    abortRef.current = ac
    let cid = activeId
    if (!cid) {
      try { cid = await createConversation(q.slice(0, 30)); setActiveId(cid) }
      catch { cid = null }
    }
    if (task) {
      const subject = [task.company ? COMPANIES[task.company] : '', task.year ? task.year + ' 年' : ''].filter(Boolean).join(' ')
      const prompt = task.tool === 'forecast' ? forecastQuestion(task)
        : (subject ? '测算' + subject + '估值时，' : '估值时，') +
          '四季度的销量、售价和利润率，用现成的示例，还是用你自己的假设？'
      const targetYuan = billionsToYuan(task.target)
      try {
        if (task.tool === 'forecast' && task.company && task.year && !task.needsMetric && targetYuan !== null) {
          const { answer, card } = await runForecast(task.company, task.year, task.metric, targetYuan)
          await addResearchTurn(cid, q, answer, card)
        } else if (task.tool === 'scenario' && task.company && task.year && task.useDemo) {
          const { answer, card } = await runValuation(task.company, task.year)
          await addResearchTurn(cid, q, answer, card)
        } else {
          await addResearchTurn(cid, q, prompt, { kind: 'prompt', task })
        }
      } catch (error) {
        const message = error instanceof Error ? error.message : '暂时无法完成计算。'
        await addResearchTurn(cid, q, message, { kind: 'prompt', task })
      }
      finally { setBusy(false) }
      return
    }
    setMsgs(prev => [...prev,
      { role: 'user', text: q, trace: [] },
      { role: 'assistant', text: '', trace: [] }])
    const opts = {
      year: /中报|半年度|上半年/.test(q) ? undefined : year ?? undefined,
      api_key: backend === 'cloud' && apiKey.trim() ? apiKey.trim() : undefined,
      agent: forceAgent || undefined,
      history: history.length ? history : undefined,
      backend,
      conversation_id: cid ?? undefined,
    }
    try {
      await streamAsk(q, (e: StreamEvent) => {
        if (e.event === 'status')
          patchLast(m => ({ ...m, trace: [...m.trace, { label: e.data.label }] }))
        else if (e.event === 'delta')
          patchLast(m => ({ ...m, text: m.text + e.data.text }))
        else if (e.event === 'replace')
          patchLast(m => ({ ...m, text: e.data.text }))
        else if (e.event === 'done')
          patchLast(m => ({
            ...m,
            meta: e.data.meta,
            trace: e.data.meta.steps?.length
              ? e.data.meta.steps.map(step => ({ label: stepLabel(step), step }))
              : m.trace,
          }))
        else if (e.event === 'error')
          patchLast(m => ({ ...m, error: e.data.message }))
      }, ac.signal, opts)
    } catch (err) {
      if (!ac.signal.aborted)
        patchLast(m => ({ ...m, error: String(err) }))
    } finally {
      setBusy(false)
      void listConversations().then(setConversations).catch(() => {})
    }
  }

  return (
    <div className={`app${collapsed ? ' side-collapsed' : ''}`}>
      <Sidebar
        mode={mode} onMode={next => { if (next === 'scenario' && mode !== 'scenario') setScenarioForecast(null); setMode(next) }}
        year={year} onYear={setYear}
        backend={backend} onBackend={setBackend}
        apiKey={apiKey} onApiKey={setApiKey}
        forceAgent={forceAgent} onForceAgent={setForceAgent}
        ready={ready} busy={busy}
        canClear={msgs.length > 0} onClear={newChat}
        onCollapse={toggleSide}
        conversations={conversations} activeId={activeId}
        onNewChat={newChat} onSwitchChat={switchChat} onDeleteChat={deleteChat}
      />
      {collapsed && (
        <button className="side-expand" onClick={toggleSide} aria-label="展开侧栏" title="展开侧栏">»</button>
      )}
      <div className="main">
        <div className="main-scroll">
          {mode === 'interim' ? (
            <header className="page-head interim-page-head">
              <h1>财报对比</h1>
            </header>
          ) : mode === 'forecast' ? (
            <header className="page-head interim-page-head">
              <h1>盈利预测复核</h1>
              <p className="tagline">保存新财报披露前的全年预测，测算四季度达标压力并记录研究决定。</p>
            </header>
          ) : mode === 'scenario' ? (
            <header className="page-head interim-page-head">
              <h1>情景与估值</h1>
              <p className="tagline">基于三季报实际业绩和四季度经营假设，测算全年盈利及每股估值区间。</p>
            </header>
          ) : (
            <header className="page-head">
              <p className="eyebrow">{mode === 'chat' ? '对话问答' : '双年对比'}</p>
              <h1>财报研究助手</h1>
              <p className="tagline">贵州茅台 2022–2025 年报 · 五粮液 2024–2025 年报 · 支持中报现金流问答</p>
            </header>
          )}

          {mode === 'interim' && <div>
            <InterimReports onAsk={continueFromReport}
              modelSettings={{ backend, api_key: backend === 'cloud' ? apiKey.trim() || undefined : undefined }} />
          </div>}

          {mode === 'forecast' && <ForecastReviews onScenario={openScenario} />}
          {mode === 'scenario' && <ScenarioAnalysis initialForecast={scenarioForecast}
            modelSettings={{ backend, api_key: backend === 'cloud' ? apiKey.trim() || undefined : undefined }} />}

          {mode === 'chat' && (
            <main className={`thread${msgs.length === 0 ? ' empty' : ''}`}>
              {msgs.length === 0 && (
                <div className="empty-state">
                  <section className="cover">
                    <div className="cover-band" />
                    <div className="cover-body">
                      <p className="cover-k">怎么提问</p>
                      <p className="cover-v">直接问财报、对比两年数据，或让助手复核预测、测算估值。可以写明公司和年份，也可以接着上一轮问。</p>
                    </div>
                  </section>
                  <p className="eyebrow preset-eyebrow">试试这些问题</p>
                  <div className="preset-grid">
                    {PRESETS.map((p, i) => (
                      <button
                        key={p}
                        className="preset"
                        style={{ animationDelay: `${i * 70}ms` }}
                        onClick={() => void send(p)}
                        disabled={busy}
                      >
                        <span>{p}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {msgs.map((m, i) => (
                <article key={i} className={`msg ${m.role}`} ref={i === msgs.length - 1 ? latestTurnRef : undefined}>
                  {m.role === 'user' ? (
                    <p className="bubble">{m.text}</p>
                  ) : (
                    <>
                      {!!m.trace.length && <ToolTrace items={m.trace} running={busy && i === msgs.length - 1} />}
                      {m.meta?.refused && <span className="badge-refused">拒答</span>}
                      {m.text && (
                        <div className={`answer${busy && i === msgs.length - 1 && !m.meta && !m.research ? ' streaming' : ''}`}>
                          <AnswerBody text={m.text} hasChart={!!(m.meta?.comparison || m.meta?.chart_comparison) && !m.meta?.refused} />
                        </div>
                      )}
                      {m.meta?.comparison && !m.meta.refused && <ComparisonCharts comparison={m.meta.comparison} />}
                      {m.meta?.chart_comparison && !m.meta.refused && <ComparisonCharts comparison={m.meta.chart_comparison} />}
                      {m.error && <p className="error">{m.error}</p>}
                      {m.research?.kind === 'prompt' && i === msgs.length - 1 && (
                        <ResearchPrompt task={m.research.task} disabled={busy} onWorking={setBusy}
                          onComplete={(choice, answer, result) => addResearchTurn(activeId, choice, answer, result)} />
                      )}
                      {m.research && m.research.kind !== 'prompt' && <ResearchResultDetails card={m.research} />}
                      {m.meta && (
                        <p className="meta">
                          <span className={`route-tag${['agent', 'peer_cash_flow_agent', 'report_investigation'].includes(m.meta.route) ? ' agent' : ''}`}>
                            {m.meta.route === 'report_investigation' ? '年报追查'
                              : m.meta.route === 'interim_cash_flow' ? '中报现金流'
                              : m.meta.route === 'peer_cash_flow_agent' ? '现金流原因追查'
                                : m.meta.comparison ? '同业指标对比'
                                  : m.meta.route === 'agent' ? 'Agent 工具循环'
                                    : m.meta.route === 'metric_chart' || m.meta.chart_comparison ? '财报作图' : '直通检索'}
                          </span>
                          {m.meta.latency_ms ?? '—'}ms
                          {m.meta.cost_cny != null && <> · ¥{m.meta.cost_cny}</>}
                        </p>
                      )}
                      {m.meta?.comparison ? <details className="research-details">
                        <summary>展开对比出处与数据</summary>
                        <ExcelCopy years={m.meta.comparison.years} rows={m.meta.comparison.rows}
                          conclusion={m.meta.comparison.conclusion} period={m.meta.comparison.period}
                          label="复制问答到 Excel" />
                        {m.meta.sources.map((s, k) => <SourceCard
                          key={`${s.company_code}-${s.year}-${s.page}-${k}`} source={s} numbers={[]} index={k} />)}
                      </details> : m.meta?.sources.map((s, k) => {
                        const chart = m.meta?.chart_comparison
                        const chartAmounts = chart?.rows
                          .filter(row => row.company_code === s.company_code)
                          .flatMap(row => row.cells.filter(cell => cell.year === s.year && cell.page === s.page)
                            .map(cell => cell.amount_yuan)) ?? []
                        const specializedSources = ['peer_cash_flow_agent', 'report_investigation'].includes(m.meta!.route)
                        const numbers = chartAmounts.length ? [...new Set(chartAmounts)]
                          : specializedSources ? [] : answerNumbers(m.meta!.answer, s)
                        return <SourceCard
                          key={`${s.company_code}-${s.year}-${s.page}-${k}`} source={s}
                          numbers={numbers} defaultOpen={chart ? chartAmounts.length > 0 : k === 0} index={k}
                        />
                      })}
                      {m.meta?.followups?.length && i === msgs.length - 1 ? (
                        <div className="followups">
                          <p className="followups-label">接着问</p>
                          {m.meta.followups.map(f => (
                            <button key={f} className="chip" onClick={() => void send(f)}>
                              <AnswerText text={f} />
                            </button>
                          ))}
                        </div>
                      ) : null}
                    </>
                  )}
                </article>
              ))}
            </main>
          )}
          {mode === 'compare' && (
            <CompareView backend={backend} apiKey={apiKey} forceAgent={forceAgent} />
          )}
        </div>

        {mode === 'chat' && (
          <footer className="composer">
            <textarea
              ref={composerRef}
              aria-label="输入财报问题"
              value={input}
              placeholder="例如：2024年茅台营业总收入是多少？"
              onChange={e => setInput(e.target.value)}
              onKeyDown={e => {
                if (e.key === 'Enter' && !e.shiftKey) {
                  e.preventDefault()
                  void send()
                }
              }}
            />
            <button onClick={() => void send()} disabled={busy || !input.trim()}>
              发送
            </button>
          </footer>
        )}
      </div>
    </div>
  )
}
