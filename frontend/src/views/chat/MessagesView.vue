<script setup>
import { computed, nextTick, onUnmounted, reactive, ref, watch } from 'vue'
import { chat, posts, timeAgo } from '../../api/user'
import { session } from '../../stores/session'
import PostMedia from '../../components/common/PostMedia.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import NewMessageModal from './NewMessageModal.vue'

// contact: "room-12"(대화방) 또는 handle(그 사람과 1:1 대화 열기)
const props = defineProps({ contact: { type: String, default: '' } })
const query = ref('')
const tab = ref('messages')
const modal = ref('')
const rooms = ref([])
const room = ref(null)
const messages = ref([])
const hasMore = ref(false)
const text = ref('')
const info = ref(false)
const error = ref('')
const log = ref(null)
const shared = reactive({})
const editing = ref(null)
const editText = ref('')
const editInput = ref(null)
const pending = ref(false)
let socket = null
let retry = null
let delay = 1000
let closed = false
let refreshVersion = 0
let roomVersion = 0

const me = computed(() => session.user.handle)
const others = target => target.members.filter(member => member.user.handle !== me.value)
function title(target) {
  if (target.kind === 'group') return target.title || others(target).map(m => m.user.nickname).join(', ') || '그룹 대화'
  return others(target)[0]?.user.nickname || '알 수 없는 회원'
}
function lead(target) {
  return others(target)[0]?.user || { handle: me.value, nickname: session.user.nickname }
}
const matches = item => (title(item) + ' ' + others(item).map(m => m.user.handle).join(' ')).toLowerCase()
  .includes(query.value.trim().toLowerCase())
const joined = computed(() => rooms.value.filter(item => item.state !== 'invited'))
const requests = computed(() => rooms.value.filter(item => item.state === 'invited'))
const filtered = computed(() => (tab.value === 'requests' ? requests.value : joined.value).filter(matches))
// 새 메시지 추천: 최근 1:1 대화 상대(중복 없이)
const suggestions = computed(() => {
  const seen = new Map()
  for (const item of rooms.value) {
    if (item.kind === 'direct') others(item).forEach(member => seen.set(member.user.handle, member.user))
  }
  return [...seen.values()]
})
function subtitle(target) {
  // 제목이 닉네임이라 1:1 부제목은 핸들로 둔다(같은 이름 두 번 방지).
  if (target.kind === 'direct') return lead(target).handle
  const names = others(target).map(m => m.user.handle)
  return names.length > 2 ? `${names.slice(0, 2).join(', ')} 외 ${names.length - 2}명` : names.join(', ')
}
function preview(item) {
  if (item.state === 'invited') return `‘${title(item)}’ 그룹에 초대했어요 · ${item.members.length}명`
  if (!item.last_message) return '새 대화'
  const mineText = item.last_message.sender?.handle === me.value ? '나: ' : item.kind === 'group' && item.last_message.sender ? item.last_message.sender.handle + ': ' : ''
  return mineText + (item.last_message.message_type === 'post_share' ? '게시물을 공유했어요' : item.last_message.body)
}
function inviter(item) {
  return item.members.find(member => member.state === 'joined' && member.user.handle !== me.value)?.user || lead(item)
}
async function created(id) {
  modal.value = ''
  tab.value = 'messages'
  await loadRooms()
  if (room.value?.id === id) await openRoom(id)
  else location.hash = '/messages/room-' + id
}
async function respond(item, yes) {
  error.value = ''
  try {
    if (yes) await chat.accept(item.id)
    else await chat.leave(item.id)
    await loadRooms()
    if (yes) {
      tab.value = 'messages'
      location.hash = '/messages/room-' + item.id
    } else if (room.value?.id === item.id) {
      room.value = null
      location.hash = '/messages'
    }
  } catch (err) {
    error.value = err.message
  }
}

async function loadRooms() {
  try {
    rooms.value = (await chat.rooms()).items
    const listed = rooms.value.find(item => item.id === room.value?.id)
    if (listed) room.value.can_delete = listed.can_delete
    session.unreadMessages = rooms.value.reduce((sum, item) => sum + item.unread_count, 0)
  } catch (err) {
    error.value = err.message
  }
}
function scrollDown() {
  nextTick(() => { if (log.value) log.value.scrollTop = log.value.scrollHeight })
}
function add(message) {
  if (messages.value.some(item => item.seq === message.seq)) return
  messages.value.push(message)
  messages.value.sort((a, b) => a.seq - b.seq)
  if (message.message_type === 'post_share') loadShared(message.ref_id)
  scrollDown()
}

function applyMessage(message) {
  const index = messages.value.findIndex(item => item.seq === message.seq)
  if (index === -1) {
    add(message)
  } else if (messages.value[index].message_type !== 'deleted') {
    messages.value[index] = message
  }
}

async function syncMessages(id) {
  const version = ++refreshVersion
  let after = (messages.value[0]?.seq ?? 1) - 1
  let end
  let received = false
  try {
    while (true) {
      const page = await chat.messages(id, { after_seq: after, limit: 50 })
      if (version !== refreshVersion || room.value?.id !== id) return
      end ??= page.last_seq
      if (page.last_seq) room.value.can_delete = false
      for (const message of page.items) {
        received ||= message.seq > (messages.value.at(-1)?.seq ?? 0)
        applyMessage(message)
      }
      after = page.items.at(-1)?.seq ?? after
      if (!page.has_more || after >= end) break
    }
    if (received) markRead()
  } catch (err) {
    if (version === refreshVersion && room.value?.id === id && err.status === 404) {
      closeRoom()
      loadRooms()
    }
  }
}
async function loadShared(id) {
  if (id in shared) return
  shared[id] = null
  try {
    shared[id] = await posts.get(id)
  } catch {
    shared[id] = false
  }
}
function markRead() {
  const last = messages.value.at(-1)
  if (!room.value || !last || room.value.state !== 'joined') return
  if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: 'read', seq: last.seq }))
  else chat.read(room.value.id, last.seq).catch(() => {})
  const listed = rooms.value.find(item => item.id === room.value.id)
  if (listed) listed.unread_count = 0
  // 서버 읽음 처리와 경쟁하지 않게 배지는 화면의 목록으로 다시 센다.
  session.unreadMessages = rooms.value.reduce((sum, item) => sum + item.unread_count, 0)
}

function disconnect() {
  clearTimeout(retry)
  if (socket) {
    socket.onclose = null
    socket.onmessage = null
    socket.close()
    socket = null
  }
}
function connect(id) {
  disconnect()
  if (closed) return
  socket = new WebSocket(chat.socketUrl(id))
  socket.onmessage = event => {
    const data = JSON.parse(event.data)
    if (data.type === 'ready') {
      delay = 1000
      syncMessages(id)
    } else if (data.type === 'message' && data.room_id === id) {
      add(data)
      room.value.can_delete = false
      if (data.sender?.handle !== me.value) markRead()
      loadRooms()
    } else if (data.type === 'message_changed' && data.room_id === id) {
      syncMessages(id)
      loadRooms()
    } else if (data.type === 'room_deleted' && data.room_id === id) {
      closeRoom()
      loadRooms()
    } else if (data.type === 'error') {
      error.value = data.detail
    }
  }
  socket.onclose = event => {
    socket = null
    if (closed || event.code === 4401 || event.code === 4403) return
    // 서버가 내려가 있을 때 계속 두드리지 않도록 간격을 30초까지 늘린다.
    delay = Math.min(delay * 2, 30000)
    retry = setTimeout(() => connect(id), delay)
  }
}

async function openRoom(id) {
  const version = ++roomVersion
  ++refreshVersion
  error.value = ''
  info.value = false
  editing.value = null
  disconnect()
  room.value = null
  messages.value = []
  hasMore.value = false
  try {
    const opened = await chat.room(id)
    if (version !== roomVersion) return
    room.value = opened
  } catch (err) {
    if (version === roomVersion) error.value = err.message
    return
  }
  if (room.value.state !== 'joined') return
  try {
    const page = await chat.messages(id, { limit: 30 })
    if (version !== roomVersion) return
    page.items.forEach(add)
    hasMore.value = page.has_more
    markRead()
  } catch (err) {
    if (version !== roomVersion) return
    error.value = err.message
  }
  connect(id)
}
async function older() {
  const first = messages.value[0]
  if (!first) return
  const version = roomVersion
  let page
  try {
    page = await chat.messages(room.value.id, { limit: 30, before_seq: first.seq })
  } catch (err) {
    if (version === roomVersion) error.value = err.message
    return
  }
  if (version !== roomVersion || messages.value[0]?.seq !== first.seq) return
  const height = log.value?.scrollHeight || 0
  messages.value = [...page.items, ...messages.value]
  page.items.filter(item => item.message_type === 'post_share').forEach(item => loadShared(item.ref_id))
  hasMore.value = page.has_more
  nextTick(() => { if (log.value) log.value.scrollTop = log.value.scrollHeight - height })
}

async function route(contact) {
  const match = /^room-(\d+)$/.exec(contact)
  if (match) return openRoom(Number(match[1]))
  if (contact) {
    try {
      const opened = await chat.open([contact])
      location.replace('#/messages/room-' + opened.id)
    } catch (err) {
      error.value = err.status === 403 ? '차단 관계인 회원과는 대화할 수 없어요.' : err.message
    }
    return
  }
  disconnect()
  ++roomVersion
  ++refreshVersion
  editing.value = null
  room.value = null
  if (!window.matchMedia?.('(max-width: 720px)').matches && joined.value[0]) {
    location.replace('#/messages/room-' + joined.value[0].id)
  }
}

async function send() {
  const body = text.value.trim()
  if (!body || !room.value) return
  const id = room.value.id
  const payload = { client_request_id: crypto.randomUUID(), message_type: 'text', body }
  text.value = ''
  if (socket?.readyState === WebSocket.OPEN) {
    socket.send(JSON.stringify({ type: 'send', ...payload }))
    return
  }
  try {
    const sent = await chat.send(id, payload)
    if (room.value?.id === id) {
      add(sent)
      room.value.can_delete = false
    }
    loadRooms()
  } catch (err) {
    if (room.value?.id === id) {
      text.value = body
      error.value = err.message
    }
  }
}
async function accept() {
  await chat.accept(room.value.id)
  await loadRooms()
  await openRoom(room.value.id)
}
async function leave() {
  if (!window.confirm('이 대화방에서 나갈까요?')) return
  try {
    await chat.leave(room.value.id)
  } catch (err) {
    error.value = err.message
    return
  }
  closeRoom()
  await loadRooms()
}

function closeRoom() {
  const id = room.value?.id
  disconnect()
  ++roomVersion
  ++refreshVersion
  rooms.value = rooms.value.filter(item => item.id !== id)
  room.value = null
  editing.value = null
  location.hash = '/messages'
}

function startEdit(message) {
  error.value = ''
  editing.value = message.id
  editText.value = message.body
  nextTick(() => editInput.value?.focus())
}

function cancelEdit() {
  const id = editing.value
  editing.value = null
  nextTick(() => document.getElementById(`edit-message-${id}`)?.focus())
}

async function changeMessage(message, remove = false) {
  if (pending.value) return
  if (remove && !window.confirm('메시지를 참여자 모두의 대화에서 삭제할까요?')) return
  const id = room.value.id
  const version = roomVersion
  pending.value = true
  error.value = ''
  try {
    const changed = remove
      ? await chat.deleteMessage(id, message.id)
      : await chat.editMessage(id, message.id, editText.value.trim())
    if (version !== roomVersion) return
    ++refreshVersion
    applyMessage(changed)
    if (editing.value === message.id) cancelEdit()
    loadRooms()
  } catch (err) {
    if (version === roomVersion) error.value = err.message
  } finally {
    pending.value = false
  }
}

async function deleteRoom() {
  if (pending.value || !window.confirm('대화방과 보낸 초대를 삭제할까요?')) return
  const id = room.value.id
  const version = roomVersion
  pending.value = true
  error.value = ''
  try {
    await chat.deleteRoom(id)
    if (version === roomVersion && room.value?.id === id) closeRoom()
    loadRooms()
  } catch (err) {
    if (version === roomVersion) error.value = err.message
  } finally {
    pending.value = false
  }
}

const time = value => new Date(value).toLocaleTimeString('ko-KR', { hour: 'numeric', minute: '2-digit' })
const day = value => new Date(value).toLocaleDateString('ko-KR', { month: 'long', day: 'numeric' })
const mine = message => message.sender?.handle === me.value

watch(() => props.contact, contact => route(contact))
loadRooms().then(() => route(props.contact))
const timer = setInterval(() => {
  loadRooms()
  const current = room.value
  if (current?.state === 'joined') syncMessages(current.id)
  if (current?.state === 'invited') {
    chat.room(current.id).catch(err => {
      if (room.value === current && err.status === 404) closeRoom()
    })
  }
}, 15000)
onUnmounted(() => {
  closed = true
  ++roomVersion
  ++refreshVersion
  clearInterval(timer)
  disconnect()
})
</script>

<template>
  <section class="messenger" :class="{ opened: contact && room, informed: room && info }">
    <aside>
      <header class="row">
        <a href="#/profile" class="row grow"><b>{{ me }}</b></a>
        <button aria-label="새 메시지" @click="modal = 'new'"><UserIcon name="compose" /></button>
      </header>
      <label class="row finder bare-field">
        <UserIcon name="search" /><input v-model="query" type="search" aria-label="대화 검색" placeholder="검색">
      </label>
      <div class="tabs" role="tablist">
        <button role="tab" :aria-selected="tab === 'messages'" :aria-pressed="tab === 'messages'" @click="tab = 'messages'">메시지</button>
        <button role="tab" :aria-selected="tab === 'requests'" :aria-pressed="tab === 'requests'" @click="tab = 'requests'">요청<b v-if="requests.length" class="badge">{{ requests.length }}</b></button>
      </div>
      <p v-if="tab === 'requests' && requests.length" class="hint">그룹 대화 초대예요. 수락하기 전에는 상대가 회원님이 메시지를 읽었는지 알 수 없어요.</p>
      <div class="contacts">
        <template v-if="tab === 'requests'">
          <div v-for="item in filtered" :key="item.id" class="request">
            <a class="row person" :href="'#/messages/room-' + item.id">
              <UserAvatar :handle="inviter(item).handle" :name="inviter(item).nickname" :src="inviter(item).avatar_url || ''" />
              <div class="grow"><b>{{ inviter(item).handle }}</b><p>{{ preview(item) }}</p><small>{{ timeAgo(item.last_activity_at) }}</small></div>
            </a>
            <div class="row"><button class="primary grow" @click="respond(item, true)">수락</button><button class="secondary grow" @click="respond(item, false)">거절</button></div>
          </div>
        </template>
        <template v-else>
          <a v-for="item in filtered" :key="item.id" :href="'#/messages/room-' + item.id"
            :aria-current="room?.id === item.id ? 'page' : null" class="row person">
            <span class="faces" :class="{ pair: item.kind === 'group' && others(item).length > 1 }">
              <UserAvatar v-for="member in (item.kind === 'group' ? others(item).slice(0, 2) : [{ user: lead(item) }])" :key="member.user.handle"
                :handle="member.user.handle" :name="member.user.nickname" :src="member.user.avatar_url || ''" />
            </span>
            <div class="grow">
              <b>{{ title(item) }}</b>
              <p :class="{ strong: item.unread_count }">{{ preview(item) }}<template v-if="item.last_message"> · {{ timeAgo(item.last_message.created_at) }}</template></p>
            </div>
            <span v-if="item.unread_count" class="count" :aria-label="'읽지 않은 메시지 ' + item.unread_count + '개'">{{ item.unread_count }}</span>
          </a>
        </template>
        <p v-if="!filtered.length" class="empty">{{ query ? '찾는 대화가 없어요.' : tab === 'requests' ? '받은 요청이 없어요.' : '아직 대화가 없어요.' }}</p>
      </div>
    </aside>
    <div v-if="room" class="chat">
      <header class="row">
        <a class="back" href="#/messages" aria-label="대화 목록으로"><UserIcon name="back" /></a>
        <a class="row grow" :href="room.kind === 'direct' ? '#/profile/' + lead(room).handle : null">
          <UserAvatar :handle="lead(room).handle" :name="lead(room).nickname" :src="lead(room).avatar_url || ''" />
          <div><b>{{ title(room) }}</b><p>{{ subtitle(room) }}</p></div>
        </a>
        <a v-if="room.kind === 'direct'" class="secondary small" :href="'#/profile/' + lead(room).handle">프로필 보기</a>
        <button aria-label="대화방 정보" :aria-expanded="info" @click="info = !info"><UserIcon name="info" /></button>
      </header>
      <div v-if="room.state === 'invited'" class="identity">
        <h2>{{ title(room) }}</h2>
        <p>그룹 대화에 초대받았어요. 수락하면 대화를 볼 수 있어요.</p>
        <button class="primary" @click="accept">수락</button>
        <button class="secondary" @click="leave">거절</button>
      </div>
      <div v-else ref="log" class="messages" role="log" aria-label="대화 내용">
        <button v-if="hasMore" class="secondary older" @click="older">이전 메시지 보기</button>
        <div v-if="!messages.length" class="identity">
          <UserAvatar :handle="lead(room).handle" :name="lead(room).nickname" :src="lead(room).avatar_url || ''" /><h2>{{ title(room) }}</h2>
          <p>첫 메시지를 보내 보세요.</p>
        </div>
        <template v-for="(item, index) in messages" :key="item.seq">
          <small v-if="!index || day(messages[index - 1].created_at) !== day(item.created_at)" class="stamp">{{ day(item.created_at) }}</small>
          <a v-if="item.message_type === 'post_share' && shared[item.ref_id]" class="shared" :class="{ theirs: !mine(item) }" :href="'#/post/' + item.ref_id">
            <div v-if="shared[item.ref_id].author" class="row"><UserAvatar :handle="shared[item.ref_id].author.handle" :name="shared[item.ref_id].author.nickname" :src="shared[item.ref_id].author.avatar_url || ''" /><b>{{ shared[item.ref_id].author.handle }}</b></div>
            <PostMedia :post="shared[item.ref_id]" thumbnail />
            <p>{{ shared[item.ref_id].title }}</p>
          </a>
          <p v-else-if="item.message_type === 'post_share'" class="stamp">볼 수 없는 게시물이에요.</p>
          <form v-if="editing === item.id && item.message_type === 'text'" class="message-edit" @submit.prevent="changeMessage(item)" @keydown.esc.prevent="cancelEdit">
            <textarea :ref="element => { editInput = element }" v-model="editText" aria-label="메시지 수정" maxlength="1000" rows="3" required />
            <div class="row">
              <button type="button" :disabled="pending" @click="cancelEdit">취소</button>
              <button :disabled="pending || !editText.trim()">저장</button>
            </div>
          </form>
          <div v-else-if="item.body" class="bubble" :class="{ out: mine(item), deleted: item.message_type === 'deleted' }" :title="time(item.created_at)">
            <a v-if="!mine(item) && item.sender" :href="'#/profile/' + item.sender.handle" :aria-label="item.sender.handle + ' 프로필'"><UserAvatar :handle="item.sender.handle" :name="item.sender.nickname" :src="item.sender.avatar_url || ''" /></a>
            <p>{{ item.body }}</p>
          </div>
          <div v-if="mine(item) && item.message_type !== 'deleted' && editing !== item.id" class="row message-actions">
            <button v-if="item.message_type === 'text'" :id="`edit-message-${item.id}`" :disabled="pending" @click="startEdit(item)">수정</button>
            <button class="danger" :disabled="pending" @click="changeMessage(item, true)">삭제</button>
          </div>
        </template>
      </div>
      <p v-if="error && !info" role="alert" class="error">{{ error }}</p>
      <form v-if="room.state === 'joined'" class="row composer bare-field" @submit.prevent="send">
        <input v-model="text" placeholder="메시지 입력…" aria-label="메시지 입력" maxlength="1000" required>
        <button class="row" :disabled="!text.trim()"><UserIcon name="send" />보내기</button>
      </form>
    </div>
    <div v-else class="welcome">
      <span class="ring"><UserIcon name="messages" /></span>
      <h2>내 메시지</h2>
      <p class="muted">친구나 그룹에 메시지를 보내 보세요.</p>
      <button class="primary" @click="modal = 'new'">메시지 보내기</button>
      <p v-if="error" role="alert">{{ error }}</p>
    </div>
    <section v-if="room && info" class="details" aria-label="대화 정보">
      <div class="row">
        <h2 class="grow">대화 정보</h2>
        <button type="button" class="secondary small" @click="info = false">닫기</button>
      </div>
      <h3>멤버 {{ room.members.filter(m => m.state !== 'left').length }}명</h3>
      <a v-for="member in room.members.filter(m => m.state !== 'left')" :key="member.user.handle" class="row member" :href="'#/profile/' + member.user.handle">
        <UserAvatar :handle="member.user.handle" :name="member.user.nickname" :src="member.user.avatar_url || ''" />
        <b class="grow">{{ member.user.handle }}{{ member.user.handle === me ? ' (나)' : '' }}</b>
        <small v-if="member.state === 'invited'">초대됨</small>
      </a>
      <button v-if="room.kind === 'group' && room.state === 'joined'" class="row invite" @click="modal = 'invite'"><span>+</span>사람 초대하기</button>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <button v-if="room.can_delete" class="danger leave" :disabled="pending" @click="deleteRoom">대화방 삭제</button>
      <button class="danger leave" @click="leave">대화방 나가기</button>
    </section>
    <NewMessageModal v-if="modal" :mode="modal" :room="modal === 'invite' ? room : null" :suggestions="suggestions" @close="modal = ''" @done="created" />
  </section>
</template>

<style scoped>
.messenger { height: 100dvh; display: grid; grid-template-columns: clamp(300px,28vw,397px) minmax(0,1fr); color: #000; background: white; --edge: var(--line); }
.informed { grid-template-columns: clamp(300px,28vw,397px) minmax(0,1fr) 260px; }
.tabs { margin: 16px 24px 0; gap: 20px; border-bottom: 0; }
.tabs button { min-height: 36px; font-size: 14px; }
.tabs .badge { margin-left: 4px; font-size: 11px; }
.hint { font-size: 12px; color: var(--muted); padding: 12px 24px; border-bottom: 1px solid #efefef; }
.request { padding: 8px 12px 12px; border-bottom: 1px solid #efefef; }
.request .row { gap: 8px; }
.request button { min-height: 32px; }
.faces { position: relative; width: var(--size); height: var(--size); flex: none; }
.faces.pair .avatar { position: absolute; width: 36px; }
.faces.pair .avatar:first-child { left: 0; top: 0; }
.faces.pair .avatar:last-child { right: 0; bottom: 0; border: 2px solid white; }
.strong { color: #000 !important; font-weight: 700; }
.count { background: var(--blue); color: white; border-radius: 999px; min-width: 20px; height: 20px; font-size: 11px; font-weight: 700; display: grid; place-items: center; padding: 0 6px; }
.small { min-height: 32px; padding: 4px 12px; font-size: 13px; }
.welcome { display: grid; place-content: center; justify-items: center; gap: 10px; text-align: center; }
.ring { width: 96px; height: 96px; border: 2px solid #000; border-radius: 50%; display: grid; place-items: center; }
.ring svg { width: 44px; height: 44px; }
.details { border-left: 1px solid var(--edge); padding: 24px 16px; display: flex; flex-direction: column; gap: 8px; overflow: auto; }
.details h2 { font-size: 16px; }
.details h3 { font-size: 14px; margin-top: 12px; }
.member { --size: 44px; padding: 6px 0; }
.invite { color: var(--blue); font-weight: 700; padding: 6px 0; }
.invite span { width: 44px; height: 44px; border: 1px solid var(--line); border-radius: 50%; display: grid; place-items: center; font-size: 22px; }
.leave { margin-top: auto; text-align: left; font-weight: 700; padding: 12px 0; }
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
.contacts, .messages { overflow-y: auto; flex: 1; padding: 0 10px; }
.person { padding: 12px; border-radius: 14px; --size: 50px; }
.person[aria-current], .person:hover { background: #efefef; }
.person p { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 13px; }
.identity { display: grid; justify-items: center; gap: 8px; padding: 30px 16px; --size: 88px; text-align: center; }
.messages { padding: 20px; min-height: 0; }
.chat form { flex: none; }
.shared { display: block; width: min(244px, 75%); background: white; border: 1px solid var(--line); border-radius: 18px; overflow: hidden; margin: 0 0 8px auto; --size: 30px; }
.shared .row, .shared p { padding: 10px 14px; font-size: 13px; }
.older { display: flex; margin: 0 auto 12px; }
.shared.theirs { margin: 0 auto 8px 38px; }
.chat .error { margin: 0 16px 8px; }
.identity .row { justify-content: center; --size: 28px; }
.stamp { display: block; text-align: center; margin: 18px auto; }
.bubble { display: flex; align-items: end; gap: 6px; margin-bottom: 5px; --size: 32px; }
.bubble p { padding: 10px 16px; background: #efefef; border-radius: 22px; max-width: 72%; white-space: pre-wrap; }
.out { justify-content: flex-end; }
.out p { background: var(--blue); color: white; }
.bubble p { overflow-wrap: anywhere; }
.deleted p { background: #efefef; color: var(--muted); }
.message-actions { justify-content: flex-end; gap: 12px; margin: 0 8px 8px; font-size: 13px; }
.message-actions button { min-height: 32px; padding: 0 6px; }
.message-edit { display: grid; gap: 4px; margin: 6px 0 10px auto; padding: 8px 12px; width: min(100%, 420px); border-radius: 12px; }
.message-edit textarea { width: 100%; resize: vertical; }
.message-edit .row { justify-content: flex-end; gap: 12px; }
form { border: 1px solid var(--line); margin-bottom: 16px; transition: border-color .15s; }
form:focus-within { border-color: #a8a8a8; }
.finder:focus-within { background: #e6e6e6; }
form button { color: var(--blue); font-weight: 700; min-height: 44px; gap: 6px; }
form button svg { width: 19px; }
.chat .back { display: none; }
@media(max-width: 720px) {
  .messenger { grid-template-columns: 1fr; height: calc(100dvh - 57px - env(safe-area-inset-bottom)); }
  .opened aside, .messenger:not(.opened) .chat, .messenger:not(.opened) .welcome { display: none; }
  .details { position: fixed; inset: 0 0 calc(57px + env(safe-area-inset-bottom)); background: white; z-index: 4; }
  .chat .back { display: grid; }
  header { padding: 8px; }
}
</style>
