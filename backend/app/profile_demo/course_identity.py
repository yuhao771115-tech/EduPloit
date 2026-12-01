import unicodedata


COURSE_ALIASES = {
    "数据结构与算法": "数据结构",
    "datastructures": "数据结构",
    "数据库原理": "数据库",
    "数据库系统": "数据库",
    "数据库系统原理": "数据库",
    "databasesystems": "数据库",
    "计组": "计算机组成原理",
    "计算机组成": "计算机组成原理",
    "computerorganization": "计算机组成原理",
    "计网": "计算机网络",
    "computernetworks": "计算机网络",
}


def course_key(value: str) -> str:
    normalized = "".join(unicodedata.normalize("NFKC", value).casefold().split())
    return COURSE_ALIASES.get(normalized, normalized)
