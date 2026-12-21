import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { cancelJob, getJob, startStep } from '../api/jobs'
import type { JobEventProgress, JobStep } from '../types/project'

export interface ActiveJob {
  jobId: string
  projectId: string
  step: JobStep
  status: 'running' | 'retrying'
  message: string
  progress: JobEventProgress | null
}

export class JobCanceledError extends Error {
  constructor() {
    super('任务已取消')
    this.name = 'JobCanceledError'
  }
}

export class JobFailedError extends Error {
  readonly jobId: string

  constructor(message: string, jobId: string) {
    super(message)
    this.name = 'JobFailedError'
    this.jobId = jobId
  }
}

function parseEvent(ev: Event): Record<string, unknown> | null {
  const data = (ev as MessageEvent).data
  if (typeof data !== 'string' || !data) return null
  try {
    return JSON.parse(data) as Record<string, unknown>
  } catch {
    return null
  }
}

export const useJobStore = defineStore('job', () => {
  const active = ref<ActiveJob | null>(null)
  const busy = computed(() => active.value !== null)

  async function watchJob(jobId: string, projectId: string, step: JobStep): Promise<void> {
    active.value = {
      jobId,
      projectId,
      step,
      status: 'running',
      message: '正在启动…',
      progress: null,
    }
    return new Promise<void>((resolve, reject) => {
      let settled = false
      const es = new EventSource(`/api/jobs/${encodeURIComponent(jobId)}/events`)
      const finish = (cb: () => void) => {
        if (settled) return
        settled = true
        es.close()
        active.value = null
        cb()
      }

      // 连接错误时 EventSource 会自动重连（带 Last-Event-ID）；这里查一次任务状态做兜底，
      // 避免任务已经结束却因为连接抖动一直等下去
      const checkTerminal = async () => {
        try {
          const { job } = await getJob(jobId)
          if (settled) return
          if (job.status === 'succeeded') finish(resolve)
          else if (job.status === 'canceled') finish(() => reject(new JobCanceledError()))
          else if (job.status === 'failed') {
            finish(() => reject(new JobFailedError(job.error || '任务失败', jobId)))
          }
        } catch {
          // 后端短暂不可达：保持等待，让 EventSource 继续重连
        }
      }

      es.addEventListener('progress', (ev) => {
        const data = parseEvent(ev)
        if (!data || !active.value) return
        const progress = data as JobEventProgress
        active.value.progress = progress
        const n = progress.total ? ` (${(progress.index ?? 0) + 1}/${progress.total})` : ''
        active.value.message = (progress.message || '处理中…') + n
      })

      es.addEventListener('retry', (ev) => {
        const data = parseEvent(ev)
        if (!data || !active.value) return
        active.value.status = 'retrying'
        active.value.message = `第 ${data.attempt}/${data.maxAttempts} 次尝试失败（${
          data.error || '临时错误'
        }），等待自动重试…`
      })

      es.addEventListener('done', () => finish(resolve))
      es.addEventListener('canceled', () => finish(() => reject(new JobCanceledError())))

      es.addEventListener('error', (ev) => {
        // 服务端发出的具名 error 事件带 data；连接错误是普通 Event，没有 data
        const data = parseEvent(ev)
        if (data) {
          finish(() => reject(new JobFailedError(String(data.error || '任务失败'), jobId)))
          return
        }
        void checkTerminal()
      })
    })
  }

  async function run(
    projectId: string,
    step: JobStep,
    params: Record<string, unknown> = {},
  ): Promise<void> {
    if (active.value) throw new Error('已有任务在进行中')
    const { job_id: jobId } = await startStep(projectId, step, params)
    await watchJob(jobId, projectId, step)
  }

  async function cancel(): Promise<void> {
    const cur = active.value
    if (!cur) return
    cur.message = '正在取消…'
    try {
      await cancelJob(cur.jobId)
    } catch (e) {
      // 任务可能刚好结束；状态以 SSE / 兜底查询为准
      if (e instanceof Error && !/已结束/.test(e.message)) throw e
    }
  }

  return { active, busy, run, cancel }
})
