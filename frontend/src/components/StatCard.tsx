import React from 'react'
import type { LucideIcon } from 'lucide-react'

type ColorKey = 'blue' | 'red' | 'amber' | 'emerald' | 'violet'

interface StatCardProps {
  title: string
  value: number | string
  subtitle?: string
  icon: LucideIcon
  color: ColorKey
}

const colorMap: Record<ColorKey, { circle: string; icon: string }> = {
  blue: { circle: 'bg-blue-500/10', icon: 'text-blue-400' },
  red: { circle: 'bg-red-500/10', icon: 'text-red-400' },
  amber: { circle: 'bg-amber-500/10', icon: 'text-amber-400' },
  emerald: { circle: 'bg-emerald-500/10', icon: 'text-emerald-400' },
  violet: { circle: 'bg-violet-500/10', icon: 'text-violet-400' },
}

export default function StatCard({ title, value, subtitle, icon: Icon, color }: StatCardProps) {
  const colors = colorMap[color]

  return (
    <div className="bg-navy-900 border border-navy-700 rounded-xl p-5 flex items-start gap-4">
      <div className={`flex items-center justify-center w-11 h-11 rounded-lg flex-shrink-0 ${colors.circle}`}>
        <Icon className={`w-5 h-5 ${colors.icon}`} />
      </div>
      <div className="min-w-0">
        <p className="text-2xl font-bold text-slate-100 tabular-nums">
          {typeof value === 'number' ? value.toLocaleString() : value}
        </p>
        <p className="text-sm text-slate-400 mt-0.5">{title}</p>
        {subtitle && <p className="text-xs text-slate-600 mt-1">{subtitle}</p>}
      </div>
    </div>
  )
}
