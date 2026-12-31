<script setup>
import { computed, nextTick, onUnmounted, reactive, ref, watch } from 'vue'
import { chat, posts, timeAgo } from '../../api/user'
import { discard, dropRoom, enqueue, retry, saved, unsent, waiting } from '../../stores/outbox'
import { countUnread, isMuted, session } from '../../stores/session'
import { useInfiniteScroll } from '../../composables/infinite'
import ImageViewer from '../../components/common/ImageViewer.vue'
import PostMedia from '../../components/common/PostMedia.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import LoadFailed from '../../components/common/LoadFailed.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import NewMessageModal from './NewMessageModal.vue'
import MessageTools from './MessageTools.vue'
import RoomInfo from './RoomInfo.vue'
import { openConnection } from './connection'
import { REACTIONS, stickers, stickerLabel, isNotice, needsStamp, replyText, sameTurn, stamp } from './message'

// contact: "room-12"(대화방) 또는 handle(그 사람과 1:1 대화 열기)
const props = defineProps({ contact: { type: String, default: '' } })
const query = ref('')
const tab = ref('messages')
const modal = ref('')
const rooms = ref([])
const roomsLoaded = ref(false)
const roomsFailed = ref(false)
const room = ref(null)
const messages = ref([])
const hasMore = ref(false)
// 처음 여는 대화와 위로 올려 보는 이전 메시지를 불러오는 중인지
const opening = ref(false)
const olderLoading = ref(false)
const olderFailed = ref(false)
const text = ref('')
const attachment = ref(null)
const fileInput = ref(null)
const attachButton = ref(null)
const uploading = ref(false)
const stickersOpen = ref(false)
const stickerButton = ref(null)
const stickerFirst = ref(null)
const reactionPending = ref(false)
const failedMedia = ref(new Set())
const info = ref(false)
// 크게 보고 있는 사진의 주소
const zoomed = ref('')
const error = ref('')
const log = ref(null)
const shared = reactive({})
const editing = ref(null)
const editText = ref('')
const editInput = ref(null)
// 답장할 원본 메시지
const replying = ref(null)
const textInput = ref(null)
// 터치 화면에서 마지막으로 누른 메시지. 그 옆에만 공감·메뉴를 보여 준다.
const active = ref(null)
const copied = ref(false)
let copiedTimer = null
const pending = ref(false)
let connection = null
let closed = false
let refreshVersion = 0
let roomVersion = 0

const me = computed(() => session.user.handle)
// 이 방에서 아직 저장됐다는 답을 받지 못했거나 보내지 못한 메시지
const sending = computed(() => room.value ? unsent(room.value.id) : [])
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
  if (unsent(item.id).some(entry => entry.state === 'failed')) return '보내지 못한 메시지가 있어요'
  if (item.state === 'invited') return `‘${title(item)}’ 그룹에 초대했어요 · ${item.members.length}명`
  if (!item.last_message) return '새 대화'
  if (isNotice(item.last_message)) return noticeText(item.last_message)
  const mineText = item.last_message.sender?.handle === me.value ? '나: ' : item.kind === 'group' && item.last_message.sender ? item.last_message.sender.handle + ': ' : ''
  const message = item.last_message
  const label = { post_share: '게시물을 공유했어요', image: '사진', video: '동영상' }[message.message_type]
  return mineText + (label || message.body)
}

const hasMedia = message => ['image', 'video'].includes(message.message_type) && message.ref_id != null
const fileSize = new Intl.NumberFormat('ko-KR', { maximumFractionDigits: 1 })

function clearAttachment() {
  if (attachment.value) URL.revokeObjectURL(attachment.value.url)
  attachment.value = null
}

function resetComposer() {
  clearAttachment()
  text.value = ''
  uploading.value = false
  stickersOpen.value = false
  active.value = null
  replying.value = null
  failedMedia.value.clear()
}

function pickAttachment(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  const isVideo = file.type === 'video/mp4' || (!file.type && /\.mp4$/i.test(file.name))
  const isPhoto = ['image/jpeg', 'image/png', 'image/webp'].includes(file.type)
    || (!file.type && /\.(jpe?g|png|webp)$/i.test(file.name))
  if (!isVideo && !isPhoto) {
    error.value = 'JPEG, PNG, WebP 사진과 MP4 동영상을 보낼 수 있어요.'
    return
  }
  const maxMiB = isVideo ? 20 : 5
  if (file.size > maxMiB * 1024 * 1024) {
    error.value = `${isVideo ? '동영상' : '사진'}은 ${maxMiB}MB 이하로 골라 주세요.`
    return
  }
  clearAttachment()
  attachment.value = { file, isVideo, url: URL.createObjectURL(file), requestId: crypto.randomUUID() }
  stickersOpen.value = false
  error.value = ''
}

function removeAttachment() {
  clearAttachment()
  nextTick(() => attachButton.value?.focus())
}

function toggleStickers() {
  stickersOpen.value = !stickersOpen.value
  if (stickersOpen.value) nextTick(() => stickerFirst.value?.focus())
}

function closeStickers() {
  stickersOpen.value = false
  nextTick(() => stickerButton.value?.focus())
}

const nameOf = message => message.sender?.nickname || '알 수 없는 회원'
const noticeText = message => `${nameOf(message)}님이 ${message.body}`
const replyTitle = item => `${item.reply_to.sender?.handle === me.value ? '나' : nameOf(item.reply_to)}에게 답장`
const loaded = id => messages.value.some(message => message.id === id)

function startReply(message) {
  error.value = ''
  editing.value = null
  replying.value = message
  nextTick(() => textInput.value?.focus())
}

function cancelReply() {
  const id = replying.value?.id
  replying.value = null
  nextTick(() => document.querySelector(`#message-${id} [data-open=reply]`)?.focus({ preventScroll: true }))
}

function showOriginal(id) {
  active.value = id
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches
  document.querySelector(`#message-${id}`)?.scrollIntoView({ block: 'center', behavior: reduced ? 'auto' : 'smooth' })
}

async function copyMessage(message) {
  error.value = ''
  try {
    await navigator.clipboard.writeText(message.body)
    copied.value = true
    clearTimeout(copiedTimer)
    copiedTimer = setTimeout(() => { copied.value = false }, 2000)
  } catch {
    error.value = '메시지를 복사하지 못했어요.'
  }
}

async function changeReaction(message, reaction) {
  if (reactionPending.value || !room.value) return
  const version = roomVersion
  const id = room.value.id
  reactionPending.value = true
  error.value = ''
  try {
    const result = message.my_reaction === reaction
      ? await chat.clearReaction(id, message.id)
      : await chat.setReaction(id, message.id, reaction)
    if (version !== roomVersion) return
    const current = messages.value.find(entry => entry.id === message.id)
    if (current && current.message_type !== 'deleted') {
      ++refreshVersion
      applyMessage({ ...current, ...result })
    }
  } catch (err) {
    if (version === roomVersion) error.value = err.message
  } finally {
    reactionPending.value = false
  }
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
    roomsLoaded.value = true
    roomsFailed.value = false
    const listed = rooms.value.find(item => item.id === room.value?.id)
    if (listed) {
      room.value.can_delete = listed.can_delete
      room.value.members = listed.members
    }
    session.unreadMessages = countUnread(rooms.value)
  } catch {
    // 목록이 이미 보이면 15초 뒤 다시 읽으므로 조용히 넘어간다.
    roomsFailed.value = true
  }
}
async function retryRooms() {
  roomsFailed.value = false
  await loadRooms()
  if (roomsLoaded.value && !room.value) route(props.contact)
}
function scrollDown() {
  atBottom = true
  nextTick(() => { if (log.value) log.value.scrollTop = log.value.scrollHeight })
}
// 사진은 다 받아야 높이를 알 수 있다. 맨 아래를 보고 있었으면 사진이 뜬 뒤에도 맨 아래를 지킨다.
let atBottom = true
let lastTop = 0
function onScroll() {
  const { scrollTop, scrollHeight, clientHeight } = log.value
  if (scrollHeight - scrollTop - clientHeight < 40) atBottom = true
  else if (scrollTop < lastTop) atBottom = false
  lastTop = scrollTop
}
const keepDown = () => { if (atBottom) scrollDown() }
function add(message) {
  if (messages.value.some(item => item.seq === message.seq)) return
  messages.value.push(message)
  messages.value.sort((a, b) => a.seq - b.seq)
  if (message.message_type === 'post_share') loadShared(message.ref_id)
  scrollDown()
}

function applyMessage(message) {
  if (room.value) saved(room.value.id, message)
  if (message.message_type === 'deleted') {
    // 전송을 취소한 원본의 내용은 답장과 입력창에서도 바로 지운다.
    if (replying.value?.id === message.id) replying.value = null
    for (const item of messages.value) {
      if (item.reply_to?.id === message.id) Object.assign(item.reply_to, { message_type: 'deleted', body: '', ref_id: null })
    }
  }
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
      for (const message of page.items) {
        received ||= message.seq > (messages.value.at(-1)?.seq ?? 0)
        applyMessage(message)
      }
      after = page.items.at(-1)?.seq ?? after
      if (!page.has_more || after >= end) break
    }
    connection?.synced()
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
  if (!connection?.read(last.seq)) chat.read(room.value.id, last.seq).catch(() => {})
  const listed = rooms.value.find(item => item.id === room.value.id)
  if (listed) listed.unread_count = 0
  // 서버 읽음 처리와 경쟁하지 않게 배지는 화면의 목록으로 다시 센다.
  session.unreadMessages = countUnread(rooms.value)
}

function disconnect() {
  connection?.leave()
  connection = null
}
function connect(id) {
  disconnect()
  if (closed) return
  connection = openConnection(id, { receive: data => receive(id, data), sync: () => syncMessages(id) })
}
function receive(id, data) {
  if (data.type === 'message' && data.room_id === id) {
    add(data)
    if (!isNotice(data)) room.value.can_delete = false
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

async function openRoom(id) {
  const version = ++roomVersion
  ++refreshVersion
  error.value = ''
  info.value = false
  editing.value = null
  resetComposer()
  disconnect()
  room.value = null
  messages.value = []
  hasMore.value = false
  olderFailed.value = false
  opening.value = true
  try {
    const opened = await chat.room(id)
    if (version !== roomVersion) return
    room.value = opened
  } catch (err) {
    if (version !== roomVersion) return
    error.value = err.message
    opening.value = false
    return
  }
  if (room.value.state !== 'joined') {
    opening.value = false
    return
  }
  try {
    const page = await chat.messages(id, { limit: 30 })
    if (version !== roomVersion) return
    page.items.forEach(applyMessage)
    hasMore.value = page.has_more
    markRead()
  } catch (err) {
    if (version !== roomVersion) return
    error.value = err.message
  }
  opening.value = false
  connect(id)
}
async function older() {
  const first = messages.value[0]
  if (!first || !hasMore.value || olderLoading.value) return
  const version = roomVersion
  let page
  olderLoading.value = true
  olderFailed.value = false
  try {
    page = await chat.messages(room.value.id, { limit: 30, before_seq: first.seq })
  } catch {
    if (version === roomVersion) olderFailed.value = true
    return
  } finally {
    olderLoading.value = false
  }
  if (version !== roomVersion || messages.value[0]?.seq !== first.seq) return
  // 위에 메시지가 붙어도 보던 자리가 그대로 있도록 아래쪽 끝까지의 거리를 지킨다.
  const below = log.value ? log.value.scrollHeight - log.value.scrollTop : 0
  messages.value = [...page.items, ...messages.value]
  page.items.filter(item => item.message_type === 'post_share').forEach(item => loadShared(item.ref_id))
  hasMore.value = page.has_more
  nextTick(() => { if (log.value) log.value.scrollTop = log.value.scrollHeight - below })
}
const { sentinel } = useInfiniteScroll(() => { if (!olderFailed.value) older() }, olderLoading)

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
  opening.value = false
  editing.value = null
  resetComposer()
  room.value = null
  info.value = false
}

async function send(sticker = '') {
  const body = sticker || text.value.trim()
  if (uploading.value || !room.value) return
  const original = replying.value
  const id = room.value.id
  if (attachment.value && !sticker) return sendAttachment(id, body, original)
  if (!body) return
  error.value = ''
  enqueue(id, {
    client_request_id: crypto.randomUUID(), message_type: 'text', body, ...(original && { reply_to_id: original.id }),
  })
  replying.value = null
  if (sticker) closeStickers()
  else text.value = ''
  connection?.flush()
}

async function sendAttachment(id, body, original) {
  // 첨부는 따로 올리므로 앞에 보낸 메시지보다 먼저 저장되지 않게 한다.
  if (waiting(id).length) {
    error.value = '앞에 보낸 메시지를 아직 전송하고 있어요. 전송이 끝나면 다시 보내 주세요.'
    return
  }
  const selection = attachment.value
  const version = roomVersion
  uploading.value = true
  error.value = ''
  try {
    const sent = await chat.sendAttachment(id, selection.file, body, selection.requestId, original?.id)
    if (version !== roomVersion) return
    applyMessage(sent)
    if (replying.value === original) replying.value = null
    clearAttachment()
    text.value = ''
    room.value.can_delete = false
    loadRooms()
  } catch (err) {
    if (version === roomVersion) error.value = err.message
  } finally {
    if (version === roomVersion) uploading.value = false
  }
}

function resend(entry) {
  retry(entry)
  connection?.flush()
}
async function accept() {
  await chat.accept(room.value.id)
  await loadRooms()
  await openRoom(room.value.id)
}
// 차단하면 이 대화로는 더 주고받을 수 없어 목록으로 돌아간다.
function blocked() {
  location.hash = '/messages'
  loadRooms()
}
async function leave() {
  if (!window.confirm('이 대화방에서 나갈까요?')) return
  try {
    await chat.leave(room.value.id)
  } catch (err) {
    error.value = err.message
    return
  }
  dropRoom(room.value.id)
  closeRoom()
  await loadRooms()
}

function closeRoom() {
  const id = room.value?.id
  if (dropRoom(id)) error.value = '대화방이 없어져 보내지 못한 메시지가 있어요.'
  disconnect()
  ++roomVersion
  ++refreshVersion
  opening.value = false
  rooms.value = rooms.value.filter(item => item.id !== id)
  room.value = null
  editing.value = null
  resetComposer()
  location.hash = '/messages'
}

function startEdit(message) {
  error.value = ''
  replying.value = null
  editing.value = message.id
  editText.value = message.body
  nextTick(() => editInput.value?.focus())
}

function cancelEdit() {
  const id = editing.value
  editing.value = null
  nextTick(() => document.querySelector(`#message-${id} [data-open=menu]`)?.focus())
}

async function changeMessage(message, remove = false) {
  if (pending.value) return
  if (remove && !window.confirm('메시지 전송을 취소할까요? 참여자 모두의 대화에서 내용이 지워져요.')) return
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
    if (version === roomVersion && room.value?.id === id) {
      dropRoom(id)
      closeRoom()
    }
    loadRooms()
  } catch (err) {
    if (version === roomVersion) error.value = err.message
  } finally {
    pending.value = false
  }
}

const time = value => new Date(value).toLocaleTimeString('ko-KR', { hour: 'numeric', minute: '2-digit' })
const mine = message => message.sender?.handle === me.value

// 좁은 화면에서는 상세 정보가 대화를 가린다. 돌아오면 스크롤이 처음으로 가 있어 맨 아래로 내린다.
watch(info, open => { if (!open && log.value && !log.value.offsetParent) scrollDown() })
watch(() => props.contact, contact => route(contact))
watch(() => sending.value.map(entry => entry.payload.client_request_id + entry.state).join(), scrollDown)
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
  clearAttachment()
  clearTimeout(copiedTimer)
  ++roomVersion
  ++refreshVersion
  clearInterval(timer)
  disconnect()
})
</script>

<template>
  <section class="messenger" :class="{ open: room, informed: room && info }">
    <aside class="room-list">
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
      <p v-if="error && !room && !(roomsFailed && !roomsLoaded)" role="alert" class="error">{{ error }}</p>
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
            <UserIcon v-if="isMuted(item.id)" name="bellOff" class="off" />
            <span v-if="item.unread_count" class="count" :class="{ quiet: isMuted(item.id) }" :aria-label="'읽지 않은 메시지 ' + item.unread_count + '개'">{{ item.unread_count }}</span>
          </a>
        </template>
        <LoadFailed v-if="!roomsLoaded && roomsFailed" what="대화를" @retry="retryRooms" />
        <div v-else-if="!roomsLoaded" class="loading" role="status" aria-label="대화 목록을 불러오는 중">
          <div v-for="n in 6" :key="n" class="row wait"><span class="skeleton round"></span><span class="grow"><i class="skeleton"></i><i class="skeleton"></i></span></div>
        </div>
        <p v-else-if="!filtered.length" class="empty">{{ query ? '찾는 대화가 없어요.' : tab === 'requests' ? '받은 요청이 없어요.' : '아직 대화가 없어요.' }}</p>
      </div>
    </aside>
    <div v-if="room" class="chat">
      <header class="row">
        <a class="back" href="#/messages" aria-label="대화 목록으로"><UserIcon name="back" /></a>
        <a class="row grow" :href="room.kind === 'direct' ? '#/profile/' + lead(room).handle : null">
          <UserAvatar :handle="lead(room).handle" :name="lead(room).nickname" :src="lead(room).avatar_url || ''" />
          <div><b>{{ title(room) }}</b><p>{{ subtitle(room) }}</p></div>
        </a>
        <button aria-label="대화방 정보" :aria-expanded="info" @click="info = !info"><UserIcon name="info" /></button>
      </header>
      <div v-if="room.state === 'invited'" class="identity">
        <h2>{{ title(room) }}</h2>
        <p>그룹 대화에 초대받았어요. 수락하면 대화를 볼 수 있어요.</p>
        <button class="primary" @click="accept">수락</button>
        <button class="secondary" @click="leave">거절</button>
      </div>
      <div v-else ref="log" class="messages" role="log" @scroll.passive="onScroll" aria-label="대화 내용">
        <div v-if="hasMore" ref="sentinel" class="older">
          <button v-if="olderFailed" type="button" class="secondary small" @click="older">다시 시도</button>
          <span v-else class="spinner" role="status" aria-label="이전 메시지를 불러오는 중"></span>
        </div>
        <div v-if="opening" class="loading opening" role="status" aria-label="대화를 불러오는 중"><i v-for="n in 6" :key="n" class="skeleton"></i></div>
        <div v-else-if="!hasMore" class="identity">
          <UserAvatar :handle="lead(room).handle" :name="lead(room).nickname" :src="lead(room).avatar_url || ''" /><h2>{{ title(room) }}</h2>
          <p>{{ messages.length || sending.length ? subtitle(room) : '첫 메시지를 보내 보세요.' }}</p>
          <a v-if="room.kind === 'direct'" class="secondary small" :href="'#/profile/' + lead(room).handle">프로필 보기</a>
        </div>
        <template v-for="(item, index) in messages" :key="item.seq">
          <time v-if="needsStamp(messages[index - 1]?.created_at, item.created_at)" class="stamp" :datetime="item.created_at">{{ stamp(item.created_at) }}</time>
          <p v-if="isNotice(item)" class="notice">{{ noticeText(item) }}</p>
          <div v-else :id="'message-' + item.id" class="bubble" :class="{ out: mine(item), deleted: item.message_type === 'deleted', active: active === item.id, joined: sameTurn(messages[index - 1], item), follows: sameTurn(item, messages[index + 1]) }" :title="time(item.created_at)" @click="active = item.id">
            <a v-if="!mine(item) && item.sender" :href="'#/profile/' + item.sender.handle" :aria-label="item.sender.handle + ' 프로필'"><UserAvatar :handle="item.sender.handle" :name="item.sender.nickname" :src="item.sender.avatar_url || ''" /></a>
            <form v-if="editing === item.id && item.message_type === 'text'" class="message-edit" @submit.prevent="changeMessage(item)" @keydown.esc.prevent="cancelEdit">
              <textarea :ref="element => { editInput = element }" v-model="editText" aria-label="메시지 수정" maxlength="1000" rows="2" required />
              <div class="row">
                <button type="button" :disabled="pending" @click="cancelEdit">취소</button>
                <button :disabled="pending || !editText.trim()">저장</button>
              </div>
            </form>
            <template v-else>
              <div class="said">
                <small v-if="room.kind === 'group' && !mine(item) && !sameTurn(messages[index - 1], item)" class="sender">{{ nameOf(item) }}</small>
                <component :is="loaded(item.reply_to.id) ? 'button' : 'div'" v-if="item.reply_to" :type="loaded(item.reply_to.id) ? 'button' : null" class="quoted"
                  @click="loaded(item.reply_to.id) && showOriginal(item.reply_to.id)">
                  <small>{{ replyTitle(item) }}</small><span>{{ replyText(item.reply_to) }}</span>
                </component>
                <a v-if="item.message_type === 'post_share' && shared[item.ref_id]" class="shared" :href="'#/post/' + item.ref_id">
                  <div v-if="shared[item.ref_id].author" class="row"><UserAvatar :handle="shared[item.ref_id].author.handle" :name="shared[item.ref_id].author.nickname" :src="shared[item.ref_id].author.avatar_url || ''" /><b>{{ shared[item.ref_id].author.handle }}</b></div>
                  <PostMedia :post="shared[item.ref_id]" thumbnail />
                  <p>{{ shared[item.ref_id].title }}</p>
                </a>
                <small v-else-if="item.message_type === 'post_share'">볼 수 없는 게시물이에요.</small>
                <div v-if="hasMedia(item)" class="media-bubble">
                  <p v-if="failedMedia.has(item.id)" class="text">첨부를 불러오지 못했어요.</p>
                  <button v-else-if="item.message_type === 'image'" type="button" class="photo" aria-label="사진 크게 보기" @click="zoomed = chat.attachmentUrl(room.id, item.id)"><img :src="chat.attachmentUrl(room.id, item.id)" alt="" @load="keepDown" @error="failedMedia.add(item.id)"></button>
                  <video v-else :src="chat.attachmentUrl(room.id, item.id)" controls playsinline preload="metadata" aria-label="채팅에 첨부된 동영상" @loadedmetadata="index === messages.length - 1 && scrollDown()" @error="failedMedia.add(item.id)" />
                  <p v-if="item.body" class="text">{{ item.body }}</p>
                </div>
                <p v-else-if="stickerLabel(item)" class="sticker emoji" role="img" :aria-label="stickerLabel(item) + ' 스티커'">{{ item.body }}</p>
                <p v-else-if="item.body" class="text">{{ item.body }}</p>
                <div v-if="item.message_type !== 'deleted' && item.reactions?.length" class="chips">
                  <button v-for="entry in item.reactions" :key="entry.reaction" type="button" class="reaction-chip"
                    :aria-label="REACTIONS[entry.reaction].label + ' 공감 ' + entry.count + '개'"
                    :aria-pressed="item.my_reaction === entry.reaction" :disabled="reactionPending"
                    @click="changeReaction(item, entry.reaction)"><span class="emoji">{{ REACTIONS[entry.reaction].symbol }}</span>{{ entry.count > 1 ? entry.count : '' }}</button>
                </div>
              </div>
              <MessageTools v-if="item.message_type !== 'deleted'" :message="item" :mine="mine(item)" :pending="pending || reactionPending"
                @react="changeReaction(item, $event)" @reply="startReply(item)" @copy="copyMessage(item)" @edit="startEdit(item)" @unsend="changeMessage(item, true)" />
            </template>
          </div>
        </template>
        <div v-for="entry in sending" :key="entry.payload.client_request_id" class="bubble out unsent">
          <div class="said">
            <small v-if="entry.payload.reply_to_id">답장</small>
            <p class="text">{{ entry.payload.body }}</p>
            <template v-if="entry.state === 'failed'">
              <small role="alert" class="error">보내지 못했어요. {{ entry.reason }}</small>
              <div class="row">
                <button type="button" class="secondary small" @click="resend(entry)">다시 보내기</button>
                <button type="button" class="secondary small" @click="discard(entry)">삭제</button>
              </div>
            </template>
            <small v-else-if="!entry.onWire" role="status">연결되면 보낼게요.</small>
          </div>
        </div>
      </div>
      <div v-if="replying" class="replying row">
        <div class="grow"><small role="status">{{ mine(replying) ? '나' : nameOf(replying) }}에게 답장 보내는 중</small><p>{{ replyText(replying) }}</p></div>
        <button type="button" aria-label="답장 취소" @click="cancelReply"><UserIcon name="close" /></button>
      </div>
      <div v-if="attachment" class="attachment-preview row">
        <video v-if="attachment.isVideo" :src="attachment.url" muted playsinline preload="metadata" aria-hidden="true" />
        <img v-else :src="attachment.url" alt="선택한 사진 미리보기">
        <div class="attachment-details">
          <b>{{ attachment.file.name }}</b>
          <small>{{ attachment.isVideo ? '동영상' : '사진' }} · {{ fileSize.format(attachment.file.size / 1024) }} KB</small>
        </div>
        <button type="button" :disabled="uploading" @click="removeAttachment">첨부 취소</button>
      </div>
      <p v-if="copied" class="copied" role="status">메시지를 복사했어요.</p>
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <p v-if="uploading" class="attachment-status" role="status">첨부를 보내고 있어요.</p>
      <div v-if="stickersOpen" id="chat-stickers" class="stickers row" role="group" aria-label="보낼 스티커 선택" @keydown.esc.stop.prevent="closeStickers">
        <button v-for="(sticker, index) in stickers" :key="sticker.symbol" :ref="element => { if (index === 0) stickerFirst = element }" type="button" class="emoji" :disabled="uploading" :aria-label="sticker.label + ' 스티커 보내기'" @click="send(sticker.symbol)">{{ sticker.symbol }}</button>
      </div>
      <form v-if="room.state === 'joined'" class="row composer bare-field" @submit.prevent="send()">
        <input ref="fileInput" type="file" accept="image/jpeg,image/png,image/webp,video/mp4,.mp4" hidden @change="pickAttachment">
        <button ref="attachButton" type="button" class="attach-button" aria-label="사진 또는 동영상 첨부" :disabled="uploading" @click="fileInput?.click()"><UserIcon name="photo" /></button>
        <button ref="stickerButton" type="button" class="attach-button" aria-label="스티커 선택" :aria-expanded="stickersOpen" :aria-controls="stickersOpen ? 'chat-stickers' : undefined" :disabled="uploading || !!attachment" @click="toggleStickers"><UserIcon name="smile" /></button>
        <input ref="textInput" v-model="text" :placeholder="attachment ? '설명 추가…' : '메시지 입력…'" aria-label="메시지 입력" maxlength="1000" :disabled="uploading" @keydown.esc="replying && cancelReply()">
        <button class="row" :disabled="uploading || (!attachment && !text.trim())"><UserIcon name="send" />보내기</button>
      </form>
    </div>
    <RoomInfo v-if="room && info" :key="room.id" :room="room" :me="me" :pending="pending" :error="error"
      @close="info = false" @muted="session.unreadMessages = countUnread(rooms)" @invite="modal = 'invite'" @blocked="blocked" @leave="leave" @remove="deleteRoom" />
    <ImageViewer v-if="zoomed" :src="zoomed" alt="채팅에 첨부된 사진" @close="zoomed = ''" />
    <div v-if="!room && opening" class="loading opening ahead" role="status" aria-label="대화를 불러오는 중"><i v-for="n in 6" :key="n" class="skeleton"></i></div>
    <div v-if="!room && !contact" class="blank">
      <i><UserIcon name="messages" /></i>
      <h2>내 메시지</h2>
      <p>친구나 그룹에 사진과 메시지를 보내 보세요.</p>
      <button class="primary" @click="modal = 'new'">메시지 보내기</button>
    </div>
    <NewMessageModal v-if="modal" :mode="modal" :room="modal === 'invite' ? room : null" :suggestions="suggestions" @close="modal = ''" @done="created" />
  </section>
</template>

<style scoped>
.messenger { height: 100dvh; display: grid; grid-template-columns: minmax(0,1fr); color: #000; background: white; --edge: var(--line); }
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
.count.quiet { background: #8e8e8e; }
.off { flex: none; width: 16px; color: var(--muted); }
.small { min-height: 32px; padding: 4px 12px; font-size: 13px; }
.room-list, .chat { display: flex; flex-direction: column; min-height: 0; min-width: 0; }
.room-list { width: min(100%, 720px); margin-inline: auto; }
.open .room-list, .blank, .ahead { display: none; }
.room-list .error { margin: 0 24px 8px; }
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
.wait { padding: 12px; }
.wait .round { flex: none; width: 50px; height: 50px; }
.wait i { width: 40%; height: 12px; }
.wait i + i { width: 70%; margin-top: 8px; }
.person p { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; font-size: 13px; }
.identity { display: grid; justify-items: center; gap: 8px; padding: 30px 16px; --size: 88px; text-align: center; }
.messages { padding: 20px; min-height: 0; }
.chat form { flex: none; }
.shared { display: block; width: 244px; max-width: 100%; background: white; border: 1px solid var(--line); border-radius: 18px; overflow: hidden; --size: 30px; }
.shared .row, .shared p { padding: 10px 14px; font-size: 13px; }
.older { display: grid; place-items: center; height: 56px; }
.opening:not(.ahead) { display: grid; }
.opening { gap: 14px; width: 100%; padding: 20px; }
.opening i { width: 34%; height: 40px; border-radius: 20px; }
.opening i:nth-child(3n) { justify-self: end; width: 26%; }
.opening i:nth-child(3n + 2) { width: 48%; }
.chat .error { margin: 0 16px 8px; }
.composer { gap: 4px; padding: 0 12px 0 4px; flex: none; }
.composer input { min-width: 0; }
.composer button { flex: none; }
.attach-button { width: 44px; display: grid; place-items: center; }
.stickers { flex-wrap: wrap; align-self: flex-start; margin: 0 16px 8px; border: 1px solid var(--line); border-radius: 16px; padding: 4px; }
.stickers button { width: 44px; height: 44px; border-radius: 10px; font-size: 25px; }
.stickers button:hover, .stickers button:focus-visible { background: #efefef; }
.attachment-preview { flex: none; gap: 12px; border: 1px solid var(--line); border-radius: 16px; margin: 0 16px 8px; padding: 8px; }
.attachment-preview img, .attachment-preview video { width: 54px; height: 54px; border-radius: 8px; object-fit: cover; background: #efefef; }
.attachment-details { flex: 1; min-width: 0; }
.attachment-details b, .attachment-details small { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.attachment-preview button { min-height: 44px; flex: none; padding: 0 8px; font-size: 13px; }
.attachment-status { margin: 0 16px 8px; color: var(--muted); font-size: 13px; }
.identity .row { justify-content: center; --size: 28px; }
.stamp, .notice { display: block; text-align: center; color: var(--muted); font-size: 12px; }
.stamp { margin: 20px auto 12px; }
.notice { margin: 10px auto; padding: 0 16px; overflow-wrap: anywhere; }
.chat { position: relative; }
.chat header [aria-expanded=true] :deep(svg) { fill: currentColor; }
.chat header [aria-expanded=true] :deep(.mark) { stroke: white; }
.copied { position: absolute; z-index: 2; bottom: 84px; left: 50%; translate: -50% 0; padding: 8px 16px; border-radius: 10px; background: #202623; color: white; font-size: 13px; }
.bubble { position: relative; display: flex; align-items: end; gap: 8px; margin-bottom: 14px; --size: 28px; }
/* 이어 보낸 메시지는 붙여 두고, 프로필 사진은 묶음의 마지막에만 보여 준다. */
.bubble.follows { margin-bottom: 2px; }
.bubble > a { min-width: 0; min-height: 0; }
.bubble.follows > a { visibility: hidden; }
.bubble:has(.chips) > a { margin-bottom: 20px; }
.sender { padding: 0 12px; }
.bubble.out { flex-direction: row-reverse; }
.said { display: flex; flex-direction: column; align-items: flex-start; gap: 4px; min-width: 0; max-width: min(72%, 560px); }
.out .said { align-items: flex-end; }
.bubble .text { max-width: 100%; padding: 8px 14px; background: #efefef; border-radius: 20px; font-size: 15px; line-height: 1.4; white-space: pre-wrap; overflow-wrap: anywhere; }
.out .text { background: var(--blue); color: white; }
.bubble:not(.out).joined .said > .text { border-top-left-radius: 5px; }
.bubble:not(.out).follows .said > .text { border-bottom-left-radius: 5px; }
.out.joined .said > .text { border-top-right-radius: 5px; }
.out.follows .said > .text { border-bottom-right-radius: 5px; }
.unsent .text { opacity: .6; }
.unsent .error { margin: 0; }
.deleted .text { background: #efefef; color: var(--muted); }
.quoted { display: block; max-width: 100%; padding: 6px 12px; border-left: 3px solid var(--line); border-radius: 4px; text-align: left; color: var(--muted); font-size: 13px; }
.out .quoted { border-left: 0; border-right: 3px solid var(--line); text-align: right; }
.quoted small, .quoted span { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.replying { flex: none; gap: 8px; margin: 0 16px 8px; padding: 8px 4px 0 12px; border-top: 1px solid var(--line); }
.replying .grow { min-width: 0; }
.replying p { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 13px; }
.replying button { width: 44px; height: 44px; flex: none; display: grid; place-items: center; }
.replying svg { width: 18px; }
.emoji { font-family: 'Apple Color Emoji', 'Segoe UI Emoji', 'Noto Color Emoji', sans-serif; }
.sticker { padding: 2px 0; font-size: 42px; line-height: 1.3; }
.media-bubble { max-width: min(100%, 360px); overflow: hidden; border-radius: 16px; background: #efefef; }
/* 사진은 원래 비율 그대로 두고, 재생 단추가 있는 동영상만 고정된 틀에 넣는다. */
.media-bubble .photo { display: block; min-width: 0; min-height: 0; cursor: zoom-in; }
.media-bubble img { display: block; min-width: 96px; min-height: 96px; max-width: 100%; max-height: 360px; object-fit: cover; }
.media-bubble video { display: block; width: 360px; max-width: 100%; max-height: 300px; aspect-ratio: 16 / 10; object-fit: contain; background: #242424; }
.media-bubble .text { border-radius: 0; }
/* 공감은 말풍선 아래쪽에 살짝 걸치게 둔다. */
.chips { position: relative; display: flex; flex-wrap: wrap; max-width: 100%; gap: 4px; margin: -10px 8px 4px; }
.chips .reaction-chip { display: inline-flex; align-items: center; gap: 4px; min-width: 32px; min-height: 26px; padding: 0 7px; justify-content: center; border: 2px solid white; border-radius: 99px; background: #efefef; font-size: 12px; }
.reaction-chip[aria-pressed=true] { background: #dfe9ff; }
/* 마우스를 올리거나, 터치 화면에서 누른 메시지에만 도구를 보여 준다. 키보드 포커스는 MessageTools가 처리한다. */
@media (hover: hover) and (pointer: fine) {
  .bubble:hover :deep(.tools) { opacity: 1; }
}
@media (hover: none) {
  .bubble:not(.active) :deep(.tools:not(.open)) { pointer-events: none; }
  .bubble.active :deep(.tools) { opacity: 1; }
}
form { border: 1px solid var(--line); margin-bottom: 16px; transition: border-color .15s; }
form:focus-within { border-color: #a8a8a8; }
.finder:focus-within { background: #e6e6e6; }
form button { color: var(--blue); font-weight: 700; min-height: 44px; gap: 6px; }
form button svg { width: 19px; }
/* 수정할 때는 말풍선 자리에 회색 한 겹만 둔다. */
.chat .message-edit { width: min(100%, 420px); margin: 0; padding: 10px 16px 0; border-color: transparent; border-radius: 22px; background: #efefef; }
.message-edit textarea { display: block; padding: 0; border: 0; background: transparent; resize: none; }
.message-edit .row { justify-content: flex-end; gap: 16px; }
.message-edit button { font-size: 13px; }
.message-edit button[type=button] { color: var(--muted); }
.chat .back { display: grid; place-items: center; width: 44px; height: 44px; flex: none; }
/* 넓은 화면에서는 목록과 대화를 나란히 둔다. */
@media (min-width: 960px) {
  .messenger { grid-template-columns: 360px minmax(0,1fr); }
  .room-list, .open .room-list { display: flex; width: 100%; border-right: 1px solid var(--edge); }
  .chat .back { display: none; }
  .ahead { display: grid; align-content: start; padding-top: 96px; }
  .blank { display: grid; place-content: center; justify-items: center; gap: 8px; padding: 24px; text-align: center; }
  .blank i { display: grid; place-items: center; width: 96px; height: 96px; margin-bottom: 8px; border-radius: 50%; background: #f3f5f7; }
  .blank i svg { width: 44px; height: 44px; }
  .blank h2 { font-size: 20px; }
  .blank p { margin-bottom: 8px; color: var(--muted); }
}
/* 상세 정보는 자리가 넉넉하면 대화 옆에, 좁으면 대화 대신 보여 준다. */
@media (max-width: 1199px) { .informed .chat { display: none; } }
@media (min-width: 1200px) {
  .messenger.informed { grid-template-columns: minmax(280px, 360px) minmax(0,1fr) 340px; }
  .informed .chat { border-right: 1px solid var(--edge); }
}
@media(max-width: 720px) {
  .messenger { height: calc(100dvh - 57px - env(safe-area-inset-bottom)); }
  header { padding: 8px; }
}
</style>
