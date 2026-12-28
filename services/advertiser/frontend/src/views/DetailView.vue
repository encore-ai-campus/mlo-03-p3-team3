<script setup>
import { computed, ref } from 'vue'
import { campaign } from '../api'
import { clickRate, countText, dateText, periodText, snsUrl, STATES } from '../campaign'
import AdActions from '../components/AdActions.vue'
import AdThumb from '../components/AdThumb.vue'
import ServedChart from '../components/ServedChart.vue'

const props = defineProps({ id: { type: String, required: true } })
const emit = defineEmits(['changed', 'expired'])
const PLACES = { feed: '홈 피드', search: '검색 결과', tag: '태그 화면' }
const data = ref(null)
const error = ref('')
const notice = ref('')
const failure = ref('')

async function load() {
  error.value = ''
  try {
    data.value = await campaign(props.id)
  } catch (err) {
    if (err.status === 401) emit('expired')
    else error.value = err.status === 404 ? '광고를 찾을 수 없어요.' : err.message
  }
}
load()
function changed(item, message) {
  failure.value = ''
  notice.value = message
  data.value = { ...data.value, ...item }
  emit('changed', item)
}
function failed(message) {
  notice.value = ''
  failure.value = message
}
const numbers = computed(() => [
  ['화면에서 본 횟수', countText(data.value.results?.viewable)],
  ['본 사람', countText(data.value.results?.reach)],
  ['클릭', countText(data.value.results?.clicks)],
  ['클릭률', clickRate(data.value.results)],
])
const recent = computed(() => data.value.daily.reduce((sum, day) => sum + day.served, 0))
</script>
<template>
  <section>
    <a class="back" href="#/ads">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7" /></svg>광고 목록
    </a>
    <div v-if="error" class="alert" role="alert">{{ error }} <button class="btn line" @click="load">다시 시도</button></div>
    <div v-else-if="!data" class="skeleton loading" role="status" aria-label="광고를 불러오는 중"></div>
    <template v-else>
      <header>
        <div>
          <h1>{{ data.name }}</h1>
          <p class="meta"><span class="st" :class="STATES[data.state].tone">{{ STATES[data.state].label }}</span><span class="sub num">{{ periodText(data) }}</span></p>
        </div>
        <AdActions :item="data" @changed="changed" @failed="failed" @expired="emit('expired')" />
      </header>
      <p v-if="failure" class="alert" role="alert">{{ failure }}</p>
      <p class="notice" role="status">{{ notice }}</p>
      <p v-if="data.review_note" class="why">
        <strong>{{ data.state === 'suspended' ? '중단된 이유' : '승인되지 않은 이유' }}</strong> {{ data.review_note }}
        <a v-if="data.state === 'rejected'" :href="snsUrl() + '/#/ads'">고쳐서 다시 내기</a>
      </p>
      <div class="columns">
        <div>
          <h2>최근 30일</h2>
          <p class="total"><strong class="num">{{ countText(recent) }}</strong> 번 내보냈어요</p>
          <ServedChart v-if="recent" :daily="data.daily" />
          <p v-else class="sub">{{ data.served ? '최근 30일에는 내보낸 기록이 없어요.' : '아직 내보낸 기록이 없어요.' }}</p>
          <dl class="numbers"><div v-for="[label, value] in numbers" :key="label"><dt>{{ label }}</dt><dd class="num">{{ value }}</dd></div></dl>
          <p v-if="!data.results" class="sub">본 횟수와 클릭은 집계가 끝나면 채워져요.</p>
        </div>
        <div>
          <h2>광고 내용</h2>
          <figure class="preview">
            <AdThumb :src="data.image_url || ''" :name="data.name" />
            <figcaption><strong>{{ data.headline }}</strong><p>{{ data.body }}</p></figcaption>
          </figure>
          <dl class="facts">
            <div><dt>누르면</dt><dd>{{ data.post_id ? data.post_title : '내 프로필' }}</dd></div>
            <div><dt>보이는 곳</dt><dd>{{ PLACES[data.placement] ?? '-' }}</dd></div>
            <div><dt>대상</dt><dd>{{ data.tags.length ? data.tags.map(tag => '#' + tag).join(' ') + '에 관심 있는 사람' : '모든 사람' }}</dd></div>
            <div><dt>낸 날</dt><dd>{{ dateText(data.submitted_at) }}</dd></div>
            <div v-if="data.reviewed_at"><dt>심사한 날</dt><dd>{{ dateText(data.reviewed_at) }}</dd></div>
          </dl>
        </div>
      </div>
    </template>
  </section>
</template>
<style scoped>
.back { display: inline-flex; align-items: center; gap: 4px; min-height: 36px; margin: -8px 0 12px -4px; color: var(--muted); }
.back:hover { color: black; }
.loading { height: 420px; }
header { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
.meta { display: flex; flex-wrap: wrap; gap: 4px 14px; margin-top: 6px; }
.alert { margin-top: 16px; }
.notice:not(:empty) { margin-top: 16px; padding: 12px 14px; border-radius: 8px; background: #eaf1ff; }
.why { margin-top: 16px; padding: 12px 14px; border-radius: 8px; background: #fdf1f1; }
.why a { margin-left: 6px; color: var(--blue-dark); font-weight: 700; }
.columns { display: grid; grid-template-columns: minmax(0, 1fr) 320px; gap: 56px; margin-top: 36px; }
.total { margin-top: 12px; font-weight: 700; }
.total strong { font-size: 40px; line-height: 1.1; letter-spacing: -1.5px; }
.numbers { display: grid; grid-template-columns: repeat(4, 1fr); gap: 16px; margin: 28px 0 10px; padding-top: 20px; border-top: 1px solid var(--soft); }
.numbers dt { color: var(--muted); font-size: 13px; }
.numbers dd { font-size: 22px; font-weight: 700; }
.preview { margin: 14px 0 0; border: 1px solid var(--line); border-radius: 12px; overflow: hidden; }
.preview .thumb { --size: 100%; border-radius: 0; font-size: 20px; }
figcaption { padding: 14px 16px; }
figcaption p { white-space: pre-line; }
.facts { display: grid; gap: 10px; margin-top: 20px; }
.facts div { display: grid; grid-template-columns: 76px minmax(0, 1fr); }
.facts dt { color: var(--muted); }
@media (max-width: 960px) { .columns { grid-template-columns: minmax(0, 1fr); gap: 36px; } .preview { max-width: 360px; } }
@media (max-width: 480px) { .numbers { grid-template-columns: repeat(2, 1fr); } }
</style>
