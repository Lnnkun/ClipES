"""只比较检索效果；不调用回答模型。"""
import json

from sklearn.feature_extraction.text import TfidfVectorizer

from clipes.evaluate import retrieval_check
from clipes.search import load, search

chunks = [json.loads(line) for line in open("data/chunks.jsonl")]
by_id = {chunk["chunk_id"]: chunk for chunk in chunks}
questions = [
    q for q in json.load(open("eval/questions.json"))["questions"]
    if q["type"] in ("single", "cross")
]

vectorizer = TfidfVectorizer(
    analyzer="char_wb", ngram_range=(3, 5),
    strip_accents="unicode", lowercase=True,
)
text_matrix = vectorizer.fit_transform(chunk["text"] for chunk in chunks)
model, collection = load()

semantic_hits = hybrid_hits = 0
semantic_cross = hybrid_cross = 0

for q in questions:
    semantic = search(model, collection, q["question"], k=10)
    scores = (vectorizer.transform([q["question"]]) @ text_matrix.T).toarray()[0]
    lexical = [chunks[int(i)] for i in scores.argsort()[-10:][::-1]]

    combined = {}
    for ranked in (semantic, lexical):
        for rank, hit in enumerate(ranked, 1):
            cid = hit["chunk_id"]
            combined[cid] = combined.get(cid, 0) + 1 / (60 + rank)

    hybrid = [
        by_id[cid] for cid in sorted(combined, key=combined.get, reverse=True)[:10]
    ]
    old_any, old_all = retrieval_check(q, semantic)
    new_any, new_all = retrieval_check(q, hybrid)
    semantic_hits += old_any
    hybrid_hits += new_any
    if q["type"] == "cross":
        semantic_cross += old_all
        hybrid_cross += new_all
    print(f'{q["id"]}: 命中 {int(old_any)}→{int(new_any)}'
          f'，全部来源 {int(old_all)}→{int(new_all)}')

print(f"总命中：{semantic_hits}/19 → {hybrid_hits}/19")
print(f"跨视频全部来源：{semantic_cross}/8 → {hybrid_cross}/8")
