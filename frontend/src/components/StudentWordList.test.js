import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import Icon from './Icon.vue'
import StudentWordList from './StudentWordList.vue'

async function renderWords(props) {
  const app = createSSRApp({ render: () => h(StudentWordList, props) })
  app.component('Icon', Icon)
  const html = await renderToString(app)
  const rawText = html.replace(/<[^>]*>/g, '')
  return {
    html,
    rawText,
    text: html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim(),
  }
}

describe('teacher student word list breakdown', () => {
  const items = [
    {
      id: 1,
      source: 'опас(,т)ный',
      solution: 'опасный',
      data: { parts: [{ text: 'опас' }, { hint: '', options: ['', 'т'], correct: '' }, { text: 'ный' }] },
      status: 'correct',
      wrong_attempts: 0,
    },
    {
      id: 2,
      source: 'к(о,а)рова',
      solution: 'корова',
      data: { parts: [{ text: 'к' }, { hint: '', options: ['о', 'а'], correct: 'о' }, { text: 'рова' }] },
      status: 'fixed',
      wrong_attempts: 2,
    },
    {
      id: 3,
      source: 'ж(е,и)лезо',
      solution: 'железо',
      data: { parts: [{ text: 'ж' }, { hint: '', options: ['е', 'и'], correct: 'е' }, { text: 'лезо' }] },
      status: 'mistake',
      wrong_attempts: 1,
    },
    {
      id: 4,
      source: 'с(о,а)бака',
      solution: 'собака',
      data: { parts: [{ text: 'с' }, { hint: '', options: ['о', 'а'], correct: 'о' }, { text: 'бака' }] },
      status: 'new',
      wrong_attempts: 0,
    },
  ]

  it('renders filter counters and distinct statuses for clean, fixed, mistake, and unanswered words', async () => {
    const { text, rawText } = await renderWords({ items, category: 'spelling' })
    expect(text).toContain('Все 4')
    expect(text).toContain('Были ошибки 2')
    expect(text).toContain('Не закрыты 1')
    expect(text).toContain('Исправлено 1')
    expect(text).toContain('С 1-го раза 1')
    expect(text).toContain('Не решено 1')

    expect(rawText).toContain('опасный')
    expect(text).toContain('Верно с 1-й попытки')
    expect(rawText).toContain('корова')
    expect(text).toContain('Исправлено · 2 ошибки')
    expect(rawText).toContain('железо')
    expect(text).toContain('Не закрыто · 1 ошибка')
    expect(rawText).toContain('собака')
    expect(text).toContain('Ещё не решено')
  })

  it('supports initialFilter so teachers can focus directly on problem words', async () => {
    const { rawText } = await renderWords({ items, category: 'spelling', initialFilter: 'troubled' })
    expect(rawText).toContain('корова')
    expect(rawText).toContain('железо')
    expect(rawText).not.toContain('опасный')
    expect(rawText).not.toContain('собака')
  })
})
