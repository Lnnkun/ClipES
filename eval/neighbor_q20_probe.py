"""Probe whether adding each retrieved chunk's next neighbor helps answers."""
import argparse
import json
from pathlib import Path

import clipes.ask as ask_module
from clipes.evaluate import evaluate_one, summarize
from clipes.search import load, search as semantic_search


chunks = {c["chunk_id"]: c for c in map(json.loads, open("data/chunks.jsonl"))}
neighbor_limit = 10
neighbor_layout = "interleave"


def search_with_next(model, collection, question, k=10, video_id=None, *, include_next=False):
    hits = semantic_search(model, collection, question, k=k, video_id=video_id)
    expanded = [] if neighbor_layout == "interleave" else list(hits)
    neighbors = []
    seen = set() if neighbor_layout == "interleave" else {h["chunk_id"] for h in hits}
    for rank, hit in enumerate(hits, 1):
        if hit["chunk_id"] not in seen:
            expanded.append(hit)
            seen.add(hit["chunk_id"])
        if rank > neighbor_limit:
            continue
        video_id, number = hit["chunk_id"].rsplit("_", 1)
        next_id = f"{video_id}_{int(number) + 1:04d}"
        if next_id in chunks and next_id not in seen:
            neighbor = dict(chunks[next_id])
            neighbor["score"] = hit["score"]
            if neighbor_layout == "interleave":
                expanded.append(neighbor)
            else:
                neighbors.append(neighbor)
            seen.add(next_id)
    return expanded + neighbors


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids", default="q20", help="Comma-separated question IDs, or all")
    parser.add_argument("--neighbors", type=int, default=10,
                        help="Add the next chunk for only the first N semantic hits")
    parser.add_argument("--layout", choices=("interleave", "append"),
                        default="interleave", help="Where to place neighboring chunks")
    args = parser.parse_args()
    if not 0 <= args.neighbors <= 10:
        parser.error("--neighbors must be between 0 and 10")
    global neighbor_limit, neighbor_layout
    neighbor_limit = args.neighbors
    neighbor_layout = args.layout
    ask_module.search = search_with_next
    questions = {q["id"]: q for q in json.load(open("eval/questions_v3.json"))["questions"]}
    ids = (list(questions) if args.ids == "all"
           else [qid.strip() for qid in args.ids.split(",") if qid.strip()])
    baseline = {
        result["id"]: result
        for result in json.load(open("eval/results/v2_mac_baseline_20261113_114838.json"))["results"]
    }
    model, collection = load()
    results = []
    for qid in ids:
        result = evaluate_one(model, collection, questions[qid])
        results.append(result)
        old = baseline[qid]
        print(f'{qid}: 证据 {result["evidence_any"]}; '
              f'回答正确 {old["answer_correct"]} → {result["answer_correct"]}; '
              f'拒答 {old["refused"]} → {result["refused"]}; '
              f'用时 {result["total_sec"]:.2f} 秒')
    output = Path(f"eval/results/neighbor_top{neighbor_limit}_{neighbor_layout}_"
                  + "_".join(ids) + ".json")
    if args.ids == "all":
        output = Path(f"eval/results/neighbor_top{neighbor_limit}_{neighbor_layout}_full_v3.json")
    output.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    if args.ids == "all":
        summarize(results, full_run=True)
    print("已保存:", output)


if __name__ == "__main__":
    main()
