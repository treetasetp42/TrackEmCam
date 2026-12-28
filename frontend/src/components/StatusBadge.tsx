import React from 'react'

type Tone = 'green' | 'amber' | 'red' | 'cyan' | 'gray'

const TONE_CLASSES: Record<Tone, string> = {
  green: 'border-[#22c55e]/45 bg-[#22c55e]/12 text-[#4ade80]',
  amber: 'border-[#f59e0b]/45 bg-[#f59e0b]/12 text-[#fbbf24]',
  red: 'border-[#ef4444]/45 bg-[#ef4444]/12 text-[#f87171]',
  cyan: 'border-[#38bdf8]/45 bg-[#38bdf8]/12 text-[#7dd3fc]',
  gray: 'border-[#324052] bg-[#1c2430] text-[#cbd5e1]',
}

const DOT_CLASSES: Record<Tone, string> = {
  green: 'bg-[#22c55e]',
  amber: 'bg-[#f59e0b]',
  red: 'bg-[#ef4444]',
  cyan: 'bg-[#38bdf8]',
  gray: 'bg-[#94a3b8]',
}

export function StatusBadge({
  label,
  tone = 'gray',
  dot = false,
}: {
  label: string
  tone?: Tone
  dot?: boolean
}) {
  return (
    <span
      className={`inline-flex items-center gap-1.5 border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider font-mono-tab whitespace-nowrap ${TONE_CLASSES[tone]}`}
    >
      {dot && <span className={`h-1.5 w-1.5 rounded-full ${DOT_CLASSES[tone]}`} />}
      {label}
    </span>
  )
}

export function deliveryTone(status: string): Tone {
  if (status === 'accepted') return 'green'
  if (status === 'retrying' || status === 'needs_review') return 'amber'
  if (status === 'queued') return 'cyan'
  return 'gray'
}

export function cameraStateTone(state?: string): Tone {
  if (state === 'live') return 'green'
  if (state === 'degraded') return 'amber'
  if (state === 'error') return 'red'
  return 'gray'
}
