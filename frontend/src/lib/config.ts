/** Runtime configuration read from public env vars (inlined at build time by Next.js). */
export const API_BASE_URL = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000").replace(/\/+$/, "");
