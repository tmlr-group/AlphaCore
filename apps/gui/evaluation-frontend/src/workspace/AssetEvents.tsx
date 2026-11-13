import { useState } from "react";
import { Link } from "react-router-dom";
import { Alert, Button, Card, List, Select, Space, Tag } from "antd";
import { mutation, operation } from "./client";
import type { Revision } from "./client";
import { useWorkspace } from "./useWorkspace";

type Event = Revision<{
  event_type: string;
  asset_id: string;
  asset_version: number;
  asset_sha256: string;
}>;
export default function AssetEvents() {
  const { allowed } = useWorkspace();
  const [events, setEvents] = useState<Event[]>([]);
  const [targets, setTargets] = useState<{ id: string }[]>([]);
  const [destination, setDestination] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<string | null>(null);
  const [error, setError] = useState("");
  async function act(action: () => Promise<void>) {
    setError("");
    try {
      await action();
    } catch (e) {
      setError(String(e));
    }
  }
  return (
    <Card title="Asset publication events">
      <Space orientation="vertical" style={{ width: "100%" }}>
        {error && <Alert type="error" title={error} />}
        <Button
          onClick={() =>
            act(async () => {
              setEvents(await operation<Event[]>("assets.events"));
              if (allowed("callouts.targets"))
                setTargets(await operation("callouts.targets"));
            })
          }
        >
          Load publication events
        </Button>
        <Select
          aria-label="Asset webhook destination"
          placeholder="Server-configured destination"
          value={destination}
          options={targets.map((t) => ({ value: t.id }))}
          onChange={setDestination}
          style={{ width: "100%" }}
        />
        <List
          dataSource={events.slice().reverse().slice(0, 50)}
          renderItem={(event) => (
            <List.Item
              actions={[
                <Button
                  key="preview"
                  disabled={!destination || !allowed("assets.webhook_plan")}
                  onClick={() =>
                    act(async () => {
                      const result = await mutation<{ id: string }>(
                        "assets.webhook_plan",
                        { event_id: event.id, destination },
                      );
                      setReceipt(result.id);
                    })
                  }
                >
                  Preview webhook
                </Button>,
              ]}
            >
              <Space wrap>
                <Tag>{event.content.event_type}</Tag>
                {event.content.asset_id} v{event.content.asset_version}
              </Space>
            </List.Item>
          )}
        />
        {receipt && (
          <Alert
            type="info"
            title="Webhook prepared; no delivery sent"
            description={
              <Link to="/monitoring">
                Review delivery {receipt} in the monitoring inbox
              </Link>
            }
          />
        )}
      </Space>
    </Card>
  );
}
