import type { Stats, Alert, LandscapeEntry, WeeklyBrief, SearchResult } from '../types'

async function apiFetch<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(path, options)
  if (!res.ok) {
    throw new Error(`API error ${res.status}: ${res.statusText}`)
  }
  return res.json() as Promise<T>
}

export async function fetchStats(): Promise<Stats> {
  return apiFetch<Stats>('/api/stats')
}

export async function fetchAlerts(
  priorities: string[],
  limit: number,
  offset: number
): Promise<Alert[]> {
  const params = new URLSearchParams()
  priorities.forEach((p) => params.append('priority', p))
  params.set('limit', String(limit))
  params.set('offset', String(offset))
  return apiFetch<Alert[]>(`/api/alerts?${params.toString()}`)
}

export async function fetchAlertCount(priorities: string[]): Promise<number> {
  const params = new URLSearchParams()
  priorities.forEach((p) => params.append('priority', p))
  const data = await apiFetch<{ count: number }>(`/api/alerts/count?${params.toString()}`)
  return data.count
}

export async function fetchLandscape(filters?: {
  sponsor?: string
  phase?: string
  status?: string
}): Promise<LandscapeEntry[]> {
  const params = new URLSearchParams()
  if (filters?.sponsor) params.set('sponsor', filters.sponsor)
  if (filters?.phase) params.set('phase', filters.phase)
  if (filters?.status) params.set('status', filters.status)
  const qs = params.toString()
  return apiFetch<LandscapeEntry[]>(`/api/landscape${qs ? '?' + qs : ''}`)
}

export async function fetchLandscapeFilters(): Promise<{
  sponsors: string[]
  phases: string[]
  statuses: string[]
}> {
  return apiFetch('/api/landscape/filters')
}

export async function fetchBriefs(): Promise<WeeklyBrief[]> {
  return apiFetch<WeeklyBrief[]>('/api/briefs')
}

export async function search(question: string): Promise<SearchResult> {
  return apiFetch<SearchResult>('/api/search', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question }),
  })
}
