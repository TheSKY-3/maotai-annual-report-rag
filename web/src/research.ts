import {
  calculateScenario, fetchScenarioBaseline, previewForecast,
  type ForecastInput, type ForecastItem, type ForecastMetric, type ForecastReview, type ScenarioAssumption, type ScenarioResult,
} from './api'
import { DEMO_SCENARIOS, billionsToYuan, displayAmount, displayPercent, displayPrice } from './components/scenarioReport'

type Company = ForecastInput['company_code']
type Year = ForecastInput['year']
export const COMPANIES: Record<Company, string> = { '600519': '贵州茅台', '000858': '五粮液' }
export const FORECAST_METRICS: Record<ForecastMetric, string> = { revenue: '营业收入', net_profit: '归母净利润' }
export const FORECAST_EXAMPLE = {
  target: '151.04',
  source: '东吴证券中报点评',
  date: '2026-08-30',
  url: 'https://pdf.dfcfw.com/pdf/H3_AP202608301828740969_1.pdf#page=1',
}

export interface ResearchTask {
  tool: 'forecast' | 'scenario'
  company: Company | null
  year: Year | null
  metric: ForecastMetric
  target: string
  needsMetric?: boolean
  useDemo?: boolean
}

export type ResearchCard =
  | { kind: 'prompt'; task: ResearchTask }
  | { kind: 'forecast'; review: ForecastReview; company: Company; year: Year }
  | { kind: 'scenario'; result: ScenarioResult }

export function forecastQuestion(task: ResearchTask) {
  const scope = [task.company && COMPANIES[task.company], task.year && task.year + ' 年'].filter(Boolean).join(' ')
  if (!task.company || !task.year) {
    return '先补齐公司和财报年份，再填原先的全年预测。我会用三季报算出四季度还差多少。'
  }
  if (task.needsMetric) {
    return '想复核' + scope + '的营业收入预测，还是归母净利润预测？选好后，填当时预计的全年金额。'
  }
  return '你原先预计' + scope + '全年' + FORECAST_METRICS[task.metric] +
    '是多少？我会用三季报算出四季度还差多少。你也可以直接回复一个以亿元为单位的金额。'
}

export async function runForecast(company: Company, year: Year, metric: ForecastMetric, target: string, saved?: ForecastItem) {
  const subject = COMPANIES[company] + ' ' + year + ' 年'
  const metricLabel = FORECAST_METRICS[metric]
  if (saved && !saved.review) {
    throw new Error(saved.evidence_error || '该预测缺少可复核的三季报，请先补充财报。')
  }
  const review = saved?.review ?? await previewForecast({ company_code: company, year, metric, target_yuan: target })
  const change = review.required_q4_yoy_pct === null ? '' : '，较上年同期 ' + displayPercent(review.required_q4_yoy_pct)
  return {
    choice: subject + metricLabel + '原预测 ' + displayAmount(target) + ' 亿元' + (saved ? '（' + saved.source + '）' : ''),
    answer: subject + '前三季度累计' + metricLabel + '为 ' + displayAmount(review.actual_yuan) + ' 亿元。按原全年预测，四季度需实现 ' +
      displayAmount(review.required_q4_yuan) + ' 亿元' + change + '。',
    card: { kind: 'forecast', review, company, year } as const,
  }
}

export async function runValuation(company: Company, year: Year, assumptions?: ScenarioAssumption[]) {
  const baseline = await fetchScenarioBaseline(company, year)
  if (!baseline.shares) throw new Error('当前财报缺少可核对的总股本，请在财报工具中补充基线。')
  const citation = baseline.sources.find(source => /股本|股份/.test(source.label))
  const result = await calculateScenario({
    company_code: company, year, report_id: baseline.report_id, shares: baseline.shares,
    share_source: citation ? citation.label + ' P' + citation.page : '财报基线',
    market_price: null, market_date: null, market_source: null,
    target_profit_yuan: null, target_revenue_yuan: null, forecast_source: null,
    scenarios: assumptions ?? DEMO_SCENARIOS,
  })
  const subject = COMPANIES[company] + ' ' + year + ' 年'
  const { low_yuan: low, high_yuan: high } = result.range
  const range = low === null || high === null ? '在当前假设下无法得出市盈率估值区间。'
    : '情景估值为 ' + displayPrice(low) + '–' + displayPrice(high) + ' 元/股。'
  return {
    choice: subject + (assumptions ? '使用自填假设' : '使用示例假设'),
    answer: '按' + (assumptions ? '自填' : '示例') + '假设，' + subject + range,
    card: { kind: 'scenario', result } as const,
  }
}

function companyMention(text: string) {
  const moutai = /茅台|600519/i.test(text)
  const wuliangye = /五粮液|000858/i.test(text)
  return moutai === wuliangye ? null : moutai ? '600519' : '000858'
}

function yearMention(text: string) {
  return [...new Set(text.match(/(?<!\d)20\d{2}(?![\d.]|\s*亿)/g) ?? [])]
}

export function researchTask(question: string, recent: string, pending?: ResearchTask): ResearchTask | null {
  const typedAmount = /^\s*(?:原预测\s*(?:是|为)?\s*)?(-?\d+(?:\.\d+)?)\s*(?:亿(?:元)?)?[。！!]?\s*$/.exec(question)?.[1]
  if (pending?.tool === 'forecast' && typedAmount && billionsToYuan(typedAmount) !== null) {
    return { ...pending, target: typedAmount }
  }
  if (pending?.tool === 'scenario' && /^(?:就|先)?(?:按|用|采用)?示例(?:假设)?[。！!]?$/.test(question)) {
    return { ...pending, useDemo: true }
  }
  const tool = /估值|合理股价|(?:计算|测算).{0,8}市盈率/.test(question) ? 'scenario'
    : /复核.{0,40}预测|预测复核|盈利预测|达标|达到.{0,14}预测|达到.{0,14}目标|四季.{0,12}还要(?:赚|做|实现)/.test(question)
      ? 'forecast' : null
  if (!tool) return null
  const continuing = /^(?:(?:那|再|接着|继续|同样)[，、\s]*(?:要|按|用|帮|给|把|算|复核|估|测|做|对比|今年|明年|去年)|它|这家|这只|这个)/.test(question)
  const hasCompany = /茅台|五粮液|600519|000858/.test(question)
  const company = companyMention(question) ?? (!hasCompany && continuing ? companyMention(recent) : null)
  const explicitYears = yearMention(question)
  const relativeYear = /今年|去年|明年/.exec(question)?.[0]
  const years = explicitYears.length ? explicitYears : relativeYear
    ? [String(new Date().getFullYear() + (relativeYear === '去年' ? -1 : relativeYear === '明年' ? 1 : 0))]
    : continuing ? yearMention(recent) : []
  const year = years.length === 1 && /^(2025|2026)$/.test(years[0]) ? Number(years[0]) as Year : null
  const target = /(?:预测|目标)\s*(?:为|是|定在|[:：])?\s*(-?\d+(?:\.\d+)?)\s*亿(?:元)?/.exec(question)?.[1] ?? ''
  const revenue = /营收|营业(?:总)?收入/.test(question)
  const profit = /利润|净利|赚/.test(question)
  return {
    tool, company, year, target: billionsToYuan(target) === null ? '' : target,
    useDemo: /(?:按|用|采用)示例假设/.test(question) && !/(?:别|不用|不要|不采用)(?:用)?示例/.test(question),
    metric: revenue && !profit ? 'revenue' : 'net_profit',
    needsMetric: tool === 'forecast' && revenue === profit,
  }
}
