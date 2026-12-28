<script setup>
import { computed } from 'vue'
import { displayOption, displayText, taskSegments } from '../utils'
const props = defineProps({ item: Object, category: String, solution: Boolean, normalizeYo: Boolean })
const segments = computed(() => taskSegments(props.item))
const shown = value => props.normalizeYo ? displayText(value) : value
</script>
<template>
  <span v-if="item.listName" class="task-explanation">{{ item.listName }} · </span>
  <span class="task-preview" :class="{ 'stress-preview': category === 'stress' }"><template v-for="(segment, i) in segments" :key="i"><span v-if="'explanation' in segment" class="task-explanation">[{{ shown(segment.explanation) }}]</span><span v-else-if="'text' in segment">{{ shown(segment.text) }}</span><span v-else-if="'letter' in segment" :class="{ 'stress-mark': item.data.stress === segment.letter }">{{ shown(segment.value) + (item.data.stress === segment.letter ? '\u0301' : '') }}</span><span v-else-if="'token' in segment" :class="{ 'lexical-target': item.data.target === segment.token }">{{ shown(segment.value) }}</span><span v-else-if="solution">{{ shown(segment.part.correct) }}</span><span v-else class="gap-preview"><span v-if="segment.part.hint" class="gap-hint">{{ shown(segment.part.hint) }} → </span><span v-for="(o, j) in segment.part.options" :key="j" :class="{ 'correct-option': j === 0 }">{{ j ? ' | ' : '' }}{{ displayOption(shown(o)) }}<span v-if="j === 0" class="text-xs"> ✓</span></span></span></template><span v-if="item.needs_review" class="badge amber ml-3">Требует проверки</span></span>
</template>
<style scoped>
.task-preview { white-space: pre-wrap; }
</style>
