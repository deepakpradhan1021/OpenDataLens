import React from "react";
import Link from "next/link";
import { ArrowUpRight, Github, Layers, ShieldCheck, Cpu, Database } from "lucide-react";

export function Footer() {
  return (
    <footer className="border-t border-border bg-card/60 text-muted-foreground text-xs select-none mt-20">
      {/* Top Status Bar */}
      <div className="border-b border-border/60 bg-muted/30 px-4 sm:px-6 lg:px-8 py-3">
        <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-4 text-xs">
          <div className="flex items-center space-x-3">
            <span className="flex items-center space-x-1.5 text-emerald-600 dark:text-emerald-400 font-medium">
              <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
              <span>FastAPI Analytics Engine</span>
            </span>
            <span className="text-border hidden sm:inline">•</span>
            <span className="text-muted-foreground hidden sm:inline">REST Microservice Architecture</span>
            <span className="text-border hidden md:inline">•</span>
            <span className="text-muted-foreground/80 hidden md:inline">Scikit-learn 1.5+ • HF Datasets • Pandas</span>
          </div>

          <div className="flex items-center space-x-4 text-muted-foreground">
            <a
              href="https://github.com/deepakpradhan1021/OpenDataLens"
              target="_blank"
              rel="noreferrer"
              className="hover:text-foreground transition-colors flex items-center space-x-1"
            >
              <Github className="w-3.5 h-3.5" />
              <span>GitHub Repo</span>
              <ArrowUpRight className="w-3 h-3 text-muted-foreground/60" />
            </a>
          </div>
        </div>
      </div>

      {/* Main Footer Links */}
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-12 grid grid-cols-1 md:grid-cols-4 gap-8">
        {/* Col 1: Brand & Overview */}
        <div className="space-y-3 md:col-span-1">
          <div className="flex items-center space-x-2">
            <div className="w-7 h-7 rounded-lg bg-gradient-to-br from-emerald-500 via-teal-600 to-emerald-700 flex items-center justify-center text-white shadow-sm shadow-emerald-500/20">
              <Layers className="w-4 h-4" />
            </div>
            <span className="font-semibold text-sm tracking-tight text-foreground">
              OpenDataLens
            </span>
          </div>
          <p className="text-muted-foreground text-xs leading-relaxed">
            AI-powered dataset explorer and automated model evaluation platform. Streamline discovery, data quality profiling, pipeline fitting, and benchmark reporting.
          </p>
        </div>

        {/* Col 2: Exploration & Auditing */}
        <div className="space-y-2.5">
          <div className="font-semibold text-foreground text-xs tracking-wider uppercase">
            Data Platform
          </div>
          <ul className="space-y-2 text-xs">
            <li>
              <Link href="/explorer" className="hover:text-foreground transition-colors">
                Dataset Discovery
              </Link>
            </li>
            <li>
              <Link href="/quality" className="hover:text-foreground transition-colors">
                Data Quality Profiler
              </Link>
            </li>
            <li>
              <Link href="/dashboard" className="hover:text-foreground transition-colors">
                Telemetry Dashboard
              </Link>
            </li>
            <li>
              <a
                href="https://huggingface.co/datasets"
                target="_blank"
                rel="noreferrer"
                className="hover:text-foreground transition-colors inline-flex items-center space-x-1"
              >
                <span>Hugging Face Datasets</span>
                <ArrowUpRight className="w-3 h-3 text-muted-foreground/60" />
              </a>
            </li>
          </ul>
        </div>

        {/* Col 3: Machine Learning & Benchmarking */}
        <div className="space-y-2.5">
          <div className="font-semibold text-foreground text-xs tracking-wider uppercase">
            ML Workflows
          </div>
          <ul className="space-y-2 text-xs">
            <li>
              <Link href="/studio" className="hover:text-foreground transition-colors">
                ML Training Studio
              </Link>
            </li>
            <li>
              <Link href="/comparison" className="hover:text-foreground transition-colors">
                Model Comparison
              </Link>
            </li>
            <li>
              <Link href="/reports" className="hover:text-foreground transition-colors">
                Evaluation Reports
              </Link>
            </li>
            <li>
              <Link href="/drift" className="hover:text-foreground transition-colors">
                Data Drift Monitor
              </Link>
            </li>
            <li>
              <span className="text-muted-foreground/70 text-[11px]">
                Leak-Free Scikit-Learn Pipelines
              </span>
            </li>
          </ul>
        </div>

        {/* Col 4: Open Source Specifications & Support */}
        <div className="space-y-2.5">
          <div className="font-semibold text-foreground text-xs tracking-wider uppercase">
            Specifications &amp; Support
          </div>
          <div className="p-3 rounded-lg bg-muted/50 border border-border text-[11px] font-mono space-y-1 text-muted-foreground">
            <div>Framework: Next.js 16 App Router</div>
            <div>Backend: Python FastAPI</div>
            <div>Engine: Scikit-learn &amp; Pandas</div>
            <div>License: MIT Open Source</div>
          </div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-muted-foreground">
            <a
              href="https://github.com/deepakpradhan1021/OpenDataLens/issues"
              target="_blank"
              rel="noreferrer"
              className="hover:text-foreground transition-colors inline-flex items-center space-x-1"
            >
              <span>Support &amp; Issues</span>
              <ArrowUpRight className="w-3 h-3 text-muted-foreground/60" />
            </a>
            <a
              href="https://github.com/deepakpradhan1021/OpenDataLens/blob/main/docs/DISASTER_RECOVERY.md"
              target="_blank"
              rel="noreferrer"
              className="hover:text-foreground transition-colors inline-flex items-center space-x-1"
            >
              <span>Privacy &amp; Storage</span>
              <ArrowUpRight className="w-3 h-3 text-muted-foreground/60" />
            </a>
          </div>
        </div>
      </div>

      {/* Truthful Storage & Privacy Disclosure + Copyright Bar */}
      <div className="border-t border-border/60 py-5 px-4 sm:px-6 lg:px-8 max-w-7xl mx-auto space-y-3 text-muted-foreground text-xs">
        <p className="text-[11px] text-muted-foreground/85 leading-relaxed">
          <strong>Privacy &amp; Storage Notice:</strong> Active workspaces persist locally in browser IndexedDB (<code className="font-mono">OpenDataLensDB</code>). Optional BYOK AI keys are sent only per request and never stored server-side. Server-saved projects and share links depend on the host volume and may be temporary on ephemeral free-tier deployments—export portable <code className="font-mono">.odl</code> or JSON backups to keep permanent copies.
        </p>
        <div className="flex flex-col sm:flex-row items-center justify-between gap-2">
          <div>© 2026 OpenDataLens. Built for engineers, data scientists, and ML practitioners.</div>
          <div className="flex items-center space-x-4">
            <Link href="/explorer" className="hover:text-foreground transition-colors">Datasets</Link>
            <Link href="/visualize" className="hover:text-foreground transition-colors">Charts</Link>
            <Link href="/studio" className="hover:text-foreground transition-colors">Studio</Link>
            <Link href="/reports" className="hover:text-foreground transition-colors">Exports</Link>
          </div>
        </div>
      </div>
    </footer>
  );
}
