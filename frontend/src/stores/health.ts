import { defineStore } from 'pinia'
import { ref } from 'vue'
import { getHealth } from '../api/health'
import type { HealthResponse, RoleStatus } from '../types/health'

export const useHealthStore = defineStore('health', () => {
  const data = ref<HealthResponse | null>(null)
  const loading = ref(false)
  const error = ref('')

  async function load(): Promise<void> {
    loading.value = true
    error.value = ''
    try {
      data.value = await getHealth()
    } catch (e) {
      error.value = e instanceof Error ? e.message : String(e)
    } finally {
      loading.value = false
    }
  }

  /** 模型管理保存后，用接口返回的角色状态就地刷新侧栏 */
  function applyRoles(roles: RoleStatus[]): void {
    if (!data.value || !roles) return
    data.value.roles = roles
  }

  return { data, loading, error, load, applyRoles }
})
