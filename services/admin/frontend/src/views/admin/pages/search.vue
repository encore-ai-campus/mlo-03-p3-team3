<script setup>
import SearchWarning from "../../../components/admin/SearchWarning.vue"
defineOptions({name:"ConsoleKeywords"})
import RequestStatus from "../../../components/admin/RequestStatus.vue"
import {useReport} from "../../../api/admin/reports"
import MetricCards from "../../../components/admin/MetricCards.vue"
import {display} from "../numbers"
import {computed,ref} from 'vue'
const {data,busy,error,reload}=useReport("keywords")
const tab=ref('인기')
const chosen=ref('')
const items=computed(()=>{
  const rows=data.value?.items||[]
  if(tab.value==='급상승')return rows.filter(x=>x.rising).sort((a,b)=>b.growth-a.growth)
  return tab.value==='신규'?rows.filter(x=>x.before===0):rows
})
const selected=computed(()=>items.value.find(x=>x.word===chosen.value)||items.value[0])
</script>
<template>
  <RequestStatus :busy="busy" :error="error" @retry="reload" />
  <section v-if="data" class="stack">
    <SearchWarning :report="data" />
    <MetricCards :items="[{name:'공개 검색어',value:data.available?data.items.length:null,hint:'상위 100개 이내'},
      {name:'급상승',value:data.available?data.items.filter(x=>x.rising).length:null},
      {name:'신규',value:data.available?data.items.filter(x=>x.before===0).length:null},
      {name:'무결과 50% 이상',value:data.available?data.items.filter(x=>x.zero_rate>=50).length:null}]" />
    <article class="panel stack">
      <div class="line"><h2>검색어 순위</h2><div class="tools">
        <button v-for="t in ['인기','급상승','신규']" :key="t" :aria-pressed="tab===t"
          :class="{primary:tab===t}" @click="tab=t">{{ t }}</button></div></div>
      <p v-if="!items.length" class="muted">{{ data.available?'표시 조건을 충족한 키워드가 없습니다.':'아직 집계된 공개 검색어가 없습니다.' }}</p>
      <div v-else class="scroll"><table>
        <thead><tr><th>검색어</th><th class="number">비교 → 현재</th><th class="number">증가율</th><th class="number">무결과율</th><th class="number">클릭</th></tr></thead>
        <tbody><tr v-for="row in items" :key="row.word">
          <td><button :class="{primary:selected.word===row.word}" :aria-pressed="selected.word===row.word" @click="chosen=row.word">{{ row.word }}</button></td>
          <td class="number">{{ display(row.before) }} → {{ display(row.volume) }}</td><td class="number">{{ row.before===0?'신규':row.growth==null?'—':display(row.growth)+'%' }}</td>
          <td class="number">{{ row.zero_rate }}%</td><td class="number">{{ display(row.clicks) }}</td>
        </tr></tbody>
      </table></div>
      <small>승인된 검색어 중 한 시간에 고유 검색자가 5명 이상인 항목만 표시합니다.</small>
    </article>
    <article v-if="selected" class="panel stack">
      <h2>검색 품질 · {{ selected.word }}</h2>
      <div v-for="[name,n] in [['검색',selected.volume],['결과 있음',selected.volume-selected.empty],['무결과',selected.empty]]" :key="name" class="bar">
        <span>{{ name }}</span><progress :value="n" :max="selected.volume" :aria-label="name"></progress><b>{{ display(n) }}건</b>
      </div>
    </article>
  </section>
</template>
<style scoped>
.bar {display:grid;grid-template-columns:80px minmax(0,1fr) 90px;align-items:center;gap:12px}
.bar b {text-align:right}
progress {width:100%;accent-color:var(--accent)}
</style>
