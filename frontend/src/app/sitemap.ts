import type { MetadataRoute } from "next";

const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL || "https://opendatalens-app.vercel.app").replace(/\/+$/, "");

export default function sitemap(): MetadataRoute.Sitemap {
  const lastModified = new Date("2026-12-25T00:00:00Z");
  const routes: Array<{ path: string; priority: number; changeFrequency: "weekly" | "monthly" }> = [
    { path: "/", priority: 1.0, changeFrequency: "weekly" },
    { path: "/explorer", priority: 0.9, changeFrequency: "weekly" },
    { path: "/dashboard", priority: 0.85, changeFrequency: "weekly" },
    { path: "/quality", priority: 0.85, changeFrequency: "weekly" },
    { path: "/visualize", priority: 0.85, changeFrequency: "weekly" },
    { path: "/studio", priority: 0.85, changeFrequency: "weekly" },
    { path: "/comparison", priority: 0.8, changeFrequency: "weekly" },
    { path: "/drift", priority: 0.75, changeFrequency: "monthly" },
    { path: "/reports", priority: 0.8, changeFrequency: "monthly" },
  ];

  return routes.map((route) => ({
    url: `${SITE_URL}${route.path}`,
    lastModified,
    changeFrequency: route.changeFrequency,
    priority: route.priority,
  }));
}
