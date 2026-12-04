import { Link } from "react-router";
import { agentPath, customAgentLimit, customAgentsApi, customAgentsPath, newAgentPath, useAgentResource } from "./customAgents";
import type { Agent } from "./customAgents";
import { interviewPracticePath, jobInterviewPath, resumeAgentPath } from "./jobInterview";
import { WorkspaceHeader } from "./WorkspaceHeader";

export const tutorPath = "/agents/course-tutor";
export const englishPath = "/agents/english";
export const algorithmPath = "/agents/algorithm";
export const coursePracticePath = "/agents/course-practice";
export const presentationPath = "/agents/presentation";
export const imagePath = "/agents/image";
export const diagramPath = "/agents/diagram";
export const videoPath = "/agents/video";
export const lessonVideoPath = "/agents/lesson-video";
export const knowledgeGraphPath = "/agents/knowledge-graph";

const agents = [
  { name: "课程辅导智能体", mark: "课", color: "indigo", group: "study", path: tutorPath, description: "围绕课程资料答疑，生成带示意图和自测的讲义。" },
  { name: "课程题目训练智能体", mark: "练", color: "teal", group: "study", path: coursePracticePath, description: "按课程和章节生成题单，提交答卷并查看解析。" },
  { name: "英语练习智能体", mark: "Aa", color: "teal", group: "study", path: englishPath, description: "用英语对话，转写录音，识别手写英文。" },
  { name: "算法练习智能体", mark: "{ }", color: "blue", group: "study", path: algorithmPath, description: "评估基础，按计划练题，提交代码并查看判题结果。" },
  { name: "知识点讲解视频智能体", mark: "讲", color: "teal", group: "study", path: lessonVideoPath, description: "选一位卡通助教，把代码和算法步骤讲成微课。" },
  { name: "知识图谱智能体", mark: "谱", color: "teal", group: "study", path: knowledgeGraphPath, description: "按学习目标梳理知识点、先修关系和易混概念。" },
  { name: "PPT生成智能体", mark: "PPT", color: "amber", group: "create", path: presentationPath, description: "对话拟定大纲，确认后生成并下载演示文稿。" },
  { name: "图片生成智能体", mark: "图", color: "rose", group: "create", path: imagePath, description: "用文字生成教学插图、封面和示意图。" },
  { name: "计算机绘图智能体", mark: "▦", color: "indigo", group: "create", path: diagramPath, description: "为课程报告绘制数据流图、时序图等六类技术图。" },
  { name: "视频生成智能体", mark: "▶", color: "violet", group: "create", path: videoPath, description: "描述场景和动作，生成可预览和下载的短视频。" },
] as const;

const agentGroups = [
  { id: "study", title: "学习与练习" },
  { id: "create", title: "内容创作" },
] as const;

function AgentTile({ name, mark, description, path }: { name: string; mark: string; description: string; path?: string }) {
  const content = <>
    <span className="agent-mark" aria-hidden="true">{mark}</span>
    <h3>{name}</h3>
    <p>{description}</p>
    {path && <span className="agent-arrow" aria-hidden="true">↗</span>}
  </>;
  return path ? <Link className="agent-tile" to={path}>{content}</Link>
    : <article className="agent-tile" aria-disabled="true">{content}</article>;
}

export function InterviewToolsPage() {
  return (
    <main className="workspace agent-workspace">
      <WorkspaceHeader title="面试大师" description="选择求职练习智能体。" />
      <section className="agent-section" aria-labelledby="interview-tools">
        <h2 id="interview-tools">面试工具</h2>
        <ul className="agent-grid">
          <li className="agent-violet">
            <AgentTile name="模拟面试智能体" mark="面" path={jobInterviewPath}
              description="开启摄像头和麦克风，与数字人练习面试，结束后查看表现分析和改进建议。" />
          </li>
          <li className="agent-teal">
            <AgentTile name="简历修改智能体" mark="简" path={resumeAgentPath}
              description="选择模板填写简历，管理已保存的版本，或上传简历获取修改意见。" />
          </li>
          <li className="agent-indigo">
            <AgentTile name="面试题目练习智能体" mark="题" path={interviewPracticePath}
              description="根据目标岗位或简历出题，练习有出处的企业面经题和模拟题。" />
          </li>
        </ul>
      </section>
    </main>
  );
}

export function AgentToolsPage({ onSessionExpired }: { onSessionExpired: () => void }) {
  const { resource: customAgents, error, retry } = useAgentResource<Agent[]>(customAgentsApi, onSessionExpired);
  const full = customAgents !== null && customAgents.length >= customAgentLimit;
  return (
    <main className="workspace agent-workspace">
      <WorkspaceHeader title="智能体工具" description="选择课程辅导、英语与算法练习，或创建课件、技术图、图片和视频。" />
      {agentGroups.map((group) => (
        <section className="agent-section" key={group.id} aria-labelledby={`agents-${group.id}`}>
          <h2 id={`agents-${group.id}`}>{group.title}</h2>
          <ul className="agent-grid">
            {agents.filter((agent) => agent.group === group.id).map(({ name, mark, color, path, description }) => (
              <li key={path} className={`agent-${color}`}>
                <AgentTile name={name} mark={mark} description={description} path={path} />
              </li>
            ))}
          </ul>
        </section>
      ))}
      <section className="agent-section" aria-labelledby="agents-custom">
        <header className="agent-custom-heading">
          <h2 id="agents-custom">我的智能体</h2>
          {customAgents && <div className="agent-custom-actions">
            <span className="profile-muted">已创建 {customAgents.length} / {customAgentLimit} 个</span>
            {customAgents.length > 0 && <Link className="inline-link" to={customAgentsPath}>管理角色</Link>}
          </div>}
        </header>
        {customAgents ? <ul className="agent-grid">
          {customAgents.map((agent) => <li key={agent.id} className="agent-indigo agent-custom-tile">
            <AgentTile name={agent.name} mark={Array.from(agent.name)[0]} description={agent.greeting || agent.role_prompt} path={agentPath(agent.id)} />
          </li>)}
          <li className="agent-violet agent-custom-tile">
            <AgentTile name="自定义智能体" mark="＋" path={full ? undefined : newAgentPath}
              description={full ? `已达到 ${customAgentLimit} 个创建上限。` : "设置角色背景，创建自己的对话机器人。"} />
          </li>
        </ul> : error ? <div className="actions">
          <p className="error" role="alert">{error}</p>
          <button className="secondary" type="button" onClick={retry}>重新加载</button>
        </div> : <p className="profile-muted" role="status">正在读取自定义智能体…</p>}
      </section>
    </main>
  );
}
