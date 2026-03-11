import React, { useEffect, useState } from 'react'
import {
  FlaskConical,
  AlertTriangle,
  AlertCircle,
  FileText,
  Activity,
  BookOpen,
  TrendingUp,
  ClipboardList,
  CheckCircle2,
  XCircle,
  Loader2,
} from 'lucide-react'
import StatCard from '../components/StatCard'
import { fetchStats } from '../api/client'
import type { Stats } from '../types'

interface ServiceHealth {
  ok: boolean
  label: string
  error?: string
}
interface HealthStatus {
  postgres?: ServiceHealth
  opensearch?: ServiceHealth
  ollama?: ServiceHealth
  minio?: ServiceHealth
}

function SkeletonCard() {
  return (
    <div className="bg-navy-900 border border-navy-700 rounded-xl p-5 flex items-start gap-4 animate-pulse">
      <div className="w-11 h-11 rounded-lg bg-navy-700 flex-shrink-0" />
      <div className="flex-1">
        <div className="h-7 w-20 bg-navy-700 rounded mb-2" />
        <div className="h-4 w-32 bg-navy-800 rounded" />
      </div>
    </div>
  )
}

export default function Dashboard() {
  const [stats, setStats] = useState<Stats | null>(null)
  const [loading, setLoading] = useState(true)
  const [health, setHealth] = useState<HealthStatus | null>(null)
  const [healthLoading, setHealthLoading] = useState(true)

  useEffect(() => {
    fetchStats()
      .then(setStats)
      .catch(console.error)
      .finally(() => setLoading(false))

    fetch('/api/health')
      .then((r) => r.json())
      .then(setHealth)
      .catch(console.error)
      .finally(() => setHealthLoading(false))
  }, [])

  return (
    <div className="space-y-8">
      {/* Primary metrics */}
      <div>
        <h2 className="text-sm font-medium text-slate-500 uppercase tracking-wider mb-4">
          Monitoring Overview
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          {loading ? (
            Array.from({ length: 4 }).map((_, i) => <SkeletonCard key={i} />)
          ) : (
            <>
              <StatCard
                title="Trials Tracked"
                value={stats?.total_trials ?? 0}
                subtitle="ClinicalTrials.gov"
                icon={FlaskConical}
                color="blue"
              />
              <StatCard
                title="HIGH Alerts"
                value={stats?.high_alerts ?? 0}
                subtitle="Requires immediate review"
                icon={AlertTriangle}
                color="red"
              />
              <StatCard
                title="MEDIUM Alerts"
                value={stats?.medium_alerts ?? 0}
                subtitle="Monitor closely"
                icon={AlertCircle}
                color="amber"
              />
              <StatCard
                title="Narratives Generated"
                value={stats?.total_narratives ?? 0}
                subtitle="LLM-enriched alerts"
                icon={FileText}
                color="violet"
              />
            </>
          )}
        </div>
      </div>

      {/* Secondary metrics */}
      <div>
        <h2 className="text-sm font-medium text-slate-500 uppercase tracking-wider mb-4">
          Data Pipeline
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          {loading ? (
            Array.from({ length: 4 }).map((_, i) => <SkeletonCard key={i} />)
          ) : (
            <>
              <StatCard
                title="FAERS Reports"
                value={stats?.total_faers ?? 0}
                subtitle="Adverse event records"
                icon={Activity}
                color="emerald"
              />
              <StatCard
                title="Publications"
                value={stats?.total_publications ?? 0}
                subtitle="PubMed articles indexed"
                icon={BookOpen}
                color="blue"
              />
              <StatCard
                title="Changes Detected"
                value={stats?.total_changes ?? 0}
                subtitle="Trial modifications"
                icon={TrendingUp}
                color="amber"
              />
              <StatCard
                title="Weekly Briefs"
                value={stats?.total_briefs ?? 0}
                subtitle="Intelligence summaries"
                icon={ClipboardList}
                color="violet"
              />
            </>
          )}
        </div>
      </div>

      {/* Pipeline Status */}
      <div>
        <h2 className="text-sm font-medium text-slate-500 uppercase tracking-wider mb-4">
          Pipeline Status
        </h2>
        <div className="bg-navy-900 border border-navy-700 rounded-xl p-5">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {healthLoading ? (
              Array.from({ length: 4 }).map((_, i) => (
                <div key={i} className="flex items-center gap-3 animate-pulse">
                  <div className="w-4 h-4 rounded-full bg-navy-700 flex-shrink-0" />
                  <div className="h-4 w-28 bg-navy-700 rounded" />
                </div>
              ))
            ) : (
              Object.entries(health ?? {}).map(([key, svc]) => (
                <div key={key} className="flex items-center gap-3">
                  <div className="relative flex-shrink-0">
                    {svc.ok ? (
                      <>
                        <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                        <span className="absolute top-0 left-0 w-4 h-4 rounded-full bg-emerald-400/20 animate-ping" />
                      </>
                    ) : (
                      <XCircle className="w-4 h-4 text-red-400" />
                    )}
                  </div>
                  <div>
                    <p className={`text-sm font-medium ${svc.ok ? 'text-slate-200' : 'text-red-400'}`}>
                      {svc.label}
                    </p>
                    {!svc.ok && svc.error && (
                      <p className="text-xs text-red-500 truncate max-w-[160px]">{svc.error}</p>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
