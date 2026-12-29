import type { NextConfig } from "next";

// Static export served by the Python package. No server, no runtime
// dynamic routes: pages use query params (?id=...) instead.
const config: NextConfig = {
  output: "export",
  trailingSlash: true,
  images: { unoptimized: true },
  poweredByHeader: false,
};

export default config;
