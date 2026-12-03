import { useState } from 'react'

export default function CopyTextButton({ label, successMessage, getText }: {
  label: string
  successMessage: string
  getText: () => string
}) {
  const [status, setStatus] = useState<'idle' | 'pending' | 'copied' | 'failed'>('idle')

  async function copy() {
    setStatus('pending')
    try {
      await navigator.clipboard.writeText(getText())
      setStatus('copied')
    } catch {
      setStatus('failed')
    }
  }

  return (
    <div>
      <button type="button" className="revenue-copy" disabled={status === 'pending'} onClick={copy}>
        {label}
      </button>
      {status === 'copied' && <p className="revenue-copy-status" role="status">{successMessage}</p>}
      {status === 'failed' && <p className="revenue-copy-status" role="alert">复制失败。请检查浏览器的剪贴板权限后重试。</p>}
    </div>
  )
}
