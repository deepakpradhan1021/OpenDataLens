import axios from "axios";
import {
  CuratedDatasetItem,
  HFDatasetCard,
  DatasetPreviewResponse,
  QualityAnalysisResponse,
  TargetCandidatesResponse,
  TrainModelsRequest,
  TrainJobStartResponse,
  JobStatusResponse,
  ModelComparisonResponse,
  ModelDiagnosticsResponse,
  ExplainabilityResponse,
  DriftAnalysisResponse,
  ExperimentRun,
  CopilotResponse,
  CopilotStatusResponse,
  ExecuteActionResponse,
  ColumnDistributionResponse,
  ApiErrorType,
  CategorizedError,
  ColdStartStatus,
  CleanActionResponse,
  HistoryResponse,
  PreviewCleanResponse,
  NamedCheckpointItem,
  NamedCheckpointsResponse,
  ReportPreviewResponse,
  SavedProject,
  ShareInfo,
  SharedReportResponse,
  ChartDataRequest,
  ChartDataResponse,
} from "./types";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api";

export function getWorkspaceId(): string {
  if (typeof window === "undefined") {
    return "default";
  }
  let id = localStorage.getItem("opendatalens_workspace_id");
  if (!id || id === "default" || id.length < 8) {
    id = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `ws_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
    localStorage.setItem("opendatalens_workspace_id", id);
  }
  return id;
}

export function resetWorkspaceId(): string {
  if (typeof window !== "undefined") {
    const freshId = typeof crypto !== "undefined" && crypto.randomUUID ? crypto.randomUUID() : `ws_${Date.now()}_${Math.random().toString(36).substring(2, 9)}`;
    localStorage.setItem("opendatalens_workspace_id", freshId);
    return freshId;
  }
  return "default";
}

// --- Cold Start & Reliability State Management ---
let isBackendAwake = false;
let isWakingUp = false;
let activeRequestCount = 0;
let wakingTimer: ReturnType<typeof setTimeout> | null = null;
const coldStartListeners = new Set<(status: ColdStartStatus) => void>();

export function subscribeColdStart(listener: (status: ColdStartStatus) => void): () => void {
  coldStartListeners.add(listener);
  listener({
    isWaking: isWakingUp,
    message: isWakingUp ? "Waking up the backend. This may take up to 50 seconds." : "",
    isOnline: isBackendAwake,
  });
  return () => {
    coldStartListeners.delete(listener);
  };
}

export function getColdStartStatus(): ColdStartStatus {
  return {
    isWaking: isWakingUp,
    message: isWakingUp ? "Waking up the backend. This may take up to 50 seconds." : "",
    isOnline: isBackendAwake,
  };
}

export function setBackendAwake(awake: boolean) {
  isBackendAwake = awake;
  if (awake) {
    isWakingUp = false;
    if (wakingTimer) {
      clearTimeout(wakingTimer);
      wakingTimer = null;
    }
    broadcastColdStart(false, "", true);
  }
}

function broadcastColdStart(isWaking: boolean, message: string = "", isOnline: boolean = isBackendAwake) {
  isWakingUp = isWaking;
  coldStartListeners.forEach((fn) => {
    try {
      fn({ isWaking, message, isOnline });
    } catch (e) {
      console.error("Cold start listener error", e);
    }
  });
}

/**
 * Distinguishes between a Render free-tier cold start, a client network timeout,
 * an offline connection, and a genuine FastAPI application error.
 */
export function categorizeApiError(error: any): CategorizedError {
  // 1. Client offline
  if (typeof navigator !== "undefined" && !navigator.onLine) {
    return {
      type: "offline",
      message: "You appear to be offline. Please verify your internet connection.",
      canRetry: true,
    };
  }

  // 2. Client-side network timeout (exceeded 75s)
  if (error?.code === "ECONNABORTED" || error?.message?.toLowerCase().includes("timeout")) {
    return {
      type: "timeout",
      message: "The request timed out after 75s. The backend may still be starting up. Please retry in a few moments.",
      canRetry: true,
    };
  }

  const status = error?.response?.status;

  // 3. Render Edge Gateway cold start responses (502, 503, 504) or network reset while spinning up
  if (status === 502 || status === 503 || status === 504 || (!error?.response && error?.isAxiosError)) {
    return {
      type: "cold_start",
      message: "Waking up the backend. This may take up to 50 seconds on Render's free tier.",
      statusCode: status,
      canRetry: true,
    };
  }

  // 4. Genuine FastAPI response with structured error detail
  if (error?.response?.data) {
    const detail = error.response.data.detail || error.response.data.message;
    const msg = typeof detail === "string" ? detail : (detail ? JSON.stringify(detail) : "API request failed with error.");
    return {
      type: "api_error",
      message: msg,
      statusCode: status,
      canRetry: false,
    };
  }

  // 5. Fallback
  return {
    type: "unknown",
    message: error?.message || "An unexpected error occurred communicating with the server.",
    statusCode: status,
    canRetry: true,
  };
}

// 75-second timeout to allow Render free tier ample time to complete container cold-start spinup
const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 75000,
});

// Automatically inject unique workspace session ID header into every request
apiClient.interceptors.request.use((config) => {
  const currentWorkspaceId = getWorkspaceId();
  config.headers["X-Session-ID"] = currentWorkspaceId;

  activeRequestCount++;
  // If backend is not yet confirmed awake and timer is not yet set, start 3.5s waking detector
  if (!isBackendAwake && !wakingTimer) {
    wakingTimer = setTimeout(() => {
      if (!isBackendAwake && activeRequestCount > 0) {
        broadcastColdStart(true, "Waking up the backend. This may take up to 50 seconds.");
      }
    }, 3500);
  }

  return config;
});

// Response interceptor with safe idempotent GET retry logic
apiClient.interceptors.response.use(
  (response) => {
    activeRequestCount = Math.max(0, activeRequestCount - 1);

    // Synchronize server-issued guest session token if present in headers
    const serverSession = response.headers?.["x-session-id"] || response.headers?.["X-Session-ID"];
    if (serverSession && typeof window !== "undefined" && typeof serverSession === "string" && serverSession.length >= 8) {
      const current = localStorage.getItem("opendatalens_workspace_id");
      if (current !== serverSession) {
        localStorage.setItem("opendatalens_workspace_id", serverSession);
      }
    }

    if (!isBackendAwake) {
      isBackendAwake = true;
      if (wakingTimer) {
        clearTimeout(wakingTimer);
        wakingTimer = null;
      }
      broadcastColdStart(false, "", true);
    } else if (activeRequestCount === 0 && isWakingUp) {
      broadcastColdStart(false, "", true);
    }
    return response;
  },
  async (error) => {
    activeRequestCount = Math.max(0, activeRequestCount - 1);
    const config = error.config as (typeof error.config & { _retryCount?: number }) | undefined;

    // Safe retry criteria:
    // 1. MUST be an idempotent GET request.
    //    NEVER automatically retry POST, PUT, or DELETE to prevent duplicate uploads, sessions, or training runs.
    // 2. Error indicates Render cold start (502, 503, 504, or network error before response).
    // 3. Max retry count is 2.
    const isGet = (config?.method || "").toLowerCase() === "get";
    const status = error?.response?.status;
    const isColdStart = status === 502 || status === 503 || status === 504 || (!error?.response && error?.isAxiosError);

    if (isGet && isColdStart && config && (config._retryCount || 0) < 2) {
      config._retryCount = (config._retryCount || 0) + 1;
      broadcastColdStart(true, "Waking up the backend. This may take up to 50 seconds.");

      const delayMs = config._retryCount === 1 ? 3000 : 5000;
      await new Promise((resolve) => setTimeout(resolve, delayMs));
      return apiClient(config);
    }

    if (activeRequestCount === 0) {
      if (wakingTimer) {
        clearTimeout(wakingTimer);
        wakingTimer = null;
      }
      if (isWakingUp && !isBackendAwake) {
        broadcastColdStart(false, "", false);
      }
    }

    return Promise.reject(error);
  }
);

export const api = {
  // Health & Cold-Start Wakeup Verification
  getHealth: async () => {
    const { data } = await apiClient.get("/health");
    return data;
  },

  verifyHealthWithWakeup: async (
    maxWaitMs: number = 75000,
    pollIntervalMs: number = 3000,
    onProgress?: (elapsedSec: number, statusText: string) => void
  ): Promise<boolean> => {
    const startTime = Date.now();
    broadcastColdStart(true, "Waking up the backend. This may take up to 50 seconds.");

    while (Date.now() - startTime < maxWaitMs) {
      const elapsedSec = Math.round((Date.now() - startTime) / 1000);
      if (onProgress) {
        onProgress(elapsedSec, "Waking up the backend. This may take up to 50 seconds.");
      }

      try {
        const res = await axios.get(`${API_BASE_URL}/health`, {
          timeout: 8000,
          headers: { "Cache-Control": "no-cache" },
        });
        if (res.data && (res.data.status === "ok" || res.data.status === "operational")) {
          isBackendAwake = true;
          broadcastColdStart(false, "", true);
          return true;
        }
      } catch {
        // Backend is still spinning up on Render
      }

      await new Promise((resolve) => setTimeout(resolve, pollIntervalMs));
    }

    broadcastColdStart(false, "", false);
    return false;
  },

  categorizeError: categorizeApiError,

  // Datasets
  getCuratedDatasets: async (): Promise<CuratedDatasetItem[]> => {
    const { data } = await apiClient.get("/datasets/curated");
    return data;
  },

  loadCuratedDataset: async (datasetId: string, sessionId?: string): Promise<DatasetPreviewResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/datasets/load-curated", {
      dataset_id: datasetId,
      session_id: sid,
    });
    return data;
  },

  searchHFDatasets: async (query: string = "tabular", limit: number = 9): Promise<HFDatasetCard[]> => {
    const { data } = await apiClient.get("/datasets/search-hf", {
      params: { query, limit },
    });
    return data;
  },

  loadHFDataset: async (
    datasetName: string,
    split: string = "train",
    maxRows: number = 2000,
    sessionId?: string
  ): Promise<DatasetPreviewResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/datasets/load-hf", {
      dataset_name: datasetName,
      split,
      max_rows: maxRows,
      session_id: sid,
    });
    return data;
  },

  uploadCSV: async (
    file: File,
    sessionId?: string,
    onProgress?: (percent: number) => void,
    signal?: AbortSignal
  ): Promise<DatasetPreviewResponse> => {
    return api.uploadFile(file, sessionId, onProgress, signal);
  },

  uploadFile: async (
    file: File,
    sessionId?: string,
    onProgress?: (percent: number) => void,
    signal?: AbortSignal
  ): Promise<DatasetPreviewResponse> => {
    const sid = sessionId || getWorkspaceId();
    const formData = new FormData();
    formData.append("file", file);
    formData.append("session_id", sid);
    const { data } = await apiClient.post("/datasets/upload-file", formData, {
      headers: { "Content-Type": "multipart/form-data" },
      signal,
      onUploadProgress: (progressEvent) => {
        if (onProgress && progressEvent.total) {
          const percent = Math.round((progressEvent.loaded * 100) / progressEvent.total);
          onProgress(percent);
        }
      },
    });
    return data;
  },

  getActiveDataset: async (sessionId?: string): Promise<DatasetPreviewResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/datasets/active", {
      params: { session_id: sid, allow_empty: true },
    });
    if ((data as any)?.active === false || !data?.columns) {
      const emptyErr: any = new Error("No active dataset in session.");
      emptyErr.isEmptyWorkspace = true;
      emptyErr.response = { status: 404, data: { detail: "No active dataset in session." } };
      throw emptyErr;
    }
    return data;
  },

  getChartData: async (params: ChartDataRequest): Promise<ChartDataResponse> => {
    const sid = params.session_id || getWorkspaceId();
    const { data } = await apiClient.post("/datasets/chart-data", {
      ...params,
      session_id: sid,
    });
    return data;
  },

  clearWorkspace: async (): Promise<{ status: string; message: string }> => {
    const sid = getWorkspaceId();
    const { data } = await apiClient.post("/datasets/clear-workspace", null, {
      params: { session_id: sid },
    });
    resetWorkspaceId();
    return data;
  },

  // Quality & Data Cleaning
  getQualityAnalysis: async (sessionId?: string): Promise<QualityAnalysisResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/quality/analysis", {
      params: { session_id: sid },
    });
    return data;
  },

  cleanDataset: async (
    actionType: string,
    params: Record<string, any>,
    sessionId?: string
  ): Promise<CleanActionResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/quality/clean", {
      session_id: sid,
      action_type: actionType,
      params,
    });
    return data;
  },

  previewClean: async (
    actionType: string,
    params: Record<string, any>,
    sessionId?: string
  ): Promise<PreviewCleanResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/quality/preview-clean", {
      session_id: sid,
      action_type: actionType,
      params,
    });
    return data;
  },

  createNamedCheckpoint: async (
    name: string,
    sessionId?: string
  ): Promise<{ status: string; message: string; checkpoint: NamedCheckpointItem }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/quality/named-checkpoint", {
      session_id: sid,
      name,
    });
    return data;
  },

  getNamedCheckpoints: async (sessionId?: string): Promise<NamedCheckpointsResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/quality/checkpoints", {
      params: { session_id: sid },
    });
    return data;
  },

  restoreNamedCheckpoint: async (
    name: string,
    sessionId?: string
  ): Promise<CleanActionResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/quality/restore-checkpoint", {
      session_id: sid,
      name,
    });
    return data;
  },

  deleteNamedCheckpoint: async (
    name: string,
    sessionId?: string
  ): Promise<{ status: string; message: string }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.delete(`/quality/checkpoints/${encodeURIComponent(name)}`, {
      params: { session_id: sid },
    });
    return data;
  },

  undoClean: async (sessionId?: string): Promise<CleanActionResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/quality/undo", {
      session_id: sid,
    });
    return data;
  },

  redoClean: async (sessionId?: string): Promise<CleanActionResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/quality/redo", {
      session_id: sid,
    });
    return data;
  },

  getCleanHistory: async (sessionId?: string): Promise<HistoryResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/quality/history", {
      params: { session_id: sid },
    });
    return data;
  },

  getColumnDistribution: async (column: string, sessionId?: string): Promise<ColumnDistributionResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/quality/distribution", {
      params: { column, session_id: sid },
    });
    return data;
  },

  exportCleaningPipeline: async (
    sessionId?: string
  ): Promise<{ session_id: string; step_count: number; dataset_name: string; script: string }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/quality/export-pipeline", {
      params: { session_id: sid },
    });
    return data;
  },

  // ML Studio
  getTargetCandidates: async (sessionId?: string): Promise<TargetCandidatesResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/ml/target-candidates", {
      params: { session_id: sid },
    });
    return data;
  },

  startTrainingJob: async (req: TrainModelsRequest): Promise<TrainJobStartResponse> => {
    const sid = req.session_id || getWorkspaceId();
    const { data } = await apiClient.post("/ml/train", {
      ...req,
      session_id: sid,
    });
    return data;
  },

  trainModels: async (req: TrainModelsRequest): Promise<TrainJobStartResponse> => {
    const sid = req.session_id || getWorkspaceId();
    const { data } = await apiClient.post("/ml/train", {
      ...req,
      session_id: sid,
    });
    return data;
  },

  getJobStatus: async (jobId: string): Promise<JobStatusResponse> => {
    const { data } = await apiClient.get(`/ml/train/status/${jobId}`);
    return data;
  },

  getExperiments: async (sessionId?: string): Promise<{ total_runs: number; experiments: ExperimentRun[] }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/ml/experiments", {
      params: { session_id: sid },
    });
    return data;
  },

  exportExperimentsUrl: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/ml/experiments/export?session_id=${sid}`;
  },

  runClustering: async (
    featureCols: string[],
    nClusters: number = 3,
    scalerType: string = "standard",
    sessionId?: string
  ) => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/ml/cluster", {
      session_id: sid,
      feature_cols: featureCols,
      n_clusters: nClusters,
      scaler_type: scalerType,
    });
    return data;
  },

  predictWithModel: async (
    records: Record<string, any>[],
    modelKey?: string,
    sessionId?: string
  ) => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/ml/predict", {
      session_id: sid,
      model_key: modelKey,
      records,
    });
    return data;
  },

  // Evaluation & Explainability
  getModelComparison: async (sessionId?: string): Promise<ModelComparisonResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/evaluation/comparison", {
      params: { session_id: sid, allow_empty: true },
    });
    if ((data as any)?.has_models === false || !data?.champion) {
      const emptyErr: any = new Error("No evaluation results found for this session.");
      emptyErr.isEmptyModels = true;
      emptyErr.response = { status: 404, data: { detail: "No evaluation results found for this session." } };
      throw emptyErr;
    }
    return data;
  },

  getModelDiagnostics: async (modelKey: string, sessionId?: string): Promise<ModelDiagnosticsResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get(`/evaluation/diagnostics/${modelKey}`, {
      params: { session_id: sid },
    });
    return data;
  },

  getExplainability: async (modelKey?: string, sessionId?: string): Promise<ExplainabilityResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/evaluation/explainability", {
      params: {
        session_id: sid,
        ...(modelKey ? { model_key: modelKey } : {})
      },
    });
    return data;
  },

  explainSample: async (sampleIndex: number = 0, modelKey?: string, sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/evaluation/explain-sample", {
      session_id: sid,
      model_key: modelKey,
      sample_index: sampleIndex,
    });
    return data;
  },

  // Data Drift
  getDriftAnalysis: async (splitRatio: number = 0.5, sessionId?: string): Promise<DriftAnalysisResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/drift/analyze", {
      params: { session_id: sid, split_ratio: splitRatio },
    });
    return data;
  },

  compareTargetCSVDrift: async (file: File, sessionId?: string): Promise<DriftAnalysisResponse> => {
    const sid = sessionId || getWorkspaceId();
    const formData = new FormData();
    formData.append("target_file", file);
    formData.append("session_id", sid);
    const { data } = await apiClient.post("/drift/compare-csv", formData, {
      headers: { "Content-Type": "multipart/form-data" },
    });
    return data;
  },

  // Copilot & AI Analyst
  queryCopilot: async (
    query: string,
    sessionId?: string,
    conversationHistory?: { role: string; content: string }[],
    shareSampleRows?: boolean,
    customApiKey?: string,
    customProvider?: string
  ): Promise<CopilotResponse> => {
    const sid = sessionId || getWorkspaceId();
    const headers: Record<string, string> = {};
    if (customApiKey) {
      headers["X-Custom-API-Key"] = customApiKey;
    }
    const { data } = await apiClient.post(
      "/copilot/query",
      {
        query,
        session_id: sid,
        conversation_history: conversationHistory,
        share_sample_rows: Boolean(shareSampleRows),
        custom_api_key: customApiKey,
        custom_provider: customProvider || "openai",
      },
      { headers }
    );
    return data;
  },

  getCopilotStatus: async (): Promise<CopilotStatusResponse> => {
    const { data } = await apiClient.get("/copilot/status");
    return data;
  },

  executeCopilotAction: async (
    actionType: string,
    params: Record<string, any>,
    sessionId?: string
  ): Promise<ExecuteActionResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/copilot/execute-action", {
      session_id: sid,
      action_type: actionType,
      params,
    });
    return data;
  },

  // Reports
  getPdfReportUrl: (sections?: string[], sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    const secParam = sections && sections.length > 0 ? `&sections=${sections.join(",")}` : "";
    return `${API_BASE_URL}/reports/pdf?session_id=${sid}${secParam}`;
  },

  getReportPreview: async (sessionId?: string): Promise<ReportPreviewResponse> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/reports/preview", {
      params: { session_id: sid },
    });
    return data;
  },

  downloadHtmlReport: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/html?session_id=${sid}`;
  },

  getHtmlReportUrl: (sections?: string[], sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    const secParam = sections && sections.length > 0 ? `&sections=${sections.join(",")}` : "";
    return `${API_BASE_URL}/reports/html?session_id=${sid}${secParam}`;
  },

  downloadJsonReport: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/json?session_id=${sid}`;
  },

  getJsonReportUrl: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/json?session_id=${sid}`;
  },

  downloadMarkdownReport: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/markdown?session_id=${sid}`;
  },

  getMarkdownReportUrl: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/markdown?session_id=${sid}`;
  },

  downloadModelPipeline: (modelKey: string, sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/model/${modelKey}?session_id=${sid}`;
  },

  getModelDownloadUrl: (modelKey: string, sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/model/${modelKey}?session_id=${sid}`;
  },

  getDatasetCsvUrl: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/csv?session_id=${sid}`;
  },

  downloadDatasetCsvText: async (sessionId?: string): Promise<string> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get<string>("/reports/dataset-csv", {
      params: { session_id: sid },
      responseType: "text",
    });
    return data;
  },

  getCsvReportUrl: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/csv?session_id=${sid}`;
  },

  getExcelReportUrl: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/excel?session_id=${sid}`;
  },

  getProjectStateUrl: (sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/reports/project-state?session_id=${sid}`;
  },

  downloadFileWithAuth: async (urlOrPath: string, fallbackFilename: string): Promise<void> => {
    const sid = getWorkspaceId();
    const res = await apiClient.get(urlOrPath, {
      responseType: "blob",
      headers: { "X-Session-ID": sid },
    });
    const cd = res.headers?.["content-disposition"] || "";
    const match = cd.match(/filename\*?=(?:UTF-8''|"?)([^";]+)/i);
    const filename = match && match[1] ? decodeURIComponent(match[1].replace(/"/g, "")) : fallbackFilename;
    const blob = res.data instanceof Blob ? res.data : new Blob([res.data]);
    const objUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    setTimeout(() => URL.revokeObjectURL(objUrl), 500);
  },

  // Saved Projects Engine
  listProjects: async (sessionId?: string, query?: string): Promise<{ projects: SavedProject[] }> => {
    const sid = sessionId || getWorkspaceId();
    const qParam = query && query.trim() ? `&q=${encodeURIComponent(query.trim())}` : "";
    const { data } = await apiClient.get(`/projects?session_id=${encodeURIComponent(sid)}${qParam}`, {
      headers: { "X-Session-ID": sid },
    });
    return data;
  },

  renameProject: async (
    projectId: string,
    name: string,
    description?: string,
    sessionId?: string
  ): Promise<{ status: string; project: SavedProject }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.patch(`/projects/${projectId}`, {
      name,
      description,
      session_id: sid,
    }, {
      headers: { "X-Session-ID": sid },
    });
    return data;
  },

  duplicateProject: async (
    projectId: string,
    name?: string,
    sessionId?: string
  ): Promise<{ status: string; project: SavedProject }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post(`/projects/${projectId}/duplicate`, {
      name,
      session_id: sid,
    }, {
      headers: { "X-Session-ID": sid },
    });
    return data;
  },

  saveProject: async (
    name: string,
    description: string = "",
    projectId?: string,
    sessionId?: string
  ): Promise<{ status: string; project: SavedProject }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/projects/save", {
      name,
      description,
      project_id: projectId,
      session_id: sid,
    });
    return data;
  },

  getProject: async (projectId: string, sessionId?: string): Promise<any> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get(`/projects/${projectId}?session_id=${encodeURIComponent(sid)}`, {
      headers: { "X-Session-ID": sid },
    });
    return data;
  },

  loadProject: async (projectId: string, sessionId?: string): Promise<{ status: string; result: any }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post(`/projects/${projectId}/load`, {
      session_id: sid,
    });
    return data;
  },

  deleteProject: async (projectId: string, sessionId?: string): Promise<{ status: string; message: string }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.delete(`/projects/${projectId}?session_id=${encodeURIComponent(sid)}`, {
      headers: { "X-Session-ID": sid },
    });
    return data;
  },

  getProjectBundleUrl: (projectId: string, sessionId?: string) => {
    const sid = sessionId || getWorkspaceId();
    return `${API_BASE_URL}/projects/${projectId}/bundle?session_id=${encodeURIComponent(sid)}`;
  },

  importProjectBundle: async (file: File, sessionId?: string): Promise<{ status: string; project: any }> => {
    const sid = sessionId || getWorkspaceId();
    const formData = new FormData();
    formData.append("file", file);
    const { data } = await apiClient.post(`/projects/import?session_id=${encodeURIComponent(sid)}`, formData, {
      headers: {
        "Content-Type": "multipart/form-data",
        "X-Session-ID": sid,
      },
    });
    return data;
  },

  // Secure Sharing Engine
  createShare: async (
    params: {
      title?: string;
      sections?: string[];
      password?: string;
      expires_in_hours?: number;
    },
    sessionId?: string
  ): Promise<{ status: string; share: ShareInfo }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.post("/share/create", {
      ...params,
      session_id: sid,
    });
    return data;
  },

  getSharedReport: async (token: string, password?: string): Promise<SharedReportResponse> => {
    if (password) {
      const { data } = await apiClient.post(`/share/${token}/unlock`, { password });
      return data;
    }
    const { data } = await apiClient.get(`/share/${token}`);
    return data;
  },

  revokeShare: async (token: string, sessionId?: string): Promise<{ status: string; message: string }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.delete(`/share/${token}`, {
      headers: { "X-Session-ID": sid }
    });
    return data;
  },

  // Guest Session Identity Management
  initializeSession: async (): Promise<string> => {
    try {
      const current = getWorkspaceId();
      const { data } = await apiClient.post("/sessions/init", {}, {
        headers: current ? { "X-Session-ID": current } : {}
      });
      if (data?.session_token && typeof window !== "undefined") {
        localStorage.setItem("opendatalens_workspace_id", data.session_token);
        return data.session_token;
      }
    } catch (err) {
      console.warn("Guest session initialization notice:", err);
    }
    return getWorkspaceId();
  },

  validateSession: async (sessionId?: string): Promise<{ valid: boolean; session_id?: string; message: string }> => {
    const sid = sessionId || getWorkspaceId();
    const { data } = await apiClient.get("/sessions/validate", {
      headers: { "X-Session-ID": sid }
    });
    return data;
  },

  // Production Telemetry & Admin (Phase 7.2)
  verifyAdminKey: async (adminKey: string): Promise<{ status: string; message: string }> => {
    const { data } = await apiClient.get("/admin/verify", {
      headers: { "X-Admin-Key": adminKey },
    });
    return data;
  },

  getAdminTelemetry: async (adminKey: string): Promise<any> => {
    const { data } = await apiClient.get("/admin/telemetry", {
      headers: { "X-Admin-Key": adminKey },
    });
    return data;
  },

  resetAdminMetrics: async (adminKey: string): Promise<{ status: string; message: string }> => {
    const { data } = await apiClient.post(
      "/admin/metrics/reset",
      {},
      {
        headers: { "X-Admin-Key": adminKey },
      }
    );
    return data;
  },

  // Structured Audit Logging (Phase 7.4)
  getAdminAuditLogs: async (
    adminKey: string,
    params?: {
      event_type?: string;
      outcome?: string;
      actor_category?: string;
      limit?: number;
      offset?: number;
    }
  ): Promise<any> => {
    const { data } = await apiClient.get("/admin/audit-logs", {
      headers: { "X-Admin-Key": adminKey },
      params,
    });
    return data;
  },

  clearAdminAuditLogs: async (adminKey: string): Promise<{ status: string; message: string }> => {
    const { data } = await apiClient.post(
      "/admin/audit-logs/clear",
      {},
      {
        headers: { "X-Admin-Key": adminKey },
      }
    );
    return data;
  },

  // Disaster Recovery & Storage Resilience (Phase 7.5)
  getAdminStorageHealth: async (adminKey: string): Promise<any> => {
    const { data } = await apiClient.get("/admin/storage/health", {
      headers: { "X-Admin-Key": adminKey },
    });
    return data;
  },

  getAdminBackupStatus: async (adminKey: string): Promise<any> => {
    const { data } = await apiClient.get("/admin/backup/status", {
      headers: { "X-Admin-Key": adminKey },
    });
    return data;
  },

  createAdminBackup: async (adminKey: string, note: string = ""): Promise<any> => {
    const { data } = await apiClient.post(
      "/admin/backup/create",
      {},
      {
        headers: { "X-Admin-Key": adminKey },
        params: { note },
      }
    );
    return data;
  },

  downloadAdminBackup: async (adminKey: string, filename?: string): Promise<Blob> => {
    const response = await apiClient.get("/admin/backup/download", {
      headers: { "X-Admin-Key": adminKey },
      params: filename ? { filename } : {},
      responseType: "blob",
    });
    return response.data;
  },

  restoreAdminBackup: async (
    adminKey: string,
    file: File | Blob,
    preserveExisting: boolean = true
  ): Promise<any> => {
    const formData = new FormData();
    formData.append("file", file, "backup.zip");

    const { data } = await apiClient.post("/admin/backup/restore", formData, {
      headers: {
        "X-Admin-Key": adminKey,
        "Content-Type": "multipart/form-data",
      },
      params: { preserve_existing: preserveExisting },
    });
    return data;
  },

  resolveRecoveryIncident: async (
    adminKey: string,
    incidentId: string,
    cleanupSnapshot: boolean = true
  ): Promise<any> => {
    const { data } = await apiClient.post(
      `/admin/backup/recovery-incidents/${encodeURIComponent(incidentId)}/resolve`,
      {},
      {
        headers: { "X-Admin-Key": adminKey },
        params: { cleanup_snapshot: cleanupSnapshot },
      }
    );
    return data;
  },
};
