import React from 'react'

interface PriorityBadgeProps {
  priority: 'HIGH' | 'MEDIUM' | 'LOW'
}

const styles: Record<string, string> = {
  HIGH: 'bg-red-500/10 text-red-400 border border-red-500/20',
  MEDIUM: 'bg-amber-500/10 text-amber-400 border border-amber-500/20',
  LOW: 'bg-emerald-500/10 text-emerald-400 border border-emerald-500/20',
}

export default function PriorityBadge({ priority }: PriorityBadgeProps) {
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${styles[priority] ?? styles.LOW}`}
    >
      {priority}
    </span>
  )
}
