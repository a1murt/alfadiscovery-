import path from "node:path";
import type { NextConfig } from "next";

// During dev/preview we proxy /api/* to the FastAPI backend (default
// http://localhost:8000) so the frontend can use a relative `/api` prefix and
// keep CORS noise out of the browser. In prod, set NEXT_PUBLIC_API_BASE to the
// public API URL on Fly.io and the rewrite becomes a no-op.
const API_TARGET =
  process.env.API_PROXY_TARGET ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // ``standalone`` produces a self-contained server bundle in
  // .next/standalone, which makes the production Docker image small
  // (~150MB vs ~500MB).
  output: "standalone",
  // Pin the workspace root so Next.js doesn't get confused by ancestor
  // package-lock.json files that aren't part of this repo.
  outputFileTracingRoot: path.join(__dirname, "../.."),
  // Mol* ships some non-standard imports (.glsl, scss). The defaults handle
  // them, but we tag the package as transpilable so its TS sources resolve
  // cleanly on Vercel's bundler.
  transpilePackages: ["molstar"],
  experimental: {
    optimizePackageImports: ["lucide-react"],
  },
  // The page used to live at /demo; keep links that were already shared alive.
  async redirects() {
    return [{ source: "/demo", destination: "/discovery", permanent: false }];
  },
  async rewrites() {
    return [
      {
        source: "/api/:path*",
        destination: `${API_TARGET}/:path*`,
      },
    ];
  },
};

export default nextConfig;
