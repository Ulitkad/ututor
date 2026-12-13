<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { api } from '../api'
import { useUI } from '../stores/ui'
import Modal from '../components/Modal.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import EmptyState from '../components/EmptyState.vue'
import StudentProgressModal from '../components/StudentProgressModal.vue'
import { initials, percentage } from '../utils'

const ui = useUI()
const students = ref([]), invite = ref(null), loading = ref(true), error = ref('')
const inviteOpen = ref(false), resetConfirm = ref(false), kickTarget = ref(null), selectedStudent = ref(null), copied = ref(false)
const hasStudents = computed(() => students.value.length > 0)
let pollTimer = null
let syncing = false
let syncSeq = 0

async function load() {
  const seq = ++syncSeq
  loading.value = true; error.value = ''
  try {
    const [studentList, inviteData] = await Promise.all([api('/telegram/students'), api('/telegram/invite')])
    if (seq === syncSeq) {
      students.value = studentList
      invite.value = { ...inviteData, reset: false }
    }
  } catch (e) { error.value = e.message }
  finally { loading.value = false }
}

async function refreshStudents() {
  if (syncing || loading.value || document.hidden) return
  syncing = true
  const seq = ++syncSeq
  try {
    const fresh = await api('/telegram/students')
    if (seq === syncSeq) {
      students.value = fresh
      error.value = ''
    }
  } catch {
    // Keep existing UI undisturbed on transient background poll failures.
  } finally {
    syncing = false
  }
}

function onVisibilityOrFocus() {
  if (!document.hidden) refreshStudents()
}

onMounted(() => {
  load()
  pollTimer = setInterval(refreshStudents, 2000)
  document.addEventListener('visibilitychange', onVisibilityOrFocus)
  window.addEventListener('focus', onVisibilityOrFocus)
})

onBeforeUnmount(() => {
  clearInterval(pollTimer)
  document.removeEventListener('visibilitychange', onVisibilityOrFocus)
  window.removeEventListener('focus', onVisibilityOrFocus)
})

function showInvite() { copied.value = false; inviteOpen.value = true }
async function copyInvite() {
  try { await navigator.clipboard.writeText(invite.value.url); copied.value = true; ui.notify('Ссылка скопирована') }
  catch { ui.notify('Не удалось скопировать ссылку', 'error') }
}
async function resetInvite(done) {
  try { invite.value = { ...(await api('/telegram/invite/reset', { method: 'POST' })), reset: true }; resetConfirm.value = false; copied.value = false; inviteOpen.value = true; ui.notify('Пригласительная ссылка сброшена'); done?.() }
  catch (e) { ui.notify(e.message, 'error'); done?.() }
}
async function kick(done) {
  try {
    const removedId = kickTarget.value.id
    await api(`/telegram/students/${removedId}`, { method: 'DELETE' })
    syncSeq++
    students.value = students.value.filter(s => s.id !== removedId)
    if (selectedStudent.value?.id === removedId) selectedStudent.value = null
    kickTarget.value = null
    ui.notify('Ученик удалён')
    done?.()
  } catch (e) { ui.notify(e.message, 'error'); done?.() }
}
function displayName(student) { return student.name || 'Ученик Telegram' }
</script>

<template>
  <section class="telegram-page">
    <div class="page-heading">
      <div>
        <h1>Ученики<span class="heading-dot">.</span></h1>
        <p>Ученики, которые вошли в Telegram-бота по вашей ссылке. Нажмите на ученика, чтобы посмотреть прогресс по заданиям.</p>
      </div>
      <div class="heading-actions">
        <button class="btn secondary" :disabled="loading" @click="resetConfirm = true"><Icon name="RefreshCw" :size="16" />Сбросить ссылку</button>
        <button class="btn primary" :disabled="loading" @click="showInvite"><Icon name="UserPlus" :size="17" />Пригласить учеников</button>
      </div>
    </div>

    <div v-if="error" class="error-box mb-5">{{ error }} <button class="underline" @click="load">Повторить</button></div>
    <div v-if="loading" class="loading"><Icon name="LoaderCircle" class="spin" />Загружаем учеников…</div>

    <template v-else-if="hasStudents">
      <div class="students-heading">
        <h2>Все ученики <span class="count-badge">{{ students.length }}</span></h2>
        <span class="muted">Данные обновляются автоматически</span>
      </div>
      <div class="students-grid">
        <article
          v-for="student in students"
          :key="student.id"
          class="student-card card"
          role="button"
          tabindex="0"
          @click="selectedStudent = student"
          @keydown.enter.prevent="selectedStudent = student"
          @keydown.space.prevent="selectedStudent = student"
        >
          <div class="student-card-top">
            <div class="student-avatar">
              <img v-if="student.avatar_url" :src="student.avatar_url" :alt="displayName(student)" />
              <span v-else>{{ initials(displayName(student)) || '?' }}</span>
            </div>
            <div class="student-main">
              <h3>{{ displayName(student) }}</h3>
              <p v-if="student.username">@{{ student.username }}</p>
              <p v-else class="muted">Username не указан</p>
            </div>
            <button
              type="button"
              class="icon-btn red"
              :aria-label="`Удалить ${displayName(student)}`"
              title="Удалить ученика"
              @click.stop="kickTarget = student"
            >
              <Icon name="X" :size="17" />
            </button>
          </div>

          <div class="student-card-progress">
            <template v-if="student.homework?.lists_total">
              <div class="student-progress-line">
                <span>Списков готово: <strong>{{ student.homework.lists_completed }} / {{ student.homework.lists_total }}</strong></span>
                <span>{{ student.homework.correct }} / {{ student.homework.total }} слов</span>
              </div>
              <div class="student-mini-bar">
                <span class="seg-clean" :style="{ width: percentage(student.homework.clean, student.homework.total) + '%' }"></span>
                <span class="seg-fixed" :style="{ width: percentage(student.homework.fixed, student.homework.total) + '%' }"></span>
                <span class="seg-mistake" :style="{ width: percentage(student.homework.mistakes, student.homework.total) + '%' }"></span>
              </div>
              <div class="student-progress-foot">
                <span v-if="student.homework.with_mistakes" class="trouble-note">
                  были ошибки: {{ student.homework.with_mistakes }}
                </span>
                <span v-else-if="student.homework.correct === student.homework.total && student.homework.total" class="done-note">
                  все задания выполнены
                </span>
                <span v-else class="muted">в процессе</span>
                <span class="open-hint">Подробнее <Icon name="ChevronRight" :size="14" /></span>
              </div>
            </template>
            <div v-else class="student-no-homework">
              <span class="muted">Списки пока не назначены</span>
              <span class="open-hint">Открыть <Icon name="ChevronRight" :size="14" /></span>
            </div>
          </div>
        </article>
      </div>
    </template>

    <EmptyState v-else icon="Send" title="Пока нет учеников" text="Создайте пригласительную ссылку и отправьте её ученикам. Они появятся здесь после запуска бота." action="Пригласить учеников" @action="showInvite" />

    <StudentProgressModal v-if="selectedStudent" :student="selectedStudent" @close="selectedStudent = null" />

    <Modal v-if="inviteOpen" title="Приглашение в Telegram" @close="inviteOpen = false">
      <div class="modal-body invite-modal"><div class="invite-icon"><Icon name="Send" :size="27" /></div><h3>{{ invite?.reset ? 'Ссылка сброшена!' : 'Отправьте ссылку вашим ученикам.' }}</h3><p>По ссылке ученик попадёт в бота и сможет открыть домашние задания.</p><div class="invite-link"><Icon name="Link" :size="16" /><code>{{ invite?.url }}</code></div><button class="btn primary invite-copy" @click="copyInvite"><Icon :name="copied ? 'Check' : 'Copy'" :size="16" />{{ copied ? 'Скопировано' : 'Скопировать ссылку' }}</button><p v-if="!invite?.configured" class="invite-warning">Бот ещё не настроен: укажите Telegram-переменные в .env перед отправкой ссылки.</p></div>
      <footer class="modal-footer"><button class="btn secondary" @click="inviteOpen = false">Закрыть</button></footer>
    </Modal>
    <ConfirmDialog v-if="resetConfirm" title="Сбросить пригласительную ссылку?" message="Старая ссылка сразу перестанет работать. Уже добавленные ученики останутся в системе." action="Сбросить ссылку" @close="resetConfirm = false" @confirm="resetInvite" />
    <ConfirmDialog v-if="kickTarget" title="Удалить ученика?" :message="`«${displayName(kickTarget)}» будет удалён из учеников и потеряет доступ к домашним заданиям.`" action="Удалить ученика" @close="kickTarget = null" @confirm="kick" />
  </section>
</template>

<style scoped>
.telegram-page h1 { letter-spacing: -1.2px; }
.heading-dot { color: #0284c7; }
.students-heading { display: flex; justify-content: space-between; align-items: center; margin: 34px 0 16px; gap: 15px; }
.students-heading h2 { font-size: 20px; }
.students-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 15px; }
.student-card {
  display: flex;
  flex-direction: column;
  gap: 15px;
  padding: 18px;
  cursor: pointer;
}
.student-card:hover {
  border-color: #9dd1f0;
  box-shadow: 0 8px 25px #0284c70c;
}
.student-card-top {
  display: flex;
  align-items: center;
  gap: 13px;
}
.student-avatar {
  width: 48px;
  height: 48px;
  border-radius: 16px;
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
  background: #eaf5ff;
  color: #5b9dca;
  font-weight: 600;
  flex-shrink: 0;
}
.student-avatar img { width: 100%; height: 100%; object-fit: cover; }
.student-main { min-width: 0; flex: 1; }
.student-main h3 { font-size: 16px; overflow-wrap: anywhere; }
.student-main p { font-size: 13px; color: #8ba0b3; margin-top: 4px; overflow-wrap: anywhere; }
.student-card-progress {
  border-top: 1px solid #edf2f7;
  padding-top: 12px;
  display: grid;
  gap: 8px;
}
.student-progress-line {
  display: flex;
  justify-content: space-between;
  gap: 8px;
  font-size: 13px;
  color: #6b7f94;
}
.student-progress-line strong {
  color: #1f3349;
}
.student-mini-bar {
  height: 7px;
  border-radius: 7px;
  background: #edf2f7;
  overflow: hidden;
  display: flex;
}
.student-mini-bar span { height: 100%; transition: width 0.25s ease; }
.student-mini-bar .seg-clean { background: #52b795; }
.student-mini-bar .seg-fixed { background: #f0a44c; }
.student-mini-bar .seg-mistake { background: #e68292; }
.student-progress-foot,
.student-no-homework {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}
.trouble-note { color: #c26a1b; }
.done-note { color: #369372; }
.open-hint {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  color: #0284c7;
  font-weight: 500;
  margin-left: auto;
}
.invite-modal { text-align: center; }
.invite-icon { width: 60px; height: 60px; border-radius: 19px; background: #eaf6ff; color: #0284c7; display: flex; align-items: center; justify-content: center; margin: 0 auto 17px; }
.invite-modal h3 { font-size: 19px; margin-bottom: 9px; }
.invite-modal > p { color: #8c9bad; font-size: 14px; line-height: 1.7; }
.invite-link { display: flex; align-items: center; gap: 9px; text-align: left; background: #f6faff; border: 1px solid #dbeaf6; border-radius: 11px; padding: 13px; margin: 20px 0 12px; color: #5d99bd; }
.invite-link code { font: 13px/1.5 monospace; overflow-wrap: anywhere; color: #497b9d; }
.invite-copy { width: 100%; }
.invite-warning { color: #b7791f !important; background: #fffbeb; border: 1px solid #fef3c7; border-radius: 9px; padding: 10px; margin-top: 15px; }
.muted { font-size: 13px; }
@media (max-width: 1000px) { .students-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 760px) {
  .students-heading { align-items: flex-start; flex-direction: column; }
  .students-grid { grid-template-columns: 1fr; }
  .page-heading .heading-actions { width: 100%; }
  .page-heading .heading-actions .btn { flex: 1; }
}
</style>
