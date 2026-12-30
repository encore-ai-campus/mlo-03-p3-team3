<script setup>
import { computed,ref } from 'vue'
import { display } from '../../views/admin/numbers'
// compare=false면 비교 기간 선과 열을 숨긴다(주별 추이처럼 비교 대상이 없는 차트).
const props = defineProps({ title:String, rows:{type:Array,default:()=>[]}, unit:{type:String,default:'건'}, compare:{type:Boolean,default:true} })
const active = ref(null)
const max = computed(()=>Math.max(1,...props.rows.flatMap(p=>[p.value||0,p.previous||0])))
const description = p=>p.label+' · '+display(p.value)+(p.value!=null?props.unit:'')+(props.compare?' · 비교 '+display(p.previous):'')+(p.provisional?' · 잠정':'')
</script>
<template>
  <article class="panel stack">
    <div class="line"><h2>{{ title }}</h2><slot /></div>
    <small v-if="!rows.length">이 기간의 집계가 없습니다.</small>
    <template v-else>
      <small>■ 현재 · ▧ 잠정{{ compare?' · ━ 비교 기간':'' }}</small>
      <div class="scroll">
        <div class="plot" :style="{minWidth:Math.min(rows.length*12,9000)+'px'}">
          <button v-for="(p,i) in rows" :key="p.label" :aria-label="description(p)"
            @mouseenter="active=p" @focus="active=p" @click="active=p">
            <i :class="{pending:p.provisional}" :style="{height:100*(p.value||0)/max+'%'}"></i>
            <b v-if="p.previous!=null" :style="{bottom:100*p.previous/max+'%'}"></b>
            <span v-if="i%Math.max(1,Math.ceil(Math.min(rows.length,32)/6))===0">{{ p.label.slice(5) }}</span>
          </button>
        </div>
      </div>
      <small aria-live="polite">{{ active && rows.includes(active)?description(active):'막대를 선택해 상세 수치를 확인하세요.' }}</small>
      <details><summary>수치 표 보기</summary>
        <div class="scroll"><table><thead><tr><th>한국 시간</th><th class="number">현재</th><th v-if="compare" class="number">비교</th></tr></thead>
          <tbody><tr v-for="p in rows" :key="p.label"><td>{{ p.label }}</td>
            <td class="number">{{ display(p.value) }} {{ p.provisional?'잠정':'' }}</td><td v-if="compare" class="number">{{ display(p.previous) }}</td>
          </tr></tbody>
        </table></div>
      </details>
    </template>
  </article>
</template>
<style scoped>
.plot {display:flex;height:194px;gap:3px;margin:12px 36px 32px 32px;border-bottom:1px solid var(--line);background:repeating-linear-gradient(#edf0f5 0 1px,transparent 1px 25%)}
.plot button {border:0;border-radius:0;padding:0;position:relative;flex:1;display:flex;justify-content:center;align-items:end;background:transparent}
.plot button:is(:hover,:focus){background:#fff5d8}
i {background:var(--accent);width:95%;max-width:52px;border-radius:4px 4px 0 0}
.pending {background:repeating-linear-gradient(-45deg,#5994ff 0 3px,#ecf3ff 3px 6px)}
b {height:2px;position:absolute;background:#50596b;width:90%;max-width:54px}
span {position:absolute;top:105%;font-size:11px;white-space:nowrap;color:var(--muted)}
summary {cursor:pointer;color:var(--accent)}
</style>
