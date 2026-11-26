"""ClipES 后端 API：统一包装转录+生成简介（原 VideoListo）和检索+RAG 问答（原 VideoBusca）两套流程。

    uvicorn api:app --reload
启动后访问 http://127.0.0.1:8000/docs 看接口文档。
"""
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from openai import APIError
from pydantic import BaseModel

from clipes import ask as ask_mod
from clipes import chunk as chunk_mod
from clipes import index as index_mod
from clipes import ingest as ingest_mod
from clipes import meta as meta_mod
from clipes import search as search_mod
from clipes import transcribe as transcribe_mod
from clipes.config import CHUNKS_PATH, LOCAL_VIDEOS_CSV, ROOT, UPLOADS_DIR, TRANSCRIPTS_DIR

load_dotenv(ROOT / ".env")

app = FastAPI(title="ClipES API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
    allow_methods=["GET", "POST"],
    allow_headers=["Content-Type"],
)

_model = None
_col = None


def get_model_col():
    """向量模型 + Chroma 集合只在第一次请求时加载，之后复用。"""
    global _model, _col
    if _model is None:
        _model, _col = search_mod.load()
    return _model, _col


def invalidate_index_cache():
    """重建索引之后，让下一次请求重新加载模型和 Chroma 集合（否则还指着被删掉的旧集合）。"""
    global _model, _col
    _model, _col = None, None


class AskRequest(BaseModel):
    question: str
    top_k: Optional[int] = None
    mode: Literal["strict", "discussion"] = "strict"
    video_id: Optional[str] = None


class Citation(BaseModel):
    video_id: str
    channel: str
    title: str
    url: str
    start: float
    score: float
    label: str
    timestamped_url: str


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation]
    search_seconds: float
    generate_seconds: float


class TranscribeRequest(BaseModel):
    video_path: str


class ChapterOut(BaseModel):
    time: str
    title: str


class TranscribeResponse(BaseModel):
    srt_path: str
    titles: list[str]
    description: str
    chapters: list[ChapterOut]
    tags: list[str]
    warnings: list[str]
    cost_usd: float


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/videos")
def list_videos():
    """列出随仓库提供的视频和本机导入的视频。"""
    return list(ingest_mod.load_videos().values())


@app.post("/ask", response_model=AskResponse)
def ask_question(req: AskRequest):
    """核心功能：问一个问题，拿到带时间戳出处的回答（原 VideoBusca）。"""
    if not req.question.strip():
        raise HTTPException(400, "问题不能为空")
    if req.video_id and req.video_id not in ingest_mod.load_videos():
        raise HTTPException(404, "所选视频不存在")
    try:
        model, col = get_model_col()
    except Exception as e:
        raise HTTPException(503, "向量索引加载失败，请先建立索引或检查本地数据。") from e
    k = req.top_k or (20 if req.video_id else ask_mod.TOP_K)
    try:
        answer, hits, t_search, t_llm = ask_mod.ask(model, col, req.question, k,
                                                    mode=req.mode, video_id=req.video_id)
    except APIError as e:
        raise HTTPException(502, "回答模型暂时不可用，请检查 API Key、模型名称或网络连接。") from e
    except RuntimeError as e:
        raise HTTPException(502, str(e)) from e
    citations = [
        Citation(
            video_id=h["video_id"], channel=h["channel"], title=h["title"],
            url=h.get("url", ""), start=h["start"], score=h["score"],
            label=search_mod.citation(h), timestamped_url=search_mod.timestamped_url(h),
        )
        for h in hits
    ]
    return AskResponse(answer=answer, citations=citations, search_seconds=t_search, generate_seconds=t_llm)


@app.post("/ingest/transcribe", response_model=TranscribeResponse)
def transcribe_video(req: TranscribeRequest):
    """收录一个新视频：本地 Whisper 转录 + 大模型生成简介/章节/标签（原 VideoListo）。

    只转录+生成，不会自动切块重建索引——新视频要进入 /ask 的检索范围，
    还需另外跑一次 `python -m clipes.chunk` 和 `python -m clipes.index`。
    """
    video_path = Path(req.video_path)
    if not video_path.exists():
        raise HTTPException(404, f"找不到文件：{video_path}")

    segments = transcribe_mod.transcribe(str(video_path))
    srt_path = video_path.with_suffix(".srt")
    transcribe_mod.generate_srt(segments, str(srt_path))

    try:
        video_meta, cost = meta_mod.generate_meta(segments)
    except RuntimeError as e:
        raise HTTPException(502, str(e))

    return TranscribeResponse(
        srt_path=str(srt_path),
        titles=video_meta.titles,
        description=video_meta.description,
        chapters=[ChapterOut(time=c.time, title=c.title) for c in video_meta.chapters],
        tags=video_meta.tags,
        warnings=meta_mod.check_chapters(video_meta),
        cost_usd=cost,
    )


class AddVideoResponse(BaseModel):
    video_id: str
    title: str
    duration_min: float
    chunks_total: int
    already_exists: bool = False


UPLOAD_HASHES = ROOT / "data/upload_hashes.json"


def existing_video_response(video):
    with CHUNKS_PATH.open(encoding="utf-8") as chunks:
        chunks_total = sum(1 for _ in chunks)
    return AddVideoResponse(
        video_id=video["id"], title=video["title"],
        duration_min=float(video["duration_min"]),
        chunks_total=chunks_total,
        already_exists=True,
    )


def restore_file(path, original):
    if original is None:
        path.unlink(missing_ok=True)
    else:
        path.write_bytes(original)


@app.post("/ingest/add_video", response_model=AddVideoResponse)
async def add_video(
    file: UploadFile = File(...),
    channel: str = Form(...),
    topic: str = Form(""),
    url: str = Form(""),
):
    """用户自己导入一个视频：转录 + AI 生成标题 + 增量写入索引。

    导入完成后这个视频立刻可以被 /ask 检索到。视频本身不会保留在仓库里，
    导入的视频目录和转录字幕保存在本机。
    """
    try:
        url = ingest_mod.validate_source_url(url)
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    if not channel.strip():
        raise HTTPException(422, "频道 / 来源名称不能为空")
    if duplicate := ingest_mod.find_video_by_url(url):
        return existing_video_response(duplicate)

    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    suffix = Path(file.filename or "video.mp4").suffix or ".mp4"
    video_path = None
    try:
        with tempfile.NamedTemporaryFile(dir=UPLOADS_DIR, suffix=suffix, delete=False) as tmp:
            video_path = Path(tmp.name)
            digest = hashlib.sha256()
            while block := file.file.read(1024 * 1024):
                digest.update(block)
                tmp.write(block)
    except Exception:
        if video_path is not None:
            video_path.unlink(missing_ok=True)
        raise
    file_hash = digest.hexdigest()
    srt_staging = video_path.with_suffix(".srt")

    try:
        hashes = json.loads(UPLOAD_HASHES.read_text()) if UPLOAD_HASHES.exists() else {}
        if existing_id := hashes.get(file_hash):
            if existing := ingest_mod.load_videos().get(existing_id):
                return existing_video_response(existing)

        segments = transcribe_mod.transcribe(str(video_path))
        if not segments:
            raise HTTPException(422, "没有识别出任何内容，确认视频里有西语语音")
        transcribe_mod.generate_srt(segments, str(srt_staging))
        parsed = ingest_mod.parse_srt(srt_staging)
        if duplicate := ingest_mod.find_video_by_transcript(parsed):
            return existing_video_response(duplicate)

        try:
            video_meta, _cost = meta_mod.generate_meta(segments)
        except RuntimeError as e:
            raise HTTPException(502, str(e)) from e

        video_id = ingest_mod.next_video_id()
        srt_path = TRANSCRIPTS_DIR / f"{video_id}.srt"
        if srt_path.exists():
            raise HTTPException(409, f"{video_id} 的字幕文件已存在，请先核对视频库")
        for entry in parsed:
            entry.update(video_id=video_id, channel=channel.strip(),
                         title=video_meta.titles[0], url=url)
        new_chunks = chunk_mod.chunk_video(parsed)
        model, collection = get_model_col()
        original_csv = LOCAL_VIDEOS_CSV.read_bytes() if LOCAL_VIDEOS_CSV.exists() else None
        original_chunks = CHUNKS_PATH.read_bytes() if CHUNKS_PATH.exists() else None
        original_hashes = UPLOAD_HASHES.read_bytes() if UPLOAD_HASHES.exists() else None
        ids = [chunk["chunk_id"] for chunk in new_chunks]

        try:
            index_mod.add_chunks(model, collection, new_chunks)
            os.replace(srt_staging, srt_path)
            ingest_mod.append_video_row(
                video_id, channel=channel.strip(), title=video_meta.titles[0],
                duration_min=round(segments[-1]["end"] / 60, 1),
                topic=topic.strip(), url=url, notes="用户导入",
            )
            with CHUNKS_PATH.open("a", encoding="utf-8") as output:
                for chunk in new_chunks:
                    output.write(json.dumps(chunk, ensure_ascii=False) + "\n")
            hashes[file_hash] = video_id
            UPLOAD_HASHES.write_text(json.dumps(hashes, indent=2), encoding="utf-8")
            chunks_total = collection.count()
        except Exception as e:
            rollback_errors = []
            for action in (
                lambda: collection.delete(ids=ids),
                lambda: srt_path.unlink(missing_ok=True),
                lambda: restore_file(LOCAL_VIDEOS_CSV, original_csv),
                lambda: restore_file(CHUNKS_PATH, original_chunks),
                lambda: restore_file(UPLOAD_HASHES, original_hashes),
            ):
                try:
                    action()
                except Exception as rollback_error:
                    rollback_errors.append(str(rollback_error))
            if rollback_errors:
                raise HTTPException(
                    500, "导入失败，自动恢复未完成；请检查视频库和索引。"
                    f"原因：{e}；恢复错误：{'; '.join(rollback_errors)}",
                ) from e
            raise HTTPException(500, f"导入未完成，已恢复原数据：{e}") from e

        return AddVideoResponse(
            video_id=video_id, title=video_meta.titles[0],
            duration_min=round(segments[-1]["end"] / 60, 1),
            chunks_total=chunks_total,
        )
    finally:
        video_path.unlink(missing_ok=True)
        srt_staging.unlink(missing_ok=True)


# 构建后的 React 页面与 API 同源运行；开发时仍可用 Vite 的 /api 代理。
FRONTEND_DIST = ROOT / "frontend" / "dist"
if FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIST, html=True), name="frontend")
