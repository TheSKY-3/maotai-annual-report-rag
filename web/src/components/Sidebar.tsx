import { useState } from 'react'
import { YEARS, type ConversationSummary, type ModelBackend, type ReadyInfo } from '../api'
import ConversationHistory from './ConversationHistory'

export type Mode = 'interim' | 'forecast' | 'scenario' | 'chat' | 'compare'
export type Backend = ModelBackend

/** 常驻侧栏：模式/年份/后端/Key/Agent/清空，全部即时生效。 */
export default function Sidebar({ mode, onMode, year, onYear, backend, onBackend,
  apiKey, onApiKey, forceAgent, onForceAgent, ready, busy, canClear, onClear, onCollapse,
  conversations, activeId, onNewChat, onSwitchChat, onDeleteChat }: {
  mode: Mode
  onMode: (m: Mode) => void
  year: number | null
  onYear: (y: number | null) => void
  backend: Backend
  onBackend: (b: Backend) => void
  apiKey: string
  onApiKey: (k: string) => void
  forceAgent: boolean
  onForceAgent: (v: boolean) => void
  ready: ReadyInfo | null
  busy: boolean
  canClear: boolean
  onClear: () => void
  onCollapse: () => void
  conversations?: ConversationSummary[]
  activeId?: string | null
  onNewChat?: () => void
  onSwitchChat?: (id: string) => void
  onDeleteChat?: (id: string) => void
}) {
  const hasKey = !!apiKey.trim() || (ready?.backend === 'cloud' && ready.api_key_configured)
  const hasMimoKey = ready?.mimo_api_key_configured ?? (ready?.backend === 'mimo' && ready.api_key_configured)
  const [showModels, setShowModels] = useState(false)
  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-cup" aria-hidden="true" />
        <div className="brand-name">白酒财报研究</div>
        <button className="side-collapse" onClick={onCollapse} aria-label="收起侧栏" title="收起侧栏">«</button>
      </div>

      <nav className="section-nav" aria-label="功能导航">
        <button aria-pressed={mode === 'chat'} onClick={() => onMode('chat')}>对话问答</button>
        <details className="workspace-tools">
          <summary>财报工具</summary>
          <div>
            <button aria-pressed={mode === 'interim'} onClick={() => onMode('interim')}>财报对比</button>
            <button aria-pressed={mode === 'forecast'} onClick={() => onMode('forecast')}>盈利预测复核</button>
            <button aria-pressed={mode === 'scenario'} onClick={() => onMode('scenario')}>情景与估值</button>
            <button aria-pressed={mode === 'compare'} onClick={() => onMode('compare')}>双年对比</button>
          </div>
        </details>
      </nav>

      {(mode === 'chat' || mode === 'compare') && conversations && (
        <ConversationHistory
          conversations={conversations} activeId={activeId ?? null} busy={busy}
          onNew={onNewChat ?? (() => {})} onSwitch={onSwitchChat ?? (() => {})}
          onDelete={onDeleteChat ?? (() => {})}
        />
      )}

      {mode === 'chat' && (
        <label className="side-field">年报检索范围
          <select
            value={year ?? ''}
            onChange={e => onYear(e.target.value ? Number(e.target.value) : null)}
          >
            <option value="">全部年份</option>
            {YEARS.map(y => <option key={y} value={y}>{y}</option>)}
          </select>
        </label>
      )}

      {mode !== 'forecast' && (mode === 'interim'
        ? <button type="button" className="side-model-toggle" aria-expanded={showModels}
            aria-controls="side-model-settings" onClick={() => setShowModels(open => !open)}>生成模型</button>
        : <p className="side-label">生成模型</p>)}
      <div id="side-model-settings" className="side-model-settings" hidden={mode === 'forecast' || (mode === 'interim' && !showModels)}>
        <div className="seg">
          <button aria-pressed={backend === 'mimo'} onClick={() => onBackend('mimo')}>小米 MiMo Flash</button>
          <button aria-pressed={backend === 'cloud'} onClick={() => onBackend('cloud')}>云端 DeepSeek</button>
          <button aria-pressed={backend === 'ollama'} onClick={() => onBackend('ollama')}>本地 Ollama</button>
        </div>
        {backend === 'mimo' ? (
          <span className={`conn-pill${hasMimoKey ? '' : ' off'}`}>
            <span className="dot" />
            {hasMimoKey ? 'MiMo Flash · 密钥已配置' : 'MiMo Flash · 请在服务端配置密钥'}
          </span>
        ) : backend === 'cloud' ? (
          <>
            <span className={`conn-pill${hasKey ? '' : ' off'}`}>
              <span className="dot" />
              {hasKey ? 'DeepSeek 已连接' : '待填 Key · 当前不可用'}
            </span>
            <label className="side-field">DeepSeek API Key
              <input type="password" value={apiKey} placeholder="粘贴 DeepSeek 提供的密钥"
                onChange={e => onApiKey(e.target.value)} />
            </label>
            <p className="side-caption">{hasKey ? '服务端已配置时可以留空。' : '在 DeepSeek 开放平台创建密钥后粘贴到这里。'}</p>
          </>
        ) : (
          <>
            <span className="conn-pill"><span className="dot" />本地 Ollama · 离线零成本</span>
            <p className="side-caption">需要本机运行 Ollama（qwen3:4b）。完全离线、零成本。</p>
          </>
        )}
        {mode === 'interim' && <p className="side-caption">用于生成复核建议和一页报告。</p>}
      </div>
      {(mode === 'chat' || mode === 'compare') && <>
      <label className="side-check">
        <input
          type="checkbox"
          checked={forceAgent}
          onChange={e => onForceAgent(e.target.checked)}
        />
        每次问答都用多步查证
      </label>

      <button className="clear-btn" onClick={onClear} disabled={busy || !canClear}>
        清空对话
      </button>
      </>}

      <div className="side-foot">仅学习研究，非投资建议</div>
    </aside>
  )
}
