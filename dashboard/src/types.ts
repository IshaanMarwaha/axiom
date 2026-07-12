export type CostTier = "free" | "cheap" | "council"

export interface ParamSpec {
  name: string
  label: string
  type: "text" | "textarea"
  required?: boolean
  placeholder?: string
}

export interface CommandSpec {
  name: string
  label: string
  blurb: string
  params: ParamSpec[]
  cost_tier: CostTier
  est_cost: string
}

export interface Card {
  kind: "council" | "bottom_line" | "verdict"
  subject: string
  conclusion: string
  why: string[]
  chips: Record<string, string>
  falsifier: string
}

export interface RunResult {
  markdown: string
  card: Card | null
  tokens_in: number
  tokens_out: number
  cost: number
  data?: unknown
}

export interface SessionTotals {
  tokens_in: number
  tokens_out: number
  cost: number
  queries: number
}

export interface SavedItem {
  id: string
  ts: number
  question: string
  card: Card | null
  markdown: string
  pinned: boolean
}

export interface SavedStatus {
  count: number
  cap: number
  pinned: number
}

export interface HoldingsResp {
  rows: Record<string, string>[]
  file: { exists: boolean; mtime: number | null; age_days: number | null }
}

export interface Directive {
  id: string
  ticker: string
  action: string
  conviction: string
  horizon: string
  status: string
  execution_state?: string
  falsifier?: string
  one_liner?: string
  expires_on?: string
  ttl_days?: number
  direction_pct?: number | null
  target_allocation?: string
}

export interface DirectivesResp {
  directives: Directive[]
  last_updated: string | null
  file: { exists: boolean; mtime: number | null; age_days: number | null }
}

export interface ScreenResp {
  screen: {
    generated?: string
    regime?: string
    council?: string[]
    tier1?: Record<string, unknown>[]
  } | null
  file: { exists: boolean; mtime: number | null; age_days: number | null }
}
