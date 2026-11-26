"""Offline comparison: route questions through grounded section summaries.

The summary index is computed in memory. A section hit expands to its original
subtitle chunks for evidence checks; no answer API or production DB is used.
"""

import argparse
import json

import numpy as np
import torch
from sentence_transformers import SentenceTransformer

from clipes.config import CHUNKS_PATH, MODEL_NAME, ROOT
from clipes.evaluate import retrieval_check_evidence


SUMMARIES = ROOT / "eval/results/section_summaries.json"
BASELINE = ROOT / "eval/results/v2_mac_baseline_20261113_114838.json"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids", help="Comma-separated IDs; default all answerable questions")
    parser.add_argument("--sections", type=int, default=3,
                        help="Number of summary sections to retrieve")
    args = parser.parse_args()
    if not 1 <= args.sections <= 10:
        parser.error("--sections must be 1–10")

    chunks = {c["chunk_id"]: c for c in map(json.loads, CHUNKS_PATH.open())}
    sections = list(json.loads(SUMMARIES.read_text()).values())
    questions = [
        q for q in json.loads((ROOT / "eval/questions_v3.json").read_text())["questions"]
        if q["type"] in ("single", "cross")
    ]
    if args.ids:
        wanted = {item.strip() for item in args.ids.split(",")}
        questions = [q for q in questions if q["id"] in wanted]
    baseline = {
        result["id"]: result
        for result in json.loads(BASELINE.read_text())["results"]
    }

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    print(f"本地向量设备：{device}")
    model = SentenceTransformer(MODEL_NAME, device=device)
    section_texts = [
        section["summary"] + "\n" + "\n".join(section["search_questions"])
        for section in sections
    ]
    section_vectors = np.asarray(model.encode(section_texts, normalize_embeddings=True))
    question_vectors = np.asarray(model.encode(
        [question["question"] for question in questions], normalize_embeddings=True
    ))
    scores = question_vectors @ section_vectors.T

    records = []
    for question, row in zip(questions, scores):
        ranked_indices = np.argsort(-row)
        chosen = [sections[int(i)] for i in ranked_indices[:args.sections]]
        candidate_ids = list(dict.fromkeys(
            cid for section in chosen for cid in section["chunk_ids"]
        ))
        candidate = [chunks[cid] for cid in candidate_ids]
        original = [chunks[hit["chunk_id"]]
                    for hit in baseline[question["id"]]["retrieved"]]
        old_any, old_all = retrieval_check_evidence(question, original)
        new_any, new_all = retrieval_check_evidence(question, candidate)
        print(f"{question['id']}: 证据 {int(old_any)}→{int(new_any)}；"
              f"全部 {int(old_all)}→{int(new_all)}；"
              f"段落 {','.join(s['video_id'] + '_' + str(s['section_no']) for s in chosen)}；"
              f"原字幕候选 {len(candidate)} 块")
        if question["id"] in ("q09", "q27"):
            top = [(sections[int(i)]["video_id"],
                    sections[int(i)]["section_no"], round(float(row[int(i)]), 3))
                   for i in ranked_indices[:5]]
            print("  前5段落：", top)
        records.append({
            "id": question["id"], "type": question["type"],
            "old_any": old_any, "old_all": old_all,
            "new_any": new_any, "new_all": new_all,
            "section_ids": [f"{s['video_id']}_{s['section_no']:03d}" for s in chosen],
            "candidate_ids": candidate_ids,
        })

    cross = [r for r in records if r["type"] == "cross"]
    print("\n===== 段落路由汇总 =====")
    print(f"证据至少一处：{sum(r['old_any'] for r in records)}/{len(records)}"
          f" → {sum(r['new_any'] for r in records)}/{len(records)}")
    print(f"全部证据：{sum(r['old_all'] for r in records)}/{len(records)}"
          f" → {sum(r['new_all'] for r in records)}/{len(records)}")
    print(f"跨视频全部证据：{sum(r['old_all'] for r in cross)}/{len(cross)}"
          f" → {sum(r['new_all'] for r in cross)}/{len(cross)}")
    output = ROOT / "eval/results/section_route_probe.json"
    output.write_text(json.dumps(records, ensure_ascii=False, indent=2))
    print("已保存：", output)


if __name__ == "__main__":
    main()
