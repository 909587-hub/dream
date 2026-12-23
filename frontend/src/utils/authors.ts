import { ref } from 'vue'
import type { Author } from '../types/project'

const key = 'dream.authors.v1'
export const emptyAuthor: Author = {
  name: '', background: '', style: '', audience: '', habits: '', avoid: '', prompt: '',
}
const presets = [
  { ...emptyAuthor, name: '公众号主笔', background: '公众号内容主笔', style: '有观点、好读、有节奏',
    audience: '公众号读者', habits: '从具体场景或热点切入，讲清来龙去脉，给出自己的判断',
    avoid: '写成调研报告、新闻通稿或资料汇编' },
  { ...emptyAuthor, name: '科技记者', background: '科技新闻记者', style: '准确、克制、简洁',
    audience: '科技爱好者', habits: '从关键事实切入，讲清事件来龙去脉', avoid: '把传闻写成事实，堆砌来源核查过程' },
  { ...emptyAuthor, name: '行业分析师', background: '产业研究员', style: '严谨、重证据',
    audience: '行业从业者', habits: '对比数据，区分事实与推断', avoid: '无依据的预测' },
  { ...emptyAuthor, name: '科普博主', background: '科普作者', style: '轻松、通俗、有画面感',
    audience: '非专业读者', habits: '用生活案例解释概念', avoid: '堆砌术语' },
]
// 旧版默认角色（科技记者 + 交叉核实来源），首次加载时自动升级为公众号主笔
const legacyDefault: Author = {
  ...emptyAuthor, name: '科技记者', background: '科技新闻记者', style: '准确、克制、简洁',
  audience: '科技爱好者', habits: '从关键事实切入，交叉核实来源', avoid: '把传闻写成事实',
}
function matches(author: Author, target: Author): boolean {
  return (Object.keys(target) as (keyof Author)[]).every((field) => author[field] === target[field])
}
function migrate(saved: Author[]): Author[] {
  if (saved.length && matches(saved[0]!, legacyDefault)) {
    const next = saved.map((item, index) => (index === 0 ? { ...presets[0]! } : item))
    localStorage.setItem(key, JSON.stringify(next))
    return next
  }
  return saved
}
function load(): Author[] {
  try {
    const saved = JSON.parse(localStorage.getItem(key) || 'null')
    if (Array.isArray(saved) && saved.length) return migrate(saved)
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
