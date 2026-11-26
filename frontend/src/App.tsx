import { useEffect, useMemo, useRef, useState } from 'react'
import type { FormEvent, KeyboardEvent } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { askQuestion, checkHealth, getVideos, safeHttpUrl, uploadVideo } from './api'
import { Icon } from './Icons'
import { localizeError, translate } from './i18n'
import type { Language } from './i18n'
import type { AddVideoResponse, AskResponse, Citation, RecentQuestion, Video } from './types'

type Page = 'ask' | 'library' | 'import'
type Health = 'checking' | 'online' | 'offline'
type ImportPhase = 'idle' | 'uploading' | 'processing'

const EXAMPLES_ZH = [
  '什么是 embedding？',
  'RAG 和微调有什么区别？',
  '怎样写出有效的 prompt？',
]
const HISTORY_KEY = 'clipes-recent-questions-v1'
const LANGUAGE_KEY = 'clipes-language-v1'

function readLanguage(): Language {
  try { return localStorage.getItem(LANGUAGE_KEY) === 'es' ? 'es' : 'zh' } catch { return 'zh' }
}

function readHistory(): RecentQuestion[] {
  try {
    const value: unknown = JSON.parse(localStorage.getItem(HISTORY_KEY) || '[]')
    if (!Array.isArray(value)) return []
    return value.filter((item): item is RecentQuestion =>
      item && typeof item.question === 'string' &&
      (item.mode === 'strict' || item.mode === 'discussion') && typeof item.at === 'number',
    ).slice(0, 6)
  } catch {
    return []
  }
}

function durationText(value: string | number, language: Language): string {
  const minutes = Number(value)
  if (!Number.isFinite(minutes)) return translate(language, '时长未知')
  if (minutes >= 60) return `${Math.floor(minutes / 60)} ${translate(language, '小时')} ${Math.round(minutes % 60)} ${translate(language, '分钟')}`
  return `${Math.round(minutes)} ${translate(language, '分钟')}`
}

function fileSize(bytes: number): string {
  return bytes >= 1024 * 1024
    ? `${(bytes / 1024 / 1024).toFixed(1)} MB`
    : `${Math.max(1, Math.round(bytes / 1024))} KB`
}

function timeStamp(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds))
  const minutes = Math.floor(whole / 60)
  const remainder = whole % 60
  return `${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`
}

function Brand({ language }: { language: Language }) {
  return (
    <div className="brand">
      <div className="brand-mark" aria-hidden="true"><Icon name="play" size={25} /></div>
      <div className="brand-copy"><strong>ClipES</strong><span>{translate(language, '视频知识工作台')}</span></div>
    </div>
  )
}

function SourceCard({ citation, index, used, language }: { citation: Citation; index: number; used: boolean; language: Language }) {
  const link = safeHttpUrl(citation.timestamped_url || citation.url)
  const tr = (value: string) => translate(language, value)
  return (
    <article className={`source-card ${used ? 'source-card-used' : ''}`}>
      <div className="source-card-top">
        <span className="source-rank">{String(index + 1).padStart(2, '0')}</span>
        <span className="source-time"><Icon name="clock" size={15} /> {timeStamp(citation.start)}</span>
        {used && <span className="source-used">{tr('回答引用')}</span>}
      </div>
      <h3>{citation.title || citation.channel}</h3>
      <p>{citation.channel} <span className="source-dot">·</span> {citation.video_id}</p>
      <div className="source-card-bottom">
        <span>{tr('相似度')} {citation.score.toFixed(3)}</span>
        {link ? (
          <a href={link} target="_blank" rel="noopener noreferrer" aria-label={`${tr('打开片段')}: ${citation.title} ${timeStamp(citation.start)}`}>
            {tr('跳转原视频')} <Icon name="external" size={15} />
          </a>
        ) : <span className="muted">{tr('暂无原视频链接')}</span>}
      </div>
    </article>
  )
}

function AnswerView({ result, video, language }: { result: AskResponse; video?: Video; language: Language }) {
  const citedCount = result.citations.filter((item) => result.answer.includes(item.label)).length
  const tr = (value: string) => translate(language, value)
  return (
    <div className="results-stack" aria-live="polite">
      <section className="answer-panel">
        <div className="panel-heading">
          <div className="panel-heading-title"><span className="panel-icon"><Icon name="sparkle" size={20} /></span><div><p className="eyebrow">CLIPES ANSWER</p><h2>{tr('回答')}</h2></div></div>
          <span className="answer-mode-tag">{video ? `${tr('仅此视频')} · ${video.id}` : tr('整个视频库')}</span>
        </div>
        <div className="answer-content">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={{
            a: ({ href, children }) => {
              const url = safeHttpUrl(href)
              return url ? <a href={url} target="_blank" rel="noopener noreferrer">{children}</a> : <span>{children}</span>
            },
          }}>{result.answer || tr('没有拿到回答。')}</ReactMarkdown>
        </div>
        <div className="answer-footer">
          <span><Icon name="search" size={15} /> {tr('检索')} {result.search_seconds.toFixed(2)} {tr('秒')}</span>
          <span><Icon name="sparkle" size={15} /> {tr('生成')} {result.generate_seconds.toFixed(2)} {tr('秒')}</span>
          <span>{tr('正文引用')} {citedCount} {tr('个片段')}</span>
        </div>
      </section>

      <section className="sources-section">
        <div className="section-heading"><div><p className="eyebrow">TRACEABLE SOURCES</p><h2>{tr('检索到的片段')} <span>{result.citations.length}</span></h2></div><p>{tr('正文引用的片段已标记；可打开有来源链接的视频。')}</p></div>
        {result.citations.length ? (
          <div className="sources-grid">
            {result.citations.map((citation, index) => (
              <SourceCard key={`${citation.video_id}-${citation.start}-${index}`} citation={citation} index={index} used={result.answer.includes(citation.label)} language={language} />
            ))}
          </div>
        ) : <div className="empty-card">{tr('这次没有检索到可显示的片段。')}</div>}
      </section>
    </div>
  )
}

export default function App() {
  const [language, setLanguage] = useState<Language>(readLanguage)
  const languageRef = useRef(language)
  const tr = (value: string) => translate(language, value)
  const [page, setPage] = useState<Page>('ask')
  const [mobileMenu, setMobileMenu] = useState(false)
  const [health, setHealth] = useState<Health>('checking')
  const [videos, setVideos] = useState<Video[]>([])
  const [videosLoading, setVideosLoading] = useState(true)
  const [videosError, setVideosError] = useState('')
  const [question, setQuestion] = useState('')
  const [scope, setScope] = useState<'all' | 'video'>('all')
  const [selectedVideoId, setSelectedVideoId] = useState('')
  const [asking, setAsking] = useState(false)
  const [askError, setAskError] = useState('')
  const [answer, setAnswer] = useState<AskResponse | null>(null)
  const [answerVideoId, setAnswerVideoId] = useState('')
  const [history, setHistory] = useState<RecentQuestion[]>(readHistory)
  const [libraryQuery, setLibraryQuery] = useState('')
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [channel, setChannel] = useState('')
  const [topic, setTopic] = useState('')
  const [sourceUrl, setSourceUrl] = useState('')
  const [importPhase, setImportPhase] = useState<ImportPhase>('idle')
  const [uploadPercent, setUploadPercent] = useState(0)
  const [importError, setImportError] = useState('')
  const [importResult, setImportResult] = useState<AddVideoResponse | null>(null)
  const fileInput = useRef<HTMLInputElement>(null)
  const serviceWasOnline = useRef<boolean | null>(null)
  const videosFailed = useRef(false)

  useEffect(() => {
    languageRef.current = language
    document.documentElement.lang = language === 'es' ? 'es' : 'zh-CN'
    document.title = language === 'es' ? 'ClipES — Respuestas con fuentes' : 'ClipES — 视频里的答案'
    try { localStorage.setItem(LANGUAGE_KEY, language) } catch { /* Optional preference. */ }
  }, [language])

  async function refreshVideos() {
    setVideosLoading(true)
    try {
      setVideos(await getVideos())
      setVideosError('')
      videosFailed.current = false
    } catch (error) {
      setVideosError(localizeError(languageRef.current, error, '无法读取视频库'))
      videosFailed.current = true
    } finally {
      setVideosLoading(false)
    }
  }

  useEffect(() => {
    void refreshVideos()
    const ping = () => {
      void checkHealth().then(() => {
        const shouldReloadVideos = serviceWasOnline.current === false || videosFailed.current
        serviceWasOnline.current = true
        setHealth('online')
        if (shouldReloadVideos) void refreshVideos()
      }).catch(() => {
        serviceWasOnline.current = false
        setHealth('offline')
      })
    }
    ping()
    const interval = window.setInterval(ping, 30000)
    window.addEventListener('focus', ping)
    return () => {
      window.clearInterval(interval)
      window.removeEventListener('focus', ping)
    }
  }, [])

  const filteredVideos = useMemo(() => {
    const query = libraryQuery.trim().toLocaleLowerCase()
    return [...videos].filter((video) => {
      if (!query) return true
      return [video.id, video.title, video.channel, video.topic || '']
        .some((field) => field.toLocaleLowerCase().includes(query))
    }).sort((a, b) => Number(b.id.slice(1)) - Number(a.id.slice(1)))
  }, [videos, libraryQuery])

  const totalMinutes = videos.reduce((sum, video) => sum + (Number(video.duration_min) || 0), 0)
  const linkedVideos = videos.filter((video) => safeHttpUrl(video.url)).length
  const videosUnavailable = !!videosError && videos.length === 0
  const videosPending = videosLoading || videosUnavailable
  const importing = importPhase !== 'idle'

  function navigate(next: Page) {
    setPage(next)
    setMobileMenu(false)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const cleanQuestion = question.trim()
    if (!cleanQuestion || asking || (scope === 'video' && !selectedVideoId)) return
    const videoId = scope === 'video' ? selectedVideoId : ''
    setAsking(true)
    setAskError('')
    setAnswer(null)
    try {
      const response = await askQuestion(cleanQuestion, 'discussion', videoId)
      setAnswer(response)
      setAnswerVideoId(videoId)
      const next = [{ question: cleanQuestion, mode: 'discussion' as const, video_id: videoId, at: Date.now() }, ...history.filter((item) => item.question !== cleanQuestion)].slice(0, 6)
      setHistory(next)
      try { localStorage.setItem(HISTORY_KEY, JSON.stringify(next)) } catch { /* History is optional. */ }
    } catch (error) {
      setAskError(localizeError(language, error, '暂时无法完成回答。'))
    } finally {
      setAsking(false)
    }
  }

  function handleQuestionKey(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === 'Enter' && (event.metaKey || event.ctrlKey)) {
      event.currentTarget.form?.requestSubmit()
    }
  }

  function chooseFile(file: File | null) {
    if (file && !/\.(mp4|mov|mkv|mp3|wav|m4a)$/i.test(file.name)) {
      setSelectedFile(null)
      setImportResult(null)
      setImportError(tr('请选择 MP4、MOV、MKV、MP3、WAV 或 M4A 文件。'))
      if (fileInput.current) fileInput.current.value = ''
      return
    }
    setSelectedFile(file)
    setImportError('')
    setImportResult(null)
  }

  async function submitImport(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!selectedFile || !channel.trim() || importing) return
    if (sourceUrl.trim() && !safeHttpUrl(sourceUrl.trim())) {
      setImportError(tr('原视频链接必须是完整的 http:// 或 https:// 地址。'))
      return
    }
    setImportError('')
    setImportResult(null)
    setUploadPercent(0)
    setImportPhase('uploading')
    try {
      const result = await uploadVideo({ file: selectedFile, channel, topic, url: sourceUrl }, (percent) => {
        setUploadPercent(percent)
        if (percent >= 100) setImportPhase('processing')
      })
      setImportResult(result)
      await refreshVideos()
    } catch (error) {
      setImportError(localizeError(language, error, '导入失败，请稍后重试。'))
    } finally {
      setImportPhase('idle')
    }
  }

  return (
    <div className="app-shell">
      <aside className={`sidebar ${mobileMenu ? 'sidebar-open' : ''}`}>
        <Brand language={language} />
        <div className="sidebar-section-label">{tr('工作台').toUpperCase()}</div>
        <nav className="side-nav" aria-label={tr('主要导航')}>
          <button type="button" className={`nav-item ${page === 'ask' ? 'active' : ''}`} onClick={() => navigate('ask')}><Icon name="search" /> <span>{tr('智能问答')}</span><Icon name="arrow" size={15} className="nav-arrow" /></button>
          <button type="button" className={`nav-item ${page === 'library' ? 'active' : ''}`} onClick={() => navigate('library')}><Icon name="library" /> <span>{tr('视频库')}</span><span className="nav-count">{videosUnavailable ? '—' : videos.length}</span></button>
          <button type="button" className={`nav-item ${page === 'import' ? 'active' : ''}`} onClick={() => navigate('import')}><Icon name="upload" /> <span>{tr('导入视频')}</span><Icon name="arrow" size={15} className="nav-arrow" /></button>
        </nav>

        <div className="sidebar-divider" />
        <div className="sidebar-section-label recent-label">{tr('最近提问')}</div>
        <div className="recent-list">
          {history.length ? history.map((item) => (
            <button key={`${item.question}-${item.at}`} type="button" className="recent-item" onClick={() => { const id = item.video_id && videos.some((video) => video.id === item.video_id) ? item.video_id : ''; setQuestion(item.question); setScope(id ? 'video' : 'all'); setSelectedVideoId(id); navigate('ask') }} title={item.question}>
              <Icon name="clock" size={16} /><span>{item.question}</span>
            </button>
          )) : <p className="recent-empty">{tr('你提过的问题会保存在这台设备上。')}</p>}
        </div>

        <div className="sidebar-bottom">
          <div className="sidebar-status"><span className={`status-dot ${health}`} /><div><strong>{tr(health === 'online' ? '本地服务已连接' : health === 'offline' ? '本地服务未连接' : '正在检查服务')}</strong><small>FastAPI · 127.0.0.1:8000</small></div></div>
          <p>{tr('字幕与索引保存在本机。提问时，相关片段会发送给已配置的回答模型。')}</p>
        </div>
      </aside>

      {mobileMenu && <button className="mobile-backdrop" type="button" aria-label={tr('关闭菜单')} onClick={() => setMobileMenu(false)} />}

      <div className="main-column">
        <header className="topbar">
          <button className="mobile-menu-button" type="button" aria-label={tr(mobileMenu ? '关闭菜单' : '打开菜单')} onClick={() => setMobileMenu(!mobileMenu)}><Icon name={mobileMenu ? 'close' : 'menu'} /></button>
          <div className="topbar-breadcrumb">{tr('工作台')} <span>/</span> <strong>{tr(page === 'ask' ? '智能问答' : page === 'library' ? '视频库' : '导入视频')}</strong></div>
          <div className="topbar-actions"><div className="language-switch" role="group" aria-label={language === 'es' ? 'Idioma de la interfaz' : '界面语言'}><button type="button" lang="zh-CN" aria-pressed={language === 'zh'} className={language === 'zh' ? 'selected' : ''} onClick={() => setLanguage('zh')}>中</button><button type="button" lang="es" aria-pressed={language === 'es'} className={language === 'es' ? 'selected' : ''} onClick={() => setLanguage('es')}>ES</button></div><span className={`topbar-health ${health}`}><span className={`status-dot ${health}`} /> {tr(health === 'online' ? '服务正常' : health === 'offline' ? '连接断开' : '连接中')}</span></div>
        </header>

        <main className="main-content">
          {health === 'offline' && <div className="connection-alert" role="alert"><Icon name="alert" size={19} /><div><strong>{tr('暂时连接不到本地后端')}</strong><span>{tr('先启动 FastAPI 服务；页面会自动重试连接。')}</span></div></div>}

          {page === 'ask' && <>
            <section className="hero ask-hero">
              <div className="hero-content"><span className="hero-kicker"><span className="kicker-line" /> {language === 'es' ? 'PREGUNTA A TU BIBLIOTECA' : 'ASK YOUR LIBRARY'}</span><h1>{tr('从视频里，找到')}<br /><em>{tr('有根据的答案。')}</em></h1><p>{tr('用中文或西语提问。ClipES 会先找到相关视频片段，再给出带时间出处的回答。')}</p></div>
              <div className="hero-art" aria-hidden="true"><div className="art-orbit orbit-one" /><div className="art-orbit orbit-two" /><div className="art-core"><Icon name="play" size={46} /></div><span className="art-chip chip-one">[02:15]</span><span className="art-chip chip-two">{tr('回答')} ↗</span><span className="art-chip chip-three">RAG</span></div>
            </section>

            <section className="ask-card">
              <form onSubmit={(event) => void submitQuestion(event)}>
                <div className="ask-card-top"><label htmlFor="question">{tr('你的问题')}</label><span>{tr('支持中文 / Español')}</span></div>
                <textarea id="question" value={question} onChange={(event) => setQuestion(event.target.value)} onKeyDown={handleQuestionKey} placeholder={tr('例如：如何利用 AI 来辅助完成一个项目？')} rows={3} maxLength={1200} />
                <div className="scope-buttons" role="group" aria-label={tr('提问范围')}>
                  <button type="button" className={scope === 'all' ? 'selected' : ''} aria-pressed={scope === 'all'} onClick={() => { setScope('all'); setAnswer(null) }}><Icon name="library" size={17} /> {tr('所有视频')}</button>
                  <button type="button" className={scope === 'video' ? 'selected' : ''} aria-pressed={scope === 'video'} onClick={() => { setScope('video'); setAnswer(null) }}><Icon name="play" size={17} /> {tr('特定视频')}</button>
                </div>
                {scope === 'video' && <label className="scope-control" htmlFor="video-scope"><span>{tr('选择视频')}</span><select id="video-scope" value={selectedVideoId} onChange={(event) => { setSelectedVideoId(event.target.value); setAnswer(null) }}><option value="">{tr('请选择一个视频')}</option>{videos.map((video) => <option key={video.id} value={video.id}>{video.id} · {video.title}</option>)}</select></label>}
                <div className="ask-controls">
                  <button className="primary-button ask-submit" type="submit" disabled={asking || !question.trim() || (scope === 'video' && !selectedVideoId)}>{asking ? <><span className="button-spinner" /> {tr('正在查找')}</> : <>{tr('开始提问')} <Icon name="arrow" size={18} /></>}</button>
                </div>
                <p className="mode-help">{tr('视频依据与补充分析会分开显示。')} <span>{tr('⌘ / Ctrl + Enter 提交')}</span></p>
              </form>
            </section>

            {!answer && !asking && !askError && <section className="examples-section"><div className="section-heading"><div><p className="eyebrow">{language === 'es' ? 'EMPIEZA AQUÍ' : 'GET STARTED'}</p><h2>{tr('试着这样提问')}</h2></div></div><div className="example-grid">{EXAMPLES_ZH.map((example, index) => <button key={example} type="button" onClick={() => setQuestion(tr(example))}><span>0{index + 1}</span><strong>{tr(example)}</strong><Icon name="arrow" size={18} /></button>)}</div></section>}
            {asking && <div className="processing-card" role="status"><div className="processing-visual"><span /><span /><span /></div><div><strong>{tr('正在视频库中查找相关片段')}</strong><p>{tr('找到证据后会生成回答，并附上可追溯的出处。')}</p></div></div>}
            {askError && <div className="message-card error" role="alert"><Icon name="alert" /><div><strong>{tr('这次没能完成回答')}</strong><p>{askError}</p></div></div>}
            {answer && <AnswerView result={answer} video={videos.find((video) => video.id === answerVideoId)} language={language} />}
          </>}

          {page === 'library' && <>
            <section className="page-heading"><span className="hero-kicker"><span className="kicker-line" /> {language === 'es' ? 'TU COLECCIÓN' : 'YOUR COLLECTION'}</span><h1>{tr('每一个片段，')}<br /><em>{tr('都有它的来处。')}</em></h1><p>{tr('浏览已经收录的视频。选择有来源链接的视频，可回到原始内容。')}</p></section>
            <div className="stats-grid"><div className="stat-card"><span>{tr('已收录视频')}</span><strong>{videosPending ? '—' : videos.length}</strong><Icon name="library" size={23} /></div><div className="stat-card"><span>{tr('视频总时长')}</span><strong>{videosPending ? '—' : `${Math.round(totalMinutes)} ${tr('分钟')}`}</strong><Icon name="clock" size={23} /></div><div className="stat-card"><span>{tr('可打开原视频')}</span><strong>{videosPending ? '—' : linkedVideos}</strong><Icon name="external" size={23} /></div></div>
            <section className="library-panel"><div className="library-toolbar"><div><p className="eyebrow">{language === 'es' ? 'VIDEOTECA' : 'VIDEO LIBRARY'}</p><h2>{tr('视频目录')} <span>{videosPending ? '—' : filteredVideos.length}</span></h2></div><div className="library-actions"><label className="search-input"><Icon name="search" size={18} /><input value={libraryQuery} onChange={(event) => setLibraryQuery(event.target.value)} placeholder={tr('搜索标题、频道或主题')} aria-label={tr('搜索视频库')} /></label><button className="icon-button" type="button" aria-label={tr('刷新视频库')} title={tr('刷新视频库')} onClick={() => void refreshVideos()}><Icon name="refresh" size={18} /></button></div></div>
              {videosError && <div className="inline-error" role="alert">{videosError}</div>}
              {videosLoading ? <div className="empty-card">{tr('正在读取视频库…')}</div> : videosUnavailable ? null : filteredVideos.length ? <div className="video-grid">{filteredVideos.map((video) => { const link = safeHttpUrl(video.url); return <article className="video-card" key={video.id}><div className="video-cover"><span className="cover-id">{video.id}</span><div className="cover-play"><Icon name="play" size={30} /></div><span className="cover-duration">{durationText(video.duration_min, language)}</span></div><div className="video-body"><div className="video-meta"><span>{video.channel}</span>{video.topic && <span className="topic-pill">{video.topic}</span>}</div><h3>{video.title}</h3><div className="video-card-footer">{link ? <a href={link} target="_blank" rel="noopener noreferrer">{tr('打开原视频')} <Icon name="external" size={15} /></a> : <span>{tr('未填写原视频链接')}</span>}<span>{video.id}</span></div><button className="video-ask-button" type="button" onClick={() => { setScope('video'); setSelectedVideoId(video.id); setQuestion(''); setAnswer(null); navigate('ask') }}>{tr('针对这个视频提问')} <Icon name="arrow" size={15} /></button></div></article> })}</div> : <div className="empty-card">{tr(libraryQuery ? '没有找到匹配的视频。换一个关键词试试。' : '视频库还没有内容。可以先导入一段视频。')}</div>}
            </section>
          </>}

          {page === 'import' && <>
            <section className="page-heading"><span className="hero-kicker"><span className="kicker-line" /> {language === 'es' ? 'AMPLÍA TU BIBLIOTECA' : 'GROW YOUR LIBRARY'}</span><h1>{tr('把新视频，')}<br /><em>{tr('变成可查的知识。')}</em></h1><p>{tr('上传西语视频或音频。完成转录、生成标题和建索引后，就能马上提问。')}</p></section>
            <div className="import-layout"><section className="import-panel"><div className="import-panel-heading"><div><p className="eyebrow">{language === 'es' ? 'NUEVA IMPORTACIÓN' : 'NEW IMPORT'}</p><h2>{tr('导入一个视频')}</h2></div><span className="step-badge">01 / 03</span></div><form onSubmit={(event) => void submitImport(event)}>
              <label className={`drop-zone ${selectedFile ? 'has-file' : ''}`} htmlFor="video-file" onDragOver={(event) => event.preventDefault()} onDrop={(event) => { event.preventDefault(); if (!importing) chooseFile(event.dataTransfer.files[0] || null) }}><input ref={fileInput} id="video-file" type="file" accept=".mp4,.mov,.mkv,.mp3,.wav,.m4a" disabled={importing} onChange={(event) => chooseFile(event.target.files?.[0] || null)} /><span className="drop-icon"><Icon name={selectedFile ? 'file' : 'upload'} size={27} /></span>{selectedFile ? <><strong>{selectedFile.name}</strong><small>{fileSize(selectedFile.size)} · {tr('点击可更换文件')}</small></> : <><strong>{tr('点击选择，或拖放文件到这里')}</strong><small>{language === 'es' ? 'MP4, MOV, MKV, MP3, WAV, M4A' : 'MP4、MOV、MKV、MP3、WAV、M4A'}</small></>}</label>
              <div className="form-grid"><div className="form-field"><label htmlFor="channel">{tr('频道 / 来源名称')} <span>*</span></label><input id="channel" value={channel} onChange={(event) => setChannel(event.target.value)} placeholder={tr('例如：我的频道')} required disabled={importing} /></div><div className="form-field"><label htmlFor="topic">{tr('主题')} <span className="optional">{tr('可选')}</span></label><input id="topic" value={topic} onChange={(event) => setTopic(event.target.value)} placeholder={tr('例如：AI 工程实践')} disabled={importing} /></div></div>
              <div className="form-field"><label htmlFor="source-url">{tr('原视频链接')} <span className="optional">{tr('可选')}</span></label><div className="input-with-icon"><Icon name="link" size={18} /><input id="source-url" type="url" value={sourceUrl} onChange={(event) => setSourceUrl(event.target.value)} placeholder="https://www.youtube.com/watch?v=..." disabled={importing} /></div><small>{tr('填写 YouTube 链接后，问答出处可直接跳转到对应时间。')}</small></div>
              {importing && <div className="upload-progress" role="status"><div className="upload-progress-text"><strong>{tr(importPhase === 'uploading' ? '正在传输文件' : '文件已传输，正在处理视频')}</strong><span>{importPhase === 'uploading' ? `${uploadPercent}%` : tr('请保持页面打开')}</span></div><div className={`progress-track ${importPhase === 'processing' ? 'indeterminate' : ''}`}><span style={importPhase === 'uploading' ? { width: `${uploadPercent}%` } : undefined} /></div><p>{tr(importPhase === 'uploading' ? '这里显示的是文件传输进度。' : '转录、标题生成和建索引可能需要几分钟；后端目前不提供逐步进度。')}</p></div>}
              {importError && <div className="message-card error compact" role="alert"><Icon name="alert" size={20} /><div><strong>{tr('导入未完成')}</strong><p>{importError}</p></div></div>}
              {importResult && <div className={`message-card ${importResult.already_exists ? 'notice' : 'success'} compact`} role="status"><Icon name="check" size={20} /><div><strong>{tr(importResult.already_exists ? '这个视频已收录' : '导入成功')}</strong><p>{importResult.video_id} · {importResult.title}{language === 'es' ? '. ' : '。'}{importResult.already_exists ? tr('无需重复转录。') : `${tr('当前索引共')} ${importResult.chunks_total} ${tr('个片段')}`}</p><button type="button" className="text-action" onClick={() => navigate('ask')}>{tr('去提问')} <Icon name="arrow" size={15} /></button></div></div>}
              <button className="primary-button import-submit" type="submit" disabled={!selectedFile || !channel.trim() || importing}>{importing ? <><span className="button-spinner" /> {tr('正在导入')}</> : <>{tr('开始导入')} <Icon name="arrow" size={18} /></>}</button>
            </form></section>
            <aside className="import-aside"><div className="aside-card"><span className="aside-icon"><Icon name="layers" size={23} /></span><p className="eyebrow">{language === 'es' ? 'CÓMO FUNCIONA' : 'HOW IT WORKS'}</p><h3>{tr('上传之后会发生什么？')}</h3><ol><li><span>01</span><div><strong>{tr('转录语音')}</strong><p>{tr('Whisper 在本机把视频中的语音转成带时间的字幕。')}</p></div></li><li><span>02</span><div><strong>{tr('生成内容信息')}</strong><p>{tr('配置的 AI 模型根据字幕生成标题等信息。')}</p></div></li><li><span>03</span><div><strong>{tr('加入知识库')}</strong><p>{tr('字幕分块并写入索引，完成后即可在问答中检索。')}</p></div></li></ol></div><div className="aside-note"><Icon name="alert" size={19} /><p>{tr('同一个链接或相同文件再次上传时，会返回已有视频，不会重复转录或调用 AI。视频原文件不会保留在知识库中。')}</p></div></aside></div>
          </>}
        </main>
        <footer className="app-footer"><span>ClipES <span className="footer-separator">/</span> {tr('让知识回到视频发生的那一刻')}</span><span>{tr('本地知识库 · macOS')}</span></footer>
      </div>
    </div>
  )
}
