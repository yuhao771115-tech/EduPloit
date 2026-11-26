from app.algorithm_agent.catalog import Choice, Problem


HANDBOOK = "https://cses.fi/book/book.pdf"
EXERCISE_TOPICS = {"复杂度": "数组遍历"}
# Each concept question has a vetted answer and is usable in both language tracks.
CONCEPTS = {
    key: Choice(topic, prompt, options, correct, explanation, HANDBOOK)
    for key, topic, prompt, options, correct, explanation in (
        ("empty-array", "数组遍历", "求数组中正数的个数。空数组应返回什么？",
         ("0", "1", "-1", "报错"), 0, "空数组没有正数，计数初值 0 即答案。"),
        ("two-scans", "复杂度", "依次完整遍历一个长度为 n 的数组两次。总时间复杂度是什么？",
         ("O(n²)", "O(n)", "O(log n)", "O(1)"), 1, "两次遍历是相加的，2n 与 n 同阶。"),
        ("search-invariant", "二分查找", "在非递减数组查找目标的第一个位置。中点等于目标时还需检查哪一边？",
         ("右边", "两边都找到末尾", "左边", "可以立刻结束"), 2, "左边可能还有相同值。中点可以作为候选，再缩小到左半段。"),
        ("hash-seen", "哈希表", "扫描数组寻找两个不同下标的元素，其和等于 x。处理当前元素 a 时，哈希表应记录什么？",
         ("尚未访问的元素下标", "当前已经形成的所有二元组", "已访问元素的总和", "此前访问过的元素"),
         3, "查询此前是否出现过 x − a，再记录 a，可以保证两个下标不同。"),
        ("two-pointer-sum", "排序与双指针", "对升序数组用首尾指针找目标和。当前和比目标小时，下一步怎么移？",
         ("左指针右移", "右指针左移", "两个指针都向外移", "直接退出"), 0, "右端已经是当前最大候选，当前左端无法得到更大的和。"),
        ("stack-unmatched", "栈与队列", "从左到右检查括号匹配。读完整个字符串后，栈里还有左括号，是什么结果？",
         ("匹配", "不匹配", "取决于栈实现", "丢弃剩下的括号后匹配"), 1, "栈中剩下的左括号没有对应右括号。"),
        ("dp-base", "动态规划", "用 dp[i] 表示凑出总金额 i 的最少硬币数。起始状态 dp[0] 应为多少？",
         ("1", "+∞", "0", "最小面值"), 2, "金额 0 可以用 0 枚硬币凑出，是后续状态转移的起点。"),
        ("prefix-range", "前缀和", "定义 S[i] 为前 i 项之和。下标从 0 开始，区间 [l, r] 的和怎样计算？",
         ("S[r] − S[l]", "S[r + 1] − S[l + 1]", "S[r] − S[l + 1]", "S[r + 1] − S[l]"), 3,
         "S[r + 1] 包含下标 r。减去区间开始之前的前 l 项。"),
        ("greedy-interval", "贪心", "要选出尽可能多且互不重叠的区间，每次优先选择哪个可用区间？",
         ("结束最早的", "开始最早的", "持续最久的", "开始最晚的"), 0, "选择结束最早的区间，会为后续选择保留最多的时间。"),
        ("window-deque", "滑动窗口", "用双端队列记录滑动窗口最大值的候选。窗口左移出一个下标，何时删除队首？",
         ("每次都删", "队首下标已在窗口外时", "队首数值最大时", "队列为奇数长度时"), 1,
         "队列里存下标。队首下标小于窗口左边界时，该候选才失效。"),
    )
}


def choose_checkpoint(assessment: dict, plan: list[dict], bank: dict[str, Problem], progress: dict[str, dict],
                      used_choices: set[str], used_code: set[str]) -> dict[str, list[str]]:
    needs = {item["topic"]: 100 - item["accuracy"] for item in assessment["topics"]}
    for item in plan:
        key = item["id"]
        if key not in bank:
            continue
        attempt = progress.get(key, {})
        latest = attempt.get("result", {})
        failures = attempt.get("failed_submissions", int(bool(latest) and latest.get("status") != "accepted"))
        if failures:
            topic = bank[key].topic
            needs[topic] = min(160, needs.get(topic, 0) + min(45, 15 * failures))

    choices = sorted(CONCEPTS, key=lambda key: (key in used_choices, -needs.get(CONCEPTS[key].topic, 0)))
    difficulty = {"入门": 1, "巩固": 2, "进阶": 3}[assessment["level"]]
    for topic, target in EXERCISE_TOPICS.items():
        needs[target] = max(needs.get(target, 0), needs.get(topic, 0))
    ranked = sorted(bank, key=lambda key: (
        key in used_code or key in progress,
        -needs.get(bank[key].topic, 0),
        abs(bank[key].difficulty - difficulty),
    ))
    selected: dict[str, str] = {}
    for key in ranked:
        selected.setdefault(bank[key].topic, key)
    coding = list(selected.values())[:3]
    coding.extend([key for key in ranked if key not in coding][:3 - len(coding)])
    return {"choices": choices[:3], "coding": coding}
