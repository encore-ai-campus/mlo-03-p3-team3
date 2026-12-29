<script setup>
import { computed, ref, watch } from 'vue'
import { collectPages, discovery, people, timeAgo } from '../../api/user'
import { session, refreshCounts } from '../../stores/session'
import SidePanel from '../../components/common/SidePanel.vue'
import { useInfiniteScroll } from '../../composables/infinite'
import UserIcon from '../../components/common/UserIcon.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import { alertLink, alertText, groupAlerts, settledFollows } from './group'

const items = ref([])
const cursor = ref(null)
const loading = ref(true)
const error = ref('')
// 알림 API에는 '내가 이미 팔로우했는지'가 없어, 내 팔로잉 목록으로 맞팔로우 버튼 상태를 정한다.
const followed = ref(new Set())
// 확인이 끝나기 전에는 버튼 자리만 잡아 두어 파란 맞팔로우 버튼이 잠깐 보였다 바뀌지 않게 한다.
const followsKnown = ref(false)
async function loadFollowing() {
  try {
    const list = await collectPages(cursor => people.following(session.user.handle, cursor))
    followed.value = new Set([...followed.value, ...list.map(user => user.handle)])
  } catch {
    // 실패하면 버튼은 맞팔로우로 두고, 눌러도 PUT이라 중복 팔로우가 생기지 않는다.
  } finally {
    followsKnown.value = true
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
function markRead(ids) {
  if (!ids.length) return
  items.value = items.value.map(item => ids.includes(item.id) ? { ...item, read: true } : item)
  session.unreadAlerts = Math.max(0, session.unreadAlerts - ids.length)
  discovery.readNotifications({ ids }).catch(() => {}).then(refreshCounts)
}
watch([items, followed], () => markRead(settledFollows(items.value, followed.value)))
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
  if (!item.read) markRead([item.id])
  location.hash = alertLink(item).slice(1)
}
const following = ref(new Set())
async function followBack(item) {
  const { handle } = item.actor
  if (following.value.has(handle)) return
  following.value.add(handle)
  error.value = ''
  try {
    await people.follow(handle, true)
    if (!item.read) markRead([item.id])
    followed.value = new Set([...followed.value, handle])
  } catch (err) {
    error.value = err.message
  } finally {
    following.value.delete(handle)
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
      <button v-if="session.unreadAlerts" type="button" class="read-all" @click="readAll"><UserIcon name="check" />모두 읽음</button>
    </header>
    <div v-if="loading && !items.length" class="list loading" role="status" aria-label="알림을 불러오는 중">
      <div v-for="n in 8" :key="n" class="row wait"><span class="skeleton round dot"></span><span class="grow lines"><i class="skeleton"></i><i class="skeleton"></i></span></div>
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
            <span v-if="!followsKnown" class="skeleton chip" role="status" aria-label="팔로우 상태를 확인하는 중"></span>
            <a v-else-if="followed.has(item.actor.handle)" class="secondary small" :href="'#/profile/' + item.actor.handle">팔로잉</a>
            <button v-else class="primary small" :disabled="following.has(item.actor.handle)" @click="followBack(item)">맞팔로우</button>
          </template>
          <i v-if="!item.read" class="new" aria-label="읽지 않음"></i>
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
header { position: sticky; z-index: 1; top: 0; min-height: 80px; padding: 20px 20px 12px 24px; background: white; }
.read-all { display: inline-flex; align-items: center; gap: 6px; min-height: 36px; padding: 0 14px 0 12px; border-radius: 18px; background: #efefef; font-size: 13px; font-weight: 700; }
.read-all svg { width: 16px; height: 16px; }
h1 { font-size: 24px; }
h2 { font-size: 16px; padding: 12px 24px 8px; }
.list { flex: 1; }
section { border-bottom: 1px solid #efefef; padding-bottom: 8px; }
.entry { margin: 0 8px 2px; padding: 10px 12px 10px 16px; border-radius: 12px; --size: 44px; gap: 12px; }
.entry > button { text-align: left; font-size: 14px; }
.unread { background: #f3f8ff; }
.new { width: 8px; height: 8px; border-radius: 50%; background: var(--blue); flex: none; }
.small { min-height: 32px; padding: 4px 12px; font-size: 13px; }
.system { width: 44px; height: 44px; border-radius: 50%; background: #efefef; display: grid; place-items: center; font-weight: 700; flex: none; }
.state { display: grid; justify-items: center; gap: 8px; padding: 60px 24px; text-align: center; }
.ring { width: 64px; height: 64px; border: 2px solid black; border-radius: 50%; display: grid; place-items: center; font-size: 30px; }
.wait { padding: 10px 24px; }
.dot { width: 44px; height: 44px; }
.lines { display: grid; gap: 8px; }
.lines i { height: 12px; }
.lines i:last-child { width: 45%; }
.chip { flex: none; width: 68px; height: 32px; border-radius: 8px; }
.settings { margin-top: auto; padding: 16px 24px; border-top: 1px solid var(--line); font-size: 13px; }
</style>
