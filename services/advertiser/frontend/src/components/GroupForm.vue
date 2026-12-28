<script setup>
const form = defineModel({ type: Object, required: true })
// kept: SNS에서 태그로 고른 지금 대상의 설명
defineProps({ interests: { type: Array, required: true }, kept: { type: String, default: '' } })
</script>
<template>
  <div class="form">
    <label class="field"><span>그룹 이름</span><input v-model.trim="form.name" required maxlength="100"></label>
    <fieldset class="field">
      <legend>누구에게 보일까요?</legend>
      <label v-if="kept" class="choice"><input v-model="form.audience" type="radio" value="keep">{{ kept }}</label>
      <label class="choice"><input v-model="form.audience" type="radio" value="all">모든 회원</label>
      <label class="choice"><input v-model="form.audience" type="radio" value="interest" :disabled="!interests.length">관심사를 고른 회원</label>
      <small v-if="!interests.length">고를 수 있는 관심사가 아직 없어요.</small>
      <div v-else-if="form.audience === 'interest'" class="chips">
        <label v-for="row in interests" :key="row.id"><input v-model="form.interest_ids" type="checkbox" :value="row.id">{{ row.name }}</label>
      </div>
    </fieldset>
    <p class="sub">광고는 홈 피드에 보여요.</p>
  </div>
</template>
<style scoped>
.chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 4px; }
.chips label { display: flex; align-items: center; min-height: 40px; padding: 0 16px; border: 1px solid var(--line); border-radius: 20px; cursor: pointer; }
.chips label:has(:checked) { border-color: var(--blue); background: #eaf1ff; color: var(--blue-dark); font-weight: 700; }
.chips label:has(:focus-visible) { outline: 2px solid #262626; outline-offset: 2px; }
.chips input { position: absolute; opacity: 0; width: 1px; height: 1px; }
</style>
