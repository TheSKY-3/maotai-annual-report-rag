import { useEffect, useRef, useState } from 'react'
import {
  answerNumbers, createConversation, deleteConversation, fetchReady,
  getConversation, listConversations, stepLabel, streamAsk,
  type AskMeta, type ConversationSummary, type ReadyInfo, type StoredMessage,
  type StreamEvent, type ForecastItem,
} from './api'
import AnswerText from './components/AnswerText'
import CompareView from './components/CompareView'
import ExcelCopy from './components/ExcelCopy'
import InterimReports from './components/InterimReports'
import ForecastReviews from './components/ForecastReviews'
import ScenarioAnalysis from './components/ScenarioAnalysis'
import Sidebar, { type Backend, type Mode } from './components/Sidebar'
import SourceCard from './components/SourceCard'

interface Msg {
  role: 'user' | 'assistant'
  text: string
  meta?: AskMeta
  error?: string
  trace: string[]
}

const PRESETS = [
  '2024年茅台营业总收入是多少？',
  '茅台2024年度分红方案是什么？',
  '2024年末国内经销商有多少家？',
  'i茅台渠道2024年收入是多少？',
  '2025年营业总收入比2022年增长了多少？',
  '五粮液2024年的营业收入是多少？',
  '对比茅台和五粮液2025年营收与经营现金流，各自哪项降幅更大？',
  '茅台和五粮液2025年的经营现金流都降了，分别是什么原因？',
  '五粮液2025年销售收款降得比营收少，年报有什么证据能解释这个差异？',
]
const CIRCLED = PRESETS.map((_, i) => String.fromCharCode(0x2460 + i))

/** 把后端存储的消息还原成界面 Msg（助手 meta 重建出处/步骤）。 */
function toMsg(m: StoredMessage): Msg {
  const meta = m.role === 'assistant' ? (m.meta as unknown as AskMeta) : undefined
  return { role: m.role, text: m.content, meta, trace: meta?.steps?.map(stepLabel) ?? [] }
}

export default function App() {
  const [msgs, setMsgs] = useState<Msg[]>([])
  const [input, setInput] = useState('')
  const [busy, setBusy] = useState(false)
  const [apiKey, setApiKey] = useState('')
  const [year, setYear] = useState<number | null>(null)
  const [forceAgent, setForceAgent] = useState(false)
  const [backend, setBackend] = useState<Backend>('cloud')
  const [mode, setMode] = useState<Mode>('interim')
  const [scenarioForecast, setScenarioForecast] = useState<ForecastItem | null>(null)
  const [ready, setReady] = useState<ReadyInfo | null>(null)
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem('maotai.sideCollapsed') === '1' } catch { return false }
  })
  const [conversations, setConversations] = useState<ConversationSummary[]>([])
  const [activeId, setActiveId] = useState<string | null>(null)
  const composerRef = useRef<HTMLTextAreaElement | null>(null)
  const abortRef = useRef<AbortController | null>(null)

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

  async function send(override?: string) {
    const q = (override ?? input).trim()
    if (!q || busy) return
    const history = msgs.map(m => ({ role: m.role, content: m.text })).slice(-6)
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
    setMsgs(prev => [...prev,
      { role: 'user', text: q, trace: [] },
      { role: 'assistant', text: '', trace: [] }])
    const opts = {
      year: year ?? undefined,
      api_key: backend === 'cloud' && apiKey.trim() ? apiKey.trim() : undefined,
      agent: forceAgent || undefined,
      history: history.length ? history : undefined,
      backend,
      conversation_id: cid ?? undefined,
    }
    try {
      await streamAsk(q, (e: StreamEvent) => {
        if (e.event === 'status')
          patchLast(m => ({ ...m, trace: [...m.trace, e.data.label] }))
        else if (e.event === 'delta')
          patchLast(m => ({ ...m, text: m.text + e.data.text }))
        else if (e.event === 'replace')
          patchLast(m => ({ ...m, text: e.data.text }))
        else if (e.event === 'done')
          patchLast(m => ({
            ...m,
            meta: e.data.meta,
            trace: e.data.meta.steps?.length
              ? e.data.meta.steps.map(stepLabel)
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
              <h1>年报问答 · 证据可溯</h1>
              <p className="tagline">贵州茅台 2022–2025 年报 · 五粮液 2024–2025 年报 · 支持中报现金流问答</p>
            </header>
          )}

          <div hidden={mode !== 'interim'}>
            <InterimReports onAsk={continueFromReport}
              modelSettings={{ backend, api_key: backend === 'cloud' ? apiKey.trim() || undefined : undefined }} />
          </div>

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
                      <p className="cover-v">提问时写明公司和报告年份，例如“五粮液 2025 年的经营现金流是多少？”</p>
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
                        <span className="preset-num">{CIRCLED[i]}</span>{' '}
                        <span>{p}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {msgs.map((m, i) => (
                <article key={i} className={`msg ${m.role}`}>
                  {m.role === 'user' ? (
                    <p className="bubble">{m.text}</p>
                  ) : (
                    <>
                      {m.trace.length > 0 && (
                        <details className="trace" open={busy && i === msgs.length - 1}>
                          <summary>过程 · {m.trace.length} 步</summary>
                          <ol>
                            {m.trace.map((t, j) => (
                              <li
                                key={j}
                                className={busy && i === msgs.length - 1
                                  && j === m.trace.length - 1 ? 'active' : undefined}
                              >
                                {t}
                              </li>
                            ))}
                          </ol>
                        </details>
                      )}
                      {m.meta?.refused && <span className="badge-refused">拒答</span>}
                      {m.text && (
                        <p className={`answer${busy && i === msgs.length - 1 && !m.meta ? ' streaming' : ''}`}>
                          <AnswerText text={m.text} />
                        </p>
                      )}
                      {m.error && <p className="error">{m.error}</p>}
                      {m.meta && (
                        <p className="meta">
                          <span className={`route-tag${['agent', 'peer_cash_flow_agent', 'report_investigation'].includes(m.meta.route) ? ' agent' : ''}`}>
                            {m.meta.route === 'report_investigation' ? '年报追查'
                              : m.meta.route === 'interim_cash_flow' ? '中报现金流'
                              : m.meta.route === 'peer_cash_flow_agent' ? '现金流原因追查'
                                : m.meta.comparison ? '同业指标对比' : m.meta.route === 'agent' ? 'Agent 工具循环' : '直通检索'}
                          </span>
                          {m.meta.latency_ms ?? '—'}ms
                          {m.meta.cost_cny != null && <> · ¥{m.meta.cost_cny}</>}
                        </p>
                      )}
                      {m.meta?.comparison && (
                        <ExcelCopy years={m.meta.comparison.years} rows={m.meta.comparison.rows}
                          conclusion={m.meta.comparison.conclusion} period={m.meta.comparison.period}
                          label="复制问答到 Excel" />
                      )}
                      {m.meta?.sources.map((s, k) => (
                        <SourceCard
                          key={`${s.company_code}-${s.year}-${s.page}-${k}`}
                          source={s}
                          numbers={m.meta?.comparison || ['peer_cash_flow_agent', 'report_investigation'].includes(m.meta!.route)
                            ? [] : answerNumbers(m.meta!.answer)}
                          defaultOpen={k === 0}
                          index={k}
                        />
                      ))}
                      {m.meta?.followups?.length && i === msgs.length - 1 ? (
                        <div className="followups">
                          <p className="followups-label">接着问</p>
                          {m.meta.followups.map(f => (
                            <button key={f} className="chip" onClick={() => void send(f)}>
                              {f}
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
