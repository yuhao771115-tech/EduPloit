import asyncio
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

import httpx

from app.media_agent.models import GenerateMedia, MediaKind
from app.settings import get_settings


IMAGE_SIZES = {"1:1": "1280*1280", "16:9": "1696*960", "9:16": "960*1696"}
VIDEO_SIZES = {"1:1": "960*960", "16:9": "1280*720", "9:16": "720*1280"}
FILES = {"image": (".png", "image/png", 24 * 1024**2), "video": (".mp4", "video/mp4", 120 * 1024**2)}
# Wan 2.6 also returns the dashscope-a717 bucket through OSS transfer acceleration.
RESULT_HOST = re.compile(
    r"(?:dashscope-result(?:-[a-z0-9-]+)?\.oss(?:-[a-z0-9-]+)?|dashscope-a717\.oss-accelerate)\.aliyuncs\.com"
)
TASK_ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


class ProviderFailure(Exception):
    def __init__(self, message: str, *, transient: bool = False):
        super().__init__(message)
        self.transient = transient


def failure(status: int, code: object) -> ProviderFailure:
    key = str(code).lower()
    if status in {401, 403} or any(word in key for word in ("apikey", "accessdenied", "modelnotfound")):
        return ProviderFailure("百炼未接受当前密钥或模型权限，请检查配置。")
    if status == 402 or any(word in key for word in ("balance", "arrear", "quota")):
        return ProviderFailure("请检查百炼账户余额或模型用量额度。")
    if status == 429 or "throttl" in key:
        return ProviderFailure("模型服务当前繁忙，请稍后再试。", transient=True)
    if status >= 500:
        return ProviderFailure("模型服务暂时不可用，请稍后再试。", transient=True)
    if any(word in key for word in ("inspection", "infringement", "moderation")):
        return ProviderFailure("生成请求未通过模型服务的内容检查，请调整描述后再试。")
    if "invalidparameter" in key:
        return ProviderFailure("模型服务未接受当前提示词或生成参数。")
    return ProviderFailure("模型服务未完成这次生成，请稍后重试。")


async def request_json(
    method: str, path: str, *, payload: dict | None = None, asynchronous: bool = True, timeout: float = 18,
) -> dict:
    settings = get_settings()
    key = settings.dashscope_api_key.get_secret_value().strip() if settings.dashscope_api_key else ""
    if not key:
        raise ProviderFailure("请先在项目 .env 中配置 DASHSCOPE_API_KEY。")
    configured = settings.dashscope_media_base_url or settings.dashscope_base_url.rstrip("/").removesuffix("/compatible-mode/v1")
    base = configured.rstrip("/").removesuffix("/api/v1") + "/api/v1"
    url = urlsplit(base)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise ProviderFailure("请检查百炼媒体 API 地址。")
    headers = {"Authorization": f"Bearer {key}"}
    if payload is not None and asynchronous:
        headers["X-DashScope-Async"] = "enable"
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=6), follow_redirects=False) as client:
            response = await client.request(method, base + path, json=payload, headers=headers)
    except httpx.RequestError as error:
        raise ProviderFailure("连接模型服务超时或失败，请稍后再试。", transient=True) from error
    try:
        data = response.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if response.is_error or data.get("code"):
        raise failure(response.status_code, data.get("code"))
    if not isinstance(data.get("output"), dict):
        raise ProviderFailure("模型服务返回的任务信息不完整。", transient=True)
    return data["output"]


async def submit(request: GenerateMedia) -> str:
    settings = get_settings()
    common = {"prompt_extend": False, "watermark": True}
    if request.kind == "image":
        path = "/services/aigc/image-generation/generation"
        payload = {
            "model": settings.dashscope_image_model,
            "input": {"messages": [{"role": "user", "content": [{"text": request.prompt}]}]},
            "parameters": {**common, "size": IMAGE_SIZES[request.ratio], "n": 1},
        }
    else:
        path = "/services/aigc/video-generation/video-synthesis"
        payload = {
            "model": settings.dashscope_video_model,
            "input": {"prompt": request.prompt},
            "parameters": {**common, "size": VIDEO_SIZES[request.ratio], "duration": request.duration, "shot_type": "single"},
        }
    output = await request_json("POST", path, payload=payload)
    task_id = output.get("task_id")
    if not isinstance(task_id, str) or not TASK_ID.fullmatch(task_id):
        raise failure(400, output.get("code"))
    return task_id


def image_result(output: dict) -> str | None:
    for choice in output.get("choices") or []:
        message = choice.get("message") if isinstance(choice, dict) else None
        if isinstance(message, dict) and isinstance(message.get("content"), list):
            for part in message["content"]:
                if isinstance(part, dict) and part.get("type") == "image" and isinstance(part.get("image"), str):
                    return part["image"]
    return None


async def query(task_id: str, kind: MediaKind) -> tuple[Literal["queued", "running", "succeeded"], str | None]:
    if not TASK_ID.fullmatch(task_id):
        raise ProviderFailure("生成任务记录无效，请重新生成。")
    output = await request_json("GET", f"/tasks/{task_id}")
    status = output.get("task_status")
    if status in {"PENDING", "RUNNING"}:
        return ("queued" if status == "PENDING" else "running"), None
    if status in {"UNKNOWN", "CANCELED", "CANCELLED"}:
        raise ProviderFailure("生成任务已取消或已过期。")
    if status == "FAILED":
        raise failure(400, output.get("code"))
    if status != "SUCCEEDED":
        raise ProviderFailure("模型服务暂未返回有效进度。", transient=True)
    url = output.get("video_url") if kind == "video" else image_result(output)
    if not isinstance(url, str):
        raise ProviderFailure("模型任务已完成，结果链接缺失。", transient=True)
    return "succeeded", url


def saved_file(job_id: UUID, kind: MediaKind) -> Path:
    return get_settings().media_storage_dir.resolve() / (str(job_id) + FILES[kind][0])


async def save_result(job_id: UUID, kind: MediaKind, raw_url: str) -> None:
    try:
        url = urlsplit(raw_url)
        trusted = (url.scheme == "https" and RESULT_HOST.fullmatch(url.hostname or "")
                   and not url.username and not url.password and url.port in {None, 443})
    except ValueError:
        trusted = False
    if not trusted:
        raise ProviderFailure("生成结果的下载地址无效。")
    destination = saved_file(job_id, kind)
    limit = FILES[kind][2]
    temporary = None
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        async with asyncio.timeout(75), httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
            async with client.stream("GET", raw_url) as response:
                if response.status_code != 200:
                    raise ProviderFailure("暂时无法下载生成结果。", transient=True)
                total = 0
                signature = bytearray()
                with NamedTemporaryFile(dir=destination.parent, suffix=".part", delete=False) as stream:
                    temporary = Path(stream.name)
                    async for chunk in response.aiter_bytes(chunk_size=65536):
                        total += len(chunk)
                        if total > limit:
                            raise ProviderFailure("生成文件超出工作台存储上限。")
                        if len(signature) < 12:
                            signature.extend(chunk[:12-len(signature)])
                        stream.write(chunk)
                if not (signature.startswith(b"\x89PNG\r\n\x1a\n") if kind == "image" else signature[4:8] == b"ftyp"):
                    raise ProviderFailure("生成结果格式与预期不符。")
                temporary.replace(destination)
    except (TimeoutError, httpx.RequestError, OSError) as error:
        raise ProviderFailure("暂时无法保存生成结果。", transient=True) from error
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
