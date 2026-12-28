<script setup>
import { computed, ref } from 'vue'
import { countText, periodText, snsUrl, STATES, wonText } from '../campaign'
import AdActions from '../components/AdActions.vue'
import AdThumb from '../components/AdThumb.vue'

const props = defineProps({ items: { type: Array, required: true }, state: { type: String, default: '' } })
const emit = defineEmits(['changed', 'expired'])
const GROUPS = {
  '': { label: '전체', has: () => true },
  active: { label: '진행 중', has: state => ['ready', 'active', 'exhausted', 'paused', 'suspended'].includes(state) },
  review: { label: '심사', has: state => ['preparing', 'in_review', 'rejected'].includes(state) },
  ended: { label: '끝남', has: state => state === 'ended' },
}
// 대시보드의 '확인할 일'은 상태 이름으로 들어온다(#/ads/rejected).
const tab = computed(() => GROUPS[props.state] ? props.state
  : Object.keys(GROUPS).find(key => key && GROUPS[key].has(props.state)) ?? '')
const shown = computed(() => props.items.filter(item => GROUPS[tab.value].has(item.state)))
const count = key => props.items.filter(item => GROUPS[key].has(item.state)).length
const error = ref('')
const notice = ref('')

function changed(item, message) {
  error.value = ''
  notice.value = `${item.name}: ${message}`
  emit('changed', item)
}
function failed(message) {
  notice.value = ''
  error.value = message
}
</script>
<template>
  <section>
    <h1>광고</h1>
    <nav class="tabs" aria-label="광고 상태">
      <a v-for="(group, key) in GROUPS" :key="key" :href="'#/ads' + (key && '/' + key)" :aria-current="tab === key ? 'page' : null">{{ group.label }} <span class="num">{{ count(key) }}</span></a>
    </nav>
    <p v-if="error" class="alert" role="alert">{{ error }}</p>
    <p class="notice" role="status">{{ notice }}</p>
    <ul v-if="shown.length">
      <li v-for="item in shown" :key="item.id">
        <AdThumb :src="item.image_url || ''" :name="item.name" />
        <div class="name"><a :href="'#/ads/' + item.id">{{ item.name }}</a><p class="sub num">{{ periodText(item) }}</p></div>
        <span class="st" :class="STATES[item.state].tone">{{ STATES[item.state].label }}</span>
        <p class="served num"><strong>{{ countText(item.served) }}</strong><span class="sub">번 내보냄</span><span class="sub spend">{{ wonText(item.spend) }} 씀</span></p>
        <AdActions class="actions" :item="item" @changed="changed" @failed="failed" @expired="emit('expired')" />
        <p v-if="item.state === 'suspended'" class="why"><strong>중단된 이유</strong> {{ item.review_note }}</p>
        <p v-if="item.state === 'rejected'" class="why"><strong>승인되지 않은 이유</strong> {{ item.review_note }} <a :href="'#/ads/' + item.id">고쳐서 다시 내기</a></p>
      </li>
    </ul>
    <div v-else class="empty">
      <h2>{{ items.length ? '여기에 해당하는 광고가 없어요' : '아직 낸 광고가 없어요' }}</h2>
      <p class="sub">사진과 문구를 넣어 새로 만들거나, tmi에 올린 게시물을 광고로 낼 수 있어요.</p>
      <div class="choices"><a class="btn pri" href="#/ads/new">새 광고 만들기</a><a class="btn" :href="snsUrl() + '/#/ads/new'">게시물 홍보하기</a></div>
    </div>
  </section>
</template>
<style scoped>
.tabs { display: flex; gap: 28px; margin: 20px 0 0; box-shadow: inset 0 -1px var(--line); overflow-x: auto; }
.tabs a { min-height: 44px; display: flex; align-items: center; gap: 5px; border-bottom: 2px solid transparent; color: var(--muted); font-size: 15px; white-space: nowrap; }
.tabs [aria-current] { color: black; border-color: black; font-weight: 700; }
.alert { margin-top: 16px; }
li { display: grid; grid-template-columns: auto minmax(0, 1fr) 110px 130px 210px; align-items: center; gap: 8px 16px; padding: 16px 0; border-bottom: 1px solid var(--soft); }
.name a { font-size: 15px; font-weight: 700; }
.name a:hover { text-decoration: underline; }
.name .sub { font-size: 13px; }
.served { text-align: right; }
.served strong { font-size: 16px; }
.served span { margin-left: 3px; font-size: 13px; }
.served .spend { display: block; margin-left: 0; }
.choices { display: flex; flex-wrap: wrap; justify-content: center; gap: 8px; }
.actions { justify-content: flex-end; }
.why { grid-column: 2 / -1; }
.why a { margin-left: 6px; color: var(--blue-dark); font-weight: 700; }
@media (max-width: 1180px) {
  li { grid-template-columns: auto minmax(0, 1fr) auto; }
  .served { grid-column: 2; text-align: left; }
  .actions { grid-column: 2 / -1; justify-content: flex-start; }
}
</style>
