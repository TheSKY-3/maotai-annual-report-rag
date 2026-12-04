type Style = 'plain' | 'strong' | 'em' | 'code' | 'heading'
type FormattedText = { style: Style; value: string }

export function answerFormatting(text: string): FormattedText[] {
  const spans: FormattedText[] = []
  const lines = text.split(/\r?\n/)
  for (const [index, line] of lines.entries()) {
    if (index) spans.push({ style: 'plain', value: '\n' })
    const heading = /^\s*#{1,6}[ \t]+(.+)$/.exec(line)
    if (heading) {
      spans.push({ style: 'heading', value: heading[1].replace(/[*_]{2,3}/g, '') })
      continue
    }
    const body = line.replace(/^(\s*)[-+*][ \t]+(?=\S)/, '$1• ')
    const marks = /(\*{2,3}|_{2,3}|`)([^\n]*?)\1|([*_])([^\s*_](?:[^*_\n]*?[^\s*_])?)\3/g
    let start = 0
    for (const match of body.matchAll(marks)) {
      const before = body.slice(start, match.index)
      if (before) spans.push({ style: 'plain', value: before.replace(/[*_]{2,3}/g, '') })
      const style = match[1] === '`' ? 'code' : match[1] ? 'strong' : 'em'
      spans.push({ style, value: match[2] ?? match[4] })
      start = match.index + match[0].length
    }
    const remainder = body.slice(start).replace(/[*_]{2,3}/g, '')
    if (remainder) spans.push({ style: 'plain', value: remainder })
  }
  return spans
}

export function escapeHtml(value: unknown) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]!)
}

// Only our formatting tags can become HTML. Report or model text is escaped.
export function formatAnswerHtml(value: string) {
  return answerFormatting(value).map(span => {
    const content = escapeHtml(span.value)
    if (span.style === 'plain') return content
    const tag = span.style === 'heading' ? 'strong' : span.style
    return '<' + tag + '>' + content + '</' + tag + '>'
  }).join('')
}
