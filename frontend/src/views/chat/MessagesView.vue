<script setup>
import { computed, onUnmounted, ref, watch, watchEffect, watchPostEffect } from 'vue'
import { people, state, inbox, me, posts } from '../../stores/demo'
import PostMedia from '../../components/common/PostMedia.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'

const props = defineProps({ contact: { type: String, default: '' } })
const query = ref('')
const drafts = ref({})
const log = ref(null)
const search = ref(null)
const info = ref(false)
const contacts = computed(() => people.value.filter(user => user !== me.value))
const conversations = computed(() => {
  const summaries = new Map(contacts.value.map(user => [user.handle, { user, unread: 0, order: -1 }]))
  inbox.value.forEach((message, order) => {
    const incoming = message.recipient === state.current
    const entry = summaries.get(incoming ? message.sender : message.recipient)
    if (!entry) return
    if (incoming && !message.read) entry.unread++
    entry.last = message
    entry.order = order
  })
  return [...summaries.values()].sort((a, b) => b.order - a.order)
})
const filtered = computed(() => conversations.value.filter(({ user }) =>
  (user.nickname + ' ' + user.handle).toLowerCase().includes(query.value.trim().toLowerCase())))
const partner = computed(() => props.contact
  ? contacts.value.find(user => user.handle === props.contact)
  : conversations.value[0]?.user)
const thread = computed(() => inbox.value.filter(item =>
  item.sender === partner.value?.handle || item.recipient === partner.value?.handle))
const shared = computed(() => new Map(posts.value.map(post => [post.id, post])))
const text = computed({
  get: () => drafts.value[partner.value?.handle] || '',
  set: value => { drafts.value[partner.value.handle] = value },
})
const mobile = window.matchMedia?.('(max-width: 720px)')
const narrow = ref(mobile?.matches)
function resize(event) {
  narrow.value = event.matches
}
mobile?.addEventListener('change', resize)
onUnmounted(() => mobile?.removeEventListener('change', resize))
watch(() => props.contact, () => { info.value = false })
watchEffect(() => {
  if (narrow.value && !props.contact) return
  for (const message of thread.value) {
    if (message.recipient === state.current) message.read = true
  }
})
watchPostEffect(() => {
  if (narrow.value && !props.contact) return
  if (log.value && thread.value.length) log.value.scrollTop = log.value.scrollHeight
})
function send() {
  if (!text.value.trim() || !partner.value) return
  state.messages.push({
    id: crypto.randomUUID(), sender: state.current, recipient: partner.value.handle,
    content: text.value.trim(), read: false, created_at: new Date().toISOString(),
  })
  text.value = ''
}
function time(item) {
  return item.created_at
    ? new Date(item.created_at).toLocaleTimeString('ko-KR', { hour: 'numeric', minute: '2-digit' })
    : '어제'
}
</script>

<template>
  <section class="messenger" :class="{ opened: contact && partner }">
    <aside>
      <header class="row">
        <a href="#/profile" class="row grow"><UserAvatar :handle="state.current" /><b>{{ state.current }}</b></a>
        <button aria-label="새 메시지 상대 찾기" @click="query = ''; search.focus()"><UserIcon name="compose" /></button>
      </header>
      <label class="row finder">
        <UserIcon name="search" /><input ref="search" v-model="query" type="search" aria-label="대화 상대 검색" placeholder="검색">
      </label>
      <h1>메시지</h1>
      <div class="contacts">
        <a v-for="{ user, last, unread } in filtered" :key="user.handle" :href="'#/messages/' + user.handle"
          :aria-current="partner === user ? 'page' : null" class="row person">
          <UserAvatar :handle="user.handle" />
          <div class="grow">
            <b>{{ user.nickname }}</b>
            <p>{{ last ? (last.sender === state.current ? '나: ' : '') + last.content : '@' + user.handle }}</p>
          </div>
          <small v-if="last">{{ time(last) }}</small>
          <span v-if="unread" class="badge" :aria-label="'읽지 않은 메시지 ' + unread + '개'">{{ unread }}</span>
        </a>
        <p v-if="!filtered.length" class="empty">대화 상대가 없어요.</p>
      </div>
    </aside>
    <div v-if="partner" class="chat">
      <header class="row">
        <a class="back" href="#/messages" aria-label="대화 목록으로"><UserIcon name="back" /></a>
        <a class="row grow" :href="'#/profile/' + partner.handle">
          <UserAvatar :handle="partner.handle" />
          <div><b>{{ partner.nickname }}</b><p>{{ partner.handle }}</p></div>
        </a>
        <button aria-label="대화 상대 정보" :aria-expanded="info" @click="info = !info"><UserIcon name="info" /></button>
      </header>
      <div v-if="info" class="identity">
        <UserAvatar :handle="partner.handle" /><h2>{{ partner.nickname }}</h2>
        <p>{{ partner.bio }}</p><a class="secondary" :href="'#/profile/' + partner.handle">프로필 보기</a>
      </div>
      <div ref="log" class="messages" role="log" aria-label="대화 내용">
        <div v-if="!thread.length" class="identity">
          <UserAvatar :handle="partner.handle" /><h2>{{ partner.nickname }}</h2>
          <p>@{{ partner.handle }}</p>
          <a class="secondary" :href="'#/profile/' + partner.handle">프로필 보기</a>
        </div>
        <template v-for="(item, index) in thread" :key="item.id">
          <small v-if="!index || time(thread[index - 1]) !== time(item)" class="stamp">{{ time(item) }}</small>
          <a v-if="shared.has(item.post)" class="shared" :href="'#/post/' + item.post">
            <div class="row"><UserAvatar :handle="shared.get(item.post).author" /><b>{{ shared.get(item.post).author }}</b></div>
            <PostMedia :post="shared.get(item.post)" thumbnail />
            <p>{{ shared.get(item.post).title }}</p>
          </a>
          <div class="bubble" :class="{ out: item.sender === state.current }">
            <a v-if="item.sender !== state.current" :href="'#/profile/' + item.sender" :aria-label="item.sender + ' 프로필'"><UserAvatar :handle="item.sender" /></a>
            <p>{{ item.content }}</p>
          </div>
        </template>
      </div>
      <form class="row" @submit.prevent="send">
        <input v-model="text" placeholder="메시지 입력…" aria-label="메시지 입력" maxlength="1000" required>
        <button class="row" :disabled="!text.trim()"><UserIcon name="messages" />보내기</button>
      </form>
    </div>
    <p v-else class="empty">대화 상대를 선택해 주세요.</p>
  </section>
</template>

<style scoped>
.messenger { height: 100dvh; display: grid; grid-template-columns: clamp(300px,26vw,390px) minmax(0,1fr); color: #000; background: white; --edge: var(--line); }
aside, .chat { display: flex; flex-direction: column; min-height: 0; min-width: 0; }
aside { border-right: 1px solid var(--edge); }
header { flex: none; min-height: 76px; padding: 10px 22px; --size: 44px; }
aside header { font-size: 19px; }
.chat header { border-bottom: 1px solid var(--edge); }
.finder, form { padding: 0 16px; margin: 0 16px; border-radius: 26px; }
.finder { background: #efefef; color: var(--muted); }
.finder svg { width: 18px; }
.messenger input { padding: 0; flex: 1; color: inherit; background: transparent; border: 0; min-height: 44px; }
.messenger input::placeholder, small, .person p, header p, .identity p { color: var(--muted); }
h1 { font-size: 16px; margin: 26px 22px 12px; }
.contacts, .messages { overflow-y: auto; flex: 1; padding: 0 10px; }
.person { padding: 12px; border-radius: 14px; --size: 50px; }
.person[aria-current], .person:hover { background: #efefef; }
.person p { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 13px; }
.identity { display: grid; justify-items: center; gap: 8px; padding: 30px 16px; --size: 88px; text-align: center; }
.messages { padding: 20px; min-height: 0; }
.chat form { flex: none; }
.shared { display: block; width: min(244px, 75%); background: white; border: 1px solid var(--line); border-radius: 18px; overflow: hidden; margin: 0 0 8px auto; --size: 30px; }
.shared .row, .shared p { padding: 10px 14px; font-size: 13px; }
.stamp { display: block; text-align: center; margin: 18px auto; }
.bubble { display: flex; align-items: end; gap: 6px; margin-bottom: 5px; --size: 32px; }
.bubble p { padding: 10px 16px; background: #efefef; border-radius: 22px; max-width: 72%; white-space: pre-wrap; }
.out { justify-content: flex-end; }
.out p { background: var(--blue); color: white; }
form { border: 1px solid var(--line); margin-bottom: 16px; }
form button { color: var(--blue); font-weight: 700; min-height: 44px; gap: 6px; }
form button svg { width: 19px; }
.chat .back { display: none; }
@media(max-width: 720px) {
  .messenger { grid-template-columns: 1fr; height: calc(100dvh - 57px - env(safe-area-inset-bottom)); }
  .opened aside, .messenger:not(.opened) .chat { display: none; }
  .chat .back { display: grid; }
  header { padding: 8px; }
}
</style>
