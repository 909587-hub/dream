/** 正文预览用的轻量 Markdown 渲染（与旧版前端一致，转义后只产出白名单标签） */

function esc(t: string): string {
  return t.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
}

function inline(x: string): string {
  return esc(x)
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(
      /\[(\d{1,3})\]/g,
      '<span style="color:var(--ac);font-size:11px">[$1]</span>',
    )
}

export function mdToHtml(md: string | null | undefined): string {
  return String(md || '')
    .split(/\n{2,}/)
    .map((b) => {
      const t = b.trim()
      if (!t) return ''
      const h = /^(#{1,4})\s+(.*)$/.exec(t)
      if (h) {
        const level = h[1].length
        return `<h${level}>${inline(h[2])}</h${level}>`
      }
      if (/^>\s?/.test(t)) {
        return `<blockquote>${inline(t.replace(/^>\s?/gm, ''))}</blockquote>`
      }
      if (/^\s*[-*+]\s+/.test(t)) {
        const items = t
          .split('\n')
          .map((l) => `<li>${inline(l.replace(/^\s*[-*+]\s+/, ''))}</li>`)
          .join('')
        return `<ul>${items}</ul>`
      }
      return `<p>${inline(t).replace(/\n/g, '<br>')}</p>`
    })
    .join('')
}

export function articleSectionHtml(markdown: string, words: number): string {
  const n = Number(words) || 0
  return `${mdToHtml(markdown)}<div class="wordtag">${n} 字</div>`
}
