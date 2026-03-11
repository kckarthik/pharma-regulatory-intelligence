import React, { useEffect, useState, useMemo } from 'react'
import { ExternalLink, ChevronUp, ChevronDown, X } from 'lucide-react'
import { fetchLandscape, fetchLandscapeFilters } from '../api/client'
import type { LandscapeEntry } from '../types'

type SortKey = keyof LandscapeEntry
type SortDir = 'asc' | 'desc'

function PhaseBadge({ phase }: { phase: string | null }) {
  if (!phase) return <span className="text-slate-600">—</span>
  const p = phase.toUpperCase()
  let cls = 'bg-slate-500/10 text-slate-400 border-slate-500/20'
  if (p.includes('3')) cls = 'bg-blue-500/10 text-blue-400 border-blue-500/20'
  else if (p.includes('2')) cls = 'bg-violet-500/10 text-violet-400 border-violet-500/20'
  else if (p.includes('1')) cls = 'bg-slate-500/10 text-slate-400 border-slate-500/20'
  return (
    <span className={`inline-flex px-2 py-0.5 rounded text-xs font-medium border ${cls}`}>
      {phase}
    </span>
  )
}

function StatusBadge({ status }: { status: string | null }) {
  if (!status) return <span className="text-slate-600">—</span>
  const lower = status.toLowerCase()
  let cls = 'bg-slate-500/10 text-slate-400 border-slate-500/20'
  if (lower === 'recruiting') cls = 'bg-emerald-500/10 text-emerald-400 border-emerald-500/20'
  else if (lower === 'completed') cls = 'bg-slate-500/10 text-slate-400 border-slate-500/20'
  else if (lower === 'terminated') cls = 'bg-red-500/10 text-red-400 border-red-500/20'
  return (
    <span className={`inline-flex px-2 py-0.5 rounded text-xs font-medium border ${cls}`}>
      {status}
    </span>
  )
}

function RelevanceBar({ score }: { score: number }) {
  const pct = Math.round(score * 100)
  let barColor = 'bg-emerald-500'
  if (score >= 0.8) barColor = 'bg-blue-500'
  else if (score >= 0.6) barColor = 'bg-amber-500'
  return (
    <div className="flex items-center gap-2">
      <div className="flex-1 h-1.5 bg-navy-700 rounded-full overflow-hidden w-16">
        <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
      </div>
      <span className="text-xs text-slate-400 tabular-nums w-7">{score.toFixed(2)}</span>
    </div>
  )
}

function SortIcon({ col, sortKey, sortDir }: { col: SortKey; sortKey: SortKey; sortDir: SortDir }) {
  if (col !== sortKey) return <ChevronUp className="w-3 h-3 text-slate-600 opacity-0 group-hover:opacity-100" />
  return sortDir === 'asc'
    ? <ChevronUp className="w-3 h-3 text-blue-400" />
    : <ChevronDown className="w-3 h-3 text-blue-400" />
}

function SkeletonRow() {
  return (
    <tr className="animate-pulse">
      {Array.from({ length: 9 }).map((_, i) => (
        <td key={i} className="px-4 py-3">
          <div className="h-4 bg-navy-700 rounded w-full" />
        </td>
      ))}
    </tr>
  )
}

export default function Landscape() {
  const [entries, setEntries] = useState<LandscapeEntry[]>([])
  const [filters, setFilters] = useState<{ sponsors: string[]; phases: string[]; statuses: string[] }>({
    sponsors: [],
    phases: [],
    statuses: [],
  })
  const [sponsorSearch, setSponsorSearch] = useState('')
  const [phaseFilter, setPhaseFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [sortKey, setSortKey] = useState<SortKey>('relevance_score')
  const [sortDir, setSortDir] = useState<SortDir>('desc')

  useEffect(() => {
    Promise.all([fetchLandscape(), fetchLandscapeFilters()])
      .then(([data, filterData]) => {
        setEntries(data)
        setFilters(filterData)
      })
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [])

  const filtered = useMemo(() => {
    let result = entries
    if (sponsorSearch.trim()) {
      const q = sponsorSearch.toLowerCase()
      result = result.filter((e) => e.sponsor?.toLowerCase().includes(q))
    }
    if (phaseFilter) result = result.filter((e) => e.phase === phaseFilter)
    if (statusFilter) result = result.filter((e) => e.overall_status === statusFilter)
    return result
  }, [entries, sponsorSearch, phaseFilter, statusFilter])

  const sorted = useMemo(() => {
    return [...filtered].sort((a, b) => {
      const va = a[sortKey]
      const vb = b[sortKey]
      if (va === null || va === undefined) return 1
      if (vb === null || vb === undefined) return -1
      const cmp = va < vb ? -1 : va > vb ? 1 : 0
      return sortDir === 'asc' ? cmp : -cmp
    })
  }, [filtered, sortKey, sortDir])

  function handleSort(key: SortKey) {
    if (key === sortKey) {
      setSortDir((d) => (d === 'asc' ? 'desc' : 'asc'))
    } else {
      setSortKey(key)
      setSortDir('desc')
    }
  }

  function clearFilters() {
    setSponsorSearch('')
    setPhaseFilter('')
    setStatusFilter('')
  }

  const phase3Count = entries.filter((e) => e.phase?.toUpperCase().includes('3')).length
  const recruitingCount = entries.filter(
    (e) => e.overall_status?.toLowerCase() === 'recruiting'
  ).length
  const highRelCount = entries.filter((e) => e.relevance_score >= 0.6).length

  const columns: { key: SortKey; label: string }[] = [
    { key: 'nct_id', label: 'NCT ID' },
    { key: 'sponsor', label: 'Sponsor' },
    { key: 'drug', label: 'Drug' },
    { key: 'phase', label: 'Phase' },
    { key: 'overall_status', label: 'Status' },
    { key: 'enrollment_target', label: 'Enrollment' },
    { key: 'relevance_score', label: 'Relevance' },
    { key: 'est_completion_date', label: 'Est. Completion' },
    { key: 'competitor_tier', label: 'Tier' },
  ]

  return (
    <div className="space-y-5">
      {/* Summary metrics */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
        {[
          { label: 'Total Trials', value: entries.length, color: 'text-blue-400' },
          { label: 'Phase 3', value: phase3Count, color: 'text-violet-400' },
          { label: 'Recruiting', value: recruitingCount, color: 'text-emerald-400' },
          { label: 'High Relevance', value: highRelCount, color: 'text-amber-400' },
        ].map((m) => (
          <div key={m.label} className="bg-navy-900 border border-navy-700 rounded-xl p-4">
            <p className={`text-2xl font-bold tabular-nums ${m.color}`}>{m.value}</p>
            <p className="text-xs text-slate-500 mt-1">{m.label}</p>
          </div>
        ))}
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3">
        <input
          type="text"
          placeholder="Search sponsor..."
          value={sponsorSearch}
          onChange={(e) => setSponsorSearch(e.target.value)}
          className="px-3 py-2 rounded-lg text-sm bg-navy-900 border border-navy-700 text-slate-200 placeholder-slate-600 focus:outline-none focus:border-blue-500 w-48"
        />
        <select
          value={phaseFilter}
          onChange={(e) => setPhaseFilter(e.target.value)}
          className="px-3 py-2 rounded-lg text-sm bg-navy-900 border border-navy-700 text-slate-200 focus:outline-none focus:border-blue-500"
        >
          <option value="">All phases</option>
          {filters.phases.map((p) => (
            <option key={p} value={p}>
              {p}
            </option>
          ))}
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 rounded-lg text-sm bg-navy-900 border border-navy-700 text-slate-200 focus:outline-none focus:border-blue-500"
        >
          <option value="">All statuses</option>
          {filters.statuses.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        {(sponsorSearch || phaseFilter || statusFilter) && (
          <button
            onClick={clearFilters}
            className="flex items-center gap-1 px-3 py-2 rounded-lg text-xs text-slate-400 border border-navy-700 hover:text-slate-200 hover:border-navy-600 transition-colors"
          >
            <X className="w-3 h-3" />
            Clear filters
          </button>
        )}
        <span className="ml-auto text-xs text-slate-500">
          {sorted.length.toLocaleString()} results
        </span>
      </div>

      {/* Table */}
      <div className="bg-navy-900 border border-navy-700 rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-navy-700">
                {columns.map(({ key, label }) => (
                  <th
                    key={key}
                    onClick={() => handleSort(key)}
                    className="group px-4 py-3 text-left text-xs font-medium text-slate-500 uppercase tracking-wider cursor-pointer hover:text-slate-300 whitespace-nowrap select-none"
                  >
                    <div className="flex items-center gap-1">
                      {label}
                      <SortIcon col={key} sortKey={sortKey} sortDir={sortDir} />
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y divide-navy-700">
              {loading ? (
                Array.from({ length: 8 }).map((_, i) => <SkeletonRow key={i} />)
              ) : sorted.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-10 text-center text-slate-500">
                    No trials found matching your filters.
                  </td>
                </tr>
              ) : (
                sorted.map((entry) => (
                  <tr
                    key={entry.nct_id}
                    className="hover:bg-navy-800/50 transition-colors"
                  >
                    <td className="px-4 py-3 whitespace-nowrap">
                      <a
                        href={`https://clinicaltrials.gov/study/${entry.nct_id}`}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="flex items-center gap-1 text-blue-400 hover:text-blue-300 font-mono text-xs"
                      >
                        {entry.nct_id}
                        <ExternalLink className="w-3 h-3" />
                      </a>
                    </td>
                    <td className="px-4 py-3 text-slate-300 max-w-[180px] truncate">
                      {entry.sponsor ?? <span className="text-slate-600">—</span>}
                    </td>
                    <td className="px-4 py-3 text-slate-300 max-w-[140px] truncate">
                      {entry.drug ?? <span className="text-slate-600">—</span>}
                    </td>
                    <td className="px-4 py-3">
                      <PhaseBadge phase={entry.phase} />
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={entry.overall_status} />
                    </td>
                    <td className="px-4 py-3 text-slate-400 tabular-nums">
                      {entry.enrollment_target != null
                        ? entry.enrollment_target.toLocaleString()
                        : <span className="text-slate-600">—</span>}
                    </td>
                    <td className="px-4 py-3">
                      <RelevanceBar score={entry.relevance_score} />
                    </td>
                    <td className="px-4 py-3 text-slate-400 whitespace-nowrap text-xs">
                      {entry.est_completion_date ?? <span className="text-slate-600">—</span>}
                    </td>
                    <td className="px-4 py-3">
                      {entry.competitor_tier ? (
                        <span className="px-2 py-0.5 rounded text-xs bg-navy-800 text-slate-400 border border-navy-700">
                          {entry.competitor_tier}
                        </span>
                      ) : (
                        <span className="text-slate-600">—</span>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  )
}
