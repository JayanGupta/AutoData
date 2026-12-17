export type ColumnType =
  | "integer"
  | "float"
  | "datetime"
  | "boolean"
  | "categorical"
  | "text";

export interface NumericStats {
  min?: number | null;
  max?: number | null;
  mean?: number | null;
  median?: number | null;
  std?: number | null;
  sum?: number | null;
  q1?: number | null;
  q3?: number | null;
  p05?: number | null;
  p95?: number | null;
  skewness?: number | null;
  kurtosis?: number | null;
}

export interface DatetimeStats {
  min?: string;
  max?: string;
  span_days?: number;
}

export interface ColumnProfile {
  name: string;
  inferred_type: ColumnType;
  confidence: number;
  semantic?: string | null;
  sensitive?: boolean;
  null_count: number;
  null_pct: number;
  distinct_count: number;
  cardinality: "low" | "medium" | "high";
  stats: NumericStats | DatetimeStats;
  top_k: Array<{ value: string; count: number }>;
  histogram: Array<{ bin_start: number; bin_end: number; count: number }>;
  sample_values: Array<string | number | null>;
}

export interface Summary {
  row_count: number;
  column_count: number;
  numeric_columns: number;
  categorical_columns: number;
  datetime_columns: number;
  text_columns: number;
  duplicate_count: number;
  total_cells: number;
  missing_cells: number;
  missing_pct: number;
}

export interface QualityIssue {
  id: string;
  severity: "high" | "medium" | "low";
  category: string;
  column: string;
  title: string;
  detail: string;
  count: number;
}

export interface QualityReport {
  issues: QualityIssue[];
  summary: {
    total_issues: number;
    high: number;
    medium: number;
    low: number;
    quality_score: number;
    categories: Record<string, number>;
  };
}

export interface DatasetInfo {
  id: string;
  name: string;
  rows: number;
  columns: number;
  created_at: number;
  last_access: number;
  file_size: number;
  file_type: string;
  favorite: boolean;
  quality_score?: number;
  snippet?: string;
  preview?: Array<Record<string, string | number | boolean | null>>;
}

export interface SampleInfo {
  name: string;
  title: string;
  description: string;
  file: string;
  file_type: string;
  size: number;
  tags: string[];
}

export interface ChartSpec {
  id: string;
  chart_type: "bar" | "line" | "histogram" | "scatter" | "heatmap" | "pie";
  title: string;
  x: string;
  y: string;
  data: Array<Record<string, unknown>>;
  aggregation?: string;
  source_x?: string;
  source_y?: string;
  columns?: string[];
  matrix?: Array<Array<number | null>>;
}

export interface Insight {
  id: string;
  category: string;
  severity: "high" | "medium" | "low";
  title: string;
  detail: string;
  numbers: Array<{ label: string; value: string }>;
  evidence: {
    chart_id?: string | null;
    columns?: string[];
  };
  query_hint?: string | null;
}

export interface AnalystResponse {
  answer: string;
  numbers: Array<{ label: string; value: string }>;
  explanation: string;
  intent?: string;
  mode: "llm" | "local" | "error";
  sql?: string | null;
  chart?: ChartSpec | null;
  query_result?: { columns: string[]; rows: Array<Array<unknown>>; row_count: number };
  related_insights?: Array<{ id: string; title: string; query_hint?: string | null }>;
}

export interface ReportResult {
  revision: string;
  format: string;
  content: string;
  markdown: string;
}

export interface RowPage {
  offset: number;
  limit: number;
  total: number;
  columns: string[];
  rows: Array<Record<string, unknown>>;
}

export interface CleaningResult {
  description: string;
  history_length: number;
  undone?: boolean;
}

export type RowOperator = "equals" | "contains" | "gt" | "lt" | "blank";

export interface RowFilter {
  column: string;
  operator: RowOperator;
  value: string;
}

export interface CleanParams {
  date_format?: string;
  column?: string;
  value?: string | number | null;
  columns?: string[];
  keep?: "first" | "last";
  operator?: RowOperator;
  expected_revision?: string;
}

export interface CleanReview {
  revision: string;
  description: string;
  rows_before: number;
  rows_after: number;
  rows_removed: number;
  cells_changed: number;
  new_blanks: number;
  rows_edited: number;
  columns_removed: string[];
  columns_added: string[];
  changed: boolean;
  examples: Array<{
    row: number;
    before: Record<string, unknown>;
    column?: string;
    after?: Record<string, unknown>;
    kept_row?: number;
    kept?: Record<string, unknown>;
  }>;
}

export interface CleaningResponse extends AnalysisSnapshot {
  cleaning?: CleaningResult;
}

export interface AnalysisSnapshot {
  revision: string;
  dataset: DatasetInfo;
  summary: Summary;
  columns: ColumnProfile[];
  quality: QualityReport;
  charts: ChartSpec[];
}

export interface AnalysisJob {
  id: string;
  name: string;
  status: "queued" | "running" | "done" | "error";
  stage: string;
  progress: number;
  message: string;
  error: string | null;
  session_id: string | null;
}

export interface CleaningStep {
  step: number;
  description: string;
}

export interface CleaningHistory {
  steps: CleaningStep[];
  length: number;
}

export type AdvancedChartType =
  | "box"
  | "distribution"
  | "area"
  | "stacked_bar"
  | "multi_line"
  | "radar"
  | "bubble"
  | "treemap"
  | "sunburst"
  | "pair_plot"
  | "correlation"
  | "violin"
  | "qq"
  | "parallel"
  | "seasonal";

export interface AdvancedChartSpec {
  chart_type: AdvancedChartType;
  title: string;
  description: string;
  data?: Array<Record<string, unknown>> | Record<string, unknown>;
  x?: string;
  y?: string;
  size?: string;
  column?: string;
  series?: string[];
  columns?: string[];
  matrix?: Array<Array<number | null>>;
}

export interface ChartRecommendation {
  chart_type: AdvancedChartType;
  title: string;
  reason: string;
}

export interface AdvancedChartsPayload {
  charts: AdvancedChartSpec[];
  recommendations: ChartRecommendation[];
}

export interface ExecutiveKpi {
  label: string;
  value: string;
  suffix?: string;
  hint: string;
  tone: "good" | "warn" | "bad" | "neutral";
}

export interface ExecutiveSummary {
  overview: string;
  kpis: ExecutiveKpi[];
  key_takeaways: Array<{ category: string; severity: string; title: string; detail: string }>;
  anomaly_flags: Array<{
    category: string;
    column?: string | null;
    severity: string;
    severity_label: string;
    message: string;
  }>;
  correlation_highlights: Array<{
    col_a: string;
    col_b: string;
    correlation: number;
    strength: string;
    message: string;
  }>;
  recommendations: Array<{ action: string; reason: string; clean_action?: string; column?: string }>;
  suggested_next: Array<{ title: string; description: string; chart: string; columns: string[] }>;
  question_suggestions: string[];
}

export type WidgetType = "kpi" | "chart" | "table" | "note";

export interface DashboardWidget {
  id: string;
  type: WidgetType;
  title: string;
  span?: 1 | 2 | 3 | 4; // grid column span
  // KPI widget properties
  column?: string;
  aggregation?: "sum" | "avg" | "min" | "max" | "count" | "unique" | "none";
  color?: string;
  prefix?: string;
  suffix?: string;
  // Chart widget properties
  chart_type?: "bar" | "line" | "area" | "pie" | "scatter" | "histogram" | "table";
  scale?: "linear" | "log";
  date_axis?: boolean;
  row_filter?: RowFilter;
  x?: string;
  y?: string;
  // Note widget properties
  content?: string;
}

export interface DashboardMetrics {
  matched_rows: number;
  kpis: Record<string, number | null>;
  charts: Record<string, Array<{ name: string; value: number }>>;
}

export interface DashboardLayout {
  title?: string;
  widgets: DashboardWidget[];
  updated_at?: number;
}

export interface GoogleSheetsImportPayload {
  urls: string[];
  combine?: boolean;
  sheet_name?: string;
}

export interface GoogleSheetsImportResponse {
  snapshot: AnalysisSnapshot;
  created_ids: string[];
  created_count: number;
  sessions: DatasetInfo[];
}

export interface MergeDatasetsPayload {
  left_session_id: string;
  right_session_id: string;
  how: "inner" | "left" | "right" | "outer" | "concat";
  left_on?: string;
  right_on?: string;
  name?: string;
}

export interface MergeDatasetsResponse {
  snapshot: AnalysisSnapshot;
  sessions: DatasetInfo[];
}

export interface SqlQueryResult {
  columns: string[];
  rows: Array<Array<string | number | boolean | null>>;
  row_count: number;
  elapsed_ms: number;
}

