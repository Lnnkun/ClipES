"""Probe multi-angle retrieval on cross-video questions; never generates answers."""

import argparse
import json
import re

from clipes.ask import LLM, client
from clipes.config import ROOT
from clipes.evaluate import evidence_hit, gold_sources, retrieval_check_evidence
from clipes.search import load, search


def make_queries(questions, mode):
    payload = {q["id"]: q["question"] for q in questions}
    if mode == "hypotheses":
        instruction = (
            "Para cada pregunta, propón exactamente tres HIPÓTESIS explicativas "
            "distintas que podrían responderla. Cada hipótesis debe ser una "
            "afirmación concreta con vocabulario que podría aparecer en una "
            "transcripción. Se usarán solo como consultas de búsqueda: ninguna "
            "hipótesis se tratará como hecho sin encontrar evidencia. Evita "
            "repetir la pregunta o producir tres sinónimos."
        )
    elif mode == "facets":
        instruction = (
            "Divide cada pregunta en exactamente tres consultas de búsqueda cortas "
            "que investiguen PARTES DIFERENTES de una respuesta completa. Una puede "
            "buscar el mecanismo, otra una causa o ejemplo, y otra una comparación "
            "o condición temporal, cuando corresponda. No escribas tres sinónimos "
            "de la misma pregunta."
        )
    else:
        instruction = (
            "Para cada pregunta, escribe exactamente tres consultas de búsqueda "
            "cortas y complementarias en español. Explora mecanismos, causas o "
            "condiciones distintos que podrían aparecer en transcripciones de vídeos."
        )
    prompt = (
        instruction + " No inventes nombres de vídeos, autores o citas. "
        "Devuelve solo un objeto JSON cuyas claves sean los IDs y "
        "cuyos valores sean listas de tres cadenas.\n\nPREGUNTAS:\n"
        + json.dumps(payload, ensure_ascii=False)
    )
    diagnostics = []
    for limit in (1200, 2400):
        response = client.chat.completions.create(
            model=LLM,
            temperature=0,
            max_tokens=limit,
            messages=[{"role": "user", "content": prompt}],
        )
        choice = response.choices[0]
        raw = choice.message.content or ""
        match = re.search(r"\{.*\}", raw, re.DOTALL)
        if match:
            break
        diagnostics.append(
            f"limit={limit}, finish={choice.finish_reason}, "
            f"content_chars={len(raw)}, "
            f"reasoning_chars={len(getattr(choice.message, 'reasoning', '') or '')}, "
            f"completion_tokens={getattr(response.usage, 'completion_tokens', '?')}"
        )
    else:
        raise ValueError("Query generator returned no JSON. "
                         + "; ".join(diagnostics) + f"; text={raw[:300]!r}")
    result = json.loads(match.group())
    for q in questions:
        variants = result.get(q["id"])
        if not isinstance(variants, list) or len(variants) != 3 or not all(
            isinstance(item, str) and item.strip() for item in variants
        ):
            raise ValueError(f"Expected three queries for {q['id']}: {variants!r}")
    return result


def fuse(rankings, limit=10, per_video=2):
    scores = {}
    by_id = {}
    for query_index, hits in enumerate(rankings):
        weight = 2 if query_index == 0 else 1
        for rank, hit in enumerate(hits, 1):
            cid = hit["chunk_id"]
            scores[cid] = scores.get(cid, 0) + weight / (60 + rank)
            by_id[cid] = hit
    pool = [by_id[cid] for cid in sorted(scores, key=scores.get, reverse=True)]
    selected = []
    video_counts = {}
    for hit in pool:
        vid = hit["video_id"]
        if video_counts.get(vid, 0) < per_video:
            selected.append(hit)
            video_counts[vid] = video_counts.get(vid, 0) + 1
        if len(selected) == limit:
            break
    if len(selected) < limit:
        seen = {hit["chunk_id"] for hit in selected}
        selected.extend(hit for hit in pool if hit["chunk_id"] not in seen)
        selected = selected[:limit]
    return pool, selected


def source_positions(q, hits):
    return [
        next((rank for rank, hit in enumerate(hits, 1)
              if evidence_hit(hit, source)), None)
        for source in gold_sources(q)
    ]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids", default="q19,q22", help="Comma-separated question IDs")
    parser.add_argument("--mode", choices=("synonyms", "facets", "hypotheses"),
                        default="synonyms", help="Query generation strategy")
    parser.add_argument("--per-query", type=int, default=10,
                        help="Number of chunks retrieved for each query")
    parser.add_argument("--reuse-queries", action="store_true",
                        help="Reuse queries from a saved 10-per-query probe; no API call")
    args = parser.parse_args()
    if not 10 <= args.per_query <= 50:
        parser.error("--per-query must be between 10 and 50")
    bank = {
        q["id"]: q for q in json.loads(
            (ROOT / "eval/questions_v3.json").read_text()
        )["questions"]
    }
    ids = [item.strip() for item in args.ids.split(",") if item.strip()]
    questions = [bank[qid] for qid in ids]
    source_file = ROOT / "eval/results" / (
        "multiquery_" + args.mode + "_" + "_".join(ids) + ".json"
    )
    if args.reuse_queries:
        saved = {record["id"]: record for record in json.loads(source_file.read_text())}
        queries = {qid: saved[qid]["queries"][1:] for qid in ids}
    else:
        queries = make_queries(questions, args.mode)
    model, collection = load()
    records = []
    for q in questions:
        variants = [q["question"], *queries[q["id"]]]
        rankings = [search(model, collection, variant, k=args.per_query)
                    for variant in variants]
        pool, selected = fuse(rankings)
        baseline = rankings[0][:10]
        baseline_pos = source_positions(q, baseline)
        pool_pos = source_positions(q, pool)
        selected_pos = source_positions(q, selected)
        base_any, base_all = retrieval_check_evidence(q, baseline)
        new_any, new_all = retrieval_check_evidence(q, selected)
        print(f"\n{q['id']}：")
        for variant in variants:
            print(f"  搜索词：{variant}")
        for source, base, candidate, final in zip(
            gold_sources(q), baseline_pos, pool_pos, selected_pos
        ):
            print(f"  {source['video_id']} {source['start']}："
                  f"原前10 {base or '—'}；候选 {candidate or '—'}；"
                  f"最终前10 {final or '—'}")
        print(f"  证据命中：{int(base_any)}→{int(new_any)}；"
              f"全部证据：{int(base_all)}→{int(new_all)}；"
              f"候选块数：{len(pool)}")
        records.append({
            "id": q["id"], "queries": variants,
            "baseline": [hit["chunk_id"] for hit in baseline],
            "rankings": [[hit["chunk_id"] for hit in hits] for hits in rankings],
            "pool": [hit["chunk_id"] for hit in pool],
            "selected": [hit["chunk_id"] for hit in selected],
            "source_positions": {
                "baseline": baseline_pos,
                "pool": pool_pos,
                "selected": selected_pos,
            },
        })
    output = source_file
    if args.per_query != 10:
        output = source_file.with_name(source_file.stem + f"_k{args.per_query}.json")
    output.write_text(json.dumps(records, ensure_ascii=False, indent=2))
    print("\n已保存：", output)


if __name__ == "__main__":
    main()
