<script setup>
import { computed, defineAsyncComponent, onUnmounted, ref, watch } from 'vue'
import { sections, sectionFor } from '../views/admin/sections'
import '../assets/admin.css'

const props = defineProps({ session: { type: Object, required: true } })
defineEmits(['logout'])
const hash = ref(location.hash)
const page = computed(() => sectionFor(hash.value, props.session.sections))
const views = import.meta.glob('../views/admin/pages/*.vue')
const view = computed(() => {
  const load = views['../views/admin/pages/' + page.value + '.vue']
  return load ? defineAsyncComponent(load) : null
})
const roles = {admin: '관리자', operator: '운영자', analyst: '분석가'}
function navigate() {
  hash.value = location.hash
  window.scrollTo(0, 0)
}
window.addEventListener('hashchange', navigate)
onUnmounted(() => window.removeEventListener('hashchange', navigate))
watch(page, value => { document.title = sections[value][0] + ' · TMI Admin' }, {immediate:true})
</script>
<template>
  <div class="ops">
    <aside>
      <div class="brand">tmi<span>.</span><small>ADMIN</small></div>
      <nav aria-label="관리자 메뉴">
        <template v-for="([title, path], key) in sections" :key="key">
          <a v-if="session.sections.includes(key)" :href="'#' + key" :aria-current="page === key ? 'page' : undefined">
            <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path :d="path"/></svg>
            {{ title }}
          </a>
        </template>
      </nav>
      <button class="exit" @click="$emit('logout')">로그아웃</button>
    </aside>
    <div class="workspace">
      <header><span>서비스 운영 / <b>{{ sections[page][0] }}</b></span>
        <span class="account"><i>{{ roles[session.role][0] }}</i>{{ roles[session.role] }}</span>
      </header>
      <div class="page">
        <h1>{{ sections[page][0] }}</h1>
        <component :is="view" v-if="view" :session="session" />
        <p v-else class="panel">아직 연결된 화면이 없습니다.</p>
      </div>
    </div>
  </div>
</template>
