"""Offline retrieval probe: embed a chunk with short neighboring context.

The experimental Chroma collection exists only in memory. Retrieved windows
are expanded back to original subtitle chunks before evidence is measured.
"""

import json
import time
import uuid

import chromadb

from clipes.config import CHUNKS_PATH, ROOT
from clipes.evaluate import retrieval_check_evidence
from clipes.search import load, search


BATCH = 16


def windows_for(chunks):
    by_video = {}
    for chunk in chunks:
        by_video.setdefault(chunk["video_id"], []).append(chunk)
    windows = {}
    for video_chunks in by_video.values():
        for index, center in enumerate(video_chunks):
            neighbors = video_chunks[max(0, index - 1):index + 2]
            previous = video_chunks[index - 1]["text"][:260] if index else ""
            following = (video_chunks[index + 1]["text"][:260]
                         if index + 1 < len(video_chunks) else "")
            embedding_text = (f"Fragmento: {center['text']}\n"
                              f"Contexto anterior: {previous}\n"
                              f"Contexto siguiente: {following}")
            windows[center["chunk_id"]] = (neighbors, embedding_text)
    return windows


def make_collection(model, chunks, windows):
    client = chromadb.EphemeralClient()
    collection = client.create_collection(
        "window_probe_" + uuid.uuid4().hex[:12],
        configuration={"hnsw": {"space": "cosine"}},
    )
    for offset in range(0, len(chunks), BATCH):
        batch = chunks[offset:offset + BATCH]
        texts = [windows[chunk["chunk_id"]][1] for chunk in batch]
        vectors = model.encode(texts, batch_size=BATCH,
                               normalize_embeddings=True)
        collection.add(
            ids=[chunk["chunk_id"] for chunk in batch],
            embeddings=vectors.tolist(),
            documents=[chunk["text"] for chunk in batch],
            metadatas=[{
                "video_id": chunk["video_id"],
                "channel": chunk["channel"],
                "title": chunk["title"],
                "url": chunk.get("url", ""),
                "start": chunk["start"],
                "end": chunk["end"],
            } for chunk in batch],
        )
    return collection


def expand(hits, windows):
    selected = []
    seen = set()
    for hit in hits:
        for chunk in windows[hit["chunk_id"]][0]:
            cid = chunk["chunk_id"]
            if cid not in seen:
                selected.append(chunk)
                seen.add(cid)
    return selected


def main():
    chunks = [json.loads(line) for line in CHUNKS_PATH.open(encoding="utf-8")]
    questions = [
        question for question in json.loads(
            (ROOT / "eval/questions_v3.json").read_text(encoding="utf-8")
        )["questions"]
        if question["type"] in ("single", "cross")
    ]
    model, original = load()
    if original.count() != len(chunks):
        raise RuntimeError("正式索引与字幕块数量不一致，请先核对数据")

    windows = windows_for(chunks)
    started = time.perf_counter()
    experimental = make_collection(model, chunks, windows)
    print(f"独立内存索引：{experimental.count()} 个窗口，"
          f"建索引 {time.perf_counter() - started:.1f} 秒")

    records = []
    for question in questions:
        old = search(model, original, question["question"], k=10)
        centers = search(model, experimental, question["question"], k=10)
        pool = expand(centers, windows)
        final = expand(centers[:3], windows)
        old_any, old_all = retrieval_check_evidence(question, old)
        pool_any, pool_all = retrieval_check_evidence(question, pool)
        final_any, final_all = retrieval_check_evidence(question, final)
        print(f"{question['id']}: 证据 {int(old_any)}→{int(pool_any)}→"
              f"{int(final_any)}；全部 {int(old_all)}→{int(pool_all)}→"
              f"{int(final_all)}；最终 {len(final)} 块")
        records.append({
            "id": question["id"], "type": question["type"],
            "old_any": old_any, "pool_any": pool_any, "final_any": final_any,
            "old_all": old_all, "pool_all": pool_all, "final_all": final_all,
            "old_ids": [hit["chunk_id"] for hit in old],
            "center_ids": [hit["chunk_id"] for hit in centers],
            "pool_ids": [hit["chunk_id"] for hit in pool],
            "final_ids": [hit["chunk_id"] for hit in final],
        })

    print("\n===== 检索汇总（原前10 → 窗口候选 → 最终不超过9块）=====")
    for key in ("any", "all"):
        values = [sum(record[f"{stage}_{key}"] for record in records)
                  for stage in ("old", "pool", "final")]
        print(f"证据{key}: {values[0]}/19 → {values[1]}/19 → {values[2]}/19")
    cross = [record for record in records if record["type"] == "cross"]
    values = [sum(record[f"{stage}_all"] for record in cross)
              for stage in ("old", "pool", "final")]
    print(f"跨视频全部证据: {values[0]}/8 → {values[1]}/8 → {values[2]}/8")
    output = ROOT / "eval/results/context_window_probe.json"
    output.write_text(json.dumps(records, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print("已保存：", output)


if __name__ == "__main__":
    main()
