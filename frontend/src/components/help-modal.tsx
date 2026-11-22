"use client";

import React, { useState, useEffect } from "react";
import {
  HelpCircle,
  X,
  Compass,
  Database,
  ShieldCheck,
  BarChart2,
  Cpu,
  FolderArchive,
  HardDrive,
  FileText,
  AlertTriangle,
  ExternalLink,
  BookOpen,
  Layers,
  Terminal,
} from "lucide-react";
import { triggerOpenTour } from "./onboarding-tour";

export type HelpTab = "getting-started" | "features" | "persistence" | "formats" | "troubleshooting" | "api" | "about";

interface HelpModalProps {
  isOpen: boolean;
  onClose: () => void;
  initialTab?: HelpTab;
}

export function HelpModal({ isOpen, onClose, initialTab }: HelpModalProps) {
  const [activeTab, setActiveTab] = useState<HelpTab>(initialTab || "getting-started");

  useEffect(() => {
    if (initialTab && isOpen) {
      setActiveTab(initialTab);
    }
  }, [initialTab, isOpen]);

  // Escape key listener
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        onClose();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Help and Documentation Modal"
      data-testid="help-modal"
      className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-3 sm:p-4 animate-in fade-in duration-200"
    >
      <div className="w-full max-w-3xl rounded-2xl border border-border bg-card shadow-2xl overflow-hidden flex flex-col max-h-[90vh] animate-in zoom-in-95 duration-150">
        {/* Header */}
        <div className="flex items-center justify-between p-4 sm:p-5 border-b border-border bg-muted/20">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20">
              <HelpCircle className="size-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold text-foreground">OpenDataLens Help &amp; Guides</h2>
              <p className="text-xs text-muted-foreground">
                Workflows, local persistence, supported formats, and troubleshooting
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close help modal"
            className="p-1.5 rounded-lg text-muted-foreground hover:text-foreground hover:bg-muted transition-colors focus:outline-none"
          >
            <X className="size-4" />
          </button>
        </div>

        {/* Tab Navigation */}
        <div className="flex items-center gap-1 px-4 py-2 border-b border-border bg-muted/10 overflow-x-auto text-xs font-medium">
          <button
            type="button"
            onClick={() => setActiveTab("getting-started")}
            className={`px-3 py-1.5 rounded-lg whitespace-nowrap transition-colors ${
              activeTab === "getting-started"
                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-semibold"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            Getting Started
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("features")}
            className={`px-3 py-1.5 rounded-lg whitespace-nowrap transition-colors ${
              activeTab === "features"
                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-semibold"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            Feature Guide
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("persistence")}
            className={`px-3 py-1.5 rounded-lg whitespace-nowrap transition-colors ${
              activeTab === "persistence"
                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-semibold"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            Persistence &amp; Offline
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("formats")}
            className={`px-3 py-1.5 rounded-lg whitespace-nowrap transition-colors ${
              activeTab === "formats"
                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-semibold"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            Supported Formats
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("troubleshooting")}
            className={`px-3 py-1.5 rounded-lg whitespace-nowrap transition-colors ${
              activeTab === "troubleshooting"
                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-semibold"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            Troubleshooting
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("api")}
            className={`px-3 py-1.5 rounded-lg whitespace-nowrap transition-colors ${
              activeTab === "api"
                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-semibold"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            API &amp; Docs
          </button>
          <button
            type="button"
            onClick={() => setActiveTab("about")}
            className={`px-3 py-1.5 rounded-lg whitespace-nowrap transition-colors ${
              activeTab === "about"
                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 font-semibold"
                : "text-muted-foreground hover:text-foreground hover:bg-muted/50"
            }`}
          >
            About
          </button>
        </div>

        {/* Tab Content Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4 text-xs text-foreground">
          {activeTab === "getting-started" && (
            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/20 space-y-2">
                <div className="flex items-center gap-2 text-emerald-700 dark:text-emerald-400 font-semibold text-sm">
                  <Compass className="size-4" />
                  <span>Interactive Guided Onboarding Tour</span>
                </div>
                <p className="text-muted-foreground text-xs leading-relaxed">
                  Need an interactive step-by-step introduction to OpenDataLens? Re-launch the guided walkthrough at any time.
                </p>
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    triggerOpenTour();
                  }}
                  className="mt-2 inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium text-xs shadow-sm transition-all active:scale-95"
                >
                  <Compass className="size-3.5" />
                  <span>Restart Guided Tour</span>
                </button>
              </div>

              <div className="space-y-3">
                <h3 className="font-semibold text-sm text-foreground">Platform Quickstart Workflow</h3>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  <div className="p-3 rounded-xl border border-border bg-muted/20 space-y-1.5">
                    <div className="font-semibold text-emerald-600 dark:text-emerald-400">1. Ingest Data</div>
                    <p className="text-muted-foreground text-[11px] leading-relaxed">
                      Go to <strong>Explorer</strong>. Upload a file (.csv, .xlsx, .json, .pdf, .sql up to 25MB) or mount a benchmark dataset like Iris.
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-border bg-muted/20 space-y-1.5">
                    <div className="font-semibold text-emerald-600 dark:text-emerald-400">2. Clean &amp; Visualize</div>
                    <p className="text-muted-foreground text-[11px] leading-relaxed">
                      Audit quality in <strong>Quality Studio</strong>, handle missing values, and generate charts in <strong>Visualize</strong>.
                    </p>
                  </div>
                  <div className="p-3 rounded-xl border border-border bg-muted/20 space-y-1.5">
                    <div className="font-semibold text-emerald-600 dark:text-emerald-400">3. Train &amp; Export</div>
                    <p className="text-muted-foreground text-[11px] leading-relaxed">
                      Train models in <strong>ML Studio</strong> with zero leakage, compare on tournament leaderboards, and export Excel/PDF dossiers in <strong>Reports</strong>.
                    </p>
                  </div>
                </div>
              </div>
            </div>
          )}

          {activeTab === "features" && (
            <div className="space-y-3">
              <h3 className="font-semibold text-sm text-foreground">OpenDataLens Module Directory</h3>
              <div className="space-y-2">
                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-foreground">
                    <Database className="size-3.5 text-emerald-500" />
                    <span>Dataset Explorer (/explorer)</span>
                  </div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    Upload multi-format tabular datasets, preview row records, infer column types, stream remote Hugging Face datasets, and mount built-in benchmarks.
                  </p>
                </div>

                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-foreground">
                    <ShieldCheck className="size-3.5 text-emerald-500" />
                    <span>Quality Studio (/quality)</span>
                  </div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    Completeness score calculation, duplicate detection, target correlation checks, IQR/Z-score outlier clipping, non-destructive preview diffs, checkpoints, and undo/redo.
                  </p>
                </div>

                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-foreground">
                    <BarChart2 className="size-3.5 text-emerald-500" />
                    <span>Visual Analytics Studio (/visualize)</span>
                  </div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    8 interactive chart architectures (Bar, Line, Area, Scatter, Donut, Pie, Continuous-Bin Histogram, Correlation Heatmap) with aggregations (Sum, Mean, Count) and SVG/PNG exports.
                  </p>
                </div>

                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-foreground">
                    <Cpu className="size-3.5 text-emerald-500" />
                    <span>ML Studio (/studio) &amp; Comparison (/comparison)</span>
                  </div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    Automated model training with strict fold-isolated preprocessing (ColumnTransformer), K-Fold CV, permutation feature importance (XAI), and tournament comparison leaderboards.
                  </p>
                </div>

                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="flex items-center gap-1.5 font-semibold text-foreground">
                    <FolderArchive className="size-3.5 text-emerald-500" />
                    <span>Data Drift (/drift) &amp; Reports (/reports)</span>
                  </div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    On-demand statistical Population Stability Index (PSI) &amp; Kolmogorov-Smirnov distribution checks, 6-sheet Excel dossiers, executive publication PDFs, and project backups.
                  </p>
                </div>
              </div>
            </div>
          )}

          {activeTab === "persistence" && (
            <div className="space-y-3">
              <h3 className="font-semibold text-sm text-foreground">Native Browser Persistence (IndexedDB)</h3>
              <p className="text-muted-foreground text-xs leading-relaxed">
                OpenDataLens stores active workspaces in your browser via <strong>IndexedDB</strong> (<code className="font-mono text-[11px]">OpenDataLensDB</code> v1). Workspaces survive page refreshes, tab reloads, and network dropouts.
              </p>

              <div className="p-3 rounded-xl border border-border bg-muted/20 space-y-2">
                <div className="font-semibold text-foreground">Save Status Indicators</div>
                <ul className="space-y-1 text-muted-foreground text-[11px]">
                  <li>• <strong className="text-emerald-500">Saved Locally:</strong> All recent dataset, cleaning, and chart states are safely written to IndexedDB.</li>
                  <li>• <strong className="text-amber-500">Saving...:</strong> An autosave operation is currently serializing data in the background.</li>
                  <li>• <strong className="text-sky-500">Saved Offline:</strong> Changes are saved locally while disconnected from the server.</li>
                  <li>• <strong className="text-rose-500">Save Failed / Quota Exceeded:</strong> Browser storage limit reached. Gracefully falls back to preview mode.</li>
                </ul>
              </div>

              <div className="p-3 rounded-xl bg-amber-500/10 border border-amber-500/20 space-y-1">
                <div className="flex items-center gap-1.5 font-semibold text-amber-600 dark:text-amber-400">
                  <AlertTriangle className="size-3.5" />
                  <span>Important Privacy &amp; Sync Notice</span>
                </div>
                <p className="text-muted-foreground text-[11px] leading-relaxed">
                  Local browser storage is <strong>not cloud synchronization</strong>. Workspaces reside privately inside your browser engine. They do not automatically sync across different devices or incognito sessions. Use <strong>Reports → Export Project Backup (.json)</strong> to migrate work between machines.
                </p>
              </div>
            </div>
          )}

          {activeTab === "formats" && (
            <div className="space-y-3">
              <h3 className="font-semibold text-sm text-foreground">Supported File Formats &amp; Specifications</h3>
              <div className="border border-border rounded-xl overflow-hidden">
                <table className="w-full text-left text-[11px]">
                  <thead className="bg-muted/40 border-b border-border text-muted-foreground font-semibold">
                    <tr>
                      <th className="p-2">Format</th>
                      <th className="p-2">Extensions</th>
                      <th className="p-2">Size Limit</th>
                      <th className="p-2">Details</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    <tr>
                      <td className="p-2 font-medium">Delimited Text</td>
                      <td className="p-2 font-mono">.csv, .tsv, .txt</td>
                      <td className="p-2 font-mono">25 MB</td>
                      <td className="p-2 text-muted-foreground">Auto-detects comma, tab, semicolon, pipe delimiters.</td>
                    </tr>
                    <tr>
                      <td className="p-2 font-medium">Excel Workbooks</td>
                      <td className="p-2 font-mono">.xlsx, .xls</td>
                      <td className="p-2 font-mono">25 MB</td>
                      <td className="p-2 text-muted-foreground">Loaded with data_only=True (macros blocked); picks primary sheet.</td>
                    </tr>
                    <tr>
                      <td className="p-2 font-medium">JSON Data</td>
                      <td className="p-2 font-mono">.json, .jsonl</td>
                      <td className="p-2 font-mono">25 MB</td>
                      <td className="p-2 text-muted-foreground">Parses record arrays, split tables, and line-delimited JSON.</td>
                    </tr>
                    <tr>
                      <td className="p-2 font-medium">PDF Tables</td>
                      <td className="p-2 font-mono">.pdf</td>
                      <td className="p-2 font-mono">25 MB</td>
                      <td className="p-2 text-muted-foreground">Extracts tabular text lines; scanned image PDFs are rejected.</td>
                    </tr>
                    <tr>
                      <td className="p-2 font-medium">Static SQL Dumps</td>
                      <td className="p-2 font-mono">.sql</td>
                      <td className="p-2 font-mono">25 MB</td>
                      <td className="p-2 text-muted-foreground">Offline AST extraction of CREATE/INSERT; destructive DDL rejected.</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {activeTab === "troubleshooting" && (
            <div className="space-y-3">
              <h3 className="font-semibold text-sm text-foreground">Common Troubleshooting Resolutions</h3>
              <div className="space-y-2">
                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="font-semibold text-foreground">Backend shows &quot;Waking Backend...&quot; (~50s delay)</div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    Render free-tier instances sleep after 15 minutes of inactivity. When a request arrives, the container takes 30–50s to initialize. Your local workspace and charts remain active while it boots.
                  </p>
                </div>

                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="font-semibold text-foreground">Storage quota reached in browser</div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    Open <strong>Options → Manage Workspaces</strong> and delete older unused workspace snapshots, or export a JSON backup to reclaim local IndexedDB disk space.
                  </p>
                </div>

                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="font-semibold text-foreground">Resetting workspace after state corruption</div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    Click <strong>Options → Reset Workspace</strong> in the top header to purge in-memory session pointers, initialize a fresh cryptographic token, and restore clean operation.
                  </p>
                </div>
              </div>
            </div>
          )}

          {activeTab === "api" && (
            <div className="space-y-3">
              <h3 className="font-semibold text-sm text-foreground">API Reference &amp; Specifications</h3>
              <p className="text-muted-foreground text-xs leading-relaxed">
                OpenDataLens provides open FastAPI Swagger documentation, architecture blueprints, and local development guides.
              </p>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <a
                  href="https://opendatalens.onrender.com/docs"
                  target="_blank"
                  rel="noreferrer"
                  className="p-3 rounded-xl border border-border bg-muted/20 hover:bg-muted/40 transition-colors flex items-center justify-between group"
                >
                  <div className="space-y-0.5">
                    <div className="font-medium text-foreground flex items-center gap-1.5">
                      <Terminal className="size-3.5 text-emerald-500" />
                      <span>Swagger API Docs</span>
                    </div>
                    <span className="text-[10px] text-muted-foreground">Interactive REST documentation</span>
                  </div>
                  <ExternalLink className="size-3.5 text-muted-foreground group-hover:text-foreground" />
                </a>

                <a
                  href="https://github.com/deepakpradhan1021/OpenDataLens"
                  target="_blank"
                  rel="noreferrer"
                  className="p-3 rounded-xl border border-border bg-muted/20 hover:bg-muted/40 transition-colors flex items-center justify-between group"
                >
                  <div className="space-y-0.5">
                    <div className="font-medium text-foreground flex items-center gap-1.5">
                      <BookOpen className="size-3.5 text-emerald-500" />
                      <span>GitHub Repository</span>
                    </div>
                    <span className="text-[10px] text-muted-foreground">Source code &amp; documentation</span>
                  </div>
                  <ExternalLink className="size-3.5 text-muted-foreground group-hover:text-foreground" />
                </a>
              </div>
            </div>
          )}

          {activeTab === "about" && (
            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-gradient-to-br from-emerald-500/10 via-muted/20 to-teal-500/10 border border-emerald-500/20 space-y-2">
                <div className="flex items-center gap-2">
                  <div className="size-6 rounded-md bg-emerald-600 flex items-center justify-center text-white font-bold text-xs shadow-sm">
                    ODL
                  </div>
                  <h3 className="font-semibold text-sm text-foreground">About OpenDataLens</h3>
                </div>
                <p className="text-muted-foreground text-xs leading-relaxed">
                  OpenDataLens is a privacy-first, zero-login, browser-local data analytics and automated machine learning platform. It empowers data practitioners, researchers, and students to clean, explore, model, and report on tabular datasets with zero cloud storage lock-in.
                </p>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="font-semibold text-foreground">Zero-Login Architecture</div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    No sign-up or accounts required. Ephemeral sessions use client-generated HMAC keys with cryptographic rotation.
                  </p>
                </div>

                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="font-semibold text-foreground">100% Data Sovereignty</div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    Datasets reside in your browser&apos;s IndexedDB (<code className="text-emerald-500 font-mono">OpenDataLensDB</code>). The backend never writes your data to disk or a database.
                  </p>
                </div>

                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="font-semibold text-foreground">Offline Reliability</div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    Explore datasets, audit quality scores, review charts, and export JSON backups even when completely disconnected from the network.
                  </p>
                </div>

                <div className="p-3 rounded-xl border border-border bg-muted/10 space-y-1">
                  <div className="font-semibold text-foreground">Open Source &amp; Extensible</div>
                  <p className="text-muted-foreground text-[11px] leading-relaxed">
                    Licensed under MIT. Built with Next.js 14, Tailwind CSS, FastAPI, Scikit-learn, and IndexedDB.
                  </p>
                </div>
              </div>

              <div className="text-[11px] text-muted-foreground border-t border-border pt-3 flex items-center justify-between">
                <span>Version: Phase 7.3 Release Candidate</span>
                <a
                  href="https://github.com/deepakpradhan1021/OpenDataLens"
                  target="_blank"
                  rel="noreferrer"
                  className="text-emerald-600 dark:text-emerald-400 hover:underline flex items-center gap-1"
                >
                  GitHub Repository <ExternalLink className="size-3" />
                </a>
              </div>
            </div>
          )}
        </div>

        {/* Footer */}
        <div className="p-3 sm:p-4 border-t border-border bg-muted/20 flex items-center justify-between text-xs text-muted-foreground">
          <span>OpenDataLens v1.0 • Guest-First Data Analytics</span>
          <button
            type="button"
            onClick={onClose}
            className="px-3.5 py-1.5 rounded-lg border border-border bg-card hover:bg-muted text-foreground font-medium transition-colors"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
}
