<script setup>
import {computed} from 'vue'
import {useResource} from '../../api/admin/resource'
import {refreshVersion, searchQuery} from '../../api/admin/filters'
import RequestStatus from './RequestStatus.vue'

const props = defineProps({items:{type:Array,required:true}})
const chosen = defineModel({type:Array,required:true})
// 자동 새로고침 때 선택을 유지하되 해당 기간에 승인·표본 기준을 통과한 단어만 요청한다.
const selected = computed(() => {
  const keys = props.items.map(item => item.keyword_id)
  const keep = chosen.value.filter(id => keys.includes(id))
  return keep.length ? keep : keys.slice(0,2)
})
function choose(index,value){
  const ids = [...selected.value]
  ids[index] = value
  chosen.value = ids.filter(Boolean)
}
function interestPath() {
  if(!searchQuery.value || !selected.value.length) return ''
  const params = new URLSearchParams(searchQuery.value)
  for (const id of selected.value) params.append('keyword_id',id)
  return 'admin/keywords/interest?'+params
}
// 같은 정각 구간에서도 늦게 도착한 검색과 확정 집계를 반영한다.
const {data,busy,error,reload} = useResource(interestPath,refreshVersion,undefined,interestPath)
const states = {missing:'비교 불가', empty:'분모 없음', protected:'소수 보호'}
</script>
<template>
  <article class="panel stack">
    <div class="line"><h2>검색 관심도</h2><small>한국 시간 · 지수 / 검색 비중</small></div>
    <div class="choices">
      <label v-for="(_,i) in items.slice(0,3)" :key="i">
        검색어 {{ i+1 }}
        <select :value="selected[i] || ''" @change="choose(i,Number($event.target.value))">
          <option v-if="i" value="">선택 안 함</option>
          <option v-for="row in items" :key="row.keyword_id" :value="row.keyword_id"
            :disabled="selected.includes(row.keyword_id) && selected[i]!==row.keyword_id">
            {{ row.word }}
          </option>
        </select>
      </label>
    </div>
    <small>같은 시간대 전체 순위용 검색 중 각 단어의 비중을 구합니다.
      선택한 검색어와 두 기간을 통틀어 가장 높은 비중이 지수 100입니다.</small>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <div v-if="data" class="scroll">
      <table>
        <thead><tr><th scope="col">구간</th><th v-for="word in data.terms" :key="word" scope="col">{{ word }}</th></tr></thead>
        <tbody>
          <tr v-for="point in data.points" :key="point.period+point.label">
            <th scope="row"><small>{{ point.period==='previous'?'비교':'현재' }}</small> {{ point.label }}</th>
            <td v-for="(value,i) in point.values" :key="i" :data-word="data.terms[i]">
              <small v-if="value.index==null">{{ states[value.state] }}</small>
              <template v-else>
                <progress :value="value.index" max="100" :aria-label="data.terms[i]+' 관심도'"></progress>
                <b>{{ value.index }}</b> / {{ value.share }}%
                <small v-if="value.state==='provisional'">잠정</small>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </article>
</template>
<style scoped>
.choices{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(13rem,100%),1fr));gap:12px}
label{display:grid;gap:4px;min-width:0}
select{width:100%;min-width:0}
.scroll{max-height:23rem;overflow:auto;container-type:inline-size}
thead th{position:sticky;top:0;overflow-wrap:anywhere;white-space:normal}
td,thead th:not(:first-child){min-width:9rem;max-width:16rem}
progress{display:block;width:100%;height:.65rem;accent-color:var(--accent)}
td small{color:var(--muted)}
@container(max-width:620px){
  thead{position:absolute;clip-path:inset(50%);width:1px;height:1px;overflow:hidden}
  table,tbody,tr{display:block}
  .ops tbody th,.ops td{display:block;height:auto;padding:8px 10px;white-space:normal}
  .ops td{min-width:0;max-width:none}
  td::before{content:attr(data-word);display:block;overflow-wrap:anywhere;font-weight:600}
  progress{margin:4px 0}
}
</style>
