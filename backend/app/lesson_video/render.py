from array import array
from functools import lru_cache
from math import sqrt
import os
from pathlib import Path
import re
import shutil
import subprocess
import wave
from uuid import UUID

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.lesson_video.lesson import BFS_TRACE, EDGES
from app.lesson_video.models import LessonPlan, LessonScene, Presenter
from app.lesson_video.voice import ASSETS, RATE, VOICES
from app.settings import get_settings


WIDTH, HEIGHT = 1280, 720
FRAME_SECONDS = 0.08
FRAME_BYTES = round(RATE * FRAME_SECONDS) * 2
INK = "#17293D"
MUTED = "#4D637B"
ACCENT = "#166B6B"
NAVY = "#0F2032"
PAPER = "#F4F8FC"
LIGHT = "#D8F1EA"
AMBER = "#F6BF6A"
VIDEO_SIZE_LIMIT = 120 * 1024**2


class RenderFailure(Exception):
    pass


def video_path(job_id: UUID) -> Path:
    return get_settings().lesson_video_dir.resolve() / f"{job_id}.mp4"


def renderer_paths() -> tuple[str, Path]:
    settings = get_settings()
    ffmpeg = shutil.which(settings.lesson_video_ffmpeg)
    windows_fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    fonts = (
        windows_fonts / "msyh.ttc",
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/System/Library/Fonts/PingFang.ttc"),
    )
    font_file = settings.lesson_video_font or next((path for path in fonts if path.is_file()), None)
    if not ffmpeg:
        raise RenderFailure("服务器找不到 FFmpeg，请检查讲解视频的渲染配置。")
    if not font_file or not font_file.is_file():
        raise RenderFailure("服务器缺少中文字体，请检查讲解视频的渲染配置。")
    return ffmpeg, font_file


@lru_cache(maxsize=64)
def font(path: Path, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(path), size)


def wrapped(value: str, face: ImageFont.FreeTypeFont, width: int) -> list[str]:
    lines: list[str] = []
    line = ""
    for token in re.findall(r"[A-Za-z0-9_]+|.", value):
        pieces = token if face.getlength(token) > width else (token,)
        for piece in pieces:
            if line and face.getlength(line + piece) > width:
                lines.append(line.rstrip())
                line = ""
            if line or not piece.isspace():
                line += piece
    if line:
        lines.append(line.rstrip())
    return lines


def fitted(
    draw: ImageDraw.ImageDraw, value: str, box: tuple[int, int, int, int], path: Path,
    size: int, color: str, *, center: bool = False,
) -> None:
    x, y, width, height = box
    for point_size in range(size, 13, -1):
        face = font(path, point_size)
        lines = wrapped(value, face, width)
        spacing = round(point_size * 1.35)
        if spacing * len(lines) <= height:
            origin = y + (height - spacing * len(lines)) // 2
            for index, line in enumerate(lines):
                left = x + (width - face.getlength(line)) / 2 if center else x
                draw.text((left, origin + index * spacing), line, font=face, fill=color, anchor="lt")
            return
    raise RenderFailure("讲解文字过长，无法在画面中清晰显示。")


def graph_scene(draw: ImageDraw.ImageDraw, scene: LessonScene, path: Path) -> None:
    step = BFS_TRACE[scene.bfs_step]
    positions = {"A": (142, 345), "B": (260, 251), "C": (260, 435),
                 "D": (435, 200), "E": (435, 318), "F": (435, 471)}
    route = set(zip(step.path, step.path[1:]))
    for a, b in EDGES:
        highlighted = (a, b) in route or (b, a) in route
        draw.line((positions[a], positions[b]), fill="#177F70" if highlighted else "#A9B9C8", width=6 if highlighted else 3)
    for node, (x, y) in positions.items():
        discovered = node in step.distances
        focused = node == step.current
        fill = AMBER if focused else LIGHT if discovered else "#FFFFFF"
        draw.ellipse((x - 27, y - 27, x + 27, y + 27), fill=fill, outline=ACCENT if discovered else "#A5B6C7", width=3)
        draw.text((x, y), node, font=font(path, 24), fill=INK, anchor="mm")
        if discovered:
            draw.text((x, y + 41), f"距起点 {step.distances[node]}", font=font(path, 16), fill=MUTED, anchor="mt")
    draw.rounded_rectangle((526, 185, 864, 515), radius=20, fill="#E9F0F7")
    draw.text((549, 209), "队列", font=font(path, 30), fill=INK, anchor="lt")
    draw.text((552, 258), "队首", font=font(path, 18), fill=MUTED, anchor="lt")
    for index, node in enumerate(step.queue):
        x = 550 + index * 57
        fill = LIGHT if node in step.added else "#FFFFFF"
        draw.rounded_rectangle((x, 292, x + 46, 341), radius=7, fill=fill, outline="#9FB2C3")
        draw.text((x + 23, 316), node, font=font(path, 25), fill=INK, anchor="mm")
    added = "、".join(step.added)
    fitted(draw, f"新入队  {added}", (550, 358, 282, 45), path, 23, ACCENT)
    if step.path:
        fitted(draw, "最短路径  " + " → ".join(step.path), (550, 430, 282, 50), path, 23, INK)
    else:
        fitted(draw, "先进入队列的节点先处理", (550, 429, 282, 54), path, 21, MUTED)


def code_scene(draw: ImageDraw.ImageDraw, scene: LessonScene, path: Path) -> None:
    draw.rounded_rectangle((80, 174, 869, 523), radius=17, fill="#172B41")
    for index, line in enumerate(scene.code, 1):
        y = 197 + (index - 1) * 34
        highlighted = index in scene.highlights
        if highlighted:
            draw.rounded_rectangle((94, y - 5, 854, y + 24), radius=5, fill="#1F4D57")
        draw.text((114, y), str(index), font=font(path, 16), fill="#ABBDD2", anchor="lt")
        face = font(path, 21)
        for size in range(21, 13, -1):
            face = font(path, size)
            if face.getlength(line) <= 685:
                break
        draw.text((151, y), line, font=face, fill="#FFDD98" if highlighted else "#F0F5FA", anchor="lt")


def points_scene(draw: ImageDraw.ImageDraw, scene: LessonScene, path: Path) -> None:
    step_height = 323 // len(scene.points)
    for index, point in enumerate(scene.points):
        top = 184 + index * step_height
        box = (80, top, 869, top + step_height - 12)
        draw.rounded_rectangle(box, radius=14, fill="#E8F1F7" if index % 2 == 0 else "#FFFFFF")
        if scene.visual == "steps":
            draw.ellipse((101, top + 14, 143, top + 56), fill=LIGHT)
            draw.text((122, top + 35), str(index + 1), font=font(path, 24), fill=ACCENT, anchor="mm")
        else:
            draw.rounded_rectangle((104, top + 17, 110, top + max(32, step_height - 27)), radius=3, fill=ACCENT)
        fitted(draw, point, (164, top + 3, 671, step_height - 19), path, 30, INK)


@lru_cache(maxsize=4)
def mouth_sprite(level: int) -> Image.Image:
    # The original smile forms the upper lip. Draw a small opening below it.
    scale = 3
    sprite = Image.new("RGBA", (24 * scale, 11 * scale))
    draw = ImageDraw.Draw(sprite)
    upper, lower = [], []
    for x in range(-10 * scale, 10 * scale + 1):
        curve = 1 - (x / (10 * scale)) ** 2
        y = (1.8 + 1.1 * curve) * scale
        upper.append((12 * scale + x, y))
        lower.append((12 * scale + x, y + (0.8 + level * 1.05) * sqrt(curve) * scale))
    draw.polygon(upper + lower[::-1], fill="#50303B")
    if level > 2:
        draw.line([(x, y - scale * .9) for x, y in lower[22:-22]], fill="#92545A", width=scale - 1)
    return sprite.resize((24, 11), Image.Resampling.LANCZOS)


def frame_image(
    plan: LessonPlan, scene: LessonScene, scene_number: int, caption: str, presenter: Presenter,
    avatar: Image.Image, path: Path, mouth: int,
) -> Image.Image:
    frame = Image.new("RGBA", (WIDTH, HEIGHT), NAVY)
    draw = ImageDraw.Draw(frame)
    voice = VOICES[presenter]
    fitted(draw, plan.title, (53, 21, 1030, 54), path, 35, "#F0F6FA")
    draw.text((1215, 52), f"{scene_number:02d} / {len(plan.scenes):02d}", font=font(path, 20), fill="#AAC6D8", anchor="rm")
    draw.rounded_rectangle((46, 94, 900, 551), radius=22, fill=PAPER)
    fitted(draw, scene.title, (80, 112, 790, 57), path, 34, INK)
    if scene.visual == "bfs":
        graph_scene(draw, scene, path)
    elif scene.visual == "code":
        code_scene(draw, scene, path)
    else:
        points_scene(draw, scene, path)

    draw.rounded_rectangle((928, 94, 1234, 551), radius=22, fill="#1C344A", outline="#38536D", width=2)
    draw.ellipse((951, 159, 1213, 421), fill="#294A61")
    ax, ay = 942, 146
    frame.alpha_composite(avatar, (ax, ay))
    if mouth and voice.mouth is not None:
        x, y = (ax + round(avatar.width * voice.mouth[0]), ay + round(avatar.height * voice.mouth[1]))
        frame.alpha_composite(mouth_sprite(mouth), (x - 12, y - 2))

    fitted(draw, voice.presenter_name, (947, 444, 268, 45), path, 27, "#F0F6FA", center=True)
    if voice.show_voice_name:
        fitted(draw, voice.name, (947, 493, 268, 26), path, 18, "#B3CCD9", center=True)
    draw.rounded_rectangle((46, 577, 1234, 676), radius=16, fill="#172B41")
    fitted(draw, caption, (86, 588, 1108, 77), path, 31, "#FAFCFF", center=True)
    return frame.convert("RGB")


def padded_audio(pcm: bytes) -> bytes:
    return pcm + bytes((-len(pcm)) % FRAME_BYTES + 2 * FRAME_BYTES)


def mouth_states(pcm: bytes) -> list[int]:
    samples = array("h")
    samples.frombytes(pcm)
    frame_samples = FRAME_BYTES // 2
    rms = [
        sqrt(sum(value * value for value in samples[start:start + frame_samples]) / frame_samples)
        for start in range(0, len(samples), frame_samples)
    ]
    if not rms:
        return []
    reference = max(600, sorted(rms)[round((len(rms) - 1) * .9)])
    gate = max(120, reference * .13)
    energy, previous = 0.0, 0
    states = []
    for level in rms:
        energy = .7 * level + .3 * energy if level > gate else 0
        target = round(4 * min(1.0, max(0.0, (energy - gate) / (reference - gate))))
        previous = min(previous + 2, max(previous - 2, target))
        states.append(previous)
    return states


def render_video(plan: LessonPlan, clips: list[bytes], presenter: Presenter, folder: Path) -> tuple[Path, float]:
    ffmpeg, path = renderer_paths()
    captions = [(index, scene, line) for index, scene in enumerate(plan.scenes, 1) for line in scene.narration]
    if len(clips) != len(captions):
        raise RenderFailure("配音与分镜数量不一致，请重新生成。")
    all_clips = [padded_audio(pcm) for pcm in clips]
    seconds = sum(map(len, all_clips)) / (RATE * 2)
    if not 1 <= seconds <= 180:
        raise RenderFailure("配音时长异常，请将需求集中在一个知识点后重试。")
    try:
        voice = VOICES[presenter]
        with Image.open(ASSETS / f"{voice.file}.png") as source:
            avatar = ImageOps.pad(source.convert("RGBA"), (276, 276), Image.Resampling.LANCZOS)
        manifest = ["ffconcat version 1.0"]
        last_frame = ""
        for index, ((scene_number, scene, line), pcm) in enumerate(zip(captions, all_clips, strict=True)):
            states = mouth_states(pcm) if voice.mouth is not None else [0] * (len(pcm) // FRAME_BYTES)
            for state in sorted(set(states)):
                visual = frame_image(plan, scene, scene_number, line, presenter, avatar, path, state)
                visual.save(folder / f"frame_{index:02d}_{state}.png", compress_level=2)
            for state in states:
                last_frame = f"file frame_{index:02d}_{state}.png"
                manifest.extend((last_frame, "duration 0.08"))
        manifest.append(last_frame)
        (folder / "frames.ffconcat").write_text("\n".join(manifest) + "\n", encoding="utf-8")
        with wave.open(str(folder / "narration.wav"), "wb") as audio:
            audio.setparams((1, 2, RATE, 0, "NONE", "not compressed"))
            audio.writeframes(b"".join(all_clips))
        result = subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-f", "concat", "-safe", "1",
             "-i", "frames.ffconcat", "-i", "narration.wav", "-map", "0:v:0", "-map", "1:a:0",
             "-t", f"{seconds:.3f}", "-vf", "fps=25", "-c:v", "libx264", "-preset", "veryfast",
             "-crf", "22", "-threads", "2", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "112k",
             "-movflags", "+faststart", "lesson.mp4"],
            cwd=folder, capture_output=True, timeout=125, check=False,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        rendered = folder / "lesson.mp4"
        if result.returncode != 0 or not rendered.is_file() or not 1000 < rendered.stat().st_size <= VIDEO_SIZE_LIMIT:
            raise RenderFailure("视频合成没有完成，请检查 FFmpeg 编码配置后重试。")
        return rendered, seconds
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RenderFailure("视频合成中断，请稍后重试。") from error
