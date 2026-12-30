<script setup>
import { computed, ref, watch } from 'vue'
import { dashboard } from '../api'
import { changeText, dayText, daysLeft, wonText } from '../campaign'
import AdThumb from '../components/AdThumb.vue'
import ServedChart from '../components/ServedChart.vue'

const props = defineProps({ items: { type: Array, required: true } })
const emit = defineEmits(['expired'])
const days = ref(30)
const data = ref(null)
const loading = ref(false)
const error = ref('')
let latest = 0

async function load() {
  const request = ++latest
  loading.value = true
  error.value = ''
  try {
    const result = await dashboard(days.value)
    if (request === latest) data.value = result
  } catch (err) {
    if (err.status === 401) emit('expired')
    else if (request === latest) error.value = err.message
  } finally {
    if (request === latest) loading.value = false
  }
}
watch(days, load, { immediate: true })

const count = state => props.items.filter(item => item.state === state).length
const todos = computed(() => [
  { key: 'rejected', title: n => `광고 ${n}개가 승인되지 않았어요`, text: '이유를 확인하고 문구를 고쳐 다시 내세요.', action: '이유 보기' },
  { key: 'suspended', title: n => `광고 ${n}개를 운영팀이 중단했어요`, text: '중단한 이유를 확인하세요.', action: '이유 보기' },
  { key: 'exhausted', title: n => `광고 ${n}개의 예산이나 잔액이 떨어졌어요`, text: '예산을 늘리거나 운영팀에 잔액을 요청하세요.', action: '보기' },
  { key: 'preparing', title: n => `광고 ${n}개를 아직 심사에 내지 않았어요`, text: '심사를 요청해야 광고가 나가요.', action: '심사 요청' },
  { key: 'in_review', title: n => `광고 ${n}개를 검토하고 있어요`, text: '승인되면 시작하는 날부터 바로 나가요.', action: '보기' },
].map(todo => ({ ...todo, count: count(todo.key) })).filter(todo => todo.count))
const running = computed(() => props.items.filter(item => item.state === 'active').slice(0, 3))
const results = computed(() => [
  ['화면에서 본 횟수', data.value.results?.viewable],
  ['본 사람', data.value.results?.reach],
  ['클릭', data.value.results?.clicks],
])
</script>
<template>
  <section>
    <header>
      <div>
        <h1>지난 {{ days }}일</h1>
        <p v-if="data" class="sub num">{{ dayText(data.daily[0].date) }}부터 {{ dayText(data.daily.at(-1).date) }}까지</p>
      </div>
      <div class="period" role="group" aria-label="기간">
        <button v-for="n in [7, 30, 90]" :key="n" :aria-pressed="days === n" @click="days = n">{{ n }}일</button>
      </div>
    </header>

    <div v-if="error" class="alert retry" role="alert">{{ error }} <button class="btn line" @click="load">다시 시도</button></div>
    <div v-if="!data && loading" class="skeleton wait" role="status" aria-label="성과를 불러오는 중"></div>
    <div v-else-if="data" class="numbers" :class="{ stale: loading }">
      <div class="main">
        <p class="total"><strong class="num">{{ data.served.toLocaleString('ko-KR') }}</strong> 번 내보냈어요</p>
        <p class="sub change">{{ changeText(data.served, data.previous_served) || '피드에 광고가 실린 횟수예요.' }}</p>
        <ServedChart v-if="data.served" :daily="data.daily" />
        <p v-else class="none">이 기간에 내보낸 광고가 없어요.</p>
      </div>
      <div class="side">
        <dl>
          <div><dt>쓴 광고비</dt><dd class="num">{{ wonText(data.spend) }}</dd></div>
          <div><dt><a href="#/billing">남은 잔액</a></dt><dd class="num">{{ wonText(data.balance) }}</dd></div>
          <div v-for="[label, value] in results" :key="label">
            <dt>{{ label }}</dt>
            <dd class="num">{{ value === undefined ? '-' : value.toLocaleString('ko-KR') }}</dd>
          </div>
        </dl>
        <p v-if="data.aggregation === 'unavailable'" class="alert">노출과 클릭을 조회하지 못했어요.</p>
        <p v-else-if="!data.results" class="sub">본 횟수와 클릭은 집계가 끝나면 채워져요.</p>
        <p v-else class="sub">실제 회원과 가상 회원을 구분하지 않은 집계입니다.</p>
      </div>
    </div>

    <div v-if="items.length" class="cards">
      <section class="box">
        <h2>확인할 일</h2>
        <ul v-if="todos.length">
          <li v-for="todo in todos" :key="todo.key">
            <a :href="'#/ads/' + todo.key">
              <span><strong>{{ todo.title(todo.count) }}</strong><small>{{ todo.text }}</small></span>
              <b>{{ todo.action }}</b>
            </a>
          </li>
        </ul>
        <p v-else class="sub none">지금 확인할 일이 없어요.</p>
      </section>
      <section class="box">
        <h2>지금 홍보 중</h2>
        <ul v-if="running.length">
          <li v-for="item in running" :key="item.id">
            <a :href="'#/ads/' + item.id">
              <AdThumb :src="item.image_url || ''" :name="item.name" />
              <span><strong>{{ item.name }}</strong><small class="num">{{ daysLeft(item.ends_at) }}일 남음, {{ item.served.toLocaleString('ko-KR') }}번 내보냄</small></span>
            </a>
          </li>
        </ul>
        <p v-else class="sub none">진행 중인 광고가 없어요.</p>
      </section>
    </div>
    <div v-else class="first">
      <div><h2>첫 광고를 만들어 보세요</h2><p class="sub">사진과 문구, 예산을 정해 심사를 요청하면 돼요.</p></div>
      <a class="btn line" href="#/ads/new">새 광고 만들기</a>
    </div>
  </section>
</template>
<style scoped>
header { display: flex; justify-content: space-between; align-items: flex-end; gap: 16px; flex-wrap: wrap; margin-bottom: 28px; }
.period { display: flex; gap: 4px; padding: 4px; border-radius: 10px; background: var(--soft); }
.period button { min-height: 36px; padding: 0 16px; border-radius: 7px; font-weight: 500; }
.period [aria-pressed=true] { background: white; font-weight: 700; }
.retry { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-bottom: 20px; }
.retry .btn { color: black; }
.wait { height: 330px; margin-bottom: 40px; }
.numbers { display: grid; grid-template-columns: minmax(0, 1fr) 300px; gap: 48px; margin-bottom: 40px; transition: opacity .15s ease; }
.stale { opacity: .5; }
.total { font-size: 16px; font-weight: 700; }
.total strong { font-size: 52px; line-height: 1; letter-spacing: -2px; }
.change { min-height: 21px; margin-top: 6px; }
.side { align-self: end; }
dl > div { display: flex; justify-content: space-between; align-items: baseline; padding: 16px 0; border-bottom: 1px solid var(--soft); font-size: 15px; }
dd { font-size: 24px; font-weight: 700; }
.side .sub { margin-top: 12px; font-size: 13px; }
.cards { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 24px; }
dt a { text-decoration: underline; text-underline-offset: 3px; }
.box { padding: 20px 12px 12px; }
.box h2, .box .none { padding: 0 12px 8px; }
.none { padding: 12px 0; color: var(--muted); }
li a { display: flex; align-items: center; gap: 14px; min-height: 64px; padding: 10px 12px; border-radius: 10px; }
li a:hover { background: #f5f5f5; }
li span:not(.thumb) { flex: 1; min-width: 0; }
li strong { display: block; }
li small { color: var(--muted); font-size: 13px; }
li b { color: var(--blue-dark); font-size: 13px; white-space: nowrap; }
.first { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; padding: 24px; border-radius: 12px; background: #f5f5f5; }
@media (max-width: 960px) {
  .numbers, .cards { grid-template-columns: minmax(0, 1fr); gap: 24px; }
  .side { align-self: auto; }
}
</style>
