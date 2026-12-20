import { describe, expect, it } from 'vitest'
import { articleSectionHtml, mdToHtml } from './markdown'

describe('mdToHtml', () => {
  it('renders headings at the right level', () => {
    expect(mdToHtml('## 小标题\n\n### 三级')).toBe('<h2>小标题</h2><h3>三级</h3>')
  })

  it('renders paragraphs and keeps single newlines as <br>', () => {
    expect(mdToHtml('第一行\n第二行\n\n第二段')).toBe('<p>第一行<br>第二行</p><p>第二段</p>')
  })

  it('renders blockquotes and unordered lists', () => {
    expect(mdToHtml('> 引用一句')).toBe('<blockquote>引用一句</blockquote>')
    expect(mdToHtml('- 甲\n- 乙\n* 丙')).toBe('<ul><li>甲</li><li>乙</li><li>丙</li></ul>')
  })

  it('renders inline bold, code and citation markers', () => {
    const html = mdToHtml('**重点** 与 `code` 以及 [12]')
    expect(html).toContain('<strong>重点</strong>')
    expect(html).toContain('<code>code</code>')
    expect(html).toContain('>[12]</span>')
  })

  it('escapes html so raw tags never pass through', () => {
    const html = mdToHtml('<script>alert(1)</script> & <b>x</b>')
    expect(html).not.toContain('<script>')
    expect(html).not.toContain('<b>')
    expect(html).toContain('&lt;script&gt;')
    expect(html).toContain('&amp;')
  })

  it('handles empty and nullish input', () => {
    expect(mdToHtml('')).toBe('')
    expect(mdToHtml(null)).toBe('')
    expect(mdToHtml(undefined)).toBe('')
  })
})

describe('articleSectionHtml', () => {
  it('appends the word count tag', () => {
    expect(articleSectionHtml('## 标题', 321)).toBe('<h2>标题</h2><div class="wordtag">321 字</div>')
  })

  it('treats non-numeric word counts as zero', () => {
    expect(articleSectionHtml('正文', Number.NaN)).toBe(
      '<p>正文</p><div class="wordtag">0 字</div>',
    )
  })
})
