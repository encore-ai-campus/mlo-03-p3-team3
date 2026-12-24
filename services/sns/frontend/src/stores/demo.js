import { computed, reactive, watch } from 'vue'

function profile(handle, name, bio = '') {
  return {
    handle, nickname: name, bio, recent: [], personalized_ads: false,
    following: [], blocked: [], saved: [], notifications: true,
  }
}

function sample(id, author, scene, title, content, tags, time, count) {
  return { id, author, scene, title, content, tags, time, count, likes: [], comments: [], images: [] }
}

const initial = {
  current: '',
  users: [
    { ...profile('jimin_tmi', '지민', '출퇴근길에 본 것들 기록'), following: ['harin_night'], recent: ['harin_night', '#야간버스', '조기축구 장갑', 'taeo_map'] },
    profile('seoyeon_log', '서연', 'doyun_kick님이 팔로우합니다'),
    profile('taeo_map', '태오', '#야간버스 글 작성자'),
    profile('minjae_cook', '민재', '회원님을 위한 추천'),
    profile('doyun_kick', '도윤', '#축구 인기 작성자'),
    profile('harin_night', '하린', '밤의 도시와 대중교통'),
  ],
  posts: [
    sample(1, 'harin_night', 'bus', '야간버스 N26 타는 사람 있나요',
      '자정 넘어 홍대에서 기다리는 중인데 배차가 20분이 넘네요. 막차 놓치면 다들 뭐 타고 가세요?',
      ['야간버스', '심야교통'], '12분', 24),
    sample(2, 'minjae_cook', 'text', '삼각김밥은 컵라면 국물에 반만 말아야 맛있다',
      '나머지 반은 그냥 먹어야 식감이 살아요. 편의점 야식 조합 공유합니다.',
      ['편의점', '야식'], '41분', 17),
    sample(3, 'doyun_kick', 'soccer', '영하 3도 조기축구 후기',
      '공 차다가 손이 얼어서 스로인을 못 했다는 게 오늘의 TMI. 장갑은 필수입니다.',
      ['축구', '조기축구'], '1시간 · 수정됨', 51),
    sample(4, 'jimin_tmi', 'snow', '첫눈 내린 날', '퇴근길이 온통 하얗게 변했어요.', ['첫눈'], '2시간', 18),
    sample(5, 'jimin_tmi', 'cafe', '동네 카페', '오늘은 창가에서 한 잔.', ['카페'], '어제', 9),
    sample(6, 'jimin_tmi', 'city', '도시의 밤', '집으로 돌아가는 길', ['야경'], '어제', 11),
    sample(7, 'seoyeon_log', 'food', '오늘의 저녁', '든든하게 먹고 산책하기.', ['일상'], '어제', 7),
    sample(8, 'harin_night', 'text', '막차 놓치고 첫차까지 버틴 썰', '심야에 문 여는 가게를 찾아다녔어요.', ['막차'], '어제', 63),
    sample(9, 'harin_night', 'city', '서울의 밤', '버스 창밖으로 보이는 도시', ['야경'], '어제', 47),
    sample(10, 'harin_night', 'food', '야식 한 그릇', '오늘도 무사히 퇴근', ['야식'], '2일', 31),
    sample(11, 'harin_night', 'text', '심야 편의점 알바생이 말하는 인기 메뉴', '따뜻한 어묵과 컵라면', ['편의점'], '2일', 88),
    sample(12, 'harin_night', 'snow', '눈 오는 날', '첫눈이 왔어요.', ['첫눈'], '3일', 32),
    sample(13, 'harin_night', 'cafe', '카페에서', '따뜻한 라떼', ['카페'], '3일', 14),
    sample(14, 'harin_night', 'text', '심야버스 환승은 몇 시까지 될까', '늦은 밤의 버스 이야기', ['야간버스'], '4일', 19),
    sample(15, 'harin_night', 'soccer', '주말 운동', '친구들과 함께 축구', ['축구'], '5일', 12),
  ],
  messages: [
    { id: 1, sender: 'minjae_cook', recipient: 'jimin_tmi', content: '이 조합 꼭 먹어 봐요!', read: true },
    { id: 2, sender: 'jimin_tmi', recipient: 'doyun_kick', content: '다음 주에 같이 가요.', read: true },
    { id: 3, sender: 'seoyeon_log', recipient: 'jimin_tmi', content: '사진 너무 예쁘다!', read: true },
    { id: 4, sender: 'jimin_tmi', recipient: 'harin_night', post: 1, content: '이 글 보고 정류장 찾았어요.', read: true },
    { id: 5, sender: 'harin_night', recipient: 'jimin_tmi', content: '다행이네요!', read: true },
    { id: 6, sender: 'harin_night', recipient: 'jimin_tmi', content: '어제 야간버스 잘 타셨어요?', read: false },
  ],
  reports: [],
  events: [{ id: 1, target: 'jimin_tmi', actor: 'harin_night', text: '게시글을 좋아합니다.', post: 4 }],
}
initial.posts[0].comments = [
  { id: 1, author: 'doyun_kick', content: 'N26은 그래도 양반이에요. 저는 N61 30분 기다려 봤어요.', time: '9분' },
  { id: 2, author: 'seoyeon_log', content: '택시 앱 두 개 동시에 켜 두면 그나마 잡혀요.', time: '7분' },
  { id: 3, author: 'taeo_map', content: '심야버스 노선도 정리해 둔 게 있어요. 프로필에 올려 둘게요.', time: '5분' },
  { id: 4, author: 'jimin_tmi', content: '저도 어제 같은 정류장에 있었어요.', time: '2분' },
]
initial.posts[2].likes.push('jimin_tmi')

export function search(value) {
  if (!value.trim()) return
  me.value.recent = [value, ...me.value.recent.filter(item => item !== value)].slice(0, 8)
  location.hash = '/search/' + encodeURIComponent(value)
}

const key = 'tmi.user-preview.v1'
export const state = reactive(initial)
export const loadStatus = reactive({ error: false })

export function restorePreview() {
  try {
    const saved = sessionStorage.getItem(key)
    if (saved) {
      const data = JSON.parse(saved)
      const lists = ['users', 'posts', 'messages', 'reports', 'events']
      if (!lists.every(name => Array.isArray(data[name]))) {
        throw new Error('저장된 목록 형식이 올바르지 않습니다.')
      }
      Object.assign(state, data)
    }
    loadStatus.error = false
  } catch {
    loadStatus.error = true
  }
}
restorePreview()
export const storageWarning = reactive({ message: '' })
watch(state, () => {
  if (loadStatus.error) return
  try {
    sessionStorage.setItem(key, JSON.stringify(state))
    storageWarning.message = ''
  } catch {
    storageWarning.message = '탭 저장 공간이 부족합니다. 새로고침하면 최근 변경이 사라질 수 있습니다.'
  }
}, { deep: true })

export const account = handle => state.users.find(user => user.handle === handle)
export const me = computed(() => account(state.current))
export const visible = handle => {
  const other = account(handle)
  return other && me.value && !me.value.blocked.includes(handle) && !other.blocked.includes(state.current)
}
export const people = computed(() => state.users.filter(user => visible(user.handle)))
export const posts = computed(() => state.posts.filter(post => visible(post.author)))
export function addComment(post, content) {
  post.comments.push({ id: crypto.randomUUID(), author: state.current, content })
  notify(post.author, '댓글을 남겼습니다.', post.id)
}

export function deleteComment(post, comment) {
  post.comments = post.comments.filter(item => item.id !== comment.id || item.author !== state.current)
}
export const topics = computed(() => {
  const counts = new Map()
  for (const tag of posts.value.flatMap(post => post.tags)) counts.set(tag, (counts.get(tag) || 0) + 1)
  return [...counts].sort((a, b) => b[1] - a[1])
})

export function toggle(list, value) {
  const index = list.indexOf(value)
  if (index === -1) list.push(value)
  else list.splice(index, 1)
}

export function notify(target, text, post) {
  if (target === state.current || !account(target)?.notifications) return
  state.events.unshift({ id: crypto.randomUUID(), actor: state.current, target, text, post })
}

export function follow(user) {
  toggle(me.value.following, user.handle)
  if (me.value.following.includes(user.handle)) notify(user.handle, '회원님을 팔로우합니다.')
}

export async function changePassword(current, password) {
  const user = me.value
  if (await fingerprint(current, user.salt) !== user.digest) throw new Error('현재 비밀번호가 맞지 않아요.')
  const salt = crypto.randomUUID()
  const digest = await fingerprint(password, salt)
  Object.assign(user, { salt, digest })
}

export function block(user) {
  me.value.blocked.push(user.handle)
  me.value.following = me.value.following.filter(handle => handle !== user.handle)
  user.following = user.following.filter(handle => handle !== state.current)
}

export const inbox = computed(() => state.messages.filter(item =>
  (item.sender === state.current || item.recipient === state.current)
  && visible(item.sender) && visible(item.recipient)))
export const alerts = computed(() => state.events.filter(item =>
  item.target === state.current && visible(item.actor)))

async function fingerprint(password, salt) {
  const encoder = new TextEncoder()
  const material = await crypto.subtle.importKey('raw', encoder.encode(password), 'PBKDF2', false, ['deriveBits'])
  const bits = await crypto.subtle.deriveBits({
    name: 'PBKDF2', hash: 'SHA-256', salt: encoder.encode(salt), iterations: 600000,
  }, material, 256)
  return btoa(String.fromCharCode(...new Uint8Array(bits)))
}

export async function signup({ email, password, handle, nickname, agreements }) {
  const address = email.toLowerCase()
  if (state.users.some(user => user.email === address || user.handle === handle)) {
    throw new Error('이미 사용 중인 이메일 또는 핸들입니다.')
  }
  const salt = crypto.randomUUID()
  const digest = await fingerprint(password, salt)
  state.users.push({ ...profile(handle, nickname), agreements, email: address, salt, digest })
}

export async function login({ email, password }) {
  const user = state.users.find(entry => entry.email === email.toLowerCase())
  if (!user || await fingerprint(password, user.salt) !== user.digest) {
    throw new Error('이메일 또는 비밀번호를 확인해 주세요.')
  }
  return user.handle
}
