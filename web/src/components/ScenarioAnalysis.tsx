import { useEffect, useState, type FormEvent } from 'react'
import {
  calculateScenario, fetchScenarioBaseline, generateScenarioAdvice,
  type ForecastItem, type ReviewModelSettings, type ScenarioAdvice, type ScenarioAssumption,
  type ScenarioBaseline, type ScenarioEvidence, type ScenarioInputs, type ScenarioResult,
} from '../api'
import CopyTextButton from './CopyTextButton'
import AnswerText from './AnswerText'
import {
  ASSUMPTION_FIELDS, DEMO_SCENARIOS, billionsToYuan, displayAmount, displayPrice, downloadScenarioReport, resultColumns, safeScenarioUrl,
  SCENARIO_FORMULA, SCENARIO_LABELS, splitScenarioNotes, yuanToBillions,
} from './scenarioReport'

function EvidenceLink({ source }: { source: ScenarioEvidence }) {
  const local = safeScenarioUrl(source.report_url)
  const publicUrl = safeScenarioUrl(source.public_source_url)
  const title = `${source.label} P${source.page}`
  return <span className="forecast-citation">
    {local || publicUrl ? <a href={local || publicUrl} target="_blank" rel="noopener noreferrer">{title}</a> : title}
    {local && publicUrl && <a href={publicUrl} target="_blank" rel="noopener noreferrer" aria-label={`${title} 公开链接`}>公开链接 ↗</a>}
  </span>
}

export function BaselineView({ baseline }: { baseline: ScenarioBaseline }) {
  const figures = [
    ['前三季度实际营收', baseline.actual_revenue_yuan],
    ['前三季度实际归母净利润', baseline.actual_profit_yuan],
    ['上年四季度营收', baseline.prior_q4_revenue_yuan],
    ['上年四季度归母净利润', baseline.prior_q4_profit_yuan],
  ]
  return <>
    <div className="scenario-figures">
      {figures.map(([label, value]) => <div key={label}><span>{label}</span><strong title={`${value} 元`}>{displayAmount(value)} <small>亿元</small></strong></div>)}
    </div>
    <p className="forecast-note">上年四季度归母净利率 {baseline.prior_q4_margin_pct === null ? '无法计算' : baseline.prior_q4_margin_pct + '%'}</p>
    {baseline.annual_revision && <div className="forecast-revision">{baseline.annual_revision.text} <EvidenceLink source={{ ...baseline.annual_revision, id: 'annual-revision', label: '上年年报' }} /></div>}
    <div className="forecast-evidence">{baseline.sources.map(source => <EvidenceLink key={source.id} source={source} />)}</div>
  </>
}

export function ResultView({ result }: { result: ScenarioResult }) {
  const columns = resultColumns(result)
  const { methodology, conclusions } = splitScenarioNotes(result.notes)
  return <>
    <div className="scenario-result-top">
      <div><span>情景每股估值区间</span><strong>{result.range.low_yuan != null && result.range.high_yuan != null
        ? <>{displayPrice(result.range.low_yuan)} – {displayPrice(result.range.high_yuan)} <small>元/股</small></> : '无法计算'}</strong></div>
      {result.inputs.market_price && <div><span>市场参考价 · {result.inputs.market_date}</span><strong>{displayPrice(result.inputs.market_price)} <small>元/股</small></strong><span>{result.inputs.market_source}</span></div>}
    </div>
    <div className="forecast-table-wrap">
      <table className="scenario-result-table" aria-label="情景估值结果">
        <thead><tr><th scope="col">指标</th>{result.rows.map(row => <th scope="col" key={row.name}>{SCENARIO_LABELS[row.name]}</th>)}</tr></thead>
        <tbody>{columns.map(column => <tr key={column.title}><th scope="row">{column.title}</th>{result.rows.map(row => <td key={row.name}>{column.value(row)}</td>)}</tr>)}</tbody>
      </table>
    </div>
    {!!conclusions.length && <div className="forecast-advice"><strong>测算结论</strong><ul className="scenario-notes">{conclusions.map((note, i) => <li key={i}>{note}</li>)}</ul></div>}
    {!!methodology.length && <details className="scenario-methodology"><summary>计算口径</summary><ul className="scenario-notes">{methodology.map((note, i) => <li key={i}>{note}</li>)}</ul></details>}
  </>
}

function AdviceView({ advice }: { advice: ScenarioAdvice }) {
  return <div className="scenario-advice">
    <p><AnswerText text={advice.analysis.summary} /></p>
    <h3>假设核查</h3>
    <ul>{advice.analysis.assumption_checks.map((check, i) => <li key={i}><AnswerText text={check.claim} /> {check.evidence_ids.map(id => {
      const evidence = advice.evidence.find(item => item.id === id)
      return evidence ? <EvidenceLink key={id} source={evidence} /> : <span key={id}>{id}</span>
    })}</li>)}</ul>
    <h3>主要风险</h3><ul>{advice.analysis.risks.map((risk, i) => <li key={i}><AnswerText text={risk} /></li>)}</ul>
    <h3>后续核查</h3><ul>{advice.analysis.next_steps.map((step, i) => <li key={i}><AnswerText text={step} /></li>)}</ul>
    <details><summary>证据原文（{advice.evidence.length} 条）</summary>
      {advice.evidence.map(evidence => <blockquote key={evidence.id}><EvidenceLink source={evidence} /><p>{evidence.quote}</p></blockquote>)}
    </details>
  </div>
}

export default function ScenarioAnalysis({ initialForecast, modelSettings }: {
  initialForecast?: ForecastItem | null
  modelSettings: ReviewModelSettings
}) {
  const [company, setCompany] = useState<ScenarioInputs['company_code']>(initialForecast?.company_code ?? '000858')
  const [year, setYear] = useState<ScenarioInputs['year']>(initialForecast?.year ?? 2026)
  const [baseline, setBaseline] = useState<ScenarioBaseline | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadAttempt, setLoadAttempt] = useState(0)
  const [loadError, setLoadError] = useState('')
  const [error, setError] = useState('')
  const [adviceError, setAdviceError] = useState('')
  const [shares, setShares] = useState('')
  const [shareSource, setShareSource] = useState('')
  const [marketPrice, setMarketPrice] = useState('')
  const [marketDate, setMarketDate] = useState('')
  const [marketSource, setMarketSource] = useState('')
  const [targetProfit, setTargetProfit] = useState(initialForecast?.metric === 'net_profit' ? yuanToBillions(initialForecast.target_yuan) : '')
  const [targetRevenue, setTargetRevenue] = useState(initialForecast?.metric === 'revenue' ? yuanToBillions(initialForecast.target_yuan) : '')
  const [forecastSource, setForecastSource] = useState(initialForecast ? `${initialForecast.source}（${initialForecast.forecast_date}）` : '')
  const [assumptions, setAssumptions] = useState(DEMO_SCENARIOS)
  const [result, setResult] = useState<ScenarioResult | null>(null)
  const [advice, setAdvice] = useState<ScenarioAdvice | null>(null)
  const [busy, setBusy] = useState<'calculate' | 'advice' | null>(null)

  useEffect(() => {
    const controller = new AbortController()
    void fetchScenarioBaseline(company, year, controller.signal).then(data => {
      if (controller.signal.aborted) return
      setBaseline(data)
      if (data.shares) {
        setShares(data.shares)
        const shareEvidence = data.sources.find(source => /股本|股份/.test(source.label))
        setShareSource(shareEvidence ? `${shareEvidence.label} P${shareEvidence.page}` : '已披露财报（见基线证据）')
      }
    }).catch(err => { if (!controller.signal.aborted) setLoadError(err instanceof Error ? err.message : String(err)) }).finally(() => {
      if (!controller.signal.aborted) setLoading(false)
    })
    return () => controller.abort()
  }, [company, year, loadAttempt])

  function invalidate() {
    setResult(null)
    setAdvice(null)
    setError('')
    setAdviceError('')
  }
  function refreshBaseline() {
    invalidate()
    setBaseline(null)
    setLoading(true)
    setLoadError('')
    setShares('')
    setShareSource('')
    setLoadAttempt(n => n + 1)
  }
  function changeEntity(value: { company?: ScenarioInputs['company_code']; year?: ScenarioInputs['year'] }) {
    refreshBaseline()
    setTargetProfit('')
    setTargetRevenue('')
    setForecastSource('')
    setMarketPrice('')
    setMarketDate('')
    setMarketSource('')
    if (value.company) setCompany(value.company)
    if (value.year) setYear(value.year)
  }
  function changeAssumption(index: number, field: keyof Omit<ScenarioAssumption, 'name'>, value: string) {
    invalidate()
    setAssumptions(previous => previous.map((item, i) => i === index ? { ...item, [field]: value } : item))
  }
  function resetDemo() {
    invalidate()
    setAssumptions(DEMO_SCENARIOS)
  }
  function changeText(setter: (value: string) => void, value: string) {
    invalidate()
    setter(value)
  }

  const profitYuan = targetProfit.trim() ? billionsToYuan(targetProfit) : null
  const revenueYuan = targetRevenue.trim() ? billionsToYuan(targetRevenue) : null
  const targetError = Boolean((targetProfit.trim() && profitYuan === null) || (targetRevenue.trim() && (revenueYuan === null || revenueYuan.startsWith('-'))))
  const numericFields = assumptions.every(assumption => ASSUMPTION_FIELDS.every(([field]) => /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/.test(assumption[field].trim())))
  const sharesValid = /^\d+(\.0+)?$/.test(shares.trim()) && Number(shares) > 0
  const hasMarketFields = Boolean(marketPrice.trim() || marketDate || marketSource.trim())
  const marketValid = !hasMarketFields || (/^\d+(\.\d+)?$/.test(marketPrice.trim()) && Number(marketPrice) > 0 && !!marketDate && !!marketSource.trim())
  const targetsValid = !targetError && (!(profitYuan || revenueYuan) || !!forecastSource.trim())
  const canCalculate = !!baseline && sharesValid && !!shareSource.trim() && marketValid && targetsValid && numericFields && assumptions.every(item => item.rationale.trim()) && !busy

  async function calculate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!baseline || !canCalculate) return
    const inputs: ScenarioInputs = {
      company_code: company, year, report_id: baseline.report_id,
      shares: shares.trim(), share_source: shareSource.trim(),
      market_price: marketPrice.trim() || null, market_date: marketDate || null, market_source: marketSource.trim() || null,
      target_profit_yuan: profitYuan, target_revenue_yuan: revenueYuan,
      forecast_source: profitYuan !== null || revenueYuan !== null ? forecastSource.trim() : null,
      scenarios: assumptions.map(item => ({ ...item, volume_pct: item.volume_pct.trim(), price_pct: item.price_pct.trim(), margin_pct: item.margin_pct.trim(), pe: item.pe.trim(), rationale: item.rationale.trim() })),
    }
    setBusy('calculate')
    setError('')
    setAdviceError('')
    setResult(null)
    setAdvice(null)
    try { setResult(await calculateScenario(inputs)) }
    catch (err) { setError(err instanceof Error ? err.message : String(err)) }
    finally { setBusy(null) }
  }

  async function generateAdvice() {
    if (!result || busy) return
    setBusy('advice')
    setAdviceError('')
    try { setAdvice(await generateScenarioAdvice(result.inputs, modelSettings)) }
    catch (err) { setAdviceError(err instanceof Error ? err.message : String(err)) }
    finally { setBusy(null) }
  }

  return <main className="scenario-page">
    <section className="scenario-panel">
      <div className="scenario-section-head"><h2>用哪家公司的财报？</h2><button type="button" className="interim-secondary" onClick={refreshBaseline} disabled={loading || !!busy}>刷新财报</button></div>
      <fieldset disabled={!!busy} className="scenario-fields scenario-selector">
        <label>公司<select value={company} onChange={event => changeEntity({ company: event.target.value as ScenarioInputs['company_code'] })}><option value="000858">五粮液</option><option value="600519">贵州茅台</option></select></label>
        <label>预测年度<select value={year} onChange={event => changeEntity({ year: Number(event.target.value) as ScenarioInputs['year'] })}><option value="2026">2026 年</option><option value="2025">2025 年</option></select></label>
      </fieldset>
      {loading && <p role="status" className="forecast-note">正在读取前三季度实际业绩和上年四季度数据…</p>}
      {baseline && <BaselineView baseline={baseline} />}
      {loadError && <p className="error" role="alert">{loadError}</p>}
      {!loading && !baseline && <p className="forecast-note">请在盈利预测复核页导入该公司的同年三季报，或切换公司和年度。</p>}
    </section>
    <form onSubmit={event => void calculate(event)}>
      <section className="scenario-panel">
        <h2>计算每股估值用的总股数</h2>
        {sharesValid && shareSource && <p className="form-hint">本次使用 {BigInt(shares.trim().split('.')[0]).toLocaleString('zh-CN')} 股。出处为 {shareSource}。</p>}
        {!sharesValid && baseline && !loading && <p className="form-hint">还需要总股数才能把利润换算成每股收益，请从公司财报补填。</p>}
        <details className="scenario-input-group" open={Boolean(baseline && !baseline.shares) || undefined}>
          <summary>{baseline?.shares ? '修改股数或出处' : '补填总股数和出处'}</summary>
          <fieldset disabled={loading || !!busy} className="scenario-fields">
            <label>公司总股数（股）<input inputMode="numeric" value={shares} placeholder="填股数，例如 3881608005" onChange={event => { changeText(setShares, event.target.value); setShareSource('') }} /></label>
            <label>在哪份财报查到的？
              <input value={shareSource} placeholder="例如 2026 年三季报第 6 页" onChange={event => changeText(setShareSource, event.target.value)} />
            </label>
          </fieldset>
          {!sharesValid && shares && <p className="forecast-input-error">请按「股」填写大于零的整数。</p>}
          {sharesValid && !shareSource.trim() && <p className="forecast-input-error">请注明总股数来自哪份财报。</p>}
        </details>
        <details className="scenario-input-group" open={!marketValid || undefined}>
          <summary>和某天的股价比较（选填）</summary>
          <p className="form-hint">填写当天的股价、日期和行情出处，就能看到各情景估值比这笔股价高或低多少。</p>
          <fieldset disabled={loading || !!busy} className="scenario-fields">
            <label>市场参考价（元/股）<input inputMode="decimal" value={marketPrice} placeholder="例如 75.00" onChange={event => changeText(setMarketPrice, event.target.value)} /></label>
            <label>参考价日期<input type="date" value={marketDate} onChange={event => changeText(setMarketDate, event.target.value)} /></label>
            <label className="scenario-wide">参考价来源<input value={marketSource} placeholder="例如 深交所当日收盘价" onChange={event => changeText(setMarketSource, event.target.value)} /></label>
          </fieldset>
          {!marketValid && <p className="forecast-input-error">请填大于零的股价，并补上对应日期和行情出处。</p>}
        </details>
        <details className="scenario-input-group" open={Boolean(initialForecast || !targetsValid) || undefined}>
          <summary>和之前的全年预测比较（选填）</summary>
          <p className="form-hint">可填营收或利润其中一项，再注明预测出处。结果会显示比原预测多或少多少。</p>
          <fieldset disabled={loading || !!busy} className="scenario-fields">
            <label>原全年归母净利润预测（亿元）<input inputMode="decimal" value={targetProfit} placeholder="例如 151.04" onChange={event => changeText(setTargetProfit, event.target.value)} /></label>
            <label>原全年营业收入预测（亿元）<input inputMode="decimal" value={targetRevenue} placeholder="填当时预计的全年营收" onChange={event => changeText(setTargetRevenue, event.target.value)} /></label>
            <label className="scenario-wide">原预测来源<input value={forecastSource} placeholder="例如 某证券中报点评及发布日期" onChange={event => changeText(setForecastSource, event.target.value)} /></label>
          </fieldset>
          {targetError && <p className="forecast-input-error">请填有效金额，最多十位小数，营业收入不能为负。</p>}
          {!targetsValid && !targetError && <p className="forecast-input-error">请补充原预测出自哪份研报或哪次内部测算。</p>}
        </details>
      </section>
      <section className="scenario-panel">
        <div className="scenario-section-head"><h2>示例假设 · 可编辑</h2><button type="button" className="interim-secondary" onClick={resetDemo} disabled={!!busy}>恢复示例</button></div>
        <p className="form-hint">销量和售价都和去年四季度比。下降 5% 填 -5，持平填 0。归母净利率是每 100 元营收对应的归母净利润。市盈率填倍数，例如 20。</p>
        <details className="scenario-methodology"><summary>查看计算公式</summary><p className="forecast-note">{SCENARIO_FORMULA}</p></details>
        <div className="scenario-cards">
          {assumptions.map((assumption, index) => <fieldset className={`scenario-card ${assumption.name}`} disabled={!!busy} key={assumption.name}>
            <legend>{SCENARIO_LABELS[assumption.name]}</legend>
            {ASSUMPTION_FIELDS.map(([field, label]) => <label key={field}>{label}<input aria-label={`${SCENARIO_LABELS[assumption.name]} ${label}`} inputMode="decimal" value={assumption[field]} onChange={event => changeAssumption(index, field, event.target.value)} /></label>)}
            <label>为什么这么估？
              <textarea aria-label={`${SCENARIO_LABELS[assumption.name]} 假设依据`} rows={3} value={assumption.rationale}
                placeholder="例如 渠道库存仍偏高，预计四季度销量承压" onChange={event => changeAssumption(index, 'rationale', event.target.value)} />
            </label>
          </fieldset>)}
        </div>
        <button className="forecast-primary" type="submit" disabled={!canCalculate}>{busy === 'calculate' ? '正在计算…' : '计算情景估值'}</button>
        {!canCalculate && !loading && !busy && <p className="forecast-note">请确认财报已导入、股本及来源完整，各情景参数和依据有效。</p>}
      </section>
    </form>
    {error && <p className="error" role="alert">{error}</p>}
    {result && <section className="scenario-panel">
      <div className="scenario-section-head"><h2>情景估值结果</h2><div className="scenario-actions">
        <CopyTextButton label="复制测算摘要" getText={() => [
          `${result.baseline.company_name} ${result.baseline.year} 年情景与估值`,
          ...result.rows.map(row => `${SCENARIO_LABELS[row.name]} · ${resultColumns(result).map(column => `${column.title} ${column.value(row)}`).join(' · ')}`),
          ...result.notes,
        ].join('\n')} successMessage="已复制测算摘要。" />
        <button className="interim-secondary" type="button" onClick={() => downloadScenarioReport(result, advice)}>下载 HTML 报告</button>
      </div></div>
      <ResultView result={result} />
      <div className="scenario-section-head scenario-advice-head"><h2>模型证据分析（选填）</h2><button className="interim-secondary" type="button" onClick={() => void generateAdvice()} disabled={!!busy}>{busy === 'advice' ? '正在生成…' : '生成证据分析'}</button></div>
      {adviceError && <p className="error" role="alert">{adviceError}</p>}
      {advice ? <AdviceView advice={advice} /> : <p className="forecast-note">可使用侧栏模型核查情景假设、识别风险并整理后续研究问题。上方计算由确定性公式完成。</p>}
    </section>}
  </main>
}
