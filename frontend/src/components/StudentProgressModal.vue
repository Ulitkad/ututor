<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { api } from '../api'
import Modal from './Modal.vue'
import EmptyState from './EmptyState.vue'
import StudentPassHistory from './StudentPassHistory.vue'
import { categoryById, completionsLabel, initials, percentage } from '../utils'

const props = defineProps({
  student: { type: Object, required: true },
  initialListId: { type: Number, default: null },
})
const emit = defineEmits(['close'])

const loading = ref(true)
const error = ref('')
const report = ref(null)
const activeListId = ref(props.initialListId)
const listFilter = ref('all')

async function load() {
  loading.value = true
  error.value = ''
  try {
    report.value = await api(`/telegram/students/${props.student.id}/progress`)
    if (props.initialListId && report.value.lists.some(l => l.list_id === props.initialListId)) {
      activeListId.value = props.initialListId
    }
  } catch (e) {
    error.value = e.message
  } finally {
    loading.value = false
  }
}

onMounted(load)
watch(() => props.student?.id, load)

const studentInfo = computed(() => report.value?.student || props.student)
const summary = computed(() => report.value?.summary || {
  lists_total: 0, lists_completed: 0, total: 0, correct: 0, clean: 0, fixed: 0, mistakes: 0, with_mistakes: 0, remaining: 0,
})
const lists = computed(() => report.value?.lists || [])
const activeList = computed(() => lists.value.find(item => item.list_id === activeListId.value) || null)

function listState(list) {
  if (list.completed || (list.total > 0 && list.correct === list.total)) return 'done'
  if (list.correct > 0 || list.mistakes > 0) return 'active'
  return 'new'
}

const listTabs = computed(() => {
  const all = lists.value
  return [
    { id: 'all', label: 'Все', count: all.length },
    { id: 'active', label: 'В работе', count: all.filter(l => listState(l) === 'active').length },
    { id: 'done', label: 'Готово', count: all.filter(l => listState(l) === 'done').length },
    { id: 'new', label: 'Не начато', count: all.filter(l => listState(l) === 'new').length },
  ]
})

const filteredLists = computed(() => {
  if (listFilter.value === 'all') return lists.value
  return lists.value.filter(l => listState(l) === listFilter.value)
})

const subtitle = computed(() => {
  const parts = []
  if (studentInfo.value?.username) parts.push(`@${studentInfo.value.username}`)
  if (report.value?.groups?.length) parts.push(report.value.groups.map(g => g.name).join(', '))
  return parts.join(' · ')
})
</script>

<template>
  <Modal :title="studentInfo.name || 'Прогресс ученика'" :subtitle="subtitle" wide @close="emit('close')">
    <div class="modal-body student-progress-body">
      <div v-if="loading" class="loading">
        <Icon name="LoaderCircle" class="spin" />Загружаем прогресс ученика…
      </div>

      <div v-else-if="error" class="error-box">
        {{ error }} <button type="button" class="underline" @click="load">Повторить</button>
      </div>

      <template v-else-if="activeList">
        <div class="drill-header">
          <button type="button" class="btn secondary sm" @click="activeListId = null">
            <Icon name="ArrowLeft" :size="15" />Все списки ученика
          </button>
          <div class="drill-meta">
            <span class="badge">{{ categoryById(activeList.category).short }}</span>
            <span class="muted">{{ activeList.folder }}</span>
            <span v-for="group in activeList.groups" :key="group.id" class="badge neutral">{{ group.name }}</span>
          </div>
        </div>

        <div class="drill-title-card">
          <div>
            <h3>{{ activeList.name }}</h3>
            <p class="muted">
              Освоено {{ activeList.correct }} из {{ activeList.total }} ({{ percentage(activeList.correct, activeList.total) }}%)
              <template v-if="activeList.fixed"> · исправлено после ошибок: {{ activeList.fixed }}</template>
              <template v-if="activeList.mistakes"> · не закрыто: {{ activeList.mistakes }}</template>
            </p>
          </div>
          <div class="drill-badges">
            <span v-if="activeList.completions > 0" class="badge completions-badge">
              <Icon name="RotateCw" :size="12" />{{ completionsLabel(activeList.completions) }}
            </span>
            <span class="badge" :class="activeList.current_completed ? 'green' : activeList.mistakes ? 'rose' : activeList.completed ? '' : 'neutral'">
              {{ activeList.current_completed ? 'Выполнено' : activeList.completed ? 'Повтор' : activeList.correct || activeList.mistakes ? 'В работе' : 'Не начато' }}
            </span>
          </div>
        </div>

        <StudentPassHistory :passes="activeList.passes || []" :fallback-items="activeList.items" :category="activeList.category" />
      </template>

      <template v-else>
        <div v-if="lists.length" class="overview-stats">
          <div class="stat-box">
            <span>Списков готово</span>
            <strong>{{ summary.lists_completed }} <small>/ {{ summary.lists_total }}</small></strong>
          </div>
          <div class="stat-box green">
            <span>Освоено слов</span>
            <strong>{{ summary.correct }} <small>/ {{ summary.total }}</small></strong>
          </div>
          <div class="stat-box">
            <span>С 1-го раза</span>
            <strong>{{ summary.clean }}</strong>
          </div>
          <div class="stat-box" :class="{ amber: summary.with_mistakes > 0 }">
            <span>Были ошибки</span>
            <strong>{{ summary.with_mistakes }}</strong>
          </div>
        </div>

        <div v-if="lists.length > 1" class="list-filter-bar">
          <button
            v-for="tab in listTabs"
            :key="tab.id"
            type="button"
            class="filter-chip"
            :class="{ active: listFilter === tab.id }"
            @click="listFilter = tab.id"
          >
            {{ tab.label }} <b>{{ tab.count }}</b>
          </button>
        </div>

        <div v-if="filteredLists.length" class="student-lists">
          <button
            v-for="list in filteredLists"
            :key="list.list_id"
            type="button"
            class="student-list-card"
            @click="activeListId = list.list_id"
          >
            <div class="student-list-top">
              <div class="student-list-title">
                <span class="file-icon"><Icon :name="categoryById(list.category).icon" :size="18" /></span>
                <div>
                  <strong>{{ list.name }}</strong>
                  <small>
                    {{ categoryById(list.category).short }} · {{ list.folder }}
                    <template v-if="list.groups?.length"> · {{ list.groups.map(g => g.name).join(', ') }}</template>
                  </small>
                </div>
              </div>
              <div class="student-list-right">
                <span v-if="list.completions > 0" class="badge completions-badge">
                  <Icon name="RotateCw" :size="11" />{{ completionsLabel(list.completions) }}
                </span>
                <span
                  class="badge"
                  :class="list.current_completed ? 'green' : listState(list) === 'done' || listState(list) === 'active' ? '' : 'neutral'"
                >
                  {{ list.current_completed ? 'Готово' : list.completed ? 'Повтор' : listState(list) === 'active' ? 'В работе' : 'Не начато' }}
                </span>
                <Icon name="ChevronRight" :size="17" class="muted" />
              </div>
            </div>

            <div class="segmented-bar">
              <span class="seg-clean" :style="{ width: percentage(list.clean, list.total) + '%' }"></span>
              <span class="seg-fixed" :style="{ width: percentage(list.fixed, list.total) + '%' }"></span>
              <span class="seg-mistake" :style="{ width: percentage(list.mistakes, list.total) + '%' }"></span>
            </div>

            <div class="student-list-stats">
              <span class="ok-text">{{ list.correct }} / {{ list.total }} освоено</span>
              <span v-if="list.clean">с 1-го раза: {{ list.clean }}</span>
              <span v-if="list.fixed" class="fixed-text">исправлено: {{ list.fixed }}</span>
              <span v-if="list.mistakes" class="err-text">с ошибкой: {{ list.mistakes }}</span>
              <span v-if="list.remaining">осталось: {{ list.remaining }}</span>
            </div>
          </button>
        </div>

        <p v-else-if="lists.length" class="muted text-center py-6">Нет списков с выбранным статусом.</p>

        <EmptyState
          v-else
          icon="ClipboardList"
          title="Задания ещё не назначены"
          text="Добавьте ученика в группу в разделе «Домашние задания» и назначьте список слов."
        />
      </template>
    </div>

    <footer class="modal-footer">
      <button type="button" class="btn secondary" @click="emit('close')">Закрыть</button>
    </footer>
  </Modal>
</template>

<style scoped>
.student-progress-body {
  display: grid;
  gap: 16px;
}
.overview-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}
.stat-box {
  padding: 13px 14px;
  border-radius: 13px;
  border: 1px solid #e6eef5;
  background: #f9fbfe;
}
.stat-box span {
  display: block;
  font-size: 12px;
  color: #7d8fa3;
  margin-bottom: 5px;
}
.stat-box strong {
  font-size: 21px;
  font-weight: 650;
  color: #1e3148;
}
.stat-box small {
  font-size: 14px;
  font-weight: 450;
  color: #8ea0b4;
}
.stat-box.green {
  background: #f2fbf7;
  border-color: #d6f1e4;
}
.stat-box.green strong {
  color: #2f8c6a;
}
.stat-box.amber {
  background: #fffaf3;
  border-color: #fde4bf;
}
.stat-box.amber strong {
  color: #c26a1b;
}
.list-filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}
.filter-chip {
  padding: 6px 12px;
  border-radius: 999px;
  border: 1px solid #e3ebf3;
  background: #f8fafc;
  color: #63768a;
  font-size: 13px;
  font-weight: 500;
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.filter-chip b {
  font-size: 12px;
  color: #8fa0b3;
}
.filter-chip.active {
  border-color: #7cc4f0;
  background: #eff8ff;
  color: #0284c7;
}
.filter-chip.active b {
  color: #0284c7;
}
.student-lists {
  display: grid;
  gap: 10px;
  max-height: 52vh;
  overflow-y: auto;
  padding-right: 2px;
}
.student-list-card {
  width: 100%;
  text-align: left;
  padding: 15px 16px;
  border-radius: 14px;
  border: 1px solid #e4edf5;
  background: #fff;
  display: grid;
  gap: 11px;
}
.student-list-card:hover {
  border-color: #9dd1f0;
  background: #fafdff;
}
.student-list-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
.student-list-title {
  display: flex;
  align-items: center;
  gap: 11px;
  min-width: 0;
}
.student-list-title strong {
  display: block;
  font-size: 15px;
  color: #1c2e42;
  overflow-wrap: anywhere;
}
.student-list-title small {
  display: block;
  margin-top: 3px;
  font-size: 13px;
  color: #8496a9;
  overflow-wrap: anywhere;
}
.student-list-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}
.segmented-bar {
  height: 8px;
  border-radius: 8px;
  background: #edf2f7;
  overflow: hidden;
  display: flex;
}
.segmented-bar span {
  height: 100%;
  transition: width 0.25s ease;
}
.seg-clean {
  background: #52b795;
}
.seg-fixed {
  background: #f0a44c;
}
.seg-mistake {
  background: #e68292;
}
.student-list-stats {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 13px;
  color: #7f91a4;
}
.ok-text {
  color: #369372;
  font-weight: 500;
}
.fixed-text {
  color: #c26a1b;
}
.err-text {
  color: #d46577;
}
.drill-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.drill-meta {
  display: flex;
  align-items: center;
  gap: 7px;
  flex-wrap: wrap;
}
.drill-title-card {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 12px;
  padding: 14px 16px;
  border-radius: 13px;
  background: #f8fbff;
  border: 1px solid #e4eef7;
}
.drill-title-card h3 {
  font-size: 17px;
  overflow-wrap: anywhere;
}
.drill-title-card p {
  margin-top: 4px;
  font-size: 14px;
}
.drill-badges {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  justify-content: flex-end;
  flex-shrink: 0;
}
.completions-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  background: #edf8f3;
  color: #2f8c6a;
  border: 1px solid #d1efe1;
}
@media (max-width: 720px) {
  .overview-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .student-list-top {
    align-items: flex-start;
    flex-direction: column;
  }
}
</style>
