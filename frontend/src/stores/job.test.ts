import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as jobsApi from '../api/jobs'
import type { JobInfo } from '../types/project'
import { JobCanceledError, JobFailedError, useJobStore } from './job'

vi.mock('../api/jobs', () => ({
  startStep: vi.fn(),
  getJob: vi.fn(),
  getActiveJob: vi.fn(),
  cancelJob: vi.fn(),
  retryJob: vi.fn(),
}))

class FakeEventSource {
  static last: FakeEventSource | null = null
  url: string
  closed = false
  private listeners = new Map<string, Array<(ev: Event) => void>>()

  constructor(url: string) {
    this.url = url
    FakeEventSource.last = this
  }

  addEventListener(type: string, cb: (ev: Event) => void): void {
    const list = this.listeners.get(type) ?? []
    list.push(cb)
    this.listeners.set(type, list)
  }

  close(): void {
    this.closed = true
  }

  emit(type: string, data?: unknown): void {
    const ev =
      data === undefined
        ? new Event(type)
        : new MessageEvent(type, { data: JSON.stringify(data) })
    for (const cb of this.listeners.get(type) ?? []) cb(ev)
  }
}

function jobInfo(status: JobInfo['status'], extra: Partial<JobInfo> = {}): JobInfo {
  return {
    id: 'j1',
    projectId: 'p1',
    step: 'research',
    status,
    params: {},
    result: null,
    error: null,
    attempts: 1,
    maxAttempts: 3,
    ...extra,
  }
}

describe('job store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
    FakeEventSource.last = null
    vi.stubGlobal('EventSource', FakeEventSource)
    vi.mocked(jobsApi.startStep).mockResolvedValue({
      job_id: 'j1',
      job: jobInfo('queued'),
    })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('runs a job, tracks progress and resolves on done', async () => {
    const store = useJobStore()
    const p = store.run('p1', 'research', { verify: true })
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    expect(jobsApi.startStep).toHaveBeenCalledWith('p1', 'research', { verify: true })
    expect(store.busyFor('p1')).toBe(true)
    const es = FakeEventSource.last!

    es.emit('progress', { message: '正在检索', index: 0, total: 3 })
    expect(store.activeFor('p1')?.message).toBe('正在检索 (1/3)')
    expect(store.activeFor('p1')?.progress?.index).toBe(0)

    es.emit('retry', { attempt: 1, maxAttempts: 3, error: '超时' })
    expect(store.activeFor('p1')?.status).toBe('retrying')
    expect(store.activeFor('p1')?.message).toContain('第 1/3 次尝试失败')

    es.emit('progress', { message: '正在整理资料' })
    expect(store.activeFor('p1')?.message).toBe('正在整理资料')

    es.emit('done', { ok: true })
    await expect(p).resolves.toBeUndefined()
    expect(store.busyFor('p1')).toBe(false)
    expect(store.activeFor('p1')).toBeNull()
    expect(es.closed).toBe(true)
  })

  it('rejects with JobCanceledError on the canceled event', async () => {
    const store = useJobStore()
    const p = store.run('p1', 'research')
    const expectation = expect(p).rejects.toBeInstanceOf(JobCanceledError)
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    FakeEventSource.last!.emit('canceled', {})
    await expectation
    expect(store.busyFor('p1')).toBe(false)
  })

  it('rejects with JobFailedError on a named error event', async () => {
    const store = useJobStore()
    const p = store.run('p1', 'outline')
    const expectation = expect(p).rejects.toMatchObject({
      name: 'JobFailedError',
      message: '缺少 API Key',
    })
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    FakeEventSource.last!.emit('error', { error: '缺少 API Key' })
    await expectation
    await expect(p).rejects.toBeInstanceOf(JobFailedError)
    expect(store.busyFor('p1')).toBe(false)
  })

  it('falls back to polling job state on a connection error', async () => {
    vi.mocked(jobsApi.getJob).mockResolvedValue({ job: jobInfo('succeeded') })
    const store = useJobStore()
    const p = store.run('p1', 'content')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    // 连接错误是没有 data 的普通 Event
    FakeEventSource.last!.emit('error')
    await expect(p).resolves.toBeUndefined()
    expect(jobsApi.getJob).toHaveBeenCalledWith('j1')
    expect(store.busyFor('p1')).toBe(false)
  })

  it('reports failure discovered by the polling fallback', async () => {
    vi.mocked(jobsApi.getJob).mockResolvedValue({
      job: jobInfo('failed', { error: '模型报错' }),
    })
    const store = useJobStore()
    const p = store.run('p1', 'content')
    const expectation = expect(p).rejects.toThrow('模型报错')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    FakeEventSource.last!.emit('error')
    await expectation
    expect(store.busyFor('p1')).toBe(false)
  })

  it('refuses to start a second job while one is active', async () => {
    const store = useJobStore()
    const p = store.run('p1', 'research')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    await expect(store.run('p1', 'outline')).rejects.toThrow('该项目已有任务在进行中')
    FakeEventSource.last!.emit('done', {})
    await p
  })

  it('cancels the active job and tolerates an already-finished job', async () => {
    vi.mocked(jobsApi.cancelJob).mockResolvedValue({ job: jobInfo('canceled') })
    const store = useJobStore()
    const p = store.run('p1', 'research')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    await store.cancel('p1')
    expect(jobsApi.cancelJob).toHaveBeenCalledWith('j1')
    expect(store.activeFor('p1')?.message).toBe('正在取消…')
    FakeEventSource.last!.emit('canceled', {})
    await expect(p).rejects.toBeInstanceOf(JobCanceledError)

    // 任务已结束时后端会报“已结束”，不应再抛给界面
    vi.mocked(jobsApi.cancelJob).mockRejectedValue(new Error('任务已结束'))
    FakeEventSource.last = null
    const p2 = store.run('p1', 'research')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    await expect(store.cancel('p1')).resolves.toBeUndefined()
    FakeEventSource.last!.emit('done', {})
    await p2
  })

  it('resumes an active job after a reload and replays progress', async () => {
    vi.mocked(jobsApi.getActiveJob).mockResolvedValue({
      job: jobInfo('running', { id: 'j9', projectId: 'p1', step: 'content' }),
    })
    const store = useJobStore()
    const attached = store.resume('p1')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    expect(jobsApi.getActiveJob).toHaveBeenCalledWith('p1')
    expect(store.busyFor('p1')).toBe(true)
    expect(store.activeFor('p1')?.jobId).toBe('j9')
    expect(store.activeFor('p1')?.step).toBe('content')
    const es = FakeEventSource.last!
    expect(es.url).toBe('/api/jobs/j9/events')
    es.emit('progress', { message: '正在撰写第 1 节', index: 0, total: 2 })
    expect(store.activeFor('p1')?.message).toBe('正在撰写第 1 节 (1/2)')
    es.emit('done', {})
    const res = await attached
    expect(res?.step).toBe('content')
    await res?.done
    expect(store.busyFor('p1')).toBe(false)
  })

  it('returns null when there is no active job or the query fails', async () => {
    vi.mocked(jobsApi.getActiveJob).mockResolvedValue({ job: null })
    const store = useJobStore()
    await expect(store.resume('p1')).resolves.toBeNull()
    expect(store.busyFor('p1')).toBe(false)
    vi.mocked(jobsApi.getActiveJob).mockResolvedValue({
      job: jobInfo('succeeded', { id: 'j8' }),
    })
    await expect(store.resume('p1')).resolves.toBeNull()
    vi.mocked(jobsApi.getActiveJob).mockRejectedValue(new Error('网络错误'))
    await expect(store.resume('p1')).resolves.toBeNull()
    expect(FakeEventSource.last).toBeNull()
  })

  it('keeps loading state separate per project', async () => {
    const store = useJobStore()
    const p = store.run('p1', 'research')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    const esP1 = FakeEventSource.last!
    expect(store.busyFor('p1')).toBe(true)
    expect(store.busyFor('p2')).toBe(false)

    // p1 在跑时 p2 仍然可以启动自己的任务，互不干扰
    vi.mocked(jobsApi.startStep).mockResolvedValueOnce({
      job_id: 'j2',
      job: jobInfo('queued', { id: 'j2', projectId: 'p2', step: 'outline' }),
    })
    const p2 = store.run('p2', 'outline')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBe(esP1))
    const esP2 = FakeEventSource.last!
    expect(store.busyFor('p2')).toBe(true)
    expect(store.activeFor('p2')?.jobId).toBe('j2')
    expect(store.activeFor('p1')?.jobId).toBe('j1')

    // p2 先结束，只清掉 p2 的状态
    esP2.emit('done', {})
    await p2
    expect(store.busyFor('p2')).toBe(false)
    expect(store.activeFor('p2')).toBeNull()
    expect(store.busyFor('p1')).toBe(true)
    expect(store.activeFor('p1')?.jobId).toBe('j1')
    expect(esP1.closed).toBe(false)

    esP1.emit('done', {})
    await p
    expect(store.busyFor('p1')).toBe(false)
  })

  it('does not resume while another job is already attached', async () => {
    const store = useJobStore()
    const p = store.run('p1', 'research')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    await expect(store.resume('p1')).resolves.toBeNull()
    expect(jobsApi.getActiveJob).not.toHaveBeenCalled()
    FakeEventSource.last!.emit('done', {})
    await p
  })
})
