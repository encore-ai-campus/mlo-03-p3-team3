<script setup>
import { computed, ref } from 'vue'
import { chart, dayText } from '../campaign'

const props = defineProps({ daily: { type: Array, required: true } })
const data = computed(() => chart(props.daily))
const line = computed(() => data.value.points.map((p, i) => `${i ? 'L' : 'M'}${p.x} ${p.y}`).join(' '))
const active = ref(null)
const point = computed(() => data.value.points[active.value ?? data.value.points.length - 1])
const peak = computed(() => props.daily.reduce((best, day) => day.served > best.served ? day : best))
const label = computed(() => `하루에 내보낸 횟수. ${dayText(props.daily[0].date)}부터 ${dayText(props.daily.at(-1).date)}까지이고 `
  + `가장 많은 날은 ${dayText(peak.value.date)} ${peak.value.served.toLocaleString('ko-KR')}번입니다. 좌우 화살표로 날짜를 옮길 수 있습니다.`)

function move(event) {
  const box = event.currentTarget.getBoundingClientRect()
  const ratio = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width))
  active.value = Math.round(ratio * (props.daily.length - 1))
}
function step(delta) {
  const last = props.daily.length - 1
  active.value = Math.min(last, Math.max(0, (active.value ?? last) + delta))
}
</script>
<template>
  <figure>
    <div
      class="plot" role="img" tabindex="0" :aria-label="label"
      @pointermove="move" @pointerleave="active = null" @blur="active = null"
      @keydown.left.prevent="step(-1)" @keydown.right.prevent="step(1)">
      <span class="tick num">{{ data.top.toLocaleString('ko-KR') }}</span>
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        <path d="M0 0H100" class="grid" />
        <path d="M0 100H100" class="grid" />
        <path :d="`${line} L100 100 L0 100Z`" class="area" />
        <path :d="line" class="line" />
      </svg>
      <i v-if="active !== null" class="hair" :style="{ left: point.x + '%' }"></i>
      <i class="dot" :style="{ left: point.x + '%', top: point.y + '%' }"></i>
      <div v-if="active !== null" class="tip num" :class="{ flip: point.x > 60 }" :style="{ left: point.x + '%' }" aria-live="polite">
        <strong>{{ point.served.toLocaleString('ko-KR') }}번</strong><span>{{ dayText(point.date) }}</span>
      </div>
    </div>
    <figcaption class="num"><span>{{ dayText(daily[0].date) }}</span><span>{{ dayText(daily.at(-1).date) }}</span></figcaption>
    <details>
      <summary>표로 보기</summary>
      <div class="scroll">
        <table>
          <thead><tr><th scope="col">날짜</th><th scope="col">내보낸 횟수</th></tr></thead>
          <tbody><tr v-for="day in [...daily].reverse()" :key="day.date"><td>{{ dayText(day.date) }}</td><td class="num">{{ day.served.toLocaleString('ko-KR') }}</td></tr></tbody>
        </table>
      </div>
    </details>
  </figure>
</template>
<style scoped>
figure { margin: 28px 0 0; }
.plot { position: relative; height: 180px; touch-action: pan-y; cursor: crosshair; }
svg { width: 100%; height: 100%; overflow: visible; display: block; }
path { vector-effect: non-scaling-stroke; fill: none; }
.grid { stroke: #e6e6e6; }
.line { stroke: var(--blue); stroke-width: 2; stroke-linejoin: round; stroke-linecap: round; }
.area { fill: var(--blue); opacity: .08; }
.tick { position: absolute; bottom: calc(100% + 2px); left: 0; font-size: 12px; color: var(--muted); }
.hair { position: absolute; inset: 0 auto; width: 1px; background: #a8a8a8; }
.dot { position: absolute; width: 12px; height: 12px; translate: -50% -50%; border-radius: 50%; background: var(--blue); border: 2px solid white; }
.tip { position: absolute; top: 8px; margin-left: 12px; padding: 8px 12px; display: grid; border-radius: 8px; background: white; border: 1px solid var(--line); box-shadow: 0 4px 14px rgb(0 0 0 / .1); white-space: nowrap; pointer-events: none; }
.tip span { color: var(--muted); font-size: 12px; }
.flip { translate: calc(-100% - 24px); }
figcaption { display: flex; justify-content: space-between; margin-top: 8px; font-size: 12px; color: var(--muted); }
details { margin-top: 8px; font-size: 13px; }
summary { width: fit-content; min-height: 32px; display: flex; align-items: center; color: var(--blue-dark); font-weight: 700; cursor: pointer; }
.scroll { max-height: 240px; overflow: auto; border: 1px solid var(--line); border-radius: 8px; }
table { width: 100%; border-collapse: collapse; }
th, td { padding: 8px 14px; text-align: left; border-bottom: 1px solid var(--soft); }
th:last-child, td:last-child { text-align: right; }
</style>
