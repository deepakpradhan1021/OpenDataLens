import { ImageResponse } from "next/og";

export const alt = "OpenDataLens — AI-Powered Dataset Explorer & Automated ML Platform";
export const size = {
  width: 1200,
  height: 630,
};
export const contentType = "image/png";

export default function OpenGraphImage() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          padding: "64px",
          background: "linear-gradient(135deg, #022C22 0%, #064E3B 45%, #0F172A 100%)",
          color: "#F8FAFC",
          fontFamily: "system-ui, -apple-system, sans-serif",
        }}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "18px",
          }}
        >
          <div
            style={{
              width: "56px",
              height: "56px",
              borderRadius: "14px",
              background: "linear-gradient(135deg, #10B981, #0D9488)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              fontSize: "26px",
              fontWeight: 800,
              color: "#FFFFFF",
            }}
          >
            ODL
          </div>
          <div style={{ display: "flex", flexDirection: "column" }}>
            <span style={{ fontSize: "28px", fontWeight: 700, letterSpacing: "-0.02em" }}>
              OpenDataLens
            </span>
            <span style={{ fontSize: "16px", color: "#6EE7B7" }}>
              Guest-First Data Analytics &amp; Leak-Free AutoML
            </span>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: "18px", maxWidth: "960px" }}>
          <div
            style={{
              fontSize: "54px",
              fontWeight: 800,
              lineHeight: 1.1,
              letterSpacing: "-0.03em",
            }}
          >
            Explore Datasets. Audit Quality. Train &amp; Compare Models.
          </div>
          <div style={{ fontSize: "24px", color: "#CBD5E1", lineHeight: 1.4 }}>
            Multi-format ingestion • Cleaning &amp; Python pipeline export • 9 interactive charts • Scikit-learn CV &amp; XAI • PSI/KS drift checks • Browser IndexedDB persistence
          </div>
        </div>

        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            borderTop: "1px solid rgba(110, 231, 183, 0.25)",
            paddingTop: "24px",
            fontSize: "18px",
            color: "#A7F3D0",
          }}
        >
          <span>Zero Login Required • MIT Open Source</span>
          <span>opendatalens-app.vercel.app</span>
        </div>
      </div>
    ),
    {
      ...size,
    }
  );
}
