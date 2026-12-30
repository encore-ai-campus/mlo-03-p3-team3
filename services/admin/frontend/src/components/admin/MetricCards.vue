<script setup>
import { display,delta } from '../../views/admin/numbers'
defineProps({items:{type:Array,required:true}})
</script>
<template>
  <div class="metrics">
    <component :is="item.href?'a':'article'" v-for="item in items" :key="item.name" class="panel"
      :href="item.href" :class="{critical:item.critical}">
      <div>{{ item.name }}</div>
      <strong>{{ display(item.value) }}{{ item.value!=null ? item.unit : '' }}</strong>
      <small v-if="'previous' in item">{{ delta(item.value,item.previous) }} · 직전 기간 {{ display(item.previous) }}</small>
      <small v-else>{{ item.hint || (item.value==null?'미집계':'') }}</small>
    </component>
  </div>
</template>
<style scoped>
.metrics {display:grid;gap:18px;grid-template-columns:repeat(4,minmax(0,1fr))}
.metrics .panel {padding:18px 20px;color:#434954;font-weight:400}
.metrics a:hover {border-color:var(--accent)}
small {display:block;min-height:1.5em}
strong {display:block;color:#171b23;font-size:clamp(22px,2vw,30px);line-height:1.25;letter-spacing:-.04em;margin:5px 0;overflow-wrap:anywhere}
.critical strong {color:#c52431}
@media(max-width:1120px){.metrics{grid-template-columns:repeat(2,minmax(0,1fr))}}
@media(max-width:480px){.metrics{gap:8px}.metrics .panel{padding:11px;font-size:13px}.metrics small{font-size:11px}}
</style>
