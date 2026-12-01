"""Import selected chapters of openly licensed course materials."""

from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from json import dumps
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
CPU = "https://alg.manifoldapp.org/read/computer-organization/section/"
NET = "https://beta.computer-networking.info/syllabus/default/"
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


@dataclass(frozen=True)
class Source:
    key: str
    book: Book
    topic: str
    url: str
    usage: str = "reference"
    chapter_title: str = ""
    attribution: str = ""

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
ARCH_BOOK = Book(ARCH, "Computer Organization", "Suk Jin Lee", "OpenALG edition", CC_BY,
                 "https://alg.manifoldapp.org/projects/computer-organization", "manifold")
NETWORK_BOOK = Book(NETWORK, "Computer Networking: Principles, Protocols and Practice", "Olivier Bonaventure and contributors",
                    "3rd edition", CC_BY_SA, "https://github.com/cnp3/ebook", "sphinx")
OS_BOOK = Book(OPERATING, "Operating Systems and Middleware: Supporting Controlled Interaction", "Max Hailperin",
               "Revised Edition 1.3.1 source tree", CC_BY_SA, OS, "latex")
DB_BOOK = Book(DATABASE, "Database Design", "Adrienne Watt and Nelson Eng", "2nd edition", CC_BY, DB, "pressbooks")
PG_BOOK = Book(DATABASE, "PostgreSQL Documentation", "PostgreSQL Global Development Group", "17",
               "https://www.postgresql.org/about/licence/", PG, "postgres")

SOURCES = (
    Source("ods-binary-trees", DATA_BOOK, "二叉树基本性质", ODS + "6_Binary_Trees.html"),
    Source("ods-traversal", DATA_BOOK, "二叉树遍历", ODS + "6_1_BinaryTree_Basic_Binary.html"),
    Source("ods-bst", DATA_BOOK, "二叉搜索树", ODS + "6_2_BinarySearchTree_Unbala.html"),
    Source("ods-tree-exercises", DATA_BOOK, "二叉树习题", ODS + "6_3_Discussion_Exercises.html", "practice_reference"),
    Source("arch-cpu", ARCH_BOOK, "CPU 组成", CPU + "48e7b9c1-8945-4c04-a054-a345aa8a64cf"),
    Source("arch-pipeline", ARCH_BOOK, "指令流水线", CPU + "4e3aaa0a-6539-4d2b-a515-16e7efd99fc3"),
    Source("net-reliability", NETWORK_BOOK, "可靠传输", NET + "principles/reliability.html#reliable-data-transfer-on-top-of-an-imperfect-link"),
    Source("net-tcp", NETWORK_BOOK, "TCP", NET + "protocols/tcp.html"),
    Source("net-reliability-exercises", NETWORK_BOOK, "可靠传输习题", NET + "exercises/reliability.html", "practice_reference"),
    Source("net-tcp-exercises", NETWORK_BOOK, "TCP 习题", NET + "exercises/tcp.html", "practice_reference"),
    Source("os-threads", OS_BOOK, "线程", OS_RAW + "threads.tex"),
    Source("os-scheduling", OS_BOOK, "CPU 调度", OS_RAW + "scheduling.tex"),
    Source("os-processes", OS_BOOK, "进程", OS_RAW + "processes.tex"),
    Source("db-relational-model", DB_BOOK, "关系模型", DB + "chapter/chapter-7-the-relational-data-model/",
           chapter_title="Chapter 7 The Relational Data Model",
           attribution="Includes material adapted by BCcampus from Relational Design Theory by Nguyen Kim Anh (CC BY 3.0)."),
    Source("db-normalization", DB_BOOK, "规范化", DB + "chapter/chapter-12-normalization/", chapter_title="Chapter 12 Normalization"),
    Source("db-sql", DB_BOOK, "SQL 基础", DB + "chapter/sql-structured-query-language/",
           chapter_title="Chapter 15 SQL Structured Query Language"),
    Source("db-sql-dml", DB_BOOK, "SQL 查询与数据操作", DB + "chapter/chapter-sql-dml/",
           chapter_title="Chapter 16 SQL Data Manipulation Language"),
    Source("db-sql-lab", DB_BOOK, "SQL 实验及解答", DB + "back-matter/appendix-d-sql-lab-with-solution/",
           "training_review", "Appendix C SQL Lab with Solution"),
    Source("pg-index-types", PG_BOOK, "PostgreSQL 17 索引类型", PG + "indexes-types.html"),
    Source("pg-transaction-iso", PG_BOOK, "PostgreSQL 17 事务隔离", PG + "transaction-iso.html"),
)

BODY_PATH = {
    "ods": "//body",
    "manifold": "//*[@id='manifold-text-section']",
    "sphinx": "//*[@role='main']//article | //main//article | //*[@role='main']",
    "postgres": "//*[@id='docContent']/div[contains(@class, 'sect1') or contains(@class, 'chapter')]",
}
HEADER = re.compile(r"h[1-6]")
SECTION = re.compile(r"^\\(?:chapter|section|subsection|subsubsection)\*?\{([^\n}]*)\}(?:\\label\{([^}]*)\})?\s*$", re.M)
PRACTICE = re.compile(r"\b(exercises?|review questions?|problems?|practice|projects?)\b", re.I)
SOLUTIONS = re.compile(r"\b(solutions?|answer key)\b", re.I)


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


def html_sections(source: Source, raw: bytes):
    tree = html.fromstring(raw, parser=html.HTMLParser(encoding="utf-8"))
    fragment = source.url.partition("#")[2]
    if source.chapter_title:
        heading = next((node for node in tree.xpath("//h1 | //h2") if " ".join(node.text_content().split()) == source.chapter_title), None)
        matches = [] if heading is None else heading.xpath("ancestor::*[contains(concat(' ', normalize-space(@class), ' '), ' chapter ') or "
                                                          "contains(concat(' ', normalize-space(@class), ' '), ' back-matter ')][1]")
    else:
        matches = tree.xpath("//*[@id=$id]", id=fragment) if fragment else tree.xpath(BODY_PATH[source.book.layout])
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
                               if ancestor.tag == "section" and ancestor.get("id")), None))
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
    chunks = []
    for heading, url, usage, value in sections:
        for chunk in split_text(value):
            chunks.append((chunk, {"section": heading, "url": url, "usage": usage, "topic": source.topic,
                                   "work": source.book.title, "authors": source.book.authors, "edition": source.book.edition,
                                   "license_url": source.book.license, "work_url": source.book.home, "language": "en",
                                   "attribution": source.attribution or (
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
    parser.add_argument("--refresh", action="store_true", help="Download cached sources again.")
    args = parser.parse_args()
    action = args.action
    if action == "download":
        STORAGE.mkdir(parents=True, exist_ok=True)
        downloads = {path_for(source): DB_MIRROR if source.chapter_title else source.url for source in SOURCES}
        pending = [(path, url) for path, url in downloads.items() if args.refresh or not path.is_file()]
        with ThreadPoolExecutor(max_workers=5) as pool:
            list(pool.map(download, pending))
        print(f"Downloaded {len(pending)} source files.")
        return
    materials = [material(source) for source in SOURCES]
    if action == "inspect":
        for source, _, _, _, chunks in materials:
            print(source.key, len(chunks), chunks[0][1]["section"], ascii(chunks[0][0][:100]))
    else:
        import_materials(materials)


if __name__ == "__main__":
    main()
