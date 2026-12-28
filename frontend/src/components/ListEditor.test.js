import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import Icon from './Icon.vue'
import ListEditor from './ListEditor.vue'

async function renderEditor(config) {
  const app = createSSRApp({ render: () => h(ListEditor, { config }) })
  app.component('Icon', Icon)
  const ctx = {}
  await renderToString(app, ctx)
  return ctx.teleports?.body || ''
}

describe('ListEditor collapsible format help', () => {
  it('renders format help collapsed to one line by default in raw mode', async () => {
    const html = await renderEditor({ folderId: 1, category: 'spelling', mode: 'raw' })
    expect(html).toContain('format-help-toggle')
    expect(html).toContain('aria-expanded="false"')
    expect(html).toContain('Формат: Орфография')
    expect(html).not.toContain('format-help-body')
  })

  it('renders format help collapsed by default in import mode', async () => {
    const html = await renderEditor({ folderId: 1, category: 'stress', mode: 'import' })
    expect(html).toContain('format-help-toggle')
    expect(html).toContain('aria-expanded="false"')
    expect(html).toContain('Формат: Орфоэпия')
    expect(html).not.toContain('format-help-body')
  })

  it('renders lexical format help collapsed in raw mode and hides explanation tip in visual mode', async () => {
    const rawHtml = await renderEditor({ folderId: 1, category: 'lexical', mode: 'raw' })
    expect(rawHtml).toContain('format-help-toggle')
    expect(rawHtml).toContain('aria-expanded="false"')
    expect(rawHtml).toContain('Формат: Лексические нормы')
    expect(rawHtml).not.toContain('format-help-body')

    const visualHtml = await renderEditor({ folderId: 1, category: 'lexical', mode: 'visual' })
    expect(visualHtml).toContain('id="lexical-sentence"')
    expect(visualHtml).not.toContain('Установка [тест]')
  })
})
