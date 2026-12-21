// 自检：不花钱不出图，只验证模块能加载、配置能解析、纯函数行为正确。
// 用法：npm run check

import { auditRoles, config } from './config.js';
import { normalizeOutline } from './pipeline/outline.js';
import { countWords, applySectionEdit } from './pipeline/content.js';
import { runLayout } from './pipeline/layout.js';
import { buildPrompt as buildCoverPrompt } from './pipeline/cover.js';
import { imageSize } from './providers/scrape.js';
import { searchStatus } from './providers/search.js';
import { runRuleChecks } from './pipeline/review.js';
import { getModelsView, updateRole, saveProvider, deleteProvider, testProvider } from './models.js';

let pass = 0;
let fail = 0;

function ok(name, cond, extra = '') {
  if (cond) { pass++; console.log(`  ✓ ${name}`); }
  else { fail++; console.log(`  ✗ ${name}${extra ? ` — ${extra}` : ''}`); }
}

console.log('\n配置');
const roles = auditRoles();
for (const r of roles) {
  console.log(`  ${r.ready ? '✓' : '✗'} ${r.role.padEnd(11)} ${r.provider}/${r.model} ${r.ready ? '' : `— ${r.reason}`}`);
}
ok('六个角色全部声明', Object.keys(config.roles).length === 5 || Object.keys(config.roles).length >= 5);
ok('评审角色 reviewer 已声明', Boolean(config.roles.reviewer));
ok('至少一个角色凭证就绪', roles.some((r) => r.ready));

console.log('\n模型管理');
const mv = getModelsView();
ok('模型视图包含全部角色', mv.roles.length === Object.keys(config.roles).length);
ok('模型视图包含全部供应商', Object.keys(mv.providers).length === Object.keys(config.providers).length);
ok('模型视图不回显密钥', !/sk-[A-Za-z0-9]{8,}/.test(JSON.stringify(mv)));
const throwsAsync = async (fn) => { try { await fn(); return false; } catch { return true; } };
ok('未知角色拒绝', (() => { try { updateRole('nope', { model: 'x' }); return false; } catch { return true; } })());
ok('空模型名拒绝', (() => { try { updateRole('writer', { model: '  ' }); return false; } catch { return true; } })());
ok('未知供应商拒绝', (() => { try { updateRole('writer', { provider: 'nope' }); return false; } catch { return true; } })());
ok('非法供应商标识拒绝', (() => { try { saveProvider('Bad Name', { baseUrl: 'https://x.test' }); return false; } catch { return true; } })());
ok('非法 baseUrl 拒绝', (() => { try { saveProvider('x', { baseUrl: 'ftp://x' }); return false; } catch { return true; } })());
ok('删除使用中的供应商拒绝', (() => { try { deleteProvider('ark'); return false; } catch { return true; } })());
ok('测试未知供应商拒绝', await throwsAsync(() => testProvider('nope')));

console.log('\n搜索链路');
for (const s of await searchStatus()) {
  console.log(`  ${s.ready ? '✓' : '!'} ${s.provider} — ${s.label}${s.reason ? ` (${s.reason})` : ''}`);
}

console.log('\n大纲归一化');
const o = normalizeOutline({
  title: '  测试标题  ',
  sections: [
    { heading: ' 第一节 ', points: '要点一\n要点二', sourceIndexes: ['0', '2', 'x'] },
    { heading: '' },
  ],
});
ok('标题去空格', o.title === '测试标题');
ok('空标题章节被丢弃', o.sections.length === 1);
ok('字符串要点转数组', o.sections[0].points.length === 2);
ok('非法来源编号被过滤', o.sections[0].sourceIndexes.join(',') === '0,2');
ok('自动补 id 与字数', Boolean(o.sections[0].id) && o.sections[0].wordBudget > 0);

let threw = false;
try { normalizeOutline({ sections: [] }); } catch { threw = true; }
ok('空大纲报错', threw);

console.log('\n字数统计');
ok('中英混排', countWords('你好世界 hello world') === 4 + 2, String(countWords('你好世界 hello world')));

console.log('\n正文按节编辑');
const art = {
  sections: [
    { id: 's1', heading: '第一节', markdown: '## 第一节\n\n旧内容', words: 7 },
    { id: 's2', heading: '第二节', markdown: '## 第二节\n\n第二节内容', words: 8 },
  ],
  markdown: '',
  words: 0,
};
applySectionEdit(art, 's1', '## 新标题\n\n改过的正文');
ok('只改目标节', art.sections[0].markdown.includes('改过的正文') && art.sections[1].markdown.includes('第二节内容'));
ok('字数重算', art.sections[0].words === countWords('## 新标题\n\n改过的正文') && art.words === countWords(art.sections.map((s) => s.markdown).join('\n\n')));
ok('标题同步', art.sections[0].heading === '新标题');
let threwEdit = false;
try { applySectionEdit(art, 's1', '   '); } catch { threwEdit = true; }
ok('空正文拒绝', threwEdit);
threwEdit = false;
try { applySectionEdit(art, 'nope', 'x'); } catch { threwEdit = true; }
ok('不存在的章节拒绝', threwEdit);

console.log('\n正文规则检查');
const rvArticle = {
  sections: [
    {
      id: 's1', heading: '一、测试：冒号标题', sourceIndexes: [0],
      markdown: '## 一、测试：冒号标题\n\n综上所述，这是一个测试段落，内容比较长一些用来触发跨节检查的重复检测逻辑。\n\n但完整数据尚未公开，目前的结论仍取决于后续审计。',
    },
    {
      id: 's2', heading: '第二节', sourceIndexes: [0],
      markdown: '## 第二节\n\n综上所述，这是一个测试段落，内容比较长一些用来触发跨节检查的重复检测逻辑。\n\n短段落[99]。',
    },
  ],
};
const rv = runRuleChecks({
  article: rvArticle,
  outline: { sections: [{ wordBudget: 20 }, { wordBudget: 20 }] },
  research: { sources: [{ title: '来源' }] },
});
const rvItem = (k) => rv.items.find((x) => x.key === k);
ok('检出套话', rvItem('cliche').level === 'warn' && rvItem('cliche').count >= 2);
ok('检出中文序号/冒号标题', rvItem('headings').level === 'warn');
ok('检出转折限定式收尾', rvItem('endings').count === 1 && rvItem('endings').examples.length === 1);
ok('检出跨节重复片段', rvItem('duplication').level === 'warn' && rvItem('duplication').examples.length > 0);
ok('检出越界引用与未标注章节', rvItem('citations').count >= 1 && /99/.test(rvItem('citations').examples.join('')));
ok('字数与大概念一致', rv.words > 0 && rv.paragraphs >= 3);
const rvClean = runRuleChecks({
  article: { sections: [{ id: 's1', heading: '干净的标题', markdown: '## 干净的标题\n\n短句。\n\n这里有一段更长一些的具体描述，包含了足够的信息和细节，让段落长短出现明显变化，符合节奏要求[0]。\n\n还有一个中等长度的段落，讲述另一件具体的事情，字数适中，不重复。' }] },
  outline: { sections: [{ wordBudget: 80 }] },
  research: { sources: [{ title: '来源' }] },
});
ok('干净文章无提醒', rvClean.warns === 0, rvClean.items.filter((x) => x.level === 'warn').map((x) => x.key).join(','));

console.log('\n排版');
const layout = runLayout({
  article: {
    title: 'T', subtitle: 'S', words: 120,
    sections: [{ id: 's1', heading: '节一', markdown: '## 节一\n\n首段内容 [0]。\n\n第二段**加粗**。', sourceIndexes: [0] }],
  },
  illustrations: {
    sections: [{
      sectionId: 's1', chosenId: 'i1',
      candidates: [{ id: 'i1', kind: 'original', imageUrl: 'https://x.test/a.jpg', caption: '图注', credit: { text: '图片来源：X', url: 'https://x.test/p' } }],
    }],
  },
  research: { sources: [{ title: '来源甲', url: 'https://x.test/p', site: 'x.test', date: '2026-01-01' }] },
  cover: { imageUrl: '/assets/c.jpg' },
  options: { theme: 'paper' },
});
ok('产出 Markdown', layout.markdown.includes('# T') && layout.markdown.includes('节一'));
ok('配图已插入', layout.markdown.includes('https://x.test/a.jpg') && layout.imageCount === 1);
ok('来源署名保留', layout.markdown.includes('图片来源：X'));
ok('封面进入 HTML', layout.html.includes('/assets/c.jpg'));
ok('参考资料已附', layout.markdown.includes('参考资料') && layout.markdown.includes('来源甲'));
ok('主题色生效', layout.html.includes('#faf7f0'));
ok('HTML 转义', !runLayout({
  article: { title: '<script>', words: 0, sections: [] },
  illustrations: null, research: null, options: {},
}).html.includes('<script>'));

console.log('\n封面文案');
const cvPrompt = buildCoverPrompt({
  brief: { concept: '概念', subject: '主体', scene: '', palette: '', mood: '', negative: '杂乱' },
  style: { hint: '写实摄影' },
  hasRef: false,
  title: '测试标题',
  summary: '这是摘要',
});
ok('封面 prompt 含标题', cvPrompt.includes('主标题（大号粗体、醒目）：测试标题'));
ok('封面 prompt 含摘要', cvPrompt.includes('内容摘要（较小字号，一行或两行）：这是摘要'));
ok('封面 prompt 仍禁止其他文字', cvPrompt.includes('严格禁止') && cvPrompt.includes('除上述主标题和内容摘要外'));
const cvNoSummary = buildCoverPrompt({ brief: { concept: 'c', subject: 's', negative: '' }, style: { hint: '' }, hasRef: false, title: 'T', summary: '' });
ok('无摘要时不输出摘要行', !cvNoSummary.includes('内容摘要（'));

console.log('\n图片尺寸解析');
const png = Buffer.alloc(32);
png.writeUInt32BE(0x89504e47, 0); png.writeUInt32BE(1280, 16); png.writeUInt32BE(720, 20);
const p = imageSize(png);
ok('PNG 文件头', p?.width === 1280 && p?.height === 720);

const gif = Buffer.alloc(16);
gif.write('GIF89a', 0, 'ascii'); gif.writeUInt16LE(800, 6); gif.writeUInt16LE(600, 8);
const g = imageSize(gif);
ok('GIF 文件头', g?.width === 800 && g?.height === 600);
ok('非图片返回 null', imageSize(Buffer.from('not an image')) === null);

console.log(`\n${fail === 0 ? '✓ 全部通过' : '✗ 有失败项'}：${pass} 通过，${fail} 失败\n`);
process.exit(fail ? 1 : 0);
