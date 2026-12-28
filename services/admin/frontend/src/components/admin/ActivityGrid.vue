<script setup>
import {computed} from 'vue'
const props=defineProps({rows:Array})
const max=computed(()=>Math.max(1,...props.rows.flat().filter(n=>n!=null)))
</script>
<template>
  <section class="panel stack">
    <h2>요일·시간대별 활동</h2>
    <small>한국 시간 · 시간대별 최대 활동자 수 · 회색은 미집계</small>
    <div class="scroll"><table class="heat">
      <thead><tr><th>요일</th><th v-for="n in 24" :key="n">{{ n-1 }}</th></tr></thead>
      <tbody><tr v-for="(row,i) in rows" :key="i"><th>{{ '월화수목금토일'[i] }}</th>
        <td v-for="(v,h) in row" :key="h" :style="v==null?{}:{background:'rgba(0,87,229,'+(.1+.9*v/max)+')',color:v/max>.62?'white':'#101d3c'}">{{ v??'–' }}</td>
      </tr></tbody>
    </table></div>
  </section>
</template>
<style scoped>
.heat {border-collapse:separate;border-spacing:3px;font-size:11px}
.heat :is(th,td) {min-width:28px;border:0;border-radius:4px;text-align:center;height:auto;padding:7px 3px;background:#f1f3f6}
</style>
