import React, { useEffect, useState } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { FileText, AlertTriangle, AlertCircle, Info } from 'lucide-react'
import { fetchBriefs } from '../api/client'
import type { WeeklyBrief } from '../types'

export default function WeeklyBriefPage() {
  const [briefs, setBriefs] = useState<WeeklyBrief[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    fetchBriefs()
      .then((data) => {
        setBriefs(data)
        if (data.length > 0) setSelectedId(data[0].id)
      })
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [])

  const selected = briefs.find((b) => b.id === selectedId) ?? null

  if (loading) {
    return (
      <div className="space-y-5 animate-pulse">
        <div className="h-10 w-64 bg-navy-700 rounded-lg" />
        <div className="grid grid-cols-3 gap-4">
          {Array.from({ length: 3 }).map((_, i) => (
            <div key={i} className="h-24 bg-navy-900 border border-navy-700 rounded-xl" />
          ))}
        </div>
        <div className="h-96 bg-navy-900 border border-navy-700 rounded-xl" />
      </div>
    )
  }

  if (briefs.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center h-64 text-center">
        <FileText className="w-12 h-12 text-slate-600 mb-4" />
        <h3 className="text-slate-300 font-medium mb-2">No Weekly Briefs Available</h3>
        <p className="text-sm text-slate-500 max-w-sm">
          Weekly intelligence briefs are generated automatically by the Airflow pipeline. Run the
          pipeline to generate your first brief.
        </p>
      </div>
    )
  }

  return (
    <div className="space-y-5">
      {/* Week selector */}
      <div className="flex items-center gap-4">
        <label className="text-sm text-slate-400 flex-shrink-0">Select week:</label>
        <select
          value={selectedId ?? ''}
          onChange={(e) => setSelectedId(Number(e.target.value))}
          className="px-3 py-2 rounded-lg text-sm bg-navy-900 border border-navy-700 text-slate-200 focus:outline-none focus:border-blue-500"
        >
          {briefs.map((b) => (
            <option key={b.id} value={b.id}>
              {b.week_start} — {b.week_end}
            </option>
          ))}
        </select>
      </div>

      {selected && (
        <>
          {/* Alert metric cards */}
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
            <div className="bg-navy-900 border border-navy-700 rounded-xl p-4 flex items-center gap-3">
              <div className="flex items-center justify-center w-10 h-10 rounded-lg bg-red-500/10">
                <AlertTriangle className="w-5 h-5 text-red-400" />
              </div>
              <div>
                <p className="text-2xl font-bold text-red-400 tabular-nums">
                  {selected.high_alert_count}
                </p>
                <p className="text-xs text-slate-500">HIGH Alerts</p>
              </div>
            </div>
            <div className="bg-navy-900 border border-navy-700 rounded-xl p-4 flex items-center gap-3">
              <div className="flex items-center justify-center w-10 h-10 rounded-lg bg-amber-500/10">
                <AlertCircle className="w-5 h-5 text-amber-400" />
              </div>
              <div>
                <p className="text-2xl font-bold text-amber-400 tabular-nums">
                  {selected.medium_alert_count}
                </p>
                <p className="text-xs text-slate-500">MEDIUM Alerts</p>
              </div>
            </div>
            <div className="bg-navy-900 border border-navy-700 rounded-xl p-4 flex items-center gap-3">
              <div className="flex items-center justify-center w-10 h-10 rounded-lg bg-emerald-500/10">
                <Info className="w-5 h-5 text-emerald-400" />
              </div>
              <div>
                <p className="text-2xl font-bold text-emerald-400 tabular-nums">
                  {selected.low_alert_count}
                </p>
                <p className="text-xs text-slate-500">LOW Alerts</p>
              </div>
            </div>
          </div>

          {/* Generated at */}
          <p className="text-xs text-slate-500">
            Generated: {new Date(selected.generated_at).toLocaleString()}
          </p>

          {/* Markdown content */}
          <div className="bg-navy-900 border border-navy-700 rounded-xl p-6">
            <div className="prose prose-invert max-w-none text-slate-300">
              <ReactMarkdown remarkPlugins={[remarkGfm]}>
                {selected.content}
              </ReactMarkdown>
            </div>
          </div>
        </>
      )}
    </div>
  )
}
