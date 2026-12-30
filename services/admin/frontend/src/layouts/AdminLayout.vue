<script setup>
import { computed,provide,defineAsyncComponent,onUnmounted,ref,watch } from 'vue'
import { sections,groups,permitted,sectionFor,hiddenUnlessPermitted,withDevSections } from '../views/admin/sections'
import { mocked } from '../api/admin/creators'
import '../assets/admin.css'
import {filters} from '../api/admin/filters'
import {useResource} from '../api/admin/resource'
import ConsoleBar from '../components/admin/ConsoleBar.vue'

const props = defineProps({session:{type:Object,required:true}})
defineEmits(['logout'])
provide('consoleRole',computed(()=>props.session.role))
const hash = ref(location.hash)
const expanded = ref(false)
const roles = {admin:'관리자',operator:'운영자',analyst:'분석가'}
const pages = import.meta.glob('../views/admin/pages/*.vue')
const views = Object.fromEntries(Object.entries(pages).map(([url,load]) =>
  [url.split('/').at(-1).split('.')[0],defineAsyncComponent(load)]))
const allowed = computed(()=>withDevSections(props.session.sections,mocked))
const page = computed(()=>sectionFor(hash.value,allowed.value,props.session.role))
const can = key => permitted(key,allowed.value,props.session.role)
const {data:counts,reload}=useResource(()=>can('reports')?'admin/queue-counts?t='+filters.now:'')
const queues=computed(()=>Object.entries(counts.value||{}).filter(([,n])=>n>0))
const total=computed(()=>queues.value.reduce((sum,[,n])=>sum+n,0))
const alerts=ref(null)
window.addEventListener('admin-changed',reload)
onUnmounted(()=>window.removeEventListener('admin-changed',reload))
// 완료 안내는 어느 화면에서든 위쪽 알림 하나로 보여 준다. 긴 문장은 조금 더 오래 둔다.
const toast=ref('')
let toastTimer
provide('notify',message=>{
  if(!message) return
  clearTimeout(toastTimer)
  toast.value=message
  toastTimer=setTimeout(()=>{toast.value=''},message.length>20?6000:3500)
})
onUnmounted(()=>clearTimeout(toastTimer))
function navigate() {
  if(alerts.value) alerts.value.open=false
  hash.value = location.hash
  expanded.value = false
  window.scrollTo(0,0)
}
window.addEventListener('hashchange',navigate)
onUnmounted(()=>window.removeEventListener('hashchange',navigate))
watch(page,key=>{document.title=sections[key][0]+' · TMI 통합 관제'},{immediate:true})
</script>
<template>
  <div class="ops" @keydown.esc="expanded=false">
    <div class="toast" role="status">
      <p v-if="toast"><svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5" /></svg>{{ toast }}</p>
    </div>
    <aside>
      <div class="brand">tmi<span>.</span><small>통합 관제</small></div>
      <button class="toggle" :aria-expanded="expanded" aria-controls="console-nav" @click="expanded=!expanded">
        {{ expanded ? '닫기' : '메뉴' }}
      </button>
      <nav id="console-nav" aria-label="관리자 메뉴" :class="{expanded}">
        <section v-for="(keys,group) in groups" :key="group">
          <h2>{{ group }}</h2>
          <template v-for="key in keys" :key="key">
            <component :is="can(key)?'a':'span'" v-if="views[key] && (!hiddenUnlessPermitted.includes(key) || can(key))" :aria-disabled="!can(key)"
              :href="can(key)?'#'+key:undefined" :aria-current="page===key?'page':undefined" @click="expanded=false">
              <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor"
                stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true">
                <path :d="can(key)?sections[key][1]:'M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4'" />
              </svg>
              {{ sections[key][0] }}<small v-if="!can(key)">권한 없음</small>
              <small v-else-if="counts?.[key]" class="count">{{ counts[key] }}</small>
            </component>
          </template>
        </section>
      </nav>
      <div class="account"><i>{{ roles[session.role][0] }}</i>{{ roles[session.role] }}
        <button class="exit" @click="$emit('logout')">로그아웃</button></div>
    </aside>
    <div class="workspace">
      <ConsoleBar :title="sections[page][0]" :page="page" :stats="page==='overview'||groups['서비스 통계'].includes(page)&&page!=='creators'">
        <template #alerts>
          <details v-if="can('reports')" ref="alerts" class="alerts" @keydown.esc="alerts.open=false">
            <summary :aria-label="'검토 대기 '+(total||0)+'건'">
              <svg viewBox="0 0 24 24" width="20" height="20" stroke="currentColor" fill="none" stroke-width="1.8" aria-hidden="true">
                <path d="M5 10a7 7 0 0 1 14 0v3l2 4H3l2-4ZM10 20q2 3 4 0"/>
              </svg>
              <b v-if="total" class="count">{{ total }}</b>
            </summary>
            <article class="panel stack">
              <strong>검토 대기</strong>
              <a v-for="[key,n] in queues" :key="key" :href="'#'+key" class="line" @click="alerts.open=false">
                {{ sections[key][0] }}<b>{{ n }}건</b>
              </a>
              <small v-if="!total">{{ counts?'대기 중인 항목이 없습니다.':'현황을 확인할 수 없습니다.' }}</small>
              <button @click="reload">새로고침</button>
            </article>
          </details>
        </template>
      </ConsoleBar>
      <div class="page"><component :is="views[page] || views.overview" /></div>
    </div>
  </div>
</template>
