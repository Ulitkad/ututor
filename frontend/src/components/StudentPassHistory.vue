<script setup>
import { computed, ref, watch } from 'vue'
import StudentWordList from './StudentWordList.vue'
import { percentage } from '../utils'

const props = defineProps({
  passes: { type: Array, default: () => [] },
  fallbackItems: { type: Array, default: () => [] },
  category: { type: String, default: 'spelling' },
})

const selectedId = ref(null)

function pickDefaultPassId(passes) {
  if (!passes?.length) return null
  for (let i = passes.length - 1; i >= 0; i--) {
    if (passes[i].correct > 0 || passes[i].mistakes > 0) return passes[i].id
  }
  return passes[passes.length - 1].id
}

watch(
  () => props.passes,
  passes => {
    if (!passes?.length) {
      selectedId.value = null
      return
    }
    if (!passes.some(p => p.id === selectedId.value)) {
      selectedId.value = pickDefaultPassId(passes)
    }
  },
  { immediate: true },
)

const activePass = computed(() => {
  if (!props.passes?.length) return null
  return props.passes.find(p => p.id === selectedId.value) || props.passes[props.passes.length - 1]
})

const activeItems = computed(() => activePass.value?.items || props.fallbackItems || [])

function formatPassDate(value) {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return new Intl.DateTimeFormat('ru-RU', {
    day: 'numeric',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  }).format(date)
}

function passStatusLabel(pass) {
  if (pass.status === 'completed') return 'Завершено'
  if (pass.status === 'in_progress') return 'В процессе'
  return 'Не начато'
}
</script>

<template>
  <div class="pass-history-wrap">
    <section v-if="passes.length" class="pass-history-section">
      <div class="pass-history-head">
        <span class="pass-history-title">
          {{ passes.length > 1 ? `Прохождения (${passes.length})` : 'Шкала прохождения' }}
        </span>
        <div class="pass-legend">
          <span><i class="legend-dot seg-clean"></i>с 1-го раза</span>
          <span><i class="legend-dot seg-fixed"></i>исправлено</span>
          <span><i class="legend-dot seg-mistake"></i>не закрыто</span>
        </div>
      </div>

      <div class="pass-list">
        <button
          v-for="pass in passes"
          :key="pass.id"
          type="button"
          class="pass-card"
          :class="{ active: activePass?.id === pass.id, interactive: passes.length > 1 }"
          @click="selectedId = pass.id"
        >
          <div class="pass-card-top">
            <div class="pass-card-label">
              <strong>Прохождение {{ pass.pass_number }}</strong>
              <span class="pass-status-pill" :class="`pass-state-${pass.status}`">{{ passStatusLabel(pass) }}</span>
              <small v-if="pass.completed_at" class="pass-date">{{ formatPassDate(pass.completed_at) }}</small>
            </div>
            <div class="pass-card-score">
              <span class="pass-clean-pct">
                С 1-го раза: <b>{{ pass.clean }}</b> / {{ pass.total }} ({{ percentage(pass.clean, pass.total) }}%)
              </span>
            </div>
          </div>

          <div class="pass-bar" :aria-label="`Прохождение ${pass.pass_number}`">
            <span class="seg-clean" :style="{ width: percentage(pass.clean, pass.total) + '%' }"></span>
            <span class="seg-fixed" :style="{ width: percentage(pass.fixed, pass.total) + '%' }"></span>
            <span class="seg-mistake" :style="{ width: percentage(pass.mistakes, pass.total) + '%' }"></span>
          </div>

          <div class="pass-card-foot">
            <span class="pass-ok">с 1-го раза: {{ pass.clean }}</span>
            <span v-if="pass.fixed" class="pass-warn">исправлено после ошибок: {{ pass.fixed }}</span>
            <span v-if="pass.mistakes" class="pass-err">не закрыто: {{ pass.mistakes }}</span>
            <span v-if="pass.remaining">осталось: {{ pass.remaining }}</span>
          </div>
        </button>
      </div>
    </section>

    <StudentWordList :items="activeItems" :category="category" />
  </div>
</template>

<style scoped>
.pass-history-wrap {
  display: grid;
  gap: 14px;
}
.pass-history-section {
  display: grid;
  gap: 9px;
}
.pass-history-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.pass-history-title {
  font-size: 13px;
  font-weight: 600;
  color: #465b70;
}
.pass-legend {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  font-size: 12px;
  color: #7d8fa3;
}
.pass-legend span {
  display: inline-flex;
  align-items: center;
  gap: 5px;
}
.legend-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  display: inline-block;
}
.pass-list {
  display: grid;
  gap: 8px;
  max-height: 220px;
  overflow-y: auto;
  padding-right: 2px;
}
.pass-card {
  width: 100%;
  text-align: left;
  padding: 11px 14px;
  border-radius: 12px;
  border: 1px solid #e4edf5;
  background: #fff;
  display: grid;
  gap: 8px;
  cursor: default;
}
.pass-card.interactive {
  cursor: pointer;
}
.pass-card.interactive:hover {
  border-color: #9dd1f0;
  background: #fafdff;
}
.pass-card.active {
  border-color: #60b3e8;
  background: #f4faff;
  box-shadow: inset 0 0 0 1px #dff1fe;
}
.pass-card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.pass-card-label {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}
.pass-card-label strong {
  font-size: 14px;
  color: #1e3148;
}
.pass-status-pill {
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 500;
}
.pass-state-completed {
  background: #ecfdf5;
  color: #2f8c6a;
}
.pass-state-in_progress {
  background: #eff8ff;
  color: #0284c7;
}
.pass-state-new {
  background: #f1f5f9;
  color: #7d8fa3;
}
.pass-date {
  font-size: 12px;
  color: #8a9cb0;
}
.pass-clean-pct {
  font-size: 12px;
  color: #5b7086;
}
.pass-clean-pct b {
  color: #2f8c6a;
}
.pass-bar {
  height: 8px;
  border-radius: 8px;
  background: #edf2f7;
  overflow: hidden;
  display: flex;
}
.pass-bar span {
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
.pass-card-foot {
  display: flex;
  flex-wrap: wrap;
  gap: 12px;
  font-size: 12px;
  color: #7f91a4;
}
.pass-ok {
  color: #369372;
}
.pass-warn {
  color: #c26a1b;
}
.pass-err {
  color: #d46577;
}
</style>
