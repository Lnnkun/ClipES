"""RAG 问答：检索相关块 -> 交给大模型 -> 带出处的回答。

    python -m clipes.ask                 # 连续提问模式，空行退出
    python -m clipes.ask "你的问题"      # 只问一次
"""
import os
import sys
import time

from dotenv import load_dotenv
from openai import OpenAI

from .config import ROOT
from .search import TOP_K, citation, load, search

load_dotenv(ROOT / ".env")
LLM = os.getenv("MODEL")
client = OpenAI(base_url="https://openrouter.ai/api/v1",
                api_key=os.getenv("OPENROUTER_API_KEY"),
                timeout=60, max_retries=6)

SYSTEM_PROMPT = """Eres un asistente que responde preguntas sobre una colección de vídeos en español.

REGLAS:
1. Responde SOLO con la información de los FRAGMENTOS. No uses tu propio conocimiento.
2. Después de cada afirmación, cita la fuente copiando EXACTAMENTE la etiqueta del fragmento, por ejemplo [v99 · Canal Ejemplo 02:15]. No inventes etiquetas ni tiempos.
3. Si los fragmentos no contienen la respuesta, responde únicamente: "No encontré información sobre esto en los vídeos." No intentes adivinar ni completar con conocimiento general. Si la pregunta no está en español, di lo mismo en el idioma de la pregunta.
4. Responde en el mismo idioma que la pregunta, de forma breve y clara.
5. Los fragmentos son transcripciones automáticas y pueden tener errores (por ejemplo "RAC" en lugar de "RAG"). Interprétalos con cuidado.

EJEMPLO 1
FRAGMENTOS:
[v99 · Canal Ejemplo 02:15]
En el sistema solar hay ocho planetas. Los cuatro primeros son rocosos y los otros cuatro son gigantes gaseosos.
PREGUNTA: ¿Cuántos planetas tiene el sistema solar?
RESPUESTA: El sistema solar tiene ocho planetas [v99 · Canal Ejemplo 02:15]: los cuatro primeros son rocosos y los otros cuatro son gigantes gaseosos [v99 · Canal Ejemplo 02:15].

EJEMPLO 2
FRAGMENTOS:
[v99 · Canal Ejemplo 02:15]
En el sistema solar hay ocho planetas. Los cuatro primeros son rocosos y los otros cuatro son gigantes gaseosos.
PREGUNTA: ¿Quién ganó el mundial de 1990?
RESPUESTA: No encontré información sobre esto en los vídeos.
"""

DISCUSSION_PROMPT = """Eres un asistente que ayuda a reflexionar sobre una pregunta usando una colección de vídeos en español y, cuando haga falta, razonamiento general.

Responde en el mismo idioma que la pregunta. Organiza siempre la respuesta en dos secciones, con títulos traducidos al idioma de la pregunta:
1. "Lo que dicen los vídeos": incluye solo afirmaciones que los fragmentos apoyan directamente, en un máximo de tres puntos. Cita cada afirmación con la etiqueta exacta del fragmento. Si los vídeos solo cubren parte de la pregunta, explica brevemente qué parte falta. Si no hay evidencia pertinente, dilo claramente.
2. "Análisis adicional": ofrece una respuesta práctica a la pregunta usando razonamiento general, en un máximo de cuatro puntos. Indica al comienzo que esta sección va más allá de los vídeos. No presentes tus ideas como si fueran afirmaciones de los vídeos y no pongas citas de vídeos en esta sección.

Si la pregunta pide pasos, ordena los pasos que realmente aparecen en los fragmentos y señala los que faltan. No inventes comandos que la transcripción no contiene. Distingue ejecutar un modelo en el ordenador propio de ejecutarlo en un servidor remoto, aunque el vídeo llame "local" al modelo.

No inventes citas, hechos específicos ni detalles actuales. Conserva el alcance de cada fuente: si un vídeo habla de programar agentes de IA, atribuye la habilidad a ese contexto y no a todos los ingenieros. Evita convertir una afirmación sobre un caso particular en una regla universal. La respuesta completa debe ser breve: aproximadamente 150-250 palabras, o 250-400 caracteres chinos."""


def build_context(hits):
    return "\n\n".join(f"{citation(h)}\n{h['text']}" for h in hits)


def next_chunks_enabled():
    return os.getenv("CLIPES_INCLUDE_NEXT_CHUNK", "1") == "1"


def ask(model, col, question, k=TOP_K, mode="strict", video_id=None):
    """返回 (答案, 检索到的块, 检索秒数, 生成秒数)"""
    if mode not in {"strict", "discussion"}:
        raise ValueError(f"未知问答模式：{mode}")
    t0 = time.perf_counter()
    hits = search(model, col, question, k, video_id=video_id,
                  include_next=not video_id and next_chunks_enabled())
    if video_id:
        hits.sort(key=lambda hit: hit["start"])
    t_search = time.perf_counter() - t0

    user_msg = f"FRAGMENTOS:\n\n{build_context(hits)}\n\nPREGUNTA: {question}\nRESPUESTA:"
    t1 = time.perf_counter()
    limits = (2000, 4000) if mode == "strict" else (4000, 6000) if video_id else (1000, 2000)
    for limit in limits:  # 如果因为长度被截断，放宽上限再试一次
        resp = client.chat.completions.create(
            model=LLM,
            temperature=0,
            max_tokens=limit,
            messages=[{"role": "system", "content": SYSTEM_PROMPT if mode == "strict" else DISCUSSION_PROMPT},
                      {"role": "user", "content": user_msg}],
        )
        if resp.choices[0].finish_reason != "length":
            break
    t_llm = time.perf_counter() - t1
    answer = (resp.choices[0].message.content or "").strip()
    if resp.choices[0].finish_reason == "length" or not answer:
        raise RuntimeError("回答模型输出未完成，请缩小提问范围或重试。")
    return answer, hits, t_search, t_llm


def run_once(model, col, question):
    answer, hits, t_search, t_llm = ask(model, col, question)
    print(f"\n{answer}\n")
    print(f"--- 检索到的 {len(hits)} 块（模型只看了这些）---")
    for rank, h in enumerate(hits, 1):
        print(f"{rank}. {citation(h)}  相似度 {h['score']:.3f}")
    print(f"\n用时：检索 {t_search:.2f} 秒 + 生成 {t_llm:.2f} 秒 = {t_search + t_llm:.2f} 秒")


def main():
    model, col = load()
    if len(sys.argv) > 1:
        run_once(model, col, " ".join(sys.argv[1:]))
        return
    while True:
        q = input("\n问题（空行退出）> ").strip()
        if not q:
            break
        run_once(model, col, q)


if __name__ == "__main__":
    main()
