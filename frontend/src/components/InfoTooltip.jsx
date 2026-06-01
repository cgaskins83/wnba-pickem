import { useState, useRef, useEffect } from 'react'
import { Info } from 'lucide-react'

/**
 * Tap-to-expand explainer tooltip.
 * Usage:
 *   <InfoTooltip text="Your advantage over 50/50. Higher = better bet">Edge %</InfoTooltip>
 */
export default function InfoTooltip({ children, text, className = '' }) {
  const [open, setOpen] = useState(false)
  const ref = useRef(null)

  // Close on outside click/tap
  useEffect(() => {
    if (!open) return
    function handleClick(e) {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false)
    }
    document.addEventListener('mousedown', handleClick)
    document.addEventListener('touchstart', handleClick)
    return () => {
      document.removeEventListener('mousedown', handleClick)
      document.removeEventListener('touchstart', handleClick)
    }
  }, [open])

  return (
    <span ref={ref} className={`relative inline-flex items-center gap-1 ${className}`}>
      {children}
      <button
        type="button"
        onClick={(e) => { e.stopPropagation(); setOpen(o => !o) }}
        className="text-gray-600 hover:text-gray-400 transition-colors shrink-0"
        aria-label={`Info: ${typeof children === 'string' ? children : ''}`}
      >
        <Info size={11} />
      </button>
      {open && (
        <span
          className="absolute z-50 bottom-full left-1/2 -translate-x-1/2 mb-2 w-52 bg-surface-700 border border-surface-500 text-gray-200 text-xs rounded-lg px-3 py-2 shadow-xl leading-relaxed"
          onClick={(e) => e.stopPropagation()}
        >
          {text}
          {/* Caret */}
          <span className="absolute top-full left-1/2 -translate-x-1/2 border-4 border-transparent border-t-surface-500" />
        </span>
      )}
    </span>
  )
}
