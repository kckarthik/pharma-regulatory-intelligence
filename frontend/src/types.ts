export interface Stats {
  total_trials: number
  high_alerts: number
  medium_alerts: number
  total_faers: number
  total_publications: number
  total_narratives: number
  total_briefs: number
  total_changes: number
}

export interface Alert {
  id: number
  priority: 'HIGH' | 'MEDIUM' | 'LOW'
  nct_id: string
  sponsor: string | null
  change_type: string
  relevance_score: number
  detected_date: string
  narrative: string | null
  model_name: string | null
  brief_title: string | null
  phase: string | null
  overall_status: string | null
}

export interface LandscapeEntry {
  nct_id: string
  sponsor: string | null
  drug: string | null
  phase: string | null
  overall_status: string | null
  primary_endpoint: string | null
  enrollment_target: number | null
  start_date: string | null
  est_completion_date: string | null
  relevance_score: number
  relevance_tier: string | null
  competitor_tier: string | null
}

export interface WeeklyBrief {
  id: number
  week_start: string
  week_end: string
  content: string
  high_alert_count: number
  medium_alert_count: number
  low_alert_count: number
  generated_at: string
}

export interface SearchSource {
  type: string
  id: string
  title: string
  detail: string
}

export interface SearchResult {
  answer: string
  sources: SearchSource[]
}
