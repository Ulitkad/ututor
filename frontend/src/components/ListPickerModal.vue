<script setup>
import { computed, ref, watch } from 'vue'
import { categories, categoryById, listLabel, taskLabel } from '../utils'
import Modal from './Modal.vue'
import EmptyState from './EmptyState.vue'
import Icon from './Icon.vue'

const props = defineProps({
  title: { type: String, required: true },
  subtitle: { type: String, default: '' },
  folders: { type: Array, default: () => [] },
  lists: { type: Array, default: () => [] },
  excludedIds: { type: Array, default: () => [] },
  initialCategory: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  busy: { type: Boolean, default: false },
  actionLabel: { type: String, default: 'Добавить' },
})
const emit = defineEmits(['close', 'submit'])

const excludedSet = computed(() => new Set(props.excludedIds))
const availableLists = computed(() => props.lists.filter(list => !excludedSet.value.has(list.id)))

function pickDefaultCategory() {
  if (props.initialCategory && categories.some(c => c.id === props.initialCategory)) return props.initialCategory
  const withAvailable = categories.find(cat => {
    const folderIds = new Set(props.folders.filter(f => f.category === cat.id).map(f => f.id))
    return availableLists.value.some(l => folderIds.has(l.folder_id))
  })
  if (withAvailable) return withAvailable.id
  const withFolders = categories.find(cat => props.folders.some(f => f.category === cat.id))
  return withFolders?.id || 'stress'
}

const selectedIds = ref(new Set())
const activeCategory = ref(pickDefaultCategory())
const activeFolderId = ref(null)
const search = ref('')
const categoryChosenByUser = ref(Boolean(props.initialCategory))

watch(
  () => [props.loading, props.folders.length, props.lists.length],
  () => {
    if (!categoryChosenByUser.value && !props.loading) {
      activeCategory.value = pickDefaultCategory()
    }
  },
)

const currentCategory = computed(() => categoryById(activeCategory.value))
const folderMap = computed(() => new Map(props.folders.map(f => [f.id, f])))
const currentFolder = computed(() => folderMap.value.get(activeFolderId.value) || null)
const categoryFolders = computed(() => props.folders.filter(f => f.category === activeCategory.value))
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

function descendantFolderIds(rootId) {
  const ids = new Set([rootId])
  let added = true
  while (added) {
    added = false
    for (const f of props.folders) {
      if (f.parent_id != null && ids.has(f.parent_id) && !ids.has(f.id)) {
        ids.add(f.id)
        added = true
      }
    }
  }
  return ids
}

function folderAllLists(folderId) {
  const ids = descendantFolderIds(folderId)
  return props.lists.filter(l => ids.has(l.folder_id))
}
function folderAvailableLists(folderId) {
  const ids = descendantFolderIds(folderId)
  return availableLists.value.filter(l => ids.has(l.folder_id))
}
function folderAvailableTasks(folderId) {
  return folderAvailableLists(folderId).reduce((sum, l) => sum + l.count, 0)
}
function folderSelectedCount(folderId) {
  return folderAvailableLists(folderId).filter(l => selectedIds.value.has(l.id)).length
}
function categoryAvailableCount(catId) {
  const folderIds = new Set(props.folders.filter(f => f.category === catId).map(f => f.id))
  return availableLists.value.filter(l => folderIds.has(l.folder_id)).length
}
function categorySelectedCount(catId) {
  const folderIds = new Set(props.folders.filter(f => f.category === catId).map(f => f.id))
  return availableLists.value.filter(l => folderIds.has(l.folder_id) && selectedIds.value.has(l.id)).length
}

const currentChildFolders = computed(() =>
  categoryFolders.value.filter(f => (f.parent_id ?? null) === (activeFolderId.value ?? null)),
)
const visibleFolders = computed(() => {
  const q = search.value.trim().toLowerCase()
  if (!q) return currentChildFolders.value
  return currentChildFolders.value.filter(
    f => f.name.toLowerCase().includes(q) || folderAvailableLists(f.id).some(l => l.name.toLowerCase().includes(q)),
  )
})

const availableInCurrentFolder = computed(() =>
  activeFolderId.value ? availableLists.value.filter(l => l.folder_id === activeFolderId.value) : [],
)
const visibleLists = computed(() => {
  const q = search.value.trim().toLowerCase()
  return q ? availableInCurrentFolder.value.filter(l => l.name.toLowerCase().includes(q)) : availableInCurrentFolder.value
})
const allVisibleSelected = computed(() => visibleLists.value.length > 0 && visibleLists.value.every(l => selectedIds.value.has(l.id)))

function selectCategory(catId) {
  categoryChosenByUser.value = true
  activeCategory.value = catId
  activeFolderId.value = null
  search.value = ''
}
function openFolder(folderId) {
  activeFolderId.value = folderId
  search.value = ''
}
function toggleList(listId) {
  const next = new Set(selectedIds.value)
  next.has(listId) ? next.delete(listId) : next.add(listId)
  selectedIds.value = next
}
function selectAllVisible() {
  const next = new Set(selectedIds.value)
  for (const list of visibleLists.value) next.add(list.id)
  selectedIds.value = next
}
function clearFolderSelection() {
  const next = new Set(selectedIds.value)
  for (const list of availableInCurrentFolder.value) next.delete(list.id)
  selectedIds.value = next
}
function submit() {
  if (props.busy || !selectedIds.value.size) return
  emit('submit', [...selectedIds.value])
}
</script>

<template>
  <Modal :title="title" :subtitle="subtitle" wide @close="!busy && emit('close')">
    <div class="modal-body picker-body">
      <div class="picker-category-tabs">
        <button
          v-for="cat in categories"
          :key="cat.id"
          type="button"
          :class="{ active: activeCategory === cat.id }"
          @click="selectCategory(cat.id)"
        >
          <Icon :name="cat.icon" :size="16" />
          <span>{{ cat.name }}</span>
          <span class="tab-count">{{ categoryAvailableCount(cat.id) }}</span>
          <span v-if="categorySelectedCount(cat.id)" class="tab-selected">✓ {{ categorySelectedCount(cat.id) }}</span>
        </button>
      </div>

      <div v-if="loading" class="loading"><Icon name="LoaderCircle" class="spin" />Загружаем материалы…</div>

      <template v-else>
        <div class="picker-toolbar">
          <div v-if="activeFolderId" class="breadcrumbs picker-breadcrumbs">
            <button type="button" class="picker-back-btn" @click="activeFolderId = null; search = ''">
              <Icon name="ArrowLeft" :size="14" />
              <span>{{ currentCategory.name }}</span>
            </button>
            <template v-for="(crumb, index) in breadcrumbPath" :key="crumb.id">
              <Icon name="ChevronRight" :size="13" />
              <button
                v-if="index < breadcrumbPath.length - 1"
                type="button"
                @click="openFolder(crumb.id)"
              >
                {{ crumb.name }}
              </button>
              <span v-else class="picker-current-folder">{{ crumb.name }}</span>
            </template>
          </div>
          <div v-else class="picker-section-title">
            <strong>Папки и классы</strong>
            <span class="count-badge">{{ visibleFolders.length }}</span>
          </div>

          <div class="search-field picker-search">
            <Icon name="Search" :size="15" />
            <input
              v-model="search"
              :placeholder="activeFolderId ? 'Найти список…' : 'Найти папку или список…'"
              :aria-label="activeFolderId ? 'Поиск списков' : 'Поиск папок'"
            />
          </div>
        </div>

        <div class="picker-scroll">
          <template v-if="!activeFolderId">
            <div v-if="visibleFolders.length" class="folder-grid picker-folder-grid">
              <article
                v-for="folder in visibleFolders"
                :key="folder.id"
                class="folder-card card picker-folder-card"
                :class="{
                  'has-selected': folderSelectedCount(folder.id) > 0,
                  'is-empty': folderAvailableLists(folder.id).length === 0,
                }"
              >
                <button type="button" class="folder-main" @click="openFolder(folder.id)">
                  <span v-if="folderSelectedCount(folder.id)" class="badge picker-folder-badge">
                    <Icon name="Check" :size="11" />Выбрано: {{ folderSelectedCount(folder.id) }}
                  </span>
                  <div class="folder-illustration"></div>
                  <h3>{{ folder.name }}</h3>
                  <p class="folder-meta">
                    <template v-if="folderAvailableLists(folder.id).length">
                      {{ folderAvailableLists(folder.id).length }} {{ listLabel(folderAvailableLists(folder.id).length) }}<span class="mx-2 text-slate-300">·</span>{{ folderAvailableTasks(folder.id) }} {{ taskLabel(folderAvailableTasks(folder.id)) }}
                    </template>
                    <template v-else-if="folderAllLists(folder.id).length">
                      Все списки уже добавлены
                    </template>
                    <template v-else>
                      В папке нет списков
                    </template>
                  </p>
                  <Icon class="folder-arrow" name="ChevronRight" :size="15" />
                </button>
              </article>
            </div>
            <p v-else-if="categoryFolders.length && search" class="muted text-xs py-6 text-center">
              По запросу «{{ search }}» ничего не найдено.
            </p>
            <EmptyState
              v-else
              icon="Folder"
              title="В этом разделе пока нет папок"
              text="Создайте папку со списками в базе заданий или выберите другой раздел."
            />
          </template>

          <template v-else>
            <div v-if="visibleFolders.length" class="folder-grid picker-folder-grid mb-4">
              <article
                v-for="folder in visibleFolders"
                :key="folder.id"
                class="folder-card card picker-folder-card"
                :class="{
                  'has-selected': folderSelectedCount(folder.id) > 0,
                  'is-empty': folderAvailableLists(folder.id).length === 0,
                }"
              >
                <button type="button" class="folder-main" @click="openFolder(folder.id)">
                  <span v-if="folderSelectedCount(folder.id)" class="badge picker-folder-badge">
                    <Icon name="Check" :size="11" />Выбрано: {{ folderSelectedCount(folder.id) }}
                  </span>
                  <div class="folder-illustration"></div>
                  <h3>{{ folder.name }}</h3>
                  <p class="folder-meta">
                    <template v-if="folderAvailableLists(folder.id).length">
                      {{ folderAvailableLists(folder.id).length }} {{ listLabel(folderAvailableLists(folder.id).length) }}<span class="mx-2 text-slate-300">·</span>{{ folderAvailableTasks(folder.id) }} {{ taskLabel(folderAvailableTasks(folder.id)) }}
                    </template>
                    <template v-else-if="folderAllLists(folder.id).length">
                      Все списки уже добавлены
                    </template>
                    <template v-else>
                      В папке нет списков
                    </template>
                  </p>
                  <Icon class="folder-arrow" name="ChevronRight" :size="15" />
                </button>
              </article>
            </div>

            <template v-if="availableInCurrentFolder.length">
              <div class="picker-list-bar">
                <span class="muted">{{ visibleLists.length }} {{ listLabel(visibleLists.length) }} доступно</span>
                <div class="picker-quick-actions">
                  <button
                    v-if="visibleLists.length"
                    type="button"
                    class="text-action"
                    :disabled="busy || allVisibleSelected"
                    @click="selectAllVisible"
                  >
                    Выбрать все
                  </button>
                  <button
                    v-if="folderSelectedCount(activeFolderId)"
                    type="button"
                    class="text-action muted"
                    :disabled="busy"
                    @click="clearFolderSelection"
                  >
                    Снять
                  </button>
                </div>
              </div>

              <div v-if="visibleLists.length" class="picker-choice-list">
                <label
                  v-for="list in visibleLists"
                  :key="list.id"
                  :class="{ checked: selectedIds.has(list.id) }"
                >
                  <input
                    type="checkbox"
                    :checked="selectedIds.has(list.id)"
                    :disabled="busy"
                    @change="toggleList(list.id)"
                  />
                  <div class="file-icon"><Icon name="FileText" :size="18" /></div>
                  <div class="picker-choice-main">
                    <strong>{{ list.name }}</strong>
                    <p>{{ list.count }} {{ taskLabel(list.count) }}</p>
                  </div>
                  <span v-if="list.review" class="badge amber">
                    <Icon name="AlertCircle" :size="11" />Проверить: {{ list.review }}
                  </span>
                </label>
              </div>
              <p v-else class="muted text-xs py-6 text-center">
                По запросу «{{ search }}» списков не найдено.
              </p>
            </template>

            <div v-else-if="!visibleFolders.length" class="picker-empty-folder">
              <EmptyState
                icon="FileText"
                :title="folderAllLists(activeFolderId).length ? 'Все списки уже добавлены' : 'В папке нет списков'"
                :text="folderAllLists(activeFolderId).length ? 'Все списки из этой папки уже выбраны для профиля или группы.' : 'Создайте список в этой папке в базе заданий.'"
              />
              <button type="button" class="btn secondary sm" @click="activeFolderId = null; search = ''">
                <Icon name="ArrowLeft" :size="14" />Назад к папкам
              </button>
            </div>
          </template>
        </div>

        <RouterLink to="/library" class="picker-library-link" @click="emit('close')">
          Перейти в базу заданий<Icon name="ArrowUpRight" :size="13" />
        </RouterLink>
      </template>
    </div>

    <footer class="modal-footer">
      <span v-if="selectedIds.size" class="picker-selected-summary">
        Выбрано: <strong>{{ selectedIds.size }} {{ listLabel(selectedIds.size) }}</strong>
      </span>
      <button type="button" class="btn secondary" :disabled="busy" @click="emit('close')">Отмена</button>
      <button type="button" class="btn primary" :disabled="busy || !selectedIds.size" @click="submit">
        <Icon :name="busy ? 'LoaderCircle' : 'Check'" :class="{ spin: busy }" :size="16" />
        {{ actionLabel }} · {{ selectedIds.size }}
      </button>
    </footer>
  </Modal>
</template>

<style scoped>
.picker-body { padding-top: 18px; }
.picker-category-tabs {
  display: flex;
  gap: 20px;
  border-bottom: 1px solid #e9eff5;
  margin-bottom: 18px;
  flex-wrap: wrap;
}
.picker-category-tabs > button {
  display: inline-flex;
  align-items: center;
  gap: 7px;
  background: none;
  border: 0;
  border-bottom: 2px solid transparent;
  color: #8b9aad;
  padding: 0 2px 13px;
  font-size: 15px;
  position: relative;
  bottom: -1px;
}
.picker-category-tabs > button:hover { color: #476887; }
.picker-category-tabs > button.active { color: #0284c7; border-bottom-color: #0284c7; font-weight: 550; }
.tab-count {
  font-size: 12px;
  background: #f0f5fb;
  color: #98abc0;
  border-radius: 5px;
  padding: 2px 6px;
}
.active .tab-count { color: #0284c7; background: #e8f5ff; }
.tab-selected {
  font-size: 12px;
  background: #0284c7;
  color: #fff;
  border-radius: 999px;
  padding: 1px 7px;
  font-weight: 600;
}
.picker-toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 16px;
  flex-wrap: wrap;
}
.picker-section-title {
  display: flex;
  align-items: center;
  gap: 9px;
  font-size: 16px;
}
.picker-breadcrumbs {
  margin-bottom: 0;
  font-size: 14px;
}
.picker-back-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  color: #0284c7 !important;
  font-weight: 550;
}
.picker-current-folder {
  color: #1e293b;
  font-weight: 600;
}
.picker-search input { width: 240px; }
.picker-scroll {
  max-height: 46vh;
  overflow-y: auto;
  padding-right: 2px;
}
.picker-folder-card.has-selected {
  border-color: #7cc4f0;
  background: #f5fbff;
}
.picker-folder-card.is-empty {
  opacity: 0.72;
}
.picker-folder-badge {
  position: absolute;
  top: 15px;
  right: 15px;
}
.picker-list-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
  font-size: 13px;
}
.picker-quick-actions {
  display: flex;
  gap: 12px;
  align-items: center;
}
.text-action {
  border: 0;
  background: none;
  color: #0284c7;
  padding: 2px 0;
  font-size: 13px;
  font-weight: 500;
}
.text-action.muted { color: #8c9bad; }
.picker-choice-list {
  display: grid;
  gap: 8px;
}
.picker-choice-list label {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid #e5edf4;
  border-radius: 11px;
  cursor: pointer;
  background: #fff;
  transition: background .15s, border-color .15s;
}
.picker-choice-list label:hover {
  border-color: #c6dff1;
}
.picker-choice-list label.checked,
.picker-choice-list label:has(input:checked) {
  background: #f0f9ff;
  border-color: #8fd0f3;
}
.picker-choice-list input {
  width: 18px;
  height: 18px;
  accent-color: #0284c7;
  flex-shrink: 0;
  cursor: pointer;
}
.picker-choice-main {
  flex: 1;
  min-width: 0;
}
.picker-choice-main strong {
  display: block;
  font-size: 15px;
  overflow-wrap: anywhere;
}
.picker-choice-main p {
  font-size: 13px;
  color: #91a0b2;
  margin-top: 3px;
}
.picker-empty-folder {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding-bottom: 12px;
}
.picker-empty-folder :deep(.empty-state) {
  padding: 28px 16px 18px;
}
.picker-library-link {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-top: 16px;
  color: #0284c7;
  font-size: 14px;
}
.picker-selected-summary {
  margin-right: auto;
  align-self: center;
  font-size: 14px;
  color: #64748b;
}
.picker-selected-summary strong {
  color: #0284c7;
}
@media (max-width: 760px) {
  .picker-search, .picker-search input { width: 100%; }
  .picker-folder-grid { grid-template-columns: 1fr; }
  .picker-selected-summary { width: 100%; margin-bottom: 4px; }
}
</style>
