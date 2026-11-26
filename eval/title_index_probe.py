"""Compare current text-only embeddings with title+text embeddings, offline.

Run from the project root:
    python -m eval.title_index_probe

The experimental Chroma collection lives only in memory. This script does not
modify the production collection or call the answer/judge API.
"""

import json
import time
import uuid

import chromadb

from clipes.config import CHUNKS_PATH, ROOT
from clipes.evaluate import retrieval_check_evidence
from clipes.search import load, search


BATCH = 16
TOP_K = 10


def make_experimental_collection(model, chunks):
    client = chromadb.EphemeralClient()
    collection = client.create_collection(
        "title_probe_" + uuid.uuid4().hex[:12],
        configuration={"hnsw": {"space": "cosine"}},
    )
    for offset in range(0, len(chunks), BATCH):
        batch = chunks[offset:offset + BATCH]
        embedding_texts = [
            f"Título del video: {chunk['title']}\n"
            f"Transcripción: {chunk['text']}"
            for chunk in batch
        ]
        vectors = model.encode(
            embedding_texts, batch_size=BATCH, normalize_embeddings=True
        )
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
        raise RuntimeError(
            f"索引与字幕块数不一致：正式索引 {original.count()}，"
            f"字幕文件 {len(chunks)}；请先核对数据。"
        )

    started = time.perf_counter()
    experimental = make_experimental_collection(model, chunks)
    print(f"独立内存索引：{experimental.count()} 块，"
          f"建索引 {time.perf_counter() - started:.1f} 秒")

    records = []
    for question in questions:
        old_hits = search(model, original, question["question"], k=TOP_K)
        new_hits = search(model, experimental, question["question"], k=TOP_K)
        old_any, old_all = retrieval_check_evidence(question, old_hits)
        new_any, new_all = retrieval_check_evidence(question, new_hits)
        print(f"{question['id']}: 证据 {int(old_any)}→{int(new_any)}；"
              f"全部证据 {int(old_all)}→{int(new_all)}")
        records.append({
            "id": question["id"],
            "type": question["type"],
            "old_evidence_any": old_any,
            "new_evidence_any": new_any,
            "old_evidence_all": old_all,
            "new_evidence_all": new_all,
            "old_hits": [hit["chunk_id"] for hit in old_hits],
            "new_hits": [hit["chunk_id"] for hit in new_hits],
        })

    print("\n===== 检索汇总 =====")
    for key in ("evidence_any", "evidence_all"):
        old = sum(record["old_" + key] for record in records)
        new = sum(record["new_" + key] for record in records)
        print(f"{key}: {old}/{len(records)} → {new}/{len(records)}")
    cross = [record for record in records if record["type"] == "cross"]
    print("跨视频全部证据:",
          f"{sum(record['old_evidence_all'] for record in cross)}/{len(cross)}"
          " → "
          f"{sum(record['new_evidence_all'] for record in cross)}/{len(cross)}")
    output = ROOT / "eval/results/title_index_probe.json"
    output.write_text(json.dumps(records, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print("已保存：", output)


if __name__ == "__main__":
    main()
