<script setup>
import { computed, onMounted, ref } from 'vue'
import { chat, collectPages, discovery, otherName, people } from '../../api/user'
import { session } from '../../stores/session'
import { useEscape } from '../../composables/escape'
import UserAvatar from '../../components/common/UserAvatar.vue'

// mode=new: 1명이면 1:1, 2명 이상이면 그룹(나 포함 최대 20명). mode=invite: 기존 그룹에 초대.
const props = defineProps({
  mode: { type: String, default: 'new' },
  room: { type: Object, default: null },
  suggestions: { type: Array, default: () => [] },
})
const emit = defineEmits(['close', 'done'])
const MAX_OTHERS = 19
const query = ref('')
const found = ref([])
const searching = ref(false)
const picked = ref([])
const title = ref('')
const busy = ref(false)
const error = ref('')
const input = ref(null)
let timer = null

const me = session.user.handle
const members = computed(() => new Set((props.room?.members || [])
  .filter(member => member.state !== 'left').map(member => member.user.handle)))
const limit = computed(() => props.mode === 'invite' ? MAX_OTHERS + 1 - members.value.size : MAX_OTHERS)
// 추천: 맞팔로우한 사람을 먼저, 그다음 최근 1:1 대화 상대(중복 제거)
const mutuals = ref([])
const loadingMutuals = ref(true)
async function loadMutuals() {
  try {
    const [following, followers] = await Promise.all([
      collectPages(cursor => people.following(me, cursor)),
      collectPages(cursor => people.followers(me, cursor)),
    ])
    const back = new Set(followers.map(user => user.handle))
    mutuals.value = following.filter(user => back.has(user.handle))
  } catch {
    mutuals.value = []
  } finally {
    loadingMutuals.value = false
  }
}
const suggested = computed(() => {
  const seen = new Map()
  for (const user of [...mutuals.value, ...props.suggestions]) if (!seen.has(user.handle)) seen.set(user.handle, user)
  return [...seen.values()]
})
const candidates = computed(() => (query.value.trim() ? found.value : suggested.value)
  .filter(user => user.handle !== me && !members.value.has(user.handle)))
const group = computed(() => props.mode === 'invite' || picked.value.length > 1)
const action = computed(() => props.mode === 'invite'
  ? `초대 보내기 (${picked.value.length}명)`
  : group.value ? `그룹 만들고 초대 보내기 (${picked.value.length + 1}명)` : '채팅')

function lookup() {
  clearTimeout(timer)
  const q = query.value.trim()
  if (!q) {
    found.value = []
    return
  }
  timer = setTimeout(async () => {
    searching.value = true
    try {
      found.value = await discovery.suggestPeople(q, 20)
    } catch {
      found.value = []
    } finally {
      searching.value = false
    }
  }, 250)
}
const isPicked = user => picked.value.some(item => item.handle === user.handle)
function toggle(user) {
  error.value = ''
  if (isPicked(user)) picked.value = picked.value.filter(item => item.handle !== user.handle)
  else if (picked.value.length >= limit.value) error.value = '그룹 대화는 나를 포함해 최대 20명까지예요.'
  else picked.value = [...picked.value, user]
}

async function submit() {
  if (!picked.value.length || busy.value) return
  busy.value = true
  error.value = ''
  const handles = picked.value.map(user => user.handle)
  try {
    if (props.mode === 'invite') {
      await chat.invite(props.room.id, handles)
      emit('done', props.room.id)
    } else {
      const room = group.value
        ? await chat.group(title.value.trim() || undefined, handles)
        : await chat.open(handles)
      emit('done', room.id)
    }
  } catch (err) {
    error.value = err.status === 403 ? '차단 관계인 회원이 있어 대화를 만들 수 없어요.' : err.message
  } finally {
    busy.value = false
  }
}
useEscape(() => emit('close'))
onMounted(() => input.value.focus())
loadMutuals()
</script>

<template>
  <div class="shade" @click.self="emit('close')">
    <section class="modal" role="dialog" aria-modal="true" :aria-label="mode === 'invite' ? '사람 초대하기' : '새 메시지'">
      <header class="row"><h2 class="grow">{{ mode === 'invite' ? '사람 초대하기' : '새 메시지' }}</h2><button aria-label="닫기" @click="emit('close')">×</button></header>
      <label class="row to bare-field">
        <b>받는 사람:</b>
        <span v-for="user in picked" :key="user.handle" class="chip">{{ user.handle }}<button :aria-label="user.handle + ' 빼기'" @click="toggle(user)">×</button></span>
        <input ref="input" v-model="query" class="grow" placeholder="검색..." aria-label="받는 사람 검색" @input="lookup">
      </label>
      <div v-if="mode === 'new' && group" class="name">
        <label><span>그룹 이름 <small>(선택)</small></span><input v-model="title" maxlength="50" placeholder="예: 스터디 모임"></label>
        <small>그룹은 나를 포함해 최대 20명까지 만들 수 있어요. 초대받은 사람이 수락해야 대화에 들어와요.</small>
      </div>
      <div class="people">
        <h3>{{ query.trim() ? '검색 결과' : '추천' }}</h3>
        <div v-if="searching || (!query.trim() && loadingMutuals)" class="loading" role="status" aria-label="계정을 불러오는 중">
          <div v-for="n in 4" :key="n" class="row wait"><span class="skeleton round"></span><span class="grow"><i class="skeleton"></i><i class="skeleton"></i></span></div>
        </div>
        <p v-else-if="query.trim() && !candidates.length" class="muted">계정을 찾지 못했어요.</p>
        <p v-else-if="!candidates.length" class="muted">이름이나 핸들로 대화할 사람을 찾아 보세요.</p>
        <button v-for="user in candidates" :key="user.handle" class="row person" :aria-pressed="isPicked(user)" @click="toggle(user)">
          <UserAvatar :handle="user.handle" :name="user.nickname" :src="user.avatar_url || ''" />
          <span class="grow who">
            <span>{{ otherName(user) || user.handle }}</span>
            <small v-if="otherName(user)">{{ user.handle }}</small>
          </span>
          <i class="check" aria-hidden="true">{{ isPicked(user) ? '✓' : '' }}</i>
        </button>
      </div>
      <p v-if="error" role="alert">{{ error }}</p>
      <button class="primary submit" :disabled="!picked.length || busy" @click="submit">{{ busy ? '만드는 중…' : action }}</button>
    </section>
  </div>
</template>

<style scoped>
.modal { background: white; width: min(548px, 100%); max-height: 80dvh; border-radius: 12px; display: flex; flex-direction: column; overflow: hidden; }
header { padding: 4px 8px 4px 16px; border-bottom: 1px solid var(--line); }
header h2 { font-size: 16px; text-align: center; padding-left: 40px; }
header button { font-size: 22px; }
.to { flex-wrap: wrap; padding: 8px 16px; border-bottom: 1px solid var(--line); gap: 8px; }
.to input { border: 0; background: transparent; padding: 6px 0; min-width: 120px; }
.chip { display: inline-flex; align-items: center; gap: 2px; background: #e0f1ff; color: var(--blue); font-weight: 700; font-size: 13px; border-radius: 999px; padding: 2px 4px 2px 12px; }
.chip button { min-width: 24px; min-height: 24px; font-size: 14px; }
.name { display: grid; gap: 6px; padding: 12px 16px; border-bottom: 1px solid var(--line); }
.name label { display: grid; gap: 6px; font-weight: 700; font-size: 13px; }
.name input { border-radius: 8px; font-weight: 400; }
.people { overflow: auto; flex: 1; padding: 8px 0; }
h3 { font-size: 14px; padding: 8px 16px; }
.people > p { padding: 8px 16px; }
.person { width: 100%; padding: 8px 16px; text-align: left; --size: 44px; }
.wait { padding: 8px 16px; }
.wait .round { flex: none; width: 44px; height: 44px; }
.wait i { width: 45%; height: 12px; }
.wait i + i { width: 25%; margin-top: 8px; }
.person:hover { background: #f5f5f5; opacity: 1; }
.who { display: grid; line-height: 1.35; }
.who > span { font-size: 15px; }
.who small { font-size: 14px; }
.check { width: 24px; height: 24px; border-radius: 50%; border: 2px solid var(--line); display: grid; place-items: center; font-style: normal; color: white; font-size: 13px; font-weight: 700; flex: none; }
.person[aria-pressed=true] .check { background: var(--blue); border-color: var(--blue); }
[role=alert] { margin: 0 16px 8px; }
.submit { margin: 8px 16px 16px; min-height: 44px; }
</style>
