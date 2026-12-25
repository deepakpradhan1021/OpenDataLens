import type { MetadataRoute } from "next";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://opendatalens-app.vercel.app";

export default function robots(): MetadataRoute.Robots {
  return {
    rules: [
      {
        userAgent: "*",
        allow: [
          "/",
          "/explorer",
          "/dashboard",
          "/quality",
          "/visualize",
          "/studio",
          "/comparison",
          "/drift",
          "/reports",
        ],
        disallow: ["/admin", "/share/", "/api/"],
      },
    ],
    sitemap: `${SITE_URL.replace(/\/+$/, "")}/sitemap.xml`,
  };
}
