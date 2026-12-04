import { splitCitations } from '../api'
import { answerFormatting } from '../answerFormatting'

export default function AnswerText({ text }: { text: string }) {
  // Some generated lists continue immediately after a citation or a full stop.
  const separated = text.replace(/(\]|。)[ \t]*(?=[-*][ \t]+[^\s*])/g, '$1\n')
  return (
    <>
      {splitCitations(separated).map((s, i) => s.type === 'cite'
        ? <span key={i} className="cite-pill">📄 {s.value}</span>
        : <span key={i}>{answerFormatting(s.value).map((part, index) => {
          switch (part.style) {
            case 'heading': return <strong key={index} className="answer-heading">{part.value}</strong>
            case 'strong': return <strong key={index} className="answer-emphasis">{part.value}</strong>
            case 'em': return <em key={index}>{part.value}</em>
            case 'code': return <code key={index}>{part.value}</code>
            default: return part.value
          }
        })}</span>)}
    </>
  )
}
