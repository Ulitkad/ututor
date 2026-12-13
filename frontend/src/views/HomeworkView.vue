<script setup>
import { computed, onMounted, ref } from 'vue'
import { api } from '../api'
import { useUI } from '../stores/ui'
import Modal from '../components/Modal.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import EmptyState from '../components/EmptyState.vue'
import ListPickerModal from '../components/ListPickerModal.vue'
import StudentPassHistory from '../components/StudentPassHistory.vue'
import StudentProgressModal from '../components/StudentProgressModal.vue'
import { categoryById, completionsLabel, initials, percentage } from '../utils'

const ui = useUI()
const profiles = ref([]), students = ref([]), library = ref({ folders: [], lists: [] }), loading = ref(true), error = ref('')
const creating = ref(false), editing = ref(null), form = ref({ name: '', kind: 'group', note: '' })
const detailId = ref(null), actionProfileId = ref(null)
const listModal = ref(false), studentModal = ref(false), selectedStudentIds = ref(new Set())
const progress = ref(null), progressOpen = ref(false), progressLoading = ref(false), selectedProgressRow = ref(null), inspectedStudent = ref(null), deleting = ref(null), busy = ref(false)

const detailProfile = computed(() => profiles.value.find(p => p.id === detailId.value) || null)
const targetProfile = computed(() => profiles.value.find(p => p.id === actionProfileId.value) || null)
const unassignedStudents = computed(() => students.value.filter(student => !targetProfile.value?.students.some(item => item.id === student.id)))

async function load() {
  loading.value = true; error.value = ''
  try { [profiles.value, students.value, library.value] = await Promise.all([api('/homework'), api('/telegram/students'), api('/library')]) }
  catch (e) { error.value = e.message }
  finally { loading.value = false }
}
onMounted(load)

function openCreate() { form.value = { name: '', kind: 'group', note: '' }; editing.value = null; creating.value = true }
function openEdit(profile) { form.value = { name: profile.name, kind: profile.kind, note: profile.note || '' }; editing.value = profile; creating.value = true }
async function saveProfile() {
  busy.value = true
  try {
    const isEdit = Boolean(editing.value)
    await api(isEdit ? `/homework/${editing.value.id}` : '/homework', { method: isEdit ? 'PUT' : 'POST', body: form.value })
    creating.value = false
    await load()
    ui.notify(isEdit ? 'Домашняя группа сохранена' : 'Домашняя группа создана')
  } catch (e) { ui.notify(e.message, 'error') } finally { busy.value = false }
}

function toggleStudent(id) {
  const next = new Set(selectedStudentIds.value)
  next.has(id) ? next.delete(id) : next.add(id)
  selectedStudentIds.value = next
}

async function openStudents(profile) {
  actionProfileId.value = profile.id
  selectedStudentIds.value = new Set()
  studentModal.value = true
  try { students.value = await api('/telegram/students') } catch {}
}

async function openLists(profile) {
  actionProfileId.value = profile.id
  listModal.value = true
  try { library.value = await api('/library') } catch {}
}

async function bindStudents() {
  if (!targetProfile.value || !selectedStudentIds.value.size) return
  busy.value = true
  try {
    for (const id of selectedStudentIds.value) await api(`/homework/${targetProfile.value.id}/students`, { method: 'POST', body: { student_id: id } })
    studentModal.value = false
    await load()
    ui.notify('Ученики добавлены')
  } catch (e) { ui.notify(e.message, 'error') } finally { busy.value = false }
}

async function assignLists(listIds) {
  if (!targetProfile.value || !listIds.length) return
  busy.value = true
  try {
    for (const id of listIds) await api(`/homework/${targetProfile.value.id}/lists`, { method: 'POST', body: { list_id: id } })
    listModal.value = false
    await load()
    ui.notify('Списки назначены')
  } catch (e) { ui.notify(e.message, 'error') } finally { busy.value = false }
}

async function unbindStudent(student) {
  if (!detailProfile.value) return
  try { await api(`/homework/${detailProfile.value.id}/students/${student.id}`, { method: 'DELETE' }); await load() }
  catch (e) { ui.notify(e.message, 'error') }
}

async function removeList(list) {
  if (!detailProfile.value) return
  try { await api(`/homework/${detailProfile.value.id}/lists/${list.list_id}`, { method: 'DELETE' }); await load() }
  catch (e) { ui.notify(e.message, 'error') }
}

async function showProgress(list) {
  if (!detailProfile.value) return
  selectedProgressRow.value = null
  progressOpen.value = true; progressLoading.value = true; progress.value = { assignment: { name: list.name, category: list.category }, students: [] }
  try { progress.value = await api(`/homework/${detailProfile.value.id}/lists/${list.list_id}/progress`) }
  catch (e) { ui.notify(e.message, 'error'); progressOpen.value = false }
  finally { progressLoading.value = false }
}

function closeProgress() {
  progressOpen.value = false
  progress.value = null
  selectedProgressRow.value = null
}

function openStudentAllLists(student) {
  closeProgress()
  inspectedStudent.value = student
}

function completedStudentsCount(list) {
  return (list.students || []).filter(s => s.completed || (s.total > 0 && s.correct === s.total)).length
}

async function removeProfile(done) {
  try {
    const removedId = deleting.value.id
    await api(`/homework/${removedId}`, { method: 'DELETE' })
    deleting.value = null
    if (detailId.value === removedId) detailId.value = null
    if (actionProfileId.value === removedId) actionProfileId.value = null
    await load()
    ui.notify('Домашняя группа удалена')
    done?.()
  } catch (e) { ui.notify(e.message, 'error'); done?.() }
}
</script>

<template>
  <section class="homework-page">
    <div class="page-heading"><div><h1>Домашние задания<span class="heading-dot">.</span></h1><p>Назначайте списки группам и следите за прогрессом учеников в Telegram.</p></div><button class="btn primary" @click="openCreate"><Icon name="Plus" :size="17" />Новая группа</button></div>
    <div v-if="error" class="error-box mb-5">{{ error }} <button class="underline" @click="load">Повторить</button></div><div v-if="loading" class="loading"><Icon name="LoaderCircle" class="spin" />Загружаем домашние задания…</div>
    <template v-else-if="profiles.length">
      <div class="homework-grid"><article v-for="profile in profiles" :key="profile.id" class="homework-card card" :class="{ selected: detailId === profile.id }" @click="detailId = profile.id"><div class="homework-card-top"><div class="profile-avatar"><Icon v-if="profile.kind === 'group'" name="Users" :size="23" /><span v-else>{{ initials(profile.name) }}</span></div><div class="homework-card-actions"><button class="icon-btn" title="Изменить" @click.stop="openEdit(profile)"><Icon name="Pencil" :size="16" /></button><button class="icon-btn red" title="Удалить" @click.stop="deleting = profile"><Icon name="Trash2" :size="16" /></button></div></div><h3>{{ profile.name }}</h3><span class="badge neutral">{{ profile.kind === 'group' ? 'Группа' : 'Индивидуально' }}</span><p v-if="profile.note" class="homework-note">{{ profile.note }}</p><div class="homework-stats"><span><Icon name="Users" :size="14" />{{ profile.students.length }} учеников</span><span><Icon name="FileText" :size="14" />{{ profile.lists.length }} списков</span></div><div class="homework-actions"><button type="button" class="btn soft sm" @click.stop="openStudents(profile)"><Icon name="UserPlus" :size="14" />Ученики</button><button type="button" class="btn soft sm" @click.stop="openLists(profile)"><Icon name="Plus" :size="14" />Списки</button></div></article><button class="new-homework-card" @click="openCreate"><Icon name="Plus" :size="25" /><strong>Создать домашнюю группу</strong></button></div>
    </template>
    <EmptyState v-else icon="ClipboardList" title="Домашних заданий пока нет" text="Создайте индивидуальную группу или группу класса, добавьте Telegram-учеников и назначьте список из базы заданий." action="Создать первую группу" @action="openCreate" />

    <Modal v-if="creating" :title="editing ? 'Настройки домашней группы' : 'Новая домашняя группа'" @close="!busy && (creating = false)">
      <form @submit.prevent="saveProfile">
        <div class="modal-body">
          <div class="field">
            <label>Тип</label>
            <div class="kind-buttons">
              <button type="button" :class="{ active: form.kind === 'group' }" :aria-pressed="form.kind === 'group'" @click="form.kind = 'group'">
                <Icon name="Users" :size="24" />
                <span>Группа</span>
                <Icon v-if="form.kind === 'group'" class="kind-check" name="CircleCheck" :size="15" />
              </button>
              <button type="button" :class="{ active: form.kind === 'student' }" :aria-pressed="form.kind === 'student'" @click="form.kind = 'student'">
                <Icon name="GraduationCap" :size="24" />
                <span>Ученик</span>
                <Icon v-if="form.kind === 'student'" class="kind-check" name="CircleCheck" :size="15" />
              </button>
            </div>
          </div>
          <div class="field">
            <label for="homework-name">Название</label>
            <input id="homework-name" v-model="form.name" class="input" required maxlength="120" :placeholder="form.kind === 'group' ? 'Например, ОГЭ — группа 11А' : 'Например, Иван, 11 класс'" />
          </div>
          <div class="field">
            <label for="homework-note">Комментарий <span class="muted">· необязательно</span></label>
            <textarea id="homework-note" v-model="form.note" class="input" maxlength="1000" placeholder="Цель или комментарий для себя"></textarea>
          </div>
        </div>
        <footer class="modal-footer">
          <button type="button" class="btn secondary" :disabled="busy" @click="creating = false">Отмена</button>
          <button class="btn primary" :disabled="busy || !form.name.trim()"><Icon :name="busy ? 'LoaderCircle' : 'Check'" :class="{ spin: busy }" :size="16" />{{ editing ? 'Сохранить' : 'Создать' }}</button>
        </footer>
      </form>
    </Modal>

    <Modal v-if="studentModal && targetProfile" title="Добавить учеников" :subtitle="targetProfile.name" @close="!busy && (studentModal = false)">
      <div class="modal-body">
        <div v-if="unassignedStudents.length" class="choice-list">
          <label v-for="student in unassignedStudents" :key="student.id" :class="{ checked: selectedStudentIds.has(student.id) }">
            <input type="checkbox" :checked="selectedStudentIds.has(student.id)" :disabled="busy" @change="toggleStudent(student.id)" />
            <div class="choice-avatar"><img v-if="student.avatar_url" :src="student.avatar_url" /><span v-else>{{ initials(student.name) }}</span></div>
            <div class="choice-text"><strong>{{ student.name }}</strong><p>{{ student.username ? '@' + student.username : 'Username не указан' }}</p></div>
          </label>
        </div>
        <EmptyState v-else icon="Users" title="Нет доступных учеников" text="Сначала пригласите ученика в разделе «Ученики»." />
      </div>
      <footer class="modal-footer">
        <button type="button" class="btn secondary" :disabled="busy" @click="studentModal = false">Отмена</button>
        <button type="button" class="btn primary" :disabled="busy || !selectedStudentIds.size" @click="bindStudents">
          <Icon :name="busy ? 'LoaderCircle' : 'UserPlus'" :class="{ spin: busy }" :size="16" />Добавить · {{ selectedStudentIds.size }}
        </button>
      </footer>
    </Modal>

    <ListPickerModal
      v-if="listModal && targetProfile"
      title="Назначить списки"
      :subtitle="targetProfile.name"
      :folders="library.folders"
      :lists="library.lists"
      :excluded-ids="targetProfile.lists.map(item => item.list_id)"
      :busy="busy"
      action-label="Назначить"
      @close="!busy && (listModal = false)"
      @submit="assignLists"
    />

    <Modal v-if="detailProfile && !studentModal && !listModal && !progressOpen && !inspectedStudent" title="Домашнее задание" :subtitle="detailProfile.name" wide @close="detailId = null">
      <div class="modal-body detail-body">
        <div class="detail-heading">
          <div><h3>{{ detailProfile.name }}</h3><p>{{ detailProfile.students.length }} учеников · {{ detailProfile.lists.length }} списков</p></div>
          <div class="detail-buttons">
            <button type="button" class="btn secondary sm" @click="openStudents(detailProfile)"><Icon name="UserPlus" :size="14" />Добавить ученика</button>
            <button type="button" class="btn secondary sm" @click="openLists(detailProfile)"><Icon name="Plus" :size="14" />Назначить список</button>
          </div>
        </div>
        <div class="detail-section">
          <h4>Ученики</h4>
          <div v-if="detailProfile.students.length" class="member-chips">
            <span v-for="student in detailProfile.students" :key="student.id" class="member-chip">
              <button type="button" class="member-chip-open" title="Посмотреть прогресс ученика" @click="inspectedStudent = student">
                <span class="mini-avatar"><img v-if="student.avatar_url" :src="student.avatar_url" alt="" /><span v-else>{{ initials(student.name) }}</span></span>
                <span>{{ student.name }}</span>
              </button>
              <button type="button" class="member-chip-remove" @click="unbindStudent(student)" aria-label="Убрать ученика"><Icon name="X" :size="13" /></button>
            </span>
          </div>
          <p v-else class="muted">Добавьте учеников, чтобы назначить им задания.</p>
        </div>
        <div class="detail-section">
          <h4>Списки заданий</h4>
          <div v-if="detailProfile.lists.length" class="assigned-lists">
            <article v-for="list in detailProfile.lists" :key="list.id" class="assigned-list">
              <button type="button" class="assigned-list-main" @click="showProgress(list)">
                <span class="file-icon"><Icon :name="categoryById(list.category).icon" :size="18" /></span>
                <span><strong>{{ list.name }}</strong><small>{{ categoryById(list.category).short }} · {{ list.folder }} · {{ list.total }} заданий</small></span>
                <Icon name="ChevronRight" :size="17" />
              </button>
              <div class="assigned-list-foot">
                <span>
                  {{ list.students.length }} учеников
                  <template v-if="list.students.length"> · готово у {{ completedStudentsCount(list) }} из {{ list.students.length }}</template>
                </span>
                <button type="button" class="icon-btn red" title="Снять список" @click="removeList(list)"><Icon name="X" :size="15" /></button>
              </div>
            </article>
          </div>
          <p v-else class="muted">Назначьте список из базы заданий.</p>
        </div>
      </div>
    </Modal>

    <Modal v-if="progressOpen" title="Прогресс по списку" :subtitle="progress?.assignment?.name" wide @close="closeProgress">
      <div class="modal-body progress-modal">
        <div v-if="progressLoading" class="loading"><Icon name="LoaderCircle" class="spin" />Загружаем прогресс…</div>
        <template v-else-if="selectedProgressRow">
          <div class="progress-drill-bar">
            <button type="button" class="btn secondary sm" @click="selectedProgressRow = null">
              <Icon name="ArrowLeft" :size="15" />Ко всем ученикам списка
            </button>
            <button type="button" class="btn soft sm" @click="openStudentAllLists(selectedProgressRow.student)">
              Все списки ученика<Icon name="ArrowUpRight" :size="14" />
            </button>
          </div>
          <div class="progress-student-banner">
            <div class="choice-avatar">
              <img v-if="selectedProgressRow.student.avatar_url" :src="selectedProgressRow.student.avatar_url" alt="" />
              <span v-else>{{ initials(selectedProgressRow.student.name) }}</span>
            </div>
            <div class="progress-student-banner-text">
              <div class="progress-student-banner-head">
                <strong>{{ selectedProgressRow.student.name }}</strong>
                <span v-if="selectedProgressRow.completions > 0" class="badge completions-badge">
                  <Icon name="RotateCw" :size="11" />{{ completionsLabel(selectedProgressRow.completions) }}
                </span>
              </div>
              <p class="muted">
                Освоено {{ selectedProgressRow.correct }} из {{ selectedProgressRow.total }} ({{ percentage(selectedProgressRow.correct, selectedProgressRow.total) }}%)
                <template v-if="selectedProgressRow.fixed"> · исправлено после ошибок: {{ selectedProgressRow.fixed }}</template>
                <template v-if="selectedProgressRow.mistakes"> · с ошибкой: {{ selectedProgressRow.mistakes }}</template>
              </p>
            </div>
          </div>
          <StudentPassHistory
            :passes="selectedProgressRow.passes || []"
            :fallback-items="selectedProgressRow.items || []"
            :category="progress?.assignment?.category || 'spelling'"
          />
        </template>
        <template v-else>
          <p v-if="progress.students.length" class="progress-hint muted">Нажмите на ученика, чтобы посмотреть ответы по каждому слову.</p>
          <button
            v-for="row in progress.students"
            :key="row.student.id"
            type="button"
            class="progress-row clickable-row"
            @click="selectedProgressRow = row"
          >
            <div class="choice-avatar"><img v-if="row.student.avatar_url" :src="row.student.avatar_url" alt="" /><span v-else>{{ initials(row.student.name) }}</span></div>
            <div class="progress-row-main">
              <div class="progress-row-title">
                <div class="progress-row-name">
                  <strong>{{ row.student.name }}</strong>
                  <span v-if="row.completions > 0" class="badge completions-badge">
                    <Icon name="RotateCw" :size="11" />{{ completionsLabel(row.completions) }}
                  </span>
                </div>
                <span>
                  {{ row.correct }} / {{ row.total }} освоено
                  <template v-if="row.fixed"> · {{ row.fixed }} исправлено</template>
                  <template v-if="row.mistakes"> · {{ row.mistakes }} с ошибкой</template>
                  <template v-if="row.remaining"> · {{ row.remaining }} осталось</template>
                </span>
              </div>
              <div class="segmented-progress">
                <span class="progress-clean" :style="{ width: percentage(row.clean ?? row.correct, row.total) + '%' }"></span>
                <span class="progress-fixed" :style="{ width: percentage(row.fixed || 0, row.total) + '%' }"></span>
                <span class="progress-mistake" :style="{ width: percentage(row.mistakes, row.total) + '%' }"></span>
              </div>
              <div class="progress-row-foot">
                <small>{{ percentage(row.correct, row.total) }}% выполнено</small>
                <span class="progress-open-label">По словам <Icon name="ChevronRight" :size="14" /></span>
              </div>
            </div>
          </button>
          <p v-if="!progress.students.length" class="muted">В группу ещё не добавлены ученики.</p>
        </template>
      </div>
      <footer class="modal-footer">
        <button type="button" class="btn secondary" @click="closeProgress">Закрыть</button>
      </footer>
    </Modal>

    <StudentProgressModal v-if="inspectedStudent" :student="inspectedStudent" @close="inspectedStudent = null" />
    <ConfirmDialog v-if="deleting" title="Удалить домашнюю группу?" :message="`«${deleting.name}» и назначения будут удалены. Прогресс учеников сохранится.`" action="Удалить" @close="deleting = null" @confirm="removeProfile" />
  </section>
</template>

<style scoped>
.heading-dot{color:#0284c7}.homework-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}.homework-card{padding:21px;cursor:pointer}.homework-card.selected,.homework-card:hover{border-color:#9ed4f1;box-shadow:0 8px 25px #0284c70c}.homework-card-top{display:flex;justify-content:space-between;align-items:center;margin-bottom:17px}.homework-card-actions{display:flex;gap:4px}.profile-avatar{width:47px;height:47px;border-radius:15px;display:flex;justify-content:center;align-items:center;background:#eaf5ff;color:#5d9dca}.homework-card h3{overflow-wrap:anywhere;margin-bottom:9px}.homework-note{font-size:13px;color:#8d9bad;line-height:1.5;margin:11px 0;min-height:20px}.homework-stats{border-top:1px solid #edf2f7;border-bottom:1px solid #edf2f7;padding:14px 0;margin:19px 0 14px;display:flex;justify-content:space-between;gap:8px;color:#8b9bad;font-size:12px}.homework-stats span{display:flex;gap:6px;align-items:center}.homework-actions{display:flex;gap:8px}.homework-actions .btn{flex:1}.new-homework-card{min-height:230px;border:1px dashed #d8e4ef;border-radius:18px;background:#fbfdff70;display:flex;align-items:center;justify-content:center;flex-direction:column;gap:12px;color:#8ca1b4}.new-homework-card:hover{background:#f4faff;color:#0284c7;border-color:#9dcfeb}.kind-buttons{display:grid;grid-template-columns:1fr 1fr;gap:12px}.kind-buttons button{border:1px solid #e4ebf4;border-radius:12px;padding:18px;display:flex;flex-direction:column;align-items:center;gap:10px;background:#fff;color:#9bacc0;position:relative;font-size:14px;font-weight:500}.kind-buttons button:hover:not(.active){border-color:#cbd5e1;background:#f8fbff;color:#64748b}.kind-buttons button.active{border-color:#7cc4f0;background:#f0f9ff;color:#0284c7;box-shadow:inset 0 0 0 1px #dff1fe}.kind-check{position:absolute;top:10px;right:10px;color:#0284c7}.choice-list{display:grid;gap:7px;max-height:48vh;overflow:auto}.choice-list label{display:flex;align-items:center;gap:12px;padding:12px;border:1px solid #e5edf4;border-radius:10px;cursor:pointer}.choice-list label.checked,.choice-list label:has(input:checked){background:#f0f9ff;border-color:#a9d9f1}.choice-list input{width:17px;height:17px;accent-color:#0284c7;flex-shrink:0}.choice-text{min-width:0;flex:1}.choice-list strong{display:block;font-size:14px;overflow-wrap:anywhere}.choice-list p{font-size:12px;color:#91a0b2;margin-top:4px;overflow-wrap:anywhere}.choice-avatar,.mini-avatar{width:38px;height:38px;border-radius:12px;overflow:hidden;display:flex;align-items:center;justify-content:center;background:#eef6fd;color:#629bc1;font-size:12px;font-weight:600;flex-shrink:0}.choice-avatar img,.mini-avatar img{width:100%;height:100%;object-fit:cover}.detail-body{padding-top:16px}.detail-heading{display:flex;justify-content:space-between;align-items:flex-start;gap:15px;margin-bottom:24px}.detail-heading h3{font-size:20px}.detail-heading p{color:#8d9aaa;margin-top:5px}.detail-buttons{display:flex;gap:8px}.detail-section{margin-top:25px}.detail-section h4{font-size:15px;margin-bottom:11px}.member-chips{display:flex;flex-wrap:wrap;gap:8px}.member-chip{display:inline-flex;align-items:center;gap:5px;padding:4px 7px 4px 5px;background:#f5f9fc;border:1px solid #e4edf4;border-radius:20px;font-size:13px;color:#5e7389}.member-chip-open{display:inline-flex;align-items:center;gap:7px;border:0;background:none;padding:2px 4px 2px 0;color:inherit;font:inherit}.member-chip-open:hover{color:#0284c7}.member-chip-remove{width:21px;height:21px;border:0;border-radius:50%;display:flex;align-items:center;justify-content:center;background:#e8eef4;color:#9aabbc}.member-chip-remove:hover{background:#ffe4e6;color:#e11d48}.mini-avatar{width:26px;height:26px;border-radius:50%;font-size:10px}.assigned-lists{display:grid;gap:10px}.assigned-list{border:1px solid #e4edf4;border-radius:12px;padding:12px}.assigned-list-main{width:100%;display:flex;align-items:center;gap:11px;text-align:left;border:0;background:none}.assigned-list-main>span:nth-child(2){flex:1;min-width:0}.assigned-list-main strong{display:block;font-size:14px;overflow-wrap:anywhere}.assigned-list-main small{display:block;color:#91a0b0;font-size:12px;margin-top:4px}.assigned-list-foot{border-top:1px solid #edf2f6;margin-top:11px;padding-top:10px;display:flex;justify-content:space-between;align-items:center;color:#91a0b0;font-size:12px}.progress-hint{margin-bottom:10px;font-size:14px}.progress-row{display:flex;gap:12px;padding:15px 12px;border:1px solid #e6eef5;border-radius:13px;margin-bottom:9px;width:100%;text-align:left;background:#fff}.progress-row:last-child{margin-bottom:0}.clickable-row:hover{border-color:#9dd1f0;background:#f9fcff}.progress-row-main{flex:1;min-width:0}.progress-row-title{display:flex;justify-content:space-between;gap:10px;margin-bottom:9px}.progress-row-title strong{font-size:15px;color:#1e3148}.progress-row-title span{font-size:13px;color:#8293a5;text-align:right}.segmented-progress{height:8px;border-radius:8px;overflow:hidden;background:#edf2f7;display:flex}.segmented-progress span{height:100%}.progress-clean,.progress-correct{background:#55b998}.progress-fixed{background:#f0a44c}.progress-mistake{background:#e88998}.progress-row-foot{display:flex;justify-content:space-between;align-items:center;margin-top:7px}.progress-row-foot small{font-size:13px;color:#54947a}.progress-open-label{display:inline-flex;align-items:center;gap:3px;font-size:13px;color:#0284c7;font-weight:500}.progress-drill-bar{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:14px}.progress-student-banner{display:flex;align-items:center;gap:12px;padding:13px 15px;border-radius:13px;background:#f8fbff;border:1px solid #e4eef7;margin-bottom:14px}.progress-student-banner strong{display:block;font-size:16px}.progress-student-banner p{margin-top:3px;font-size:14px}.progress-student-banner-text{min-width:0;flex:1}.progress-student-banner-head,.progress-row-name{display:flex;align-items:center;gap:8px;flex-wrap:wrap}.completions-badge{display:inline-flex;align-items:center;gap:4px;background:#edf8f3;color:#2f8c6a;border:1px solid #d1efe1}@media(max-width:1050px){.homework-grid{grid-template-columns:repeat(2,minmax(0,1fr))}}@media(max-width:760px){.homework-grid{grid-template-columns:1fr}.detail-heading{flex-direction:column}.detail-buttons{width:100%}.detail-buttons .btn{flex:1}.progress-row-title{display:block}.progress-row-title span{display:block;text-align:left;margin-top:4px}}
</style>
