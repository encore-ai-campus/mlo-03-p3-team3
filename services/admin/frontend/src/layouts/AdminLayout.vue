<script setup>
import { computed,provide,defineAsyncComponent,nextTick,onUnmounted,ref,watch } from 'vue'
import { sections,groups,permitted,sectionFor,hiddenUnlessPermitted } from '../views/admin/sections'
import '../assets/admin.css'
import {filters} from '../api/admin/filters'
import {useResource} from '../api/admin/resource'
import ConsoleIcon from '../components/admin/ConsoleIcon.vue'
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
const allowed = computed(()=>props.session.sections)
const page = computed(()=>sectionFor(hash.value,allowed.value,props.session.role))
const can = key => permitted(key,allowed.value,props.session.role)
const {data:counts,reload}=useResource(()=>can('reports')?'admin/queue-counts?t='+filters.now:'',undefined,undefined,()=>'counts')
const queues=computed(()=>Object.entries(counts.value||{}).filter(([,n])=>n>0))
const total=computed(()=>queues.value.reduce((sum,[,n])=>sum+n,0))
const alerts=ref(null)
// 알림 목록은 바깥을 누르거나 Esc를 누르면 닫는다. 열린 채로 남아 아래 버튼을 가리지 않게 한다.
function dismiss(event) {
  if(!alerts.value?.open) return
  if(event.type==='keydown' ? event.key==='Escape' : !alerts.value.contains(event.target)) alerts.value.open=false
}
document.addEventListener('click',dismiss)
document.addEventListener('keydown',dismiss)
onUnmounted(()=>{document.removeEventListener('click',dismiss); document.removeEventListener('keydown',dismiss)})
window.addEventListener('admin-changed',reload)
onUnmounted(()=>window.removeEventListener('admin-changed',reload))
// 완료 안내는 어느 화면에서든 SNS와 같이 아래쪽 알림 하나로 보여 준다. 긴 문장은 조금 더 오래 둔다.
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
// 메뉴가 화면보다 길어도 지금 보고 있는 화면의 메뉴가 늘 보이게 한다.
const menu=ref(null)
watch(page,async()=>{
  await nextTick()
  menu.value?.querySelector('[aria-current]')?.scrollIntoView?.({block:'nearest'})
},{immediate:true,flush:'post'})
</script>
<template>
  <div class="ops" @keydown.esc="expanded=false">
    <div class="toast" role="status">
      <p v-if="toast"><ConsoleIcon name="check" :size="18" />{{ toast }}</p>
    </div>
    <aside>
      <div class="brand">tmi<span>.</span><small>통합 관제</small></div>
      <button class="toggle" :aria-expanded="expanded" aria-controls="console-nav" @click="expanded=!expanded">
        {{ expanded ? '닫기' : '메뉴' }}
      </button>
      <nav id="console-nav" ref="menu" aria-label="관리자 메뉴" :class="{expanded}">
        <section v-for="(keys,group) in groups" :key="group">
          <h2>{{ group }}</h2>
          <template v-for="key in keys" :key="key">
            <component :is="can(key)?'a':'span'" v-if="views[key] && (!hiddenUnlessPermitted.includes(key) || can(key))" :aria-disabled="!can(key)"
              :href="can(key)?'#'+key:undefined" :aria-current="page===key?'page':undefined" @click="expanded=false">
              <ConsoleIcon :path="can(key)?sections[key][1]:'M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4'" />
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
          <details v-if="can('reports')" ref="alerts" class="alerts">
            <summary :aria-label="'검토 대기 '+(total||0)+'건'">
              <ConsoleIcon name="bell" />
              <b v-if="total" class="count">{{ total>99?'99+':total }}</b>
            </summary>
            <article class="panel stack">
              <strong>검토 대기</strong>
              <a v-for="[key,n] in queues" :key="key" :href="'#'+key" class="line" @click="alerts.open=false">
                {{ sections[key][0] }}<b>{{ n }}건</b>
              </a>
              <small v-if="!total">{{ counts?'대기 중인 항목이 없습니다.':'현황을 확인할 수 없습니다.' }}</small>
              <button class="with-icon" @click="reload"><ConsoleIcon name="refresh" />새로고침</button>
            </article>
          </details>
        </template>
      </ConsoleBar>
      <div class="page"><component :is="views[page] || views.overview" /></div>
    </div>
  </div>
</template>
