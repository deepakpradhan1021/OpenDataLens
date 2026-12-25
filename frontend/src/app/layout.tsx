import type { Metadata } from "next";
import { GeistSans } from "geist/font/sans";
import { GeistMono } from "geist/font/mono";
import "./globals.css";
import { ThemeProvider } from "@/components/theme-provider";
import { AppChrome } from "@/components/app-chrome";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://opendatalens-app.vercel.app";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: "OpenDataLens — AI-Powered Dataset Explorer & Automated ML Platform",
    template: "%s | OpenDataLens",
  },
  description:
    "Explore Hugging Face datasets, ingest CSV/Excel/JSON/PDF/SQL files, audit data quality, create 9 interactive charts, train leak-free Scikit-learn pipelines, and export reproducible reports.",
  keywords: [
    "Machine Learning",
    "Dataset Explorer",
    "Hugging Face",
    "Scikit-learn",
    "Data Quality",
    "Model Evaluation",
    "Data Drift",
    "IndexedDB Analytics",
  ],
  alternates: {
    canonical: "/",
  },
  openGraph: {
    type: "website",
    url: "/",
    siteName: "OpenDataLens",
    locale: "en_US",
    title: "OpenDataLens — AI-Powered Dataset Explorer & Automated ML Platform",
    description:
      "Guest-first visual analytics and leak-free automated machine learning workbench with browser IndexedDB persistence.",
  },
  twitter: {
    card: "summary_large_image",
    title: "OpenDataLens — AI-Powered Dataset Explorer & Automated ML Platform",
    description:
      "Profile datasets, clean anomalies, generate interactive charts, train cross-validated ML pipelines, and audit drift.",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      className={`${GeistSans.variable} ${GeistMono.variable}`}
      suppressHydrationWarning
    >
      <body className="font-sans antialiased bg-background text-foreground selection:bg-emerald-500 selection:text-white">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-[100] focus:px-4 focus:py-2 focus:rounded-lg focus:bg-emerald-600 focus:text-white focus:text-xs focus:font-semibold focus:shadow-lg"
        >
          Skip to main content
        </a>
        <ThemeProvider attribute="class" defaultTheme="light" enableSystem={true}>
          <AppChrome>{children}</AppChrome>
        </ThemeProvider>
      </body>
    </html>
  );
}
