<img src="assets/banner.svg" alt="ClipES" width="100%"/>

# ClipES

> Convierte vídeos de divulgación de IA en español en una base de conocimiento consultable: pregunta y obtén respuesta, con fuente y minuto exacto, con enlace directo a ese momento del vídeo.

Español (actual) ｜ [中文](README.zh.md)

---

## Qué es

[VideoListo](https://github.com/Lnnkun/VideoListo) (transcripción local con Whisper + generación de metadatos con LLM) y [VideoBusca](https://github.com/Lnnkun/VideoBusca) (embeddings + base vectorial + RAG, 53% de precisión de respuesta, reportado con honestidad) son dos proyectos de aprendizaje independientes. ClipES los une en un solo producto:

- **Backend** · FastAPI ofrece `/ask` para preguntas y `/ingest/add_video` para importar vídeos y poder consultarlos al terminar la importación.
- **Frontend**: una aplicación React + TypeScript para preguntas, videoteca e importación; la página Streamlit anterior sigue disponible como alternativa

## La decisión de producto detrás de esto

Antes de hacer esta integración, se pensó bien "a quién sirve esto realmente" — no a "creadores de vídeos en español" (la idea inicial, que no se sostenía), sino a:

> Cuando estoy construyendo un proyecto y me atasco en un concepto concreto, quiero una respuesta precisa y con fuente fiable, en vez de buscar a ciegas en YouTube y mover la barra de progreso esperando encontrar esos 30 segundos.

La forma actual de ClipES (preguntar algo concreto → recibir una respuesta con cita y minuto exacto) sirve exactamente a ese momento, ni más ni menos.

## Arquitectura
```
clipes/                paquete Python compartido
  config.py             rutas, nombre del modelo, colección
  ingest.py             lee el catálogo y los subtítulos
  chunk.py              trocea en bloques de 30-60s
  index.py              genera embeddings, indexa en Chroma
  search.py             10 primeros fragmentos y opción de añadir el siguiente de cada vídeo
  ask.py                preguntas y respuestas RAG (antes VideoBusca)
  transcribe.py         transcripción local con Whisper (antes VideoListo)
  meta.py               LLM genera descripción/capítulos/etiquetas (antes VideoListo)

api.py                  backend FastAPI, envuelve ambos flujos
frontend/               frontend React + TypeScript + Vite
streamlit_app.py        frontend Streamlit anterior, disponible como alternativa
```

## Instalación
- macOS (Apple Silicon), Python 3.12, FFmpeg, Node.js (22.x a partir de 22.13, o 24.x) y pnpm.

```bash
brew install python@3.12 ffmpeg node pnpm
/opt/homebrew/opt/python@3.12/bin/python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Copiar `.env.example` como `.env` y rellenar:
```
OPENROUTER_API_KEY=tu_clave
MODEL=deepseek/deepseek-v4.1-flash-1017
CLIPES_INCLUDE_NEXT_CHUNK=1
```

## Uso
```bash
source .venv/bin/activate

# 1. Construir el índice (data/transcripts/*.srt ya incluido; necesario antes del primer uso)
python -m clipes.chunk
python -m clipes.index

# 2. Compilar la interfaz por primera vez o después de modificarla
cd frontend
pnpm install --frozen-lockfile
pnpm run build
cd ..

# 3. Arrancar el producto (interfaz y API en el mismo servicio local)
python -m uvicorn api:app --reload
```

Abrir http://127.0.0.1:8000. La documentación de la API está en http://127.0.0.1:8000/docs. Para desarrollar el frontend, ejecutar `pnpm run dev` dentro de `frontend/` en otra terminal y abrir http://127.0.0.1:5173; Vite envía las llamadas a la API al puerto 8000. La interfaz Streamlit anterior se puede iniciar con `python -m streamlit run streamlit_app.py`.

Después de preparar el entorno y compilar el frontend por primera vez, también se puede abrir `start.command` desde Finder para iniciar ClipES y abrir la página.

En «Preguntas», cada respuesta separa la evidencia citada de los vídeos del análisis adicional. Puedes buscar en toda la videoteca o elegir «Preguntar sobre este video» en una tarjeta para limitar las fuentes a ese vídeo. El modo estricto original sigue disponible en la API para la evaluación con el conjunto fijo de preguntas.

En «Importar vídeo», selecciona un archivo local e indica el canal. El enlace del vídeo original es opcional; si es de YouTube, las fuentes de la respuesta pueden abrirse en el segundo correspondiente. Si el enlace o el archivo ya está registrado, ClipES muestra el vídeo existente sin volver a transcribirlo ni llamar a la IA. Una importación fallida no se añade a la videoteca.

El porcentaje de subida mide solo la transferencia del archivo; la transcripción, la generación y la indexación muestran un estado de espera. Los subtítulos y el índice permanecen en este Mac; al preguntar, los fragmentos recuperados se envían al modelo configurado en `.env`.

## Fragmentos consecutivos y evaluación

Al consultar toda la videoteca, ClipES recupera los 10 primeros fragmentos por similitud, añade el siguiente fragmento del mismo vídeo cuando existe y elimina duplicados. Para volver a usar solo los resultados de la búsqueda semántica, cambia `CLIPES_INCLUDE_NEXT_CHUNK` a `0` en `.env` y reinicia el servicio. Las consultas sobre un solo vídeo ordenan por tiempo los fragmentos seleccionados.

El 25 de noviembre de 2026 se evaluaron las mismas 27 preguntas del conjunto v4 en modo estricto. Ambas pruebas usaron el mismo índice local de 681 fragmentos y `deepseek/deepseek-v4.1-flash-1017` para responder y puntuar.

| Métrica | Opción desactivada | Opción activada |
|---|---:|---:|
| Respuestas correctas (evaluación automática) | 11/19 | 13/19 |
| Abstenciones correctas | 8/8 | 8/8 |
| Preguntas con al menos una evidencia de referencia recuperada | 14/19 | 17/19 |
| Mediana de tiempo de respuesta (búsqueda y generación) | 1,94 s | 2,28 s |

La revisión manual de q04 detectó que la respuesta con la opción activada omitía por qué se descartaban las otras estrategias. Al corregir solo esa pregunta, la puntuación queda en **12/19**, por debajo del objetivo de **14/19**. En ambas pruebas se recuperaron todas las evidencias en **0 de 8** preguntas que requerían varios vídeos. [Registro de evaluación](eval/README.md)

Con el entorno Python activado y el índice construido, ejecuta estos comandos desde la raíz. Ambas pruebas usan OpenRouter para generar y puntuar las respuestas y pueden tener un coste. Usa material que tengas permiso para enviar a ese servicio.

```bash
export JUDGE_MODEL=deepseek/deepseek-v4.1-flash-1017
CLIPES_INCLUDE_NEXT_CHUNK=0 python -m clipes.evaluate --questions eval/questions_v4.json --tag neighbor_off
CLIPES_INCLUDE_NEXT_CHUNK=1 python -m clipes.evaluate --questions eval/questions_v4.json --tag neighbor_on
```

Un clon nuevo incluye 20 entradas en el catálogo, 19 con subtítulos, que generan 658 fragmentos. El índice evaluado incluía dos vídeos importados después. Los fragmentos del vídeo privado v27 quedaron fuera de las solicitudes. El catálogo de importaciones `data/videos.local.csv`, los subtítulos importados, el índice y los resultados por pregunta se guardan en local. Las puntuaciones pueden variar al repetir la prueba con el corpus incluido en el repositorio.

## Limitaciones conocidas

- En preguntas que requieren varios vídeos pueden faltar evidencias. Incluso con las evidencias disponibles, una respuesta puede omitir un punto o atribuirlo a una marca de tiempo vecina.
- Se comprobó que el enlace de YouTube llevaba el tiempo correcto. La prueba pidió iniciar sesión y quedó pendiente confirmar que el vídeo comienza en ese segundo.
- Se verificó la detección de importaciones duplicadas desde el navegador. Queda pendiente comprobar en esta versión la primera importación de un vídeo nuevo, el progreso de subida y los mensajes de error.

## Relación con los dos proyectos anteriores
- **VideoListo**: documenta cómo se hizo "transcribir + generar la descripción de YouTube"; repositorio independiente, se mantiene
- **VideoBusca**: documenta cómo se hizo "búsqueda + respuesta RAG + evaluación automática"; repositorio independiente, se mantiene
- **ClipES**: une ambos flujos en un producto que funciona de verdad; es el cierre actual de este camino de aprendizaje
