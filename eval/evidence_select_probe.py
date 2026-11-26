"""Select a small, diverse evidence set from saved retrieval candidates."""

import json
import re

from clipes.ask import LLM, client
from clipes.config import ROOT
from clipes.evaluate import evidence_hit, gold_sources, retrieval_check_evidence


def select_ids(question, pool, chunks):
    excerpts = "\n\n".join(
        f"ID: {cid}\nVIDEO: {chunks[cid]['video_id']}\n"
        f"TEXTO: {chunks[cid]['text'][:420]}"
        for cid in pool
    )
    prompt = (
        "Selecciona hasta 10 fragmentos de transcripción que, juntos, permitan "
        "responder la pregunta con razones diferentes y concretas. Prioriza "
        "mecanismos, ejemplos y explicaciones complementarias; evita duplicados "
        "y fragmentos vagos. No respondas la pregunta ni añadas información "
        "externa. Devuelve únicamente JSON: {\"ids\": [\"ID1\", ...]}.\n\n"
        f"PREGUNTA: {question}\n\nFRAGMENTOS:\n{excerpts}"
    )
    response = client.chat.completions.create(
        model=LLM,
        temperature=0,
        max_tokens=4096,
        messages=[{"role": "user", "content": prompt}],
    )
    choice = response.choices[0]
    raw = choice.message.content or ""
    match = re.search(r"\{.*\}", raw, re.DOTALL)
    if not match:
        raise ValueError(
            "Selector returned no JSON: "
            f"finish={choice.finish_reason}, content_chars={len(raw)}, "
            f"completion_tokens={getattr(response.usage, 'completion_tokens', '?')}"
        )
    ids = json.loads(match.group()).get("ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 10:
        raise ValueError(f"Selector returned invalid IDs: {ids!r}")
    invalid = [cid for cid in ids if cid not in chunks or cid not in pool]
    if invalid or len(set(ids)) != len(ids):
        raise ValueError(f"Selector returned unknown or duplicate IDs: {ids!r}")
    return ids


def main():
    qid = "q22"
    source = ROOT / "eval/results/multiquery_hypotheses_q22_k20.json"
    record = json.loads(source.read_text())[0]
    if record["id"] != qid:
        raise ValueError(f"Expected {qid} in {source}")
    pool = record["pool"][:36]
    chunks = {
        chunk["chunk_id"]: chunk
        for chunk in map(json.loads, (ROOT / "data/chunks.jsonl").open())
    }
    question = next(
        q for q in json.loads((ROOT / "eval/questions_v3.json").read_text())["questions"]
        if q["id"] == qid
    )
    ids = select_ids(question["question"], pool, chunks)
    selected = [chunks[cid] for cid in ids]
    any_hit, all_hit = retrieval_check_evidence(question, selected)
    print("选中的片段：", ", ".join(ids))
    for gold in gold_sources(question):
        rank = next((i for i, hit in enumerate(selected, 1)
                     if evidence_hit(hit, gold)), None)
        print(f"{gold['video_id']} {gold['start']}："
              f"{'第 ' + str(rank) + ' 个' if rank else '未选中'}")
    print(f"证据命中：{int(any_hit)}；全部证据：{int(all_hit)}")
    output = ROOT / "eval/results/q22_evidence_select.json"
    output.write_text(json.dumps({"id": qid, "selected": ids,
                                  "evidence_any": any_hit,
                                  "evidence_all": all_hit},
                                 ensure_ascii=False, indent=2))
    print("已保存：", output)


if __name__ == "__main__":
    main()
