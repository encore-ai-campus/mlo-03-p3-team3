<script setup>
import DirectoryView from '../../../components/admin/DirectoryView.vue'
import AppealDecision from '../../../components/admin/AppealDecision.vue'
import {useResource} from '../../../api/admin/resource'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
defineOptions({name:'ConsoleAppeals'})
const {data,error,busy,reload}=useResource(()=>'admin/quality')
const columns={id:'번호',target_type:'대상',action:'원조치',status:'상태',created_at:'신청일'}
</script>
<template>
  <section class="stack">
    <DirectoryView v-slot="{item,changed}" title="이의제기" path="appeals" :columns="columns" inline
      :statuses="['received','in_review','upheld','reversed']">
      <AppealDecision :key="item.id" :item="item" @done="changed" />
    </DirectoryView>
    <RequestStatus :error="error" :busy="busy" @retry="reload" />
    <article v-if="data" class="panel stack"><h2>정책별 검토 결과 · 최근 7일</h2>
      <small v-if="data.through">{{ data.through }}까지 탐지된 사건 · 이의제기 판정 반영</small>
      <small v-else>전일 집계 전 · 최근 7일에 처리된 사건 기준</small>
      <p v-if="!Object.keys(data.policies).length" class="muted">정책 기반 검토 결과가 없습니다.</p>
      <table v-else><thead><tr><th>규칙</th><template v-if="data.through"><th class="number">적중</th><th class="number">사건</th></template>
        <th class="number">{{ data.through ? '확정' : '조치' }}</th>
        <th class="number">{{ data.through ? '오탐' : '기각' }}</th></tr></thead>
        <tbody><tr v-for="(r,key) in data.policies" :key="key"><td>{{ key }}</td>
          <template v-if="data.through"><td class="number">{{ r.hits }}</td><td class="number">{{ r.incidents }}</td></template>
          <td class="number">{{ r.actioned }}</td><td class="number">{{ r.dismissed }}</td></tr></tbody>
      </table>
    </article>
  </section>
</template>
