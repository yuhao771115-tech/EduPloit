import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { Link, Navigate, useMatch, useNavigate, useSearchParams } from "react-router";
import { ChatWorkspace } from "./ChatWorkspace";
import { agentPath, customAgentLimit, customAgentsApi, customAgentsPath, newAgentPath, useAgentResource } from "./customAgents";
import type { Agent, AgentDraft } from "./customAgents";
import { DemoApiError, demoRequest } from "./demoApi";
import { WorkspaceHeader } from "./WorkspaceHeader";
import "./customAgents.css";

type SessionProps = { onSessionExpired: () => void };

const emptyAgent: AgentDraft = { name: "", role_prompt: "", greeting: "" };
const supportExample: AgentDraft = {
  name: "情绪支持伙伴",
  role_prompt: "你是一个耐心的情绪支持伙伴。先倾听并接住对方的感受，再用一个开放问题帮助对方梳理压力来自哪里。用温和、简洁的中文交流，经对方同意后再一起想一个今天可以尝试的小步骤。避免评判、诊断或用药建议。",
  greeting: "你好，我在这里听你说。今天有什么事让你特别在意吗？",
};

function ResourceStatus({ error, retry }: { error: string; retry: () => void }) {
  return error ? <div className="card custom-agent-status">
    <p className="error" role="alert">{error}</p>
    <button className="secondary" type="button" onClick={retry}>重新加载</button>
  </div> : <p className="custom-agent-status profile-muted" role="status">正在读取智能体…</p>;
}

function AgentLibrary({ onSessionExpired }: SessionProps) {
  const { resource: agents, error, retry } = useAgentResource<Agent[]>(customAgentsApi, onSessionExpired);
  const full = agents !== null && agents.length >= customAgentLimit;
  return <main className="workspace custom-agent-workspace">
    <WorkspaceHeader title="我的自定义智能体" description={agents === null ? undefined : `已创建 ${agents.length} / ${customAgentLimit} 个${full ? "，已达上限。" : "。"}`}
      actions={<>
        <Link className="secondary workspace-hero-link" to="/agents">返回智能体工具</Link>
        {agents !== null && !full && <Link className="primary workspace-hero-link" to={newAgentPath}>创建智能体</Link>}
      </>} />
    {agents === null ? <ResourceStatus error={error} retry={retry} /> : agents.length ? (
      <ul className="agent-grid custom-agent-library" aria-label="已创建的智能体">
        {agents.map((agent) => <li key={agent.id} className="card custom-agent-card">
          <Link className="custom-agent-card-link" to={agentPath(agent.id)}>
            <span aria-hidden="true" className="custom-agent-mark">{Array.from(agent.name)[0]}</span>
            <h2>{agent.name}</h2>
            <p>{agent.greeting || agent.role_prompt}</p>
            <span className="custom-agent-open">开始对话 <span aria-hidden="true">↗</span></span>
          </Link>
          <Link className="inline-link" to={`${agentPath(agent.id)}/settings`} aria-label={`编辑 ${agent.name}`}>编辑角色</Link>
        </li>)}
      </ul>
    ) : <section className="card custom-agent-empty">
      <h2>还没有自定义智能体</h2>
      <p>可以从空白角色开始，或先用情绪支持伙伴的示例试试。</p>
      <Link className="secondary workspace-hero-link" to={`${newAgentPath}?template=support`}>使用情绪支持示例</Link>
    </section>}
  </main>;
}

function AgentEditor({ agent, onSessionExpired }: SessionProps & { agent?: Agent }) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [draft, setDraft] = useState<AgentDraft>(() => agent ?? (params.get("template") === "support" ? supportExample : emptyAgent));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef<AbortController | null>(null);
  const previousThread = params.get("thread");
  const threadQuery = previousThread ? `?id=${encodeURIComponent(previousThread)}` : "";
  const cancelPath = agent ? `${agentPath(agent.id)}${threadQuery}` : customAgentsPath;
  const exampleApplied = draft.name === supportExample.name && draft.role_prompt === supportExample.role_prompt
    && draft.greeting === supportExample.greeting;

  useEffect(() => () => pending.current?.abort(), []);

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending.current || !draft.name.trim() || !draft.role_prompt.trim()) return;
    const controller = new AbortController();
    pending.current = controller;
    setSaving(true);
    setError("");
    try {
      const payload = { name: draft.name, role_prompt: draft.role_prompt, greeting: draft.greeting };
      const path = agent ? `${customAgentsApi}/${encodeURIComponent(agent.id)}` : customAgentsApi;
      const result = await demoRequest<Agent>(path, agent ? "PUT" : "POST", payload, controller.signal);
      if (!controller.signal.aborted) navigate(`${agentPath(result.id)}${agent ? threadQuery : ""}`, { replace: true });
    } catch (reason) {
      if (controller.signal.aborted) return;
      if (reason instanceof DemoApiError && reason.status === 401) onSessionExpired();
      else setError(reason instanceof DemoApiError ? reason.message : "保存失败，输入已保留，请重试。");
    } finally {
      pending.current = null;
      if (!controller.signal.aborted) setSaving(false);
    }
  }

  return <main className="workspace custom-agent-workspace">
    <WorkspaceHeader title={agent ? "编辑角色" : "创建自定义智能体"} size="compact"
      description={agent ? "新的角色设置会用于接下来的对话。" : "告诉智能体它是谁、要做什么，以及怎么和你交流。"}
      actions={<Link className="secondary workspace-hero-link" to={cancelPath}>{agent ? "返回对话" : "返回我的智能体"}</Link>} />
    <div className="custom-agent-editor">
      <form className="card custom-agent-form" onSubmit={(event) => void save(event)}>
        <h2>角色设置</h2>
        <label className="input-group">名称
          <input required maxLength={48} value={draft.name} disabled={saving} placeholder="例如：情绪支持伙伴"
            onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
        </label>
        <label className="input-group">角色背景提示词
          <textarea required rows={8} maxLength={4000} value={draft.role_prompt} disabled={saving}
            placeholder="例如：先倾听，再用一个开放式问题帮助我梳理自己的感受。"
            onChange={(event) => setDraft({ ...draft, role_prompt: event.target.value })} />
        </label>
        <label className="input-group">开场白（可选）
          <textarea rows={2} maxLength={280} value={draft.greeting} disabled={saving} placeholder="新对话中显示的第一句话"
            onChange={(event) => setDraft({ ...draft, greeting: event.target.value })} />
        </label>
        {error && <p className="error" role="alert">{error}</p>}
        <div className="actions">
          <button className="primary" type="submit" disabled={saving || !draft.name.trim() || !draft.role_prompt.trim()}>
            {saving ? "正在保存…" : agent ? "保存角色" : "创建并开始对话"}
          </button>
        </div>
      </form>
      {!agent && <aside className="card custom-agent-example" aria-labelledby="custom-agent-example">
        <span aria-hidden="true" className="custom-agent-mark">情</span>
        <h2 id="custom-agent-example">情绪支持伙伴</h2>
        <p>{supportExample.role_prompt}</p>
        <button type="button" className="secondary" disabled={saving || exampleApplied}
          onClick={() => { setDraft(supportExample); setError(""); }}>填入示例设置</button>
      </aside>}
    </div>
  </main>;
}

function AgentDetail({ id, edit, onSessionExpired }: SessionProps & { id: string; edit: boolean }) {
  const { resource: agent, error, retry } = useAgentResource<Agent>(`${customAgentsApi}/${encodeURIComponent(id)}`, onSessionExpired);
  if (!agent) return <main className="workspace custom-agent-workspace">
    <WorkspaceHeader title="自定义智能体" size="compact"
      actions={<Link className="secondary workspace-hero-link" to={customAgentsPath}>返回我的智能体</Link>} />
    <ResourceStatus error={error} retry={retry} />
  </main>;
  return edit ? <AgentEditor agent={agent} onSessionExpired={onSessionExpired} />
    : <ChatWorkspace mode="custom" agent={agent} onSessionExpired={onSessionExpired} />;
}

function AgentCreator({ onSessionExpired }: SessionProps) {
  const { resource: agents, error, retry } = useAgentResource<Agent[]>(customAgentsApi, onSessionExpired);
  if (agents && agents.length < customAgentLimit) return <AgentEditor onSessionExpired={onSessionExpired} />;
  return <main className="workspace custom-agent-workspace">
    <WorkspaceHeader title="创建自定义智能体" size="compact"
      actions={<Link className="secondary workspace-hero-link" to="/agents">返回智能体工具</Link>} />
    {agents ? <section className="card custom-agent-empty">
      <h2>已达到创建上限</h2>
      <p>每个账号最多创建 {customAgentLimit} 个自定义智能体。可以在管理页调整已有角色。</p>
      <Link className="secondary workspace-hero-link" to={customAgentsPath}>管理已有角色</Link>
    </section> : <ResourceStatus error={error} retry={retry} />}
  </main>;
}

export function CustomAgentPages(props: SessionProps) {
  const library = useMatch(customAgentsPath);
  const create = useMatch(newAgentPath);
  const settings = useMatch(`${customAgentsPath}/:agentId/settings`);
  const chat = useMatch(`${customAgentsPath}/:agentId`);
  if (library) return <AgentLibrary {...props} />;
  if (create) return <AgentCreator {...props} />;
  const id = (settings ?? chat)?.params.agentId;
  if (id) return <AgentDetail key={`${id}:${Boolean(settings)}`} id={id} edit={Boolean(settings)} {...props} />;
  return <Navigate to={customAgentsPath} replace />;
}
