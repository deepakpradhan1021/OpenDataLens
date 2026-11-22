"use client";

import React, { useState, useEffect } from "react";
import { Lightbulb, X, ArrowRight } from "lucide-react";
import { cn } from "@/lib/utils";

export interface ContextTipProps {
  id: string; // unique storage key, e.g. "explorer-upload"
  title: string;
  children: React.ReactNode;
  learnMoreTab?: "getting-started" | "features" | "persistence" | "formats" | "troubleshooting" | "api" | "about";
  learnMoreText?: string;
  variant?: "emerald" | "violet" | "amber" | "blue";
  className?: string;
}

export function openHelpTab(tab: string) {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("opendatalens_open_help", { detail: { tab } }));
  }
}

export function ContextTip({
  id,
  title,
  children,
  learnMoreTab,
  learnMoreText = "Learn more",
  variant = "emerald",
  className,
}: ContextTipProps) {
  const [isDismissed, setIsDismissed] = useState(true);

  useEffect(() => {
    try {
      const stored = localStorage.getItem(`odl_tip_${id}`);
      if (!stored) {
        setIsDismissed(false);
      }
    } catch {
      setIsDismissed(false);
    }
  }, [id]);

  const handleDismiss = () => {
    setIsDismissed(true);
    try {
      localStorage.setItem(`odl_tip_${id}`, "dismissed");
    } catch {
      // ignore storage errors
    }
  };

  if (isDismissed) return null;

  const colorStyles = {
    emerald: {
      border: "border-emerald-500/20 dark:border-emerald-500/30",
      bg: "bg-emerald-50/50 dark:bg-emerald-950/20",
      iconBg: "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20",
      title: "text-emerald-950 dark:text-emerald-200",
      link: "text-emerald-700 dark:text-emerald-400 hover:text-emerald-800 dark:hover:text-emerald-300",
    },
    violet: {
      border: "border-violet-500/20 dark:border-violet-500/30",
      bg: "bg-violet-50/50 dark:bg-violet-950/20",
      iconBg: "bg-violet-500/10 text-violet-600 dark:text-violet-400 border border-violet-500/20",
      title: "text-violet-950 dark:text-violet-200",
      link: "text-violet-700 dark:text-violet-400 hover:text-violet-800 dark:hover:text-violet-300",
    },
    amber: {
      border: "border-amber-500/20 dark:border-amber-500/30",
      bg: "bg-amber-50/50 dark:bg-amber-950/20",
      iconBg: "bg-amber-500/10 text-amber-600 dark:text-amber-400 border border-amber-500/20",
      title: "text-amber-950 dark:text-amber-200",
      link: "text-amber-700 dark:text-amber-400 hover:text-amber-800 dark:hover:text-amber-300",
    },
    blue: {
      border: "border-blue-500/20 dark:border-blue-500/30",
      bg: "bg-blue-50/50 dark:bg-blue-950/20",
      iconBg: "bg-blue-500/10 text-blue-600 dark:text-blue-400 border border-blue-500/20",
      title: "text-blue-950 dark:text-blue-200",
      link: "text-blue-700 dark:text-blue-400 hover:text-blue-800 dark:hover:text-blue-300",
    },
  };

  const currentTheme = colorStyles[variant] || colorStyles.emerald;

  return (
    <div
      role="region"
      aria-label={`Tip: ${title}`}
      className={cn(
        "relative flex items-start gap-3 p-3 sm:p-3.5 rounded-xl border text-xs shadow-sm transition-all duration-200",
        currentTheme.border,
        currentTheme.bg,
        className
      )}
    >
      <div className={cn("p-1.5 rounded-lg shrink-0 mt-0.5", currentTheme.iconBg)}>
        <Lightbulb className="size-4" />
      </div>

      <div className="flex-1 space-y-1 min-w-0 pr-6">
        <h4 className={cn("font-semibold text-xs leading-tight", currentTheme.title)}>
          {title}
        </h4>
        <div className="text-muted-foreground text-[11px] leading-relaxed">
          {children}
        </div>
        {learnMoreTab && (
          <button
            type="button"
            onClick={() => openHelpTab(learnMoreTab)}
            className={cn(
              "inline-flex items-center gap-1 font-semibold text-[11px] pt-1 transition-colors group",
              currentTheme.link
            )}
          >
            <span>{learnMoreText}</span>
            <ArrowRight className="size-3 transition-transform group-hover:translate-x-0.5" />
          </button>
        )}
      </div>

      <button
        type="button"
        onClick={handleDismiss}
        aria-label="Dismiss tip"
        className="absolute top-2.5 right-2.5 p-1 rounded-md text-muted-foreground hover:text-foreground hover:bg-muted/50 transition-colors focus:outline-none"
      >
        <X className="size-3.5" />
      </button>
    </div>
  );
}
