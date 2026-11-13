import { Table, Typography } from "antd";

type Resource = {
  value: number | null;
  partial_sum: number | null;
  observed_samples: number;
  total_samples: number;
};
export type RunPopulation = {
  run_id: string;
  state?: string;
  campaign?: { campaign_id: string; variant_id: string } | null;
  binding_state?: string;
  declared_agent_version?: string | null;
  observed_software?: { actual_version: string }[];
  population: {
    planned_samples: number | null;
    attempted_samples: number;
    completed_samples: number;
    valid_scored_samples: number;
    published_attempt_records: number;
    missing_samples: number;
    score_statuses: Record<string, number>;
  } | null;
  resources?: { output_tokens: Resource; seconds: Resource } | null;
};

function measured(value?: Resource) {
  if (!value) return "Unavailable";
  return value.value !== null
    ? `${value.value} (${value.observed_samples}/${value.total_samples})`
    : `Unavailable · known subtotal ${value.partial_sum ?? "unavailable"} (${value.observed_samples}/${value.total_samples})`;
}

export default function RunPopulations({ rows }: { rows: RunPopulation[] }) {
  return (
    <>
      <Typography.Paragraph>
        Populations use the saved task/sample manifest. Terminal outcomes
        include failures; valid scores keep their own denominator. Resources
        describe canonical latest samples. Recorded executable versions remain
        separate from declared variant labels.
      </Typography.Paragraph>
      <Table
        size="small"
        rowKey="run_id"
        scroll={{ x: 1100 }}
        dataSource={rows}
        columns={[
          {
            title: "Run and variant",
            render: (_, r) => (
              <>
                <Typography.Text copyable>{r.run_id}</Typography.Text>
                <br />
                {r.campaign?.variant_id ?? "Legacy run"}
                <br />
                {r.binding_state?.replaceAll("_", " ") ??
                  r.state?.replaceAll("_", " ")}
              </>
            ),
          },
          {
            title: "Software",
            render: (_, r) => (
              <>
                Declared: {r.declared_agent_version ?? "unavailable"}
                <br />
                Observed:{" "}
                {[
                  ...new Set(
                    r.observed_software?.map((s) => s.actual_version) ?? [],
                  ),
                ].join(", ") || "unavailable"}
              </>
            ),
          },
          {
            title: "Planned",
            render: (_, r) => r.population?.planned_samples ?? "Unknown",
          },
          {
            title: "Attempted samples",
            render: (_, r) => r.population?.attempted_samples ?? "Unknown",
          },
          {
            title: "Terminal outcomes",
            render: (_, r) => r.population?.completed_samples ?? "Unknown",
          },
          {
            title: "Valid scores",
            render: (_, r) => r.population?.valid_scored_samples ?? "Unknown",
          },
          {
            title: "Attempt records",
            render: (_, r) =>
              r.population?.published_attempt_records ?? "Unknown",
          },
          {
            title: "Score states",
            render: (_, r) =>
              Object.entries(r.population?.score_statuses ?? {})
                .map(([key, count]) => `${key.replaceAll("_", " ")}: ${count}`)
                .join("; ") ||
              r.state?.replaceAll("_", " ") ||
              "Unavailable",
          },
          {
            title: "Output tokens",
            render: (_, r) => measured(r.resources?.output_tokens),
          },
          {
            title: "Seconds",
            render: (_, r) => measured(r.resources?.seconds),
          },
        ]}
      />
    </>
  );
}
