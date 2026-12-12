import type { Kpi } from "../components/KpiTile";

export interface KpiResponse {
  period: { start: string; end: string; days: number };
  comparison_period: { start: string; end: string };
  year_ago_period: { start: string; end: string };
  kpis: Kpi[];
}
export interface TimeseriesResponse {
  metric: string;
  grain: string;
  period: { start: string; end: string };
  points: { period: string; value: number }[];
  partial_last_period: boolean;
}
export interface BreakdownRow extends Record<string, unknown> {
  member: string;
  value: number;
  previous_value: number | null;
  change: number | null;
  share_of_net_sales: number | null;
  gross_margin: number | null;
  orders: number;
}
export interface BreakdownResponse {
  dimension: string;
  metric: string;
  period: { start: string; end: string };
  comparison_period: { start: string; end: string };
  rows: BreakdownRow[];
}
export interface Anomaly extends Record<string, unknown> {
  anomaly_id: number;
  metric: string;
  grain: string;
  dimension: string;
  dimension_value: string;
  period_start: string;
  period_end: string;
  observed: number;
  expected: number;
  lower_bound: number | null;
  upper_bound: number | null;
  score: number;
  direction: string;
  severity: string;
  method: string;
  evidence: Record<string, unknown>;
  possible_explanations: string[];
}
export interface AnomalyResponse {
  available: boolean;
  message?: string;
  detected_at?: string;
  counts?: { severity: string; n: number }[];
  anomalies?: Anomaly[];
  note?: string;
}
export interface ForecastPoint extends Record<string, unknown> {
  forecast_date: string;
  point_type: string;
  actual: number | null;
  predicted: number;
  lower_80: number | null;
  upper_80: number | null;
  lower_95: number | null;
  upper_95: number | null;
}
export interface ForecastResponse {
  available: boolean;
  message?: string;
  series?: string;
  model?: string;
  trained_at?: string;
  data_cutoff?: string;
  notes?: string;
  metrics?: Record<string, number>;
  candidates?: { model_name: string; is_selected: boolean; metrics: Record<string, number> }[];
  history?: { date: string; actual: number }[];
  backtest?: ForecastPoint[];
  forecast?: ForecastPoint[];
  forecast_monthly?: { month: string; predicted: number; days: number }[];
  label?: string;
}
