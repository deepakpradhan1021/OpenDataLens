"use client";

import React, { useState, useEffect, useCallback } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  AlertCircle,
  Database,
  ArrowRight,
  Upload,
  RefreshCw,
  Info,
  Sliders,
  ChevronRight,
  TrendingDown,
  TrendingUp,
  HelpCircle,
  ShieldAlert,
} from "lucide-react";
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
  Cell,
  ReferenceLine,
} from "recharts";
import { api, categorizeApiError } from "@/lib/api";
import { DriftAnalysisResponse } from "@/lib/types";
import { Ring } from "@/components/loading-ui/ring";
import { ContextTip } from "@/components/context-tip";

export default function DriftPage() {
  const [loading, setLoading] = useState(false);
  const [driftReport, setDriftReport] = useState<DriftAnalysisResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [splitRatio, setSplitRatio] = useState(0.5);
  const [uploading, setUploading] = useState(false);
  const [comparisonMode, setComparisonMode] = useState<"split" | "uploaded">("split");
  const [uploadedFilename, setUploadedFilename] = useState<string>("");

  const loadDrift = useCallback(async (ratio = splitRatio) => {
    setLoading(true);
    setError(null);
    setComparisonMode("split");
    try {
      const data = await api.getDriftAnalysis(ratio);
      setDriftReport(data);
    } catch (err: any) {
      const cat = categorizeApiError(err);
      if (cat.type === "cold_start") {
        setError("Waking up the backend. This may take up to 50 seconds on Render's free tier. Please click Analyze Drift again shortly.");
      } else if (cat.type === "timeout") {
        setError("Drift computation timed out after 75s. Click Analyze Drift to retry.");
      } else {
        setError(cat.message || "No active dataset found or dataset has insufficient samples. Please load a dataset first.");
      }
      setDriftReport(null);
    } finally {
      setLoading(false);
    }
  }, [splitRatio]);

  useEffect(() => {
    loadDrift();
  }, [loadDrift]);

  const handleTargetUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || uploading) return;
    setUploading(true);
    setError(null);
    try {
      const data = await api.compareTargetCSVDrift(file);
      setDriftReport(data);
      setComparisonMode("uploaded");
      setUploadedFilename(file.name);
    } catch (err: any) {
      const cat = categorizeApiError(err);
      if (cat.type === "cold_start") {
        setError("Waking up the backend. This may take up to 50 seconds on Render's free tier. Please upload your target CSV again once awake.");
      } else {
        setError(cat.message || "Failed to compare uploaded target dataset.");
      }
    } finally {
      setUploading(false);
      e.target.value = "";
    }
  };

  return (
    <div className="min-h-screen bg-background text-foreground py-8 px-4 sm:px-6 lg:px-8 pb-28 sm:pb-32 transition-colors duration-200">
      <div className="max-w-7xl mx-auto space-y-8">
        {/* Header Breadcrumb */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-border pb-6">
          <div>
            <div className="flex items-center space-x-2 text-xs text-muted-foreground font-mono mb-1.5">
              <Link href="/dashboard" className="hover:text-foreground">Workspace</Link>
              <ChevronRight className="w-3.5 h-3.5" />
              <span className="text-emerald-600 dark:text-emerald-400 font-semibold">Data Drift Detection</span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-foreground flex items-center space-x-3">
              <div className="w-9 h-9 rounded-lg bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-center text-emerald-600 dark:text-emerald-400">
                <Activity className="w-5 h-5" />
              </div>
              <span>Data Drift &amp; Stability Monitor</span>
            </h1>
            <p className="text-sm text-muted-foreground mt-1 max-w-2xl">
              Track distribution shifts between baseline reference data and target evaluation splits using Population Stability Index (PSI), Kolmogorov-Smirnov statistics, and Total Variation Distance.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex items-center space-x-1.5 px-2.5 py-1 rounded-lg border border-border bg-card text-xs">
              <span className="text-[11px] font-mono text-muted-foreground">Split:</span>
              {[
                { label: "30/70", value: 0.3 },
                { label: "50/50", value: 0.5 },
                { label: "70/30", value: 0.7 },
              ].map((opt) => (
                <button
                  key={opt.label}
                  type="button"
                  onClick={() => {
                    setSplitRatio(opt.value);
                  }}
                  className={`px-2 py-0.5 rounded font-mono text-[11px] transition-colors ${
                    comparisonMode === "split" && splitRatio === opt.value
                      ? "bg-emerald-600 text-white font-semibold"
                      : "text-muted-foreground hover:text-foreground hover:bg-muted"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>

            <label className="cursor-pointer inline-flex items-center space-x-2 px-3 py-1.5 rounded-lg border border-border bg-card hover:bg-muted text-xs font-semibold text-foreground transition-colors shadow-sm">
              <Upload className="w-3.5 h-3.5 text-muted-foreground" />
              <span>{uploading ? "Analyzing..." : "Compare Target File"}</span>
              <input
                type="file"
                accept=".csv,.tsv,.txt,.xlsx,.xls,.json,.jsonl,.pdf,.sql"
                className="hidden"
                disabled={uploading}
                onChange={handleTargetUpload}
              />
            </label>

            <button
              onClick={() => loadDrift(splitRatio)}
              disabled={loading}
              className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold shadow-sm transition-colors disabled:opacity-50"
            >
              {loading ? <Ring className="size-3.5 text-white" /> : <RefreshCw className="w-3.5 h-3.5" />}
              <span>Recalculate</span>
            </button>
          </div>
        </div>

        {/* Comparison Mode Indicator */}
        {driftReport && (
          <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5 rounded-xl border border-border bg-muted/30 text-xs">
            <div className="flex items-center space-x-2">
              <span className="font-mono uppercase text-[10px] px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 font-semibold">
                {comparisonMode === "uploaded"
                  ? "Uploaded Target Comparison"
                  : `Split Comparison (${Math.round((driftReport.reference_rows / Math.max(1, driftReport.reference_rows + driftReport.target_rows)) * 100)}% / ${Math.round((driftReport.target_rows / Math.max(1, driftReport.reference_rows + driftReport.target_rows)) * 100)}%)`}
              </span>
              <span className="text-muted-foreground">
                {comparisonMode === "uploaded"
                  ? `Comparing baseline dataset vs uploaded file '${uploadedFilename}'`
                  : `Comparing ${driftReport.reference_rows} reference rows vs ${driftReport.target_rows} target rows`}
              </span>
            </div>
            {(driftReport.insufficient_features_count ?? 0) > 0 && (
              <span className="text-[11px] font-mono text-muted-foreground">
                {driftReport.insufficient_features_count} insufficient-data feature(s)
              </span>
            )}
          </div>
        )}

        {/* Contextual Guidance */}
        <ContextTip
          id="drift-psi-guidance"
          title="Reference vs Target Splits, PSI Thresholds &amp; Stability"
          learnMoreTab="features"
          learnMoreText="Data drift guide"
          variant="amber"
        >
          Population Stability Index (PSI) flags feature shifts between reference and target data: PSI &lt; 0.1 indicates stability, 0.1–0.25 indicates moderate drift, and &gt; 0.25 warrants review. Note that statistical drift reflects distribution changes, but does not automatically prove model degradation without evaluating downstream task accuracy.
        </ContextTip>

        {/* Error Notice */}
        {error && (
          <div className="p-4 rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-sm flex items-start space-x-3">
            <AlertCircle className="w-5 h-5 text-rose-500 shrink-0 mt-0.5" />
            <div className="flex-1">
              <div className="font-semibold text-rose-800 dark:text-rose-200">Unable to Run Partition Drift Detection</div>
              <div className="text-xs text-rose-700/90 dark:text-rose-300/90 mt-0.5">{error}</div>
              <p className="text-[11px] text-rose-700/80 dark:text-rose-300/80 mt-1">
                Tip: You can still compare your workspace dataset against an external target file using <strong>Compare Target File</strong> above.
              </p>
              <div className="mt-3 flex items-center space-x-3">
                <Link
                  href="/explorer"
                  className="inline-flex items-center space-x-1.5 px-3 py-1 rounded-lg bg-rose-500/20 hover:bg-rose-500/30 text-rose-800 dark:text-rose-200 text-xs font-semibold border border-rose-500/40"
                >
                  <Database className="w-3.5 h-3.5" />
                  <span>Load Curated Dataset in Explorer</span>
                </Link>
              </div>
            </div>
          </div>
        )}

        {/* Drift Summary Cards */}
        {driftReport && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
              {/* Overall Status Card */}
              <div className="p-5 rounded-xl border border-border bg-card flex flex-col justify-between shadow-sm">
                <div className="text-xs font-mono text-muted-foreground uppercase tracking-wider">Overall Drift Status</div>
                <div className="my-3">
                  <div className={`inline-flex items-center space-x-2 px-3 py-1 rounded-full text-xs font-bold border ${
                    driftReport.overall_status === "insufficient_data"
                      ? "bg-muted border-border text-muted-foreground"
                      : driftReport.overall_status === "significant_drift"
                      ? "bg-rose-500/15 border-rose-500/30 text-rose-600 dark:text-rose-400"
                      : driftReport.overall_status === "moderate_drift"
                      ? "bg-amber-500/15 border-amber-500/30 text-amber-600 dark:text-amber-400"
                      : "bg-emerald-500/15 border-emerald-500/30 text-emerald-600 dark:text-emerald-400"
                  }`}>
                    {driftReport.overall_status === "insufficient_data" ? (
                      <AlertCircle className="w-4 h-4 text-muted-foreground" />
                    ) : driftReport.overall_status === "significant_drift" ? (
                      <AlertTriangle className="w-4 h-4" />
                    ) : driftReport.overall_status === "moderate_drift" ? (
                      <AlertCircle className="w-4 h-4" />
                    ) : (
                      <CheckCircle2 className="w-4 h-4" />
                    )}
                    <span>{driftReport.badge_label}</span>
                  </div>
                </div>
                <div className="text-xs text-muted-foreground">
                  {driftReport.reference_rows} ref rows vs {driftReport.target_rows} target rows
                </div>
              </div>

              {/* Mean PSI Card */}
              <div className="p-5 rounded-xl border border-border bg-card flex flex-col justify-between shadow-sm">
                <div className="text-xs font-mono text-muted-foreground uppercase tracking-wider">Mean Dataset PSI</div>
                <div className="text-3xl font-bold text-foreground my-2 font-mono">
                  {driftReport.mean_psi.toFixed(3)}
                </div>
                <div className="text-xs text-muted-foreground flex items-center space-x-1">
                  <span>Thresholds: Stable &lt;0.10, Warning &lt;0.25</span>
                </div>
              </div>

              {/* Drifted Features Count */}
              <div className="p-5 rounded-xl border border-border bg-card flex flex-col justify-between shadow-sm">
                <div className="text-xs font-mono text-muted-foreground uppercase tracking-wider">Features Shifted</div>
                <div className="text-3xl font-bold text-foreground my-2 font-mono">
                  <span className={driftReport.drifted_features_count > 0 ? "text-rose-500" : "text-emerald-600 dark:text-emerald-400"}>
                    {driftReport.drifted_features_count}
                  </span>
                  <span className="text-muted-foreground text-lg"> / {driftReport.total_features_evaluated}</span>
                </div>
                <div className="text-xs text-muted-foreground">
                  {driftReport.warning_features_count} moderate, {driftReport.stable_features_count} stable
                </div>
              </div>

              {/* Schema Stability */}
              <div className="p-5 rounded-xl border border-border bg-card flex flex-col justify-between shadow-sm">
                <div className="text-xs font-mono text-muted-foreground uppercase tracking-wider">Schema Integrity</div>
                <div className="text-3xl font-bold text-foreground my-2 font-mono">
                  {driftReport.schema_changes.removed_columns.length === 0 && driftReport.schema_changes.added_columns.length === 0 && (!driftReport.schema_changes.type_mismatches || driftReport.schema_changes.type_mismatches.length === 0) ? (
                    <span className="text-emerald-600 dark:text-emerald-400 text-xl font-semibold flex items-center space-x-1.5">
                      <CheckCircle2 className="w-5 h-5" />
                      <span>Consistent</span>
                    </span>
                  ) : (
                    <span className="text-amber-500 text-lg font-semibold">
                      {driftReport.schema_changes.removed_columns.length} removed, {driftReport.schema_changes.added_columns.length} added
                      {driftReport.schema_changes.type_mismatches && driftReport.schema_changes.type_mismatches.length > 0 && `, ${driftReport.schema_changes.type_mismatches.length} type shifts`}
                    </span>
                  )}
                </div>
                <div className="text-xs text-muted-foreground">
                  {driftReport.schema_changes.common_columns_count} matched columns
                </div>
              </div>
            </div>

            {/* Methodology & Statistical Interpretation Guide */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              <div className="p-4 rounded-xl border border-emerald-500/20 bg-emerald-500/5 text-xs text-foreground space-y-1.5">
                <div className="flex items-center space-x-1.5 font-bold text-emerald-700 dark:text-emerald-400">
                  <Info className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                  <span>On-Demand Partition Testing</span>
                </div>
                <p className="text-muted-foreground leading-relaxed">
                  OpenDataLens executes on-demand statistical comparisons across data splits or against an uploaded target CSV. Partition splitting compares baseline records against subsequent rows to audit structural changes, rather than claiming automated real-time background production monitoring.
                </p>
              </div>

              <div className="p-4 rounded-xl border border-border bg-card text-xs text-foreground space-y-1.5">
                <div className="flex items-center space-x-1.5 font-bold text-foreground">
                  <Sliders className="w-4 h-4 text-indigo-500" />
                  <span>Metric Benchmarks &amp; Statistical Significance</span>
                </div>
                <p className="text-muted-foreground leading-relaxed">
                  <strong>PSI &lt; 0.10:</strong> Stable. <strong>0.10–0.25:</strong> Moderate drift. <strong>&gt; 0.25:</strong> Severe population shift. Two-sample Kolmogorov-Smirnov (KS) tests flag continuous distributional divergences at <em>p &lt; 0.05</em>. Partitions with &lt;10 observations are flagged as <em>Insufficient Data</em>.
                </p>
              </div>
            </div>

            {/* Executive Guidance Banner */}
            <div className="p-4 rounded-xl border border-emerald-500/20 bg-emerald-500/5 text-xs text-foreground flex items-start space-x-3">
              <Info className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0 mt-0.5" />
              <div>
                <span className="font-semibold text-emerald-700 dark:text-emerald-400">Statistical Interpretation: </span>
                <span className="text-foreground">{driftReport.summary}</span>
                <span className="block text-muted-foreground mt-1">
                  *Note: Distribution drift does not automatically imply model degradation; it flags features requiring calibration or ground-truth validation.
                </span>
              </div>
            </div>

            {/* Feature Drift PSI Bar Chart */}
            {driftReport.features.length > 0 && (
              <div className="rounded-xl border border-border bg-card p-5 space-y-3 shadow-sm">
                <div className="flex items-center justify-between">
                  <div className="text-sm font-semibold text-foreground">Population Stability Index (PSI) by Feature</div>
                  <div className="text-[11px] font-mono text-muted-foreground">0.10 Warning • 0.25 Significant</div>
                </div>
                <div
                  className="h-56 w-full"
                  role="img"
                  aria-label="Population Stability Index bar chart across features"
                >
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={driftReport.features.slice(0, 14)} margin={{ top: 10, right: 16, left: 0, bottom: 32 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="currentColor" className="opacity-10" vertical={false} />
                      <XAxis dataKey="feature" stroke="#71717A" fontSize={11} angle={-20} textAnchor="end" interval={0} />
                      <YAxis stroke="#71717A" fontSize={11} />
                      <Tooltip
                        contentStyle={{ backgroundColor: "hsl(var(--card))", border: "1px solid hsl(var(--border))", borderRadius: "8px", fontSize: "12px", color: "hsl(var(--foreground))" }}
                        formatter={(val: any) => [Number(val).toFixed(4), "PSI Score"]}
                      />
                      <ReferenceLine y={0.1} stroke="#F59E0B" strokeDasharray="4 4" />
                      <ReferenceLine y={0.25} stroke="#F43F5E" strokeDasharray="4 4" />
                      <Bar dataKey="psi" radius={[4, 4, 0, 0]}>
                        {driftReport.features.slice(0, 14).map((feat) => (
                          <Cell
                            key={feat.feature}
                            fill={
                              feat.status === "drifted"
                                ? "#F43F5E"
                                : feat.status === "warning"
                                ? "#F59E0B"
                                : "#10B981"
                            }
                          />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}

            {/* Schema Changes & Missingness Shifts Details */}
            {(driftReport.schema_changes.removed_columns.length > 0 ||
              driftReport.schema_changes.added_columns.length > 0 ||
              (driftReport.schema_changes.type_mismatches?.length ?? 0) > 0 ||
              Object.keys(driftReport.missing_value_shifts || {}).length > 0) && (
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="rounded-xl border border-border bg-card p-4 space-y-2 text-xs">
                  <div className="font-semibold text-foreground">Schema Diff Summary</div>
                  {driftReport.schema_changes.removed_columns.length > 0 && (
                    <div className="text-rose-600 dark:text-rose-400">
                      <strong>Removed Columns:</strong> {driftReport.schema_changes.removed_columns.join(", ")}
                    </div>
                  )}
                  {driftReport.schema_changes.added_columns.length > 0 && (
                    <div className="text-amber-600 dark:text-amber-400">
                      <strong>Added Columns:</strong> {driftReport.schema_changes.added_columns.join(", ")}
                    </div>
                  )}
                  {(driftReport.schema_changes.type_mismatches?.length ?? 0) > 0 && (
                    <div className="space-y-1">
                      <strong className="text-amber-600 dark:text-amber-400">Type Mismatches:</strong>
                      {driftReport.schema_changes.type_mismatches!.map((m) => (
                        <div key={m.column} className="font-mono text-[11px] text-muted-foreground">
                          {m.column}: {m.reference_dtype} &rarr; {m.target_dtype}
                        </div>
                      ))}
                    </div>
                  )}
                  {driftReport.schema_changes.removed_columns.length === 0 &&
                    driftReport.schema_changes.added_columns.length === 0 &&
                    (driftReport.schema_changes.type_mismatches?.length ?? 0) === 0 && (
                      <div className="text-muted-foreground">No schema additions, deletions, or dtype mismatches detected.</div>
                    )}
                </div>

                <div className="rounded-xl border border-border bg-card p-4 space-y-2 text-xs">
                  <div className="font-semibold text-foreground">Missingness Rate Shifts (Ref vs Target)</div>
                  {Object.keys(driftReport.missing_value_shifts || {}).length === 0 ? (
                    <div className="text-muted-foreground">Null rates remain consistent across all common columns.</div>
                  ) : (
                    <div className="space-y-1 max-h-36 overflow-y-auto font-mono text-[11px]">
                      {Object.entries(driftReport.missing_value_shifts).map(([col, s]) => (
                        <div key={col} className="flex items-center justify-between py-0.5 border-b border-border/40">
                          <span className="text-foreground">{col}</span>
                          <span className="text-muted-foreground">
                            {s.reference_pct}% &rarr; {s.target_pct}% ({s.diff_pct >= 0 ? `+${s.diff_pct}%` : `${s.diff_pct}%`})
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* Feature Drift Detailed Table */}
            <div className="rounded-xl border border-border bg-card overflow-hidden shadow-sm">
              <div className="p-4 sm:px-6 border-b border-border flex items-center justify-between">
                <div className="text-sm font-semibold text-foreground">Feature Drift Breakdown</div>
                <div className="text-xs font-mono text-muted-foreground">
                  Sorted by PSI (Highest Drift First)
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-muted text-muted-foreground font-mono border-b border-border uppercase tracking-wider">
                    <tr>
                      <th className="py-3 px-4">Feature</th>
                      <th className="py-3 px-4">Type</th>
                      <th className="py-3 px-4">PSI Score</th>
                      <th className="py-3 px-4">Statistic / p-value</th>
                      <th className="py-3 px-4">Status</th>
                      <th className="py-3 px-4">Actionable Recommendation</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {driftReport.features.map((feat) => (
                      <tr key={feat.feature} className="hover:bg-muted/50 transition-colors">
                        <td className="py-3.5 px-4 font-mono font-semibold text-foreground">
                          {feat.feature}
                        </td>
                        <td className="py-3.5 px-4 text-muted-foreground capitalize">
                          {feat.type}
                        </td>
                        <td className="py-3.5 px-4 font-mono font-bold text-foreground">
                          {feat.psi.toFixed(4)}
                        </td>
                        <td className="py-3.5 px-4 font-mono text-muted-foreground">
                          {feat.type === "numeric" ? (
                            <span>KS={feat.ks_statistic ?? 0} (p={feat.ks_p_value ?? 1})</span>
                          ) : (
                            <span>TVD={feat.tvd ?? 0}</span>
                          )}
                        </td>
                        <td className="py-3.5 px-4">
                          <span className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-semibold uppercase font-mono ${
                            feat.status === "insufficient_data"
                              ? "bg-muted text-muted-foreground border border-border"
                              : feat.status === "drifted"
                              ? "bg-rose-500/15 text-rose-600 dark:text-rose-400 border border-rose-500/30"
                              : feat.status === "warning"
                              ? "bg-amber-500/15 text-amber-600 dark:text-amber-400 border border-amber-500/30"
                              : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30"
                          }`}>
                            {feat.status.replace("_", " ")}
                          </span>
                        </td>
                        <td className="py-3.5 px-4 text-foreground/80 max-w-md">
                          {feat.recommendation}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
