<script setup>
import {computed} from 'vue'
const props=defineProps({rows:Array})
const DAYS='월화수목금토일'
const text=n=>n.toLocaleString('ko-KR')
const cells=computed(()=>props.rows.flatMap((row,d)=>row.map((value,hour)=>({d,hour,value}))).filter(c=>c.value!=null))
const counted=computed(()=>cells.value.length>0)
const peak=computed(()=>cells.value.reduce((a,b)=>b.value>a.value?b:a,{value:0}))
const gaps=computed(()=>props.rows.flat().some(n=>n==null))
// 옅은 파랑에서 짙은 파랑까지 한 색으로만 진하기를 바꾼다.
const LIGHT=[214,224,248], DARK=[24,58,160]
function shade(value) {
  const t=peak.value.value?value/peak.value.value:0
  return 'rgb('+LIGHT.map((c,i)=>Math.round(c+(DARK[i]-c)*t)).join(',')+')'
}
const where=(d,hour)=>DAYS[d]+'요일 '+hour+'시'
</script>
<template>
  <section class="panel stack">
    <div><h2>요일·시간대별 활동</h2>
      <small>한국 시간 · 선택한 기간에 시간대별로 가장 많았던 활동 회원 수입니다. 진할수록 많습니다.</small></div>
    <p v-if="!counted" class="muted">아직 집계된 활동이 없습니다.</p>
    <template v-else>
      <table class="heat">
        <thead><tr><th scope="col"><span class="hidden">요일</span></th>
          <th v-for="n in 24" :key="n" scope="col"><span :class="{hidden:(n-1)%3}">{{ n-1 }}<span class="hidden">시</span></span></th></tr></thead>
        <tbody><tr v-for="(row,d) in rows" :key="d"><th scope="row">{{ DAYS[d] }}</th>
          <td v-for="(value,hour) in row" :key="hour" :class="{none:value==null,left:hour<3,right:hour>20}" :style="value==null?null:{background:shade(value)}"
            :data-tip="where(d,hour)+' · '+(value==null?'미집계':text(value)+'명')">
            <span class="hidden">{{ value==null?'미집계':text(value)+'명' }}</span></td>
        </tr></tbody>
      </table>
      <p class="legend"><span>적음</span><i aria-hidden="true"></i>
        <span>많음 (최대 {{ text(peak.value) }}명, {{ DAYS[peak.d] }} {{ peak.hour }}시)</span>
        <span v-if="gaps" class="gap"><b aria-hidden="true"></b>미집계</span></p>
    </template>
  </section>
</template>
<style scoped>
.heat {table-layout:fixed;border-collapse:separate;border-spacing:4px;margin:0 -4px;width:calc(100% + 8px)}
.heat :is(th,td) {border:0;padding:0;height:auto;background:none;font-size:12px;font-weight:400;color:var(--muted)}
.heat thead th {text-align:left;padding-bottom:2px}
.heat tbody th {width:28px;text-align:left;color:#1c2025;font-size:13px}
.heat tbody tr:hover {background:none}
.heat td {height:34px;border-radius:5px}
.heat td.none {background:repeating-linear-gradient(135deg,#eef0f4 0 4px,#f7f8fa 4px 8px)}
.heat td {position:relative}
.heat td:hover {outline:2px solid #1c2025;outline-offset:1px}
/* 올린 칸 바로 위에 값을 띄운다. 양 끝 칸은 패널 밖으로 나가지 않게 한쪽으로 붙인다. */
.heat td:hover::after {content:attr(data-tip);position:absolute;z-index:1;bottom:calc(100% + 8px);left:50%;translate:-50% 0;
  padding:5px 9px;border-radius:6px;background:#1c2025;color:white;font-size:12px;font-weight:500;white-space:nowrap;
  font-variant-numeric:tabular-nums;pointer-events:none}
.heat td.left:hover::after {left:0;translate:0 0}
.heat td.right:hover::after {left:auto;right:0;translate:0 0}
.hidden {position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
.legend {display:flex;align-items:center;gap:10px;font-size:13px;color:var(--muted)}
.legend i {width:190px;height:12px;border-radius:6px;background:linear-gradient(90deg,rgb(214,224,248),rgb(24,58,160))}
.legend .gap {display:inline-flex;align-items:center;gap:6px;margin-left:12px}
.legend b {width:14px;height:14px;border-radius:4px;background:repeating-linear-gradient(135deg,#eef0f4 0 4px,#f7f8fa 4px 8px)}
</style>
