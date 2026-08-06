export type CalibrationStatus = 'pending' | 'running' | 'completed' | 'cancelled' | 'failed'

export interface CalibrationJobParams {
  kind: string
  start_date: string
  end_date: string
  competitions?: string
  markets?: string
  levels?: string
  threshold?: number
  min_events?: number
  min_matches?: number
  persist?: boolean
}

/** A tracked `ImportJob` that runs the trend-calibration backtest. */
export interface CalibrationJob {
  id: number
  status: CalibrationStatus
  created_at: string | null
  started_at: string | null
  completed_at: string | null
  competitions: string
  seasons: string
  params: CalibrationJobParams
  progress_percentage: number
  current_step: string
  cancel_requested: boolean
  error_message: string | null
  logs: string
  /** `backtest_trends --json` output, or `null` before it runs. */
  result_counts: string | null
}

export interface BacktestMarketEntry {
  events: number
  fired_events: number
  baseline: number
  precision: number
  lift: number
}

export interface BacktestSweepResult {
  confidence_level: number
  z: number
  precision: number
  baseline_precision: number
  lift: number
  events: number
  matches_evaluated: number
}

/** Parsed `job.result_counts`: market keys map competition id -> lift entry. */
export interface BacktestReport {
  confidence_calibration: Record<string, BacktestSweepResult | null>
  [market: string]: Record<string, BacktestMarketEntry> | Record<string, BacktestSweepResult | null>
}

/** Body for `POST /api/trend-calibration/start/`. */
export interface StartCalibrationParams {
  start_date: string
  end_date: string
  competitions?: string
  markets?: string
  persist?: boolean
  threshold?: number
  min_events?: number
  min_matches?: number
}

/** Envelope for `GET /api/trend-calibration/latest/`. */
export interface LatestCalibrationResponse {
  job: CalibrationJob | null
}
