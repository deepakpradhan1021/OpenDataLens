export interface CuratedDatasetItem {
  id: string;
  name: string;
  description: string;
  task: string;
  rows: number;
  cols: number;
  target?: string;
  source: string;
}

export interface HFDatasetCard {
  id: string;
  name: string;
  author: string;
  description: string;
  downloads: number;
  likes: number;
  tags: string[];
  private: boolean;
}

export interface ColumnSchemaInfo {
  name: string;
  dtype: string;
  non_null_count: number;
  null_count: number;
  unique_count: number;
  sample_value?: string;
}

export interface DatasetPreviewResponse {
  session_id: string;
  metadata: {
    id: string;
    name: string;
    description?: string;
    task?: string;
    suggested_target?: string;
    source?: string;
    is_synthetic?: boolean;
    [key: string]: any;
  };
  total_rows: number;
  total_cols: number;
  memory_mb: number;
  columns: ColumnSchemaInfo[];
  records: Record<string, any>[];
  is_full_dataset?: boolean;
  is_preview_only?: boolean;
  raw_csv?: string | null;
  raw_csv_omitted_for_quota?: boolean;
}

export interface QualityOverview {
  total_rows: number;
  total_cols: number;
  total_cells: number;
  total_missing_cells: number;
  missing_cells?: number;
  constant_columns?: number;
  completeness_score: number;
  health_score?: number;
  duplicate_rows: number;
  duplicate_pct: number;
  memory_mb: number;
}

export interface AutomatedInsightItem {
  id: string;
  category: string;
  impact_score: number;
  finding: string;
  evidence: string;
  columns: string[];
  method: string;
  interpretation: string;
  limitation: string;
}

export interface QualityRecommendation {
  type: "warning" | "danger" | "info" | "success";
  title: string;
  description: string;
  action?: string;
  columns: string[];
}

export interface QualityAnalysisResponse {
  overview: QualityOverview;
  missing_summary: Record<string, {
    missing_count: number;
    missing_pct: number;
    dtype: string;
    present_count: number;
  }>;
  column_types: {
    numeric: string[];
    categorical: string[];
    text: string[];
    datetime: string[];
    constant: string[];
    id_candidate: string[];
  };
  numeric_stats: Record<string, any>;
  categorical_stats: Record<string, any>;
  recommendations: QualityRecommendation[];
  outliers?: Record<string, {
    outlier_count: number;
    outlier_pct: number;
    lower_bound: number;
    upper_bound: number;
  }>;
  high_cardinality?: Record<string, {
    unique_count: number;
    uniqueness_ratio: number;
    risk: string;
  }>;
  high_correlation_pairs?: Array<{
    feature_1: string;
    feature_2: string;
    correlation: number;
    is_leakage_risk: boolean;
    severity: string;
  }>;
  correlation_matrix?: {
    columns: string[];
    values: (number | null)[][];
  };
  spearman_matrix?: {
    columns: string[];
    values: (number | null)[][];
  };
  categorical_associations?: Array<{
    feature_1: string;
    feature_2: string;
    cramers_v: number;
    p_value: number;
    sample_size: number;
  }>;
  automated_insights?: AutomatedInsightItem[];
}

export interface NumericDistributionBin {
  bin: string;
  min: number;
  max: number;
  count: number;
}

export interface CategoricalDistributionItem {
  category: string;
  count: number;
}

export interface ColumnDistributionResponse {
  type: "numeric" | "categorical" | "empty";
  column: string;
  min?: number;
  max?: number;
  mean?: number;
  median?: number;
  bins?: NumericDistributionBin[];
  unique?: number;
  categories?: CategoricalDistributionItem[];
  data?: any[];
}

export interface TargetCandidatesResponse {
  classification: string[];
  regression: string[];
  suggested_task: string;
  columns: string[];
}

export interface TrainModelsRequest {
  session_id?: string;
  problem_type: "classification" | "regression";
  target_col: string;
  feature_cols: string[];
  selected_models: string[];
  scaler_type: "standard" | "robust" | "minmax";
  test_size: number;
  random_state?: number;
  cv_folds?: number;
  balanced?: boolean;
}

export interface TrainJobStartResponse {
  job_id: string;
  status: string;
  total_models: number;
  message: string;
  warnings?: string[];
}

export interface ClusterAnalysisResponse {
  n_clusters: number;
  silhouette_score: number | null;
  inertia: number;
  explained_variance_ratio: number[];
  cluster_sizes: Array<{ cluster: number; count: number }>;
  points: Array<{ index: number; cluster: number; pc1: number; pc2: number }>;
  total_rows: number;
}

export interface PredictLiveResponse {
  model_key: string;
  problem_type: string;
  feature_cols: string[];
  predictions: Array<{
    row_index: number;
    prediction: string | number;
    probabilities?: Record<string, number>;
  }>;
}

export interface JobStatusResponse {
  job_id: string;
  status: "pending" | "running" | "completed" | "failed";
  progress: number;
  current_model: string;
  error?: string;
  completed_at?: number;
  completed_models?: string[];
  total_models?: number;
}

export interface ChampionModelInfo {
  name: string;
  metric: string;
  score: number;
}

export interface ModelComparisonResponse {
  problem_type: string;
  champion: ChampionModelInfo;
  scoreboard: Record<string, any>[];
  available_models: string[];
}

export interface ModelDiagnosticsResponse {
  model_name: string;
  problem_type: string;
  fit_time: number;
  metrics: Record<string, number>;
  confusion_matrix?: number[][];
  class_labels?: string[];
  classification_report?: Record<string, any>;
  residuals?: number[];
  predictions?: number[];
  ground_truth?: number[];
}

export interface FeatureImportanceItem {
  feature: string;
  importance_mean?: number;
  importance?: number;
  importance_std?: number;
  relative_pct: number;
}

export interface ExplainabilityResponse {
  model_key: string;
  model_name: string;
  problem_type: string;
  primary_metric: string;
  top_drivers: string[];
  summary: string;
  permutation_importance: FeatureImportanceItem[];
  native_importance?: FeatureImportanceItem[] | null;
  has_native_importance: boolean;
  available_models: string[];
}

export interface DriftFeatureMetric {
  feature: string;
  type: "numeric" | "categorical";
  psi: number;
  ks_statistic?: number;
  ks_p_value?: number;
  tvd?: number;
  top_shifted_category?: string;
  status: "stable" | "warning" | "drifted" | "insufficient_data";
  recommendation: string;
  reference_stats?: Record<string, any>;
  target_stats?: Record<string, any>;
}

export interface DriftAnalysisResponse {
  overall_status: "stable" | "moderate_drift" | "significant_drift" | "insufficient_data";
  badge_label: string;
  summary: string;
  mean_psi: number;
  drifted_features_count: number;
  warning_features_count: number;
  stable_features_count: number;
  insufficient_features_count?: number;
  total_features_evaluated: number;
  reference_rows: number;
  target_rows: number;
  schema_changes: {
    removed_columns: string[];
    added_columns: string[];
    common_columns_count: number;
    type_mismatches?: { column: string; reference_dtype: string; target_dtype: string }[];
  };
  missing_value_shifts: Record<string, {
    reference_pct: number;
    target_pct: number;
    diff_pct: number;
  }>;
  features: DriftFeatureMetric[];
}

export interface ExperimentRun {
  run_id: string;
  timestamp: number;
  duration_seconds: number;
  dataset_name: string;
  dataset_rows: number;
  dataset_cols: number;
  problem_type: string;
  target_col: string;
  feature_count: number;
  selected_models: string[];
  cv_folds: number;
  scaler: string;
  champion_model: string;
  scoreboard: Record<string, any>[];
}

export interface CopilotProposedAction {
  id: string;
  type: string;
  action_type: string;
  params: Record<string, any>;
  description: string;
  requires_approval: boolean;
  impact?: string | null;
}

export interface CopilotResponse {
  answer: string;
  intent: string;
  provider_used?: string;
  model?: string | null;
  suggested_followups: string[];
  proposed_action?: CopilotProposedAction | null;
  byok_warning?: string | null;
  metadata_snapshot?: {
    name: string;
    rows: number;
    cols: number;
  } | null;
  technical_details?: Record<string, any> | null;
}

export interface CopilotStatusResponse {
  has_openai: boolean;
  has_groq: boolean;
  has_openrouter?: boolean;
  has_gemini: boolean;
  active_configured_count: number;
  supports_byok: boolean;
  fallback_available: boolean;
}

export interface ExecuteActionResponse {
  success: boolean;
  action: string;
  rows: number;
  cols: number;
  can_undo: boolean;
  message: string;
}

export type ApiErrorType = "cold_start" | "timeout" | "offline" | "api_error" | "unknown";

export interface CategorizedError {
  type: ApiErrorType;
  message: string;
  statusCode?: number;
  canRetry: boolean;
}

export interface ColdStartStatus {
  isWaking: boolean;
  message: string;
  isOnline: boolean;
  elapsedSeconds?: number;
}

export interface CleanActionResponse {
  status: string;
  action: string;
  rows: number;
  cols: number;
  can_undo: boolean;
  can_redo: boolean;
  preview: DatasetPreviewResponse;
}

export interface HistoryItem {
  step: number;
  action: string;
  timestamp: number;
  rows: number;
  cols: number;
}

export interface HistoryResponse {
  history: HistoryItem[];
  can_undo: boolean;
  can_redo: boolean;
  last_action?: string | null;
}

export interface PreviewCleanResponse {
  status: "preview";
  action_type: string;
  summary: string;
  rows_before: number;
  rows_after: number;
  cols_before: number;
  cols_after: number;
  affected_column?: string | null;
  sample_before: Record<string, any>[];
  sample_after: Record<string, any>[];
  stats_before?: { min: number; max: number; mean: number; null_count: number } | null;
  stats_after?: { min: number; max: number; mean: number; null_count: number } | null;
}

export interface NamedCheckpointItem {
  name: string;
  timestamp: number;
  rows: number;
  cols: number;
  last_action?: string | null;
}

export interface NamedCheckpointsResponse {
  checkpoints: NamedCheckpointItem[];
  count: number;
}

export interface ReportPreviewResponse {
  dataset_meta: Record<string, any>;
  quality_summary: Record<string, any>;
  clean_history: Array<Record<string, any>>;
  model_evaluations: Record<string, any>;
  best_model_info: Record<string, any> | null;
  problem_type: string;
  preview_records: Array<Record<string, any>>;
  columns_summary: Array<{
    name: string;
    type: string;
    missing: number;
    unique: number;
  }>;
}

export interface SavedProject {
  id: string;
  name: string;
  description: string;
  created_at: string;
  updated_at: string;
  dataset_name: string;
  total_rows: number;
  total_columns: number;
  clean_steps_count: number;
  models_trained_count: number;
  has_dataset: boolean;
}

export interface ShareInfo {
  token: string;
  share_url: string;
  title: string;
  created_at: string;
  expires_at: string | null;
  is_password_protected: boolean;
  sections: string[];
}

export interface SharedReportResponse {
  status: "active" | "password_required" | "expired" | "not_found" | "invalid_password" | "error";
  token?: string;
  title?: string;
  created_at?: string;
  expires_at?: string | null;
  sections?: string[];
  report_data?: {
    dataset_name: string;
    source: string;
    total_rows: number;
    total_cols: number;
    columns: Array<{ name: string; type: string; null_count: number; unique_count: number }>;
    quality_overview: {
      completeness_score: number;
      health_score: number;
      duplicate_rows: number;
      missing_cells: number;
    };
    clean_history: Array<Record<string, any>>;
    ml: {
      problem_type?: string;
      target_col?: string;
      feature_cols?: string[];
      leaderboard: Array<{
        model_name: string;
        metrics: Record<string, any>;
        fit_time: number;
      }>;
    };
    preview_records?: Array<Record<string, any>>;
  };
  message?: string;
}

export interface ChartDataRequest {
  session_id?: string;
  chart_type: string;
  x_col: string;
  y_col?: string;
  aggregation?: string;
  bins?: number;
  bin_numeric?: boolean;
  sort_by?: string;
  top_n?: number;
  filter_min?: number;
  filter_max?: number;
  filter_keyword?: string;
  color_by?: string;
  exclude_nulls?: boolean;
}

export interface ChartDataInsights {
  distribution_type?: string;
  x_type?: string;
  is_binned?: boolean;
  aggregation_operator?: string;
  is_constant?: boolean;
  min_value?: number;
  max_value?: number;
  mean?: number;
  median?: number;
  std?: number;
  observations?: number;
  correlation?: number;
  trend_type?: "constant" | "chronological" | "numeric_relationship" | "categorical_comparison";
  growth_rate?: number;
  summary_text?: string;
  warning?: string;
  error?: string;
  strongest_pair?: {
    feature_a: string;
    feature_b: string;
    correlation: number;
  };
  columns?: string[];
  [key: string]: any;
}

export interface ChartDataItem {
  name?: string;
  value?: number;
  count?: number;
  x?: number;
  y?: number;
  bin_start?: number;
  bin_end?: number;
  mid?: number;
  [key: string]: any;
}

export interface ChartDataResponse {
  chart_type: string;
  x_col?: string;
  y_col?: string;
  series_keys?: string[] | null;
  data: ChartDataItem[] | { columns: string[]; matrix: Record<string, Record<string, number>> };
  insights: ChartDataInsights;
  total_rows: number;
  valid_rows?: number;
}


