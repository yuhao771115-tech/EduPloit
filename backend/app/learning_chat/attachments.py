import base64
from dataclasses import dataclass
from io import BytesIO
from pathlib import PurePosixPath
from posixpath import normpath
from re import fullmatch
from threading import Lock
from zipfile import BadZipFile, ZipFile
from zlib import error as ZlibError

import pypdfium2 as pdfium
from defusedxml.ElementTree import fromstring
from defusedxml.common import DefusedXmlException
from PIL import Image, ImageOps
from xml.etree.ElementTree import ParseError


MAX_FILE_BYTES = 8 * 1024 * 1024
MAX_FILES = 4
MAX_IMAGE_PIXELS = 20_000_000
MAX_TEXT = 5_000
MAX_PDF_PAGES = 24
MAX_PDF_IMAGE_PAGES = 3
MAX_XML_BYTES = 4 * 1024 * 1024
PHOTO_TYPES = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
DOCUMENT_TYPES = {".pdf": "PDF", ".docx": "Word", ".pptx": "PPT"}
PDF_LOCK = Lock()
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
PRESENTATION = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
DRAWING = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
RELATIONSHIP = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


@dataclass(frozen=True)
class EvidenceImage:
    label: str
    jpeg: bytes

    @property
    def data_url(self) -> str:
        return "data:image/jpeg;base64," + base64.b64encode(self.jpeg).decode("ascii")


@dataclass(frozen=True)
class Material:
    name: str
    kind: str
    text: str = ""
    images: tuple[EvidenceImage, ...] = ()
    truncated: bool = False


def jpeg_image(image: Image.Image, label: str) -> EvidenceImage:
    image = ImageOps.exif_transpose(image)
    image.thumbnail((1280, 1280))
    rgba = image.convert("RGBA")
    background = Image.new("RGB", rgba.size, "white")
    background.paste(rgba, mask=rgba.getchannel("A"))
    output = BytesIO()
    background.save(output, format="JPEG", quality=85, optimize=True)
    return EvidenceImage(label, output.getvalue())


def extract_pdf(raw: bytes) -> tuple[str, tuple[EvidenceImage, ...], bool]:
    # PDFium requires serialization even when the documents are unrelated.
    with PDF_LOCK:
        pdf = pdfium.PdfDocument(raw)
        try:
            chunks = []
            pictures = []
            truncated = len(pdf) > MAX_PDF_PAGES
            for index in range(min(len(pdf), MAX_PDF_PAGES)):
                page = pdf[index]
                try:
                    text_page = page.get_textpage()
                    try:
                        text = text_page.get_text_bounded().strip()
                    finally:
                        text_page.close()
                    label = f"第 {index + 1} 页"
                    if text:
                        chunks.append(f"[{label}]\n{text}")
                    elif len(pictures) < MAX_PDF_IMAGE_PAGES:
                        bitmap = page.render(scale=min(2, 1280 / max(page.get_size())))
                        try:
                            pictures.append(jpeg_image(bitmap.to_pil(), label))
                        finally:
                            bitmap.close()
                    else:
                        truncated = True
                finally:
                    page.close()
            return "\n\n".join(chunks), tuple(pictures), truncated
        finally:
            pdf.close()


def read_xml(package: ZipFile, path: str):
    if package.getinfo(path).file_size > MAX_XML_BYTES:
        raise ValueError("文档结构过大，请拆成较小的文件。")
    return fromstring(package.read(path))


def paragraphs(node, tag: str, text_tag: str) -> list[str]:
    return ["".join(item.text or "" for item in para.iter(text_tag)) for para in node.iter(tag)]


def extract_office(raw: bytes, extension: str) -> tuple[str, bool]:
    with ZipFile(BytesIO(raw)) as package:
        if extension == ".docx":
            root = read_xml(package, "word/document.xml")
            return "\n".join(paragraphs(root, WORD + "p", WORD + "t")), False

        root = read_xml(package, "ppt/presentation.xml")
        relations = read_xml(package, "ppt/_rels/presentation.xml.rels")
        paths = {item.attrib["Id"]: item.attrib["Target"] for item in relations
                 if item.attrib.get("Type", "").endswith("/slide") and item.attrib.get("TargetMode") != "External"}
        slide_ids = root.findall(f"./{PRESENTATION}sldIdLst/{PRESENTATION}sldId")
        chunks = []
        for index, slide in enumerate(slide_ids[:MAX_PDF_PAGES], 1):
            target = paths[slide.attrib[RELATIONSHIP + "id"]]
            path = normpath(target.lstrip("/") if target.startswith("/") else "ppt/" + target)
            if not fullmatch(r"ppt/slides/[^/]+\.xml", path):
                raise ValueError("无法识别幻灯片位置。")
            text = "\n".join(paragraphs(read_xml(package, path), DRAWING + "p", DRAWING + "t")).strip()
            if text:
                chunks.append(f"[第 {index} 张幻灯片]\n{text}")
        return "\n\n".join(chunks), len(slide_ids) > MAX_PDF_PAGES


def attachment_name(filename: str) -> tuple[str, str]:
    path = PurePosixPath(filename.replace("\\", "/"))
    extension = path.suffix.lower()
    name = path.stem[: 160 - len(extension)] + path.suffix
    return name, extension


def parse_material(filename: str, raw: bytes) -> Material:
    name, extension = attachment_name(filename)
    if extension in {".doc", ".ppt"}:
        raise ValueError(f"{name} 使用旧版格式，请另存为 .docx 或 .pptx 后重试。")
    if extension not in PHOTO_TYPES and extension not in DOCUMENT_TYPES:
        raise ValueError("支持 PNG、JPG、WebP、PDF、DOCX 和 PPTX 文件。")
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise ValueError(f"{name} 为空或超过 8 MB。")
    try:
        if extension in PHOTO_TYPES:
            with Image.open(BytesIO(raw), formats=[PHOTO_TYPES[extension]]) as image:
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise ValueError(f"{name} 的像素尺寸过大，请缩小后重试。")
                return Material(name, "图片", images=(jpeg_image(image, "图片"),))

        if extension == ".pdf":
            extracted, images, truncated = extract_pdf(raw)
        else:
            extracted, truncated = extract_office(raw, extension)
            images = ()
    except (BadZipFile, ParseError, DefusedXmlException, KeyError, OSError, RuntimeError,
            Image.DecompressionBombError, pdfium.PdfiumError, ZlibError) as error:
        raise ValueError(f"无法读取 {name}，请检查文件是否损坏、加密或与扩展名一致。") from error
    text = extracted.strip()
    if not text and not images:
        raise ValueError(f"{name} 没有可读取的正文。纯图片 Word 或 PPT 可改传 PDF 或相关图片。")
    return Material(name, DOCUMENT_TYPES[extension], text[:MAX_TEXT], images, truncated or len(text) > MAX_TEXT)
