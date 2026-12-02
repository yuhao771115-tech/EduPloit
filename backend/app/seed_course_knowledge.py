"""Import selected chapters of openly licensed course materials."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from json import JSONDecoder, dumps
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from uuid import NAMESPACE_URL, uuid5

import httpx
from lxml import html
from sqlalchemy import text

from app.database import get_engine


ROOT = Path(__file__).resolve().parents[2]
STORAGE = ROOT / ".tools" / "knowledge-sources"
CC_BY = "https://creativecommons.org/licenses/by/4.0/"
CC_BY_SA = "https://creativecommons.org/licenses/by-sa/3.0/"
ODS = "https://opendatastructures.org/ods-java/"
OPEN_DSA = "https://opendsa-server.cs.vt.edu/OpenDSA/StandaloneModules/20231208151338/html/"
CPU = "https://alg.manifoldapp.org/read/computer-organization/section/"
NET = "https://beta.computer-networking.info/syllabus/default/"
SYSTEMS_APPROACH = "https://book.systemsapproach.org/"
OS = "https://github.com/Max-Hailperin/Operating-Systems-and-Middleware--Supporting-Controlled-Interaction"
OS_RAW = OS.replace("github.com", "raw.githubusercontent.com") + "/master/"
DB = "https://opentextbc.ca/dbdesign01/"
DB_MIRROR = ("https://openlibrary-repo.ecampusontario.ca/jspui/bitstream/123456789/247/13/"
             "Database-Design-2nd-Edition-1540829552.html")
PG = "https://www.postgresql.org/docs/17/"
MAX_SOURCE_BYTES = 5 * 1024 * 1024
CHUNK_SIZE = 1800


@dataclass(frozen=True)
class Course:
    slug: str
    name: str
    aliases: tuple[str, ...]


@dataclass(frozen=True)
class Book:
    course: Course
    title: str
    authors: str
    edition: str
    license: str
    home: str
    layout: str
    attribution: str = ""


@dataclass(frozen=True)
class Source:
    key: str
    book: Book
    topic: str
    url: str
    usage: str = "reference"
    chapter_title: str = ""
    attribution: str = ""
    section_number: str = ""
    section_topics: tuple[tuple[str, str], ...] = ()

    @property
    def citation(self) -> str:
        return f"{OS}/blob/master/{self.url.rsplit('/', 1)[-1]}" if self.book.layout == "latex" else self.url


DATA = Course("data-structures", "数据结构", ("数据结构与算法", "Data Structures"))
ARCH = Course("computer-organization", "计算机组成原理", ("计组", "计算机组成", "Computer Organization"))
NETWORK = Course("computer-networks", "计算机网络", ("计网", "网络原理", "Computer Networks"))
OPERATING = Course("operating-systems", "操作系统", ("OS", "Operating Systems"))
DATABASE = Course("database-systems", "数据库系统", ("数据库", "数据库原理", "Database Systems"))

DATA_BOOK = Book(DATA, "Open Data Structures", "Pat Morin", "Java edition",
                 "https://creativecommons.org/licenses/by/2.5/ca/", "https://opendatastructures.org/", "ods")
OPEN_DSA_BOOK = Book(DATA, "OpenDSA", "Ville Karavirta, Clifford A. Shaffer and contributors", "Stand-alone Modules",
                     "https://opendsa-server.cs.vt.edu/home/license", OPEN_DSA + "index.html", "opendsa",
                     "OpenDSA content copyright © 2011–2025 Ville Karavirta and Clifford A. Shaffer.")
ARCH_BOOK = Book(ARCH, "Computer Organization", "Suk Jin Lee", "OpenALG edition", CC_BY,
                 "https://alg.manifoldapp.org/projects/computer-organization", "manifold")
NETWORK_BOOK = Book(NETWORK, "Computer Networking: Principles, Protocols and Practice", "Olivier Bonaventure and contributors",
                    "3rd edition", CC_BY_SA, "https://github.com/cnp3/ebook", "sphinx")
SYSTEMS_APPROACH_BOOK = Book(NETWORK, "Computer Networks: A Systems Approach", "Larry Peterson and Bruce Davie",
                             "6th edition", CC_BY, SYSTEMS_APPROACH, "sphinx")
OS_BOOK = Book(OPERATING, "Operating Systems and Middleware: Supporting Controlled Interaction", "Max Hailperin",
               "Revised Edition 1.3.1 source tree", CC_BY_SA, OS, "latex")
DB_BOOK = Book(DATABASE, "Database Design", "Adrienne Watt and Nelson Eng", "2nd edition", CC_BY, DB, "pressbooks")
PG_BOOK = Book(DATABASE, "PostgreSQL Documentation", "PostgreSQL Global Development Group", "17",
               "https://www.postgresql.org/about/licence/", PG, "postgres")

SOURCES = (
    Source("ods-asymptotic-notation", DATA_BOOK, "时间复杂度", ODS + "1_3_Mathematical_Background.html",
           section_number="1.3.3"),
    Source("ods-array-list", DATA_BOOK, "顺序表与动态数组", ODS + "2_1_ArrayStack_Fast_Stack_O.html"),
    Source("ods-stack-queue-interfaces", DATA_BOOK, "栈和队列", ODS + "1_2_Interfaces.html", section_number="1.2.1"),
    Source("ods-linked-list", DATA_BOOK, "单链表", ODS + "3_1_SLList_Singly_Linked_Li.html"),
    Source("ods-array-queue", DATA_BOOK, "循环队列", ODS + "2_3_ArrayQueue_Array_Based_.html"),
    Source("opendsa-string-kmp", OPEN_DSA_BOOK, "串匹配与KMP", OPEN_DSA + "StringSearchKMP.html"),
    Source("opendsa-multidimensional-arrays", OPEN_DSA_BOOK, "二维数组与矩阵遍历",
           "https://opendsa-server.cs.vt.edu/ODSA/Books/Catalog/html/MultiDimensionalArrays.html"),
    Source("ods-binary-trees", DATA_BOOK, "二叉树基本性质", ODS + "6_Binary_Trees.html"),
    Source("ods-traversal", DATA_BOOK, "二叉树遍历", ODS + "6_1_BinaryTree_Basic_Binary.html"),
    Source("ods-bst", DATA_BOOK, "二叉搜索树", ODS + "6_2_BinarySearchTree_Unbala.html"),
    Source("ods-tree-exercises", DATA_BOOK, "二叉树习题", ODS + "6_3_Discussion_Exercises.html", "practice_reference"),
    Source("ods-binary-heap", DATA_BOOK, "二叉堆与优先队列", ODS + "10_1_BinaryHeap_Implicit_Bi.html"),
    Source("ods-graph-matrix", DATA_BOOK, "图的表示", ODS + "12_1_AdjacencyMatrix_Repres.html"),
    Source("ods-graph-traversal", DATA_BOOK, "图遍历", ODS + "12_3_Graph_Traversal.html"),
    Source("opendsa-sorted-search", OPEN_DSA_BOOK, "二分查找", OPEN_DSA + "SortedSearch.html"),
    Source("ods-chained-hash", DATA_BOOK, "散列与冲突处理", ODS + "5_1_ChainedHashTable_Hashin.html"),
    Source("ods-comparison-sorts", DATA_BOOK, "内部排序", ODS + "11_1_Comparison_Based_Sorti.html"),
    Source("opendsa-external-sort", OPEN_DSA_BOOK, "外部排序与多路归并", OPEN_DSA + "ExternalSort.html"),
    Source("arch-combinational-logic", ARCH_BOOK, "组合逻辑电路", CPU + "1f8a4276-1089-4609-a9b2-dda1228b7483"),
    Source("arch-number-formats", ARCH_BOOK, "二进制数与补码", CPU + "8fced466-2b5f-402c-a22d-9b2572e39cf3",
           section_topics=(("Signed Fixed-Point Numbers", "补码与有符号数"),)),
    Source("arch-arithmetic", ARCH_BOOK, "定点运算与浮点数", CPU + "cfffaeb6-c576-4d39-a86e-39ffa0969b70"),
    Source("arch-sequential-logic", ARCH_BOOK, "时序逻辑电路", CPU + "7e3b01c3-f7a7-42d3-8f9f-c7f45199c5e6"),
    Source("arch-cpu", ARCH_BOOK, "CPU 组成", CPU + "48e7b9c1-8945-4c04-a054-a345aa8a64cf"),
    Source("arch-isa", ARCH_BOOK, "指令集体系结构", CPU + "4516a2bb-8f71-4b3d-b3d0-6cbfaac8f981"),
    Source("arch-assembly", ARCH_BOOK, "汇编语言", CPU + "fdb2532d-ee12-4b51-be41-b7b02fb1274b"),
    Source("arch-pipeline", ARCH_BOOK, "指令流水线", CPU + "4e3aaa0a-6539-4d2b-a515-16e7efd99fc3"),
    Source("arch-memory", ARCH_BOOK, "存储层次与高速缓存", CPU + "3d477606-2c6e-4b2f-b6dc-6c5eb9afb56a",
           section_topics=(("12.2 Cache Memory", "高速缓存"), ("Direct Mapped Cache", "高速缓存的直接映射"),
                           ("N-Way Set Associative Cache", "组相联映射"), ("Full Associative Cache", "全相联映射"))),
    Source("arch-virtual-memory", ARCH_BOOK, "虚拟存储与地址转换", CPU + "999f016c-f006-4fad-9e60-831fac907165",
           section_topics=(("Translation Lookaside Buffer (TLB)", "快表与TLB"),)),
    Source("net-layering", SYSTEMS_APPROACH_BOOK, "计算机网络分层", SYSTEMS_APPROACH + "foundation/architecture.html"),
    Source("net-error-detection", SYSTEMS_APPROACH_BOOK, "差错检测与CRC", SYSTEMS_APPROACH + "direct/error.html"),
    Source("net-ethernet", NETWORK_BOOK, "以太网与交换机", NET + "protocols/ethernet.html"),
    Source("net-wifi", NETWORK_BOOK, "无线局域网与Wi-Fi", NET + "protocols/wifi.html"),
    Source("net-reliability", NETWORK_BOOK, "可靠传输", NET + "principles/reliability.html#reliable-data-transfer-on-top-of-an-imperfect-link"),
    Source("net-ipv4", SYSTEMS_APPROACH_BOOK, "IPv4", SYSTEMS_APPROACH + "internetworking/basic-ip.html",
           section_topics=(("3.3.5 Subnetting and Classless Addressing", "IPv4子网划分与子网掩码"),
                           ("Classless Addressing", "无类别域间路由与CIDR"),
                           ("3.3.6 Address Translation (ARP)", "ARP与地址解析"))),
    Source("net-ipv6", NETWORK_BOOK, "IPv6", NET + "protocols/ipv6.html"),
    Source("net-routing", NETWORK_BOOK, "域内路由与OSPF", NET + "protocols/routing.html"),
    Source("net-bgp", NETWORK_BOOK, "域间路由与BGP", NET + "protocols/bgp.html"),
    Source("net-udp", NETWORK_BOOK, "UDP", NET + "protocols/udp.html"),
    Source("net-tcp", NETWORK_BOOK, "TCP", NET + "protocols/tcp.html"),
    Source("net-congestion", NETWORK_BOOK, "拥塞控制", NET + "protocols/congestion.html"),
    Source("net-dns", NETWORK_BOOK, "DNS域名解析", NET + "protocols/dns.html"),
    Source("net-http", NETWORK_BOOK, "HTTP应用层协议", NET + "protocols/http.html"),
    Source("net-reliability-exercises", NETWORK_BOOK, "可靠传输习题", NET + "exercises/reliability.html", "practice_reference"),
    Source("net-tcp-exercises", NETWORK_BOOK, "TCP 习题", NET + "exercises/tcp.html", "practice_reference"),
    Source("net-ipv6-exercises", NETWORK_BOOK, "IPv6 习题", NET + "exercises/ipv6.html", "practice_reference"),
    Source("net-application-exercises", NETWORK_BOOK, "应用层习题", NET + "exercises/dns.html", "practice_reference"),
    Source("os-threads", OS_BOOK, "线程", OS_RAW + "threads.tex"),
    Source("os-scheduling", OS_BOOK, "CPU 调度", OS_RAW + "scheduling.tex"),
    Source("os-synchronization", OS_BOOK, "同步与互斥", OS_RAW + "synchronization.tex",
           section_topics=(("Mutexes and Monitors", "互斥锁与管程"), ("Semaphores", "信号量"),
                           ("Deadlock", "死锁"), ("The Deadlock Problem", "死锁问题"),
                           ("Deadlock Prevention Through Resource Ordering", "死锁预防"),
                           ("Immediate Deadlock Detection", "死锁检测"))),
    Source("os-virtual-memory", OS_BOOK, "虚拟内存", OS_RAW + "vm.tex",
           section_topics=(("Linear Page Tables", "分页机制与页表"), ("Multilevel Page Tables", "多级页表"),
                           ("Replacement Policy", "页面置换算法"))),
    Source("os-processes", OS_BOOK, "进程", OS_RAW + "processes.tex"),
    Source("os-persistent-storage", OS_BOOK, "文件系统与持久存储", OS_RAW + "persistence.tex"),
    Source("db-relational-model", DB_BOOK, "关系模型", DB + "chapter/chapter-7-the-relational-data-model/",
           chapter_title="Chapter 7 The Relational Data Model",
           attribution="Includes material adapted by BCcampus from Relational Design Theory by Nguyen Kim Anh (CC BY 3.0)."),
    Source("db-er-model", DB_BOOK, "ER模型与实体关系", DB + "chapter/chapter-8-entity-relationship-model/",
           chapter_title="Chapter 8 The Entity Relationship Data Model"),
    Source("db-integrity", DB_BOOK, "完整性约束与外键", DB + "chapter/chapter-9-integrity-rules-and-constraints/",
           chapter_title="Chapter 9 Integrity Rules and Constraints"),
    Source("db-er-design", DB_BOOK, "ER建模与ER图", DB + "chapter/chapter-10-er-modelling/",
           chapter_title="Chapter 10 ER Modelling"),
    Source("db-functional-dependencies", DB_BOOK, "函数依赖", DB + "chapter/chapter-11-functional-dependencies/",
           chapter_title="Chapter 11 Functional Dependencies"),
    Source("db-normalization", DB_BOOK, "规范化", DB + "chapter/chapter-12-normalization/",
           chapter_title="Chapter 12 Normalization",
           section_topics=(("First Normal Form (1NF)", "第一范式"), ("Second Normal Form (2NF)", "第二范式"),
                           ("Third Normal Form (3NF)", "第三范式"), ("Boyce-Codd Normal Form (BCNF)", "BCNF范式"))),
    Source("db-sql", DB_BOOK, "SQL 基础", DB + "chapter/sql-structured-query-language/",
           chapter_title="Chapter 15 SQL Structured Query Language"),
    Source("db-sql-dml", DB_BOOK, "SQL 查询与数据操作", DB + "chapter/chapter-sql-dml/",
           chapter_title="Chapter 16 SQL Data Manipulation Language"),
    Source("db-sql-lab", DB_BOOK, "SQL 实验及解答", DB + "back-matter/appendix-d-sql-lab-with-solution/",
           "training_review", "Appendix C SQL Lab with Solution"),
    Source("db-erd-exercises", DB_BOOK, "实体关系图习题", DB + "back-matter/appendix-b-erd-exercises/",
           "practice_reference", "Appendix B Sample ERD Exercises"),
    Source("pg-joins", PG_BOOK, "SQL表连接", PG + "tutorial-join.html"),
    Source("pg-index-types", PG_BOOK, "PostgreSQL 17 索引类型", PG + "indexes-types.html"),
    Source("pg-transactions", PG_BOOK, "事务基础与原子性", PG + "tutorial-transactions.html"),
    Source("pg-transaction-iso", PG_BOOK, "PostgreSQL 17 事务隔离", PG + "transaction-iso.html"),
    Source("pg-mvcc", PG_BOOK, "MVCC多版本并发控制", PG + "mvcc-intro.html"),
    Source("pg-locks", PG_BOOK, "显式锁与并发控制", PG + "explicit-locking.html"),
    Source("pg-wal", PG_BOOK, "WAL日志与数据库恢复", PG + "wal-intro.html"),
    Source("pg-explain", PG_BOOK, "查询计划与EXPLAIN", PG + "using-explain.html"),
)

BODY_PATH = {
    "ods": "//body",
    "opendsa": "//div[contains(concat(' ', normalize-space(@class), ' '), ' content ')]",
    "manifold": "//*[@id='manifold-text-section']",
    "sphinx": "//*[@role='main']//article | //main//article | //*[@role='main']",
    "postgres": "//*[@id='docContent']/div[contains(@class, 'sect1') or contains(@class, 'chapter')]",
}
HEADER = re.compile(r"h[1-6]")
SECTION = re.compile(r"^\\(?:chapter|section|subsection|subsubsection)\*?\{([^\n}]*)\}(?:\\label\{([^}]*)\})?\s*$", re.M)
PRACTICE = re.compile(r"\b(exercises?|review questions?|problem sets?|practice|projects?)\b|^problems?$", re.I)
SOLUTIONS = re.compile(r"\b(solutions?|answer key)\b|^answers?\b|\banswers?$", re.I)


def path_for(source: Source) -> Path:
    if source.chapter_title:
        return STORAGE / "database-design-2nd-edition.html"
    return STORAGE / (source.key + (".tex" if source.book.layout == "latex" else ".html"))


def download(item: tuple[Path, str]) -> None:
    path, url = item
    with httpx.stream("GET", url, follow_redirects=True, timeout=20) as response:
        response.raise_for_status()
        data = bytearray()
        for block in response.iter_bytes():
            data.extend(block)
            if len(data) > MAX_SOURCE_BYTES:
                raise ValueError(f"{path.name} exceeds the source size limit")
    if not data:
        raise ValueError(f"Empty response for {path.name}")
    temporary = path.with_suffix(".part")
    temporary.write_bytes(data)
    temporary.replace(path)


def usage_for(heading: str, usage: str) -> str:
    if usage == "training_review" or SOLUTIONS.search(heading):
        return "training_review"
    if usage == "practice_reference" or PRACTICE.search(heading):
        return "practice_reference"
    return "reference"


def split_text(value: str):
    rest = value.strip()
    while len(rest) > CHUNK_SIZE:
        prefix = rest[:CHUNK_SIZE]
        boundary = max(prefix.rfind("\n\n"), prefix.rfind("\n"), prefix.rfind(". ") + 1)
        cut = boundary if boundary >= CHUNK_SIZE // 2 else prefix.rfind(" ")
        if cut < CHUNK_SIZE // 2:
            cut = CHUNK_SIZE
        yield rest[:cut].strip()
        rest = rest[cut:].lstrip()
    if rest:
        yield rest


def manifold_body(tree: html.HtmlElement) -> list[html.HtmlElement]:
    state = next(iter(tree.xpath("//script[starts-with(text(), 'window.__INITIAL_STATE__=')]/text()")), "")
    match = re.search(r'"bodyJSON"\s*:\s*(?=\{)', state)
    if match is None:
        return []
    body, _ = JSONDecoder().raw_decode(state, match.end())

    def append(parent: html.HtmlElement, node: dict) -> None:
        if node.get("nodeType") == "text":
            content = node["content"]
            if len(parent):
                parent[-1].tail = (parent[-1].tail or "") + content
            else:
                parent.text = (parent.text or "") + content
        elif node.get("nodeType") == "element":
            attributes = node.get("attributes") or {}
            element = html.Element(node["tag"], attrib={
                name: attributes[name] for name in ("id", "name", "class", "alt") if isinstance(attributes.get(name), str)
            })
            parent.append(element)
            for child in node.get("children") or ():
                append(element, child)

    container = html.Element("div")
    append(container, body)
    return list(container)


def html_sections(source: Source, raw: bytes):
    tree = html.fromstring(raw, parser=html.HTMLParser(encoding="utf-8"))
    fragment = source.url.partition("#")[2]
    if source.chapter_title:
        heading = next((node for node in tree.xpath("//h1 | //h2") if " ".join(node.text_content().split()) == source.chapter_title), None)
        matches = [] if heading is None else heading.xpath("ancestor::*[contains(concat(' ', normalize-space(@class), ' '), ' chapter ') or "
                                                          "contains(concat(' ', normalize-space(@class), ' '), ' back-matter ')][1]")
    else:
        matches = tree.xpath("//*[@id=$id]", id=fragment) if fragment else tree.xpath(BODY_PATH[source.book.layout])
    if not matches and source.book.layout == "manifold":
        matches = manifold_body(tree)
    if not matches:
        raise ValueError(f"Missing chapter body in {source.key}")
    body = matches[-1]
    for element in body.xpath(".//script | .//style | .//nav | .//footer | .//form | .//button | "
                              ".//*[contains(concat(' ', normalize-space(@class), ' '), ' headerlink ') or "
                              "contains(concat(' ', normalize-space(@class), ' '), ' navigation ') or "
                              "contains(concat(' ', normalize-space(@class), ' '), ' listoffigures ') or "
                              "contains(concat(' ', normalize-space(@class), ' '), ' TOC ') or "
                              "contains(concat(' ', normalize-space(@class), ' '), ' id_link ') or @role='navigation']"):
        if element.getparent() is not None:
            element.drop_tree()
    if source.book.layout == "ods":
        for element in body.xpath("./div[contains(@class, 'navigation')] | .//address | .//ul[@class='ChildLinks']"):
            element.drop_tree()
    for image in body.xpath(".//img"):
        alt = image.get("alt", "")
        if alt and (alt.startswith("$") or image.get("class") == "math"):
            image.tail = alt + (image.tail or "")
        image.drop_tree()
    citation_url = DB_MIRROR + ("#" + quote(body.get("id")) if body.get("id") else "") if source.chapter_title else source.url
    heading, link = source.topic, citation_url
    blocks: list[str] = []
    inherited = source.usage
    headings: list[tuple[int, str]] = []
    for element in body.iter():
        if not isinstance(element.tag, str):
            continue
        if HEADER.fullmatch(element.tag):
            label = " ".join(element.text_content().split())
            if source.chapter_title and label in {"Adrienne Watt", "Adrienne Watt & Nelson Eng"}:
                continue
            if blocks:
                yield heading, link, inherited, "\n\n".join(blocks)
                blocks = []
            heading = label
            anchor = (element.get("id") or next(iter(element.xpath("./a/@id | ./a/@name")), None)
                      or next((ancestor.get("id") for ancestor in element.iterancestors()
                               if ancestor.get("id") and (ancestor.tag == "section"
                               or "section" in (ancestor.get("class") or "").split())), None))
            link = citation_url.split("#", 1)[0] + "#" + quote(anchor) if anchor else citation_url
            level = int(element.tag[1])
            while headings and headings[-1][0] >= level:
                headings.pop()
            inherited = usage_for(heading, headings[-1][1] if headings else source.usage)
            headings.append((level, inherited))
        elif element.tag in {"p", "pre", "li", "tr", "figcaption", "dd"}:
            if any(parent.tag in {"li", "tr", "dd", "pre"} for parent in element.iterancestors()):
                continue
            content = element.text_content().strip()
            if element.tag == "tr":
                content = " | ".join(" ".join(cell.text_content().split()) for cell in element if cell.tag in {"td", "th"})
            elif element.tag != "pre":
                content = " ".join(content.split())
            if content:
                blocks.append(content)
    if blocks:
        yield heading, link, inherited, "\n\n".join(blocks)


def latex_sections(source: Source, raw: bytes):
    content = raw.decode("utf-8-sig")
    matches = list(SECTION.finditer(content))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(content)
        section = content[match.end():end]
        section = re.sub(r"^\s*%[^\n]*\n", "", section, flags=re.M)
        section = re.sub(r"^\s*\\label\{[^}]*\}\s*$", "", section, flags=re.M)
        line = content.count("\n", 0, match.start()) + 1
        heading = match[1]
        yield heading, f"{source.citation}#L{line}", usage_for(heading, source.usage), section


def material(source: Source):
    path = path_for(source)
    raw = path.read_bytes()
    sections = latex_sections(source, raw) if source.book.layout == "latex" else html_sections(source, raw)
    section_topics = dict(source.section_topics)
    chunks = []
    for heading, url, usage, value in sections:
        if source.section_number and not (heading == source.section_number
                                          or heading.startswith((source.section_number + " ", source.section_number + "."))):
            continue
        for chunk in split_text(value):
            chunks.append((chunk, {"section": heading, "url": url, "usage": usage, "topic": section_topics.get(heading, source.topic),
                                   "work": source.book.title, "authors": source.book.authors, "edition": source.book.edition,
                                   "license_url": source.book.license, "work_url": source.book.home, "language": "en",
                                   "attribution": source.attribution or source.book.attribution or (
                                       "Download for free from the B.C. Open Collection." if source.chapter_title else ""
                                   )}))
    digest = sha256(raw).hexdigest()
    if sum(len(chunk) for chunk, _ in chunks) < 450:
        raise ValueError(f"Insufficient chapter text in {source.key}")
    fingerprint = sha256(dumps(chunks, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return source, path, digest, fingerprint, chunks


def retain_snapshot(path: Path, digest: str) -> Path:
    destination = STORAGE / "originals" / f"{digest}{path.suffix}"
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != digest:
            raise ValueError(f"{path.name} changed after parsing. Run the import again.")
        with NamedTemporaryFile(delete=False, dir=destination.parent) as output:
            output.write(raw)
            temporary = Path(output.name)
        temporary.replace(destination)
    return destination


def import_materials(materials: list) -> None:
    snapshots = {path: retain_snapshot(path, digest) for _, path, digest, _, _ in materials}
    with get_engine().begin() as connection:
        for source, path, digest, fingerprint, chunks in materials:
            book = source.book
            course = book.course
            params = {"slug": course.slug, "name": course.name, "aliases": dumps(course.aliases)}
            subject = connection.execute(text("""
                INSERT INTO knowledge_subjects (slug, display_name, category, aliases)
                VALUES (:slug, :name, 'course', CAST(:aliases AS jsonb))
                ON CONFLICT (slug) DO UPDATE SET slug = EXCLUDED.slug
                WHERE knowledge_subjects.category = 'course'
                RETURNING id
            """), params).scalar_one()
            key = uuid5(NAMESPACE_URL, f"eduploit:course-knowledge:{source.key}")
            connection.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": str(key)})
            previous = connection.execute(text("""
                SELECT d.id, d.version, c.source_location ->> 'source_sha256' AS sha,
                       c.source_location ->> 'content_sha256' AS content_sha
                FROM knowledge_documents d
                LEFT JOIN knowledge_chunks c ON c.document_id = d.id AND c.ordinal = 0
                WHERE d.document_key = :key ORDER BY d.version DESC LIMIT 1
            """), {"key": key}).one_or_none()
            if previous and previous.sha == digest and previous.content_sha == fingerprint:
                print(f"unchanged {source.key} {len(chunks)}")
                continue
            version = previous.version + 1 if previous else 1
            document = connection.scalar(text("""
                INSERT INTO knowledge_documents (document_key, version, subject_id, visibility, status, title,
                                                 file_location, source, license)
                VALUES (:key, :version, :subject, 'platform', 'published', :title, :file, :source, :license)
                RETURNING id
            """), {"key": key, "version": version, "subject": subject, "title": f"{book.title} · {source.topic}",
                   "file": snapshots[path].relative_to(ROOT).as_posix(),
                   "source": chunks[0][1]["url"] if source.chapter_title else source.citation, "license": book.license})
            connection.execute(text("""
                INSERT INTO knowledge_chunks (document_id, ordinal, content, source_location)
                VALUES (:document, :position, :content, CAST(:location AS jsonb))
            """), [{"document": document, "position": index, "content": chunk,
                    "location": dumps({**location, "source_sha256": digest, "content_sha256": fingerprint}, ensure_ascii=False)}
                   for index, (chunk, location) in enumerate(chunks)])
            if previous:
                connection.execute(text("""
                    UPDATE knowledge_documents SET status = 'archived'
                    WHERE document_key = :key AND version < :version AND status = 'published'
                """), {"key": key, "version": version})
            print(f"imported {source.key} {len(chunks)}")


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("download", "inspect", "import"))
    parser.add_argument("--course", choices=sorted({source.book.course.slug for source in SOURCES}))
    parser.add_argument("--refresh", action="store_true", help="Download cached sources again.")
    args = parser.parse_args()
    action = args.action
    sources = [source for source in SOURCES if args.course is None or source.book.course.slug == args.course]
    if action == "download":
        STORAGE.mkdir(parents=True, exist_ok=True)
        downloads = {path_for(source): DB_MIRROR if source.chapter_title else source.url for source in sources}
        pending = [(path, url) for path, url in downloads.items() if args.refresh or not path.is_file()]
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(download, pending))
        print(f"Downloaded {len(pending)} source files.")
        return
    materials = [material(source) for source in sources]
    if action == "inspect":
        for source, _, _, _, chunks in materials:
            print(source.key, len(chunks), chunks[0][1]["section"], ascii(chunks[0][0][:100]))
    else:
        import_materials(materials)


if __name__ == "__main__":
    main()
