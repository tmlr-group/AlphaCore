import { useEffect, useState } from "react";
import { workspaceJson } from "./client";
import type { Capability } from "./client";

export function useWorkspace() {
  const [capability, setCapability] = useState<Capability | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    workspaceJson<Capability>("/api/research/operations", {
      signal: controller.signal,
    })
      .then(setCapability)
      .catch((e) => {
        if (!controller.signal.aborted) setError(String(e));
      });
    return () => controller.abort();
  }, []);
  return {
    capability,
    error,
    allowed: (name: string) =>
      capability?.operations.some((o) => o.name === name && o.permitted) ??
      false,
  };
}
