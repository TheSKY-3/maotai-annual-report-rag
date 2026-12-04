import { useEffect, useState, type FormEvent } from 'react'
import { listForecasts, type ForecastInput, type ForecastItem, type ForecastMetric } from '../api'
import { COMPANIES, FORECAST_EXAMPLE, FORECAST_METRICS, runForecast, runValuation, type ResearchCard, type ResearchTask } from '../research'
import { ReviewEvidence } from './ForecastReviews'
import { BaselineView, ResultView } from './ScenarioAnalysis'
import { ASSUMPTION_FIELDS, DEMO_SCENARIOS, billionsToYuan, displayAmount, downloadScenarioReport, SCENARIO_LABELS } from './scenarioReport'

type ResearchResult = Exclude<ResearchCard, { kind: 'prompt' }>
type Complete = (choice: string, answer: string, result: ResearchResult) => Promise<void>

export function ResearchResultDetails({ card }: { card: ResearchResult }) {
  return <details className="research-details">
    <summary>展开测算与财报出处</summary>
    {card.kind === 'forecast' ? <ReviewEvidence review={card.review} /> : <>
      <BaselineView baseline={card.result.baseline} />
      <ResultView result={card.result} />
      <details className="scenario-methodology">
        <summary>查看使用的假设</summary>
        <ul>{card.result.inputs.scenarios.map(row => <li key={row.name}>
          {SCENARIO_LABELS[row.name]} · 销量同比 {row.volume_pct}% · 价格同比 {row.price_pct}% · 四季度归母净利率 {row.margin_pct}% · PE {row.pe} 倍
        </li>)}</ul>
      </details>
      <button className="interim-secondary" type="button" onClick={() => downloadScenarioReport(card.result, null)}>下载 HTML 报告</button>
    </>}
  </details>
}

export function ResearchPrompt({ task, disabled, onWorking, onComplete }: {
  task: ResearchTask
  disabled: boolean
  onWorking: (working: boolean) => void
  onComplete: Complete
}) {
  const [company, setCompany] = useState<ForecastInput['company_code'] | ''>(task.company ?? '')
  const [year, setYear] = useState<ForecastInput['year'] | ''>(task.year ?? '')
  const [metric, setMetric] = useState<ForecastMetric | ''>(task.needsMetric ? '' : task.metric)
  const [target, setTarget] = useState(task.target)
  const [saved, setSaved] = useState<ForecastItem[]>([])
  const [custom, setCustom] = useState(false)
  const [scenarios, setScenarios] = useState(DEMO_SCENARIOS)
  const [working, setWorking] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    if (task.tool !== 'forecast') return
    const controller = new AbortController()
    void listForecasts(controller.signal).then(setSaved).catch(() => {})
    return () => controller.abort()
  }, [task.tool])

  const matching = saved.filter(item => item.company_code === company && item.year === year && item.metric === metric)
  const targetYuan = billionsToYuan(target)
  const isForecast = task.tool === 'forecast'
  const needsScope = !task.company || !task.year || (isForecast && task.needsMetric)
  const showExample = company === '000858' && year === 2026 && metric === 'net_profit'
  const title = (company ? COMPANIES[company] + ' ' : '') + (year ? year + ' 年' : '') + (isForecast ? '盈利预测复核' : '情景估值')

  async function run(useCustom: boolean, savedForecast?: ForecastItem) {
    const amount = savedForecast?.target_yuan ?? targetYuan
    if (!company || !year || disabled || working || (isForecast && (!metric || amount === null))) return
    setWorking(true)
    onWorking(true)
    setError('')
    try {
      if (isForecast && metric && amount !== null) {
        const { choice, answer, card } = await runForecast(company, year, metric, amount, savedForecast)
        await onComplete(choice, answer, card)
      } else {
        const assumptions = useCustom ? scenarios.map(row => ({ ...row, rationale: '研究员填写的假设' })) : undefined
        const { choice, answer, card } = await runValuation(company, year, assumptions)
        await onComplete(choice, answer, card)
      }
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : '计算暂时不可用，请重试。')
    } finally {
      setWorking(false)
      onWorking(false)
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    void run(custom)
  }

  return <form className="research-prompt" onSubmit={submit}>
    <fieldset disabled={disabled || working} aria-label={title}>
      {needsScope && <div className="research-fields">
        {!task.company && <label>公司
          <select required value={company} onChange={e => setCompany(e.target.value as typeof company)}>
            <option value="">请选择公司</option>
            {Object.entries(COMPANIES).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
          </select>
        </label>}
        {!task.year && <label>财报年份
          <select required value={year} onChange={e => setYear(e.target.value ? Number(e.target.value) as 2025 | 2026 : '')}>
            <option value="">请选择年份</option>
            <option value="2025">2025</option><option value="2026">2026</option>
          </select>
        </label>}
        {isForecast && task.needsMetric && <label>要复核哪项预测？
          <select required value={metric} onChange={e => setMetric(e.target.value as typeof metric)}>
            <option value="">请选择</option>
            {Object.entries(FORECAST_METRICS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>}
      </div>}
      {isForecast ? <>
        {matching.length > 0 && <div className="research-saved" aria-label="已保存的预测">
          <p className="form-hint">直接使用已保存的预测</p>
          {matching.map(item => <button type="button" className="interim-secondary research-saved-option" key={item.id}
            onClick={() => void run(false, item)} title={item.source}>
            用 {displayAmount(item.target_yuan)} 亿元 · {item.forecast_date}
            <small>{item.source.split(/\s+https?:\/\//)[0]}</small>
          </button>)}
        </div>}
        <div className="research-actions">
          <label>原先预计的全年金额（亿元）
            <input required inputMode="decimal" value={target} placeholder={showExample ? '例如 ' + FORECAST_EXAMPLE.target : '输入金额'}
              onChange={e => setTarget(e.target.value)} />
          </label>
          <button type="submit" className="compare-run" disabled={!company || !year || !metric || targetYuan === null}>算四季度还差多少</button>
        </div>
        {target && targetYuan === null && <p className="form-hint">请只填数字，单位是亿元。</p>}
        {showExample && <div className="research-actions">
          <button type="button" className="chip" onClick={() => setTarget(FORECAST_EXAMPLE.target)}>填入研报示例 {FORECAST_EXAMPLE.target} 亿元</button>
          <a className="form-hint" href={FORECAST_EXAMPLE.url} target="_blank" rel="noopener noreferrer">东吴证券中报点评原文 ↗</a>
        </div>}
      </> : <>
        <div className="research-actions">
          <button type="button" className="compare-run" disabled={!company || !year} onClick={() => void run(false)}>用示例假设</button>
          <button type="button" className="interim-secondary" aria-expanded={custom} onClick={() => setCustom(value => !value)}>用我的假设</button>
        </div>
        {custom && <>
          <p className="form-hint">销量和售价都和去年四季度比。下降 5% 填 -5，持平填 0。市盈率填倍数，例如 20。</p>
          {scenarios.map((row, index) => <div className="research-custom" key={row.name}>
            <strong>{SCENARIO_LABELS[row.name]}</strong>
            <div className="research-fields">
              {ASSUMPTION_FIELDS.map(([key, label]) => <label key={key}>{label}
                <input required type="number" step="any" value={row[key]}
                  aria-label={SCENARIO_LABELS[row.name] + ' ' + label}
                  onChange={e => setScenarios(prev => prev.map((item, i) => i === index ? { ...item, [key]: e.target.value } : item))} />
              </label>)}
            </div>
          </div>)}
          <button type="submit" className="compare-run" disabled={!company || !year}>计算估值</button>
        </>}
      </>}
    </fieldset>
    {working && <p role="status" className="interim-note">正在核对财报并计算…</p>}
    {error && <p role="alert" className="error">{error}</p>}
  </form>
}
