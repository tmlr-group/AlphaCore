import { useEffect, useState } from "react";
import { Alert, Button, Space, Spin } from "antd";
import { InformationFlow } from "../components/WorkflowPanel";
import type { Graph } from "../components/WorkflowPanel";
import { downloadJson, operation } from "../workspace/client";
import type { Source } from "./model";

export default function SourceFlow({ source }: { source: Source }) {
  const identity = JSON.stringify(source);
  const [loaded, setLoaded] = useState<{
    identity: string;
    graph?: Graph;
    error?: string;
  } | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    operation<Graph>(
      "workflow.graph",
      { source: JSON.parse(identity) },
      controller.signal,
    )
      .then((graph) => {
        if (!controller.signal.aborted) setLoaded({ identity, graph });
      })
      .catch((error) => {
        if (!controller.signal.aborted)
          setLoaded({ identity, error: String(error) });
      });
    return () => controller.abort();
  }, [identity]);
  const current = loaded?.identity === identity ? loaded : null;
  if (current?.error) return <Alert type="error" title={current.error} />;
  return current?.graph ? (
    <Space orientation="vertical" style={{ width: "100%" }}>
      {current.graph.inspection && (
        <Button
          onClick={() =>
            downloadJson("delivered-observations.json", {
              source,
              identity: current.graph!.identity,
              report: current.graph!.inspection,
            })
          }
        >
          Download delivered observation report
        </Button>
      )}
      <InformationFlow
        key={identity}
        graph={current.graph}
        attempt={current.graph.identity}
      />
    </Space>
  ) : (
    <Spin aria-label="Loading saved workflow" />
  );
}
