<script setup>
import { computed, ref } from 'vue'
import { axisLabel, axisMax, display } from '../../views/admin/numbers'
const props = defineProps({ title:String, rows:{type:Array,default:()=>[]}, unit:{type:String,default:'건'}, pending:{type:String,default:'집계 중'}, empty:String })
const active = ref(null)
const compared = computed(() => props.rows.some(p => p.previous != null))
const waiting = computed(() => props.rows.some(p => p.provisional))
const max = computed(() => axisMax(Math.max(0, ...props.rows.flatMap(p => [p.value || 0, p.previous || 0]))))
const total = computed(() => props.rows.reduce((sum, p) => sum + (p.value || 0), 0))
// 직전 기간 막대만 그려져 있으면 '기록 없음' 문구가 막대와 겹치므로 아무 막대도 없을 때만 보여 준다.
const blank = computed(() => !props.rows.some(p => p.value || p.previous))
// 막대가 몇 개 없으면 날짜를 모두 막대 가운데에 적는다.
const few = computed(() => props.rows.length <= 10)
const ticks = computed(() => {
  const step = Math.max(1, few.value ? 1 : Math.ceil(props.rows.length / 6))
  let before = ''
  return props.rows.map((p, i) => {
    // 끝에 붙은 눈금은 글자가 잘리므로 그리지 않는다.
    if (i % step || (i && props.rows.length - i < step / 2)) return ''
    const text = axisLabel(p.label, before)
    before = p.label
    return text
  })
})
const picked = computed(() => props.rows.find(p => p.label === active.value))
const description = p => axisLabel(p.label) + ' ' + display(p.value) + props.unit +
  (p.previous != null ? ', 직전 기간 ' + display(p.previous) + props.unit : '') + (p.provisional ? ', ' + props.pending : '')
const high = value => ({ height: 100 * value / max.value + '%' })
</script>
<template>
  <article class="panel stack chart">
    <div class="line"><h2>{{ title }}</h2><slot /></div>
    <p v-if="!rows.length" class="muted">이 기간의 집계가 없습니다.</p>
    <template v-else>
      <div class="line guide">
        <div class="legend">
          <span v-if="compared || waiting"><i class="now"></i>{{ compared ? '현재' : '집계 완료' }}</span>
          <span v-if="compared"><i class="before"></i>직전 기간</span>
          <span v-if="waiting"><i class="now pending"></i>{{ pending }}</span>
        </div>
        <small aria-live="polite">{{ picked ? description(picked) : '합계 ' + display(total) + unit }}</small>
      </div>
      <div class="scroll"><div class="frame" :style="{ minWidth: Math.min(rows.length * 10, 9000) + 'px' }">
        <div class="plot" :class="{ few, dense: rows.length > 40 }" @mouseleave="active = null">
          <button v-for="(p, i) in rows" :key="p.label" type="button" :aria-label="description(p)" :class="{ picked: active === p.label }"
            @mouseenter="active = p.label" @focus="active = p.label" @click="active = p.label">
            <i v-if="p.previous" class="before" :style="high(p.previous)"></i>
            <i v-else-if="compared"></i>
            <i v-if="p.value" class="now" :class="{ pending: p.provisional }" :style="high(p.value)"></i>
            <i v-else-if="compared"></i>
            <span v-if="ticks[i]">{{ ticks[i] }}</span>
          </button>
          <p v-if="empty && blank" class="none"><span class="note">{{ empty }}</span></p>
        </div>
        <div class="scale" aria-hidden="true"><span>{{ display(max) }}</span><span>{{ display(max / 2) }}</span><span>0</span></div>
      </div></div>
      <details><summary>수치 표 보기</summary>
        <div class="scroll"><table><thead><tr><th>한국 시간</th><th class="number">현재</th><th v-if="compared" class="number">직전 기간</th></tr></thead>
          <tbody><tr v-for="p in rows" :key="p.label"><td>{{ p.label }}</td>
            <td class="number">{{ display(p.value) }} {{ p.provisional ? pending : '' }}</td><td v-if="compared" class="number">{{ display(p.previous) }}</td>
          </tr></tbody>
        </table></div>
      </details>
    </template>
  </article>
</template>
<style scoped>
.chart {--now:var(--accent);--before:#8590a0}
.guide {min-height:22px}
.legend {display:flex;flex-wrap:wrap;gap:16px;font-size:13px;color:#434954}
.legend span {display:inline-flex;align-items:center;gap:7px}
.legend i {width:10px;height:10px;border-radius:3px}
.now {background:var(--now)}
.before {background:var(--before)}
.pending {background:repeating-linear-gradient(-45deg,var(--now) 0 3px,#bcd3ff 3px 6px)}
.frame {display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px;padding:8px 0 28px}
.plot {position:relative;display:flex;height:200px;border-bottom:1px solid #cfd6e0;
  background:linear-gradient(#e9edf2 0 0) 0 0/100% 1px no-repeat,linear-gradient(#e9edf2 0 0) 0 50%/100% 1px no-repeat}
.plot button {position:relative;flex:1;min-width:0;display:flex;justify-content:center;align-items:flex-end;gap:2px;padding:0 1px;border:0;border-radius:4px 4px 0 0;background:transparent}
.plot button:is(:hover,.picked) {background:#eaf1ff}
.plot button:focus-visible {outline-offset:-2px}
.plot i {flex:1;max-width:16px;border-radius:4px 4px 0 0}
.plot button span {position:absolute;left:0;top:calc(100% + 8px);font-size:12px;line-height:1.4;font-weight:400;white-space:nowrap;color:var(--muted)}
.plot :is(.now,.before) {min-height:3px}
.dense button {gap:1px}
.few i {max-width:32px}
.few button span {left:50%;transform:translateX(-50%)}
.scale {display:flex;flex-direction:column;justify-content:space-between;margin:-8px 0;font-size:12px;line-height:16px;height:216px;text-align:right;color:var(--muted)}
.none {position:absolute;inset:0;display:grid;place-items:center;color:var(--muted);font-size:13px;pointer-events:none}
.note {padding:4px 12px;background:white}
summary {cursor:pointer;color:var(--accent);font-size:13px}
</style>
