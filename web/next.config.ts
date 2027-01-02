import path from "node:path";
import { fileURLToPath } from "node:url";
import type { NextConfig } from "next";

// Shared payload symlinks point through results/.payload_pairs at the repo root,
// so Turbopack must allow the repository root (not just web/) as its root.
const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

const nextConfig: NextConfig = {
  reactStrictMode: true,
  agentRules: false,
  turbopack: { root: repoRoot },
};

export default nextConfig;
