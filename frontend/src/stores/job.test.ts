import { createPinia, setActivePinia } from 'pinia'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import * as jobsApi from '../api/jobs'
import type { JobInfo } from '../types/project'
import { JobCanceledError, JobFailedError, useJobStore } from './job'

vi.mock('../api/jobs', () => ({
  startStep: vi.fn(),
  getJob: vi.fn(),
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
    expect(store.busy).toBe(true)
    const es = FakeEventSource.last!

    es.emit('progress', { message: '正在检索', index: 0, total: 3 })
    expect(store.active?.message).toBe('正在检索 (1/3)')
    expect(store.active?.progress?.index).toBe(0)

    es.emit('retry', { attempt: 1, maxAttempts: 3, error: '超时' })
    expect(store.active?.status).toBe('retrying')
    expect(store.active?.message).toContain('第 1/3 次尝试失败')

    es.emit('progress', { message: '正在整理资料' })
    expect(store.active?.message).toBe('正在整理资料')

    es.emit('done', { ok: true })
    await expect(p).resolves.toBeUndefined()
    expect(store.busy).toBe(false)
    expect(store.active).toBeNull()
    expect(es.closed).toBe(true)
  })

  it('rejects with JobCanceledError on the canceled event', async () => {
    const store = useJobStore()
    const p = store.run('p1', 'research')
    const expectation = expect(p).rejects.toBeInstanceOf(JobCanceledError)
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    FakeEventSource.last!.emit('canceled', {})
    await expectation
    expect(store.busy).toBe(false)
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
    expect(store.busy).toBe(false)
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
    expect(store.busy).toBe(false)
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
    expect(store.busy).toBe(false)
  })

  it('refuses to start a second job while one is active', async () => {
    const store = useJobStore()
    const p = store.run('p1', 'research')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    await expect(store.run('p1', 'outline')).rejects.toThrow('已有任务在进行中')
    FakeEventSource.last!.emit('done', {})
    await p
  })

  it('cancels the active job and tolerates an already-finished job', async () => {
    vi.mocked(jobsApi.cancelJob).mockResolvedValue({ job: jobInfo('canceled') })
    const store = useJobStore()
    const p = store.run('p1', 'research')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    await store.cancel()
    expect(jobsApi.cancelJob).toHaveBeenCalledWith('j1')
    expect(store.active?.message).toBe('正在取消…')
    FakeEventSource.last!.emit('canceled', {})
    await expect(p).rejects.toBeInstanceOf(JobCanceledError)

    // 任务已结束时后端会报“已结束”，不应再抛给界面
    vi.mocked(jobsApi.cancelJob).mockRejectedValue(new Error('任务已结束'))
    FakeEventSource.last = null
    const p2 = store.run('p1', 'research')
    await vi.waitFor(() => expect(FakeEventSource.last).not.toBeNull())
    await expect(store.cancel()).resolves.toBeUndefined()
    FakeEventSource.last!.emit('done', {})
    await p2
  })
})
