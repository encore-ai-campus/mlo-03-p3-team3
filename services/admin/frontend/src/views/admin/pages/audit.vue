<script setup>
defineOptions({name:'AdminAudit'})
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import { AUDIT, changes, named } from '../audit'
import { label, when } from '../format'

const columns = {created_at:'처리 시각',actor:'담당자',action:'조치',target_type:'대상',target_id:'번호'}
const actions = ['review','reveal','hide','restore','dismiss','suspend','unsuspend','warn','appeal','policy','scan','role','keyword.review','creator.review',
  'ad.create','ad.update','ad.review','ad.submit','ad.pause','ad.resume','ad.end','ad.suspend','ad.restore','ad.credit','ad.reversal']
const plain = value => value!==null && typeof value==='object' && !value.rule_code && !('created' in value)
const matrix=[
  ['운영 개요','안전','통계','전체'],['집계 통계·CSV','불가','가능','가능'],
  ['신고·탐지와 계정 조치','가능','불가','가능'],['개인 검색·비공개 채팅 열람','불가','불가','불가'],
  ['검색어 심사','가능','불가','가능'],['계정 성장 조회','가능','가능','가능'],['보상 후보 심사','가능','불가','가능'],
  ['탐지 정책·역할 변경','불가','불가','가능'],['감사 기록','본인','불가','전체'],
]
function state(value){
  if(value==null) return '—'
  if(typeof value!=='object') return label(value)
  if(value.rule_code) return value.rule_code+' v'+value.version+' · '+(value.active?'활성':'비활성')
  if('created' in value) return '생성 '+value.created+'건'
  return '—'
}
</script>

<template>
  <section class="stack">
  <details class="panel roles">
    <summary>역할별 권한</summary>
    <div class="scroll"><table>
      <thead><tr><th>권한</th><th>운영자</th><th>분석가</th><th>관리자</th></tr></thead>
      <tbody><tr v-for="row in matrix" :key="row[0]"><td v-for="(v,i) in row" :key="i">
        <span :class="{'tag ok':v==='가능'||v==='전체',muted:v==='불가'}">{{ v }}</span>
      </td></tr></tbody>
    </table></div>
    <small>인프라 모니터링 권한은 Grafana에서 관리합니다. 운영 기록은 수정하거나 삭제할 수 없습니다.</small>
  </details>
  <DirectoryView v-slot="{item}" path="audit" title="운영 기록" :columns="columns" filter="action"
    :statuses="actions" placeholder="담당자 아이디 검색" query-field="actor" :labels="AUDIT" inline>
    <h3>{{ named(item.action) }} · {{ named(item.target_type) }} #{{ item.target_id }}</h3>
    <p class="muted">@{{ item.actor }} · {{ when(item.created_at) }}</p>
    <dl v-if="plain(item.after_state)" class="changes">
      <div v-for="[name,before,after] in changes(item.before_state,item.after_state)" :key="name">
        <dt>{{ name }}</dt><dd><template v-if="before!==null">{{ before }} → </template>{{ after }}</dd>
      </div>
    </dl>
    <p v-else>{{ state(item.before_state) }} → {{ state(item.after_state) }}</p>
    <p>{{ item.reason }}</p>
    <small class="muted">요청 ID {{ item.request_id }}</small>
  </DirectoryView>
  </section>
</template>
<style scoped>
.roles summary {cursor:pointer;font-size:17px;font-weight:700}
.roles[open] summary {margin-bottom:14px}
.roles small {display:block;margin-top:12px}
.changes {display:grid;gap:8px;margin:0}
.changes div {display:grid;grid-template-columns:104px minmax(0,1fr);gap:12px}
dt {color:var(--muted)}
dd {margin:0}
</style>
