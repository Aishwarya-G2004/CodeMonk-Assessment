"use client";

import { Badge } from "@/components/ui/badge";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useBackendHealth } from "@/hooks/use-backend-health";

/** Small header badge: is the backend reachable, and are DB + LLM ready? */
export function BackendStatus() {
  const health = useBackendHealth();

  let label: string;
  let detail: string;
  let tone: "ok" | "warn" | "down" | "idle";

  switch (health.state) {
    case "checking":
      label = "Connecting…";
      detail = "Checking the backend.";
      tone = "idle";
      break;
    case "unreachable":
      label = "Backend offline";
      detail = health.message;
      tone = "down";
      break;
    default: {
      const { database, llm_configured, llm_providers } = health.data;
      const parts = [
        `Database: ${database.connected ? "connected" : "unreachable"}`,
        `pgvector: ${database.pgvector ? "ready" : "missing"}`,
        `LLM: ${llm_configured ? llm_providers.join(" → ") : "no API key configured"}`,
      ];
      detail = parts.join(" · ");
      if (health.state === "degraded") {
        label = "Database issue";
        tone = "down";
      } else if (!llm_configured) {
        label = "LLM key missing";
        tone = "warn";
      } else {
        label = "Online";
        tone = "ok";
      }
    }
  }

  const dot = {
    ok: "bg-emerald-500",
    warn: "bg-amber-500",
    down: "bg-red-500",
    idle: "bg-muted-foreground animate-pulse",
  }[tone];

  return (
    <Tooltip>
      <TooltipTrigger render={<Badge variant="outline" className="gap-1.5 font-normal" />}>
        <span className={`size-2 rounded-full ${dot}`} aria-hidden />
        <span role="status">{label}</span>
      </TooltipTrigger>
      <TooltipContent className="max-w-xs">{detail}</TooltipContent>
    </Tooltip>
  );
}
