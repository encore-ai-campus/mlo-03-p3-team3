<script setup>
import TagPicker from './TagPicker.vue'

const form = defineModel({ type: Object, required: true })
defineProps({ interests: { type: Array, required: true } })
const emit = defineEmits(['expired'])
</script>
<template>
  <div class="form">
    <label class="field"><span>그룹 이름</span><input v-model.trim="form.name" required maxlength="100"></label>
    <fieldset class="field">
      <legend>누구에게 보일까요?</legend>
      <label class="choice"><input v-model="form.audience" type="radio" value="all">모든 회원</label>
      <label class="choice"><input v-model="form.audience" type="radio" value="tag">태그에 관심 있는 회원</label>
      <TagPicker v-if="form.audience === 'tag'" v-model="form.tags" @expired="emit('expired')" />
      <label v-if="interests.length" class="choice"><input v-model="form.audience" type="radio" value="interest">관심사를 고른 회원</label>
      <div v-if="form.audience === 'interest'" class="chips">
        <label v-for="row in interests" :key="row.id"><input v-model="form.interest_ids" type="checkbox" :value="row.id">{{ row.name }}</label>
      </div>
    </fieldset>
    <p class="sub">광고는 홈 피드에 보여요. 태그나 관심사를 고르면 맞는 회원에게 먼저 보여 주고, 자리가 남으면 다른 회원에게도 보여요.</p>
  </div>
</template>
<style scoped>
.chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }
.chips label { display: flex; align-items: center; min-height: 40px; padding: 0 16px; border: 1px solid var(--line); border-radius: 20px; cursor: pointer; }
.chips label:has(:checked) { border-color: var(--blue); background: #eaf1ff; color: var(--blue-dark); font-weight: 700; }
.chips label:has(:focus-visible) { outline: 2px solid #262626; outline-offset: 2px; }
.chips input { position: absolute; opacity: 0; width: 1px; height: 1px; }
</style>
