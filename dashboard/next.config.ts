// Next.js config. `standalone` output keeps the Docker image small (see Dockerfile).
// TODO: add security headers (CSP) before deploying publicly.
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
};

export default nextConfig;
