<script setup>
import { kstDay } from '../campaign'

const form = defineModel({ type: Object, required: true })
// 게시물 홍보는 승인된 때부터 기간을 세므로 날짜를 묻지 않는다.
defineProps({ dates: { type: Boolean, default: true }, price: { type: Number, default: 0 } })
const today = kstDay(Date.now())
</script>
<template>
  <div class="form">
    <label class="field"><span>캠페인 이름</span><input v-model.trim="form.name" required maxlength="100" placeholder="예: 겨울 신메뉴"><small>나만 볼 수 있어요.</small></label>
    <div v-if="dates" class="pair">
      <label class="field"><span>시작하는 날</span><input v-model="form.start" type="date" required></label>
      <label class="field"><span>끝나는 날</span><input v-model="form.end" type="date" required :min="form.start > today ? form.start : today"></label>
    </div>
    <div class="pair">
      <label class="field"><span>하루 예산(원)</span><input v-model.number="form.daily_budget" type="number" inputmode="numeric" required :min="price || 1" :max="form.total_budget || undefined"></label>
      <label class="field"><span>총예산(원)</span><input v-model.number="form.total_budget" type="number" inputmode="numeric" required :min="price || 1" max="2000000000"></label>
    </div>
    <p v-if="price" class="sub">클릭할 때마다 {{ price.toLocaleString('ko-KR') }}원씩 가상 잔액에서 빠져요. 실제로 결제되지 않아요.</p>
  </div>
</template>
