"""自动评估：跑 eval/questions.json 里的题，统计各项指标。

    python src\\evaluate.py --tag baseline             # 全部题
    python src\\evaluate.py --tag test --ids q01,q31   # 只跑指定题（调试用）
结果保存在 eval\\results\\<tag>_<时间>.json 和 .csv
"""
import argparse
import csv
import json
import math
import os
import re
import statistics
import unicodedata
from datetime import datetime

from .ask import LLM, ask, client
from .config import ROOT
from .search import load

QUESTIONS_PATH = ROOT / "eval" / "questions.json"
RESULTS_DIR = ROOT / "eval" / "results"
JUDGE_MODEL = os.getenv("JUDGE_MODEL") or LLM  # ask.py 已经读过 .env

JUDGE_PROMPT = """You are a strict grader for a question-answering system.
You receive a QUESTION, the REFERENCE KEY POINTS (what a correct answer should contain), optional GRADING NOTES, and the SYSTEM ANSWER.
Judge only the content of the SYSTEM ANSWER against the key points.
- "correct": it conveys all the essential key points (wording may differ), or satisfies the grading notes.
- "partial": it conveys some essential points but misses or contradicts others.
- "incorrect": it misses the main point, contradicts the key points, or refuses to answer.
Ignore citation tags such as [v14 · Channel 01:30]. Do not reward length.
Reply with JSON only: {"verdict": "correct" | "partial" | "incorrect", "reason": "one short sentence in Chinese"}"""

CITE_RE = re.compile(r"\[(v\d+)\b[^\]]*?(\d{1,3}):(\d{2})\]")
REFUSAL = "no encontré información"


def is_refusal(answer):
    """整个答案就是拒答（以拒答句开头）。
    先回答一部分、最后补一句"没找到"的混合答案，不算拒答。"""
    return answer.strip().lower().startswith(REFUSAL)

def to_sec(v):
    """'04:44' / '1:04:44' / 284 -> 秒"""
    if isinstance(v, (int, float)):
        return float(v)
    sec = 0.0
    for part in str(v).split(":"):
        sec = sec * 60 + float(part)
    return sec


def source_hit(chunk, src_sec, tol):
    """标准出处落在这一块里，或这一块的开始时间离它不超过 tol 秒"""
    return chunk["start"] <= src_sec <= chunk["end"] or abs(chunk["start"] - src_sec) <= tol


def gold_sources(q):
    return [s for s in q["sources"] if not s.get("optional")]


def retrieval_check(q, hits):
    tol = q.get("tolerance_sec", 45)
    found = [any(h["video_id"] == s["video_id"] and source_hit(h, to_sec(s["start"]), tol)
                 for h in hits) for s in gold_sources(q)]
    return any(found), all(found)



def normalize_evidence(text):
    letters = "".join(
        c for c in unicodedata.normalize("NFKD", text.lower())
        if not unicodedata.combining(c)
    )
    return " ".join(re.findall(r"[a-z0-9]+", letters))


def evidence_hit(chunk, source):
    expected = normalize_evidence(source["evidence"])
    return (
        chunk["video_id"] == source["video_id"]
        and bool(expected)
        and expected in normalize_evidence(chunk["text"])
    )


def retrieval_check_evidence(q, hits):
    found = [
        any(evidence_hit(hit, source) for hit in hits)
        for source in gold_sources(q)
    ]
    return any(found), all(found)

def check_citations(answer, hits):
    """返回 (引用总数, 有效引用数, 答案实际引用到的块)"""
    cited = []
    total = 0
    for vid, m, s in CITE_RE.findall(answer):
        total += 1
        sec = int(m) * 60 + int(s)
        match = next((h for h in hits if h["video_id"] == vid and abs(h["start"] - sec) <= 1.5), None)
        if match:
            cited.append(match)
    return total, len(cited), cited


def citation_matches_gold(q, cited_hits):
    tol = q.get("tolerance_sec", 45)
    return any(h["video_id"] == s["video_id"] and source_hit(h, to_sec(s["start"]), tol)
               for h in cited_hits for s in gold_sources(q))


def judge(q, answer):
    points = "\n".join(f"- {p}" for p in q["answer_points"])
    msg = (f"QUESTION: {q['question']}\n\nREFERENCE KEY POINTS:\n{points}\n\n"
           f"GRADING NOTES: {q.get('notes', '')}\n\nSYSTEM ANSWER:\n{answer}")
    r = client.chat.completions.create(
        model=JUDGE_MODEL, temperature=0, max_tokens=1500,
        messages=[{"role": "system", "content": JUDGE_PROMPT},
                  {"role": "user", "content": msg}])
    text = r.choices[0].message.content or ""
    m = re.search(r'"verdict"\s*:\s*"(correct|partial|incorrect)"', text)
    if not m:
        return "error", text[:100]
    reason = re.search(r'"reason"\s*:\s*"([^"]*)', text)
    return m.group(1), (reason.group(1) if reason else "")

def evaluate_one(model, col, q):
    answer, hits, t_search, t_llm = ask(model, col, q["question"])
    refused = is_refusal(answer)
    rec = {
        "id": q["id"], "type": q["type"], "question": q["question"], "answer": answer,
        "refused": refused, "total_sec": round(t_search + t_llm, 2),
        "partial_refusal": (REFUSAL in answer.lower()) and not refused,        "retrieved": [{"chunk_id": h["chunk_id"], "score": round(h["score"], 3)} for h in hits],
        "retrieval_any": None, "retrieval_all": None, "evidence_any": None, "evidence_all": None, "citation_ok": None,
        "cites_total": 0, "cites_valid": 0, "judge": None, "judge_reason": "",
        "answer_correct": None,
    }
    total, valid, cited_hits = check_citations(answer, hits)
    rec["cites_total"], rec["cites_valid"] = total, valid
    if q["type"] in ("single", "cross"):
        rec["retrieval_any"], rec["retrieval_all"] = retrieval_check(q, hits)
        rec["evidence_any"], rec["evidence_all"] = retrieval_check_evidence(q, hits)
        rec["citation_ok"] = citation_matches_gold(q, cited_hits)
        if refused:
            rec["judge"], rec["judge_reason"] = "incorrect", "refused"
        else:
            rec["judge"], rec["judge_reason"] = judge(q, answer)
        rec["answer_correct"] = bool(rec["judge"] == "correct" and rec["citation_ok"] and not refused)
    return rec


def mark(v):
    return "-" if v is None else ("✓" if v else "✗")


def summarize(results, full_run):
    ans = [r for r in results if r["type"] in ("single", "cross")]
    noa = [r for r in results if r["type"] == "no_answer"]
    cross = [r for r in ans if r["type"] == "cross"]
    times = [r["total_sec"] for r in results]
    cites_total = sum(r["cites_total"] for r in results)
    cites_valid = sum(r["cites_valid"] for r in results)

    print("\n===== 评估结果 =====")
    if ans:
        n = len(ans)
        correct = sum(r["answer_correct"] for r in ans)
        need = math.ceil(0.7 * n)
        print(f"检索命中率      {sum(r['retrieval_any'] for r in ans)}/{n}")
        print(f"证据文字命中率  {sum(r['evidence_any'] for r in ans)}/{n}")
        if cross:
            print(f"  跨视频题全部来源都命中 {sum(r['retrieval_all'] for r in cross)}/{len(cross)}")
            print(f"  跨视频题全部证据都命中 {sum(r['evidence_all'] for r in cross)}/{len(cross)}")
        print(f"评委判 correct  {sum(r['judge'] == 'correct' for r in ans)}/{n}"
              f"（partial {sum(r['judge'] == 'partial' for r in ans)}）")
        print(f"回答准确率      {correct}/{n} = {correct / n:.0%}"
              + (f"   [{'达标' if correct >= need else '未达标'}，要求 ≥ {need}]" if full_run else ""))
        print(f"有答案却整句拒答 {sum(r['refused'] for r in ans)}/{n}")
        print(f"部分回答+声明没找到 {sum(r['partial_refusal'] for r in ans)}/{n}")
    if noa:
        ok = sum(r["refused"] for r in noa)
        need = math.ceil(0.75 * len(noa))
        print(f"拒答正确率      {ok}/{len(noa)} = {ok / len(noa):.0%}"
              + (f"   [{'达标' if ok >= need else '未达标'}，要求 ≥ {need}]" if full_run else ""))
    if cites_total:
        print(f"出处有效率      {cites_valid}/{cites_total}（引用的标签真的在检索结果里）")
    med = statistics.median(times)
    print(f"速度            中位数 {med:.2f} 秒，最慢 {max(times):.2f} 秒"
          + (f"   [{'达标' if med <= 10 else '未达标'}，要求中位数 ≤ 10]" if full_run else ""))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tag", default="run")
    parser.add_argument("--ids", default=None, help="逗号分隔，如 q01,q31；不填就跑全部")
    parser.add_argument("--questions", default=str(QUESTIONS_PATH), help="题集 JSON 文件路径")
    args = parser.parse_args()

    with open(args.questions, encoding="utf-8") as f:
        questions = json.load(f)["questions"]
    full_run = args.ids is None
    if args.ids:
        wanted = set(args.ids.split(","))
        questions = [q for q in questions if q["id"] in wanted]

    model, col = load()
    print(f"回答模型：{LLM} | 评委模型：{JUDGE_MODEL} | 共 {len(questions)} 题\n")
    print(f"{'题号':<5}{'类型':<10}{'检索':<4}{'拒答':<4}{'评委':<11}{'出处':<4}{'秒':>6}")
    results = []
    for q in questions:
        rec = evaluate_one(model, col, q)
        results.append(rec)
        print(f"{rec['id']:<5}{rec['type']:<10}{mark(rec['retrieval_any']):<5}"
              f"{mark(rec['refused']):<5}{(rec['judge'] or '-'):<12}"
              f"{mark(rec['citation_ok']):<5}{rec['total_sec']:>6.1f}")

    summarize(results, full_run)

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = RESULTS_DIR / f"{args.tag}_{stamp}"
    with open(f"{base}.json", "w", encoding="utf-8") as f:
        json.dump({"tag": args.tag, "answer_model": LLM, "judge_model": JUDGE_MODEL,
                   "results": results}, f, ensure_ascii=False, indent=2)
    cols = ["id", "type", "question", "answer", "refused", "partial_refusal", "retrieval_any",
            "evidence_any", "evidence_all", "citation_ok", "judge", "judge_reason", "total_sec"]
    with open(f"{base}.csv", "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols + ["human_verdict"])  # 最后一列留给你人工填写
        for r in results:
            w.writerow([r[c] for c in cols] + [""])
    print(f"\n已保存：{base}.json / .csv")


if __name__ == "__main__":
    main()