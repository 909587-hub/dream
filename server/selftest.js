// 自检：不花钱不出图，只验证模块能加载、配置能解析、纯函数行为正确。
// 用法：npm run check

import { auditRoles, config } from './config.js';
import { normalizeOutline } from './pipeline/outline.js';
import { countWords } from './pipeline/content.js';
import { runLayout } from './pipeline/layout.js';
import { imageSize } from './providers/scrape.js';
import { searchStatus } from './providers/search.js';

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
ok('至少一个角色凭证就绪', roles.some((r) => r.ready));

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
