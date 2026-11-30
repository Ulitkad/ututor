<script setup>
import { computed, ref, watch } from 'vue'
import TaskPreview from './TaskPreview.vue'

const props = defineProps({
  items: { type: Array, default: () => [] },
  category: { type: String, default: 'spelling' },
  initialFilter: { type: String, default: 'all' },
})

const filter = ref(props.initialFilter)
const showSolution = ref(true)
const query = ref('')

watch(() => props.items, () => {
  filter.value = props.initialFilter
  query.value = ''
})

const counts = computed(() => {
  const res = { all: props.items.length, troubled: 0, mistake: 0, fixed: 0, correct: 0, new: 0 }
  for (const item of props.items) {
    if (item.status === 'mistake') { res.mistake++; res.troubled++ }
    else if (item.status === 'fixed') { res.fixed++; res.troubled++ }
    else if (item.status === 'correct') res.correct++
    else res.new++
  }
  return res
})

const tabs = computed(() => [
  { id: 'all', label: 'Все', count: counts.value.all },
  { id: 'troubled', label: 'Были ошибки', count: counts.value.troubled },
  ...(counts.value.mistake ? [{ id: 'mistake', label: 'Не закрыты', count: counts.value.mistake }] : []),
  ...(counts.value.fixed ? [{ id: 'fixed', label: 'Исправлено', count: counts.value.fixed }] : []),
  { id: 'correct', label: 'С 1-го раза', count: counts.value.correct },
  { id: 'new', label: 'Не решено', count: counts.value.new },
])

const filteredItems = computed(() => {
  const q = query.value.trim().toLowerCase().replaceAll('ё', 'е')
  return props.items.filter(item => {
    const matchesFilter =
      filter.value === 'all' ? true :
      filter.value === 'troubled' ? (item.status === 'mistake' || item.status === 'fixed') :
      item.status === filter.value
    if (!matchesFilter) return false
    if (!q) return true
    const text = `${item.solution || ''} ${item.source || ''}`.toLowerCase().replaceAll('ё', 'е')
    return text.includes(q)
  })
})

function mistakeWord(count) {
  const n = count % 100
  if (n >= 11 && n <= 14) return 'ошибок'
  if (count % 10 === 1) return 'ошибка'
  if (count % 10 >= 2 && count % 10 <= 4) return 'ошибки'
  return 'ошибок'
}

function statusLabel(item) {
  if (item.status === 'correct') return 'Верно с 1-й попытки'
  if (item.status === 'fixed') return `Исправлено · ${item.wrong_attempts} ${mistakeWord(item.wrong_attempts)}`
  if (item.status === 'mistake') return `Не закрыто · ${item.wrong_attempts || 1} ${mistakeWord(item.wrong_attempts || 1)}`
  return 'Ещё не решено'
}

function statusIcon(status) {
  if (status === 'correct') return 'Check'
  if (status === 'fixed') return 'RotateCcw'
  if (status === 'mistake') return 'X'
  return 'Circle'
}
</script>

<template>
  <div class="word-progress">
    <div class="word-toolbar">
      <div class="word-filters" role="tablist" aria-label="Фильтр слов">
        <button
          v-for="tab in tabs"
          :key="tab.id"
          type="button"
          class="filter-pill"
          :class="[tab.id, { active: filter === tab.id }]"
          @click="filter = tab.id"
        >
          <span>{{ tab.label }}</span>
          <b>{{ tab.count }}</b>
        </button>
      </div>

      <div class="word-controls">
        <div v-if="items.length > 6" class="search-field compact-search">
          <Icon name="Search" :size="14" />
          <input v-model="query" type="search" placeholder="Найти слово…" aria-label="Найти слово" />
        </div>
        <div class="tabs mode-toggle">
          <button type="button" :class="{ active: showSolution }" @click="showSolution = true">Ответы</button>
          <button type="button" :class="{ active: !showSolution }" @click="showSolution = false">Варианты</button>
        </div>
      </div>
    </div>

    <div v-if="filteredItems.length" class="word-list">
      <article v-for="item in filteredItems" :key="item.id" class="word-row" :class="item.status">
        <span class="word-state-icon">
          <Icon :name="statusIcon(item.status)" :size="15" />
        </span>
        <div class="word-row-main">
          <div class="word-preview-line">
            <TaskPreview :item="item" :category="category" :solution="showSolution" />
          </div>
          <small class="word-meta">{{ statusLabel(item) }}</small>
        </div>
        <span class="word-badge" :class="item.status">
          {{
            item.status === 'correct'
              ? 'С 1-го раза'
              : item.status === 'fixed'
                ? 'Исправлено'
                : item.status === 'mistake'
                  ? 'Ошибка'
                  : 'Не решено'
          }}
        </span>
      </article>
    </div>

    <p v-else class="word-empty muted">
      {{ items.length ? 'В этой категории нет слов.' : 'В списке пока нет доступных заданий.' }}
    </p>
  </div>
</template>

<style scoped>
.word-progress {
  display: grid;
  gap: 14px;
}
.word-toolbar {
  display: flex;
  flex-direction: column;
  gap: 11px;
}
.word-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.filter-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 11px;
  border-radius: 999px;
  border: 1px solid #e3ebf3;
  background: #f8fafc;
  color: #607388;
  font-size: 13px;
  font-weight: 500;
}
.filter-pill b {
  font-size: 12px;
  font-weight: 600;
  color: #8899ab;
}
.filter-pill:hover {
  border-color: #c5d9ec;
  background: #f1f7fd;
}
.filter-pill.active {
  border-color: #7cc4f0;
  background: #eff8ff;
  color: #0284c7;
}
.filter-pill.active b {
  color: #0284c7;
}
.word-controls {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.compact-search {
  flex: 1 1 200px;
  max-width: 280px;
}
.compact-search input {
  width: 100%;
  padding: 8px 11px 8px 33px;
}
.mode-toggle {
  margin-left: auto;
}
.word-list {
  border: 1px solid #e6eef5;
  border-radius: 13px;
  overflow: hidden;
  max-height: 46vh;
  overflow-y: auto;
  background: #fff;
}
.word-row {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 15px;
  border-bottom: 1px solid #eef3f8;
}
.word-row:last-child {
  border-bottom: 0;
}
.word-state-icon {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  background: #f1f5f9;
  color: #94a3b8;
}
.word-row.correct .word-state-icon {
  background: #e8f8f1;
  color: #369771;
}
.word-row.fixed .word-state-icon {
  background: #fff7ed;
  color: #c26a1b;
}
.word-row.mistake .word-state-icon {
  background: #fff0f2;
  color: #d66879;
}
.word-row-main {
  flex: 1;
  min-width: 0;
}
.word-preview-line {
  font-size: 16px;
  color: #1e2f44;
  overflow-wrap: anywhere;
}
.word-meta {
  display: block;
  margin-top: 3px;
  font-size: 13px;
  color: #8496a9;
}
.word-badge {
  padding: 4px 9px;
  border-radius: 7px;
  font-size: 12px;
  font-weight: 500;
  white-space: nowrap;
  flex-shrink: 0;
  background: #f3f6fa;
  color: #7d8ea3;
}
.word-badge.correct {
  background: #ecfdf5;
  color: #369771;
}
.word-badge.fixed {
  background: #fff7ed;
  color: #c26a1b;
}
.word-badge.mistake {
  background: #fff1f2;
  color: #d66879;
}
.word-empty {
  text-align: center;
  padding: 28px 14px;
}
@media (max-width: 640px) {
  .word-row {
    align-items: flex-start;
    flex-wrap: wrap;
  }
  .word-badge {
    margin-left: 42px;
  }
  .compact-search {
    max-width: none;
  }
}
</style>
