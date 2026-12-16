"use client";

import { useEffect, useState, useCallback, useRef } from "react";
import Link from "next/link";
import {
  Activity,
  Shield,
  ShieldCheck,
  Server,
  Cpu,
  RefreshCw,
  Clock,
  Layers,
  AlertTriangle,
  CheckCircle2,
  Lock,
  Trash2,
  TrendingUp,
  KeyRound,
  Eye,
  EyeOff,
  Filter,
  CheckCircle,
  XCircle,
  Users,
  Database,
  FileSpreadsheet,
  Share2,
  HardDrive,
  Download,
  Upload,
  Archive,
  FolderDown,
} from "lucide-react";
import { api } from "@/lib/api";
import { exportAllWorkspacesBackup, restoreAllWorkspacesBackup } from "@/lib/indexeddb";

interface TelemetrySnapshot {
  timestamp: string;
  uptime_seconds: number;
  system: {
    memory_rss_mb: number;
    memory_status: "healthy" | "warning" | "critical";
    memory_warning_threshold_mb: number;
    memory_critical_threshold_mb: number;
    cpu_percent: number;
    platform: string;
    active_jobs: number;
    active_sessions?: number;
    last_health_check?: string | null;
  };
  requests: {
    total: number;
    status_distribution: {
      "2xx": number;
      "3xx": number;
      "4xx": number;
      "5xx": number;
    };
    throughput_per_minute: number;
    rolling_requests_per_minute?: number;
    error_rates?: {
      "4xx_percent": number;
      "5xx_percent": number;
      "total_percent": number;
    };
  };
  latency: {
    count: number;
    min_ms: number;
    avg_ms: number;
    p50_ms: number;
    p95_ms: number;
    p99_ms: number;
    max_ms: number;
  };
  slow_endpoints: Array<{
    route: string;
    count: number;
    avg_latency_ms: number;
    max_latency_ms: number;
    errors: number;
  }>;
  events: Record<string, number>;
  limits: {
    max_upload_size_mb: number;
    session_ttl_hours: number;
    render_ram_limit_mb: number;
  };
  audit_summary?: {
    total_events: number;
    success_count: number;
    failure_count: number;
    by_type: Record<string, number>;
    buffer_max_size: number;
  };
}

interface AuditEventRecord {
  event_id: string;
  timestamp: string;
  event_type: string;
  actor_category: "guest_session" | "admin" | "system" | string;
  session_ref?: string | null;
  action: string;
  target_resource?: string | null;
  outcome: "success" | "failure";
  request_id?: string | null;
  metadata?: Record<string, any>;
}

export default function AdminTelemetryPage() {
  const [adminKey, setAdminKey] = useState<string>("");
  const [keyInput, setKeyInput] = useState<string>("");
  const [showKeyText, setShowKeyText] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [authLoading, setAuthLoading] = useState(false);
  const [authError, setAuthError] = useState<string | null>(null);

  // Tab State
  const [activeTab, setActiveTab] = useState<"telemetry" | "audit" | "recovery">("telemetry");

  // Telemetry Data
  const [telemetry, setTelemetry] = useState<TelemetrySnapshot | null>(null);
  const [refreshLoading, setRefreshLoading] = useState(false);
  const [autoRefreshInterval, setAutoRefreshInterval] = useState<number>(5000); // 5s default
  const [lastRefreshedAt, setLastRefreshedAt] = useState<Date | null>(null);
  const [resetNotice, setResetNotice] = useState<string | null>(null);

  // Disaster Recovery & Storage State (Phase 7.5)
  const [backupStatus, setBackupStatus] = useState<any>(null);
  const [storageHealth, setStorageHealth] = useState<any>(null);
  const [backupLoading, setBackupLoading] = useState(false);
  const [backupActionNotice, setBackupActionNotice] = useState<string | null>(null);
  const [backupActionError, setBackupActionError] = useState<string | null>(null);
  const [creatingBackup, setCreatingBackup] = useState(false);
  const [restoringBackup, setRestoringBackup] = useState(false);
  const [resolvingIncidentId, setResolvingIncidentId] = useState<string | null>(null);
  const [preserveExistingOnRestore, setPreserveExistingOnRestore] = useState(true);
  const [backupNote, setBackupNote] = useState("");
  const [clientBackupLoading, setClientBackupLoading] = useState(false);

  // Audit Logs State
  const [auditEvents, setAuditEvents] = useState<AuditEventRecord[]>([]);
  const [auditTotal, setAuditTotal] = useState<number>(0);
  const [auditLoading, setAuditLoading] = useState<boolean>(false);
  const [auditFilterType, setAuditFilterType] = useState<string>("");
  const [auditFilterOutcome, setAuditFilterOutcome] = useState<string>("");
  const [auditFilterActor, setAuditFilterActor] = useState<string>("");
  const [auditLimit, setAuditLimit] = useState<number>(50);
  const [auditOffset, setAuditOffset] = useState<number>(0);

  const timerRef = useRef<any>(null);

  const fetchTelemetryData = useCallback(async (key?: string) => {
    const activeKey = key || adminKey;
    if (!activeKey) return;
    setRefreshLoading(true);
    try {
      const data = await api.getAdminTelemetry(activeKey);
      setTelemetry(data);
      setLastRefreshedAt(new Date());
      setAuthError(null);
    } catch (err: any) {
      if (err.response?.status === 401 || err.response?.status === 429) {
        setIsAuthenticated(false);
        setAuthError(err.response?.data?.detail || "Authentication expired.");
      }
    } finally {
      setRefreshLoading(false);
    }
  }, [adminKey]);

  const fetchAuditLogs = useCallback(
    async (key?: string, offset: number = 0) => {
      const activeKey = key || adminKey;
      if (!activeKey) return;
      setAuditLoading(true);
      try {
        const res = await api.getAdminAuditLogs(activeKey, {
          event_type: auditFilterType || undefined,
          outcome: auditFilterOutcome || undefined,
          actor_category: auditFilterActor || undefined,
          limit: auditLimit,
          offset: offset,
        });
        setAuditEvents(res.events || []);
        setAuditTotal(res.total || 0);
        setAuditOffset(offset);
      } catch (err: any) {
        if (err.response?.status === 401 || err.response?.status === 429) {
          setIsAuthenticated(false);
          setAuthError(err.response?.data?.detail || "Authentication expired.");
        }
      } finally {
        setAuditLoading(false);
      }
    },
    [adminKey, auditFilterType, auditFilterOutcome, auditFilterActor, auditLimit]
  );

  const fetchBackupData = useCallback(async (key?: string, clearError: boolean = true) => {
    const activeKey = key || adminKey;
    if (!activeKey) return;
    setBackupLoading(true);
    if (clearError) {
      setBackupActionError(null);
    }
    try {
      const res = await api.getAdminBackupStatus(activeKey);
      setBackupStatus(res);
      setStorageHealth(res.storage_health || null);
    } catch (err: any) {
      if (err.response?.status === 401 || err.response?.status === 429) {
        setIsAuthenticated(false);
        setAuthError(err.response?.data?.detail || "Authentication expired.");
      } else {
        setBackupActionError(err.response?.data?.detail || "Failed to load backup status.");
      }
    } finally {
      setBackupLoading(false);
    }
  }, [adminKey]);

  const handleCreateBackup = async () => {
    if (!adminKey) return;
    setCreatingBackup(true);
    setBackupActionNotice(null);
    setBackupActionError(null);
    try {
      const res = await api.createAdminBackup(adminKey, backupNote);
      setBackupActionNotice(`Backup '${res.filename}' created successfully (${res.size_mb} MB).`);
      setBackupNote("");
      await fetchBackupData();
      await fetchAuditLogs(adminKey, 0);
    } catch (err: any) {
      setBackupActionError(err.response?.data?.detail || "Failed to create system backup.");
    } finally {
      setCreatingBackup(false);
    }
  };

  const handleDownloadBackup = async (filename?: string) => {
    if (!adminKey) return;
    try {
      const blob = await api.downloadAdminBackup(adminKey, filename);
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename || "opendatalens_disaster_recovery_backup.zip";
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
    } catch (err: any) {
      setBackupActionError(err.response?.data?.detail || "Failed to download backup archive.");
    }
  };

  const handleRestoreBackup = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !adminKey) return;

    const modeDesc = preserveExistingOnRestore
      ? "merge with existing projects and shares (preserve existing items)"
      : "REPLACE all existing server projects, shares, audit logs, and telemetry with the archive contents";

    const confirmed = window.confirm(
      `WARNING: Restoring system state will ${modeDesc}. Transactional rollback protects against partial writes. Continue?`
    );
    if (!confirmed) {
      e.target.value = "";
      return;
    }

    setRestoringBackup(true);
    setBackupActionNotice(null);
    setBackupActionError(null);
    try {
      const res = await api.restoreAdminBackup(adminKey, file, preserveExistingOnRestore);
      const auditCount = res.audit_events_restored ?? 0;
      const telemetryLabel = res.telemetry_restored ? "and telemetry restored" : "(telemetry skipped)";
      setBackupActionNotice(
        `Restoration successful: ${res.projects_restored} projects, ${res.shares_restored} shares, ${auditCount} audit events ${telemetryLabel}.`
      );
      await fetchBackupData();
      await fetchTelemetryData();
      await fetchAuditLogs(adminKey, 0);
    } catch (err: any) {
      const data = err.response?.data;
      if (data?.recovery_required && data?.next_action) {
        setBackupActionError(`${data.detail} ${data.next_action}`);
      } else {
        setBackupActionError(data?.detail || "Failed to restore system backup.");
      }
      await fetchBackupData(undefined, false);
      await fetchAuditLogs(adminKey, 0);
    } finally {
      setRestoringBackup(false);
      e.target.value = "";
    }
  };

  const handleResolveIncident = async (incidentId: string) => {
    if (!adminKey) return;
    const confirmed = window.confirm(
      `Confirm that recovery for incident '${incidentId}' is complete and permanently delete the preserved rollback snapshot?`
    );
    if (!confirmed) return;

    setResolvingIncidentId(incidentId);
    setBackupActionNotice(null);
    setBackupActionError(null);
    try {
      await api.resolveRecoveryIncident(adminKey, incidentId, true);
      setBackupActionNotice(`Recovery incident '${incidentId}' resolved and snapshot cleaned up.`);
      await fetchBackupData();
      await fetchAuditLogs(adminKey, 0);
    } catch (err: any) {
      setBackupActionError(err.response?.data?.detail || "Failed to resolve recovery incident.");
    } finally {
      setResolvingIncidentId(null);
    }
  };

  const handleExportClientWorkspaces = async () => {
    setClientBackupLoading(true);
    try {
      const jsonStr = await exportAllWorkspacesBackup();
      const blob = new Blob([jsonStr], { type: "application/json" });
      const url = window.URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `opendatalens_workspaces_backup_${new Date().toISOString().split("T")[0]}.json`;
      document.body.appendChild(a);
      a.click();
      window.URL.revokeObjectURL(url);
      document.body.removeChild(a);
      setBackupActionNotice("Client workspace backup exported successfully.");
    } catch (err: any) {
      setBackupActionError(`Failed to export client workspaces: ${err.message || String(err)}`);
    } finally {
      setClientBackupLoading(false);
    }
  };

  const handleRestoreClientWorkspaces = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setClientBackupLoading(true);
    setBackupActionNotice(null);
    setBackupActionError(null);
    try {
      const text = await file.text();
      const res = await restoreAllWorkspacesBackup(text);
      setBackupActionNotice(`Restored ${res.restored} client workspaces from JSON backup.`);
      if (res.errors.length > 0) {
        setBackupActionError(`Some records failed: ${res.errors.join("; ")}`);
      }
    } catch (err: any) {
      setBackupActionError(`Failed to restore client workspaces: ${err.message || String(err)}`);
    } finally {
      setClientBackupLoading(false);
      e.target.value = "";
    }
  };

  const verifyKey = useCallback(
    async (key: string) => {
      if (!key.trim()) return;
      setAuthLoading(true);
      setAuthError(null);
      try {
        await api.verifyAdminKey(key.trim());
        setIsAuthenticated(true);
        setAdminKey(key.trim());
        if (typeof window !== "undefined") {
          sessionStorage.setItem("odl_admin_key", key.trim());
        }
        await Promise.all([
          fetchTelemetryData(key.trim()),
          fetchAuditLogs(key.trim(), 0),
          fetchBackupData(key.trim()),
        ]);
      } catch (err: any) {
        setIsAuthenticated(false);
        const detail = err.response?.data?.detail;
        const status = err.response?.status;
        if (status === 503) {
          setAuthError(
            "Admin telemetry is disabled on this server. OPENDATALENS_ADMIN_KEY is not configured in backend environment."
          );
        } else if (status === 429) {
          setAuthError(
            detail || "Too many failed login attempts. IP temporarily locked out."
          );
        } else {
          setAuthError("Invalid admin authentication key. Access denied.");
        }
      } finally {
        setAuthLoading(false);
      }
    },
    [fetchTelemetryData, fetchAuditLogs, fetchBackupData]
  );

  // Check sessionStorage for cached admin key
  useEffect(() => {
    if (typeof window !== "undefined") {
      const stored = sessionStorage.getItem("odl_admin_key");
      if (stored) {
        setAdminKey(stored);
        setKeyInput(stored);
        verifyKey(stored);
      }
    }
  }, [verifyKey]);

  // When filters change, re-fetch audit logs if authenticated and on audit tab
  useEffect(() => {
    if (isAuthenticated && activeTab === "audit") {
      fetchAuditLogs(adminKey, 0);
    }
  }, [isAuthenticated, activeTab, auditFilterType, auditFilterOutcome, auditFilterActor, auditLimit, fetchAuditLogs, adminKey]);

  const handleLoginSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    verifyKey(keyInput);
  };

  const handleSignOut = () => {
    setIsAuthenticated(false);
    setAdminKey("");
    setKeyInput("");
    setTelemetry(null);
    setAuditEvents([]);
    if (typeof window !== "undefined") {
      sessionStorage.removeItem("odl_admin_key");
    }
  };

  // Auto-refresh polling for telemetry
  useEffect(() => {
    if (!isAuthenticated || autoRefreshInterval <= 0 || activeTab !== "telemetry") {
      if (timerRef.current) clearInterval(timerRef.current);
      return;
    }

    timerRef.current = setInterval(() => {
      fetchTelemetryData();
    }, autoRefreshInterval);

    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, [isAuthenticated, autoRefreshInterval, activeTab, fetchTelemetryData]);

  const handleResetMetrics = async () => {
    if (!adminKey) return;
    if (!confirm("Are you sure you want to reset all latency buffers and endpoint counters?")) {
      return;
    }
    try {
      await api.resetAdminMetrics(adminKey);
      setResetNotice("Telemetry ring buffer and counters successfully cleared.");
      await fetchTelemetryData();
      setTimeout(() => setResetNotice(null), 4000);
    } catch (e: any) {
      alert(`Reset failed: ${e.response?.data?.detail || e.message}`);
    }
  };

  const handleClearAudit = async () => {
    if (!adminKey) return;
    if (!confirm("Are you sure you want to clear the audit event log buffer?")) {
      return;
    }
    try {
      await api.clearAdminAuditLogs(adminKey);
      setResetNotice("Audit event log buffer successfully cleared.");
      await fetchAuditLogs(adminKey, 0);
      setTimeout(() => setResetNotice(null), 4000);
    } catch (e: any) {
      alert(`Clear failed: ${e.response?.data?.detail || e.message}`);
    }
  };

  const formatUptime = (seconds: number) => {
    const d = Math.floor(seconds / (3600 * 24));
    const h = Math.floor((seconds % (3600 * 24)) / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    if (d > 0) return `${d}d ${h}h ${m}m`;
    if (h > 0) return `${h}h ${m}m ${s}s`;
    return `${m}m ${s}s`;
  };

  const formatTimestamp = (isoStr: string) => {
    try {
      const dt = new Date(isoStr);
      return dt.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" }) + " (" + dt.toISOString().split("T")[0] + ")";
    } catch {
      return isoStr;
    }
  };

  // ---------------------------------------------------------------------------
  // Login / Gate Screen
  // ---------------------------------------------------------------------------
  if (!isAuthenticated) {
    return (
      <div className="min-h-screen bg-background text-foreground flex items-center justify-center p-4">
        <div className="w-full max-w-md p-8 bg-card border border-border rounded-2xl shadow-2xl space-y-6">
          <div className="text-center space-y-2">
            <div className="inline-flex p-3 rounded-2xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 mb-2">
              <Shield className="w-8 h-8" />
            </div>
            <h1 className="text-xl font-bold tracking-tight text-foreground">
              Admin Telemetry & Audit Portal
            </h1>
            <p className="text-xs text-muted-foreground leading-relaxed">
              Operational performance monitoring, structured audit trails, and Render 512 MB RAM metrics for OpenDataLens.
            </p>
          </div>

          <form onSubmit={handleLoginSubmit} className="space-y-4">
            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-foreground flex items-center justify-between">
                <span>Admin Secret Key</span>
                <span className="text-[10px] text-muted-foreground font-mono">OPENDATALENS_ADMIN_KEY</span>
              </label>
              <div className="relative">
                <input
                  type={showKeyText ? "text" : "password"}
                  value={keyInput}
                  onChange={(e) => setKeyInput(e.target.value)}
                  placeholder="Enter backend admin key..."
                  required
                  className="w-full px-3.5 py-2.5 rounded-xl border border-border bg-background text-sm font-mono focus:outline-none focus:ring-2 focus:ring-emerald-500/50 pr-10"
                />
                <button
                  type="button"
                  onClick={() => setShowKeyText(!showKeyText)}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
                >
                  {showKeyText ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            {authError && (
              <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-600 dark:text-rose-400 text-xs flex items-start gap-2.5">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                <span className="leading-snug">{authError}</span>
              </div>
            )}

            <button
              type="submit"
              disabled={authLoading || !keyInput.trim()}
              className="w-full py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold shadow-md transition-all flex items-center justify-center gap-2"
            >
              {authLoading ? (
                <>
                  <RefreshCw className="w-4 h-4 animate-spin" />
                  <span>Verifying Credentials...</span>
                </>
              ) : (
                <>
                  <KeyRound className="w-4 h-4" />
                  <span>Unlock Admin Portal</span>
                </>
              )}
            </button>
          </form>

          <div className="pt-4 border-t border-border flex items-center justify-between text-[11px] text-muted-foreground">
            <Link href="/" className="hover:text-foreground transition-colors flex items-center gap-1">
              <span>&larr; Return to Workspace</span>
            </Link>
            <span className="font-mono">Zero Cloud DB • In-Memory</span>
          </div>
        </div>
      </div>
    );
  }

  // ---------------------------------------------------------------------------
  // Authenticated Admin Dashboard
  // ---------------------------------------------------------------------------
  const mem = telemetry?.system;
  const reqs = telemetry?.requests;
  const lat = telemetry?.latency;
  const memPct = mem ? Math.min(100, Math.round((mem.memory_rss_mb / 512) * 100)) : 0;

  const isWarning = mem?.memory_status === "warning";
  const isCritical = mem?.memory_status === "critical";

  return (
    <div className="min-h-screen bg-background text-foreground pb-20">
      {/* Top Header */}
      <div className="border-b border-border bg-card/90 backdrop-blur-md">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-3.5 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="p-2 rounded-xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
              <Shield className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-bold text-foreground">Operational Admin Center</h1>
                <span className="px-2 py-0.5 rounded-full text-[10px] font-mono font-medium bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 flex items-center gap-1">
                  <span className="size-1.5 rounded-full bg-emerald-500 animate-pulse" />
                  LIVE
                </span>
              </div>
              <p className="text-[11px] text-muted-foreground">
                Phase 7.4 Production Telemetry & Structured Audit Logging
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {/* View Switcher Tabs */}
            <div className="flex items-center rounded-xl bg-muted/60 p-1 border border-border text-xs shrink-0">
              <button
                onClick={() => setActiveTab("telemetry")}
                className={`px-2.5 py-1 rounded-lg font-medium transition-all flex items-center gap-1.5 ${
                  activeTab === "telemetry"
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <Activity className="w-3.5 h-3.5 text-emerald-500" />
                <span>Telemetry</span>
              </button>
              <button
                onClick={() => setActiveTab("audit")}
                className={`px-2.5 py-1 rounded-lg font-medium transition-all flex items-center gap-1.5 ${
                  activeTab === "audit"
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-500" />
                <span>Audit Logs ({auditTotal})</span>
              </button>
              <button
                onClick={() => {
                  setActiveTab("recovery");
                  fetchBackupData();
                }}
                className={`px-2.5 py-1 rounded-lg font-medium transition-all flex items-center gap-1.5 ${
                  activeTab === "recovery"
                    ? "bg-card text-foreground shadow-sm"
                    : "text-muted-foreground hover:text-foreground"
                }`}
              >
                <HardDrive className="w-3.5 h-3.5 text-emerald-500" />
                <span className="hidden sm:inline">Disaster Recovery</span>
                <span className="sm:hidden">Recovery</span>
              </button>
            </div>

            {/* Action buttons group */}
            <div className="flex items-center gap-1.5 shrink-0">
              {/* Auto refresh dropdown (telemetry only) */}
              {activeTab === "telemetry" && (
                <div className="flex items-center gap-1.5 bg-muted/40 border border-border rounded-xl px-2.5 py-1 text-xs">
                  <Clock className="w-3.5 h-3.5 text-muted-foreground" />
                  <select
                    value={autoRefreshInterval}
                    onChange={(e) => setAutoRefreshInterval(Number(e.target.value))}
                    className="bg-transparent text-xs font-mono focus:outline-none cursor-pointer"
                  >
                    <option value={2000}>2s</option>
                    <option value={5000}>5s</option>
                    <option value={10000}>10s</option>
                    <option value={30000}>30s</option>
                    <option value={0}>Paused</option>
                  </select>
                </div>
              )}

              {/* Manual refresh button */}
              <button
                onClick={() => {
                  if (activeTab === "telemetry") fetchTelemetryData();
                  else if (activeTab === "audit") fetchAuditLogs(adminKey, auditOffset);
                  else fetchBackupData();
                }}
                disabled={refreshLoading || auditLoading || backupLoading}
                className="p-2 rounded-xl border border-border bg-card hover:bg-muted text-muted-foreground hover:text-foreground text-xs font-medium transition-all"
                title="Refresh current view"
              >
                <RefreshCw
                  className={`w-3.5 h-3.5 ${refreshLoading || auditLoading || backupLoading ? "animate-spin" : ""}`}
                />
              </button>

              {/* Clear / Reset button */}
              {activeTab === "telemetry" && (
                <button
                  onClick={handleResetMetrics}
                  className="scroll-mt-28 px-3 py-1.5 rounded-xl border border-border hover:bg-rose-500/10 hover:border-rose-500/30 hover:text-rose-600 dark:hover:text-rose-400 text-xs font-medium text-muted-foreground transition-all flex items-center gap-1.5 shrink-0"
                  title="Reset telemetry counters"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>Reset</span>
                </button>
              )}
              {activeTab === "audit" && (
                <button
                  onClick={handleClearAudit}
                  className="scroll-mt-28 px-3 py-1.5 rounded-xl border border-border hover:bg-rose-500/10 hover:border-rose-500/30 hover:text-rose-600 dark:hover:text-rose-400 text-xs font-medium text-muted-foreground transition-all flex items-center gap-1.5 shrink-0"
                  title="Prune audit log buffer"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  <span>Prune</span>
                </button>
              )}

              {/* Sign Out / Lock */}
              <button
                onClick={handleSignOut}
                className="scroll-mt-28 px-3 py-1.5 rounded-xl bg-muted/50 hover:bg-muted text-foreground text-xs font-medium transition-all flex items-center gap-1.5 shrink-0"
              >
                <Lock className="w-3.5 h-3.5 text-muted-foreground" />
                <span>Lock</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-6">
        {/* Reset / Notice Banner */}
        {resetNotice && (
          <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-700 dark:text-emerald-300 text-xs flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{resetNotice}</span>
          </div>
        )}

        {/* ================================================================= */}
        {/* TAB 1: SYSTEM & OPERATIONAL TELEMETRY                             */}
        {/* ================================================================= */}
        {activeTab === "telemetry" && (
          <div className="space-y-6">
            {/* 1. Core System Health Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              {/* Card A: Render 512 MB RSS Memory */}
              <div
                className={`p-5 rounded-2xl border bg-card space-y-3 shadow-sm ${
                  isCritical
                    ? "border-rose-500/40 bg-rose-500/5"
                    : isWarning
                    ? "border-amber-500/40 bg-amber-500/5"
                    : "border-border"
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-muted-foreground">Process RSS Memory</span>
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold uppercase ${
                      isCritical
                        ? "bg-rose-500/20 text-rose-600 dark:text-rose-400 border border-rose-500/30"
                        : isWarning
                        ? "bg-amber-500/20 text-amber-600 dark:text-amber-400 border border-amber-500/30"
                        : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20"
                    }`}
                  >
                    {mem?.memory_status || "healthy"}
                  </span>
                </div>
                <div className="flex items-baseline gap-2">
                  <span className="text-2xl font-bold font-mono tracking-tight text-foreground">
                    {mem?.memory_rss_mb ?? "--"}
                  </span>
                  <span className="text-xs text-muted-foreground font-mono">/ 512 MB</span>
                </div>
                {/* Memory Bar */}
                <div className="w-full bg-muted/60 rounded-full h-2 overflow-hidden">
                  <div
                    className={`h-full rounded-full transition-all duration-500 ${
                      isCritical ? "bg-rose-500" : isWarning ? "bg-amber-500" : "bg-emerald-500"
                    }`}
                    style={{ width: `${memPct}%` }}
                  />
                </div>
                <div className="flex items-center justify-between text-[10px] text-muted-foreground font-mono">
                  <span>Warn: 350 MB</span>
                  <span>Crit: 450 MB</span>
                </div>
              </div>

              {/* Card B: CPU, ML Jobs & Active Sessions */}
              <div className="p-5 rounded-2xl border border-border bg-card space-y-3 shadow-sm">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-muted-foreground">CPU & Workloads</span>
                  <Cpu className="w-4 h-4 text-emerald-500" />
                </div>
                <div className="flex items-baseline gap-3">
                  <span className="text-2xl font-bold font-mono tracking-tight text-foreground">
                    {mem?.cpu_percent ?? 0}%
                  </span>
                  <span className="text-xs text-muted-foreground">CPU Load</span>
                </div>
                <div className="pt-2 border-t border-border flex items-center justify-between text-xs font-mono">
                  <span className="text-muted-foreground">Active ML Jobs:</span>
                  <span className="font-semibold text-foreground">{mem?.active_jobs ?? 0}</span>
                </div>
                <div className="flex items-center justify-between text-xs font-mono">
                  <span className="text-muted-foreground">Guest Sessions:</span>
                  <span className="font-semibold text-emerald-600 dark:text-emerald-400">
                    {mem?.active_sessions ?? 0}
                  </span>
                </div>
              </div>

              {/* Card C: Total Throughput & Status Breakdown */}
              <div className="p-5 rounded-2xl border border-border bg-card space-y-3 shadow-sm">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-muted-foreground">Total API Requests</span>
                  <TrendingUp className="w-4 h-4 text-emerald-500" />
                </div>
                <div className="flex items-baseline gap-2">
                  <span className="text-2xl font-bold font-mono tracking-tight text-foreground">
                    {reqs?.total?.toLocaleString() ?? 0}
                  </span>
                  <span className="text-xs text-muted-foreground font-mono">
                    ({reqs?.rolling_requests_per_minute ?? reqs?.throughput_per_minute ?? 0}/min)
                  </span>
                </div>
                <div className="grid grid-cols-4 gap-1 text-center font-mono text-[10px]">
                  <div className="p-1 rounded bg-emerald-500/10 text-emerald-600 dark:text-emerald-400">
                    {reqs?.status_distribution["2xx"] ?? 0} 2xx
                  </div>
                  <div className="p-1 rounded bg-blue-500/10 text-blue-600 dark:text-blue-400">
                    {reqs?.status_distribution["3xx"] ?? 0} 3xx
                  </div>
                  <div className="p-1 rounded bg-amber-500/10 text-amber-600 dark:text-amber-400">
                    {reqs?.status_distribution["4xx"] ?? 0} 4xx
                  </div>
                  <div className="p-1 rounded bg-rose-500/10 text-rose-600 dark:text-rose-400">
                    {reqs?.status_distribution["5xx"] ?? 0} 5xx
                  </div>
                </div>
                <div className="flex items-center justify-between text-[10px] text-muted-foreground font-mono">
                  <span>4xx: {reqs?.error_rates?.["4xx_percent"] ?? 0}%</span>
                  <span>5xx: {reqs?.error_rates?.["5xx_percent"] ?? 0}%</span>
                  <span>Total Err: {reqs?.error_rates?.total_percent ?? 0}%</span>
                </div>
              </div>

              {/* Card D: System Uptime & Platform */}
              <div className="p-5 rounded-2xl border border-border bg-card space-y-3 shadow-sm">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-medium text-muted-foreground">Service Uptime</span>
                  <Server className="w-4 h-4 text-emerald-500" />
                </div>
                <div className="text-2xl font-bold font-mono tracking-tight text-foreground">
                  {telemetry ? formatUptime(telemetry.uptime_seconds) : "--"}
                </div>
                <div className="pt-2 border-t border-border flex items-center justify-between text-xs">
                  <span className="text-muted-foreground">Platform Engine:</span>
                  <span className="font-mono text-foreground">{mem?.platform || "Linux / Render"}</span>
                </div>
                <div className="flex items-center justify-between text-xs">
                  <span className="text-muted-foreground">Last Health Check:</span>
                  <span className="font-mono text-[11px] text-foreground">
                    {mem?.last_health_check ? formatTimestamp(mem.last_health_check) : "Ready"}
                  </span>
                </div>
              </div>
            </div>

            {/* 2. Latency Percentiles & Failure Events */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
              {/* Latency Percentiles (2 Cols) */}
              <div className="lg:col-span-2 p-6 rounded-2xl border border-border bg-card space-y-4 shadow-sm">
                <div className="flex items-center justify-between">
                  <div>
                    <h2 className="text-sm font-bold text-foreground">API Latency Percentiles</h2>
                    <p className="text-xs text-muted-foreground">
                      Computed from the last {lat?.count ?? 0} requests in circular ring buffer
                    </p>
                  </div>
                  <span className="px-2.5 py-1 rounded-xl bg-muted text-[11px] font-mono text-muted-foreground">
                    Buffer: {lat?.count ?? 0}/500
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-6 gap-3">
                  <div className="p-3.5 rounded-xl bg-muted/30 border border-border text-center space-y-1">
                    <div className="text-[10px] text-muted-foreground uppercase font-mono">Min</div>
                    <div className="text-lg font-bold font-mono text-foreground">{lat?.min_ms ?? 0} ms</div>
                  </div>
                  <div className="p-3.5 rounded-xl bg-muted/30 border border-border text-center space-y-1">
                    <div className="text-[10px] text-muted-foreground uppercase font-mono">Average</div>
                    <div className="text-lg font-bold font-mono text-foreground">{lat?.avg_ms ?? 0} ms</div>
                  </div>
                  <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-center space-y-1">
                    <div className="text-[10px] text-emerald-600 dark:text-emerald-400 uppercase font-mono font-bold">p50</div>
                    <div className="text-lg font-bold font-mono text-emerald-600 dark:text-emerald-400">{lat?.p50_ms ?? 0} ms</div>
                  </div>
                  <div className="p-3.5 rounded-xl bg-amber-500/10 border border-amber-500/20 text-center space-y-1">
                    <div className="text-[10px] text-amber-600 dark:text-amber-400 uppercase font-mono font-bold">p95</div>
                    <div className="text-lg font-bold font-mono text-amber-600 dark:text-amber-400">{lat?.p95_ms ?? 0} ms</div>
                  </div>
                  <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/20 text-center space-y-1">
                    <div className="text-[10px] text-rose-600 dark:text-rose-400 uppercase font-mono font-bold">p99</div>
                    <div className="text-lg font-bold font-mono text-rose-600 dark:text-rose-400">{lat?.p99_ms ?? 0} ms</div>
                  </div>
                  <div className="p-3.5 rounded-xl bg-muted/30 border border-border text-center space-y-1">
                    <div className="text-[10px] text-muted-foreground uppercase font-mono">Max</div>
                    <div className="text-lg font-bold font-mono text-foreground">{lat?.max_ms ?? 0} ms</div>
                  </div>
                </div>
              </div>

              {/* Operational Failure Counters (1 Col) */}
              <div className="p-6 rounded-2xl border border-border bg-card space-y-4 shadow-sm">
                <div>
                  <h2 className="text-sm font-bold text-foreground">Operational Failures</h2>
                  <p className="text-xs text-muted-foreground">Failure counts since server initialization</p>
                </div>

                <div className="space-y-2 text-xs">
                  {Object.entries(telemetry?.events || {}).map(([key, count]) => (
                    <div
                      key={key}
                      className="flex items-center justify-between p-2 rounded-xl bg-muted/20 border border-border"
                    >
                      <span className="font-mono text-muted-foreground capitalize">
                        {key.replace(/_/g, " ")}
                      </span>
                      <span
                        className={`font-mono font-bold px-2 py-0.5 rounded-full text-[10px] ${
                          count > 0
                            ? "bg-rose-500/10 text-rose-600 dark:text-rose-400 border border-rose-500/20"
                            : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                        }`}
                      >
                        {count}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            </div>

            {/* 3. Slow Endpoints Table */}
            <div className="p-6 rounded-2xl border border-border bg-card space-y-4 shadow-sm">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-bold text-foreground">Slow Endpoint Breakdown</h2>
                  <p className="text-xs text-muted-foreground">
                    Endpoints sorted by average latency (normalized route templates)
                  </p>
                </div>
                <span className="text-xs text-muted-foreground font-mono">
                  Last updated: {lastRefreshedAt ? lastRefreshedAt.toLocaleTimeString() : "--"}
                </span>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground font-mono">
                      <th className="py-2.5 px-3">Route Template</th>
                      <th className="py-2.5 px-3 text-right">Invocations</th>
                      <th className="py-2.5 px-3 text-right">Avg Latency</th>
                      <th className="py-2.5 px-3 text-right">Max Latency</th>
                      <th className="py-2.5 px-3 text-right">Errors (4xx/5xx)</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {!telemetry?.slow_endpoints || telemetry.slow_endpoints.length === 0 ? (
                      <tr>
                        <td colSpan={5} className="py-6 text-center text-muted-foreground">
                          No endpoint activity recorded yet in current cycle.
                        </td>
                      </tr>
                    ) : (
                      telemetry.slow_endpoints.map((ep, i) => (
                        <tr key={i} className="hover:bg-muted/30 font-mono transition-colors">
                          <td className="py-2.5 px-3 font-semibold text-foreground">{ep.route}</td>
                          <td className="py-2.5 px-3 text-right text-muted-foreground">{ep.count}</td>
                          <td className="py-2.5 px-3 text-right text-foreground font-semibold">
                            {ep.avg_latency_ms} ms
                          </td>
                          <td className="py-2.5 px-3 text-right text-muted-foreground">
                            {ep.max_latency_ms} ms
                          </td>
                          <td className="py-2.5 px-3 text-right">
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-bold ${
                                ep.errors > 0
                                  ? "bg-rose-500/10 text-rose-600 dark:text-rose-400"
                                  : "text-muted-foreground"
                              }`}
                            >
                              {ep.errors}
                            </span>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {/* ================================================================= */}
        {/* TAB 2: ADMINISTRATIVE AUDIT LOG VIEWER                            */}
        {/* ================================================================= */}
        {activeTab === "audit" && (
          <div className="space-y-6">
            {/* Audit Summary Cards */}
            {telemetry?.audit_summary && (
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                <div className="p-4 rounded-xl border border-border bg-card space-y-1">
                  <div className="text-xs text-muted-foreground">Total Audited Events</div>
                  <div className="text-xl font-bold font-mono text-foreground">
                    {telemetry.audit_summary.total_events} / {telemetry.audit_summary.buffer_max_size}
                  </div>
                </div>
                <div className="p-4 rounded-xl border border-border bg-card space-y-1">
                  <div className="text-xs text-emerald-600 dark:text-emerald-400">Successful Outcomes</div>
                  <div className="text-xl font-bold font-mono text-emerald-600 dark:text-emerald-400">
                    {telemetry.audit_summary.success_count}
                  </div>
                </div>
                <div className="p-4 rounded-xl border border-border bg-card space-y-1">
                  <div className="text-xs text-rose-600 dark:text-rose-400">Failed / Blocked Events</div>
                  <div className="text-xl font-bold font-mono text-rose-600 dark:text-rose-400">
                    {telemetry.audit_summary.failure_count}
                  </div>
                </div>
              </div>
            )}

            {/* Filter Bar */}
            <div className="p-4 rounded-2xl border border-border bg-card space-y-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-foreground">
                <Filter className="w-4 h-4 text-emerald-500" />
                <span>Filter Audit Records</span>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-3 text-xs">
                {/* Event Type Filter */}
                <div>
                  <label className="text-[11px] text-muted-foreground block mb-1">Event Type</label>
                  <select
                    value={auditFilterType}
                    onChange={(e) => setAuditFilterType(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-border bg-background text-xs focus:outline-none focus:ring-1 focus:ring-emerald-500 cursor-pointer"
                  >
                    <option value="">All Events</option>
                    <option value="dataset_upload">dataset_upload</option>
                    <option value="dataset_delete">dataset_delete</option>
                    <option value="project_create">project_create</option>
                    <option value="project_delete">project_delete</option>
                    <option value="report_generate">report_generate</option>
                    <option value="share_create">share_create</option>
                    <option value="share_access">share_access</option>
                    <option value="share_revoke">share_revoke</option>
                    <option value="session_start">session_start</option>
                    <option value="admin_auth_success">admin_auth_success</option>
                    <option value="admin_auth_failed">admin_auth_failed</option>
                    <option value="admin_metrics_reset">admin_metrics_reset</option>
                    <option value="admin_audit_clear">admin_audit_clear</option>
                    <option value="admin_backup_create">admin_backup_create</option>
                    <option value="admin_backup_restore">admin_backup_restore</option>
                  </select>
                </div>

                {/* Outcome Filter */}
                <div>
                  <label className="text-[11px] text-muted-foreground block mb-1">Outcome</label>
                  <select
                    value={auditFilterOutcome}
                    onChange={(e) => setAuditFilterOutcome(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-border bg-background text-xs focus:outline-none focus:ring-1 focus:ring-emerald-500 cursor-pointer"
                  >
                    <option value="">All Outcomes</option>
                    <option value="success">Success</option>
                    <option value="failure">Failure / Rejection</option>
                  </select>
                </div>

                {/* Actor Filter */}
                <div>
                  <label className="text-[11px] text-muted-foreground block mb-1">Actor Category</label>
                  <select
                    value={auditFilterActor}
                    onChange={(e) => setAuditFilterActor(e.target.value)}
                    className="w-full px-3 py-2 rounded-xl border border-border bg-background text-xs focus:outline-none focus:ring-1 focus:ring-emerald-500 cursor-pointer"
                  >
                    <option value="">All Actors</option>
                    <option value="guest_session">Guest Session</option>
                    <option value="admin">Administrator</option>
                    <option value="system">System</option>
                  </select>
                </div>

                {/* Page Limit */}
                <div>
                  <label className="text-[11px] text-muted-foreground block mb-1">Page Limit</label>
                  <select
                    value={auditLimit}
                    onChange={(e) => setAuditLimit(Number(e.target.value))}
                    className="w-full px-3 py-2 rounded-xl border border-border bg-background text-xs focus:outline-none focus:ring-1 focus:ring-emerald-500 cursor-pointer"
                  >
                    <option value={25}>25 per page</option>
                    <option value={50}>50 per page</option>
                    <option value={100}>100 per page</option>
                  </select>
                </div>
              </div>
            </div>

            {/* Audit Log Table */}
            <div className="p-6 rounded-2xl border border-border bg-card space-y-4 shadow-sm">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-bold text-foreground">Structured Audit Event Log</h2>
                  <p className="text-xs text-muted-foreground">
                    Chronological audit trails of data mutations, sharing actions, and administrative security events
                  </p>
                </div>
                <div className="text-xs font-mono text-muted-foreground">
                  Showing {auditEvents.length} of {auditTotal} events
                </div>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground font-mono">
                      <th className="py-2.5 px-3">Time (UTC)</th>
                      <th className="py-2.5 px-3">Event Type</th>
                      <th className="py-2.5 px-3">Actor</th>
                      <th className="py-2.5 px-3">Action</th>
                      <th className="py-2.5 px-3">Target</th>
                      <th className="py-2.5 px-3">Outcome</th>
                      <th className="py-2.5 px-3">Session Ref</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border">
                    {auditEvents.length === 0 ? (
                      <tr>
                        <td colSpan={7} className="py-8 text-center text-muted-foreground">
                          {auditLoading ? "Loading audit events..." : "No audit events match the selected filters."}
                        </td>
                      </tr>
                    ) : (
                      auditEvents.map((evt) => (
                        <tr key={evt.event_id} className="hover:bg-muted/30 transition-colors">
                          <td className="py-2.5 px-3 font-mono text-[11px] text-muted-foreground whitespace-nowrap">
                            {formatTimestamp(evt.timestamp)}
                          </td>
                          <td className="py-2.5 px-3 font-mono">
                            <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-muted text-foreground border border-border">
                              {evt.event_type}
                            </span>
                          </td>
                          <td className="py-2.5 px-3 font-mono text-[11px]">
                            <span
                              className={`px-2 py-0.5 rounded-full text-[10px] ${
                                evt.actor_category === "admin"
                                  ? "bg-purple-500/10 text-purple-600 dark:text-purple-400 border border-purple-500/20"
                                  : "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                              }`}
                            >
                              {evt.actor_category}
                            </span>
                          </td>
                          <td className="py-2.5 px-3 font-medium text-foreground max-w-xs truncate" title={evt.action}>
                            {evt.action}
                          </td>
                          <td className="py-2.5 px-3 font-mono text-muted-foreground text-[11px] truncate max-w-[120px]">
                            {evt.target_resource || "--"}
                          </td>
                          <td className="py-2.5 px-3">
                            <span
                              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-mono font-semibold ${
                                evt.outcome === "success"
                                  ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400"
                                  : "bg-rose-500/10 text-rose-600 dark:text-rose-400"
                              }`}
                            >
                              {evt.outcome === "success" ? (
                                <CheckCircle className="w-3 h-3" />
                              ) : (
                                <XCircle className="w-3 h-3" />
                              )}
                              <span>{evt.outcome}</span>
                            </span>
                          </td>
                          <td className="py-2.5 px-3 font-mono text-muted-foreground text-[11px]">
                            {evt.session_ref || "--"}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>

              {/* Pagination controls */}
              {auditTotal > auditLimit && (
                <div className="pt-3 border-t border-border flex items-center justify-between text-xs">
                  <button
                    onClick={() => fetchAuditLogs(adminKey, Math.max(0, auditOffset - auditLimit))}
                    disabled={auditOffset === 0 || auditLoading}
                    className="px-3 py-1.5 rounded-xl border border-border bg-card hover:bg-muted disabled:opacity-50 font-medium"
                  >
                    Previous Page
                  </button>
                  <span className="text-muted-foreground font-mono">
                    Page {Math.floor(auditOffset / auditLimit) + 1} of {Math.ceil(auditTotal / auditLimit)}
                  </span>
                  <button
                    onClick={() => fetchAuditLogs(adminKey, auditOffset + auditLimit)}
                    disabled={auditOffset + auditLimit >= auditTotal || auditLoading}
                    className="px-3 py-1.5 rounded-xl border border-border bg-card hover:bg-muted disabled:opacity-50 font-medium"
                  >
                    Next Page
                  </button>
                </div>
              )}
            </div>
          </div>
        )}

        {/* ================================================================= */}
        {/* TAB 3: DISASTER RECOVERY & BACKUPS (PHASE 7.5.2)                 */}
        {/* ================================================================= */}
        {activeTab === "recovery" && (
          <div className="space-y-6">
            {/* Critical Incomplete-Rollback Recovery Alert Banner */}
            {(backupStatus?.recovery_required || (backupStatus?.unresolved_recovery_incidents?.length || 0) > 0) && (
              <div
                role="alert"
                className="p-4 rounded-xl bg-rose-500/15 border border-rose-500/40 text-rose-800 dark:text-rose-200 text-xs space-y-3"
              >
                <div className="flex items-start gap-2.5">
                  <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5 text-rose-500" />
                  <div className="space-y-1">
                    <div className="font-bold text-sm">
                      Recovery Required — Incomplete Restoration Rollback Detected
                    </div>
                    <p className="text-[11px] leading-relaxed">
                      One or more restoration failures encountered secondary rollback errors. Pre-restoration recovery snapshots have been preserved safely on disk.
                    </p>
                  </div>
                </div>
                <div className="space-y-2">
                  {(backupStatus?.unresolved_recovery_incidents || []).map((inc: any) => (
                    <div
                      key={inc.incident_id}
                      className="p-3 rounded-lg bg-background/80 border border-rose-500/30 flex flex-wrap items-center justify-between gap-2"
                    >
                      <div className="space-y-0.5 text-[11px]">
                        <div className="font-mono font-bold text-foreground">
                          Incident: {inc.incident_id} ({inc.recovery_status})
                        </div>
                        <div className="text-muted-foreground">{inc.next_action}</div>
                      </div>
                      <button
                        onClick={() => handleResolveIncident(inc.incident_id)}
                        disabled={resolvingIncidentId === inc.incident_id}
                        className="px-3 py-1.5 rounded-lg bg-rose-600 hover:bg-rose-500 disabled:opacity-50 text-white text-[11px] font-semibold transition-all"
                      >
                        {resolvingIncidentId === inc.incident_id
                          ? "Resolving..."
                          : "Confirm Resolved & Cleanup Snapshot"}
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* Signing Configuration Warning (Fail-Closed Notice) */}
            {backupStatus?.signing_configured === false && (
              <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 text-xs flex items-start gap-2.5">
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-500" />
                <div className="space-y-1">
                  <div className="font-semibold">
                    Backup Signing Key Not Configured ({backupStatus.signing_status || "unconfigured"})
                  </div>
                  <p className="text-[11px] leading-relaxed">
                    Server backup creation and restoration are disabled for security. Configure{" "}
                    <code className="px-1 py-0.5 rounded bg-amber-500/20 font-mono">
                      {backupStatus.canonical_secret_env || "OPENDATALENS_SECRET_KEY"}
                    </code>{" "}
                    with at least 32 random bytes on the backend to enable HMAC-signed archives.
                  </p>
                </div>
              </div>
            )}

            {/* Session Signing Key Configuration / Separation Warning */}
            {backupStatus?.session_security &&
              (!backupStatus.session_security.session_secret_configured ||
                !backupStatus.session_security.key_separation_ok ||
                !backupStatus.session_security.session_secret_strong) && (
                <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-amber-800 dark:text-amber-200 text-xs flex items-start gap-2.5">
                  <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-500" />
                  <div className="space-y-1">
                    <div className="font-semibold">
                      Guest Session Secret Advisory ({backupStatus.session_security.status})
                    </div>
                    <p className="text-[11px] leading-relaxed">
                      {backupStatus.session_security.message} Configure an independent{" "}
                      <code className="px-1 py-0.5 rounded bg-amber-500/20 font-mono">SESSION_SECRET</code>{" "}
                      (32+ random bytes) in backend settings.
                    </p>
                  </div>
                </div>
              )}

            {/* Latest Backup Creation Failure Warning */}
            {backupStatus?.last_backup_failure && (
              <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-700 dark:text-rose-300 text-xs flex items-start gap-2.5">
                <XCircle className="w-4 h-4 shrink-0 mt-0.5 text-rose-500" />
                <div className="space-y-0.5">
                  <div className="font-semibold">
                    Latest Backup Failure ({backupStatus.last_backup_failure.stage})
                  </div>
                  <div className="text-[11px]">
                    {backupStatus.last_backup_failure.reason} • Existing valid backups remain preserved.
                  </div>
                </div>
              </div>
            )}

            {/* Status & Error Alerts */}
            {backupActionNotice && (
              <div className="p-3.5 rounded-xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-700 dark:text-emerald-300 text-xs flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 shrink-0" />
                <span>{backupActionNotice}</span>
              </div>
            )}
            {backupActionError && (
              <div className="p-3.5 rounded-xl bg-rose-500/10 border border-rose-500/20 text-rose-700 dark:text-rose-300 text-xs flex items-center gap-2">
                <AlertTriangle className="w-4 h-4 shrink-0" />
                <span>{backupActionError}</span>
              </div>
            )}

            {/* 1. Storage Health & Filesystem Resilience Overview */}
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              <div className="p-5 rounded-2xl border border-border bg-card space-y-2 shadow-sm">
                <div className="flex items-center justify-between text-muted-foreground text-xs">
                  <span>Storage Mount Status</span>
                  <HardDrive className="w-4 h-4 text-emerald-500" />
                </div>
                <div className="text-xl font-bold font-mono text-foreground capitalize flex items-center gap-2">
                  <span>{storageHealth?.status || "Unknown"}</span>
                  <span
                    className={`inline-block size-2.5 rounded-full ${
                      storageHealth?.status === "healthy"
                        ? "bg-emerald-500"
                        : storageHealth?.status === "degraded"
                        ? "bg-amber-500"
                        : "bg-rose-500"
                    }`}
                  />
                </div>
                <div className="text-[11px] text-muted-foreground space-y-0.5">
                  <div>
                    Writable: {storageHealth?.writable ? "Yes (rw)" : "No (ro)"} •{" "}
                    <span className="font-mono">{storageHealth?.mount_type || "ephemeral_container"}</span>
                  </div>
                  <div className="text-[10px]">
                    {storageHealth?.durability_verified
                      ? "Durability: Restart-verified persistent mount"
                      : "Durability: Ephemeral / Restart-unverified"}
                  </div>
                </div>
              </div>

              <div className="p-5 rounded-2xl border border-border bg-card space-y-2 shadow-sm">
                <div className="flex items-center justify-between text-muted-foreground text-xs">
                  <span>Free Disk Space</span>
                  <Database className="w-4 h-4 text-emerald-500" />
                </div>
                <div className="text-xl font-bold font-mono text-foreground">
                  {storageHealth?.disk?.free_mb !== undefined ? `${storageHealth.disk.free_mb} MB` : "--"}
                </div>
                <div className="text-[11px] text-muted-foreground">
                  Used: {storageHealth?.disk?.used_mb || 0} MB ({storageHealth?.disk?.percent_used || 0}%)
                </div>
              </div>

              <div className="p-5 rounded-2xl border border-border bg-card space-y-2 shadow-sm">
                <div className="flex items-center justify-between text-muted-foreground text-xs">
                  <span>Stored Projects & Shares</span>
                  <Layers className="w-4 h-4 text-emerald-500" />
                </div>
                <div className="text-xl font-bold font-mono text-foreground">
                  {storageHealth?.counts?.projects ?? 0} <span className="text-xs font-normal text-muted-foreground">proj</span> / {storageHealth?.counts?.shares ?? 0} <span className="text-xs font-normal text-muted-foreground">shares</span>
                </div>
                <div className="text-[11px] text-muted-foreground">
                  {storageHealth?.durability_verified
                    ? "Verified persistent filesystem storage"
                    : "Container local disk • Export backups off-host"}
                </div>
              </div>

              <div className="p-5 rounded-2xl border border-border bg-card space-y-2 shadow-sm">
                <div className="flex items-center justify-between text-muted-foreground text-xs">
                  <span>Total DR Backups</span>
                  <Archive className="w-4 h-4 text-emerald-500" />
                </div>
                <div className="text-xl font-bold font-mono text-foreground">
                  {backupStatus?.total_backups ?? 0}
                </div>
                <div className="text-[11px] text-muted-foreground">
                  {backupStatus?.last_backup ? `Latest: ${backupStatus.last_backup.size_mb} MB` : "No backups created yet"}
                </div>
              </div>
            </div>

            {storageHealth?.durability_note && (
              <div className="p-3.5 rounded-xl border border-border bg-muted/20 text-xs text-muted-foreground flex items-start gap-2">
                <Server className="w-4 h-4 shrink-0 mt-0.5 text-emerald-500" />
                <span>{storageHealth.durability_note}</span>
              </div>
            )}

            {/* Lifecycle, Signing, Validation & Restoration Summary Bar */}
            <div className="p-4 rounded-2xl border border-border bg-card grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              <div className="p-3 rounded-xl bg-muted/20 border border-border/60 space-y-1">
                <div className="text-[11px] text-muted-foreground">Signing & Backup Status</div>
                <div className="flex items-center gap-1.5 font-mono font-semibold">
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] ${
                      backupStatus?.signing_configured === false
                        ? "bg-amber-500/15 text-amber-600 dark:text-amber-400"
                        : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                    }`}
                  >
                    {backupStatus?.signing_configured === false ? "Disabled (Key Missing)" : "Enabled (HMAC-SHA256)"}
                  </span>
                </div>
              </div>

              <div className="p-3 rounded-xl bg-muted/20 border border-border/60 space-y-1">
                <div className="text-[11px] text-muted-foreground">Backup Validation</div>
                <div className="flex items-center gap-1.5 font-mono font-semibold">
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] ${
                      backupStatus?.last_backup_validation?.status === "failed"
                        ? "bg-rose-500/15 text-rose-600 dark:text-rose-400"
                        : backupStatus?.last_backup_validation?.status === "passed"
                        ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                        : "bg-muted text-muted-foreground"
                    }`}
                  >
                    {backupStatus?.last_backup_validation?.status
                      ? `Validation: ${backupStatus.last_backup_validation.status}`
                      : "Pending Backup"}
                  </span>
                </div>
              </div>

              <div className="p-3 rounded-xl bg-muted/20 border border-border/60 space-y-1">
                <div className="text-[11px] text-muted-foreground">Latest Restoration</div>
                <div className="flex items-center gap-1.5 font-mono font-semibold">
                  <span
                    className={`px-2 py-0.5 rounded-full text-[10px] ${
                      backupStatus?.latest_restoration?.recovery_status === "restore_failed_rollback_incomplete"
                        ? "bg-rose-500/15 text-rose-600 dark:text-rose-400"
                        : backupStatus?.latest_restoration?.recovery_status === "restore_failed_rollback_succeeded"
                        ? "bg-amber-500/15 text-amber-600 dark:text-amber-400"
                        : backupStatus?.latest_restoration?.recovery_status === "restore_succeeded"
                        ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400"
                        : "bg-muted text-muted-foreground"
                    }`}
                  >
                    {backupStatus?.latest_restoration?.recovery_status || "No Restores Run"}
                  </span>
                </div>
              </div>

              <div className="p-3 rounded-xl bg-muted/20 border border-border/60 space-y-1">
                <div className="text-[11px] text-muted-foreground">Retention & Schedule</div>
                <div className="font-mono text-[11px] font-semibold text-foreground">
                  Max {backupStatus?.retention_policy?.max_retained_backups ?? 5} •{" "}
                  {backupStatus?.scheduled_backups_enabled ? "Scheduled" : "Manual On-Demand"}
                </div>
              </div>
            </div>

            {/* 2. Disaster Recovery Control Operations */}
            <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
              {/* Card A: Server-Side DR Backups */}
              <div className="p-6 rounded-2xl border border-border bg-card space-y-5 shadow-sm">
                <div className="space-y-1">
                  <h2 className="text-sm font-bold text-foreground flex items-center gap-2">
                    <Shield className="w-4 h-4 text-emerald-500" />
                    <span>Server Disaster Recovery Engine</span>
                  </h2>
                  <p className="text-xs text-muted-foreground">
                    Creates a signed, HMAC-verified, compressed archive (.odlbkp.zip) containing all projects, shares, audit trails, and telemetry.
                  </p>
                </div>

                <div className="space-y-3">
                  <div className="space-y-1">
                    <label className="text-[11px] font-medium text-muted-foreground">Backup Note / Reason (Optional)</label>
                    <input
                      type="text"
                      value={backupNote}
                      onChange={(e) => setBackupNote(e.target.value)}
                      placeholder="e.g. Pre-deployment snapshot, monthly archive..."
                      className="w-full px-3 py-2 rounded-xl border border-border bg-background text-xs focus:outline-none focus:ring-1 focus:ring-emerald-500"
                    />
                  </div>

                  <div className="flex flex-wrap items-center gap-2.5 pt-1">
                    <button
                      onClick={handleCreateBackup}
                      disabled={creatingBackup || backupStatus?.signing_configured === false}
                      className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold shadow-sm transition-all flex items-center gap-2"
                    >
                      {creatingBackup ? (
                        <>
                          <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                          <span>Generating Archive...</span>
                        </>
                      ) : (
                        <>
                          <Archive className="w-3.5 h-3.5" />
                          <span>Create Backup Snapshot</span>
                        </>
                      )}
                    </button>

                    <button
                      onClick={() => handleDownloadBackup()}
                      disabled={!backupStatus?.last_backup}
                      className="px-4 py-2 rounded-xl border border-border bg-card hover:bg-muted disabled:opacity-50 text-foreground text-xs font-semibold transition-all flex items-center gap-2"
                      title="Download latest backup"
                    >
                      <Download className="w-3.5 h-3.5 text-emerald-500" />
                      <span>Download Latest</span>
                    </button>
                  </div>
                </div>

                <div className="pt-4 border-t border-border space-y-2.5">
                  <label className="text-xs font-semibold text-foreground flex items-center gap-2">
                    <Upload className="w-3.5 h-3.5 text-emerald-500" />
                    <span>Restore Server from Backup Archive</span>
                  </label>
                  <p className="text-[11px] text-muted-foreground">
                    Upload a verified .odlbkp.zip archive. Performs transactional staging, Zip-Slip verification, checksum validation, and fail-closed HMAC signature checks.
                  </p>
                  <div className="flex items-center gap-2 text-[11px]">
                    <span className="text-muted-foreground font-medium">Mode:</span>
                    <select
                      aria-label="Restoration mode"
                      value={preserveExistingOnRestore ? "preserve" : "replace"}
                      onChange={(e) => setPreserveExistingOnRestore(e.target.value === "preserve")}
                      disabled={restoringBackup || backupStatus?.signing_configured === false}
                      className="px-2.5 py-1 rounded-lg border border-border bg-background text-xs focus:outline-none focus:ring-1 focus:ring-emerald-500 cursor-pointer"
                    >
                      <option value="preserve">Merge (Preserve Existing Data)</option>
                      <option value="replace">Clean Replace (Overwrite All)</option>
                    </select>
                  </div>
                  <div className="pt-1">
                    <label
                      className={`inline-flex items-center gap-2 px-4 py-2 rounded-xl border border-dashed text-xs font-medium transition-all ${
                        restoringBackup || backupStatus?.signing_configured === false
                          ? "border-border bg-muted/40 text-muted-foreground opacity-60 cursor-not-allowed"
                          : "border-emerald-500/40 hover:border-emerald-500 bg-emerald-500/5 hover:bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 cursor-pointer"
                      }`}
                    >
                      <Upload className="w-3.5 h-3.5" />
                      <span>{restoringBackup ? "Restoring Archive..." : "Select Archive File (.odlbkp.zip)"}</span>
                      <input
                        type="file"
                        accept=".zip,.odlbkp.zip"
                        disabled={restoringBackup || backupStatus?.signing_configured === false}
                        onChange={handleRestoreBackup}
                        className="hidden"
                      />
                    </label>
                  </div>
                </div>
              </div>

              {/* Card B: Client-Side Multi-Workspace Persistence */}
              <div className="p-6 rounded-2xl border border-border bg-card space-y-5 shadow-sm">
                <div className="space-y-1">
                  <h2 className="text-sm font-bold text-foreground flex items-center gap-2">
                    <Database className="w-4 h-4 text-emerald-500" />
                    <span>Client IndexedDB Workspaces (Browser Local)</span>
                  </h2>
                  <p className="text-xs text-muted-foreground">
                    Export or restore complete browser-local offline workspaces from IndexedDB (OpenDataLensDB) without backend dependencies.
                  </p>
                </div>

                <div className="space-y-4">
                  <div className="p-4 rounded-xl bg-muted/20 border border-border space-y-2">
                    <div className="text-xs font-semibold text-foreground">Export All Guest Workspaces</div>
                    <p className="text-[11px] text-muted-foreground">
                      Downloads an offline JSON bundle containing all datasets, cleaning histories, model scores, and visualization configs.
                    </p>
                    <button
                      onClick={handleExportClientWorkspaces}
                      disabled={clientBackupLoading}
                      className="px-4 py-2 rounded-xl border border-border bg-card hover:bg-muted text-foreground text-xs font-semibold transition-all flex items-center gap-2 shadow-sm"
                    >
                      <FolderDown className="w-3.5 h-3.5 text-emerald-500" />
                      <span>Export All Workspaces (.json)</span>
                    </button>
                  </div>

                  <div className="p-4 rounded-xl bg-muted/20 border border-border space-y-2">
                    <div className="text-xs font-semibold text-foreground">Restore Guest Workspaces</div>
                    <p className="text-[11px] text-muted-foreground">
                      Import previously exported JSON workspaces into your current browser IndexedDB database.
                    </p>
                    <label className="inline-flex items-center gap-2 px-4 py-2 rounded-xl border border-dashed border-border hover:border-emerald-500 bg-card hover:bg-muted text-xs font-medium cursor-pointer transition-all">
                      <Upload className="w-3.5 h-3.5 text-emerald-500" />
                      <span>Restore Workspaces JSON</span>
                      <input
                        type="file"
                        accept=".json"
                        disabled={clientBackupLoading}
                        onChange={handleRestoreClientWorkspaces}
                        className="hidden"
                      />
                    </label>
                  </div>
                </div>
              </div>
            </div>

            {/* 3. Available System Backups Inventory */}
            <div className="p-6 rounded-2xl border border-border bg-card space-y-4 shadow-sm">
              <div className="flex items-center justify-between">
                <div>
                  <h2 className="text-sm font-bold text-foreground flex items-center gap-2">
                    <Archive className="w-4 h-4 text-emerald-500" />
                    <span>Available Backups Inventory</span>
                  </h2>
                  <p className="text-xs text-muted-foreground">
                    Retained Disaster Recovery snapshots stored on backend volume. Maximum 5 recent archives kept.
                  </p>
                </div>
                <button
                  onClick={() => fetchBackupData()}
                  disabled={backupLoading}
                  className="px-3 py-1.5 rounded-xl border border-border hover:bg-muted text-xs font-medium text-muted-foreground flex items-center gap-1.5"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${backupLoading ? "animate-spin" : ""}`} />
                  <span>Refresh Inventory</span>
                </button>
              </div>

              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="border-b border-border text-muted-foreground text-[11px] font-mono">
                      <th className="py-2.5 px-3">Archive Filename</th>
                      <th className="py-2.5 px-3">Size</th>
                      <th className="py-2.5 px-3">Created / Modified</th>
                      <th className="py-2.5 px-3 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {!backupStatus?.available_backups || backupStatus.available_backups.length === 0 ? (
                      <tr>
                        <td colSpan={4} className="py-8 text-center text-muted-foreground">
                          No backup archives created yet. Click &apos;Create Backup Snapshot&apos; to generate your first Disaster Recovery bundle.
                        </td>
                      </tr>
                    ) : (
                      backupStatus.available_backups.map((bk: any, idx: number) => (
                        <tr key={idx} className="hover:bg-muted/20 transition-colors font-mono">
                          <td className="py-2.5 px-3 text-foreground font-semibold flex items-center gap-2">
                            <Archive className="w-3.5 h-3.5 text-emerald-500 shrink-0" />
                            <span>{bk.filename}</span>
                          </td>
                          <td className="py-2.5 px-3 text-muted-foreground">
                            {bk.size_mb} MB ({bk.size_bytes.toLocaleString()} bytes)
                          </td>
                          <td className="py-2.5 px-3 text-muted-foreground">
                            {formatTimestamp(bk.modified_at)}
                          </td>
                          <td className="py-2.5 px-3 text-right">
                            <button
                              onClick={() => handleDownloadBackup(bk.filename)}
                              className="px-2.5 py-1 rounded-lg border border-border hover:bg-muted text-foreground text-[11px] font-sans font-medium transition-all inline-flex items-center gap-1"
                              title="Download archive"
                            >
                              <Download className="w-3 h-3 text-emerald-500" />
                              <span>Download</span>
                            </button>
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}

        {/* 4. Production Security & Limits Footer */}
        <div className="p-4 rounded-xl border border-border bg-muted/10 text-xs text-muted-foreground flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="w-4 h-4 text-emerald-500" />
            <span>Structured logging & bounded in-memory audit trails active. Zero credentials or raw dataset contents logged.</span>
          </div>
          <div className="flex items-center gap-4 font-mono text-[11px]">
            <span>RAM Limit: 512 MB</span>
            <span>Audit Buffer: 300 Events</span>
            <span>Latency Buffer: 500 Req</span>
          </div>
        </div>
      </div>
    </div>
  );
}
