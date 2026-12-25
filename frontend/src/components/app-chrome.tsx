"use client";

import React from "react";
import { usePathname } from "next/navigation";
import { Navigation } from "@/components/navigation";
import { Footer } from "@/components/footer";
import { CopilotWidget } from "@/components/copilot-widget";
import { OnboardingTour } from "@/components/onboarding-tour";

/**
 * Renders global workspace navigation, footer, Copilot, and Onboarding Tour
 * while isolating standalone public shared reports (`/share/*`) from workspace chrome.
 */
export function AppChrome({ children }: { children: React.ReactNode }) {
  const pathname = usePathname() || "";
  const isPublicShare = pathname.startsWith("/share");

  return (
    <div className="min-h-screen flex flex-col bg-background text-foreground transition-colors duration-200">
      {!isPublicShare && <Navigation />}
      <main id="main-content" className="flex-1 w-full">
        {children}
      </main>
      <Footer />
      {!isPublicShare && <CopilotWidget />}
      {!isPublicShare && <OnboardingTour />}
    </div>
  );
}
