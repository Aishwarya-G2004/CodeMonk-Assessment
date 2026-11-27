"use client";

import { useEffect, useState } from "react";

import { api, ApiError } from "@/lib/api";
import type { HealthReady } from "@/lib/types";

export type BackendHealth =
  | { state: "checking" }
  | { state: "unreachable"; message: string }
  | { state: "ready" | "degraded"; data: HealthReady };

/** Polls the backend readiness endpoint so the UI can show connection status. */
export function useBackendHealth(intervalMs = 15_000): BackendHealth {
  const [health, setHealth] = useState<BackendHealth>({ state: "checking" });

  useEffect(() => {
    let cancelled = false;
    const check = async () => {
      try {
        const data = await api.healthReady();
        if (!cancelled) setHealth({ state: data.status === "ok" ? "ready" : "degraded", data });
      } catch (err) {
        if (!cancelled) {
          setHealth({ state: "unreachable", message: err instanceof ApiError ? err.message : "Unknown error" });
        }
      }
    };
    void check();
    const id = setInterval(check, intervalMs);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [intervalMs]);

  return health;
}
