from collections import deque
from dataclasses import dataclass
import re
from uuid import UUID

from pydantic import model_validator
from starlette.concurrency import run_in_threadpool

from app.lesson_video.models import LessonPlan, LessonScene, Title
from app.profile_demo.models import Shape
from app.profile_demo.onboarding_store import get_onboarding
from app.profile_demo.qwen import request_json


EDGES = (("A", "B"), ("A", "C"), ("B", "D"), ("B", "E"), ("C", "F"), ("E", "F"))
NODES = tuple("ABCDEF")
BFS = re.compile(r"\bBFS\b|广度优先|宽度优先", re.I)
CUSTOM_BFS = re.compile(r"DFS|深度优先|网格|矩阵|迷宫|多源|双向|拓扑|二叉树|带权|自定义|邻接表\s*[：:]|给定图|C\+\+|Java", re.I)


@dataclass(frozen=True)
class BfsStep:
    current: str | None
    added: tuple[str, ...]
    queue: tuple[str, ...]
    distances: dict[str, int]
    path: tuple[str, ...] = ()


def bfs_trace() -> tuple[BfsStep, ...]:
    neighbors: dict[str, list[str]] = {node: [] for node in NODES}
    for a, b in EDGES:
        neighbors[a].append(b)
        neighbors[b].append(a)
    queue = deque(["A"])
    distances = {"A": 0}
    parents: dict[str, str] = {}
    history = [BfsStep(None, ("A",), tuple(queue), distances.copy())]
    while queue and "F" not in distances:
        current = queue.popleft()
        added = []
        for neighbor in neighbors[current]:
            if neighbor not in distances:
                distances[neighbor] = distances[current] + 1
                parents[neighbor] = current
                queue.append(neighbor)
                added.append(neighbor)
        path = []
        if "F" in distances:
            path.append("F")
            while path[-1] in parents:
                path.append(parents[path[-1]])
        history.append(BfsStep(current, tuple(added), tuple(queue), distances.copy(), tuple(reversed(path))))
    return tuple(history)


BFS_TRACE = bfs_trace()
BFS_CODE = (
    "from collections import deque",
    "queue, dist = deque([start]), {start: 0}",
    "while queue:",
    "    node = queue.popleft()",
    "    for neighbor in graph[node]:",
    "        if neighbor not in dist:",
    "            dist[neighbor] = dist[node] + 1",
    "            queue.append(neighbor)",
)


def bfs_scenes() -> list[LessonScene]:
    scenes = []
    for index, step in enumerate(BFS_TRACE):
        if step.current is None:
            title = "初始化队列"
            narration = "先把起点 A 放入队列，标记为已访问。起点到自己的距离是零。"
        else:
            added = "、".join(step.added)
            title = f"处理节点 {step.current}"
            narration = f"取出 {step.current}，把未访问的 {added} 加入队尾，并立即记录距离。"
            if step.path:
                narration += f"第一次发现 F 时，距离是 {step.distances['F']}。"
        scenes.append(LessonScene(title=title, visual="bfs", narration=[narration], bfs_step=index))
    return scenes


class BfsFraming(Shape):
    title: Title
    introduction: LessonScene
    conclusion: LessonScene

    @model_validator(mode="after")
    def check_framing(self) -> "BfsFraming":
        if any(scene.visual not in {"concept", "steps"} for scene in (self.introduction, self.conclusion)):
            raise ValueError("导入和总结请选择概念或步骤画面。")
        return self


LESSON_PROMPT = """为计算机专业大学生编写一段约一到两分钟的普通话微课。
结合用户的具体疑问和提供的学习基础，聚焦一个问题。按引入、讲解、例子、总结组织 4 到 7 个分镜。
每段 narration 写成一到两句可以直接说出口的普通话，每条约 20 到 50 个字，最多 60 个字。
像助教带学生看例子一样，用具体动作串起讲解，例如「先看这一行，条件成立时，这条记录才会留下」。用逗号标明自然停顿，避免连续罗列术语。
旁白解释代码的作用，完整语句放在画面上。需要说到英文关键词时保留标准写法，例如「WHERE 后面写筛选条件」。
画面用 concept（概念要点）、steps（有序推演）或 code（具体代码）三种形式。概念或步骤页填写 points，每条简短。
代码页填写 code 数组，每项一行，最多九行，highlights 是需要高亮的行号（从 1 开始）。使用真实语法或标明伪代码。
points 用学生能看懂的话描述要点，和旁白讲的内容对应。所有内容用纯文本，避免 markdown、长公式和冷僻缩写。
不要把猜测写成已有知识或实测数据。不要填写 bfs 或 bfs_step。只输出符合格式的 JSON。"""

BFS_PROMPT = """为一段 BFS 普通话微课编写标题、导入和总结。结合用户具体问题和学习基础。
中间分镜由程序展示一个无权图，从 A 出发，依次出队 A、B、C，第一次发现 F 时距离为 2，路径 A、C、F。
还会展示 Python 队列代码。介绍和总结只用 concept 或 steps，填写简明 points。
narration 是一到两句可以直接说出口的普通话，用具体动作引导学生观察，用逗号标明自然停顿。每条约 20 到 50 个字，最多 60 个字。标题不超过 30 个字。
明确无权图条件，避免把结论用于一般带权图。只输出符合格式的 JSON。"""


def learner_context(user_id: UUID, prompt: str) -> dict:
    saved = get_onboarding(user_id)
    profile = saved.view.profile if saved else None
    if profile is None:
        return {}
    background = profile.academic_background
    courses = [item for item in profile.knowledge_base if item.subject and item.subject.lower() in prompt.lower()]
    return {
        "major": background.major,
        "year": background.year,
        "relevant_courses": [item.model_dump(include={"subject", "stage"}) for item in courses[:4]],
    }


async def plan_lesson(user_id: UUID, prompt: str) -> LessonPlan:
    context = await run_in_threadpool(learner_context, user_id, prompt)
    payload = {"request": prompt, "learner": context}
    if BFS.search(prompt) and not CUSTOM_BFS.search(prompt):
        framing = await request_json(BFS_PROMPT, payload, BfsFraming, 1100, timeout_seconds=30)
        code = LessonScene(
            title="对照队列代码", visual="code", code=list(BFS_CODE), highlights=[4, 7, 8],
            narration=[
                "注意出队用的是取队首的操作，发现新节点时，更新距离，再加到队尾。",
                "同一距离的节点先处理完，才会处理更远的节点。这就是按层遍历。",
            ],
        )
        return LessonPlan(title=framing.title, scenes=[framing.introduction, *bfs_scenes(), code, framing.conclusion])
    return await request_json(LESSON_PROMPT, payload, LessonPlan, 2300, timeout_seconds=32)
