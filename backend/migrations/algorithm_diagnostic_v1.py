PYTHON = "https://docs.python.org/3/"
CPP = "https://en.cppreference.com/"
HANDBOOK = "https://cses.fi/book/book.pdf"

# id, topic, source, question, options, answer index, explanation
CHOICES = {
    "python": [
        ("loops", "数组遍历", PYTHON + "tutorial/controlflow.html", "在 Python 中，range(len(a)) 生成的最后一个下标是什么？假设 a 非空。",
         ["len(a)", "len(a) - 1", "len(a) + 1", "-1"], 1, "range 的终点不包含在结果中，所以下标从 0 到 len(a)-1。"),
        ("complexity", "复杂度", HANDBOOK, "遍历长度为 n 的列表时，每个元素只执行一次常数时间操作。总时间复杂度是什么？",
         ["O(log n)", "O(n²)", "O(n)", "O(1)"], 2, "n 次常数时间操作相加得到 O(n)。"),
        ("binary", "二分查找", PYTHON + "library/bisect.html", "在非递减列表 a 中，bisect_left(a, x) 返回哪个位置？",
         ["最后一个等于 x 的位置", "第一个严格大于 x 的位置", "最后一个小于 x 的位置", "第一个大于等于 x 的位置，没有就返回 len(a)"], 3, "左插入点位于所有小于 x 的元素之后，允许把 x 插在相等元素之前。"),
        ("hash", "哈希表", PYTHON + "tutorial/datastructures.html", "想在一次遍历里累计每个整数的出现次数，最直接的 Python 容器是什么？",
         ["字典 dict", "集合 set", "整数 int", "空元组 tuple"], 0, "用整数作键、计数作值，可以用 freq.get(x, 0) + 1 更新。"),
        ("sort", "排序与双指针", PYTHON + "howto/sorting.html", "先按次要字段排序，再按主要字段进行稳定排序，主要字段相同的记录会怎样排列？",
         ["按原记录编号重新排序", "保持次要字段排出的相对顺序", "全部逆序", "无法确定"], 1, "稳定性保证等键记录的原有相对顺序。第二次排序的等键组保留第一次的次要顺序。"),
        ("stack", "栈与队列", PYTHON + "tutorial/datastructures.html", "用列表尾部实现栈，依次 append(3)、append(7)，调用一次 pop() 得到什么？",
         ["3", "空列表", "7", "None"], 2, "pop() 默认删除并返回列表最后一个元素。栈按后进先出的顺序弹出。"),
        ("dp", "动态规划", HANDBOOK, "每次迈 1 或 2 级，ways[i] 表示到第 i 级的方法数。i>=2 时，怎样由较小状态算出它？",
         ["ways[i-1] * ways[i-2]", "ways[i-1] + 1", "min(ways[i-1], ways[i-2])", "ways[i-1] + ways[i-2]"], 3,
         "按最后一步长分类。最后一步走 1 与走 2 的方案互不重叠，因此两项相加。"),
    ],
    "cpp": [
        ("loops", "数组遍历", CPP + "c/language/array.html", "C/C++ 的数组有 n 个元素，用 for (int i=0; …; ++i) 逐个访问时，该写哪个条件？",
         ["i <= n", "i < n - 1", "i < n", "i > n"], 2, "有效下标从 0 到 n-1，i < n 会恰好访问 n 个元素。"),
        ("complexity", "复杂度", HANDBOOK, "外层循环执行 n 次，每次内层循环都完整执行 n 次。总迭代次数的量级是什么？",
         ["O(n²)", "O(n)", "O(log n)", "O(2n)"], 0, "外层每次产生 n 次内层迭代，共 n*n 次。"),
        ("binary", "二分查找", CPP + "cpp/algorithm/lower_bound.html", "对非递减区间调用 std::lower_bound，若区间中每一项都小于目标值，会返回什么？",
         ["第一个元素的迭代器", "最后一个元素的迭代器", "空指针", "区间的结束迭代器"], 3, "没有元素满足大于等于目标，返回传入的结束迭代器。"),
        ("hash", "哈希表", CPP + "cpp/container/unordered_map.html", "用 C++ 容器记录整数到出现次数的映射，希望平均常数时间查询。哪个容器合适？",
         ["std::stack", "std::unordered_map", "std::queue", "std::list"], 1, "unordered_map 按键散列，查找和插入的平均复杂度为 O(1)。"),
        ("sort", "排序与双指针", CPP + "cpp/algorithm/sort.html", "用 std::sort(a, a + n) 排序数组 a 时，参与排序的是哪个下标范围？",
         ["仅下标 n", "从 1 到 n（含）", "从 0 到 n-1（含）", "从 0 到 n（含）"], 2, "标准库区间采用左闭右开 [first, last)，a+n 仅作为结束位置。"),
        ("stack", "栈与队列", CPP + "cpp/container/queue.html", "队列依次入队 4、6、9，出队一次后，队首是谁？",
         ["6", "4", "9", "队列为空"], 0, "队列先进先出，首先移除最早进入的 4，随后 6 成为队首。"),
        ("dp", "动态规划", HANDBOOK, "计算 dp[i] 时只用到 dp[i-1] 和 dp[i-2]，并且最终只需要 dp[n]。可以将额外空间降到多少？",
         ["O(n²)", "O(n)", "O(log n)", "O(1)"], 3, "从小到大更新时，用两个变量滚动保存前两项即可。"),
    ],
}

# id, title, topic, level, source, parameters, prompt, starter, test cases
CODING = {
    "python": [
        ("count-positive", "统计正数", "数组遍历", 1, PYTHON + "tutorial/controlflow.html", "nums[]",
         "返回 nums 中严格大于 0 的元素数量，空列表返回 0。",
         "def solve(nums):\n    count = 0\n    for value in nums:\n        # 补全判断和计数\n        pass\n    return count\n",
         [([[-2, 0, 5, 3]], 2), ([[]], 0), ([[-3, 0, -2]], 0), ([[4, 4, 1]], 3)]),
        ("binary-completion", "补全二分查找", "二分查找", 2, PYTHON + "library/bisect.html", "nums[],target",
         "nums 严格递增，返回 target 的下标。找不到时返回 -1。",
         "def solve(nums, target):\n    left, right = 0, len(nums) - 1\n    while left <= right:\n        mid = (left + right) // 2\n        if nums[mid] == target:\n            return mid\n        # 更新区间，完成后移除 break\n        break\n    return -1\n",
         [([[1, 3, 5, 7], 7], 3), ([[-5, -1, 3], -5], 0), ([[1, 4, 8], 8], 2), ([[1, 4, 8], 2], -1), ([[], 3], -1)]),
        ("fib-completion", "斐波那契数补全", "动态规划", 2, HANDBOOK, "n",
         "F(0)=0，F(1)=1，F(n)=F(n-1)+F(n-2)。补全循环，返回 F(n)，0 <= n <= 30。",
         "def solve(n):\n    a, b = 0, 1\n    for i in range(n):\n        # 用前两项更新 a 和 b\n        pass\n    return a\n",
         [([7], 13), ([0], 0), ([1], 1), ([2], 1), ([30], 832040)]),
    ],
    "cpp": [
        ("sum-negatives", "累加负数", "数组遍历", 1, CPP + "c/language/for.html", "a[]",
         "返回数组 a 中所有严格小于 0 的元素之和，a_len 是数组长度。数组为空时返回 0。",
         "long long solve(int a[], int a_len) {\n    long long total = 0;\n    for (int i = 0; i < a_len; ++i) {\n        // 补全条件与累加\n    }\n    return total;\n}\n",
         [([[-2, 5, -4, 0]], -6), ([[]], 0), ([[0, 3, 8]], 0), ([[-9]], -9), ([[4, -7, -2]], -9)]),
        ("insertion-completion", "补全插入位置查找", "二分查找", 2, CPP + "cpp/algorithm/lower_bound.html", "a[],x",
         "a 非递减。返回第一个 >= x 的下标，所有元素都小于 x 时返回 a_len。",
         "long long solve(int a[], int a_len, int x) {\n    int left = 0, right = a_len;\n    while (left < right) {\n        int mid = left + (right - left) / 2;\n        // 补全半开区间的更新，完成后移除 break\n        break;\n    }\n    return left;\n}\n",
         [([[1, 3, 3, 9], 3], 1), ([[1, 3, 3, 9], 10], 4), ([[2, 6], 1], 0), ([[], 2], 0), ([[-4, 0, 6], -1], 1)]),
        ("stairs-completion", "补全台阶计数", "动态规划", 2, HANDBOOK, "n",
         "从第 0 级出发，每步走 1 或 2 级。求到第 n 级的方案数，0 <= n <= 30，约定停在第 0 级算 1 种。",
         "long long solve(int n) {\n    long long prev = 1, curr = 1;\n    for (int i = 2; i <= n; ++i) {\n        // 用前两个状态更新 prev 和 curr\n    }\n    return curr;\n}\n",
         [([5], 8), ([0], 1), ([1], 1), ([2], 2), ([30], 1346269)]),
    ],
}
