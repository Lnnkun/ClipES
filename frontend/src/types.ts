export type AnswerMode = 'strict' | 'discussion'

export interface Citation {
  video_id: string
  channel: string
  title: string
  url: string
  start: number
  score: number
  label: string
  timestamped_url: string
}

export interface AskResponse {
  answer: string
  citations: Citation[]
  search_seconds: number
  generate_seconds: number
}

export interface Video {
  id: string
  topic_id?: string
  topic?: string
  channel: string
  title: string
  url?: string
  duration_min: string | number
  notes?: string
}

export interface AddVideoResponse {
  video_id: string
  title: string
  duration_min: number
  chunks_total: number
  already_exists: boolean
}

export interface RecentQuestion {
  question: string
  mode: AnswerMode
  video_id?: string
  at: number
}
