"""Find where each question's gold evidence ranks in semantic search."""

import argparse
import json
from pathlib import Path

from clipes.evaluate import evidence_hit, gold_sources
from clipes.search import load, search


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids", default="q19,q22", help="Comma-separated question IDs")
    args = parser.parse_args()
    ids = [item.strip() for item in args.ids.split(",") if item.strip()]
    questions = {
        q["id"]: q
        for q in json.loads(Path("eval/questions_v3.json").read_text())["questions"]
    }
    model, collection = load()
    for qid in ids:
        q = questions[qid]
        hits = search(model, collection, q["question"], k=collection.count())
        print(f"\n{qid}: {q['question']}")
        for source in gold_sources(q):
            found = next(
                ((rank, hit) for rank, hit in enumerate(hits, 1)
                 if evidence_hit(hit, source)),
                None,
            )
            if found:
                rank, hit = found
                print(f"  {source['video_id']} {source['start']}: "
                      f"排名 {rank}, 相似度 {hit['score']:.3f}, "
                      f"块 {hit['chunk_id']}")
            else:
                print(f"  {source['video_id']} {source['start']}: 证据不在索引中")


if __name__ == "__main__":
    main()
