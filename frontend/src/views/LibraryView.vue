<script setup>
import { computed, onMounted, ref } from 'vue'
import { api } from '../api'
import { categories, categoryById, folderLabel, listLabel, taskLabel } from '../utils'
import { useUI } from '../stores/ui'
import Modal from '../components/Modal.vue'
import ConfirmDialog from '../components/ConfirmDialog.vue'
import EmptyState from '../components/EmptyState.vue'
import ListEditor from '../components/ListEditor.vue'

const ui = useUI(), library = ref({ folders: [], lists: [] }), loading = ref(true), error = ref('')
const category = ref('stress'), folderId = ref(null), search = ref(''), menu = ref(null)
const folderModal = ref(null), folderName = ref(''), saving = ref(false), formError = ref(''), deleting = ref(null), editor = ref(null)

// Drag-and-drop state
const dragItem = ref(null) // { type: 'folder' | 'list', id: number, name: string }
const dropTarget = ref(null) // { kind: 'folder' | 'parent' | 'crumb', id: number | null }
const fileDragOver = ref(false)
const fileDragDepth = ref(0)
const moving = ref(false)

const current = computed(() => categoryById(category.value))
const folderMap = computed(() => new Map(library.value.folders.map(f => [f.id, f])))
const currentFolder = computed(() => folderMap.value.get(folderId.value) || null)
const parentFolderId = computed(() => currentFolder.value?.parent_id ?? null)
const parentFolderName = computed(() => parentFolderId.value ? (folderMap.value.get(parentFolderId.value)?.name || '') : current.value.name)

const breadcrumbPath = computed(() => {
  const path = []
  const seen = new Set()
  let curr = currentFolder.value
  while (curr && !seen.has(curr.id)) {
    seen.add(curr.id)
    path.unshift(curr)
    curr = curr.parent_id != null ? folderMap.value.get(curr.parent_id) : null
  }
  return path
})

const childFolders = computed(() => {
  const q = search.value.trim().toLowerCase()
  return library.value.folders.filter(f =>
    f.category === category.value &&
    (f.parent_id ?? null) === (folderId.value ?? null) &&
    (!q || f.name.toLowerCase().includes(q)),
  )
})

const lists = computed(() => {
  if (folderId.value == null) return []
  const q = search.value.trim().toLowerCase()
  return library.value.lists.filter(l => l.folder_id === folderId.value && (!q || l.name.toLowerCase().includes(q)))
})

const total = computed(() => library.value.lists.reduce((a, l) => a + l.count, 0))
const itemCount = computed(() => childFolders.value.length + lists.value.length)

function descendantFolderIds(rootId) {
  const ids = new Set([rootId])
  let added = true
  while (added) {
    added = false
    for (const f of library.value.folders) {
      if (f.parent_id != null && ids.has(f.parent_id) && !ids.has(f.id)) {
        ids.add(f.id)
        added = true
      }
    }
  }
  return ids
}

function isDescendant(candidateId, ancestorId) {
  if (candidateId == null) return false
  return descendantFolderIds(ancestorId).has(candidateId)
}

function categoryStats(id) {
  const ids = new Set(library.value.folders.filter(f => f.category === id).map(f => f.id))
  return library.value.lists.filter(l => ids.has(l.folder_id)).reduce((a, l) => a + l.count, 0)
}

function folderStats(id) {
  const ids = descendantFolderIds(id)
  const directSubfolders = library.value.folders.filter(f => f.parent_id === id).length
  const folderLists = library.value.lists.filter(l => ids.has(l.folder_id))
  return { subfolders: directSubfolders, lists: folderLists.length, count: folderLists.reduce((a, l) => a + l.count, 0) }
}

async function load() {
  error.value = ''
  try {
    library.value = await api('/library')
    if (folderId.value != null && !library.value.folders.some(f => f.id === folderId.value)) {
      folderId.value = null
    }
  } catch (e) { error.value = e.message }
  finally { loading.value = false }
}
onMounted(load)

function selectCategory(id) { category.value = id; folderId.value = null; search.value = ''; menu.value = null }
function openFolder(id) { folderId.value = id; search.value = ''; menu.value = null }
function goUp() { openFolder(parentFolderId.value) }
function openFolderModal(folder = null) { folderModal.value = folder || {}; folderName.value = folder?.name || ''; formError.value = ''; menu.value = null }

async function saveFolder() {
  saving.value = true; formError.value = ''
  try {
    const isEdit = Boolean(folderModal.value.id)
    const body = isEdit
      ? { name: folderName.value }
      : { name: folderName.value, category: category.value, parent_id: folderId.value }
    await api(isEdit ? `/folders/${folderModal.value.id}` : '/folders', { method: isEdit ? 'PUT' : 'POST', body })
    folderModal.value = null; await load(); ui.notify('Папка сохранена')
  } catch (e) { formError.value = e.message } finally { saving.value = false }
}

async function remove(done) {
  try { await api(`/${deleting.value.type}/${deleting.value.id}`, { method: 'DELETE' }); deleting.value = null; await load(); ui.notify('Удалено') }
  catch (e) { ui.notify(e.message, 'error') } finally { done() }
}

function openEditor(taskList = null, mode = 'visual', targetFolderId = folderId.value, file = null) {
  editor.value = { id: taskList?.id, folderId: targetFolderId, category: category.value, mode, file }
}
async function saved() { editor.value = null; await load(); ui.notify('Список сохранён') }

// --- Drag & Drop helpers ---
function isExternalFileEvent(e) {
  if (dragItem.value) return false
  const types = e.dataTransfer?.types
  if (!types) return false
  return Array.from(types).includes('Files')
}

function startDrag(type, item, e) {
  menu.value = null
  dragItem.value = { type, id: item.id, name: item.name }
  e.dataTransfer.effectAllowed = 'move'
  e.dataTransfer.setData('application/x-ututor-item', JSON.stringify(dragItem.value))
  e.dataTransfer.setData('text/plain', item.name)
}

function resetDrag() {
  dragItem.value = null
  dropTarget.value = null
  fileDragOver.value = false
  fileDragDepth.value = 0
}

function canDropInternal(targetFolderId) {
  if (!dragItem.value) return false
  if (dragItem.value.type === 'folder') {
    const src = folderMap.value.get(dragItem.value.id)
    if (!src) return false
    if ((src.parent_id ?? null) === (targetFolderId ?? null)) return false
    if (targetFolderId != null && isDescendant(targetFolderId, dragItem.value.id)) return false
    return true
  }
  if (dragItem.value.type === 'list') {
    if (targetFolderId == null) return false
    const src = library.value.lists.find(l => l.id === dragItem.value.id)
    if (!src || src.folder_id === targetFolderId) return false
    return true
  }
  return false
}

function isTargetActive(kind, id) {
  return dropTarget.value?.kind === kind && dropTarget.value?.id === id
}

function onTargetDragOver(kind, targetFolderId, e) {
  if (dragItem.value) {
    if (!canDropInternal(targetFolderId)) {
      e.dataTransfer.dropEffect = 'none'
      return
    }
    e.preventDefault()
    e.stopPropagation()
    e.dataTransfer.dropEffect = 'move'
    dropTarget.value = { kind, id: targetFolderId }
    return
  }
  if (isExternalFileEvent(e) && targetFolderId != null) {
    e.preventDefault()
    e.stopPropagation()
    e.dataTransfer.dropEffect = 'copy'
    fileDragOver.value = true
    dropTarget.value = { kind, id: targetFolderId }
  }
}

function onTargetDragLeave(kind, targetFolderId, e) {
  if (e.currentTarget && e.relatedTarget && e.currentTarget.contains(e.relatedTarget)) return
  if (dropTarget.value?.kind === kind && dropTarget.value?.id === targetFolderId) {
    dropTarget.value = null
  }
}

async function moveInternalItem(item, targetFolderId) {
  if (moving.value) return
  moving.value = true
  try {
    if (item.type === 'folder') {
      await api(`/folders/${item.id}/move`, { method: 'PATCH', body: { parent_id: targetFolderId } })
      const destName = targetFolderId != null ? `«${folderMap.value.get(targetFolderId)?.name || ''}»` : `корень «${current.value.name}»`
      await load()
      ui.notify(`Папка «${item.name}» перемещена в ${destName}`)
    } else {
      await api(`/lists/${item.id}/move`, { method: 'PATCH', body: { folder_id: targetFolderId } })
      const destName = folderMap.value.get(targetFolderId)?.name || ''
      await load()
      ui.notify(`Список «${item.name}» перемещён в «${destName}»`)
    }
  } catch (e) {
    ui.notify(e.message, 'error')
  } finally {
    moving.value = false
  }
}

function handleDroppedFile(file, targetFolderId) {
  if (!file) return
  if (!file.name.toLowerCase().endsWith('.txt')) {
    ui.notify('Поддерживается импорт только текстовых файлов .txt', 'error')
    return
  }
  if (targetFolderId == null) {
    ui.notify('Откройте папку или перетащите .txt файл прямо на нужную папку', 'error')
    return
  }
  openEditor(null, 'import', targetFolderId, file)
}

async function onTargetDrop(kind, targetFolderId, e) {
  e.preventDefault()
  e.stopPropagation()
  const item = dragItem.value
  const droppedFile = !item ? e.dataTransfer?.files?.[0] : null
  resetDrag()

  if (item) {
    if (item.type === 'list' && targetFolderId == null) {
      ui.notify('Списки можно хранить только внутри папок', 'error')
      return
    }
    if (!canDropInternalForItem(item, targetFolderId)) return
    await moveInternalItem(item, targetFolderId)
    return
  }
  if (droppedFile) {
    handleDroppedFile(droppedFile, targetFolderId)
  }
}

function canDropInternalForItem(item, targetFolderId) {
  if (item.type === 'folder') {
    const src = folderMap.value.get(item.id)
    if (!src) return false
    if ((src.parent_id ?? null) === (targetFolderId ?? null)) return false
    if (targetFolderId != null && isDescendant(targetFolderId, item.id)) return false
    return true
  }
  if (item.type === 'list') {
    if (targetFolderId == null) return false
    const src = library.value.lists.find(l => l.id === item.id)
    return Boolean(src && src.folder_id !== targetFolderId)
  }
  return false
}

function onContainerDragEnter(e) {
  if (!isExternalFileEvent(e)) return
  e.preventDefault()
  fileDragDepth.value += 1
  fileDragOver.value = true
}

function onContainerDragOver(e) {
  if (!isExternalFileEvent(e)) return
  e.preventDefault()
  e.dataTransfer.dropEffect = folderId.value != null ? 'copy' : 'none'
  fileDragOver.value = true
}

function onContainerDragLeave(e) {
  if (!isExternalFileEvent(e)) return
  fileDragDepth.value = Math.max(0, fileDragDepth.value - 1)
  if (fileDragDepth.value === 0) {
    fileDragOver.value = false
    dropTarget.value = null
  }
}

function onContainerDrop(e) {
  if (dragItem.value) { resetDrag(); return }
  if (!isExternalFileEvent(e)) return
  e.preventDefault()
  const file = e.dataTransfer?.files?.[0]
  resetDrag()
  handleDroppedFile(file, folderId.value)
}

const isParentDisabledForDrag = computed(() => dragItem.value?.type === 'list' && parentFolderId.value == null)
</script>
<template>
  <section @click="menu = null">
    <div class="page-heading">
      <div><h1>База заданий<span class="heading-dot">.</span></h1></div>
      <div class="heading-actions">
        <button v-if="folderId != null" class="btn secondary" @click="openFolderModal()"><Icon name="FolderPlus" :size="16" />Новая папка</button>
        <button v-if="folderId != null" class="btn secondary" @click="openEditor(null, 'import')"><Icon name="Upload" :size="16" />Импорт .txt</button>
        <button class="btn primary" @click="folderId != null ? openEditor() : openFolderModal()"><Icon :name="folderId != null ? 'Plus' : 'FolderPlus'" :size="17" />{{ folderId != null ? 'Новый список' : 'Создать папку' }}</button>
      </div>
    </div>

    <div class="category-grid">
      <button v-for="cat in categories" :key="cat.id" class="category-card" :class="{ selected: category === cat.id }" @click="selectCategory(cat.id)">
        <span v-if="category === cat.id" class="category-check"><Icon name="Check" :size="11" /></span>
        <div class="category-icon"><Icon :name="cat.icon" :size="21" /></div>
        <h3>{{ cat.name }}</h3>
        <p>{{ cat.description }}</p>
        <div class="category-bottom"><span>{{ categoryStats(cat.id) }} {{ taskLabel(categoryStats(cat.id)) }}</span><Icon name="ArrowUpRight" :size="15" /></div>
      </button>
    </div>

    <div v-if="error" class="error-box mb-5">{{ error }} <button class="underline" @click="load">Повторить</button></div>
    <div v-if="loading" class="loading"><Icon name="LoaderCircle" class="spin" />Загружаем материалы…</div>

    <div
      v-else
      class="fm-zone"
      :class="{ 'fm-file-over': fileDragOver && !dropTarget && folderId != null }"
      @dragenter="onContainerDragEnter"
      @dragover="onContainerDragOver"
      @dragleave="onContainerDragLeave"
      @drop="onContainerDrop"
    >
      <div v-if="fileDragOver" class="fm-drop-banner">
        <Icon name="Upload" :size="16" />
        <span v-if="dropTarget && dropTarget.id != null">Отпустите <strong>.txt</strong> файл для импорта в папку «{{ folderMap.get(dropTarget.id)?.name }}»</span>
        <span v-else-if="folderId != null">Отпустите <strong>.txt</strong> файл для импорта в «{{ currentFolder?.name }}»</span>
        <span v-else>Перетащите <strong>.txt</strong> файл на нужную папку для импорта</span>
      </div>

      <div v-if="folderId != null" class="breadcrumbs">
        <button
          class="fm-crumb"
          :class="{ 'fm-drop-active': isTargetActive('crumb', null) }"
          @click="openFolder(null)"
          @dragover="onTargetDragOver('crumb', null, $event)"
          @dragleave="onTargetDragLeave('crumb', null, $event)"
          @drop="onTargetDrop('crumb', null, $event)"
        >{{ current.name }}</button>
        <template v-for="(crumb, index) in breadcrumbPath" :key="crumb.id">
          <Icon name="ChevronRight" :size="13" />
          <button
            v-if="index < breadcrumbPath.length - 1"
            class="fm-crumb"
            :class="{ 'fm-drop-active': isTargetActive('crumb', crumb.id) }"
            @click="openFolder(crumb.id)"
            @dragover="onTargetDragOver('crumb', crumb.id, $event)"
            @dragleave="onTargetDragLeave('crumb', crumb.id, $event)"
            @drop="onTargetDrop('crumb', crumb.id, $event)"
          >{{ crumb.name }}</button>
          <span v-else>{{ crumb.name }}</span>
        </template>
      </div>

      <div class="section-heading">
        <h2>{{ folderId != null ? currentFolder?.name : 'Папки и классы' }}<span class="count-badge">{{ itemCount }}</span></h2>
        <div class="flex items-center gap-3">
          <div class="search-field"><Icon name="Search" :size="15" /><input v-model="search" :placeholder="folderId != null ? 'Найти папку или список…' : 'Найти папку…'" :aria-label="folderId != null ? 'Поиск в папке' : 'Поиск папок'" /></div>
          <span class="view-icon"><Icon :name="folderId != null ? 'ListFilter' : 'Layers'" :size="17" /></span>
        </div>
      </div>

      <button
        v-if="folderId != null"
        type="button"
        class="fm-parent-row card"
        :class="{ 'fm-drop-active': isTargetActive('parent', parentFolderId), 'fm-drop-disabled': isParentDisabledForDrag }"
        :title="isParentDisabledForDrag ? 'Списки можно хранить только внутри папок' : `Перейти в «${parentFolderName}»`"
        @click="goUp"
        @dragover="onTargetDragOver('parent', parentFolderId, $event)"
        @dragleave="onTargetDragLeave('parent', parentFolderId, $event)"
        @drop="onTargetDrop('parent', parentFolderId, $event)"
      >
        <span class="fm-parent-icon"><Icon name="CornerLeftUp" :size="18" /></span>
        <span class="fm-parent-info">
          <strong>..</strong>
          <small>{{ parentFolderId != null ? `Назад в «${parentFolderName}»` : `В корень «${current.name}»` }}</small>
        </span>
        <span v-if="isTargetActive('parent', parentFolderId)" class="fm-drop-pill">{{ dragItem ? 'Переместить сюда' : 'Импорт .txt сюда' }}</span>
        <span v-else-if="isParentDisabledForDrag" class="fm-drop-hint">Списки хранятся в папках</span>
      </button>

      <div v-if="childFolders.length || folderId == null" class="folder-grid" :class="{ 'mb-5': folderId != null && (lists.length || !childFolders.length) }">
        <article
          v-for="folder in childFolders"
          :key="folder.id"
          class="folder-card card fm-draggable"
          :class="{
            'fm-dragging': dragItem?.type === 'folder' && dragItem?.id === folder.id,
            'fm-drop-active': isTargetActive('folder', folder.id),
          }"
          draggable="true"
          @dragstart="startDrag('folder', folder, $event)"
          @dragend="resetDrag"
          @dragover="onTargetDragOver('folder', folder.id, $event)"
          @dragleave="onTargetDragLeave('folder', folder.id, $event)"
          @drop="onTargetDrop('folder', folder.id, $event)"
        >
          <button class="folder-main" @click="openFolder(folder.id)">
            <div class="folder-illustration"></div>
            <h3>{{ folder.name }}</h3>
            <p class="folder-meta">
              <template v-if="folderStats(folder.id).subfolders">{{ folderStats(folder.id).subfolders }} {{ folderLabel(folderStats(folder.id).subfolders) }}<span class="mx-2 text-slate-300">·</span></template>{{ folderStats(folder.id).lists }} {{ listLabel(folderStats(folder.id).lists) }}<span class="mx-2 text-slate-300">·</span>{{ folderStats(folder.id).count }} {{ taskLabel(folderStats(folder.id).count) }}
            </p>
            <span v-if="isTargetActive('folder', folder.id)" class="fm-folder-drop-pill">{{ dragItem ? 'Переместить сюда' : 'Импорт .txt' }}</span>
            <Icon v-else class="folder-arrow" name="ChevronRight" :size="15" />
          </button>
          <button class="icon-btn folder-menu" :aria-label="`Действия с папкой ${folder.name}`" @click.stop="menu = menu === folder.id ? null : folder.id"><Icon name="MoreHorizontal" :size="18" /></button>
          <div v-if="menu === folder.id" class="menu-popover" @click.stop>
            <button @click="openFolderModal(folder)"><Icon name="Pencil" :size="14" />Переименовать</button>
            <button class="text-rose-500" @click="deleting = { ...folder, type: 'folders' }; menu = null"><Icon name="Trash2" :size="14" />Удалить папку</button>
          </div>
        </article>
        <button v-if="folderId == null" class="new-folder-card" @click="openFolderModal()"><span><Icon name="Plus" :size="20" /></span>Новая папка</button>
      </div>
      <p v-if="folderId == null && !childFolders.length && search" class="muted text-xs mt-5">По запросу «{{ search }}» папок не найдено.</p>

      <template v-if="folderId != null">
        <div v-if="lists.length" class="card table-card">
          <article
            v-for="list in lists"
            :key="list.id"
            class="list-row fm-draggable"
            :class="{ 'fm-dragging': dragItem?.type === 'list' && dragItem?.id === list.id }"
            draggable="true"
            @dragstart="startDrag('list', list, $event)"
            @dragend="resetDrag"
          >
            <span class="fm-grip" title="Перетащите в папку или на «..»"><Icon name="GripVertical" :size="15" /></span>
            <div class="file-icon"><Icon name="FileText" :size="21" /></div>
            <button class="list-info" @click="openEditor(list)">
              <h3>{{ list.name }}</h3>
              <p>{{ list.count }} {{ taskLabel(list.count) }}<span class="mx-2">·</span>Обновлён {{ new Date(list.updated_at).toLocaleDateString('ru-RU') }}</p>
            </button>
            <span v-if="list.review" class="badge amber"><Icon name="AlertCircle" :size="11" />Проверить: {{ list.review }}</span>
            <button class="icon-btn" aria-label="Редактировать список" @click="openEditor(list)"><Icon name="Pencil" :size="16" /></button>
            <button class="icon-btn red" aria-label="Удалить список" @click="deleting = { ...list, type: 'lists' }"><Icon name="Trash2" :size="16" /></button>
            <button class="icon-btn" aria-label="Открыть список" @click="openEditor(list)"><Icon name="ChevronRight" :size="17" /></button>
          </article>
        </div>
        <EmptyState
          v-else-if="!childFolders.length"
          icon="FileText"
          :title="search ? 'Ничего не нашлось' : 'В папке пока пусто'"
          :text="search ? 'Попробуйте другое название.' : 'Создайте список заданий, добавьте подпапку или перетащите сюда .txt файл.'"
          :action="search ? '' : 'Создать список'"
          @action="openEditor()"
        />
      </template>

      <div class="info-banner"><Icon name="CircleHelp" :size="17" /><p>{{ folderId != null ? 'Перетаскивайте списки и папки в подпапки, на «..» или в хлебные крошки. Чтобы быстро импортировать задания, перетяните .txt файл прямо сюда.' : 'Создавайте папки и перетаскивайте их друг в друга для вложенной структуры. Перетяните .txt файл на папку для быстрого импорта.' }}</p></div>
      <div class="library-bottom"><span><Icon name="ShieldCheck" :size="13" />Ваши материалы доступны только вам</span><span>Всего в базе: <strong>{{ total }}</strong> {{ taskLabel(total) }}</span></div>
    </div>
  </section>

  <Modal v-if="folderModal" :title="folderModal.id ? 'Переименовать папку' : 'Новая папка'" :subtitle="currentFolder ? `${current.name} · ${currentFolder.name}` : current.name" @close="!saving && (folderModal = null)">
    <form @submit.prevent="saveFolder">
      <div class="modal-body">
        <div class="field"><label for="folder-name">Название папки</label><input id="folder-name" v-model="folderName" class="input" placeholder="Например, 11 класс (ЕГЭ)" required maxlength="120" autofocus /></div>
        <div v-if="formError" class="error-box mt-4">{{ formError }}</div>
      </div>
      <footer class="modal-footer">
        <button type="button" class="btn secondary" :disabled="saving" @click="folderModal = null">Отмена</button>
        <button class="btn primary" :disabled="saving || !folderName.trim()"><Icon v-if="saving" name="LoaderCircle" class="spin" :size="16" />{{ folderModal.id ? 'Сохранить' : 'Создать папку' }}</button>
      </footer>
    </form>
  </Modal>

  <ConfirmDialog v-if="deleting" :title="deleting.type === 'folders' ? 'Удалить папку?' : 'Удалить список?'" :message="`«${deleting.name}» и связанные задания будут удалены вместе с прогрессом учеников. Это действие нельзя отменить.`" @close="deleting = null" @confirm="remove" />
  <ListEditor v-if="editor" :config="editor" @close="editor = null" @saved="saved" />
</template>
<style scoped>
.heading-dot{color:#0284c7}
.library-bottom{display:flex;justify-content:space-between;color:#a4afbd;font-size:9px;margin-top:22px;gap:15px}
.library-bottom>span:first-child{display:flex;gap:6px;align-items:center}
.library-bottom strong{color:#7d8da3;font-weight:500}
.view-icon{width:33px;height:33px;display:flex;align-items:center;justify-content:center;border:1px solid #e7edf4;border-radius:8px;color:#91a1b5;background:#fff}

.fm-zone{border-radius:18px;transition:background .15s,box-shadow .15s}
.fm-zone.fm-file-over{background:#f0f8ff;box-shadow:inset 0 0 0 2px #38bdf8;padding:12px;margin:-12px}
.fm-drop-banner{display:flex;align-items:center;gap:9px;padding:10px 14px;margin-bottom:14px;border-radius:11px;border:1px dashed #38bdf8;background:#e8f4ff;color:#0369a1;font-size:12px}
.fm-drop-banner strong{font-weight:600}

.fm-crumb{padding:2px 7px !important;border-radius:7px;transition:background .15s,color .15s}
.fm-crumb.fm-drop-active{background:#e0f2fe !important;color:#0284c7 !important;box-shadow:inset 0 0 0 1px #38bdf8}

.fm-parent-row{width:100%;display:flex;align-items:center;gap:12px;padding:12px 16px;margin-bottom:14px;text-align:left;cursor:pointer;transition:border-color .15s,background .15s,box-shadow .15s}
.fm-parent-row:hover{border-color:#bae0f6;background:#f8fbff}
.fm-parent-icon{width:34px;height:34px;border-radius:10px;background:#f1f6fb;color:#6488a8;display:flex;align-items:center;justify-content:center;flex-shrink:0}
.fm-parent-info{display:flex;flex-direction:column;gap:1px;min-width:0}
.fm-parent-info strong{font-size:14px;font-family:monospace;color:#1e293b;line-height:1.1}
.fm-parent-info small{font-size:11px;color:#8fa0b5}
.fm-drop-pill{margin-left:auto;padding:4px 10px;border-radius:999px;background:#0284c7;color:#fff;font-size:11px;font-weight:500;flex-shrink:0}
.fm-drop-hint{margin-left:auto;font-size:11px;color:#94a3b8;flex-shrink:0}
.fm-drop-disabled{opacity:.55;border-style:dashed}

.fm-draggable{cursor:grab}
.fm-draggable:active{cursor:grabbing}
.fm-dragging{opacity:.42}
.fm-drop-active{border-color:#0284c7 !important;background:#eff8ff !important;box-shadow:0 0 0 2px #bae6fd !important}
.fm-folder-drop-pill{position:absolute;bottom:16px;right:14px;padding:3px 9px;border-radius:999px;background:#0284c7;color:#fff;font-size:10px;font-weight:500}
.fm-grip{color:#cbd5e1;display:flex;align-items:center;flex-shrink:0;margin-right:-4px}
.list-row:hover .fm-grip{color:#94a3b8}

@media(max-width:760px){
  .library-bottom{flex-wrap:wrap}
  .view-icon{display:none}
  .fm-grip{display:none}
}
</style>
