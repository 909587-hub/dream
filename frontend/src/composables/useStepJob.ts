import { useJobStore, JobCanceledError } from '../stores/job'
import { useProjectsStore } from '../stores/projects'
import { useUiStore } from '../stores/ui'
import type { JobStep } from '../types/project'

/** 跑一个步骤任务：统一处理 busy、进度、报错，成功后刷新当前项目与列表 */
export function useStepJob() {
  const job = useJobStore()
  const projects = useProjectsStore()
  const ui = useUiStore()

  async function runStep(
    step: JobStep,
    params: Record<string, unknown> = {},
  ): Promise<boolean> {
    const project = projects.current
    if (!project || job.busy) return false
    try {
      await job.run(project.id, step, params)
      await projects.refresh()
      return true
    } catch (e) {
      if (e instanceof JobCanceledError) {
        ui.notify('任务已取消')
        await projects.refresh()
      } else {
        ui.notify(e instanceof Error ? e.message : String(e), true)
      }
      return false
    }
  }

  return { job, runStep }
}
