"""Build grounded, time-bounded section summaries for retrieval experiments.

Pilot: python -m eval.section_summary_probe --videos v07,v26
Results are private under eval/results; production indexes are untouched.
"""

import argparse
import json
from collections import defaultdict

from pydantic import BaseModel, ConfigDict, ValidationError

from clipes.ask import LLM, client
from clipes.config import CHUNKS_PATH, ROOT


SECTION_SECONDS = 180
OUTPUT = ROOT / "eval/results/section_summaries.json"


class SectionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    summary: str
    search_questions: list[str]


def sections_for(chunks):
    sections = defaultdict(list)
    for chunk in chunks:
        sections[(chunk["video_id"], int(chunk["start"] // SECTION_SECONDS))].append(chunk)
    return sections


def make_summary(video_id, section_no, chunks):
    lines = "\n".join(
        f"[{chunk['start'] / 60:.1f}–{chunk['end'] / 60:.1f} min] {chunk['text']}"
        for chunk in chunks
    )
    prompt = (
        "Resume SOLO esta sección de una transcripción automática en español. "
        "Escribe 2–4 frases concretas (máximo 100 palabras) que conserven "
        "conceptos, listas, causas y comparaciones importantes. Después escribe "
        "hasta 3 preguntas naturales que la sección realmente puede responder. "
        "No uses conocimientos externos ni inventes datos. Si una palabra parece "
        "mal transcrita, no afirmes una corrección sin apoyo del contexto. "
        "Responde en JSON con summary y search_questions.\n\n"
        f"VIDEO {video_id}, SECCIÓN {section_no}:\n{lines}"
    )
    for limit in (4000, 8000):
        response = client.chat.completions.create(
            model=LLM,
            temperature=0,
            max_tokens=limit,
            messages=[{"role": "user", "content": prompt}],
            response_format={
                "type": "json_schema",
                "json_schema": {
                    "name": "section_summary",
                    "strict": True,
                    "schema": SectionSummary.model_json_schema(),
                },
            },
            extra_body={"provider": {"require_parameters": True}},
        )
        content = response.choices[0].message.content or ""
        if content:
            try:
                result = SectionSummary.model_validate_json(content)
                break
            except ValidationError:
                print(f"{video_id}_{section_no:03d}: JSON 不完整 "
                      f"({response.choices[0].finish_reason}, {limit} token)，重试")
        else:
            print(f"{video_id}_{section_no:03d}: 输出为空 "
                  f"({response.choices[0].finish_reason}, {limit} token)，重试")
    else:
        raise ValueError(f"{video_id} section {section_no}: 两次未返回有效 JSON")
    if not result.summary.strip():
        raise ValueError(f"{video_id} section {section_no}: invalid summary")
    result.search_questions = result.search_questions[:3]
    return result, response.usage


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--videos", default="v07,v26",
                        help="Comma-separated IDs; 'all' excludes private v27")
    args = parser.parse_args()
    chunks = [json.loads(line) for line in CHUNKS_PATH.open(encoding="utf-8")]
    sections = sections_for(chunks)
    known_videos = {video_id for video_id, _ in sections}
    selected = (known_videos - {"v27"} if args.videos == "all"
                else {item.strip() for item in args.videos.split(",") if item.strip()})
    unknown = selected - known_videos
    if unknown:
        parser.error(f"Unknown videos: {', '.join(sorted(unknown))}")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    saved = json.loads(OUTPUT.read_text()) if OUTPUT.exists() else {}
    to_make = [(vid, number, items) for (vid, number), items in sorted(sections.items())
               if vid in selected and f"{vid}_{number:03d}" not in saved]
    print(f"视频 {len(selected)} 个，已有摘要 {len(saved)} 段，本次需生成 {len(to_make)} 段")
    total_input = total_output = 0
    for vid, number, items in to_make:
        result, usage = make_summary(vid, number, items)
        key = f"{vid}_{number:03d}"
        saved[key] = {
            "video_id": vid,
            "section_no": number,
            "start": items[0]["start"],
            "end": items[-1]["end"],
            "chunk_ids": [item["chunk_id"] for item in items],
            "summary": result.summary,
            "search_questions": result.search_questions,
        }
        OUTPUT.write_text(json.dumps(saved, ensure_ascii=False, indent=2),
                          encoding="utf-8")
        total_input += getattr(usage, "prompt_tokens", 0) if usage else 0
        total_output += getattr(usage, "completion_tokens", 0) if usage else 0
        print(f"{key}: {result.summary[:105]}")
    print(f"已保存 {OUTPUT}；本次 token 输入 {total_input}，输出 {total_output}")


if __name__ == "__main__":
    main()
