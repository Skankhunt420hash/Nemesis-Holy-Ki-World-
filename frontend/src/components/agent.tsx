import { useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError } from "../api/client";
import type { Agent, ChatMessage } from "../api/types";
import { useAuth } from "../auth/AuthContext";
import { useAsync } from "../useAsync";
import { Badge, Empty, ErrorNote } from "./ui";

export function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.code === "no_ai_provider" ? `No AI reasoning: ${err.message}` : err.message;
  return err instanceof Error ? err.message : "Failed";
}

/** Runs an action, reports errors, then calls `done`. */
export function useAction() {
  const [error, setError] = useState<string>();
  const [busy, setBusy] = useState(false);
  async function run(fn: () => Promise<unknown>, done?: () => void) {
    setError(undefined);
    setBusy(true);
    try {
      await fn();
      done?.();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  }
  return { error, busy, run, setError };
}

export function ActionError({ error }: { error?: string }) {
  if (!error) return null;
  return (
    <p className="error-note" role="alert">
      {error}
    </p>
  );
}

export function formatAge(seconds: number): string {
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m`;
  if (seconds < 86400) return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
  return `${Math.floor(seconds / 86400)}d ${Math.floor((seconds % 86400) / 3600)}h`;
}

const STATE_TONE: Record<string, "ok" | "warn" | "bad" | "violet" | "neutral"> = {
  idle: "ok",
  queued: "violet",
  thinking: "violet",
  executing: "violet",
  paused: "warn",
  failed: "bad",
  archived: "neutral",
};

export function StateBadge({ state }: { state: string }) {
  return <Badge tone={STATE_TONE[state] ?? "neutral"}>{state}</Badge>;
}

export function AgentPicker({ value, onChange, intelligentOnly = true, label = "Agent" }: {
  value: string;
  onChange: (id: string) => void;
  intelligentOnly?: boolean;
  label?: string;
}) {
  const agents = useAsync(() => api.listAgents(intelligentOnly ? { intelligent: "true", include_archived: "false" } : {}));
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
        <option value="">— select —</option>
        {agents.data?.map((a) => (
          <option key={a.id} value={a.id}>
            {a.name} ({a.species})
          </option>
        ))}
      </select>
    </label>
  );
}

/** Life-support controls bound to real backend endpoints. */
export function AgentControls({ agent, onChange }: { agent: Agent; onChange: () => void }) {
  const { can } = useAuth();
  const act = useAction();
  if (!can("agents:control")) return <p className="hint">You do not have permission to control agents.</p>;
  const s = agent.lifecycle_state;
  const archived = s === "archived";
  const busy = ["queued", "thinking", "executing", "waiting_for_approval"].includes(s);
  const btn = (label: string, fn: () => Promise<unknown>, disabled = false, tone = "ghost") => (
    <button className={`btn ${tone} small`} disabled={disabled || act.busy} onClick={() => act.run(fn, onChange)}>
      {label}
    </button>
  );
  return (
    <div>
      <div className="row-actions">
        {btn("Run one cycle", () => api.runCycle(agent.id), archived || busy || s === "paused" || !agent.is_intelligent, "primary")}
        {btn(agent.autonomy_enabled ? "Autonomy on" : "Start autonomy", () => api.control(agent.id, "start"),
          archived || agent.autonomy_enabled || !agent.is_intelligent)}
        {btn("Pause", () => api.control(agent.id, "pause"), archived || s === "paused")}
        {btn("Resume", () => api.control(agent.id, "resume"), s !== "paused")}
        {btn("Stop", () => api.control(agent.id, "stop"), archived)}
        {btn("Archive", () => api.control(agent.id, "archive"), archived)}
      </div>
      <ActionError error={act.error} />
      <p className="hint">
        Cycles run only while a scheduler worker is running (<code>make worker</code>). Autonomous scheduling also requires the global
        autonomy switch, which is off by default.
      </p>
    </div>
  );
}

export function KeyValues({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="meta">
      {items.map(([k, v]) => (
        <div key={k} style={{ display: "contents" }}>
          <dt>{k}</dt>
          <dd>{v}</dd>
        </div>
      ))}
    </dl>
  );
}

/** Owner ↔ agent conversation. Every reply comes from the agent's real model. */
export function ConversationPanel({ agent }: { agent: Agent }) {
  const { can } = useAuth();
  const convs = useAsync(() => api.conversations(agent.id), [agent.id]);
  const [active, setActive] = useState<string>("");
  const cid = active || convs.data?.[0]?.id || "";
  const msgs = useAsync<ChatMessage[]>(() => (cid ? api.messages(agent.id, cid) : Promise.resolve([])), [agent.id, cid]);
  const [text, setText] = useState("");
  const act = useAction();

  if (!can("agents:chat")) return <p className="hint">You do not have permission to talk to agents.</p>;

  async function send(e: FormEvent) {
    e.preventDefault();
    const content = text.trim();
    if (!content) return;
    await act.run(async () => {
      let id = cid;
      if (!id) {
        id = (await api.newConversation(agent.id, content.slice(0, 60))).id;
        setActive(id);
        convs.reload();
      }
      await api.sendMessage(agent.id, id, content);
      setText("");
    }, msgs.reload);
    msgs.reload();
  }

  return (
    <div>
      {!!convs.data?.length && (
        <label>
          Conversation
          <select value={cid} onChange={(e) => setActive(e.target.value)}>
            {convs.data.map((c) => (
              <option key={c.id} value={c.id}>
                {c.title}
              </option>
            ))}
          </select>
        </label>
      )}
      <ErrorNote error={msgs.error} />
      {msgs.data?.length === 0 && <Empty>No messages yet.</Empty>}
      <ul className="event-list" aria-label="Conversation messages">
        {msgs.data?.map((m) => (
          <li key={m.id} className={`event ${m.status === "error" ? "sev-error" : ""}`}>
            <span className="event-type">{m.role === "agent" ? agent.name : m.role}</span>
            <span>{m.content}</span>
            {m.role === "agent" && (
              <span className="event-time">
                {m.model_name} · {m.latency_ms ?? "?"} ms
              </span>
            )}
            {!!m.structured?.task_proposals?.length && (
              <span className="hint">Proposed tasks: {m.structured.task_proposals.map((t) => t.title).join("; ")}</span>
            )}
          </li>
        ))}
      </ul>
      <form className="form" onSubmit={send}>
        <label>
          Message
          <textarea value={text} maxLength={4000} rows={2} onChange={(e) => setText(e.target.value)} />
        </label>
        <button className="btn primary" disabled={act.busy || !text.trim()}>
          {act.busy ? "Waiting for the model…" : "Send"}
        </button>
      </form>
      <ActionError error={act.error} />
    </div>
  );
}
