import React from 'react'

type Tone = 'green' | 'amber' | 'red' | 'cyan' | 'gray'

const TONE_CLASSES: Record<Tone, string> = {
  green: 'border-[var(--sem-green-border)] bg-[var(--sem-green-bg)] text-[var(--sem-green-text)]',
  amber: 'border-[var(--sem-amber-border)] bg-[var(--sem-amber-bg)] text-[var(--sem-amber-text)]',
  red: 'border-[var(--sem-red-border)] bg-[var(--sem-red-bg)] text-[var(--sem-red-text)]',
  cyan: 'border-[var(--sem-cyan-border)] bg-[var(--sem-cyan-bg)] text-[var(--sem-cyan-text)]',
  gray: 'border-[var(--sem-gray-border)] bg-[var(--sem-gray-bg)] text-[var(--sem-gray-text)]',
}

const DOT_CLASSES: Record<Tone, string> = {
  green: 'bg-[var(--sem-green)]',
  amber: 'bg-[var(--sem-amber)]',
  red: 'bg-[var(--sem-red)]',
  cyan: 'bg-[var(--sem-cyan)]',
  gray: 'bg-[var(--sem-gray)]',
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
