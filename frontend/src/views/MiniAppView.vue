<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { categoryById, completionsLabel, displayOption, displayText, percentage, taskSegments, vowels } from '../utils'

const tg = window.Telegram?.WebApp
const initData = tg?.initData || ''
const headers = {
  'X-Telegram-Init-Data': initData,
  'X-Telegram-Student': new URLSearchParams(location.search).get('student') || '',
}

const state = ref('loading')
const data = ref(null)
const error = ref('')
const selectedAssignment = ref(null)
const details = ref(null)
const session = ref(null)
const choices = ref([])
const feedback = ref(null)
const busy = ref(false)
const pendingChoice = ref(null)
const restartTarget = ref(null)

const current = computed(() => session.value?.items?.[session.value.index])
const gaps = computed(() => current.value?.parts?.filter(part => 'options' in part) || [])
const complete = computed(() => Boolean(feedback.value?.complete))
const segments = computed(() => (current.value ? taskSegments(current.value) : []))
const roundTotal = computed(() => session.value?.round_total || session.value?.items?.length || 0)
const roundAnswered = computed(() => session.value?.round_answered || 0)
const roundCorrect = computed(() => session.value?.round_correct || 0)
const roundMistakes = computed(() => session.value?.round_mistakes || 0)
const roundRemaining = computed(() => Math.max(0, roundTotal.value - roundAnswered.value))
const isLastItem = computed(() => Boolean(session.value && session.value.index + 1 >= session.value.items.length))

async function request(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    ...options,
    headers: { ...headers, ...(options.headers || {}), 'Content-Type': 'application/json' },
    body: options.body ? JSON.stringify(options.body) : undefined,
  })
  const body = await response.json().catch(() => ({}))
  if (!response.ok) throw new Error(body.detail || 'Не удалось загрузить данные.')
  return body
}

async function load() {
  state.value = 'loading'
  error.value = ''
  try {
    data.value = await request('/telegram/me')
    state.value = 'home'
  } catch (e) {
    error.value = e.message
    state.value = 'error'
  }
}

onMounted(() => {
  tg?.ready()
  tg?.expand()
  tg?.BackButton?.onClick(goBack)
  window.addEventListener('popstate', goBack)
  load()
})

onBeforeUnmount(() => {
  tg?.BackButton?.offClick(goBack)
  window.removeEventListener('popstate', goBack)
})

function setBack(visible) {
  if (visible) tg?.BackButton?.show()
  else tg?.BackButton?.hide()
}

function openAssignment(assignment) {
  error.value = ''
  selectedAssignment.value = assignment
  details.value = null
  history.pushState({ mini: true }, '')
  setBack(true)
}

async function showDetails(assignment) {
  error.value = ''
  try {
    details.value = await request(`/telegram/assignments/${assignment.id}`)
  } catch (e) {
    error.value = e.message
  }
}

function isCurrentCompleted(assignment) {
  return Boolean(assignment && assignment.total > 0 && assignment.correct === assignment.total)
}

function askRestart(assignment) {
  if (busy.value) return
  error.value = ''
  restartTarget.value = assignment
}

async function confirmRestart() {
  const assignment = restartTarget.value
  if (!assignment || busy.value) return
  busy.value = true
  error.value = ''
  try {
    session.value = await request(`/telegram/assignments/${assignment.id}/restart`, { method: 'POST' })
    choices.value = session.value.choices || []
    feedback.value = session.value.feedback || null
    restartTarget.value = null
    details.value = null
    state.value = 'training'
    selectedAssignment.value = assignment
    history.pushState({ mini: true }, '')
    setBack(true)
  } catch (e) {
    error.value = e.message
    restartTarget.value = null
  } finally {
    busy.value = false
  }
}

async function start(assignment) {
  busy.value = true
  error.value = ''
  try {
    session.value = await request(`/telegram/assignments/${assignment.id}/sessions`, { method: 'POST' })
    choices.value = session.value.choices || []
    feedback.value = session.value.feedback || null
    state.value = 'training'
    selectedAssignment.value = assignment
    history.pushState({ mini: true }, '')
    setBack(true)
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

async function answer(value) {
  if (busy.value || complete.value) return
  busy.value = true
  pendingChoice.value = value
  error.value = ''
  const nextChoices = [...choices.value, value]
  try {
    const res = await request(`/telegram/sessions/${session.value.id}/answers`, {
      method: 'POST',
      body: { item_key: current.value.key, choices: nextChoices },
    })
    feedback.value = res
    choices.value = nextChoices
    if (res.session) session.value = res.session
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
    pendingChoice.value = null
  }
}

async function next() {
  if (!complete.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    session.value = await request(`/telegram/sessions/${session.value.id}/advance`, {
      method: 'POST',
      body: { item_key: current.value.key },
    })
    choices.value = session.value.choices || []
    feedback.value = session.value.feedback || null
    if (session.value.status === 'finished') {
      await load()
      state.value = 'home'
      selectedAssignment.value = null
      setBack(false)
    }
  } catch (e) {
    error.value = e.message
  } finally {
    busy.value = false
  }
}

async function goBack() {
  error.value = ''
  if (restartTarget.value) {
    restartTarget.value = null
    return
  }
  if (details.value) {
    details.value = null
    setBack(true)
    return
  }
  if (state.value === 'training') {
    state.value = 'home'
    selectedAssignment.value = null
    session.value = null
    setBack(false)
    await load()
    return
  }
  if (selectedAssignment.value) {
    selectedAssignment.value = null
    setBack(false)
    return
  }
  tg?.close?.()
}

function gapState(i) {
  if (i < choices.value.length) return feedback.value?.results?.[i] ? 'right' : 'wrong'
  return i === choices.value.length ? 'active' : 'waiting'
}

function isResolvedEmpty(i) {
  return i < choices.value.length && Boolean(feedback.value?.results?.[i]) && choices.value[i] === ''
}

function stressState(i) {
  if (!feedback.value) return ''
  if (i === feedback.value.correct_answers?.[0]) return 'right'
  if (i === choices.value[0]) return 'wrong'
  return 'dim'
}

function lexicalState(i) {
  if (!feedback.value) return ''
  if (i === feedback.value.correct_answers?.[0]) return 'right'
  if (i === choices.value[0]) return 'wrong'
  return 'dim'
}

function assignmentPercent(a) {
  return percentage(a.correct, a.total)
}
</script>

<template>
  <main class="mini-app">
    <div v-if="state === 'loading'" class="mini-loading">
      <span class="mini-spinner"></span>Загружаем задания…
    </div>

    <div v-else-if="state === 'error'" class="mini-error">
      <Icon name="AlertCircle" :size="32" />
      <h2>Не удалось открыть приложение</h2>
      <p>{{ error }}</p>
      <button class="mini-button primary" @click="load">Повторить</button>
    </div>

    <template v-else-if="state === 'home' && !selectedAssignment">
      <header class="mini-header">
        <div>
          <span class="mini-eyebrow">uTutor · домашние задания</span>
          <h1>Привет, {{ data.student.first_name || 'ученик' }}!</h1>
        </div>
        <div class="mini-avatar">
          <img v-if="data.student.avatar_url" :src="data.student.avatar_url" alt="" />
          <span v-else>{{ (data.student.first_name || '?')[0] }}</span>
        </div>
      </header>

      <div v-if="error" class="mini-inline-error">{{ error }}</div>

      <section class="mini-intro">
        <strong>Твои задания</strong>
        <span>{{ data.assignments.length }} списков</span>
      </section>

      <section v-if="data.assignments.length" class="mini-assignments">
        <article
          v-for="assignment in data.assignments"
          :key="assignment.id"
          class="mini-assignment"
          @click="isCurrentCompleted(assignment) ? askRestart(assignment) : start(assignment)"
        >
          <div class="mini-assignment-top">
            <span class="mini-list-icon"><Icon name="FileText" :size="19" /></span>
            <div class="mini-assignment-badges">
              <span v-if="assignment.completions > 0" class="mini-completions-badge">
                <Icon name="RotateCw" :size="11" />{{ completionsLabel(assignment.completions) }}
              </span>
              <span class="mini-category">{{ categoryById(assignment.category).short }}</span>
            </div>
          </div>
          <h2>{{ assignment.name }}</h2>
          <p>{{ assignment.total }} слов · {{ assignment.correct }} правильно · {{ assignment.mistakes }} ошибок</p>
          <div class="mini-progress">
            <span class="correct" :style="{ width: assignmentPercent(assignment) + '%' }"></span>
            <span class="mistake" :style="{ width: percentage(assignment.mistakes, assignment.total) + '%' }"></span>
          </div>
          <div class="mini-progress-foot">
            <span>{{ assignmentPercent(assignment) }}% освоено</span>
            <button type="button" class="mini-more" @click.stop="openAssignment(assignment)">Подробнее</button>
            <span v-if="assignment.correct !== assignment.total">
              {{ assignment.remaining + assignment.mistakes }} осталось <Icon name="ArrowRight" :size="14" />
            </span>
            <span v-else class="mini-done"><Icon name="Check" :size="14" />Готово</span>
          </div>
        </article>
      </section>

      <div v-else class="mini-empty">
        <Icon name="ClipboardList" :size="34" />
        <h2>Заданий пока нет</h2>
        <p>Преподаватель ещё не назначил тебе список.</p>
      </div>
    </template>

    <template v-else-if="state === 'home' && selectedAssignment && !details">
      <header class="mini-subheader">
        <button type="button" class="mini-back" @click="goBack"><Icon name="ChevronLeft" :size="20" /></button>
        <div>
          <span class="mini-eyebrow">
            {{ categoryById(selectedAssignment.category).short }}
            <template v-if="selectedAssignment.completions > 0"> · {{ completionsLabel(selectedAssignment.completions) }}</template>
          </span>
          <h1>{{ selectedAssignment.name }}</h1>
        </div>
      </header>

      <div v-if="error" class="mini-inline-error">{{ error }}</div>

      <section class="assignment-summary">
        <div><strong>{{ selectedAssignment.correct }}</strong><span>правильно</span></div>
        <div class="summary-mistake"><strong>{{ selectedAssignment.mistakes }}</strong><span>ошибок</span></div>
        <div><strong>{{ selectedAssignment.remaining }}</strong><span>новых слов</span></div>
      </section>

      <div class="mini-progress large">
        <span class="correct" :style="{ width: assignmentPercent(selectedAssignment) + '%' }"></span>
        <span class="mistake" :style="{ width: percentage(selectedAssignment.mistakes, selectedAssignment.total) + '%' }"></span>
      </div>

      <div class="mini-action-stack">
        <button
          v-if="isCurrentCompleted(selectedAssignment)"
          type="button"
          class="mini-button primary"
          :disabled="busy"
          @click="askRestart(selectedAssignment)"
        >
          <Icon name="RotateCcw" :size="18" />
          Пройти заново
        </button>
        <button
          v-else
          type="button"
          class="mini-button primary"
          :disabled="busy || selectedAssignment.total === 0"
          @click="start(selectedAssignment)"
        >
          <Icon name="Play" :size="18" />
          {{ selectedAssignment.correct || selectedAssignment.mistakes ? 'Продолжить тренировку' : 'Начать тренировку' }}
        </button>
        <button type="button" class="mini-button secondary" @click="showDetails(selectedAssignment)">
          <Icon name="ListFilter" :size="18" />Подробнее о словах
        </button>
      </div>

      <p v-if="isCurrentCompleted(selectedAssignment)" class="complete-note">
        <Icon name="CheckCircle2" :size="18" />Список завершён — все слова отвечены правильно.
      </p>
    </template>

    <template v-else-if="state === 'home' && details">
      <header class="mini-subheader">
        <button type="button" class="mini-back" @click="details = null"><Icon name="ChevronLeft" :size="20" /></button>
        <div>
          <span class="mini-eyebrow">Подробнее</span>
          <h1>{{ details.name }}</h1>
        </div>
      </header>

      <div class="detail-legend">
        <span><i class="dot correct-dot"></i>Правильно</span>
        <span><i class="dot mistake-dot"></i>Ошибки</span>
        <span><i class="dot new-dot"></i>Осталось</span>
      </div>

      <section class="word-details">
        <article v-for="item in details.items || []" :key="item.id" class="word-detail" :class="item.status">
          <span class="word-status">
            <Icon :name="item.status === 'correct' ? 'Check' : item.status === 'mistake' ? 'X' : 'Circle'" :size="15" />
          </span>
          <div>
            <span class="word-text">{{ details.category === 'lexical' ? item.source : displayText(item.source) }}</span>
            <small>
              {{ item.status === 'correct' ? 'Правильно' : item.status === 'mistake' ? 'Нужно повторить' : 'Ещё не отвечено' }}
            </small>
          </div>
        </article>
      </section>
    </template>

    <template v-else-if="state === 'training' && session && current">
      <header class="mini-training-header">
        <button type="button" class="mini-back" @click="goBack"><Icon name="ChevronLeft" :size="20" /></button>
        <div class="mini-training-counter">{{ session.index + 1 }} / {{ session.items.length }}</div>
        <div class="mini-round-progress" aria-label="Прогресс текущего раунда">
          <span class="correct" :style="{ width: percentage(roundCorrect, roundTotal) + '%' }"></span>
          <span class="mistake" :style="{ width: percentage(roundMistakes, roundTotal) + '%' }"></span>
          <span class="remaining" :style="{ width: percentage(roundRemaining, roundTotal) + '%' }"></span>
        </div>
      </header>

      <div class="mini-round-stats">
        <span class="correct-stat"><b>{{ roundCorrect }}</b> верно</span>
        <span class="mistake-stat"><b>{{ roundMistakes }}</b> ошибок</span>
        <span class="remaining-stat"><b>{{ roundRemaining }}</b> осталось</span>
      </div>

      <section class="mini-training">
        <div class="mini-question-wrap">
          <span v-if="current.retry" class="mini-retry-badge">
            <Icon name="RotateCcw" :size="12" />Повтор ошибки
          </span>
          <p class="mini-question">
            {{
              session.category === 'stress'
                ? 'Нажми на ударную гласную'
                : session.category === 'spelling'
                  ? 'Выбери правильное написание'
                  : session.category === 'lexical'
                    ? 'Исправьте лексическую ошибку, исключив лишнее слово'
                    : 'Выбери верную форму слова'
            }}
          </p>
        </div>

        <div class="mini-word-stage">
          <div v-if="session.category === 'stress'" class="mini-word stress-word"><template v-for="(segment, i) in segments" :key="`${session.index}-${i}`"><span v-if="'explanation' in segment" class="training-explanation">[{{ displayText(segment.explanation) }}]</span><span v-else-if="'text' in segment">{{ displayText(segment.text) }}</span><button v-else-if="vowels.includes(displayText(segment.value).toLowerCase())" type="button" :class="stressState(segment.letter)" :disabled="busy || complete" @click="answer(segment.letter)">{{ displayText(segment.value) + (feedback?.correct_answers?.[0] === segment.letter ? '\u0301' : '') }}</button><span v-else :class="{ dim: complete }">{{ displayText(segment.value) }}</span></template></div>

          <div v-else-if="session.category === 'lexical'" class="mini-word lexical-word"><template v-for="(segment, i) in segments" :key="`${session.index}-${i}`"><button v-if="'token' in segment" type="button" :class="lexicalState(segment.token)" :disabled="busy || complete" @click="answer(segment.token)">{{ segment.value }}</button><span v-else :class="{ dim: complete }">{{ segment.text }}</span></template></div>

          <div v-else class="mini-word" :class="{ 'grammar-word': session.category === 'grammar' }"><template v-for="(segment, i) in segments" :key="`${session.index}-${i}`"><span v-if="'explanation' in segment" class="training-explanation">[{{ displayText(segment.explanation) }}]</span><span v-else-if="'text' in segment">{{ displayText(segment.text) }}</span><span v-else class="mini-gap" :class="[gapState(segment.gap), { 'resolved-empty': isResolvedEmpty(segment.gap) }]"><template v-if="segment.gap < choices.length"><span class="chosen-part" :class="{ 'empty-chip': choices[segment.gap] === '' }">{{ feedback?.results?.[segment.gap] ? displayText(choices[segment.gap]) : displayOption(displayText(choices[segment.gap])) }}</span><span v-if="!feedback?.results?.[segment.gap]" class="correct-part" :class="{ 'empty-chip': feedback?.correct_answers?.[segment.gap] === '' }">{{ displayOption(displayText(feedback?.correct_answers?.[segment.gap])) }}</span></template><span v-else-if="session.category === 'grammar'" class="mini-grammar-hint">({{ displayText(segment.part.hint) }})</span><span v-else class="mini-gap-blank">_</span></span></template></div>
        </div>

        <div v-if="!['stress', 'lexical'].includes(session.category) && !complete" class="mini-options">
          <button
            v-for="(option, idx) in gaps[choices.length]?.options"
            :key="`${session.index}-${choices.length}-${idx}`"
            type="button"
            :disabled="busy"
            @click="answer(option)"
          >
            <span>{{ displayOption(displayText(option)) }}</span>
            <small v-if="option === ''">без символа</small>
            <small v-else-if="option === ' '">пробел</small>
          </button>
        </div>

        <div v-if="!['stress', 'lexical'].includes(session.category) && gaps.length > 1 && !complete" class="mini-gap-steps">
          Пропуск {{ Math.min(choices.length + 1, gaps.length) }} из {{ gaps.length }}
        </div>

        <div v-if="error" class="mini-inline-error">{{ error }}</div>

        <div v-if="complete" class="mini-feedback" :class="feedback.correct ? 'right' : 'wrong'">
          <Icon :name="feedback.correct ? 'CheckCircle2' : 'CircleX'" :size="20" />
          <span>{{ feedback.correct ? 'Верно' : 'Есть ошибка — слово повторится в этой тренировке' }}</span>
        </div>

        <button v-if="complete" type="button" class="mini-button primary next" :disabled="busy" @click="next">
          {{ isLastItem ? 'Готово' : 'Дальше' }}
          <Icon name="ArrowRight" :size="17" />
        </button>
      </section>
    </template>

    <div v-if="restartTarget" class="mini-confirm-overlay" role="dialog" aria-modal="true" @click.self="!busy && (restartTarget = null)">
      <div class="mini-confirm-dialog">
        <span class="mini-confirm-icon"><Icon name="RotateCcw" :size="22" /></span>
        <h2>Начать список сначала?</h2>
        <p>
          «{{ restartTarget.name }}» уже пройден<template v-if="restartTarget.completions > 0"> ({{ completionsLabel(restartTarget.completions).toLowerCase() }})</template>.
          Ты пройдёшь все слова заново, а прошлый результат сохранится для преподавателя.
        </p>
        <div class="mini-confirm-actions">
          <button type="button" class="mini-button primary" :disabled="busy" @click="confirmRestart">
            <Icon name="RotateCcw" :size="16" />Начать сначала
          </button>
          <button type="button" class="mini-button secondary" :disabled="busy" @click="restartTarget = null">
            Отмена
          </button>
        </div>
      </div>
    </div>
  </main>
</template>

<style scoped>
.mini-app {
  min-height: 100dvh;
  background: linear-gradient(150deg, #f7fbff, #fff 45%);
  color: #20334a;
  padding: 20px 16px 34px;
  max-width: 560px;
  margin: auto;
}
.mini-header,
.mini-subheader {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin: 5px 0 26px;
}
.mini-header h1,
.mini-subheader h1 {
  font-size: 25px;
  letter-spacing: -0.8px;
  margin-top: 5px;
}
.mini-eyebrow {
  font-size: 11px;
  color: #79a5c4;
  text-transform: uppercase;
  letter-spacing: 1px;
}
.mini-avatar {
  width: 48px;
  height: 48px;
  border-radius: 17px;
  background: #e4f3ff;
  color: #4f97c5;
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: 600;
  overflow: hidden;
  flex-shrink: 0;
}
.mini-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.mini-intro {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 13px;
}
.mini-intro strong {
  font-size: 18px;
}
.mini-intro span {
  font-size: 12px;
  color: #91a2b4;
}
.mini-assignments {
  display: grid;
  gap: 13px;
}
.mini-assignment {
  padding: 18px;
  border: 1px solid #e0ebf4;
  border-radius: 17px;
  background: #fff;
  box-shadow: 0 7px 24px #337ba40b;
  cursor: pointer;
}
.mini-assignment:active {
  transform: scale(0.985);
}
.mini-assignment-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.mini-assignment-badges {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: flex-end;
}
.mini-completions-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  font-size: 11px;
  font-weight: 500;
  color: #369372;
  background: #eaf8f1;
  padding: 5px 8px;
  border-radius: 7px;
}
.mini-list-icon {
  width: 38px;
  height: 38px;
  border-radius: 12px;
  background: #edf7ff;
  color: #438fbf;
  display: flex;
  align-items: center;
  justify-content: center;
}
.mini-category {
  font-size: 11px;
  color: #86a1b7;
  background: #f5f8fb;
  padding: 5px 8px;
  border-radius: 7px;
}
.mini-assignment h2 {
  font-size: 17px;
  margin: 16px 0 7px;
  overflow-wrap: anywhere;
}
.mini-assignment p {
  font-size: 12px;
  color: #8c9cae;
  margin-bottom: 17px;
}
.mini-progress {
  height: 8px;
  border-radius: 8px;
  background: #edf2f6;
  overflow: hidden;
  display: flex;
}
.mini-progress span {
  height: 100%;
  transition: width 0.3s;
}
.mini-progress .correct {
  background: #54b896;
}
.mini-progress .mistake {
  background: #e68797;
}
.mini-progress-foot {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  margin-top: 10px;
  font-size: 12px;
  color: #79a18e;
}
.mini-more {
  border: 0;
  background: #f2f7fb;
  color: #4e83a8;
  padding: 4px 9px;
  border-radius: 7px;
  font-size: 11px;
  font-weight: 500;
}
.mini-progress-foot span:last-child {
  color: #93a1b0;
  display: flex;
  gap: 3px;
  align-items: center;
}
.mini-progress-foot .mini-done {
  color: #459d7f;
}
.mini-empty,
.mini-error,
.mini-loading {
  text-align: center;
  padding: 80px 15px;
  color: #8192a4;
}
.mini-empty svg,
.mini-error svg {
  color: #8dc0df;
  margin-bottom: 14px;
}
.mini-empty h2,
.mini-error h2 {
  font-size: 19px;
  color: #3c536b;
  margin-bottom: 8px;
}
.mini-empty p,
.mini-error p {
  font-size: 14px;
  line-height: 1.6;
}
.mini-inline-error {
  margin: 14px 0;
  padding: 11px 13px;
  border-radius: 10px;
  border: 1px solid #fecdd3;
  background: #fff5f6;
  color: #c94b60;
  font-size: 13px;
  text-align: left;
}
.mini-button {
  border: 0;
  border-radius: 12px;
  min-height: 48px;
  padding: 12px 17px;
  display: flex;
  justify-content: center;
  align-items: center;
  gap: 9px;
  font-size: 15px;
  font-weight: 600;
}
.mini-button.primary {
  background: #0284c7;
  color: #fff;
  box-shadow: 0 6px 14px #0284c72a;
}
.mini-button.secondary {
  background: #fff;
  color: #4b7797;
  border: 1px solid #dce9f2;
}
.mini-error .mini-button {
  margin: 22px auto 0;
}
.mini-back {
  width: 38px;
  height: 38px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 0;
  border-radius: 12px;
  background: #edf6fc;
  color: #5797bd;
  flex-shrink: 0;
}
.mini-subheader {
  justify-content: flex-start;
}
.mini-subheader > div {
  min-width: 0;
}
.mini-subheader h1 {
  overflow-wrap: anywhere;
}
.assignment-summary {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 8px;
  text-align: center;
  margin: 32px 0 18px;
}
.assignment-summary div {
  padding: 13px 5px;
  border: 1px solid #e6eef4;
  border-radius: 12px;
  background: #fff;
}
.assignment-summary strong {
  display: block;
  font-size: 24px;
  color: #4fae8d;
}
.assignment-summary span {
  display: block;
  font-size: 11px;
  color: #8c9bab;
  margin-top: 4px;
}
.assignment-summary .summary-mistake strong {
  color: #df8292;
}
.mini-progress.large {
  height: 11px;
}
.mini-action-stack {
  display: grid;
  gap: 10px;
  margin-top: 27px;
}
.complete-note {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  color: #459d7f;
  font-size: 13px;
  margin-top: 22px;
}
.detail-legend {
  display: flex;
  gap: 12px;
  flex-wrap: wrap;
  color: #8292a3;
  font-size: 12px;
  margin: 20px 0 13px;
}
.detail-legend span {
  display: flex;
  align-items: center;
  gap: 5px;
}
.dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.correct-dot {
  background: #54b896;
}
.mistake-dot {
  background: #e68797;
}
.new-dot {
  background: #cbd5df;
}
.word-details {
  border-top: 1px solid #e8eef4;
}
.word-detail {
  display: flex;
  gap: 11px;
  align-items: center;
  padding: 14px 3px;
  border-bottom: 1px solid #e8eef4;
}
.word-status {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #f0f4f7;
  color: #9dabb8;
  flex-shrink: 0;
}
.word-detail.correct .word-status {
  background: #e8f8f1;
  color: #4daa88;
}
.word-detail.mistake .word-status {
  background: #fff0f2;
  color: #dc8190;
}
.word-text {
  font-size: 15px;
  display: block;
  overflow-wrap: anywhere;
}
.word-detail small {
  font-size: 11px;
  color: #8c9cac;
  display: block;
  margin-top: 4px;
}
.mini-training-header {
  display: flex;
  align-items: center;
  gap: 10px;
  position: relative;
  padding-bottom: 18px;
}
.mini-training-counter {
  font-size: 13px;
  color: #7892a8;
  margin-left: auto;
  margin-right: auto;
  padding-right: 38px;
}
.mini-round-progress {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 6px;
  background: #e9f0f5;
  border-radius: 6px;
  overflow: hidden;
  display: flex;
}
.mini-round-progress span {
  display: block;
  height: 100%;
  transition: width 0.25s ease;
}
.mini-round-progress .correct {
  background: #54b896;
}
.mini-round-progress .mistake {
  background: #e68797;
}
.mini-round-progress .remaining {
  background: #d9e2e9;
}
.mini-round-stats {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  padding: 11px 2px 0;
  color: #8b9aa8;
  font-size: 12px;
}
.mini-round-stats span {
  display: flex;
  align-items: center;
  gap: 4px;
}
.mini-round-stats b {
  font-size: 15px;
}
.mini-round-stats .correct-stat {
  color: #4da985;
}
.mini-round-stats .mistake-stat {
  color: #d87888;
}
.mini-round-stats .remaining-stat {
  color: #899aa8;
}
.mini-training {
  text-align: center;
  padding: 34px 0 15px;
}
.mini-question-wrap {
  margin-bottom: 30px;
}
.mini-retry-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 4px 10px;
  margin-bottom: 10px;
  border-radius: 999px;
  background: #fff7ed;
  border: 1px solid #fed7aa;
  color: #c26a1b;
  font-size: 11px;
  font-weight: 600;
}
.mini-question {
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 1px;
  color: #8ca5b7;
}
.mini-word-stage {
  min-height: 104px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 6px 2px;
}
.mini-word {
  width: 100%;
  font-size: 30px;
  font-weight: 500;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  color: #24384f;
}
.mini-word.grammar-word {
  font-size: 21px;
  line-height: 1.7;
}
.mini-word.lexical-word {
  font-size: 20px;
  line-height: 1.9;
}
.lexical-word button {
  display: inline;
  padding: 2px 6px;
  margin: 0 -1px;
  border: 1px solid #e4eff7;
  background: #f8fcff;
  color: #24384f;
  border-radius: 7px;
  font: inherit;
  line-height: 1.35;
  opacity: 1;
}
.lexical-word button:active:not(:disabled) {
  background: #e8f5ff;
  border-color: #93cef0;
  color: #0284c7;
}
.lexical-word button:disabled {
  opacity: 1;
  cursor: default;
}
.lexical-word button.right {
  background: #e6f8ef;
  color: #369771;
  border-color: #bfe8d6;
  text-decoration: line-through;
  text-decoration-thickness: 1.5px;
}
.lexical-word button.wrong {
  background: #fff0f2;
  color: #d67382;
  border-color: #f4cad1;
}
.lexical-word button.dim,
.lexical-word span.dim {
  opacity: 0.45;
  background: transparent;
  border-color: transparent;
}
.mini-word .training-explanation {
  font-size: 0.62em;
  color: #748799;
  font-weight: 400;
}
.stress-word {
  line-height: 1.6;
}
.stress-word button {
  display: inline-block;
  vertical-align: baseline;
  line-height: 1.22;
  min-width: 1.15em;
  padding: 1px 5px;
  margin: 0 1px;
  border: 1px solid #cfe6f4;
  background: #edf8ff;
  color: #398fbd;
  border-radius: 8px;
  font-family: inherit;
  font-size: inherit;
  font-weight: inherit;
  text-align: center;
  opacity: 1;
}
.stress-word button:disabled {
  opacity: 1;
  cursor: default;
}
.stress-word button.right {
  background: #e6f8ef;
  color: #369771;
  border-color: #bfe8d6;
}
.stress-word button.wrong {
  background: #fff0f2;
  color: #d67382;
  border-color: #f4cad1;
}
.stress-word button.dim,
.stress-word span.dim {
  opacity: 0.45;
}
.mini-gap {
  display: inline;
  position: relative;
}
.mini-gap.resolved-empty {
  display: inline;
  padding: 0;
  margin: 0;
  border: 0;
  min-width: 0;
  background: none;
}
.mini-gap.resolved-empty .chosen-part {
  display: none;
}
.mini-gap-blank {
  display: inline-block;
  min-width: 28px;
  height: 1.2em;
  vertical-align: baseline;
  color: transparent;
  border-bottom: 2.5px solid #cad8e2;
  margin: 0 2px;
}
.mini-gap.active .mini-gap-blank {
  border-bottom-color: #3898d8;
}
.mini-grammar-hint {
  color: #6b9ec2;
  background: #eff7ff;
  border-bottom: 1px dashed #acd2ee;
  padding: 1px 6px;
  border-radius: 6px;
  margin: 0 2px;
}
.mini-gap.right .chosen-part {
  color: #369771;
  font-weight: 600;
}
.mini-gap.wrong .chosen-part {
  text-decoration: line-through;
  color: #d87788;
  font-size: 0.8em;
  margin: 0 2px;
}
.mini-gap.wrong .chosen-part.empty-chip {
  text-decoration: none;
  display: inline-block;
  background: #fff0f2;
  border: 1px solid #f3cdd5;
  color: #d67382;
  border-radius: 6px;
  padding: 0 5px;
  font-size: 0.65em;
  line-height: 1.35;
  vertical-align: middle;
}
.mini-gap .correct-part {
  color: #369771;
  font-weight: 600;
  font-size: 0.72em;
  vertical-align: super;
  margin-left: 2px;
}
.mini-gap .correct-part.empty-chip {
  display: inline-block;
  background: #e9f9f1;
  border: 1px solid #bce8d4;
  border-radius: 6px;
  padding: 0 5px;
  font-size: 0.58em;
  line-height: 1.35;
}
.mini-options {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
  margin-top: 30px;
}
.mini-options button {
  min-height: 52px;
  padding: 8px 12px;
  border: 1px solid #dce9f2;
  background: #fff;
  border-radius: 12px;
  color: #35556e;
  font-size: 17px;
  font-weight: 500;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 2px;
  overflow-wrap: anywhere;
}
.mini-options button small {
  font-size: 11px;
  font-weight: 400;
  color: #8ca0b3;
}
.mini-options button:active:not(:disabled) {
  background: #edf8ff;
  border-color: #93cef0;
}
.mini-gap-steps {
  margin-top: 14px;
  font-size: 12px;
  color: #8fa2b4;
}
.mini-feedback {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  border-radius: 11px;
  padding: 13px;
  margin: 26px 0 13px;
  font-size: 14px;
  text-align: left;
}
.mini-feedback svg {
  flex-shrink: 0;
}
.mini-feedback.right {
  background: #eaf8f1;
  color: #399675;
}
.mini-feedback.wrong {
  background: #fff1f3;
  color: #ce6c7d;
}
.next {
  width: 100%;
}
.mini-confirm-overlay {
  position: fixed;
  inset: 0;
  z-index: 40;
  background: rgba(15, 23, 42, 0.42);
  backdrop-filter: blur(2px);
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 18px;
}
.mini-confirm-dialog {
  width: 100%;
  max-width: 360px;
  background: #fff;
  border-radius: 20px;
  padding: 22px 20px 18px;
  text-align: center;
  box-shadow: 0 18px 42px rgba(15, 23, 42, 0.22);
}
.mini-confirm-icon {
  width: 48px;
  height: 48px;
  margin: 0 auto 14px;
  border-radius: 15px;
  background: #edf7ff;
  color: #0284c7;
  display: flex;
  align-items: center;
  justify-content: center;
}
.mini-confirm-dialog h2 {
  font-size: 18px;
  color: #1e3148;
  margin-bottom: 8px;
}
.mini-confirm-dialog p {
  font-size: 13px;
  line-height: 1.55;
  color: #6f8296;
  margin-bottom: 18px;
}
.mini-confirm-actions {
  display: grid;
  gap: 8px;
}
@media (max-width: 380px) {
  .mini-app {
    padding-inline: 12px;
  }
  .mini-word {
    font-size: 26px;
  }
  .mini-word.grammar-word {
    font-size: 19px;
  }
  .mini-word.lexical-word {
    font-size: 18px;
  }
}
</style>
