"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import {
  Award,
  BarChart3,
  ArrowRight,
  Download,
  Cpu,
  Layers,
  Sparkles,
  TrendingUp,
  FileCode,
  CheckCircle2,
  Table as TableIcon,
  HelpCircle,
  Clock,
  History,
  Activity,
  ChevronRight,
  BrainCircuit,
  Sliders,
} from "lucide-react";
import { Ring } from "@/components/loading-ui/ring";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
  Cell,
  ScatterChart,
  Scatter,
} from "recharts";
import { api, categorizeApiError, getWorkspaceId } from "@/lib/api";
import { workspaceSync } from "@/lib/workspace-sync";
import { loadActiveWorkspace } from "@/lib/workspace-restore";
import {
  ModelComparisonResponse,
  ModelDiagnosticsResponse,
  ExplainabilityResponse,
  ExperimentRun,
  PredictLiveResponse,
} from "@/lib/types";
import { ContextTip } from "@/components/context-tip";

function formatScoreValue(score: number | null | undefined, metricName?: string, problemType?: string): string {
  if (score === null || score === undefined || typeof score !== "number") return "N/A";
  const m = (metricName || "").toLowerCase();
  const isRegression = problemType === "regression" || m.includes("r²") || m.includes("r2") || m.includes("mae") || m.includes("rmse") || m.includes("mse");
  if (isRegression) {
    return score.toFixed(4);
  }
  // Classification rates: Accuracy, Macro F1, Precision, Recall
  if (score <= 1.0) {
    return `${(score * 100).toFixed(2)}%`;
  }
  return score.toFixed(4);
}

export default function ComparisonPage() {
  const [activeTab, setActiveTab] = useState<"leaderboard" | "explainability" | "experiments">("leaderboard");
  const [comparison, setComparison] = useState<ModelComparisonResponse | null>(null);
  const [loading, setLoading] = useState(true);

  // Deep inspection state
  const [selectedModel, setSelectedModel] = useState<string>("");
  const [diagnostics, setDiagnostics] = useState<ModelDiagnosticsResponse | null>(null);
  const [diagLoading, setDiagLoading] = useState(false);

  // Explainability state
  const [explainData, setExplainData] = useState<ExplainabilityResponse | null>(null);
  const [explainLoading, setExplainLoading] = useState(false);

  // Experiments state
  const [experiments, setExperiments] = useState<ExperimentRun[]>([]);
  const [expLoading, setExpLoading] = useState(false);
  const [tabError, setTabError] = useState<string | null>(null);

  // Metric to chart
  const [selectedMetric, setSelectedMetric] = useState<string>("");
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [isOfflineModels, setIsOfflineModels] = useState(false);

  // Sample local XAI & Live Prediction state
  const [sampleIdx, setSampleIdx] = useState(0);
  const [sampleExplanation, setSampleExplanation] = useState<any | null>(null);
  const [sampleLoading, setSampleLoading] = useState(false);
  const [predictInputs, setPredictInputs] = useState<Record<string, string>>({});
  const [predictLoading, setPredictLoading] = useState(false);
  const [predictResult, setPredictResult] = useState<PredictLiveResponse | null>(null);
  const [predictError, setPredictError] = useState<string | null>(null);

  useEffect(() => {
    async function init() {
      try {
        const comp = await api.getModelComparison();
        setComparison(comp);
        setIsOfflineModels(false);

        if (comp.available_models.length > 0) {
          setSelectedModel(comp.champion.name || comp.available_models[0]);
        }
        if (comp.scoreboard.length > 0) {
          const keys = Object.keys(comp.scoreboard[0]).filter(
            (k) => !["Model", "Training Time (s)", "CV Score (Mean ± Std)"].includes(k)
          );
          if (keys.length > 0) setSelectedMetric(keys[0]);

          workspaceSync.queueAutoSave({
            model_results: {
              workspace_id: getWorkspaceId(),
              problem_type: comp.problem_type,
              target_col: "target",
              feature_cols: [],
              leaderboard: comp.scoreboard.map((row) => ({
                model_name: String(row.Model || "Model"),
                metrics: row,
                fit_time: Number(row["Training Time (s)"] || 0),
              })),
              updated_at: new Date().toISOString(),
            },
          });
        }
      } catch (e) {
        try {
          const restored = await loadActiveWorkspace();
          if (restored.modelResults?.leaderboard?.length) {
            const lb = restored.modelResults.leaderboard;
            const rows = lb.map((item) => item.metrics && Object.keys(item.metrics).length ? item.metrics : { Model: item.model_name, "Training Time (s)": item.fit_time });
            const first = rows[0] || {};
            const metricKey = Object.keys(first).find((k) => !["Model", "Training Time (s)", "CV Score (Mean ± Std)"].includes(k)) || "Score";
            setComparison({
              problem_type: restored.modelResults.problem_type || "classification",
              champion: {
                name: String(first.Model || lb[0].model_name || "Champion"),
                metric: metricKey,
                score: Number(first[metricKey] || 0),
              },
              scoreboard: rows,
              available_models: rows.map((r) => String(r.Model)),
            });
            setSelectedModel(String(first.Model || lb[0].model_name));
            setSelectedMetric(metricKey);
            setIsOfflineModels(true);
          }
        } catch {
          console.error("Comparison load error:", e);
        }
      } finally {
        setLoading(false);
      }
    }
    init();
  }, []);

  useEffect(() => {
    if (!selectedModel) return;
    setDiagLoading(true);
    setTabError(null);
    api.getModelDiagnostics(selectedModel)
      .then(setDiagnostics)
      .catch((err) => {
        console.error(err);
        setTabError(categorizeApiError(err).message || "Failed to load model diagnostics.");
      })
      .finally(() => setDiagLoading(false));
  }, [selectedModel]);

  useEffect(() => {
    if (activeTab === "explainability") {
      setExplainLoading(true);
      setTabError(null);
      api.getExplainability(selectedModel)
        .then(setExplainData)
        .catch((err) => {
          console.error(err);
          setTabError(categorizeApiError(err).message || "Failed to compute feature explainability.");
        })
        .finally(() => setExplainLoading(false));
    }
    if (activeTab === "experiments") {
      setExpLoading(true);
      setTabError(null);
      api.getExperiments()
        .then((res) => setExperiments(res.experiments || []))
        .catch((err) => {
          console.error(err);
          setTabError(categorizeApiError(err).message || "Failed to load experiment history.");
        })
        .finally(() => setExpLoading(false));
    }
  }, [activeTab, selectedModel]);

  useEffect(() => {
    if (activeTab !== "explainability") return;
    setSampleLoading(true);
    api.explainSample(sampleIdx, selectedModel)
      .then((res) => {
        setSampleExplanation(res);
        if (res?.feature_values) {
          const initMap: Record<string, string> = {};
          res.feature_values.forEach((fv: any) => {
            initMap[fv.feature] = String(fv.value ?? "");
          });
          setPredictInputs((prev) => (Object.keys(prev).length === 0 ? initMap : prev));
        }
      })
      .catch((err) => {
        console.error(err);
      })
      .finally(() => setSampleLoading(false));
  }, [activeTab, selectedModel, sampleIdx]);

  const handleDownloadModel = async (modelName: string) => {
    try {
      setDownloadError(null);
      await api.downloadFileWithAuth(api.downloadModelPipeline(modelName), `${modelName}_pipeline.joblib`);
    } catch (err: any) {
      console.error("Failed to download model pipeline:", err);
      setDownloadError(categorizeApiError(err).message || "Failed to download serialized model pipeline.");
    }
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-background text-foreground flex items-center justify-center p-8">
        <div className="p-8 rounded-2xl border border-border bg-card text-center space-y-3 shadow-lg">
          <Ring className="size-7 text-emerald-500 mx-auto" />
          <div className="text-xs font-mono text-muted-foreground">
            Synthesizing cross-validation metrics, leaderboard rankings, and explainability vectors...
          </div>
        </div>
      </div>
    );
  }

  if (!comparison || comparison.scoreboard.length === 0) {
    return (
      <div className="min-h-screen bg-background text-foreground p-8 flex items-center justify-center">
        <div className="max-w-xl mx-auto rounded-2xl border border-border bg-card p-10 text-center space-y-5 shadow-sm">
          <div className="w-12 h-12 rounded-2xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-600 dark:text-emerald-400 flex items-center justify-center mx-auto">
            <BarChart3 className="w-6 h-6" />
          </div>
          <div className="space-y-1.5">
            <h3 className="text-base font-bold text-foreground">No Models Evaluated Yet</h3>
            <p className="text-xs text-muted-foreground max-w-sm mx-auto leading-relaxed">
              Dispatch training jobs in the ML Studio to compare cross-validated models and view feature explainability on your active dataset.
            </p>
          </div>
          <Link
            href="/studio"
            className="inline-flex items-center space-x-2 px-4 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold shadow-sm transition-all"
          >
            <span>Open ML Studio</span>
            <ArrowRight className="w-3.5 h-3.5" />
          </Link>
        </div>
      </div>
    );
  }

  const chartData = comparison.scoreboard.map((row) => ({
    name: row["Model"],
    value: typeof row[selectedMetric] === "number" ? row[selectedMetric] : 0,
  }));

  const metricOptions = Object.keys(comparison.scoreboard[0]).filter(
    (k) => !["Model", "Training Time (s)", "CV Score (Mean ± Std)"].includes(k)
  );

  return (
    <div className="min-h-screen bg-background text-foreground p-4 sm:p-6 lg:p-8 pb-28 sm:pb-32 selection:bg-emerald-500 selection:text-white transition-colors duration-200">
      <div className="max-w-7xl mx-auto space-y-8">
        {/* Header Breadcrumb */}
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-6 border-b border-border">
          <div className="space-y-1">
            <div className="flex items-center space-x-2 text-xs font-mono text-muted-foreground mb-1">
              <Link href="/studio" className="hover:text-foreground">ML Studio</Link>
              <ChevronRight className="w-3.5 h-3.5" />
              <span className="text-emerald-600 dark:text-emerald-400 font-semibold">Model Evaluation &amp; Explainability</span>
            </div>
            <h1 className="text-2xl sm:text-3xl font-bold tracking-tight text-foreground flex items-center space-x-3">
              <span>Model Comparison &amp; Intelligence</span>
            </h1>
          </div>

          <div className="flex items-center space-x-3">
            <Link
              href="/drift"
              className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg border border-border bg-card hover:bg-muted text-foreground text-xs font-semibold transition-colors shadow-sm"
            >
              <Activity className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span>Data Drift</span>
            </Link>

            <Link
              href="/reports"
              className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold shadow-sm shadow-emerald-600/30 transition-all"
            >
              <FileCode className="w-3.5 h-3.5" />
              <span>Export Reports</span>
            </Link>
          </div>
        </div>

        {/* Contextual Guidance */}
        <ContextTip
          id="comparison-metrics-guidance"
          title="Model Leaderboard &amp; Metric Interpretation"
          learnMoreTab="features"
          learnMoreText="Model comparison guide"
          variant="emerald"
        >
          Compare cross-validated models across accuracy, F1, ROC-AUC, Log Loss, and training duration. The champion model is selected using cross-validation scores on out-of-fold predictions. Always consider inference latency alongside raw score when deploying models.
        </ContextTip>

        {/* Champion Model Banner */}
        <div className="rounded-2xl border border-emerald-500/30 bg-gradient-to-r from-emerald-950/20 via-emerald-900/10 to-card p-6 flex flex-col md:flex-row md:items-center justify-between gap-5 shadow-md shadow-emerald-950/10">
          <div className="flex items-center space-x-4">
            <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-emerald-500 to-teal-600 text-white flex items-center justify-center font-bold text-xl shadow-md shadow-emerald-600/30 shrink-0">
              ★
            </div>
            <div className="space-y-1">
              <div className="text-xs font-semibold text-emerald-600 dark:text-emerald-400 uppercase tracking-wider font-mono">
                Champion Model Architecture
              </div>
              <div className="text-xl font-bold text-foreground">
                {comparison.champion.name}
              </div>
              <div className="text-xs text-muted-foreground font-mono">
                Primary Metric: {comparison.champion.metric} ={" "}
                <span className="font-bold text-emerald-600 dark:text-emerald-400">
                  {formatScoreValue(comparison.champion.score, comparison.champion.metric, comparison.problem_type)}
                </span>
              </div>
            </div>
          </div>

          <div className="flex items-center space-x-2">
            <button
              onClick={() => handleDownloadModel(comparison.champion.name)}
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold shadow-sm flex items-center space-x-2 transition-all active:scale-95"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Export .joblib Binary</span>
            </button>
          </div>
        </div>

        {(downloadError || tabError) && (
          <div role="alert" className="p-3 rounded-xl border border-rose-500/30 bg-rose-500/10 text-rose-700 dark:text-rose-300 text-xs flex items-center justify-between gap-2">
            <span>{downloadError || tabError}</span>
            <button type="button" onClick={() => { setDownloadError(null); setTabError(null); }} className="underline text-[11px] shrink-0">
              Dismiss
            </button>
          </div>
        )}

        {/* Navigation Tabs */}
        <div aria-label="Model comparison sections" className="flex flex-wrap items-center gap-2 border-b border-border pb-2">
          <button
            type="button"
            aria-pressed={activeTab === "leaderboard"}
            onClick={() => setActiveTab("leaderboard")}
            className={`px-4 py-2 rounded-lg text-xs font-semibold transition-all flex items-center space-x-2 ${
              activeTab === "leaderboard"
                ? "bg-muted text-foreground border border-border shadow-sm"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            <BarChart3 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
            <span>Scoreboard &amp; Leaderboard</span>
          </button>

          <button
            type="button"
            aria-pressed={activeTab === "explainability"}
            onClick={() => setActiveTab("explainability")}
            className={`px-4 py-2 rounded-lg text-xs font-semibold transition-all flex items-center space-x-2 ${
              activeTab === "explainability"
                ? "bg-muted text-foreground border border-border shadow-sm"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            <BrainCircuit className="w-3.5 h-3.5 text-purple-500" />
            <span>Explainable AI (XAI)</span>
          </button>

          <button
            type="button"
            aria-pressed={activeTab === "experiments"}
            onClick={() => setActiveTab("experiments")}
            className={`px-4 py-2 rounded-lg text-xs font-semibold transition-all flex items-center space-x-2 ${
              activeTab === "experiments"
                ? "bg-muted text-foreground border border-border shadow-sm"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            <History className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
            <span>Experiment History</span>
          </button>
        </div>

        {/* TAB 1: LEADERBOARD & VISUALIZATION */}
        {activeTab === "leaderboard" && (
          <div className="space-y-8">
            {/* Tournament Scoreboard Table */}
            <div className="rounded-2xl border border-border bg-card overflow-hidden shadow-sm">
              <div className="p-4 sm:p-5 bg-muted/40 border-b border-border flex items-center justify-between">
                <h3 className="font-semibold text-sm text-foreground">
                  Model Performance Scoreboard ({comparison.scoreboard.length} Algorithms)
                </h3>
                <span className="text-xs font-mono text-muted-foreground">
                  Ranked by {comparison.champion.metric}
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs font-mono">
                  <thead className="bg-muted text-muted-foreground border-b border-border uppercase text-[11px]">
                    <tr>
                      <th className="p-3.5">Rank</th>
                      <th className="p-3.5">Model Algorithm</th>
                      {metricOptions.map((m) => (
                        <th key={m} className="p-3.5 text-right">{m}</th>
                      ))}
                      <th className="p-3.5 text-center">CV Score (Mean ± Std)</th>
                      <th className="p-3.5 text-right">Train Time (s)</th>
                      <th className="p-3.5 text-center">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {comparison.scoreboard.map((row, idx) => {
                      const isChamp = row["Model"] === comparison.champion.name;
                      const isSelected = row["Model"] === selectedModel;
                      return (
                        <tr
                          key={row["Model"]}
                          className={`hover:bg-muted/40 transition-colors ${
                            isSelected ? "bg-muted/70" : ""
                          }`}
                        >
                          <td className="p-3.5 font-bold">
                            {isChamp ? <span className="text-amber-500 font-semibold">#1 ★</span> : <span className="text-muted-foreground">#{idx + 1}</span>}
                          </td>
                          <td className="p-3.5 font-semibold text-foreground">
                            <div className="flex items-center space-x-2">
                              <span className={`w-2 h-2 rounded-full ${isChamp ? "bg-amber-500" : "bg-emerald-500"}`} />
                              <span>{row["Model"]}</span>
                            </div>
                          </td>
                          {metricOptions.map((m) => (
                            <td key={m} className="p-3.5 text-right font-bold text-foreground">
                              {typeof row[m] === "number" ? formatScoreValue(row[m], m, comparison.problem_type) : row[m]}
                            </td>
                          ))}
                          <td className="p-3.5 text-center font-bold text-emerald-600 dark:text-emerald-400">
                            {row["CV Score (Mean ± Std)"] || "N/A"}
                          </td>
                          <td className="p-3.5 text-right text-muted-foreground">
                            {row["Training Time (s)"]}s
                          </td>
                          <td className="p-3.5 text-center">
                            <button
                              onClick={() => setSelectedModel(row["Model"])}
                              className={`px-2.5 py-1 rounded-md text-[11px] font-semibold transition-all ${
                                isSelected
                                  ? "bg-emerald-600 text-white"
                                  : "bg-muted hover:bg-muted/80 text-foreground border border-border"
                              }`}
                            >
                              Inspect
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>

            {/* Metric Comparison Bar Chart */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <div className="min-w-0 p-5 rounded-2xl border border-border bg-card space-y-4 shadow-sm">
                <div className="flex items-center justify-between">
                  <h3 className="font-semibold text-sm text-foreground">Algorithm Benchmark Comparison</h3>
                  <select
                    value={selectedMetric}
                    onChange={(e) => setSelectedMetric(e.target.value)}
                    className="p-1.5 rounded-lg border border-border bg-background text-xs font-mono text-foreground"
                  >
                    {metricOptions.map((m) => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                  </select>
                </div>
                <div className="h-64 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartData} margin={{ top: 10, right: 10, left: -20, bottom: 20 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="currentColor" className="opacity-10" vertical={false} />
                      <XAxis dataKey="name" stroke="#71717A" fontSize={10} interval={0} angle={-15} textAnchor="end" />
                      <YAxis stroke="#71717A" fontSize={11} domain={[0, "auto"]} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "hsl(var(--card))",
                          borderColor: "hsl(var(--border))",
                          borderRadius: "8px",
                          fontSize: "12px",
                          color: "hsl(var(--foreground))",
                        }}
                      />
                      <Bar dataKey="value" fill="#10B981" radius={[4, 4, 0, 0]}>
                        {chartData.map((entry, index) => (
                          <Cell
                            key={`cell-${index}`}
                            fill={entry.name === comparison.champion.name ? "#F59E0B" : "#10B981"}
                          />
                        ))}
                      </Bar>
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              {/* Model Diagnostics Inspector */}
              <div className="min-w-0 p-5 rounded-2xl border border-border bg-card space-y-4 shadow-sm">
                <div className="flex items-center justify-between">
                  <div>
                    <h3 className="font-semibold text-sm text-foreground">Active Inspector: {selectedModel}</h3>
                    <div className="text-xs font-mono text-muted-foreground">
                      Problem Type: {comparison.problem_type}
                    </div>
                  </div>
                </div>

                {diagLoading ? (
                  <div className="h-64 flex items-center justify-center text-xs font-mono text-muted-foreground space-x-2">
                    <Ring className="size-4 text-emerald-500" />
                    <span>Loading diagnostic vectors...</span>
                  </div>
                ) : diagnostics ? (
                  <div className="space-y-4">
                    {diagnostics.confusion_matrix && (
                      <div className="space-y-2">
                        <div className="text-xs font-medium text-muted-foreground">
                          Confusion Matrix (Ground Truth vs Prediction)
                        </div>
                        <div className="overflow-x-auto p-3 rounded-xl bg-muted/40 border border-border">
                          <table className="w-full text-center text-xs font-mono">
                            <thead>
                              <tr className="border-b border-border text-[11px] text-muted-foreground">
                                <th className="p-1.5">True \ Pred</th>
                                {(diagnostics.class_labels || []).map((l) => (
                                  <th key={l} className="p-1.5">{l}</th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {diagnostics.confusion_matrix.map((row, rIdx) => (
                                <tr key={rIdx} className="border-b border-border/50">
                                  <td className="p-1.5 text-[11px] font-semibold text-muted-foreground">
                                    {diagnostics.class_labels?.[rIdx] || `C${rIdx}`}
                                  </td>
                                  {row.map((cellVal, cIdx) => (
                                    <td
                                      key={cIdx}
                                      className={`p-2 font-bold rounded ${
                                        rIdx === cIdx
                                          ? "bg-emerald-500/20 text-emerald-700 dark:text-emerald-300"
                                          : cellVal > 0
                                          ? "bg-rose-500/10 text-rose-500"
                                          : "text-muted-foreground/60"
                                      }`}
                                    >
                                      {cellVal}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}

                    {diagnostics.residuals && diagnostics.ground_truth && (
                      <div className="space-y-2">
                        <div className="text-xs font-medium text-muted-foreground">
                          Residual Error Vectors (y_true vs residual error)
                        </div>
                        <div className="h-48 w-full">
                          <ResponsiveContainer width="100%" height="100%">
                            <ScatterChart>
                              <CartesianGrid strokeDasharray="2 2" stroke="currentColor" className="opacity-10" />
                              <XAxis dataKey="y_true" name="True Value" stroke="#71717A" fontSize={11} />
                              <YAxis dataKey="residual" name="Residual" stroke="#71717A" fontSize={11} />
                              <Tooltip
                                contentStyle={{
                                  backgroundColor: "hsl(var(--card))",
                                  border: "1px solid hsl(var(--border))",
                                  borderRadius: "8px",
                                  fontSize: "12px",
                                  color: "hsl(var(--foreground))",
                                }}
                              />
                              <Scatter
                                data={diagnostics.residuals.map((r, i) => ({
                                  residual: r,
                                  y_true: diagnostics.ground_truth?.[i] ?? i,
                                }))}
                                fill="#10B981"
                              />
                            </ScatterChart>
                          </ResponsiveContainer>
                        </div>
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="h-64 flex items-center justify-center text-xs font-mono text-muted-foreground">
                    Select an algorithm to view diagnostics
                  </div>
                )}
              </div>
            </div>
          </div>
        )}

        {/* TAB 2: EXPLAINABLE AI (XAI) */}
        {activeTab === "explainability" && (
          <div className="space-y-6">
            <div className="p-5 rounded-2xl border border-border bg-card space-y-5 shadow-sm">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-border pb-4">
                <div>
                  <h3 className="font-bold text-base text-foreground flex items-center space-x-2">
                    <BrainCircuit className="w-4 h-4 text-purple-500" />
                    <span>Explainable AI (Permutation Feature Importance)</span>
                  </h3>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Measuring the drop in model generalization performance when each feature is permuted across held-out test records.
                  </p>
                </div>
                {explainData && (
                  <div className="text-xs font-mono px-2.5 py-1 rounded-md bg-purple-500/10 border border-purple-500/20 text-purple-600 dark:text-purple-400">
                    Inspecting: {explainData.model_name}
                  </div>
                )}
              </div>

              {explainLoading ? (
                <div className="h-64 flex items-center justify-center text-xs font-mono text-muted-foreground space-x-2">
                  <Ring className="size-5 text-purple-500" />
                  <span>Computing permutation importances and coefficient impact...</span>
                </div>
              ) : explainData ? (
                <div className="space-y-6">
                  {/* Top Drivers Alert */}
                  <div className="p-4 rounded-xl border border-purple-500/30 bg-purple-500/10 text-xs text-purple-700 dark:text-purple-200">
                    <span className="font-bold text-purple-800 dark:text-purple-300">Executive Insight: </span>
                    {explainData.summary}
                  </div>

                  {/* Permutation Importance Bar Chart */}
                  <div className="space-y-3">
                    <div className="text-xs font-semibold text-foreground uppercase tracking-wider font-mono">
                      Permutation Importance Distribution (% Relative Score Drop)
                    </div>
                    <div className="h-64 w-full">
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart
                          data={explainData.permutation_importance}
                          layout="vertical"
                          margin={{ top: 5, right: 30, left: 60, bottom: 5 }}
                        >
                          <CartesianGrid strokeDasharray="2 2" stroke="currentColor" className="opacity-10" horizontal={false} />
                          <XAxis type="number" stroke="#71717A" fontSize={10} domain={[0, "auto"]} />
                          <YAxis dataKey="feature" type="category" stroke="#71717A" fontSize={11} />
                          <Tooltip
                            contentStyle={{
                              backgroundColor: "hsl(var(--card))",
                              border: "1px solid hsl(var(--border))",
                              borderRadius: "8px",
                              fontSize: "12px",
                              color: "hsl(var(--foreground))",
                            }}
                          />
                          <Bar dataKey="relative_pct" name="Relative % Importance" fill="#A855F7" radius={[0, 4, 4, 0]} />
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  </div>

                  {/* Importance Ranking Table */}
                  <div className="overflow-x-auto rounded-xl border border-border">
                    <table className="w-full text-left text-xs font-mono">
                      <thead className="bg-muted text-muted-foreground border-b border-border uppercase text-[11px]">
                        <tr>
                          <th className="p-3">Rank</th>
                          <th className="p-3">Feature Name</th>
                          <th className="p-3 text-right">Mean Metric Drop</th>
                          <th className="p-3 text-right">Standard Deviation</th>
                          <th className="p-3 text-right">Relative Weight</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-border">
                        {explainData.permutation_importance.map((item, idx) => (
                          <tr key={item.feature} className="hover:bg-muted/40">
                            <td className="p-3 font-bold text-muted-foreground">#{idx + 1}</td>
                            <td className="p-3 font-semibold text-foreground">{item.feature}</td>
                            <td className="p-3 text-right font-bold text-purple-600 dark:text-purple-400">
                              {item.importance_mean?.toFixed(4) ?? 0}
                            </td>
                            <td className="p-3 text-right text-muted-foreground">
                              ±{item.importance_std?.toFixed(4) ?? 0}
                            </td>
                            <td className="p-3 text-right font-bold text-foreground">
                              {item.relative_pct}%
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {/* Local Sample Attribution & Live Predictor */}
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 pt-4 border-t border-border">
                    <div className="p-4 rounded-xl border border-border bg-muted/20 space-y-3">
                      <div className="flex items-center justify-between">
                        <div>
                          <div className="text-xs font-bold text-foreground">Single-Row Perturbation Attribution</div>
                          <div className="text-[11px] text-muted-foreground">Measures prediction sensitivity when shifting each feature to median/mode baseline</div>
                        </div>
                        <div className="flex items-center space-x-1.5 text-xs">
                          <span className="text-muted-foreground">Row #</span>
                          <input
                            type="number"
                            min={0}
                            value={sampleIdx}
                            onChange={(e) => setSampleIdx(Math.max(0, Number(e.target.value)))}
                            className="w-16 bg-card border border-border rounded px-2 py-1 text-xs font-mono text-foreground"
                          />
                        </div>
                      </div>
                      {sampleLoading ? (
                        <div className="text-xs text-muted-foreground font-mono">Computing local attributions...</div>
                      ) : sampleExplanation ? (
                        <div className="space-y-2 text-xs">
                          <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/20 flex items-center justify-between">
                            <span className="text-muted-foreground">Predicted Output:</span>
                            <span className="font-mono font-bold text-emerald-700 dark:text-emerald-300">
                              {sampleExplanation.predicted_value}
                            </span>
                          </div>
                          <div className="space-y-1 max-h-48 overflow-y-auto">
                            {(sampleExplanation.feature_values || []).map((fv: any) => (
                              <div key={fv.feature} className="flex items-center justify-between py-1 px-2 rounded bg-card border border-border/60 font-mono text-[11px]">
                                <span className="truncate max-w-[140px] text-foreground">{fv.feature} = {fv.value}</span>
                                <span className={fv.impact_score > 0 ? "text-emerald-600 dark:text-emerald-400" : fv.impact_score < 0 ? "text-rose-500" : "text-muted-foreground"}>
                                  {fv.impact_score > 0 ? `+${fv.impact_score}` : fv.impact_score ?? 0}
                                </span>
                              </div>
                            ))}
                          </div>
                        </div>
                      ) : (
                        <div className="text-xs text-muted-foreground">Select a trained model to inspect local attributions.</div>
                      )}
                    </div>

                    <div className="p-4 rounded-xl border border-border bg-muted/20 space-y-3">
                      <div className="flex items-center justify-between">
                        <div>
                          <div className="text-xs font-bold text-foreground">Live What-If Prediction Scorer</div>
                          <div className="text-[11px] text-muted-foreground">Test custom feature values through `{selectedModel}` pipeline</div>
                        </div>
                        <button
                          type="button"
                          disabled={predictLoading || isOfflineModels || Object.keys(predictInputs).length === 0}
                          onClick={async () => {
                            setPredictLoading(true);
                            setPredictError(null);
                            try {
                              const res = await api.predictWithModel([predictInputs], selectedModel);
                              setPredictResult(res);
                            } catch (err: any) {
                              setPredictError(categorizeApiError(err).message || "Prediction failed.");
                            } finally {
                              setPredictLoading(false);
                            }
                          }}
                          className="px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold disabled:opacity-50"
                        >
                          {predictLoading ? "Scoring..." : "Run Inference"}
                        </button>
                      </div>
                      <div className="grid grid-cols-2 gap-2 max-h-40 overflow-y-auto pr-1">
                        {Object.entries(predictInputs).slice(0, 8).map(([col, val]) => (
                          <div key={col} className="space-y-0.5">
                            <label className="text-[10px] font-mono text-muted-foreground truncate block">{col}</label>
                            <input
                              type="text"
                              value={val}
                              onChange={(e) => setPredictInputs((prev) => ({ ...prev, [col]: e.target.value }))}
                              className="w-full bg-card border border-border rounded px-2 py-1 text-xs font-mono text-foreground"
                            />
                          </div>
                        ))}
                      </div>
                      {predictError && (
                        <div role="alert" className="text-[11px] text-rose-500 font-mono">{predictError}</div>
                      )}
                      {predictResult?.predictions?.[0] && (
                        <div className="p-2.5 rounded-lg bg-emerald-500/10 border border-emerald-500/30 text-xs space-y-1">
                          <div className="flex items-center justify-between">
                            <span className="font-semibold text-foreground">Live Prediction:</span>
                            <span className="font-mono font-bold text-emerald-700 dark:text-emerald-300">
                              {predictResult.predictions[0].prediction}
                            </span>
                          </div>
                          {predictResult.predictions[0].probabilities && (
                            <div className="text-[10px] font-mono text-muted-foreground">
                              Probabilities: {Object.entries(predictResult.predictions[0].probabilities).map(([k, v]) => `${k}: ${(v * 100).toFixed(1)}%`).join(" · ")}
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              ) : (
                <div className="text-center py-12 text-muted-foreground text-xs font-mono">
                  No explainability data available for this model.
                </div>
              )}
            </div>
          </div>
        )}

        {/* TAB 3: EXPERIMENT HISTORY */}
        {activeTab === "experiments" && (
          <div className="space-y-6">
            <div className="p-5 rounded-2xl border border-border bg-card space-y-5 shadow-sm">
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-border pb-4">
                <div>
                  <h3 className="font-bold text-base text-foreground flex items-center space-x-2">
                    <History className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                    <span>Reproducible Experiment Tracking</span>
                  </h3>
                  <p className="text-xs text-muted-foreground mt-0.5">
                    Audit trail of all model training runs, hyperparameters, CV folds, and scoreboard outputs in this workspace session.
                  </p>
                </div>

                <button
                  type="button"
                  onClick={async () => {
                    try {
                      setDownloadError(null);
                      await api.downloadFileWithAuth(api.exportExperimentsUrl(), "experiments.json");
                    } catch (err: any) {
                      setDownloadError(categorizeApiError(err).message || "Failed to export experiment history.");
                    }
                  }}
                  className="inline-flex items-center space-x-1.5 px-3 py-1.5 rounded-lg border border-border bg-muted hover:bg-muted/80 text-foreground text-xs font-semibold transition-colors"
                >
                  <Download className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                  <span>Export History (JSON)</span>
                </button>
              </div>

              {expLoading ? (
                <div className="h-64 flex items-center justify-center text-xs font-mono text-muted-foreground space-x-2">
                  <Ring className="size-5 text-emerald-500" />
                  <span>Loading experiment records...</span>
                </div>
              ) : experiments.length > 0 ? (
                <div className="overflow-x-auto rounded-xl border border-border">
                  <table className="w-full text-left text-xs font-mono">
                    <thead className="bg-muted text-muted-foreground border-b border-border uppercase text-[11px]">
                      <tr>
                        <th className="p-3">Run ID</th>
                        <th className="p-3">Timestamp</th>
                        <th className="p-3">Dataset</th>
                        <th className="p-3">Target</th>
                        <th className="p-3">Features</th>
                        <th className="p-3">CV Folds</th>
                        <th className="p-3">Champion Model</th>
                        <th className="p-3 text-right">Duration</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-border">
                      {experiments.map((run) => (
                        <tr key={run.run_id} className="hover:bg-muted/40">
                          <td className="p-3 font-bold text-emerald-600 dark:text-emerald-400">{run.run_id}</td>
                          <td className="p-3 text-muted-foreground">
                            {new Date(run.timestamp * 1000).toLocaleTimeString()}
                          </td>
                          <td className="p-3 text-foreground">{run.dataset_name}</td>
                          <td className="p-3 font-bold text-emerald-600 dark:text-emerald-400">`{run.target_col}`</td>
                          <td className="p-3 text-muted-foreground">{run.feature_count} cols</td>
                          <td className="p-3 text-foreground">{run.cv_folds}-Fold</td>
                          <td className="p-3 font-semibold text-foreground">{run.champion_model}</td>
                          <td className="p-3 text-right text-muted-foreground">{run.duration_seconds}s</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="text-center py-12 text-muted-foreground text-xs font-mono">
                  No previous experiment runs recorded in this session. Dispatch a training job in ML Studio to initialize experiment logs.
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
