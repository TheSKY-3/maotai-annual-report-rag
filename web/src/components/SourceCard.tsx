import { useState } from 'react'
import { cropUrl, type Source } from '../api'

export default function SourceCard({ source, numbers, defaultOpen = false, index = 0 }: {
  source: Source
  numbers: string[]
  defaultOpen?: boolean
  index?: number
}) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  const badge = source.direct ? '页码直达' : index === 0 ? '最佳匹配' : ''
  const company = source.company_code === '000858' ? '五粮液 ' : source.company_code === '600519' ? '贵州茅台 ' : ''
  const report = source.report_type === 'interim' ? '中报' : '年报'
  const period = source.year + (source.report_type === 'interim' ? '年中报' : '年报')
  const imageUrl = source.highlight_url ?? (source.report_type !== 'interim' && numbers.length
    ? cropUrl(source.year, source.page, numbers, source.company_code) : null)
  const broken = imageUrl !== null && imageUrl === failedUrl
  return (
    <details className="source-card" open={defaultOpen}>
      <summary>
        <span>证据 {index + 1} · {company}{period} P{source.page}</span>
        {badge && (
          <span className={source.direct ? 'badge-direct' : 'badge-best'}>{badge}</span>
        )}
      </summary>
      {source.report_url && <p className="crop-caption">
        <a href={source.report_url} target="_blank" rel="noopener noreferrer">查看{report}原文</a>
        {source.public_source_url && <> · <a href={source.public_source_url} target="_blank" rel="noopener noreferrer">巨潮资讯披露</a></>}
      </p>}
      {imageUrl && !broken && (
        <>
          <p className="crop-tag">{source.highlight_url ? '红框标出' + report + '原文和计算用的报表数据' : '坐标核验 · 红框 = 答案引用的数字'}</p>
          <img
            className="source-crop"
            src={imageUrl}
            alt={`坐标高亮：${company}${period} P${source.page}`}
            loading={defaultOpen ? 'eager' : 'lazy'}
            onError={() => setFailedUrl(imageUrl)}
          />
          <p className="crop-caption">{period} P{source.page} 原文横带</p>
        </>
      )}
      {broken && <p className="crop-missing">这页暂时无法标出数字，可打开原文查看。</p>}
      {source.snippet && <p className="source-snippet">{source.snippet}</p>}
    </details>
  )
}
