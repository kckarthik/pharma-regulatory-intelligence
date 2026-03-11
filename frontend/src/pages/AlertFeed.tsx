import React, { useEffect, useState, useCallback } from 'react'
import { ExternalLink, ChevronLeft, ChevronRight } from 'lucide-react'
import PriorityBadge from '../components/PriorityBadge'
import { fetchAlerts, fetchAlertCount } from '../api/client'
import type { Alert } from '../types'

const PAGE_SIZE = 50

function SkeletonAlertCard() {
  return (
    <div className="bg-navy-900 border border-navy-700 rounded-xl p-5 animate-pulse space-y-3">
      <div className="flex items-center gap-3">
        <div className="h-5 w-16 bg-navy-700 rounded-full" />
        <div className="h-5 w-28 bg-navy-700 rounded" />
        <div className="h-5 w-20 bg-navy-700 rounded-full" />
        <div className="ml-auto h-4 w-10 bg-navy-700 rounded" />
      </div>
      <div className="h-4 w-48 bg-navy-800 rounded" />
      <div className="space-y-1.5">
        <div className="h-3 w-full bg-navy-800 rounded" />
        <div className="h-3 w-5/6 bg-navy-800 rounded" />
        <div className="h-3 w-4/6 bg-navy-800 rounded" />
      </div>
    </div>
  )
}

function PhaseBadge({ phase }: { phase: string | null }) {
  if (!phase) return null
  return (
    <span className="inline-flex items-center px-2 py-0.5 rounded text-xs font-medium bg-blue-500/10 text-blue-300 border border-blue-500/20">
      {phase}
    </span>
  )
}

function StatusBadge({ status }: { status: string | null }) {
  if (!status) return null
  const lower = status.toLowerCase()
  let cls = 'bg-slate-500/10 text-slate-400 border-slate-500/20'
  if (lower === 'recruiting') cls = 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
  else if (lower === 'completed') cls = 'bg-slate-500/10 text-slate-400 border-slate-500/20'
  else if (lower === 'terminated') cls = 'bg-red-500/10 text-red-400 border-red-500/20'
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium border ${cls}`}>
      {status}
    </span>
  )
}

function NarrativeText({ text }: { text: string }) {
  const [expanded, setExpanded] = useState(false)
  const lines = text.split('\n').filter(Boolean)
  const isLong = text.length > 300 || lines.length > 3
  const displayText = !isLong || expanded ? text : text.slice(0, 300) + '…'

  return (
    <div className="text-sm text-slate-400 leading-relaxed">
      <p className="whitespace-pre-wrap break-words">{displayText}</p>
      {isLong && (
        <button
          onClick={() => setExpanded(!expanded)}
          className="mt-1 text-xs text-blue-400 hover:text-blue-300 transition-colors"
        >
          {expanded ? 'Show less' : 'Show more'}
        </button>
      )}
    </div>
  )
}

export default function AlertFeed() {
  const [selectedPriorities, setSelectedPriorities] = useState<string[]>(['HIGH', 'MEDIUM'])
  const [alerts, setAlerts] = useState<Alert[]>([])
  const [totalCount, setTotalCount] = useState(0)
  const [page, setPage] = useState(0)
  const [loading, setLoading] = useState(true)
  const [priorityCounts, setPriorityCounts] = useState<Record<string, number>>({})

  useEffect(() => {
    Promise.all(
      ['HIGH', 'MEDIUM', 'LOW'].map((p) =>
        fetchAlertCount([p]).then((c) => [p, c] as [string, number])
      )
    ).then((entries) => setPriorityCounts(Object.fromEntries(entries)))
  }, [])

  const loadAlerts = useCallback(async () => {
    if (selectedPriorities.length === 0) {
      setAlerts([])
      setTotalCount(0)
      setLoading(false)
      return
    }
    setLoading(true)
    try {
      const [data, count] = await Promise.all([
        fetchAlerts(selectedPriorities, PAGE_SIZE, page * PAGE_SIZE),
        fetchAlertCount(selectedPriorities),
      ])
      setAlerts(data)
      setTotalCount(count)
    } catch (err) {
      console.error(err)
    } finally {
      setLoading(false)
    }
  }, [selectedPriorities, page])

  useEffect(() => {
    loadAlerts()
  }, [loadAlerts])

  function togglePriority(p: string) {
    setPage(0)
    setSelectedPriorities((prev) =>
      prev.includes(p) ? prev.filter((x) => x !== p) : [...prev, p]
    )
  }

  const totalPages = Math.ceil(totalCount / PAGE_SIZE)
  const start = page * PAGE_SIZE + 1
  const end = Math.min((page + 1) * PAGE_SIZE, totalCount)

  return (
    <div className="space-y-5">
      {/* Filter bar */}
      <div className="flex flex-wrap items-center gap-3">
        <span className="text-sm text-slate-500">Filter by priority:</span>
        {(['HIGH', 'MEDIUM', 'LOW'] as const).map((p) => {
          const active = selectedPriorities.includes(p)
          const count = priorityCounts[p] ?? null
          const hasData = count === null || count > 0
          const activeStyles: Record<string, string> = {
            HIGH: 'bg-red-500/20 text-red-400 border-red-500/40',
            MEDIUM: 'bg-amber-500/20 text-amber-400 border-amber-500/40',
            LOW: 'bg-emerald-500/20 text-emerald-400 border-emerald-500/40',
          }
          const inactiveStyle = hasData
            ? 'bg-navy-800 text-slate-500 border-navy-700 hover:text-slate-300'
            : 'bg-navy-800 text-slate-700 border-navy-800 cursor-not-allowed opacity-40'
          return (
            <button
              key={p}
              onClick={() => hasData && togglePriority(p)}
              disabled={!hasData}
              className={`px-3 py-1.5 rounded-full text-xs font-medium border transition-colors flex items-center gap-1.5 ${
                active ? activeStyles[p] : inactiveStyle
              }`}
            >
              {p}
              {count !== null && (
                <span className="opacity-70">({count.toLocaleString()})</span>
              )}
            </button>
          )
        })}
        {totalCount > 0 && (
          <span className="ml-auto text-xs text-slate-500">
            Showing {start}–{end} of {totalCount.toLocaleString()} alerts
          </span>
        )}
      </div>

      {/* Alert list */}
      <div className="space-y-3">
        {loading ? (
          Array.from({ length: 5 }).map((_, i) => <SkeletonAlertCard key={i} />)
        ) : alerts.length === 0 ? (
          <div className="bg-navy-900 border border-navy-700 rounded-xl p-10 text-center">
            <p className="text-slate-500">No alerts found for the selected priorities.</p>
          </div>
        ) : (
          alerts.map((alert) => (
            <div
              key={alert.id}
              className="bg-navy-900 border border-navy-700 rounded-xl p-5 space-y-3 hover:border-navy-600 transition-colors"
            >
              {/* Header */}
              <div className="flex flex-wrap items-center gap-2">
                <PriorityBadge priority={alert.priority} />
                <a
                  href={`https://clinicaltrials.gov/study/${alert.nct_id}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="flex items-center gap-1 text-sm font-mono font-medium text-blue-400 hover:text-blue-300 transition-colors"
                >
                  {alert.nct_id}
                  <ExternalLink className="w-3 h-3" />
                </a>
                <span className="px-2 py-0.5 rounded text-xs font-medium bg-navy-800 text-slate-300 border border-navy-700">
                  {alert.change_type}
                </span>
                <span className="text-xs text-slate-500 font-mono">
                  {Number(alert.relevance_score).toFixed(2)}
                </span>
                <span className="ml-auto text-xs text-slate-600">{alert.detected_date}</span>
              </div>

              {/* Sponsor / Phase / Status */}
              <div className="flex flex-wrap items-center gap-2">
                {alert.sponsor && (
                  <span className="text-sm text-slate-300">{alert.sponsor}</span>
                )}
                <PhaseBadge phase={alert.phase} />
                <StatusBadge status={alert.overall_status} />
              </div>

              {/* Brief title */}
              {alert.brief_title && (
                <p className="text-sm text-slate-300 font-medium">{alert.brief_title}</p>
              )}

              {/* Narrative */}
              {alert.narrative && <NarrativeText text={alert.narrative} />}

              {/* Model badge */}
              {alert.model_name && (
                <div>
                  <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded text-xs bg-navy-800 text-slate-500 border border-navy-700">
                    {alert.model_name === 'template' ? '📋 Template' : '🤖 LLM'}
                    <span className="text-slate-600">{alert.model_name}</span>
                  </span>
                </div>
              )}
            </div>
          ))
        )}
      </div>

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between pt-2">
          <button
            onClick={() => setPage((p) => Math.max(0, p - 1))}
            disabled={page === 0}
            className="flex items-center gap-1 px-3 py-2 rounded-lg text-sm border border-navy-700 text-slate-400 hover:text-slate-200 hover:border-navy-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            <ChevronLeft className="w-4 h-4" />
            Previous
          </button>
          <span className="text-xs text-slate-500">
            Page {page + 1} of {totalPages}
          </span>
          <button
            onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
            disabled={page >= totalPages - 1}
            className="flex items-center gap-1 px-3 py-2 rounded-lg text-sm border border-navy-700 text-slate-400 hover:text-slate-200 hover:border-navy-600 disabled:opacity-40 disabled:cursor-not-allowed transition-colors"
          >
            Next
            <ChevronRight className="w-4 h-4" />
          </button>
        </div>
      )}
    </div>
  )
}
