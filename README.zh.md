<img src="assets/banner.svg" alt="ClipES" width="100%"/>

# ClipES

> 把西语 AI 科普视频变成一个能问答的知识库——提问即答,带时间戳出处,点开直接跳到视频对应时刻。

[Español](README.es.md) ｜ 中文（当前）

---

## 这是什么

[VideoListo](https://github.com/Lnnkun/VideoListo)（本地 Whisper 转录 + LLM 生成简介/章节/标签）和 [VideoBusca](https://github.com/Lnnkun/VideoBusca)（Embedding + 向量库 + RAG 问答,回答准确率 53%,如实记录)是两个独立的学习阶段项目。ClipES 把它们合并成一个产品:

- **后端**：FastAPI 提供 `/ask` 问答和 `/ingest/add_video` 导入，导入完成后即可检索新视频。
- **前端**:React + TypeScript 网页，提供问答、视频库和导入流程；旧 Streamlit 页面仍可作为备用入口

## 背后的产品判断

做这个整合之前,想清楚过"这东西到底解决谁的什么问题"——不是"西语视频创作者"(最初的设想,后来发现站不住脚),而是:

> 当我在做项目、卡在一个具体概念上时,想要快速拿到一个精准、有可信来源的答案,而不是在 YouTube 里漫无目的翻视频、拖进度条找那 30 秒。

ClipES 现在的形态(问一个具体问题 → 拿到带时间戳出处的回答)就是直接服务这个场景的,不多不少。

## 架构
```
clipes/                共用的 Python 包
  config.py             路径、模型名、集合名
  ingest.py             读取视频目录和字幕
  chunk.py              切成 30-60 秒的块
  index.py              向量化，存入 Chroma
  search.py             全库语义检索前 10 块，可补同视频的下一块
  ask.py                RAG 问答（原 VideoBusca）
  transcribe.py         本地 Whisper 转录（原 VideoListo）
  meta.py               LLM 生成简介/章节/标签（原 VideoListo）

api.py                  FastAPI 后端，统一包装上面两条流水线
frontend/               React + TypeScript + Vite 前端
streamlit_app.py        旧版 Streamlit 前端，保留备用
```

## 环境准备
- macOS（Apple Silicon）、Python 3.12、FFmpeg、Node.js（22.13 以上的 22.x 或 24.x）和 pnpm。

```bash
brew install python@3.12 ffmpeg node pnpm
/opt/homebrew/opt/python@3.12/bin/python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

复制 `.env.example` 为 `.env`，填入：
```
OPENROUTER_API_KEY=你的 key
MODEL=deepseek/deepseek-v4.1-flash-1017
CLIPES_INCLUDE_NEXT_CHUNK=1
```

## 使用方法
```bash
source .venv/bin/activate

# 1. 建索引（已有 data/transcripts/*.srt，首次运行前必须做一次）
python -m clipes.chunk
python -m clipes.index

# 2. 首次使用或前端代码更新后，构建网页
cd frontend
pnpm install --frozen-lockfile
pnpm run build
cd ..

# 3. 启动产品（网页和 API 共用同一个本地服务）
python -m uvicorn api:app --reload
```

浏览器打开 http://127.0.0.1:8000 即可使用。API 文档在 http://127.0.0.1:8000/docs。前端开发时可在另一个终端进入 `frontend/` 并运行 `pnpm run dev`，访问 http://127.0.0.1:5173；Vite 会代理 API 请求到 8000 端口。旧 Streamlit 页面仍可用 `python -m streamlit run streamlit_app.py` 启动。

首次完成环境准备与前端构建后，也可以在 Finder 中双击 `start.command` 启动并打开网页。

网页「智能问答」统一把有出处的视频依据与视频之外的补充分析分开显示。提问时可搜索整个视频库，或在视频库中点「针对这个视频提问」只检索该视频。后端原有严格模式仍供固定题集评估使用。最近的问题只保存在当前浏览器的本地存储中。

在「导入视频」页选择本地视频，并填写频道名称；原视频链接可选。填写 YouTube 链接后，问答出处可以跳到对应时间。相同链接或相同文件再次上传时会显示已收录的视频，不会重新转录或调用 AI。导入失败不会将半成品加入视频库。

上传页的百分比只表示文件传输进度；后续转录、生成与索引目前使用等待状态，不显示虚构的完成百分比。字幕和索引保存在本机；提问时检索到的片段会发送给 `.env` 中配置的回答模型。

## 相邻字幕和复测

全库问答默认从语义检索前 10 块出发，为每块补上同一视频紧接着的字幕块（如有），并去重。把 `.env` 中的 `CLIPES_INCLUDE_NEXT_CHUNK` 设为 `0` 后重启服务，即可切回只用语义检索结果。单视频问答按时间排列已选中的片段。

2026 年 11 月 25 日，用固定 v4 的 27 道题进行严格问答复测。两轮共享同一份 681 块的本机索引，并使用 `deepseek/deepseek-v4.1-flash-1017` 回答和评分。

| 指标 | 关闭相邻字幕 | 开启相邻字幕 |
|---|---:|---:|
| 有答案题正确数（自动评分） | 11/19 | 13/19 |
| 正确拒答 | 8/8 | 8/8 |
| 至少命中一处标准证据 | 14/19 | 17/19 |
| 问答中位耗时（检索和生成） | 1.94 秒 | 2.28 秒 |

人工复核发现，开启组的 q04 漏掉了淘汰其余策略的理由。只校正该题后，开启组为 **12/19**，低于 **14/19** 的目标。两组跨视频题完整命中均为 **0/8**。[评估记录](eval/README.md)

在项目根目录激活 Python 环境并建好索引后，可用以下命令复测。两轮会通过 OpenRouter 生成和评分，可能产生费用。请使用你有权发送给该服务的语料。

```bash
export JUDGE_MODEL=deepseek/deepseek-v4.1-flash-1017
CLIPES_INCLUDE_NEXT_CHUNK=0 python -m clipes.evaluate --questions eval/questions_v4.json --tag neighbor_off
CLIPES_INCLUDE_NEXT_CHUNK=1 python -m clipes.evaluate --questions eval/questions_v4.json --tag neighbor_on
```

全新克隆包含 20 条视频目录记录，其中 19 条有字幕，可生成 658 个检索块。本机评估索引另含两条后来导入的视频，其中私人视频 v27 的片段未发送。导入目录 `data/videos.local.csv`、新导入的字幕、索引和逐题评估输出保存在本机，使用仓库随附语料复测时，成绩可能不同。

## 已知限制

- 跨视频问题可能漏掉证据。有些问题即使证据齐全，生成回答也会漏掉要点，或把具体说法归到相邻的时间点。
- 正确的 YouTube 时间参数已实测。该次测试遇到登录要求，实际从指定秒数起播待验证。
- 浏览器已验证重复导入。当前版本的全新视频首导、上传进度和失败提示仍待补验。

## 和前两个项目的关系
- **VideoListo**：记录"转录 + 生成 YouTube 简介"这一步怎么做的，独立仓库保留
- **VideoBusca**：记录"检索 + RAG 问答 + 自动评估"这一步怎么做的，独立仓库保留
- **ClipES**：把两条流水线合并成一个能跑起来的完整产品，是这条学习路径目前的收尾
