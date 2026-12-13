import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import Icon from './Icon.vue'
import ListPickerModal from './ListPickerModal.vue'

async function renderPicker(props) {
  const app = createSSRApp({ render: () => h(ListPickerModal, props) })
  app.component('Icon', Icon)
  app.component('RouterLink', { props: ['to'], setup: (_, { slots }) => () => h('a', slots.default?.()) })
  const ctx = {}
  await renderToString(app, ctx)
  return (ctx.teleports?.body || '').replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim()
}

describe('folder-based list picker modal', () => {
  const folders = [
    { id: 1, name: 'Папка ударений', category: 'stress' },
    { id: 2, name: '11 класс орфография', category: 'spelling' },
    { id: 3, name: 'Заполненная папка', category: 'spelling' },
  ]
  const lists = [
    { id: 10, folder_id: 1, name: 'Ударения ФИПИ', count: 13, review: 0 },
    { id: 20, folder_id: 2, name: 'Корни с чередованием', count: 6, review: 0 },
    { id: 30, folder_id: 3, name: 'Уже прикреплённый', count: 5, review: 0 },
  ]

  it('shows category folders instead of dumping all lists into one flat list', async () => {
    const text = await renderPicker({
      title: 'Назначить списки',
      subtitle: 'Группа 11А',
      folders,
      lists,
      excludedIds: [],
      actionLabel: 'Назначить',
    })
    expect(text).toContain('Папки и классы')
    expect(text).toContain('Папка ударений')
    expect(text).toContain('1 список · 13 заданий')
    expect(text).not.toContain('Ударения ФИПИ')
    expect(text).not.toContain('Корни с чередованием')
    expect(text).toContain('Назначить · 0')
  })

  it('opens on initialCategory for study profiles and marks fully attached folders', async () => {
    const text = await renderPicker({
      title: 'Выберите списки из базы',
      subtitle: 'Иван',
      folders,
      lists,
      excludedIds: [30],
      initialCategory: 'spelling',
      actionLabel: 'Прикрепить',
    })
    expect(text).toContain('11 класс орфография')
    expect(text).toContain('1 список · 6 заданий')
    expect(text).toContain('Заполненная папка')
    expect(text).toContain('Все списки уже добавлены')
    expect(text).toContain('Прикрепить · 0')
  })

  it('aggregates nested subfolder lists onto root folder cards', async () => {
    const nestedFolders = [
      { id: 1, name: '11 класс', category: 'spelling', parent_id: null },
      { id: 2, name: 'ЕГЭ', category: 'spelling', parent_id: 1 },
    ]
    const nestedLists = [
      { id: 10, folder_id: 2, name: 'Задание 9', count: 15, review: 0 },
    ]
    const text = await renderPicker({
      title: 'Назначить списки',
      subtitle: 'Группа 11А',
      folders: nestedFolders,
      lists: nestedLists,
      excludedIds: [],
      initialCategory: 'spelling',
      actionLabel: 'Назначить',
    })
    expect(text).toContain('11 класс')
    expect(text).toContain('1 список · 15 заданий')
    expect(text).not.toContain('ЕГЭ')
  })
})
