import fs from 'node:fs'
import { expect, type Page, test } from '@playwright/test'

// 串行：每个用例都基于同一个 e2e 后端（独立临时 DATA_DIR），互不依赖但避免并发干扰
test.describe.configure({ mode: 'serial' })

/**
 * 第 0 步「选题」：新建项目后先落在这里，必须确认创作方向才会解锁资料搜集。
 * 「分析创作方向」在 e2e 后端是确定性假数据（fake_preview_brief）。
 */
async function confirmTopic(page: Page): Promise<void> {
  await expect(page.getByTestId('step-tab-topic')).toHaveClass(/on/)
  await page.getByRole('button', { name: '分析创作方向' }).click()
  await expect(page.getByTestId('confirm-topic')).toBeEnabled()
  await page.getByTestId('confirm-topic').click()
  await expect(page.getByTestId('run-research')).toBeVisible()
}

test('new-topic modal: validates empty topic, cancel and Esc close it', async ({ page }) => {
  await page.goto('/')
  await expect(page.getByTestId('home-empty')).toBeVisible()

  await page.getByTestId('home-new-topic').click()
  await expect(page.getByTestId('new-topic-modal')).toBeVisible()

  // 不填选题直接创建 → 报错、弹层不关
  await page.getByTestId('create-project').click()
  await expect(page.getByTestId('toast')).toHaveText('请先填写选题')
  await expect(page.getByTestId('toast')).toHaveClass(/err/)
  await expect(page.getByTestId('new-topic-modal')).toBeVisible()

  await page.getByTestId('cancel-topic').click()
  await expect(page.getByTestId('new-topic-modal')).toBeHidden()

  // 侧栏按钮也能打开，Esc 关闭
  await page.getByTestId('new-topic').click()
  await expect(page.getByTestId('new-topic-modal')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('new-topic-modal')).toBeHidden()
})


test('home topic recommendation: suggests topics and prefills the new-topic modal', async ({
  page,
}) => {
  await page.goto('/')
  await expect(page.getByTestId('home-empty')).toBeVisible()

  // 不填行业直接搜索 → 提示
  await page.getByTestId('suggest-topics').click()
  await expect(page.getByTestId('toast')).toHaveText('请先选择或输入一个行业')
  await expect(page.getByTestId('toast')).toHaveClass(/err/)

  await page.getByTestId('industry-input').fill('人工智能')
  await page.getByTestId('suggest-topics').click()
  await expect(page.getByTestId('topic-list')).toBeVisible()
  await expect(page.getByTestId('topic-list')).toContainText('人工智能 · 最新选题推荐')
  await expect(page.getByTestId('topic-stats')).toHaveText(
    '检索资料 3 条 · 热榜话题 0 个 · 淘汰 0 条',
  )
  await expect(page.getByTestId('topic-item')).toHaveCount(3)

  const first = page.getByTestId('topic-item').first()
  await expect(first).toContainText('人工智能：近期值得关注的三个变化')
  await expect(first).toContainText('切入角度：趋势梳理')
  await expect(first).toContainText('E2E 假数据：多条检索结果指向同一趋势')
  await expect(first.locator('.tag')).toHaveCount(2)
  await expect(first.getByTestId('topic-score')).toHaveText('7.7 分')
  await expect(first.getByTestId('topic-breakdown')).toContainText('风格加成 +2')
  await expect(first.getByTestId('topic-meta')).toContainText('推荐框架：热点解读型')
  await expect(first.locator('.rec-src')).toHaveCount(2)
  await expect(first.locator('.rec-src .cat').first()).toHaveText('权威新闻')
  await expect(first.locator('.rec-src a').first()).toHaveAttribute(
    'href',
    'https://example.com/topic/1',
  )

  // 「用这个选题」带入新建弹窗的选题和补充要求
  await page.getByTestId('use-topic-0').click()
  await expect(page.getByTestId('new-topic-modal')).toBeVisible()
  await expect(page.getByTestId('topic-input')).toHaveValue('人工智能：近期值得关注的三个变化')
  const notes = await page.getByTestId('notes-input').inputValue()
  expect(notes).toContain('切入角度：趋势梳理')
  expect(notes).toContain('选题理由：E2E 假数据：多条检索结果指向同一趋势')
  expect(notes).toContain('参考来源：')
  expect(notes).toContain('- 人工智能行业最新动态一 https://example.com/topic/1')
  expect(notes).toContain('- 人工智能行业最新动态二 https://example.com/topic/2')
  await page.getByTestId('cancel-topic').click()
  await expect(page.getByTestId('new-topic-modal')).toBeHidden()

  // 取消后再用普通入口新建：不带上次的预填（上次内容仍保留在弹窗里属于既有行为）
  await page.getByTestId('home-new-topic').click()
  await expect(page.getByTestId('new-topic-modal')).toBeVisible()
  await page.getByTestId('cancel-topic').click()
})

test('main flow: create → research → outline → content → illustrate → layout → cover → export → reload → delete', async ({
  page,
}) => {
  await page.goto('/')
  await page.getByTestId('new-topic').click()
  await page.getByTestId('topic-input').fill('AI 芯片价格战背后的算力账')
  await page.getByTestId('notes-input').fill('重点解释成本结构')
  await page.getByTestId('words-input').fill('1200')
  await page.getByTestId('create-project').click()

  // ---------- 进入工作台 ----------
  await expect(page.getByTestId('workbench')).toBeVisible()
  await expect(page.getByTestId('workbench-title')).toHaveText('AI 芯片价格战背后的算力账')
  const projectId = new URL(page.url()).pathname.split('/').pop() ?? ''
  expect(projectId).not.toBe('')

  // ---------- 第 0 步：选题 ----------
  // 没确认选题之前，资料搜集是锁住的，点不动
  const researchTab = page.getByTestId('step-tab-research')
  await expect(researchTab).toHaveClass(/lock/)
  await expect(researchTab).toHaveAttribute('aria-disabled', 'true')
  await expect(researchTab).toHaveAttribute('title', '请先完成选题')
  await expect(page.getByTestId('confirm-topic')).toBeVisible()
  await confirmTopic(page)
  await expect(page.getByTestId('step-tab-topic')).toHaveClass(/done/)
  await expect(researchTab).toHaveClass(/on/)

  // 未解锁的步骤同样点不动
  await expect(page.getByTestId('step-tab-outline')).toHaveAttribute('aria-disabled', 'true')
  await expect(page.getByTestId('run-research')).toBeVisible()

  // 排版之前导出与预览不可用
  await expect(page.getByTestId('link-export-html')).toHaveClass(/off/)
  await expect(page.getByTestId('link-export-html')).not.toHaveAttribute('href', /.*/)

  // ---------- 第 1 步：资料 ----------
  await page.getByTestId('run-research').click()
  await expect(page.getByTestId('progress-box')).toBeVisible()

  // 成功后自动切到「大纲」
  await expect(page.getByTestId('run-outline')).toBeVisible()
  await expect(page.getByTestId('step-tab-research')).toHaveClass(/done/)
  await expect(page.getByTestId('step-tab-outline')).toHaveClass(/on/)

  // 回到「选题与资料」检查资料包与来源
  await page.getByTestId('step-tab-research').click()
  await expect(page.getByTestId('digest-summary')).toContainText('成本结构')
  await expect(page.getByTestId('source-item')).toHaveCount(3)
  await expect(page.getByTestId('degraded-note')).toHaveCount(0)
  await expect(page.getByTestId('run-research')).toHaveText('重新搜集资料')
  await page.getByTestId('next-outline').click()
  await expect(page.getByTestId('run-outline')).toBeVisible()

  // ---------- 第 2 步：大纲 ----------
  await page.getByTestId('run-outline').click()
  const sec0 = page.getByTestId('outline-section-0')
  await expect(sec0).toBeVisible()
  await expect(sec0.locator('.sec-hd input')).toHaveValue('价格战怎么打起来的')
  await expect(sec0.locator('.sec-fold')).toContainText('梳理过去半年的降价节奏')

  // 编辑标题、展开第一节改概述、新增一节
  const editedTitle = '算力账本：价格战之后'
  await page.getByTestId('outline-title').fill(editedTitle)
  await sec0.locator('.ops .iconbtn').first().click()
  await expect(sec0).toHaveClass(/open/)
  await sec0.locator('.sec-body textarea').first().fill('改写后的本节概述')
  await page.getByTestId('add-section').click()
  await expect(page.locator('[data-testid^="outline-section-"]')).toHaveCount(3)

  await page.getByTestId('save-outline-next').click()
  await expect(page.getByTestId('toast')).toHaveText('大纲已保存')
  await expect(page.getByTestId('run-content')).toBeVisible()
  await expect(page.getByTestId('step-tab-content')).toHaveClass(/on/)
  // 标题已写回项目
  await expect(page.getByTestId('workbench-title')).toHaveText(editedTitle)

  // ---------- 第 3 步：正文 ----------
  await page.getByTestId('run-content').click()
  await expect(page.getByTestId('progress-box')).toBeVisible()
  await expect(page.getByTestId('article-section')).toHaveCount(3)
  await expect(page.getByTestId('article-section').first()).toContainText('核心观点')
  await expect(page.getByTestId('article-section').first().locator('.wordtag')).toBeVisible()
  await expect(page.getByTestId('article-section').nth(2)).toContainText('新章节')
  await expect(page.getByTestId('workbench-title')).toHaveText(editedTitle)

  // ---------- 正文评审（参考） ----------
  // 评审卡片要等跑完才出现，没跑之前只有侧栏按钮
  await expect(page.getByTestId('review-card')).toHaveCount(0)
  await expect(page.getByTestId('run-review')).toHaveText('评审打分（参考）')
  await page.getByTestId('run-review').click()
  await expect(page.getByTestId('review-card')).toBeVisible()
  await expect(page.getByTestId('review-score')).toHaveText('4')
  await expect(page.getByTestId('run-review')).toHaveText('重新评审')
  await expect(page.getByTestId('review-model')).toHaveText('ark / e2e-reviewer')
  await expect(page.getByTestId('review-summary')).toContainText('整体及格')
  await expect(page.getByTestId('review-dimension')).toHaveCount(2)
  await expect(page.getByTestId('review-dimensions')).toContainText('自然度/人味')
  await expect(page.getByTestId('review-strengths')).toContainText('开头切题')
  await expect(page.getByTestId('review-issues')).toContainText('建议：补一个具体数字')
  await expect(page.getByTestId('review-rules-title')).toContainText('规则检查')
  await expect(page.getByTestId('review-rule-dashes')).toHaveClass(/ok/)
  await expect(page.getByTestId('review-note')).toContainText('分数仅作参考')

  await page.getByTestId('next-illustrate').click()
  await expect(page.getByTestId('run-illustrate')).toBeVisible()
  await expect(page.getByTestId('step-tab-illustrate')).toHaveClass(/on/)

  // ---------- 第 4 步：配图 ----------
  await page.getByTestId('verify-images').check()
  await page.getByTestId('run-illustrate').click()
  await expect(page.locator('[data-testid^="ill-section-"]')).toHaveCount(3)

  const ill1 = page.getByTestId('ill-section-s1')
  await expect(ill1.getByTestId('cand-s1-0')).toHaveClass(/on/)
  // 图片确实从后端 /assets 加载成功
  await expect
    .poll(async () =>
      ill1
        .locator('img')
        .first()
        .evaluate((img: HTMLImageElement) => img.naturalWidth),
    )
    .toBeGreaterThan(0)
  await expect(ill1.getByTestId('cand-s1-0')).toContainText('88 分 · 推荐')

  // 换第二张候选
  await ill1.getByTestId('cand-s1-1').click()
  await expect(ill1.getByTestId('cand-s1-1')).toHaveClass(/on/)
  await expect(ill1.getByTestId('cand-s1-0')).not.toHaveClass(/on/)
  await expect(ill1.getByTestId('cand-s1-1')).toContainText('76 分 · 待确认')

  await page.getByTestId('next-layout').click()
  await expect(page.getByTestId('run-layout')).toBeVisible()

  // ---------- 第 5 步：排版 ----------
  await page.getByTestId('layout-theme').selectOption('paper')
  // 参考资料与正文引用编号默认关闭，这里打开，顺便覆盖导出里的「## 参考资料」
  await page.getByRole('checkbox', { name: '参考资料与正文引用编号' }).check()
  await page.getByTestId('run-layout').click()
  await expect(page.getByTestId('toast')).toHaveText('排版已更新')

  const frame = page.frameLocator('[data-testid="preview-frame"]')
  await expect(frame.locator('h1')).toHaveText(editedTitle)
  await expect(frame.locator('figure')).toHaveCount(3)
  // 第一节用的是刚才换过的第二张候选（cand-s1-1 → e2e-img-3）
  await expect(frame.locator('figure').first().locator('img')).toHaveAttribute(
    'src',
    '/assets/e2e-img-3.svg',
  )
  // 主题「纸张米」生效
  await expect
    .poll(async () =>
      frame
        .locator('body')
        .evaluate((el) => getComputedStyle(el).backgroundColor),
    )
    .toBe('rgb(250, 247, 240)')

  await page.getByTestId('next-cover').click()
  await expect(page.getByTestId('run-cover')).toBeVisible()
  await expect(page.getByTestId('step-tab-cover')).toHaveClass(/on/)

  // ---------- 第 6 步：封面 ----------
  await page.getByTestId('cover-style').selectOption('tech')
  await page.getByTestId('cover-count').selectOption('2')
  await page.getByTestId('cover-extra').fill('冷色调，主体居中')
  await page.getByTestId('run-cover').click()
  await expect(page.getByTestId('progress-box')).toBeVisible()
  await expect(page.getByTestId('cover-variant-0')).toBeVisible()
  await expect(page.getByTestId('cover-variant-1')).toBeVisible()
  await expect(page.getByTestId('cover-variant-0')).not.toHaveClass(/on/)
  // 参考素材来自文中选定的真实原图（3 节各 1 张）
  await expect(page.locator('.mats img')).toHaveCount(3)

  await page.getByTestId('cover-variant-1').click()
  await expect(page.getByTestId('toast')).toHaveText('封面已选用')
  await expect(page.getByTestId('cover-variant-1')).toHaveClass(/on/)

  // 回到排版看带封面的成稿
  await page.getByTestId('back-layout').click()
  const frame2 = page.frameLocator('[data-testid="preview-frame"]')
  await expect(frame2.locator('h1')).toHaveText(editedTitle)
  await expect(frame2.locator('img.cover')).toHaveAttribute('src', '/assets/e2e-cover-2.svg')
  await expect(page.getByTestId('layout-theme')).toHaveValue('paper')

  // ---------- 导出与预览 ----------
  await expect(page.getByTestId('link-export-html')).not.toHaveClass(/off/)

  const [htmlDownload] = await Promise.all([
    page.waitForEvent('download'),
    page.getByTestId('link-export-html').click(),
  ])
  expect(htmlDownload.suggestedFilename()).toMatch(/\.html$/)
  const htmlPath = await htmlDownload.path()
  const html = fs.readFileSync(htmlPath, 'utf8')
  expect(html).toContain(editedTitle)
  expect(html).toContain('/assets/e2e-cover-2.svg')
  expect(html).toContain('/assets/e2e-img-2.svg')
  expect(html).toContain('#faf7f0')

  const [mdDownload] = await Promise.all([
    page.waitForEvent('download'),
    page.getByTestId('link-export-md').click(),
  ])
  expect(mdDownload.suggestedFilename()).toMatch(/\.md$/)
  const md = fs.readFileSync(await mdDownload.path(), 'utf8')
  expect(md).toContain(`# ${editedTitle}`)
  expect(md).toContain('## 参考资料')

  const [popup] = await Promise.all([
    page.waitForEvent('popup'),
    page.getByTestId('link-preview').click(),
  ])
  await popup.waitForLoadState()
  await expect(popup.locator('h1')).toHaveText(editedTitle)
  await popup.close()

  // ---------- 侧栏进度与刷新后持久化 ----------
  const item = page.getByTestId(`project-${projectId}`)
  await expect(item).toContainText('7/7')
  await expect(item).toContainText(editedTitle)

  await page.reload()
  await expect(page.getByTestId('workbench-title')).toHaveText(editedTitle)
  await expect(page.getByTestId('step-tab-research')).toHaveClass(/done/)
  await expect(page.getByTestId('step-tab-cover')).toHaveClass(/done/)
  await expect(page.getByTestId('preview-frame')).toBeVisible()
  const frame3 = page.frameLocator('[data-testid="preview-frame"]')
  await expect(frame3.locator('img.cover')).toHaveAttribute('src', '/assets/e2e-cover-2.svg')

  await expect(page.getByTestId('health-panel')).toHaveCount(0)
  await expect(page.getByRole('link', { name: '设置', exact: true })).toBeVisible()

  // ---------- 删除项目 ----------
  page.once('dialog', (dialog) => void dialog.accept())
  await page.getByTestId('delete-project').click()
  await expect(page.getByTestId('home-empty')).toBeVisible()
  await expect(page).toHaveURL(/\/$/)
  await expect(page.getByTestId('project-list')).toContainText('还没有项目')
})

test('cancel a running job, then a failing job surfaces the error', async ({ page }) => {
  await page.goto('/')

  // ---------- 取消 ----------
  await page.getByTestId('new-topic').click()
  await page.getByTestId('topic-input').fill('取消测试 slow')
  await page.getByTestId('create-project').click()
  await confirmTopic(page)

  await page.getByTestId('run-research').click()
  await expect(page.getByTestId('progress-box')).toBeVisible()
  await page.getByTestId('cancel-job').click()
  await expect(page.getByTestId('toast')).toHaveText('任务已取消')
  await expect(page.getByTestId('progress-box')).toBeHidden()
  await expect(page.getByTestId('run-research')).toBeEnabled()
  await expect(page.getByTestId('digest-summary')).toHaveCount(0)

  // ---------- 失败提示 ----------
  await page.getByTestId('new-topic').click()
  await page.getByTestId('topic-input').fill('失败测试 fail')
  await page.getByTestId('create-project').click()
  await confirmTopic(page)
  await page.getByTestId('run-research').click()
  await expect(page.getByTestId('toast')).toContainText('E2E 模拟失败')
  await expect(page.getByTestId('toast')).toHaveClass(/err/)
  await expect(page.getByTestId('progress-box')).toBeHidden()
  await expect(page.getByTestId('run-research')).toBeEnabled()
  await expect(page.getByTestId('next-outline')).toHaveCount(0)
})

test('home lists recent projects and settings shows model/search/catalog details', async ({
  page,
}) => {
  // 上一个用例留下的两个项目：一个被取消、一个失败，都停在第一步
  await page.goto('/')
  const recent = page.locator('.home-recent-item')
  await expect(recent).toHaveCount(2)
  await expect(recent.first()).toContainText('/7')

  await recent.first().click()
  await expect(page.getByTestId('workbench')).toBeVisible()
  await expect(page.getByTestId('run-research')).toBeVisible()

  // 直接访问 /settings：验证 history 路由由后端回退到 index.html
  await page.goto('/settings')
  await expect(page.getByRole('heading', { name: '设置', exact: true })).toBeVisible()

  // ---------- 模型管理（读写临时配置副本，不影响仓库文件） ----------
  await expect(page.getByTestId('model-admin')).toBeVisible()
  await expect(page.getByTestId('role-row-research')).toContainText('资料搜集（需联网）')
  await expect(page.getByTestId('role-row-outline')).toContainText('大纲生成')
  await expect(page.getByTestId('role-row-writer')).toContainText('正文写作')
  await expect(page.getByTestId('role-provider-research')).toHaveValue('ark')
  await expect(page.getByTestId('role-model-research')).toHaveValue('doubao-seed-2-1-pro-260915')
  await expect(page.getByTestId('provider-card-ark')).toContainText('密钥来自环境变量 ARK_API_KEY')
  // 被角色占用的供应商不能删除
  await expect(page.getByTestId('provider-delete-ark')).toBeDisabled()

  // 切换角色模型 → 写入临时配置并刷新侧栏健康状态
  await page.getByTestId('role-model-reviewer').fill('e2e-reviewer-2')
  await page.getByTestId('role-save-reviewer').click()
  await expect(page.getByTestId('toast')).toHaveText('已切换 正文评审（参考打分）：ark / e2e-reviewer-2')
  await expect(page.getByTestId('role-model-reviewer')).toHaveValue('e2e-reviewer-2')

  // 测试供应商连通性（E2E 后端返回假模型列表，不触网）
  await page.getByTestId('provider-test-ark').click()
  const result = page.getByTestId('provider-result-ark')
  await expect(result).toHaveClass(/ok/)
  await expect(result).toHaveText('连接正常，返回 2 个模型（如 e2e-model-a、e2e-model-b）')
  // 返回的模型进入角色模型输入框的候选
  await expect(page.locator('#mm-dl-research option')).toHaveCount(2)

  // 新增供应商 → 校验 → 保存（写入临时 .env）→ 删除
  await page.getByTestId('add-provider').click()
  await expect(page.getByTestId('toast')).toHaveText('请填写供应商标识')
  await page.getByTestId('new-provider-name').fill('e2e-prov')
  await page.getByTestId('new-provider-label').fill('E2E 供应商')
  await page.getByTestId('new-provider-url').fill('https://e2e.test/v1')
  await page.getByTestId('new-provider-key').fill('sk-e2e-test')
  await page.getByTestId('add-provider').click()
  await expect(page.getByTestId('toast')).toHaveText('已添加供应商')
  const newCard = page.getByTestId('provider-card-e2e-prov')
  await expect(newCard).toContainText('E2E 供应商')
  await expect(newCard).toContainText('密钥来自环境变量 PROVIDER_E2E_PROV_API_KEY')
  await expect(newCard).not.toContainText('sk-e2e-test')
  page.once('dialog', (dialog) => void dialog.accept())
  await page.getByTestId('provider-delete-e2e-prov').click()
  await expect(page.getByTestId('toast')).toHaveText('已删除供应商 e2e-prov')
  await expect(page.getByTestId('provider-card-e2e-prov')).toHaveCount(0)

  const search = page.locator('.kv').first()
  await expect(search).toContainText('方舟联网搜索')
  await expect(search).toContainText('? 待实测')
  await expect(search).toContainText('离线占位')

  await expect(page.getByText('纸张米（paper）')).toBeVisible()
  await expect(page.getByText('写实摄影（photo）')).toBeVisible()
  await expect(page.getByText('优先原图')).toBeVisible()

  await page.getByRole('link', { name: '← 返回' }).click()
  await expect(page).toHaveURL(/\/$/)
  await expect(page.getByTestId('home-empty')).toBeVisible()
})
