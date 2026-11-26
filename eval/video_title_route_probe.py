"""Offline diagnostic: can video titles alone route questions to source videos?"""

import json

import numpy as np
from sentence_transformers import SentenceTransformer

from clipes.config import CHUNKS_PATH, MODEL_NAME, ROOT


TOP_VIDEOS = 3


def main():
    videos = {}
    for chunk in map(json.loads, CHUNKS_PATH.open(encoding="utf-8")):
        videos.setdefault(chunk["video_id"], chunk["title"])
    video_ids = list(videos)
    questions = [
        question for question in json.loads(
            (ROOT / "eval/questions_v3.json").read_text(encoding="utf-8")
        )["questions"]
        if question["type"] in ("single", "cross")
    ]

    model = SentenceTransformer(MODEL_NAME, device="mps")
    title_vectors = model.encode(
        [videos[vid] for vid in video_ids], normalize_embeddings=True
    )
    question_vectors = model.encode(
        [question["question"] for question in questions],
        normalize_embeddings=True,
    )
    similarities = np.asarray(question_vectors) @ np.asarray(title_vectors).T

    records = []
    for question, scores in zip(questions, similarities):
        order = np.argsort(-scores)
        ranked = [video_ids[int(index)] for index in order]
        selected = ranked[:TOP_VIDEOS]
        sources = {source["video_id"] for source in question["sources"]
                   if not source.get("optional")}
        any_hit = bool(sources.intersection(selected))
        all_hit = sources.issubset(selected)
        print(f"{question['id']}: 来源视频 "
              f"{','.join(sorted(sources))}；标题前{TOP_VIDEOS} "
              f"{','.join(selected)}；全部命中 {int(all_hit)}")
        if question["id"] in ("q09", "q27"):
            for position, index in enumerate(order[:5], 1):
                vid = video_ids[int(index)]
                print(f"  {position}. {vid}  相似度 {scores[int(index)]:.3f}  "
                      f"{videos[vid]}")
            for vid in sorted(sources):
                print(f"  来源 {vid} 排名 {ranked.index(vid) + 1}")
        records.append({
            "id": question["id"], "type": question["type"],
            "source_videos": sorted(sources), "ranked_videos": ranked,
            "any_top3": any_hit, "all_top3": all_hit,
        })

    cross = [record for record in records if record["type"] == "cross"]
    print("\n===== 标题选视频汇总 =====")
    print(f"至少一个来源视频进入前3："
          f"{sum(record['any_top3'] for record in records)}/{len(records)}")
    print(f"全部来源视频进入前3："
          f"{sum(record['all_top3'] for record in records)}/{len(records)}")
    print(f"跨视频全部来源进入前3："
          f"{sum(record['all_top3'] for record in cross)}/{len(cross)}")
    output = ROOT / "eval/results/video_title_route_probe.json"
    output.write_text(json.dumps(records, ensure_ascii=False, indent=2),
                      encoding="utf-8")
    print("已保存：", output)


if __name__ == "__main__":
    main()
