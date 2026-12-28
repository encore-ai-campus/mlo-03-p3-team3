<script setup>
import { computed, reactive, ref } from 'vue'
import { ads, posts } from '../../api/user'
import { session } from '../../stores/session'
import { useInfiniteScroll } from '../../composables/infinite'
import PostMedia from '../../components/common/PostMedia.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import { blockedPosts, BODY_MAX, DAYS, draftFrom, HEADLINE_MAX } from './promotion'

const props = defineProps({ param: { type: String, required: true }, items: { type: Array, required: true } })
const emit = defineEmits(['sent'])
const picking = props.param === 'new'
const blocked = computed(() => blockedPosts(props.items))
const list = ref([])
const cursor = ref(null)
const loading = ref(true)
const post = ref(null)
const draft = reactive({ headline: '', body: '', audience: 'all', days: 7 })
const busy = ref(false)
const sent = ref(false)
const error = ref('')
const me = session.user

async function loadList(more = false) {
  loading.value = true
  error.value = ''
  try {
    const page = await posts.byUser(me.handle, more ? cursor.value : undefined)
    list.value.push(...page.items.filter(item => item.status === 'active'))
    cursor.value = page.next_cursor
  } catch (err) {
    error.value = err.message
  } finally {
    loading.value = false
  }
}
async function loadPost() {
  try {
    const found = await posts.get(props.param)
    if (!found.is_mine || found.status !== 'active') error.value = '내가 쓴 공개 게시물만 홍보할 수 있어요.'
    else if (blocked.value.has(found.id)) error.value = '이미 홍보하고 있는 게시물이에요.'
    else {
      post.value = found
      Object.assign(draft, draftFrom(found, props.items.find(item => item.post_id === found.id && item.state === 'rejected')))
    }
  } catch (err) {
    error.value = err.status === 404 ? '게시물을 찾을 수 없어요. 삭제됐는지 확인해 주세요.' : err.message
  } finally {
    loading.value = false
  }
}
if (picking) loadList()
else loadPost()
const { sentinel } = useInfiniteScroll(() => {
  if (picking && !loading.value && !error.value && cursor.value) loadList(true)
}, loading)

async function submit() {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await ads.promote({ post_id: post.value.id, ...draft })
    sent.value = true
  } catch (err) {
    error.value = err.status === 422 ? '제목과 설명을 확인해 주세요. 공백만으로는 낼 수 없어요.' : err.message
  } finally {
    busy.value = false
  }
}
function finish() {
  emit('sent')
  location.hash = '/ads'
}
</script>
<template>
  <section v-if="picking" class="pick">
    <a class="back" href="#/ads"><UserIcon name="back" />광고</a>
    <header>
      <div><h1>어떤 게시물을 홍보할까요?</h1><p class="muted">새로 올리고 싶으면 게시물을 먼저 만든 뒤 여기에서 고르세요.</p></div>
      <a class="secondary" href="#/create">새 게시물 만들기</a>
    </header>
    <p v-if="error" role="alert">{{ error }} <button class="blue" @click="loadList(Boolean(list.length))">다시 시도</button></p>
    <div class="tiles">
      <component :is="blocked.has(item.id) ? 'div' : 'a'" v-for="item in list" :key="item.id" :href="blocked.has(item.id) ? undefined : '#/ads/' + item.id" :class="{ off: blocked.has(item.id) }">
        <PostMedia :post="item" thumbnail />
        <strong>{{ item.title }}</strong>
        <small>{{ blocked.has(item.id) ? '광고 ' + blocked.get(item.id) : `좋아요 ${item.like_count}, 댓글 ${item.comment_count}` }}</small>
      </component>
    </div>
    <p v-if="!loading && !error && !list.length" class="empty muted">아직 올린 게시물이 없어요. 새 게시물을 먼저 만들어 주세요.</p>
    <div ref="sentinel" class="sentinel"><span v-if="loading" class="spinner" role="status" aria-label="불러오는 중"></span></div>
  </section>

  <section v-else-if="sent" class="center empty done">
    <h1>검토를 시작했어요</h1>
    <p>운영자가 승인하면 광고 관리에서 시작할 수 있어요.</p>
    <button class="primary" @click="finish">낸 광고 보기</button>
  </section>

  <section v-else class="write">
    <a class="back" href="#/ads/new"><UserIcon name="back" />게시물 다시 고르기</a>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="loading" class="muted" role="status">불러오는 중…</p>
    <div v-else-if="post" class="columns">
      <form @submit.prevent="submit">
        <h1>광고 내용</h1>
        <label for="ad-headline">제목 <small>{{ draft.headline.length }}/{{ HEADLINE_MAX }}</small></label>
        <input id="ad-headline" v-model="draft.headline" :maxlength="HEADLINE_MAX" required>
        <label for="ad-body">설명 <small>{{ draft.body.length }}/{{ BODY_MAX }}</small></label>
        <textarea id="ad-body" v-model="draft.body" rows="4" :maxlength="BODY_MAX" required></textarea>
        <fieldset>
          <legend>누구에게 보여 줄까요?</legend>
          <label class="option"><input v-model="draft.audience" type="radio" value="all"><span><b>모두에게</b>tmi를 쓰는 누구에게나 보여 줘요.</span></label>
          <label class="option" :class="{ off: !post.tags.length }"><input v-model="draft.audience" type="radio" value="interest" :disabled="!post.tags.length"><span><b>이 글의 태그에 관심 있는 사람</b>{{ post.tags.length ? '#' + post.tags.join(' #') + ' 글을 최근에 좋아한 사람에게 보여 줘요.' : '태그가 있는 게시물에서 고를 수 있어요.' }}</span></label>
        </fieldset>
        <fieldset>
          <legend>며칠 동안 보여 줄까요?</legend>
          <div class="days"><label v-for="day in DAYS" :key="day"><input v-model="draft.days" type="radio" name="days" :value="day"><span>{{ day }}일</span></label></div>
          <p class="muted">승인된 뒤 광고를 시작한 때부터 세요.</p>
        </fieldset>
        <button class="primary" :disabled="busy">{{ busy ? '보내는 중…' : '검토 요청하기' }}</button>
      </form>
      <aside aria-label="광고 미리보기">
        <article>
          <div class="row who"><UserAvatar :handle="me.handle" :name="me.nickname" :src="me.avatar_url || ''" /><span><b>{{ me.handle }}</b><small>광고</small></span></div>
          <PostMedia :post="post" thumbnail />
          <p class="cta">게시물 보기 <span aria-hidden="true">›</span></p>
          <div class="copy"><b>{{ draft.headline || '제목' }}</b><p>{{ draft.body || '설명' }}</p></div>
        </article>
      </aside>
    </div>
  </section>
</template>
<style scoped>
.pick, .write { width: min(100%, 940px); margin: 8px auto; }
.back { display: inline-flex; align-items: center; gap: 8px; min-height: 44px; font-weight: 700; }
.back svg { width: 20px; }
header { display: flex; align-items: flex-end; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin: 8px 0 20px; }
header .muted { font-size: 14px; }
.tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(180px, 1fr)); gap: 20px 12px; }
.tiles > * { min-width: 0; }
.tiles .media { border-radius: 8px; }
.tiles > * > strong { display: block; margin-top: 8px; overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.off { opacity: .5; }
.done { display: grid; justify-items: center; gap: 8px; margin-top: 16dvh; }
.done .primary { margin-top: 12px; }
.columns { display: grid; grid-template-columns: minmax(0, 1fr) 380px; gap: 56px; align-items: start; margin-top: 8px; }
form { display: grid; }
form > label { display: flex; justify-content: space-between; align-items: baseline; margin: 18px 0 6px; font-weight: 700; }
form > :is(input, textarea) { padding: 12px 14px; border-radius: 8px; background: white; font-size: 16px; }
fieldset { min-width: 0; margin: 28px 0 0; padding: 0; border: 0; }
legend { padding: 0; margin-bottom: 10px; font-weight: 700; }
fieldset .muted { margin-top: 8px; font-size: 13px; }
.option { display: flex; gap: 12px; padding: 14px 16px; border-radius: 12px; box-shadow: inset 0 0 0 1px var(--line); cursor: pointer; }
.option + .option { margin-top: 8px; }
.option:has(:checked) { box-shadow: inset 0 0 0 2px var(--blue); background: #f5f9ff; }
.option b { display: block; }
.option span { color: #6b6b6b; }
.option b { color: black; }
.option input { flex: none; width: 20px; height: 20px; margin: 1px 0 0; accent-color: var(--blue); }
.days { display: flex; gap: 8px; }
.days label { position: relative; flex: 1; }
.days input { position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: pointer; }
.days span { display: grid; place-items: center; min-height: 44px; border-radius: 8px; box-shadow: inset 0 0 0 1px var(--line); font-weight: 700; }
.days :checked + span { box-shadow: inset 0 0 0 2px var(--blue); background: #f5f9ff; color: #0757db; }
.days :focus-visible + span { outline: 2px solid #262626; outline-offset: 2px; }
form > .primary { min-height: 48px; margin-top: 32px; font-size: 15px; }
aside { position: sticky; top: 24px; padding: 28px; border-radius: 12px; background: #f5f5f5; }
article { overflow: hidden; border-radius: 12px; background: white; box-shadow: 0 8px 24px rgb(0 0 0 / .06); }
.who { padding: 12px 14px; }
.who span:last-child { display: grid; line-height: 1.35; }
.cta { display: flex; justify-content: space-between; padding: 12px 14px; background: #0757db; color: white; font-weight: 700; }
.copy { padding: 12px 14px 16px; }
.copy p { white-space: pre-line; }
@media(max-width: 900px) {
  .columns { grid-template-columns: minmax(0, 1fr); gap: 32px; }
  aside { position: static; padding: 16px; }
}
@media(max-width: 480px) { .tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
</style>
