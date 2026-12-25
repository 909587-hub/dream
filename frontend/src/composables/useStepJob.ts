import { useJobStore, JobCanceledError } from '../stores/job'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import { defaultAuthor } from '../utils/authors'
import type { JobStep } from '../types/project'

const AUTHOR_STEPS: ReadonlySet<JobStep> = new Set(['research', 'outline', 'content'])

/** 跑一个步骤任务：统一处理 busy、进度、报错，成功后刷新当前项目与列表 */
export function useStepJob() {
  const job = useJobStore()
  const projects = useProjectsStore()
  const ui = useUiStore()

  async function refreshAfterJob(projectId: string): Promise<void> {
    if (projects.current?.id === projectId) await projects.refresh()
    else await projects.loadList()
  }

  async function runStep(
    step: JobStep,
    params: Record<string, unknown> = {},
  ): Promise<boolean> {
    const project = projects.current
    if (!project || job.busyFor(project.id)) return false
    const projectId = project.id
    const finalParams = AUTHOR_STEPS.has(step)
      ? { author: defaultAuthor(), ...params }
      : params
    try {
      await job.run(projectId, step, finalParams)
      await refreshAfterJob(projectId)
      return true
    } catch (e) {
      if (e instanceof JobCanceledError) {
        ui.notify('任务已取消')
        await refreshAfterJob(projectId)
      } else {
        ui.notify(e instanceof Error ? e.message : String(e), true)
      }
      return false
    }
  }

  /** 页面刷新/重新进入后接上未完成的任务；返回是否接上了任务 */
  async function resumeStep(projectId: string): Promise<boolean> {
    if (job.busyFor(projectId)) return false
    const attached = await job.resume(projectId)
    if (!attached) return false
    try {
      await attached.done
      await refreshAfterJob(projectId)
    } catch (e) {
      if (e instanceof JobCanceledError) {
        ui.notify('任务已取消')
        await refreshAfterJob(projectId)
      } else {
        ui.notify(e instanceof Error ? e.message : String(e), true)
      }
    }
    return true
  }

  return { job, runStep, resumeStep }
}
