export const categories = [
  { id: 'stress', name: 'Орфоэпия', description: 'Ударения и произношение', icon: 'AudioLines', short: 'Ударения', sample: 'дЕрево\nкаталОг\n[песочный] зАмок\nзамОк [дверной]\nА́рка', help: 'Одно русское слово на строке. Ударная гласная — заглавная; для первой буквы добавьте знак ударения: А́рка. Пояснение в квадратных скобках может стоять в любом месте: [песочный] зАмок, зАмок [песочный] или зА[песочный]мок. Оно остаётся на исходном месте и не является частью ответа. Пояснений может быть несколько, вложенные скобки не допускаются. Слова без явного ударения проверяются автоматически; неоднозначные требуют ручной проверки.' },
  { id: 'spelling', name: 'Орфография', description: 'Буквы на своих местах', icon: 'SpellCheck', short: 'Правописание', sample: 'Ж(е,и)лезо\nт(е,)ст\nграм(,м)ота [без удвоения]\nПо( ,)этому\n[значит «потому»] По(, )этому\nс(ло,ла)в(о,а,и,е)', help: 'Одна строка — одно задание. В скобках варианты через запятую, первый всегда верный. Пустой вариант — отсутствие символа: т(е,)ст или грам(,м)ота. Один пробел — настоящий пробел: По( ,)этому (раздельно), По(, )этому (слитно). Не добавляйте пробелы после запятых для оформления! Пропусков может быть несколько. Пояснение [контекст] может стоять в любом месте задания, в том числе внутри слова; оно не входит в ответ. После верного пустого ответа слово отображается без ∅.' },
  { id: 'grammar', name: 'Грамматические нормы', description: 'Формы слов в контексте', icon: 'TextCursorInput', short: 'Грамматика', sample: 'Установка оборудования для фильтрации воды в будущем (сберечь|сбережет,сберегет,сберечет,сбережгет) здоровье жителей города.', help: 'Одна строка — одно задание. В скобках до | — начальная форма, после | — варианты через запятую. Первый вариант верный. Можно несколько пропусков. Варианты непустые, без повторов; вложенные скобки не допускаются. Пояснение [контекст] можно вставить в любом месте предложения; оно не является частью ответа: Он (сберечь|сбережёт,сберегёт) здоровье [о будущем].' },
  { id: 'lexical', name: 'Лексические нормы', description: 'Исключение лишнего слова', icon: 'Eraser', short: 'Лексика', sample: '[Коренной] абориген далёкой Австралии, живущий в глубине континента, бережно хранит обычаи и традиции своих предков уже много веков.\nНа память о поездке туристы купили [памятные] сувениры в местной лавке.\nМолодой актёр [впервые] дебютировал на сцене столичного театра.', help: 'Одна строка — одно предложение. Заключите ровно одно лишнее слово в квадратные скобки: [Коренной] абориген…. Знаки препинания оставляйте за скобками: [слово], а не [слово,]. Внутри скобок должно быть одно слово без пробелов; в предложении — минимум два слова. Пояснения в квадратных скобках в этом типе заданий не используются.' },
]
export const categoryById = id => categories.find(c => c.id === id) || categories[0]
export const vowels = 'аеёиоуыэюя'
export const displayText = value => typeof value === 'string' ? value.replaceAll('ё', 'е').replaceAll('Ё', 'Е') : value
export const displayOption = value => value === '' ? '∅' : value === ' ' ? '␣' : value
export const normalizeOption = value => value && /^\s+$/.test(value) ? ' ' : value.trim()
const lexicalWordRe = /[а-яА-ЯёЁa-zA-Z0-9]+(?:-[а-яА-ЯёЁa-zA-Z0-9]+)*/g
export function lexicalTokens(sentence) {
  const tokens = []
  let last = 0
  let index = 0
  for (const match of sentence.matchAll(lexicalWordRe)) {
    if (match.index > last) tokens.push({ text: sentence.slice(last, match.index) })
    tokens.push({ word: match[0], index: index++ })
    last = match.index + match[0].length
  }
  if (last < sentence.length) tokens.push({ text: sentence.slice(last) })
  return tokens
}
// Layout references keep annotations out of answers and preserve letter/gap
// indexes even when an explanation appears inside a word.
export function taskSegments(item) {
  const data = item.data || item
  if ('tokens' in data) {
    const words = data.tokens.filter(t => 'word' in t)
    let idx = 0
    const layout = item.layout || data.tokens.map(t => ('word' in t ? { token: idx++ } : t))
    return layout.map(part => ('token' in part ? { ...part, value: words[part.token]?.word ?? '' } : part))
  }
  const gaps = data.parts?.filter(p => 'options' in p) || []
  const layout = item.layout || [
    ...(data.explanation ? [{ explanation: data.explanation }, { text: ' ' }] : []),
    ...('word' in data ? [...data.word].map((_, letter) => ({ letter })) : data.parts.map(p => 'text' in p ? p : { gap: gaps.indexOf(p) })),
  ]
  return layout.map(part => 'letter' in part ? { ...part, value: data.word[part.letter] } : 'gap' in part ? { ...part, part: gaps[part.gap] } : part)
}
export function taskEditor(item, category) {
  if (category === 'lexical') {
    return {
      sentence: item.data.tokens.map(t => ('word' in t ? t.word : t.text)).join(''),
      target: item.data.target,
    }
  }
  const gaps = item.data.parts?.filter(p => 'options' in p) || []
  const parts = []
  let gap = 0
  // Keep the original annotated fields, including annotations inside options.
  const text = item.source.replace(/\[[^\[\]]*\]|\((?:\[[^\[\]]*\]|[^()[\]])*\)/g, token => {
    if (token.startsWith('[')) return token
    const fields = token.slice(1, -1).split(/([,|])(?![^\[]*\])/)
    let hint = ''
    if (category === 'grammar') { hint = fields.shift(); fields.shift() }
    const options = fields.filter((_, i) => i % 2 === 0)
    parts.push({ ...gaps[gap++], hint, options })
    return '▢'
  })
  let index = 0
  if (category === 'stress') return { word: text.replace(/\[[^\[\]]*\]|[^\[\]]+/g, value => value.startsWith('[') ? value : value.replace(/\u0301/g, '').toLowerCase()) }
  return { text, parts: text.split('▢').flatMap((s, i, all) => [
    ...(s ? [{ text: s }] : []), ...(i < all.length - 1 ? [parts[index++]] : []),
  ]) }
}
export function stressLetters(word) {
  let index = 0
  return (word.match(/\[[^\[\]]*\]|[\s\S]/g) || []).map(value => /^\[[^\[\]]*\]$/.test(value) || /\s/.test(value)
    ? { text: value } : { value, letter: index++ })
}
export function serializeTask(data, category) {
  if ('tokens' in data) {
    let idx = 0
    return data.tokens.map(t => ('text' in t ? t.text : idx++ === data.target ? `[${t.word}]` : t.word)).join('')
  }
  const prefix = data.explanation ? `[${data.explanation}] ` : ''
  if ('word' in data) return prefix + stressLetters(data.word).map(p => 'text' in p ? p.text : p.letter === data.stress ? p.value.toUpperCase() + (p.letter === 0 ? '\u0301' : '') : p.value).join('')
  return prefix + data.parts.map(p => 'text' in p ? p.text : `(${category === 'grammar' ? `${p.hint}|` : ''}${p.options.join(',')})`).join('')
}
export function importPrompt(id) {
  const category = categoryById(id)
  if (id === 'lexical') {
    return `Преобразуй приведённый ниже материал в формат импорта uTutor. Тип заданий: ${category.name} (исключение лишнего слова).\nВерни только готовый текст: без Markdown, нумерации, заголовков, пояснений и комментариев. Одна строка — одно предложение. Не более 3000 строк. Сохраняй ё, исходный текст предложения и правильный ответ. Не выдумывай спорные ответы: если в предложении нет однозначно лишнего слова или данных недостаточно, сначала запроси уточнение.\n${category.help}\nПравила разметки:\n- Выделяй квадратными скобками ровно одно лишнее слово (плеоназм или тавтологию), которое ученик должен исключить из предложения.\n- Не включай пробелы и знаки препинания внутрь квадратных скобок: правильно «[слово],», неправильно «[слово,]».\n- Не добавляй никаких пояснений или комментариев в квадратных скобках — квадратные скобки используются строго для лишнего слова.\n- Если в исходнике лишнее слово указано отдельно (например, после тире как ответ, жирным, курсивом или заглавными буквами), верни исходное предложение в обычном регистре и заключи это лишнее слово в [квадратные скобки] прямо на его месте в предложении.\nПримеры:\n${category.sample}\n\nМатериал для преобразования:\n[вставьте свой список]`
  }
  return `Преобразуй приведённый ниже материал в формат импорта uTutor. Тип заданий: ${category.name}.\nВерни только готовый текст: без Markdown, нумерации, заголовков и комментариев. Одна строка — одно задание. Не более 3000 строк. Сохраняй ё, контекст и правильные ответы. Не выдумывай спорные ответы: если данных недостаточно, сначала запроси уточнение.\n${category.help}\n${id === 'grammar' ? 'Формат: текст (начальная форма|правильная словоформа,неправильная словоформа). Нужно минимум два разных непустых варианта. Можно несколько пропусков. Пояснение [контекст] может стоять в любом месте строки.' : id === 'stress' ? 'Ровно одна отмеченная ударная гласная в каждом слове. Пояснения не должны содержать квадратные скобки внутри.' : 'Минимум два разных варианта в каждом пропуске. Не используй вложенные скобки. Строго различай пустую строку и один пробел в вариантах. Не обозначай отсутствие символа знаками ∅, Ø или подчёркиванием.'}\nПримеры:\n${category.sample}\n\nМатериал для преобразования:\n[вставьте свой список]`
}
export function shuffle(items, random = Math.random) {
  const copy = [...items]
  for (let i = copy.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1)); [copy[i], copy[j]] = [copy[j], copy[i]]
  }
  return copy
}
export function addRandom(items, selected, count) {
  return new Set([...selected, ...shuffle(items.filter(i => !selected.has(i.id) && !i.needs_review && i.status !== 'correct')).slice(0, count).map(i => i.id)])
}
export function duplicateRowIndexes(rows) {
  const normalize = value => value.normalize('NFC').toLowerCase().replace(/\s+/g, ' ').trim()
  const groups = new Map()
  rows.forEach((row, index) => {
    const data = row.data
    // Keep the correct answer distinct, but ignore the order of distractors.
    const optionKey = value => value === ' ' ? '\\SPACE' : normalize(value)
    const key = JSON.stringify([normalize(data.explanation || ''), 'word' in data ? normalize(data.word) : 'tokens' in data ? ['tokens', normalize(data.tokens.map(t => ('word' in t ? t.word : t.text)).join(''))] : data.parts.map(part =>
      'text' in part ? ['text', normalize(part.text)] : ['gap', normalize(part.hint), optionKey(part.correct), part.options.map(optionKey).sort()]
    )])
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(index)
  })
  return new Set([...groups.values()].filter(indexes => indexes.length > 1).flat())
}
export function percentage(correct, total) { return total ? Math.round(correct / total * 100) : 0 }
export function initials(name) { return name.split(/\s+/).slice(0, 2).map(s => s[0]).join('').toUpperCase() }
export function taskLabel(count) {
  const n = count % 100
  return n >= 11 && n <= 14 ? 'заданий' : count % 10 === 1 ? 'задание' : count % 10 >= 2 && count % 10 <= 4 ? 'задания' : 'заданий'
}
export function listLabel(count) {
  const n = count % 100
  return n >= 11 && n <= 14 ? 'списков' : count % 10 === 1 ? 'список' : count % 10 >= 2 && count % 10 <= 4 ? 'списка' : 'списков'
}
export function folderLabel(count) {
  const n = count % 100
  return n >= 11 && n <= 14 ? 'папок' : count % 10 === 1 ? 'папка' : count % 10 >= 2 && count % 10 <= 4 ? 'папки' : 'папок'
}
export function timesWord(count) {
  const n = count % 100
  return n >= 11 && n <= 14 ? 'раз' : count % 10 >= 2 && count % 10 <= 4 ? 'раза' : 'раз'
}
export function completionsLabel(count) {
  return `Пройден ${count} ${timesWord(count)}`
}
