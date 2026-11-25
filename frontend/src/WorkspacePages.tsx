import { Link } from "react-router";

export const tutorPath = "/agents/course-tutor";
export const englishPath = "/agents/english";
export const algorithmPath = "/agents/algorithm";
export const presentationPath = "/agents/presentation";
export const imagePath = "/agents/image";
export const videoPath = "/agents/video";

const agents = [
  { name: "课程辅导智能体", mark: "课", color: "indigo", path: tutorPath, description: "用对话理解课程内容，上传讲义、习题或课件。" },
  { name: "英语练习智能体", mark: "Aa", color: "teal", path: englishPath, description: "练习英语对话，支持录音转写和手写英文识别。" },
  { name: "算法练习智能体", mark: "{ }", color: "blue", path: algorithmPath, description: "先做基础测评，再按题单练习、提交代码并向智能体提问。" },
  { name: "PPT生成智能体", mark: "PPT", color: "amber", path: presentationPath, description: "对话拟定大纲，编辑确认后生成并下载演示文稿。" },
  { name: "图片生成智能体", mark: "图", color: "rose", path: imagePath, description: "用文字生成教学插图、封面和示意图。" },
  { name: "视频生成智能体", mark: "▶", color: "violet", path: videoPath, description: "描述场景和动作，生成可预览和下载的短视频。" },
  { name: "自定义智能体", mark: "+", color: "slate" },
] as const;

export function AgentToolsPage() {
  return (
    <main className="workspace agent-workspace">
      <h1>智能体工具</h1>
      <ul className="agent-grid" aria-label="智能体工具">
        {agents.map((agent) => {
          const { name, mark, color } = agent;
          const details = <><span className="agent-mark" aria-hidden="true">{mark}</span><h2>{name}</h2></>;
          return (
            <li key={name} className={`agent-${color}`}>
              {"path" in agent ? (
                <Link className="agent-tile agent-link" to={agent.path}>
                  {details}<p>{agent.description}</p><span className="agent-arrow" aria-hidden="true">↗</span>
                </Link>
              ) : <article className="agent-tile">{details}</article>}
            </li>
          );
        })}
      </ul>
    </main>
  );
}
