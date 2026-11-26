"""语义搜索：输入问题，返回最相关的块。

    python -m clipes.search                  # 连续提问模式，输入空行退出
    python -m clipes.search "你的问题"        # 只问一次
"""
import sys
import time
from math import hypot, sumprod
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import chromadb
import torch
from sentence_transformers import SentenceTransformer

from .chunk import fmt_time
from .config import COLLECTION, DB_PATH, MODEL_NAME

TOP_K = 10


def load():
    device = "mps" if torch.backends.mps.is_available() else "cpu"
    model = SentenceTransformer(MODEL_NAME, device=device)
    col = chromadb.PersistentClient(path=str(DB_PATH)).get_collection(COLLECTION)
    return model, col


def search(model, col, query, k=TOP_K, video_id=None, *, include_next=False):
    """返回最相关的 k 块：[{chunk_id, text, score, video_id, channel, title, url, start, end}, ...]"""
    embeddings = model.encode([query], normalize_embeddings=True).tolist()
    options = {"where": {"video_id": video_id}} if video_id else {}
    fields = ["documents", "metadatas", "distances"]
    result = col.query(query_embeddings=embeddings, n_results=k, include=fields, **options)
    hits = [
        {"chunk_id": cid, "text": doc, "score": 1 - dist, **meta}
        for cid, doc, meta, dist in zip(result["ids"][0], result["documents"][0],
                                       result["metadatas"][0], result["distances"][0])
    ]
    if not include_next or not hits:
        return hits

    next_ids = []
    for hit in hits:
        video, number = hit["chunk_id"].rsplit("_", 1)
        next_ids.append(f"{video}_{int(number) + 1:04d}")

    by_id = {hit["chunk_id"]: hit for hit in hits}
    missing_ids = [chunk_id for chunk_id in next_ids if chunk_id not in by_id]
    if missing_ids:
        neighbors = col.get(ids=missing_ids, include=["documents", "metadatas", "embeddings"], **options)
        query_vector = embeddings[0]
        query_norm = hypot(*query_vector)
        for index, cid in enumerate(neighbors["ids"]):
            vector = neighbors["embeddings"][index]
            norm = query_norm * hypot(*vector)
            score = sumprod(query_vector, vector) / norm if norm else 0.0
            by_id[cid] = {"chunk_id": cid, "text": neighbors["documents"][index],
                          "score": score, **neighbors["metadatas"][index]}

    # Match the experiment's order while keeping each chunk's own score.
    expanded = {}
    for hit, next_id in zip(hits, next_ids):
        expanded[hit["chunk_id"]] = hit
        if next_id in by_id:
            expanded[next_id] = by_id[next_id]
    return list(expanded.values())


def citation(h):
    return f"[{h['video_id']} · {h['channel']} {fmt_time(h['start'])}]"


def timestamped_url(h):
    """给一条检索结果拼出能直接跳到那个时间点的 YouTube 链接。"""
    url = h.get("url", "")
    if not url:
        return ""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host not in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        return url
    query = [(key, value) for key, value in parse_qsl(parts.query)
             if key not in {"t", "start"}]
    query.append(("t", f"{int(h['start'])}s"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path,
                       urlencode(query), parts.fragment))


def show(hits):
    for rank, h in enumerate(hits, 1):
        print(f"{rank}. {citation(h)}  相似度 {h['score']:.3f}")
        print(f"   {h['text'][:200]}...")


def main():
    model, col = load()
    if len(sys.argv) > 1:
        show(search(model, col, " ".join(sys.argv[1:])))
        return
    while True:
        q = input("\n问题（空行退出）> ").strip()
        if not q:
            break
        t0 = time.perf_counter()
        hits = search(model, col, q)
        print(f"（检索用时 {time.perf_counter() - t0:.2f} 秒）")
        show(hits)


if __name__ == "__main__":
    main()
