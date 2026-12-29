<script setup>
import { computed, ref } from 'vue'
import { useResource } from '../../api/admin/resource'
import RequestStatus from './RequestStatus.vue'
const days = ref(7)
const path = () => 'admin/stats/' + props.metric + '?days=' + days.value
const props = defineProps({metric:{type:String,required:true}, title:{type:String,required:true}})
const {data,busy,error,reload} = useResource(path)
const series = computed(() => data.value?.series || [])
const total = computed(() => series.value.reduce((sum, item) => sum + item.value, 0))
const max = computed(() => Math.max(1, ...series.value.map(point => point.value)))
</script>
<template>
  <article class="panel stack">
    <div class="line">
      <h2>{{ title }}</h2>
      <select v-model.number="days" :aria-label="title+' 기간'">
        <option v-for="n in [7, 14, 30]" :key="n" :value="n">최근 {{ n }}일</option>
      </select>
    </div>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <template v-if="data">
      <div class="line"><strong>합계 {{ total.toLocaleString('ko-KR') }}</strong><small>오늘 포함 · 한국 시간</small></div>
      <div class="plot" :class="metric" :aria-label="title" role="group">
        <div v-for="(point,i) in series" :key="point.day" tabindex="0"
          :aria-label="point.day + ' ' + point.value" :data-value="point.day.slice(5) + ' · ' + point.value">
          <i :style="{height:(100*point.value / max)+'%'}"></i>
          <span v-if="i % Math.ceil(days/7) === 0">{{ point.day.slice(5).replace('-','/') }}</span>
        </div>
      </div>
      <details><summary>일자별 수치</summary>
        <table><tbody><tr v-for="p in series" :key="p.day"><th>{{ p.day }}</th><td class="number">{{ p.value }}</td></tr></tbody></table>
      </details>
    </template>
  </article>
</template>
<style scoped>
.plot {display:flex;gap:2%;height:160px;margin:18px 8px 16px;background:repeating-linear-gradient(#edf0f5 0 1px,transparent 1px 25%);border-bottom:1px solid #d6deef}
.plot div {position:relative;flex:1;display:flex;align-items:flex-end;justify-content:center}
.plot i {background:#5682f4;border-radius:5px 5px 0 0;width:85%;max-width:36px}
.posts i {background:#25ac9f}
.plot span {position:absolute;top:105%;font-size:11px;color:#596987;white-space:nowrap}
.plot div:is(:hover,:focus)::before {content:attr(data-value);position:absolute;top:-24px;white-space:nowrap;font-size:12px;line-height:22px;border-radius:6px;padding:0 6px;background:#16233b;color:white;z-index:1}
.plot div:first-child::before{left:0}.plot div:last-child::before{right:0}
summary {cursor:pointer;color:#475e78;font-size:13px}
</style>
