"""Test answers for questions whose retrieval changed under hybrid search."""
import json
from pathlib import Path

from sklearn.feature_extraction.text import TfidfVectorizer

import clipes.ask as ask_module
from clipes.evaluate import evaluate_one
from clipes.search import load, search as semantic_search


chunks = [json.loads(line) for line in open("data/chunks.jsonl")]
by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
index_by_id = {chunk["chunk_id"]: i for i, chunk in enumerate(chunks)}

vectorizer = TfidfVectorizer(
    analyzer="char_wb", ngram_range=(3, 5),
    strip_accents="unicode", lowercase=True,
)
text_matrix = vectorizer.fit_transform(chunk["text"] for chunk in chunks)


def hybrid_search(model, collection, question, k=10, video_id=None, *, include_next=False):
    semantic = semantic_search(model, collection, question, k=k, video_id=video_id)
    scores = (vectorizer.transform([question]) @ text_matrix.T).toarray()[0]
    lexical = [chunks[int(i)] for i in scores.argsort()[-k:][::-1]]

    combined = {}
    for ranked in (semantic, lexical):
        for rank, hit in enumerate(ranked, 1):
            cid = hit["chunk_id"]
            combined[cid] = combined.get(cid, 0) + 1 / (60 + rank)

    semantic_scores = {hit["chunk_id"]: hit["score"] for hit in semantic}
    results = []
    for cid in sorted(combined, key=combined.get, reverse=True)[:k]:
        hit = dict(by_id[cid])
        hit["score"] = semantic_scores.get(cid, float(scores[index_by_id[cid]]))
        results.append(hit)
    return results


def main():
    # Reuse the existing answer and grading pipeline for this process only.
    ask_module.search = hybrid_search
    questions = {q["id"]: q for q in json.load(open("eval/questions.json"))["questions"]}
    baseline = {
        r["id"]: r
        for r in json.load(open("eval/results/mac_20videos_baseline_20261113_072012.json"))["results"]
    }
    model, collection = load()
    results = []
    for qid in ("q09", "q11", "q19", "q29"):
        result = evaluate_one(model, collection, questions[qid])
        results.append(result)
        old = baseline[qid]
        print(f'{qid}: 回答正确 {old["answer_correct"]} → {result["answer_correct"]}; '
              f'评委 {old["judge"]} → {result["judge"]}; '
              f'用时 {result["total_sec"]:.2f} 秒')

    output = Path("eval/results/hybrid_targeted.json")
    output.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(f"已保存：{output}")


if __name__ == "__main__":
    main()
