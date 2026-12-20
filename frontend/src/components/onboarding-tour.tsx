"use client";

import React, { useState, useEffect, useCallback, useRef } from "react";
import { useRouter, usePathname } from "next/navigation";
import {
  Sparkles,
  Database,
  ShieldCheck,
  BarChart2,
  Cpu,
  FolderArchive,
  ArrowRight,
  ArrowLeft,
  X,
  Compass,
} from "lucide-react";

export const TOUR_STEPS = [
  {
    title: "Welcome to OpenDataLens",
    badge: "Guest-First Workspace",
    description:
      "Welcome to OpenDataLens. Explore, clean, visualize, and analyze your datasets in one workspace with zero accounts or signups required. Workspaces persist privately in your browser.",
    icon: Sparkles,
    route: "/explorer",
    actionText: "Next",
  },
  {
    title: "Import & Explore Data",
    badge: "Multi-Format Ingestion",
    description:
      "Drag-and-drop datasets up to 25MB across 9 supported formats (CSV, TSV, TXT, Excel .xlsx/.xls, JSON, JSONL, PDF tables, and SQL dumps) or mount curated benchmarks instantly. Automatic delimiter sniffing and schema typing are performed on upload.",
    icon: Database,
    route: "/explorer",
    actionText: "Next",
  },
  {
    title: "Data Quality & Cleaning",
    badge: "Quality Intelligence",
    description:
      "Audit completeness, duplicate rows, target correlations, and IQR/Z-score outliers. Apply reversible cleaning actions (imputation, deduplication, type casting, outlier clipping) with non-destructive previews, checkpoints, and instant undo/redo.",
    icon: ShieldCheck,
    route: "/quality",
    actionText: "Next",
  },
  {
    title: "Interactive Multi-Chart Studio",
    badge: "Visual Analytics",
    description:
      "Generate 9 responsive chart architectures (Bar, Grouped Bar, Line, Area, Scatter, Donut, Pie, Continuous-Bin Histogram, Box Plot, and 2D Correlation Heatmap) with custom aggregations (Sum, Mean, Count) and SVG/PNG exports. Works offline on cached records.",
    icon: BarChart2,
    route: "/visualize",
    actionText: "Next",
  },
  {
    title: "ML Studio, Comparison & Drift",
    badge: "AutoML & Drift Audit",
    description:
      "Train classification and regression models in parallel with strict zero data leakage (scalers fit strictly on training folds). Rank models on tournament leaderboards, inspect permutation feature importance (XAI), and run on-demand statistical PSI & KS drift audits.",
    icon: Cpu,
    route: "/studio",
    actionText: "Next",
  },
  {
    title: "Projects, Reports & Offline Persistence",
    badge: "Offline Persistence & Reports",
    description:
      "Your work saves locally in this browser via native IndexedDB (OpenDataLensDB) and survives page refreshes and network disconnects. Notice: Local browser storage is not cloud synchronization. Export 6-sheet Excel dossiers, executive PDFs, and JSON backups.",
    icon: FolderArchive,
    route: "/reports",
    actionText: "Start Exploring Your Data",
  },
];

/**
 * Triggers the onboarding tour to open or restart from any component or action.
 */
export function triggerOpenTour() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("opendatalens_open_tour"));
  }
}

export function OnboardingTour() {
  const router = useRouter();
  const pathname = usePathname();
  const [isVisible, setIsVisible] = useState(false);
  const [currentStep, setCurrentStep] = useState(0);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);

  // Initial check: show on workspace/analysis routes if not previously seen (skip landing "/" and public "/share/*")
  useEffect(() => {
    if (pathname === "/" || pathname.startsWith("/share")) return;
    try {
      const seen = localStorage.getItem("opendatalens_tour_seen");
      if (!seen) {
        setIsVisible(true);
      }
    } catch {
      // Ignore localStorage errors in private browsing modes
    }
  }, [pathname]);

  // Listen for manual re-launch requests
  useEffect(() => {
    const handleOpenTour = () => {
      setCurrentStep(0);
      setIsVisible(true);
    };

    window.addEventListener("opendatalens_open_tour", handleOpenTour);
    return () => {
      window.removeEventListener("opendatalens_open_tour", handleOpenTour);
    };
  }, []);

  const handleClose = useCallback(() => {
    setIsVisible(false);
    try {
      localStorage.setItem("opendatalens_tour_seen", "true");
    } catch {}
    if (previousFocusRef.current) {
      if (document.contains(previousFocusRef.current)) {
        previousFocusRef.current.focus();
      } else {
        const fallback = document.querySelector<HTMLElement>(
          'button[aria-label="Options and system status"], header button'
        );
        fallback?.focus();
      }
      previousFocusRef.current = null;
    }
  }, []);

  const handleFinish = useCallback(() => {
    handleClose();
    router.push("/explorer");
  }, [handleClose, router]);

  // Focus restoration & initial focus setting
  useEffect(() => {
    if (isVisible) {
      previousFocusRef.current = document.activeElement as HTMLElement | null;
      const timer = setTimeout(() => {
        const nextBtn = dialogRef.current?.querySelector<HTMLElement>("[data-testid='tour-next-btn']");
        if (nextBtn) {
          nextBtn.focus();
        } else {
          const firstFocusable = dialogRef.current?.querySelector<HTMLElement>(
            'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
          );
          firstFocusable?.focus();
        }
      }, 50);
      return () => clearTimeout(timer);
    }
  }, [isVisible]);

  // Keyboard navigation: Escape key closes the tour, Tab traps focus
  useEffect(() => {
    if (!isVisible) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        handleClose();
      } else if (e.key === "Tab") {
        if (!dialogRef.current) return;
        const focusable = dialogRef.current.querySelectorAll<HTMLElement>(
          'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'
        );
        if (focusable.length === 0) return;
        const first = focusable[0];
        const last = focusable[focusable.length - 1];

        if (e.shiftKey) {
          if (document.activeElement === first || !dialogRef.current.contains(document.activeElement)) {
            e.preventDefault();
            last.focus();
          }
        } else {
          if (document.activeElement === last || !dialogRef.current.contains(document.activeElement)) {
            e.preventDefault();
            first.focus();
          }
        }
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [isVisible, handleClose]);

  if (!isVisible) return null;

  const step = TOUR_STEPS[currentStep];
  const Icon = step.icon;
  const isLast = currentStep === TOUR_STEPS.length - 1;

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Product Onboarding Tour"
      data-testid="onboarding-tour"
      className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm flex items-center justify-center p-4 animate-in fade-in duration-200"
    >
      <div
        ref={dialogRef}
        className="w-full max-w-lg rounded-3xl border border-border bg-card p-6 sm:p-8 shadow-2xl space-y-6 relative animate-in zoom-in-95 duration-150"
      >
        {/* Close Button */}
        <button
          type="button"
          onClick={handleClose}
          aria-label="Close tour"
          className="absolute top-5 right-5 p-1.5 rounded-full hover:bg-muted text-muted-foreground hover:text-foreground transition-colors focus:outline-none focus:ring-2 focus:ring-emerald-500/50"
        >
          <X className="w-4 h-4" />
        </button>

        {/* Step Indicator & Badge */}
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="text-[11px] font-mono px-2.5 py-1 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 font-semibold">
              {step.badge}
            </span>
            <span className="text-[11px] font-mono text-muted-foreground font-medium">
              Step {currentStep + 1} of {TOUR_STEPS.length}
            </span>
          </div>
          <div className="flex space-x-1.5" aria-label={`Step ${currentStep + 1} of ${TOUR_STEPS.length}`}>
            {TOUR_STEPS.map((_, i) => (
              <span
                key={i}
                className={`w-2 h-2 rounded-full transition-all duration-200 ${
                  i === currentStep
                    ? "bg-emerald-500 w-5"
                    : "bg-muted-foreground/30"
                }`}
              />
            ))}
          </div>
        </div>

        {/* Icon & Title */}
        <div className="space-y-3">
          <div className="w-12 h-12 rounded-2xl bg-emerald-500/10 border border-emerald-500/20 text-emerald-600 dark:text-emerald-400 flex items-center justify-center shadow-sm">
            <Icon className="w-6 h-6" />
          </div>
          <h2 className="text-xl font-bold text-foreground tracking-tight">
            {step.title}
          </h2>
          <p className="text-xs text-muted-foreground leading-relaxed">
            {step.description}
          </p>
        </div>

        {/* Action Controls */}
        <div className="pt-4 border-t border-border flex items-center justify-between">
          <button
            type="button"
            onClick={handleClose}
            className="text-xs text-muted-foreground hover:text-foreground font-medium transition-colors"
          >
            Skip Tour
          </button>

          <div className="flex items-center space-x-2">
            {currentStep > 0 && (
              <button
                type="button"
                onClick={() => setCurrentStep((prev) => prev - 1)}
                className="px-3 py-2 rounded-xl border border-border bg-muted hover:bg-muted/80 text-foreground text-xs font-semibold flex items-center space-x-1 transition-colors"
              >
                <ArrowLeft className="w-3.5 h-3.5" />
                <span>Back</span>
              </button>
            )}

            {isLast ? (
              <button
                type="button"
                onClick={handleFinish}
                className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-md shadow-emerald-600/30 transition-all active:scale-95"
              >
                <Compass className="w-4 h-4" />
                <span>Start Exploring Your Data</span>
              </button>
            ) : (
              <button
                type="button"
                data-testid="tour-next-btn"
                onClick={() => setCurrentStep((prev) => prev + 1)}
                className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-md shadow-emerald-600/30 transition-all active:scale-95"
              >
                <span>Next</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
