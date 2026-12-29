<script setup>
import { computed, ref } from 'vue'
import { collectPages, discovery, people, timeAgo } from '../../api/user'
import { session, refreshCounts } from '../../stores/session'
import SidePanel from '../../components/common/SidePanel.vue'
import { useInfiniteScroll } from '../../composables/infinite'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import { alertLink, alertText, groupAlerts } from './group'

const items = ref([])
const cursor = ref(null)
const loading = ref(true)
const error = ref('')
// 알림 API에는 '내가 이미 팔로우했는지'가 없어, 내 팔로잉 목록으로 맞팔로우 버튼 상태를 정한다.
// 목록을 다 읽기 전(null)에는 맞팔로우와 팔로잉 중 무엇인지 몰라 버튼을 보여 주지 않는다.
const followed = ref(null)
async function loadFollowing() {
  try {
    const list = await collectPages(cursor => people.following(session.user.handle, cursor))
    followed.value = new Set(list.map(user => user.handle))
  } catch {
    // 실패하면 버튼은 맞팔로우로 두고, 눌러도 PUT이라 중복 팔로우가 생기지 않는다.
    followed.value = new Set()
  }
}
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
function markRead(item) {
  if (item.read) return
  item.read = true
  discovery.readNotifications({ ids: [item.id] }).then(refreshCounts).catch(() => { item.read = false })
}
function open(item) {
  markRead(item)
  location.hash = alertLink(item).slice(1)
}
async function followBack(item) {
  try {
    await people.follow(item.actor.handle, true)
    followed.value = new Set([...followed.value, item.actor.handle])
    markRead(item)
  } catch (err) {
    error.value = err.message
  }
}
const { sentinel } = useInfiniteScroll(() => {
  if (!loading.value && cursor.value && !error.value) load(true)
}, loading, '200px')
function close() {
  location.hash = '/home'
}
load()
loadFollowing()
</script>

<template>
  <SidePanel label="알림" @close="close">
    <header class="row">
      <h1 class="grow">알림</h1>
      <button v-if="session.unreadAlerts" class="read-all" @click="readAll">모두 읽음</button>
      <button class="close" aria-label="알림 닫기" @click="close"><UserIcon name="close" /></button>
    </header>
    <div v-if="loading && !items.length" class="list loading" role="status" aria-label="알림을 불러오는 중">
      <div v-for="n in 5" :key="n" class="row wait"><span class="skeleton round dot"></span><span class="skeleton bar"></span></div>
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
            <span v-if="!followed" class="secondary small unknown" aria-hidden="true">팔로잉</span>
            <a v-else-if="followed.has(item.actor.handle)" class="secondary small" :href="'#/profile/' + item.actor.handle">팔로잉</a>
            <button v-else class="primary small" @click="followBack(item)">맞팔로우</button>
          </template>
          <i class="new" :class="{ seen: item.read }" :role="item.read ? null : 'img'" :aria-label="item.read ? null : '읽지 않음'"></i>
        </div>
      </section>
      <p v-if="error" role="alert">{{ error }}</p>
<div v-if="cursor" ref="sentinel" class="sentinel" aria-live="polite">
      <button v-if="error" class="secondary" @click="error = ''; load(true)">다시 시도</button>
      <span v-else-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span>
    </div>
    </div>
    <a class="settings" href="#/settings/notifications">알림 설정</a>
  </SidePanel>
</template>

<style scoped>
header { position: sticky; top: 0; z-index: 1; gap: 4px; min-height: 72px; padding: 12px 16px 12px 24px; background: white; }
h1 { font-size: 22px; }
h2 { font-size: 15px; padding: 16px 24px 8px; }
.read-all { min-height: 36px; padding: 0 12px; border-radius: 8px; color: var(--blue); font-size: 14px; font-weight: 700; }
.close { border-radius: 50%; }
.read-all:hover, .close:hover { opacity: 1; background: #f2f2f2; }
.list { flex: 1; }
section { border-bottom: 1px solid #efefef; padding-bottom: 8px; }
.entry { padding: 10px 16px 10px 24px; --size: 44px; gap: 12px; }
.entry > button { gap: 12px; min-width: 0; text-align: left; font-size: 14px; line-height: 1.45; }
.unread { background: #f3f8ff; }
.new { width: 8px; height: 8px; border-radius: 50%; background: var(--blue); flex: none; }
.seen, .unknown { visibility: hidden; }
.small { flex: none; min-width: 84px; min-height: 32px; padding: 4px 12px; font-size: 13px; }
.system { width: 44px; height: 44px; border-radius: 50%; background: #efefef; display: grid; place-items: center; font-weight: 700; flex: none; }
.state { display: grid; justify-items: center; gap: 8px; padding: 60px 24px; text-align: center; }
.ring { width: 64px; height: 64px; border: 2px solid black; border-radius: 50%; display: grid; place-items: center; font-size: 30px; }
.wait { padding: 10px 24px; }
.dot { width: 44px; height: 44px; }
.bar { flex: 1; height: 14px; }
.settings { margin-top: auto; padding: 16px 24px; border-top: 1px solid var(--line); font-size: 13px; }
</style>
