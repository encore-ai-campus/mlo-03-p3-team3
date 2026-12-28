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
      <p v-if="!Object.keys(data.policies).length" class="muted">정책 기반 검토 결과가 없습니다.</p>
      <table v-else><thead><tr><th>규칙</th><th class="number">조치</th><th class="number">기각</th></tr></thead>
        <tbody><tr v-for="(r,key) in data.policies" :key="key"><td>{{ key }}</td><td class="number">{{ r.actioned }}</td><td class="number">{{ r.dismissed }}</td></tr></tbody>
      </table>
    </article>
  </section>
</template>
