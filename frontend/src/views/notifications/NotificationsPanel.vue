<script setup>
import { computed, ref } from 'vue'
import { discovery, people, timeAgo } from '../../api/user'
import { session, refreshCounts } from '../../stores/session'
import SidePanel from '../../components/common/SidePanel.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import { alertLink, alertText, groupAlerts } from './group'

const items = ref([])
const cursor = ref(null)
const loading = ref(true)
const error = ref('')
const followed = ref(new Set())
const groups = computed(() => groupAlerts(items.value))

async function load(more = false) {
  loading.value = true
  error.value = ''
  try {
    const page = await discovery.notifications(more ? cursor.value : undefined)
    items.value = more ? [...items.value, ...page.items] : page.items
    cursor.value = page.next_cursor
    session.unreadAlerts = page.unread_count
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}
async function readAll() {
  try {
    await discovery.readNotifications({ all: true })
    items.value = items.value.map(item => ({ ...item, read: true }))
    session.unreadAlerts = 0
  } catch (err) {
    error.value = err.message
  }
}
function open(item) {
  if (!item.read) discovery.readNotifications({ ids: [item.id] }).then(refreshCounts).catch(() => {})
  location.hash = alertLink(item).slice(1)
}
async function followBack(item) {
  try {
    await people.follow(item.actor.handle, true)
    followed.value = new Set([...followed.value, item.actor.handle])
  } catch (err) {
    error.value = err.message
  }
}
function close() {
  location.hash = '/home'
}
load()
</script>

<template>
  <SidePanel label="알림" @close="close">
    <header class="row">
      <h1 class="grow">알림</h1>
      <button v-if="session.unreadAlerts" class="blue" @click="readAll">모두 읽음</button>
      <button aria-label="알림 닫기" @click="close">×</button>
    </header>
    <div v-if="loading && !items.length" class="list" aria-busy="true">
      <div v-for="n in 5" :key="n" class="row skeleton"><span class="dot"></span><span class="bar"></span></div>
    </div>
    <div v-else-if="error && !items.length" class="state">
      <p>알림을 불러오지 못했어요.</p>
      <button class="secondary" @click="load()">다시 시도</button>
    </div>
    <div v-else-if="!items.length" class="state">
      <span class="ring" aria-hidden="true">♡</span>
      <h2>아직 알림이 없어요</h2>
      <p class="muted">누군가 회원님의 글에 반응하면 여기에 보여요.</p>
    </div>
    <div v-else class="list">
      <section v-for="group in groups" :key="group.label">
        <h2>{{ group.label }}</h2>
        <div v-for="item in group.items" :key="item.id" class="row entry" :class="{ unread: !item.read }">
          <button class="row grow" @click="open(item)">
            <UserAvatar v-if="item.actor" :handle="item.actor.handle" :name="item.actor.nickname" :src="item.actor.avatar_url || ''" />
            <span v-else class="system" aria-hidden="true">!</span>
            <span class="grow"><b>{{ alertText(item).who }}</b>{{ alertText(item).who ? ' ' : '' }}{{ alertText(item).text }} <small>{{ timeAgo(item.created_at) }}</small></span>
          </button>
          <template v-if="item.type === 'follow' && item.actor">
            <button v-if="followed.has(item.actor.handle)" class="secondary small" disabled>팔로잉</button>
            <button v-else class="primary small" @click="followBack(item)">맞팔로우</button>
          </template>
          <i v-if="!item.read" class="new" aria-label="읽지 않음"></i>
        </div>
      </section>
      <p v-if="error" role="alert">{{ error }}</p>
      <button v-if="cursor" class="secondary more" :disabled="loading" @click="load(true)">더 보기</button>
    </div>
    <a class="settings" href="#/settings">알림 설정</a>
  </SidePanel>
</template>

<style scoped>
header { padding: 24px 16px 12px 24px; }
h1 { font-size: 24px; }
h2 { font-size: 16px; padding: 12px 24px 4px; }
.list { flex: 1; }
section { border-bottom: 1px solid #efefef; padding-bottom: 8px; }
.entry { padding: 8px 16px 8px 24px; --size: 44px; gap: 8px; }
.entry > button { text-align: left; font-size: 14px; }
.unread { background: #f3f8ff; }
.new { width: 8px; height: 8px; border-radius: 50%; background: var(--blue); flex: none; }
.small { min-height: 32px; padding: 4px 12px; font-size: 13px; }
.system { width: 44px; height: 44px; border-radius: 50%; background: #efefef; display: grid; place-items: center; font-weight: 700; flex: none; }
.state { display: grid; justify-items: center; gap: 8px; padding: 60px 24px; text-align: center; }
.ring { width: 64px; height: 64px; border: 2px solid black; border-radius: 50%; display: grid; place-items: center; font-size: 30px; }
.more { display: flex; margin: 12px auto; }
.skeleton { padding: 10px 24px; }
.dot, .bar { background: #efefef; border-radius: 22px; animation: pulse 1.3s infinite; }
.dot { width: 44px; height: 44px; }
.bar { flex: 1; height: 14px; }
.settings { padding: 16px 24px; border-top: 1px solid var(--line); font-size: 13px; }
@keyframes pulse { 50% { opacity: .45; } }
@media (prefers-reduced-motion: reduce) { .dot, .bar { animation: none; } }
</style>
