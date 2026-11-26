import type { AddVideoResponse, AnswerMode, AskResponse, Video } from './types'

// Vite 开发服务器代理 /api；正式构建与 FastAPI 同源，无需前缀。
const API_PREFIX = import.meta.env.DEV ? '/api' : ''

function detailMessage(body: unknown, fallback: string): string {
  if (body && typeof body === 'object' && 'detail' in body) {
    const detail = body.detail
    if (typeof detail === 'string') return detail
  }
  return fallback
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${API_PREFIX}${path}`, options)
  } catch {
    throw new Error('无法连接本地后端。请确认 ClipES 服务已启动。')
  }
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    throw new Error(detailMessage(body, `请求失败（HTTP ${response.status}）`))
  }
  return body as T
}

export function checkHealth(): Promise<{ status: string }> {
  return request('/health')
}

export function getVideos(): Promise<Video[]> {
  return request('/videos')
}

export function askQuestion(question: string, mode: AnswerMode, videoId?: string): Promise<AskResponse> {
  return request('/ask', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ question, mode, video_id: videoId || null }),
  })
}

export interface UploadFields {
  file: File
  channel: string
  topic: string
  url: string
}

export function uploadVideo(
  fields: UploadFields,
  onTransfer: (percent: number) => void,
): Promise<AddVideoResponse> {
  const data = new FormData()
  data.append('file', fields.file)
  data.append('channel', fields.channel.trim())
  data.append('topic', fields.topic.trim())
  data.append('url', fields.url.trim())

  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', `${API_PREFIX}/ingest/add_video`)
    xhr.timeout = 30 * 60 * 1000
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        onTransfer(Math.round((event.loaded / event.total) * 100))
      }
    }
    xhr.onerror = () => reject(new Error('上传连接中断。请确认本地后端仍在运行。'))
    xhr.ontimeout = () => reject(new Error('处理超时。请检查后端日志，再到视频库确认是否已收录。'))
    xhr.onload = () => {
      let body: unknown = null
      try {
        body = JSON.parse(xhr.responseText)
      } catch {
        // The server may return a plain-text error page.
      }
      if (xhr.status < 200 || xhr.status >= 300) {
        reject(new Error(detailMessage(body, `导入失败（HTTP ${xhr.status}）`)))
        return
      }
      resolve(body as AddVideoResponse)
    }
    xhr.send(data)
  })
}

export function safeHttpUrl(value?: string): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.href : null
  } catch {
    return null
  }
}
