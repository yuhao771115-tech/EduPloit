import asyncio
import base64
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
import wave

import httpx

from app.lesson_video.models import LessonPlan, Presenter
from app.media_agent.provider import ProviderFailure, RESULT_HOST, request_json
from app.settings import get_settings


ASSETS = Path(__file__).with_name("assets")
RATE = 24_000
MAX_AUDIO_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class Voice:
    file: str
    name: str
    provider_id: str
    mouth: tuple[float, float]


VOICES: dict[Presenter, Voice] = {
    "male": Voice("tutor-male", "晨煦", "Ethan", (.499, .382)),
    "female": Voice("tutor-female", "芊悦", "Cherry", (.508, .402)),
}


def pcm_from_wav(data: bytes) -> bytes:
    try:
        with wave.open(BytesIO(data), "rb") as source:
            if (source.getframerate(), source.getnchannels(), source.getsampwidth()) != (RATE, 1, 2):
                raise ValueError("Unexpected sample format")
            declared = source.getnframes() * 2
            pcm = source.readframes(min(source.getnframes(), MAX_AUDIO_BYTES // 2))
            # The provider may use a large sentinel size in its streaming WAV header.
            if len(pcm) % 2 or not 0 < len(pcm) < MAX_AUDIO_BYTES or (declared < 1_000_000_000 and len(pcm) != declared):
                raise ValueError("Unexpected audio length")
            return pcm
    except (wave.Error, EOFError, ValueError) as error:
        raise ProviderFailure("配音返回的音频无法读取，请重新生成。") from error


async def download_audio(client: httpx.AsyncClient, raw_url: str) -> bytes:
    try:
        url = urlsplit(raw_url)
        trusted = (url.scheme in {"http", "https"} and RESULT_HOST.fullmatch(url.hostname or "")
                   and not url.username and not url.password and url.port in {None, 443})
    except ValueError:
        trusted = False
    if not trusted:
        raise ProviderFailure("配音的下载地址无效，请重新生成。")

    try:
        async with client.stream("GET", urlunsplit(url._replace(scheme="https"))) as response:
            response.raise_for_status()
            data = bytearray()
            async for chunk in response.aiter_bytes():
                data.extend(chunk)
                if len(data) > MAX_AUDIO_BYTES:
                    raise ProviderFailure("单段配音超出了允许的长度。")
            return bytes(data)
    except httpx.RequestError as error:
        raise ProviderFailure("暂时无法下载配音，请重新生成。", transient=True) from error
    except httpx.HTTPStatusError as error:
        retryable = error.response.status_code in {408, 429} or error.response.status_code >= 500
        raise ProviderFailure("暂时无法下载配音，请重新生成。", transient=retryable) from error


async def synthesize(client: httpx.AsyncClient, narration: str, voice: Voice) -> bytes:
    output = await request_json(
        "POST", "/services/aigc/multimodal-generation/generation",
        payload={
            "model": get_settings().dashscope_tts_model,
            "input": {"text": narration, "voice": voice.provider_id, "language_type": "Chinese"},
        },
        asynchronous=False, timeout=35,
    )
    audio = output.get("audio")
    if isinstance(audio, dict) and isinstance(audio.get("url"), str) and audio["url"]:
        return pcm_from_wav(await download_audio(client, audio["url"]))
    if isinstance(audio, dict) and isinstance(audio.get("data"), str) and len(audio["data"]) <= MAX_AUDIO_BYTES * 2:
        try:
            return pcm_from_wav(base64.b64decode(audio["data"], validate=True))
        except ValueError as error:
            raise ProviderFailure("配音返回的音频无法读取，请重新生成。") from error
    raise ProviderFailure("语音服务没有返回配音，请重新生成。")


async def voice_lesson(plan: LessonPlan, presenter: Presenter) -> list[bytes]:
    voice = VOICES[presenter]
    limit = asyncio.Semaphore(3)
    async with httpx.AsyncClient(timeout=20, follow_redirects=False) as client:
        async def clip(narration: str) -> bytes:
            for attempt in range(3):
                try:
                    async with limit:
                        return await synthesize(client, narration, voice)
                except ProviderFailure as error:
                    if not error.transient or attempt == 2:
                        raise
                    await asyncio.sleep(1.2 * (2 ** attempt))

        try:
            async with asyncio.TaskGroup() as tasks:
                clips = [tasks.create_task(clip(line)) for scene in plan.scenes for line in scene.narration]
        except* ProviderFailure as errors:
            raise errors.exceptions[0] from None
    return [item.result() for item in clips]
