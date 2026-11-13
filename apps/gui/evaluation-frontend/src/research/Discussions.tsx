import { useCallback, useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Input,
  List,
  Select,
  Space,
  Tag,
  Typography,
} from "antd";
import { mutation, operation } from "../workspace/client";
import type { Revision } from "../workspace/client";
import { useWorkspace } from "../workspace/useWorkspace";
import { textAnchor } from "./model";
import type { Source } from "./model";

type Person = { subject: string; username: string; role: string };
type Author = { subject: string; label: string };
type Thread = Revision<{
  source: Source;
  title: string;
  status: string;
  assignee: { subject: string; label: string } | null;
  author: Author;
}>;
type Comment = Revision<{
  body: string;
  parent_id: string | null;
  author: Author;
  anchor: { quote: string } | null;
  mentions: { subject: string; label: string }[];
}>;
type Reaction = Revision<{
  comment_id: string;
  emoji: string;
  active: boolean;
  author: Author;
}>;
type Detail = { thread: Thread; comments: Comment[]; reactions: Reaction[] };
type Assignment = {
  version: number;
  assignee: { subject: string; label: string } | null;
};
export default function Discussions({
  source,
  output,
  queueId,
}: {
  source: Source;
  output: string;
  queueId: string;
}) {
  const { allowed, capability } = useWorkspace();
  const [people, setPeople] = useState<Person[]>([]);
  const [threads, setThreads] = useState<Thread[]>([]);
  const [active, setActive] = useState<Detail | null>(null);
  const [title, setTitle] = useState("Review this evidence");
  const [body, setBody] = useState("");
  const [parent, setParent] = useState<string | null>(null);
  const [mentions, setMentions] = useState<string[]>([]);
  const [anchor, setAnchor] = useState<ReturnType<typeof textAnchor>>(null);
  const [error, setError] = useState("");
  const [assignment, setAssignment] = useState<Assignment | null>(null);
  const [assignee, setAssignee] = useState<string | null>(null);
  const quote = useRef<HTMLTextAreaElement>(null);
  const sourceKey = JSON.stringify(source);
  const refresh = useCallback(
    async (signal?: AbortSignal) => {
      const [p, t] = await Promise.all([
        operation<Person[]>("people.list", {}, signal),
        operation<Thread[]>(
          "discussion.list",
          { source: JSON.parse(sourceKey) },
          signal,
        ),
      ]);
      setPeople(p);
      setThreads(t);
      if (queueId) {
        const a = await operation<Assignment>(
          "queue.assignment",
          { queue_id: queueId },
          signal,
        );
        setAssignment(a);
        setAssignee(a.assignee?.subject ?? null);
      }
    },
    [sourceKey, queueId],
  );
  useEffect(() => {
    const c = new AbortController();
    Promise.resolve().then(() => refresh(c.signal)).catch((e) => {
      if (!c.signal.aborted) setError(String(e));
    });
    return () => c.abort();
  }, [refresh]);
  async function act(action: () => Promise<unknown>) {
    setError("");
    try {
      await action();
      await refresh();
    } catch (e) {
      setError(String(e));
    }
  }
  async function open(threadId: string) {
    setActive(
      await operation<Detail>("discussion.get", { thread_id: threadId }),
    );
  }
  const eligible = people
    .filter((p) => ["reviewer", "editor", "admin"].includes(p.role))
    .map((p) => ({ value: p.subject, label: p.username }));
  return (
    <Card title="Review discussions and assignment">
      <Space orientation="vertical" style={{ width: "100%" }}>
        {error && <Alert type="error" title={error} />}{" "}
        {queueId && (
          <Space wrap>
            <Typography.Text>Queue assignee</Typography.Text>
            <Select
              aria-label="Review queue assignee"
              allowClear
              value={assignee ?? undefined}
              options={eligible}
              disabled={!allowed("queue.assign")}
              onChange={(value) => setAssignee(value ?? null)}
              style={{ minWidth: 180 }}
            />
            <Button
              disabled={!allowed("queue.assign") || !assignment}
              onClick={() =>
                act(async () =>
                  setAssignment(
                    await mutation("queue.assign", {
                      queue_id: queueId,
                      assignee,
                      expected_version: assignment!.version,
                    }),
                  ),
                )
              }
            >
              Save assignment
            </Button>
          </Space>
        )}
        <Space.Compact style={{ width: "100%" }}>
          <Input
            aria-label="Discussion title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            disabled={!allowed("discussion.create")}
          />
          <Button
            disabled={!allowed("discussion.create")}
            onClick={() =>
              act(async () => {
                const t = await mutation<Thread>("discussion.create", {
                  source,
                  title,
                });
                await open(t.id);
              })
            }
          >
            Start discussion
          </Button>
        </Space.Compact>
        <List
          size="small"
          dataSource={threads}
          renderItem={(t) => (
            <List.Item
              actions={[
                <Button key="open" onClick={() => act(() => open(t.id))}>
                  Open discussion
                </Button>,
              ]}
            >
              {t.content.title} <Tag>{t.content.status}</Tag>
            </List.Item>
          )}
        />
        {active && (
          <Card
            size="small"
            title={active.thread.content.title}
            extra={
              <Button
                disabled={!allowed("discussion.update")}
                onClick={() =>
                  act(async () => {
                    await mutation("discussion.update", {
                      thread_id: active.thread.id,
                      expected_version: active.thread.version,
                      status:
                        active.thread.content.status === "open"
                          ? "resolved"
                          : "open",
                      assignee: active.thread.content.assignee?.subject ?? null,
                    });
                    await open(active.thread.id);
                  })
                }
              >
                {active.thread.content.status === "open" ? "Resolve" : "Reopen"}
              </Button>
            }
          >
            <Space orientation="vertical" style={{ width: "100%" }}>
              <List
                dataSource={active.comments}
                renderItem={(comment) => (
                  <List.Item>
                    <Space orientation="vertical" style={{ width: "100%" }}>
                      <Space>
                        <Tag>{comment.content.author.label}</Tag>
                        {comment.content.parent_id && (
                          <Typography.Text type="secondary">
                            Reply to{" "}
                            {active.comments.find(
                              (c) => c.id === comment.content.parent_id,
                            )?.content.author.label ?? "comment"}
                          </Typography.Text>
                        )}
                      </Space>
                      <Typography.Paragraph
                        style={{ whiteSpace: "pre-wrap", margin: 0 }}
                      >
                        {comment.content.body}
                      </Typography.Paragraph>
                      {comment.content.anchor && (
                        <blockquote>{comment.content.anchor.quote}</blockquote>
                      )}
                      <Space wrap>
                        {comment.content.mentions.map((p) => (
                          <Tag key={p.subject}>@{p.label}</Tag>
                        ))}
                        <Button
                          size="small"
                          disabled={!allowed("discussion.reply")}
                          onClick={() => setParent(comment.id)}
                        >
                          Reply
                        </Button>
                        {["👍", "👀", "✅"].map((emoji) => {
                          const matching = active.reactions.filter(
                            (r) =>
                              r.content.comment_id === comment.id &&
                              r.content.emoji === emoji,
                          );
                          const own = matching.find(
                            (r) =>
                              r.content.author.subject ===
                              capability?.workspace.subject,
                          );
                          return (
                            <Button
                              key={emoji}
                              size="small"
                              type={own?.content.active ? "primary" : "default"}
                              disabled={!allowed("discussion.react")}
                              onClick={() =>
                                act(async () => {
                                  await mutation("discussion.react", {
                                    thread_id: active.thread.id,
                                    comment_id: comment.id,
                                    emoji,
                                    active: !own?.content.active,
                                    expected_version: own?.version ?? 0,
                                  });
                                  await open(active.thread.id);
                                })
                              }
                            >
                              {emoji}{" "}
                              {matching.filter((r) => r.content.active).length}
                            </Button>
                          );
                        })}
                      </Space>
                    </Space>
                  </List.Item>
                )}
              />
              <Select
                aria-label="Reply parent comment"
                allowClear
                value={parent ?? undefined}
                placeholder="New top-level comment"
                options={active.comments.map((c) => ({
                  value: c.id,
                  label: `${c.content.author.label}: ${c.content.body.slice(0, 60)}`,
                }))}
                onChange={(value) => setParent(value ?? null)}
                style={{ width: "100%" }}
              />
              <Input.TextArea
                aria-label="Discussion reply"
                rows={3}
                value={body}
                onChange={(e) => setBody(e.target.value)}
                disabled={
                  !allowed("discussion.reply") ||
                  active.thread.content.status !== "open"
                }
              />
              <Select
                mode="multiple"
                aria-label="Mention workspace members"
                placeholder="Mention workspace members"
                value={mentions}
                options={people.map((p) => ({
                  value: p.subject,
                  label: p.username,
                }))}
                onChange={setMentions}
                style={{ width: "100%" }}
              />
              <details>
                <summary>Attach an exact source quote</summary>
                <textarea
                  ref={quote}
                  aria-label="Discussion source quote"
                  readOnly
                  value={output}
                  style={{ width: "100%", minHeight: 120 }}
                />
                <Button
                  onClick={() => {
                    const el = quote.current;
                    if (el)
                      setAnchor(
                        textAnchor(output, el.selectionStart, el.selectionEnd),
                      );
                  }}
                >
                  Attach selected quote
                </Button>
                {anchor && (
                  <Space wrap>
                    <Typography.Text>{anchor.quote}</Typography.Text>
                    <Button onClick={() => setAnchor(null)}>Clear quote</Button>
                  </Space>
                )}
              </details>
              <Button
                type="primary"
                disabled={
                  !allowed("discussion.reply") ||
                  !body.trim() ||
                  active.thread.content.status !== "open"
                }
                onClick={() =>
                  act(async () => {
                    await mutation("discussion.reply", {
                      thread_id: active.thread.id,
                      body,
                      parent_id: parent,
                      mentions,
                      anchor,
                    });
                    setBody("");
                    setParent(null);
                    setMentions([]);
                    setAnchor(null);
                    await open(active.thread.id);
                  })
                }
              >
                Post source-bound comment
              </Button>
            </Space>
          </Card>
        )}
      </Space>
    </Card>
  );
}
