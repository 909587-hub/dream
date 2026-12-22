import { ref } from 'vue'
import type { Author } from '../types/project'

const key = 'dream.authors.v1'
export const emptyAuthor: Author = {
  name: '', background: '', style: '', audience: '', habits: '', avoid: '', prompt: '',
}
const presets = [
  { ...emptyAuthor, name: '科技记者', background: '科技新闻记者', style: '准确、克制、简洁',
    audience: '科技爱好者', habits: '从关键事实切入，交叉核实来源', avoid: '把传闻写成事实' },
  { ...emptyAuthor, name: '行业分析师', background: '产业研究员', style: '严谨、重证据',
    audience: '行业从业者', habits: '对比数据，区分事实与推断', avoid: '无依据的预测' },
  { ...emptyAuthor, name: '科普博主', background: '科普作者', style: '轻松、通俗、有画面感',
    audience: '非专业读者', habits: '用生活案例解释概念', avoid: '堆砌术语' },
]
function load(): Author[] {
  try {
    const saved = JSON.parse(localStorage.getItem(key) || 'null')
    if (Array.isArray(saved) && saved.length) return saved
  } catch {
    return presets
  }
  return presets
}
export const authors = ref(load())
export function defaultAuthor(): Author {
  return authors.value[0] ?? presets[0]!
}
export function saveAuthors(values: Author[]): void {
  localStorage.setItem(key, JSON.stringify(values))
  authors.value = values
}
