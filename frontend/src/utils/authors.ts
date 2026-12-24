import { ref } from 'vue'
import type { Author } from '../types/project'

const key = 'dream.authors.v1'
export const emptyAuthor: Author = {
  name: '', background: '', style: '', audience: '', habits: '', avoid: '', prompt: '', samples: '',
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
  { ...emptyAuthor, name: '温暖编辑', background: '杂志编辑，擅长人物与生活类选题',
    style: '温和、细腻、有分寸感', audience: '想慢慢读的普通读者',
    habits: '从具体的人或细节写起，照顾读者感受，结尾留一点余味',
    avoid: '居高临下地说教，堆砌网络热词' },
  { ...emptyAuthor, name: '犀利记者', background: '调查报道记者',
    style: '直接、克制、有锋芒', audience: '关心公共议题的读者',
    habits: '先摆事实再给判断，敢于追问，少用形容词',
    avoid: '和稀泥、绕圈子、替被采访者下结论' },
  { ...emptyAuthor, name: '幽默故事手', background: '擅长讲故事的专栏作者',
    style: '口语化、有画面感、带一点幽默', audience: '通勤路上随手点开的读者',
    habits: '用一个小故事开场，转折处埋包袱，道理藏在情节里',
    avoid: '强行抖机灵、讲道理时突然变严肃' },
  {
    ...emptyAuthor,
    name: '阑夕（科技观察）',
    background: '科技互联网评论作者，长期观察大厂竞争、AI 产业与新消费，公众号「阑夕」主笔',
    style: '观察体商业评论：短段落、口语化、有锋芒，判断先行，善用反讽、类比和反问',
    audience: '关注科技产业、互联网公司与 AI 的从业者和普通读者',
    habits: '从一条新闻、一组数据、一个具体场景或一次对谈切入，先抛出观察判断，再拆解行业逻辑、利益关系和传播心理；常加设问式或判断式小标题分节；用「」标出概念，用数据、财报、研报和行业旧事做论据，用跨时代/跨平台类比和反问推进，偶尔引用网友名梗，结尾用一句短评收束或调侃',
    avoid: '不写新闻通稿，不铺陈背景，不堆砌研报原文，不空喊「颠覆」「炸裂」，不写成学术论文；不得编造作者本人的经历、观点或未出现在资料中的事实',
    prompt: '以资深科技评论作者的观察体写作：开头直接给出一个有信息量的判断、细节或现象，不铺垫背景；正文可按「现象/数据 → 拆解利益与逻辑 → 对比参照 → 反问或预判」推进，可加设问式或判断式小标题；段落短，长句与短句交替，口语词和书面词混用，用「」标示概念或引语；可适度反讽和调侃，但判断要有依据；引用数据时写明来源与口径，区分事实与推断；善用跨时代、跨平台类比和行业旧事，结尾收在具体判断或一句短评上，不写口号式总结。',
    samples: `“上周跟潘乱连麦的话题属于极其抽象的那种：「品牌啊品牌，你死不死」，实际上聊的内容又特别正经，说的是品牌广告这些年来是怎么失效的，以及在失效之后，做品牌这件事情是不是就没戏了。

潘乱比较坏心眼，开场就说这次好巧不巧的蹭了广告行业的两个热点……这说明什么，说明当今广告行业的核心能力已经变成了垫款和催收，广告公司想赚钱，一定要先当好一家金融公司。

那么问题来了，像是「广告狂人」所表现的那种以创意为主导的时代，一支广告片可以火遍大江南北的时代，还会存在吗？”

“Manus刷屏一天，从开始的一夜成名，到中间的一码难求，再到质疑它的宣发一掷千金，整个过程里，FOMO情绪和直觉警惕交缠不休，是很有意思的传播学样本。

其实AI行业这几年来一直都是「炸裂驱动型」的资讯模式，了解的都已经祛魅了，不了解的却还会少见多怪。但是有一说一，天天这么炸裂下来，客观上也会存在真的炸裂蒙混其中。”

“小红书的变化之所以值得在意，倒不单是因为它的增长和时运都相当难得，更涉及到社区类平台的天花板究竟还能被顶到多高这句「天问」。毕竟，昨天还是一条人间烟火的街道，今天就成了地球村的「具象体现」，在缺乏流动性的产品市场，小红书或许是为数不多能爆发出这样想象力的产品。”

“开店是风险比较高的，一不留神就容易亏，而且需要重运营投入，但开仓就不一样了，只要线上数据能够算出确定性——覆盖掉成本的确定性——那就能干，而且完全是增量生意，不需要店长、营业员和大多数门店设备，把东西放进去供骑手提货就行，选址也可以怎么便宜怎么来。

简单来说，能力的提升，会让人类意识到还有更多事情可做，而这样的丰饶，正是AI公司们承诺给我们的。希望他们能说到做到吧。”`,
  },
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
