import { describe, expect, it } from 'vitest'
import { createSSRApp, h } from 'vue'
import { renderToString } from 'vue/server-renderer'
import Icon from './Icon.vue'
import StudentPassHistory from './StudentPassHistory.vue'
import { completionsLabel } from '../utils'

async function renderHistory(props) {
  const app = createSSRApp({ render: () => h(StudentPassHistory, props) })
  app.component('Icon', Icon)
  const html = await renderToString(app)
  return {
    html,
    text: html.replace(/<[^>]*>/g, ' ').replace(/\s+/g, ' ').trim(),
  }
}

const passes = [
  {
    id: 'pass-1',
    pass_number: 1,
    status: 'completed',
    completed_at: '2026-12-13T10:00:00+00:00',
    total: 2,
    correct: 2,
    clean: 1,
    fixed: 1,
    mistakes: 0,
    with_mistakes: 1,
    remaining: 0,
    items: [
      {
        id: 1,
        source: 'каталОг',
        solution: 'каталОг',
        data: { word: 'каталог', stress: 5 },
        status: 'fixed',
        wrong_attempts: 1,
        first_wrong_choices: [1],
      },
      {
        id: 2,
        source: 'звонИт',
        solution: 'звонИт',
        data: { word: 'звонит', stress: 4 },
        status: 'correct',
        wrong_attempts: 0,
        first_wrong_choices: null,
      },
    ],
  },
  {
    id: 'current',
    pass_number: 2,
    status: 'in_progress',
    completed_at: null,
    total: 2,
    correct: 0,
    clean: 0,
    fixed: 0,
    mistakes: 0,
    with_mistakes: 0,
    remaining: 2,
    items: [],
  },
]

describe('StudentPassHistory', () => {
  it('renders progress bars for every pass and defaults to the latest pass with progress', async () => {
    const { html, text } = await renderHistory({ passes, category: 'stress' })

    expect(text).toContain('Прохождения (2)')
    expect(text).toContain('Прохождение 1')
    expect(text).toContain('50%')
    expect(text).toContain('Прохождение 2')
    expect(text).toContain('В процессе')
    expect(text).toContain('Ответ ученика:')
    expect(html).toContain('seg-clean')
    expect(html).toContain('seg-fixed')

    const classAttrs = [...html.matchAll(/class="([^"]*)"/g)].map(m => m[1].split(/\s+/))
    for (const tokens of classAttrs) {
      expect(tokens).not.toContain('fixed')
    }
  })

  it('formats Russian completions count labels properly', () => {
    expect(completionsLabel(1)).toBe('Пройден 1 раз')
    expect(completionsLabel(2)).toBe('Пройден 2 раза')
    expect(completionsLabel(4)).toBe('Пройден 4 раза')
    expect(completionsLabel(5)).toBe('Пройден 5 раз')
    expect(completionsLabel(11)).toBe('Пройден 11 раз')
    expect(completionsLabel(12)).toBe('Пройден 12 раз')
    expect(completionsLabel(21)).toBe('Пройден 21 раз')
    expect(completionsLabel(22)).toBe('Пройден 22 раза')
  })
})
