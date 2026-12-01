import random
from typing import Literal

from pydantic import BaseModel


COURSE = "数据结构"
MODULES = (
    "基本概念与复杂度", "线性表", "栈和队列", "串、数组和广义表", "树、二叉树和堆",
    "图", "查找与散列", "内部排序", "外部排序",
)
TREE = "树、二叉树和堆"
NETWORK = "计算机网络"
TCP = "TCP"
TCP_SOURCE = "https://beta.computer-networking.info/syllabus/default/protocols/tcp.html"


class Question(BaseModel):
    id: str
    family: str
    module: str
    skill: str
    difficulty: Literal["基础", "应用"]
    kind: Literal["single", "boolean", "sequence", "integer", "short"]
    prompt: str
    options: tuple[str, ...] = ()
    answer: str
    explanation: str
    hint: str
    error: str
    version: str = "1"
    rubric: tuple[str, ...] = ()
    source_url: str | None = None
    generated: bool = False

    @property
    def points(self) -> int:
        return len(self.rubric) if self.kind == "short" else 1


def choice(family: str, module: str, skill: str, prompt: str, options: tuple[str, ...],
           correct: int, explanation: str, hint: str, *, applied: bool = False) -> Question:
    return Question(id=family, family=family, module=module, skill=skill, difficulty="应用" if applied else "基础",
                    kind="boolean" if options == ("正确", "错误") else "single", prompt=prompt, options=options,
                    answer=str(correct), explanation=explanation, hint=hint, error=f"需巩固{skill}")


BANK = (
    choice("loop-bound", MODULES[0], "时间复杂度", "外层循环执行 n 次，内层每次固定执行 3 次，时间复杂度是什么？",
           ("O(1)", "O(n)", "O(n²)"), 1, "基本操作执行 3n 次，忽略常数因子后为 O(n)。", "先数基本操作一共执行多少次。"),
    choice("doubling", MODULES[0], "时间复杂度", "变量从 1 开始，每次乘 2，首次达到或超过 n 时停止。迭代次数的数量级是？",
           ("Θ(n)", "Θ(n²)", "Θ(log n)"), 2, "执行 k 次后为 2 的 k 次方，因此 k 约为 log₂ n。", "写出执行 k 次后的变量值。", applied=True),
    choice("array-index", MODULES[1], "顺序表", "顺序表元素等长，已给出下标。访问该元素通常需要多少时间？",
           ("O(n)", "O(1)", "O(log n)"), 1, "从起始地址和元素长度可以直接计算该下标的地址。", "考虑能否直接算出对应的存储地址。"),
    choice("linked-insert", MODULES[1], "链表", "已获得单链表某节点的引用，在其后插入一个新节点需要遍历剩余节点。",
           ("正确", "错误"), 1, "令新节点指向原后继，再让当前节点指向新节点即可。", "画出修改前后的两个后继指针。", applied=True),
    choice("stack-pop", MODULES[2], "栈", "依次把 A、B、C 压入空栈，再弹出两次。第二次弹出的是？",
           ("A", "C", "B"), 2, "栈后进先出，前两次分别弹出 C、B。", "画出栈顶在每一步的位置。", applied=True),
    choice("queue-order", MODULES[2], "队列", "空队列依次入队 A、B，出队一次后再入队 C。此时队首是谁？",
           ("B", "A", "C"), 0, "第一次出队移走 A，C 排在 B 后面。", "队列从哪端取最早到达的元素？", applied=True),
    choice("string-length", MODULES[3], "串匹配", "在长度为 5 的串中查找长度为 3 的连续模式。合法的起始位置共有几个？",
           ("2", "3", "5"), 1, "从 0 开始的有效位置为 0、1、2，最后一个位置仍能容纳三个元素。", "从最后一个元素倒推起点。"),
    choice("array-row", MODULES[3], "数组存储", "按行优先存储的 3×4 数组，行列从 0 编号。第 2 行第 1 列前面共有多少个元素？",
           ("6", "8", "9"), 2, "前两行有 8 个元素，本行还有 1 个在目标之前。", "先统计已经完整跨过的行。", applied=True),
    choice("tree-child-count", TREE, "二叉树性质", "二叉树的每个非叶节点一定恰好有两个孩子。",
           ("正确", "错误"), 1, "二叉树节点最多两个孩子，也允许只有一个左孩子或右孩子。", "考虑只有根和一个子节点的树。"),
    choice("tree-level", TREE, "二叉树性质", "根在第 1 层，二叉树第 4 层最多有几个节点？",
           ("4", "8", "16"), 1, "每层最多是上层的两倍，第 4 层上限是 2³。", "从根所在层逐层数到第 4 层。", applied=True),
    choice("pre-root", TREE, "前序遍历", "同一棵非空二叉树的前序遍历中，第一个节点一定是什么？",
           ("最左叶节点", "树根", "最深节点"), 1, "前序按根、左子树、右子树访问，所以第一项是根。", "先写出前序的三步访问规则。"),
    choice("in-order-bst", TREE, "中序遍历", "键值互不相同的二叉搜索树，中序遍历的键值按什么顺序出现？",
           ("升序", "降序", "按层级"), 0, "左子树键值较小，中序先左后根再右，递归得到升序。", "将左小右大的性质代入中序规则。", applied=True),
    choice("post-root", TREE, "后序遍历", "后序遍历里，树根会在它的所有后代之后被访问。",
           ("正确", "错误"), 0, "后序先访问两个子树，最后访问根节点。", "注意访问节点与进入该节点的区别。"),
    choice("rebuild-root", TREE, "遍历重建", "前序为 A B D C，中序为 D B A C。根 A 的左子树共有几个节点？",
           ("1", "2", "3"), 1, "前序首项 A 是根。中序中 A 左侧的 D、B 都在左子树。", "先用前序找根，再在中序中切分。", applied=True),
    choice("heap-parent", TREE, "堆", "最大堆的堆顶一定是堆中最大的键。",
           ("正确", "错误"), 0, "每个父节点键值都不小于孩子，顺着任意节点到根的路径即可比较。", "沿父指针向上比较。"),
    choice("graph-bfs", MODULES[5], "图遍历", "无权图中要按距起点的边数从少到多访问可达节点，应优先使用什么？",
           ("栈式深度优先", "广度优先", "堆排序"), 1, "广度优先逐层访问，首次发现节点时得到最少边数。", "想一想哪种方法先访问完同一层。"),
    choice("graph-edge", MODULES[5], "图的表示", "无自环的无向简单图有 4 个顶点，最多有多少条边？",
           ("4", "12", "6"), 2, "任意两个不同顶点可以构成一条边，组合数 C(4,2) 为 6。", "A—B 和 B—A 是同一条边。", applied=True),
    choice("binary-prerequisite", MODULES[6], "二分查找", "传统二分查找要求待查序列按比较规则有序。",
           ("正确", "错误"), 0, "二分查找依赖有序性来排除一半区域。", "比较中间元素之后，凭什么丢掉一半？"),
    choice("hash-collision", MODULES[6], "散列", "两个不同键计算出相同散列地址，称为什么？",
           ("冲突", "有序", "命中缓存"), 0, "不同键映射到同一散列位置称为散列冲突。", "考虑映射是多对一的时候。"),
    choice("sort-stability", MODULES[7], "排序稳定性", "稳定排序会保留相同排序键的记录在输入中的相对顺序。",
           ("正确", "错误"), 0, "稳定性以相等键记录的相对先后为准。", "给相同键的两条记录附上不同标签。"),
    choice("merge-runs", MODULES[7], "归并排序", "升序归并 [2, 8] 和 [1, 6]，取出 1 之后应比较哪两个值？",
           ("2 与 6", "8 与 6", "2 与 8"), 0, "取走右边的 1 后，两个未归并区间的首元素为 2 和 6。", "每次只移动刚取出元素的指针。", applied=True),
    choice("external-purpose", MODULES[8], "外部排序", "待排序数据远大于可用内存，通常先生成什么供之后多路归并？",
           ("随机排列", "有序归并段", "散列表"), 1, "分别将能装入内存的数据块排序并写回，产生有序归并段。", "先想怎样分块并得到可顺序读取的结果。"),
    choice("external-pass", MODULES[8], "多路归并", "对 8 个有序归并段进行 2 路归并。每轮将两段合并为一段，至少几轮只剩一段？",
           ("2", "4", "3"), 2, "段数历经 8→4→2→1，需要 3 轮。", "列出每轮归并后剩多少段。", applied=True),
)


def short_question(family: str, module: str, skill: str, prompt: str, answer: str,
                   rubric: tuple[str, ...], hint: str) -> Question:
    return Question(id=family, family=family, module=module, skill=skill, difficulty="应用", kind="short",
                    prompt=prompt, answer=answer, explanation="逐项对照评分点，检查结论和推导是否完整。",
                    hint=hint, error=f"补充{skill}的关键推导", rubric=rubric)


SHORT_BANK = (
    short_question("reason-loop", MODULES[0], "时间复杂度",
                   "某程序将 n 个元素逐一读入。每读一个元素，就和此前读入的所有元素各比较一次。写出总比较次数，说明并推导时间复杂度。",
                   "第 i 个元素要比较 i−1 次。总比较次数为 0+1+…+(n−1)=n(n−1)/2，比较时间复杂度为 Θ(n²)。",
                   ("第 i 个元素与 i−1 个元素比较", "列出正确的求和式或 n(n−1)/2", "从求和式推出 Θ(n²) 或明确等价的紧确界"),
                   "分别数第一个、第二个和最后一个元素读入时要比较几次。"),
    short_question("reason-list", MODULES[1], "链表",
                   "在单链表中，已持有节点 p 的引用，现在要删除 p 的后继。说明怎样修改指针，以及 p 已是尾节点时应怎样处理。",
                   "先检查 p.next。若为空则没有可删除节点，返回失败或保持不变。否则记 q=p.next，再置 p.next=q.next，需要手动管理内存时释放 q。",
                   ("检查 p.next 为空并说明此时无需删除", "将 p.next 改为原后继 q 的下一个节点", "说明修改后其余链表仍可达，或正确处置被移除的节点"),
                   "先保留待删节点的引用，再考虑它前后两个节点的连接。"),
    short_question("reason-queue", MODULES[2], "队列",
                   "快递按到达顺序处理，紧急件仍须排在已入队的件后。说明应使用哪种结构、加入和取出分别发生在哪一端，并举一个含三件快递的操作例子。",
                   "用先进先出的队列，从队尾入队、队首出队。A、B 依次到达，处理 A 后 C 到达，此后依次处理 B、C。",
                   ("指出使用队列并说明先进先出", "说明队尾入队、队首出队", "给出至少三件快递且进出顺序正确的例子"),
                   "想想新到达的件和等待时间最长的件分别处于哪一端。"),
    short_question("reason-array", MODULES[3], "数组存储",
                   "一个每行有 C 个元素的二维数组按行优先连续存储，行列从 0 开始。推导 (r,c) 的线性下标，并说明 C 为什么出现在公式里。",
                   "先跨过 r 个完整行，每行有 C 个元素，再在当前行移动 c 个位置，因此线性下标为 r×C+c。",
                   ("指出目标前已经跨过 r 个完整行", "说明每行长度为 C，已跨过 r×C 个元素", "得到 r×C+c 且与从 0 编号一致"),
                   "将目标前的元素拆成若干完整行和目标所在行的前缀。"),
    short_question("reason-tree-rebuild", TREE, "遍历重建",
                   "互异节点的二叉树前序为 A B D C E，中序为 D B A E C。写出各条父子关系，说明你怎样确定根和左右子树。",
                   "前序首项 A 是根。中序中 A 左侧为 D B，右侧为 E C。结合前序，B 是左子树根且 D 是其左孩子，C 是右子树根且 E 是其左孩子。A 的左孩子是 B，右孩子是 C。",
                   ("从前序首项确定根 A", "用中序中 A 的位置正确划分左右子树", "正确给出 A 的左右孩子及 B、C 的左孩子"),
                   "先从前序找根，再到中序定位根，分割左右两段。"),
    short_question("reason-bfs", MODULES[5], "图遍历",
                   "解释为什么无权图中广度优先搜索首次发现一个顶点时，得到的是从起点到它的最少边数。说明队列在其中的作用。",
                   "队列按先进先出处理。距起点 d 条边的顶点在距起点 d+1 条边的顶点之前出队；每次发现新顶点，其距离是当前顶点的距离加一。若存在更短路径，较早一层本应已经发现这个顶点。",
                   ("说明队列先进先出", "说明按距离逐层发现且邻接扩展使距离加一", "解释更短路径会更早发现该顶点"),
                   "设当前出队顶点距起点 d 条边，区分已发现和未发现的邻居。"),
    short_question("reason-binary-search", MODULES[6], "二分查找",
                   "对升序数组做二分查找时，若中间值小于目标值，应怎样改搜索区间？说明依据，并指出循环何时终止。",
                   "若 a[mid] 小于目标，则下标不超过 mid 的元素都小于目标，下一轮取闭区间 [mid+1,right]。若命中则返回该位置，若 left>right 则目标不存在。",
                   ("将左边界更新为 mid+1 或给出等价的区间更新", "根据升序性排除中间位置及其左侧", "说明命中时结束及候选区间为空时失败"),
                   "比较中间位置左边的每个元素和目标值。"),
    short_question("reason-stable-merge", MODULES[7], "归并排序",
                   "解释怎样让归并排序保持稳定性。请说明两个有序段的当前元素键值相等时应先取哪个，并举一个带标签的例子。",
                   "相等时先取左段元素，因为左段原本在右段之前。若左段有 5A，右段有 5B，归并后应保留 5A 在 5B 前。",
                   ("相等时先取左段元素", "说明左段的同键元素在原序列中更早", "带标签例子正确保留同键元素的先后顺序"),
                   "给同键元素附上身份标签，并追踪它们原本的先后。"),
    short_question("reason-external-sort", MODULES[8], "外部排序",
                   "一份文件远大于内存。说明怎样分成有序段并最终得到一个有序文件，以及归并阶段为什么只需保留各段的一部分数据在内存中。",
                   "每次读入可容纳的一块数据，内存排序后写出一个有序段。再从多个有序段头部比较，输出当前最小值并推进对应段。每段只保留当前读取缓冲，需要时顺序补读，直至合成完整文件。",
                   ("分块读入、分别排序并写出有序段", "描述跨有序段按当前最小元素归并的过程", "说明各有序段顺序读入，当前只需保留段头或读缓冲"),
                   "先让每个小块内部有序，再考虑不同有序段如何一起推进。"),
)


def integer_question(family: str, module: str, skill: str, prompt: str, answer: int,
                     explanation: str, hint: str, *, applied: bool = True) -> Question:
    return Question(id=family, family=family, module=module, skill=skill, kind="integer",
                    difficulty="应用" if applied else "基础", prompt=prompt, answer=str(answer),
                    explanation=explanation, hint=hint, error=f"需巩固{skill}")


TCP_BANK = (
    choice("tcp-handshake-ack", TCP, "三次握手", "客户端 SYN 的序列号是 100。服务器同意建立连接，它的 SYN+ACK 中确认号应是多少？",
           ("100", "101", "102"), 1, "SYN 占用一个序列号，服务器确认客户端接下来可从 101 发送。",
           "确认号表示期望收到的下一个序列号。", applied=True),
    choice("tcp-connection-is-byte-stream", TCP, "TCP 字节流", "发送方连续调用两次写入，接收方每次读取必然对应一次写入。",
           ("正确", "错误"), 1, "TCP 提供字节流，应用需要自行定义消息边界。", "考虑一次读取收到前两次写入的数据会不会违反 TCP 的语义。"),
    choice("tcp-cumulative-ack", TCP, "累计确认", "接收端连续收到字节 500 至 699（含端点）。接下来期望收到哪个字节？",
           ("699", "700", "701"), 1, "累计确认号指向第一个尚未按序收到的字节，即 700。", "确认号是下一字节的位置。"),
    choice("tcp-duplicate-data", TCP, "超时重传", "接收端已经把一段数据按序交付，但 ACK 在路上丢失。发送端超时并重传该段。接收端应该怎样处理？",
           ("再次交付数据", "丢弃重复数据并返回当前累计 ACK", "立即关闭连接"), 1,
           "接收端用序列号识别已收到的数据，避免重复交给应用，并重发确认。", "先判断这些序列号是否已经交付。", applied=True),
    choice("tcp-window-purpose", TCP, "流量与拥塞控制", "TCP 接收窗口主要反映什么？",
           ("接收方还能接收多少数据", "网络拥塞程度", "连接已经传输了多少字节"), 0,
           "接收窗口用于避免撑满接收方的缓冲区。拥塞窗口用于调节发送方对网络的负载。", "这个窗口由哪一端通告？"),
    choice("tcp-fin-ack", TCP, "连接释放", "一端发送 FIN 后，在收到对方的 FIN 前，仍可接收对方发送的数据。",
           ("正确", "错误"), 0, "FIN 关闭本端的发送方向。另一方向可以单独保持打开。", "TCP 的两个数据方向可以分别关闭。"),
    integer_question("tcp-sequence-after-payload", TCP, "累计确认", "TCP 报文段从序列号 1200 开始，含 350 字节数据，没有 SYN 或 FIN。接收端按序接收，下一确认号是多少？",
                     1550, "下一确认号是起始序列号加长度，即 1200 + 350 = 1550。", "算出这段数据之后的第一个序列号。"),
    integer_question("tcp-out-of-order-gap", TCP, "累计确认", "接收端接下来期望序列号 1000，但先收到从 1200 开始的报文段。缺失数据未补齐且暂不考虑 SACK 时，累计确认号应是多少？",
                     1000, "乱序数据不会推进累计确认，确认号仍指向第一个缺失的字节 1000。", "累计 ACK 只确认连续的字节。"),
)


TCP_SHORT_BANK = (
    short_question("tcp-explain-handshake", TCP, "三次握手",
                   "以客户端初始序列号 x、服务端初始序列号 y 为例，写出 TCP 三次握手各报文的方向及确认号，并解释为什么第三次确认有用。",
                   "客户端发 SYN(seq=x)。服务端回 SYN+ACK(seq=y, ack=x+1)。客户端回 ACK(seq=x+1, ack=y+1)，使服务端知道客户端已收到其 SYN。",
                   ("正确写出客户端 SYN 及服务端 SYN+ACK 的方向和 ack=x+1",
                    "正确写出第三次由客户端发 ACK 且 ack=y+1", "说明第三次让服务端确认其 SYN 被客户端收到"),
                   "分别指出每一端首次发送 SYN 的位置，以及对方如何确认它。"),
    short_question("tcp-explain-window", TCP, "流量与拥塞控制",
                   "区分 TCP 接收窗口和拥塞窗口，并说明当接收窗口是 6000 字节、拥塞窗口是 4000 字节时，未确认数据的上限是多少。",
                   "接收窗口限制对端缓冲压力，拥塞窗口限制网络中在途数据。可用窗口由两者较小值决定，上限为 4000 字节。",
                   ("说明接收窗口反映接收方的可用缓冲能力", "说明拥塞窗口用于控制对网络的负载", "取两窗口较小值 4000 字节"),
                   "发送数据时需要同时满足接收端和网络的约束。"),
)


def numeric_questions(rng: random.Random) -> tuple[Question, ...]:
    outer = rng.randint(5, 14)
    total = outer * (outer + 1) // 2
    rows, columns = rng.randint(3, 6), rng.randint(4, 8)
    position = rng.randrange(columns, rows * columns)
    vertices, degree = rng.choice((6, 8, 10)), rng.choice((2, 3, 4))
    edges = vertices * degree // 2
    passes = rng.randint(2, 5)
    runs = 2 ** passes
    blocks = rng.randint(16, 32)
    length, insertion = rng.randint(7, 14), rng.randint(1, 5)
    pushed, popped = rng.randint(5, 9), rng.randint(2, 4)
    first_run, second_run = rng.randint(3, 6), rng.randint(7, 11)
    return (
        integer_question("nested-operation-count", MODULES[0], "时间复杂度",
                         f"外层变量 i 依次取 1 至 {outer}，内层在第 i 轮执行 i 次基本操作。基本操作一共执行多少次？",
                         total, f"操作次数是 1 + 2 + … + {outer}，等于 {outer} × {outer + 1} ÷ 2 = {total}。",
                         "把每一轮的操作次数列成一个数列。"),
        integer_question("array-list-insertion-shifts", MODULES[1], "顺序表",
                         f"长度为 {length} 的顺序表下标从 0 开始。在下标 {insertion} 处插入一项，需要向后移动多少个原有元素？",
                         length - insertion, f"原下标 {insertion} 到 {length - 1} 的元素都要移动，共 {length - insertion} 个。",
                         "从插入位置数到现有表尾，两端都要算。"),
        integer_question("stack-size-after-operations", MODULES[2], "栈",
                         f"空栈连续压入 {pushed} 个元素，然后弹出 {popped} 个，再压入 1 个。此时栈中还有几个元素？",
                         pushed - popped + 1, f"每次压入使数量加一，弹出使数量减一，得到 {pushed} − {popped} + 1。",
                         "记录每组操作结束后的元素总数。", applied=False),
        integer_question("array-row-offset", MODULES[3], "数组存储",
                         f"一个 {rows}×{columns} 的数组按行优先存储，下标和行列号都从 0 开始。线性下标 {position} 对应第几列？",
                         position % columns, f"每行有 {columns} 个元素，线性下标 {position} 除以 {columns} 的余数就是列号。",
                         "先从目标下标中扣除已经跨过的完整行。"),
        integer_question("graph-degree-edge-count", MODULES[5], "图的表示",
                         f"一个无向简单图有 {vertices} 个顶点，每个顶点的度都是 {degree}。这个图共有几条边？",
                         edges, f"每条边贡献两次度数，所以边数为 {vertices} × {degree} ÷ 2 = {edges}。",
                         "把所有顶点的度相加时，一条边会被计算几次？"),
        integer_question("binary-lookup-steps", MODULES[6], "二分查找",
                         f"有序表含 {runs - 1} 个元素。每轮二分查找先比较中间元素，命中立即结束。成功查找最坏需要比较几次？",
                         passes, f"每次未命中后，保留的候选规模至多减半。从 {runs - 1} 个元素到 1 个，最坏要比较 {passes} 次。",
                         "逐轮写出候选元素的个数，最后一个也需要比较。"),
        integer_question("merge-copy-count", MODULES[7], "归并排序",
                         f"两个有序段分别有 {first_run} 个和 {second_run} 个元素。归并到空的结果数组，每个元素写入一次。总共写入多少次？",
                         first_run + second_run, f"所有元素都会进入结果，写入 {first_run} + {second_run} = {first_run + second_run} 次。",
                         "一段耗尽后，另一段剩余的元素也要写入。", applied=False),
        integer_question("merge-block-transfers", MODULES[8], "多路归并",
                         f"外部归并共进行 {passes} 轮，每轮各读入、写出 {blocks} 个数据块。不计初始分段，共发生多少次块读写？",
                         2 * blocks * passes, f"每轮有 {blocks} 次块读取和 {blocks} 次块写入，共 {passes} × 2 × {blocks} 次。",
                         "把一轮的读取次数和写入次数都算进去。"),
    )


def traversal_questions(rng: random.Random) -> list[Question]:
    labels = rng.sample(list("ABCDEFGHJKLMNPQRSTUVWXYZ"), 5)
    root, left, right, child, last = labels
    children = {root: (left, right), left: (child, None), right: (None, last)}

    def walk(node: str | None, order: str) -> list[str]:
        if node is None:
            return []
        a, b = children.get(node, (None, None))
        parts = {"根": [node], "左": walk(a, order), "右": walk(b, order)}
        return [label for step in order for label in parts[step]]

    result = []
    tree = f"根是 {root}，其左右孩子分别是 {left}、{right}。{left} 只有左孩子 {child}，{right} 只有右孩子 {last}。"
    for key, skill, order in (("pre", "前序遍历", "根左右"), ("in", "中序遍历", "左根右"), ("post", "后序遍历", "左右根")):
        answer = " ".join(walk(root, order))
        result.append(Question(id=f"{key}-tree-{''.join(labels)}", family=f"{key}-tree", module=TREE, skill=skill,
                               difficulty="应用", kind="sequence", prompt=tree + f"请用空格分隔节点，写出{skill}序列。",
                               answer=answer, explanation=f"访问顺序为{'→'.join(order)}，递归处理子树得到 {answer}。",
                               hint="先写出这种遍历访问根和两个子树的顺序，并对子树重复同样的过程。",
                               error=f"{skill}访问顺序需复习"))
    return result
