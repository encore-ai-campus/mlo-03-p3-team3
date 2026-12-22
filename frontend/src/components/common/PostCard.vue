<script setup>
import { computed, ref } from 'vue'
import { posts, people, safety, REPORT_REASONS, timeAgo } from '../../api/user'
import { session } from '../../stores/session'
import UserAvatar from './UserAvatar.vue'
import UserIcon from './UserIcon.vue'
import PostMedia from './PostMedia.vue'
import MentionMenu from './MentionMenu.vue'
import MentionText from './MentionText.vue'

const props = defineProps({ post: { type: Object, required: true }, detail: Boolean })
const emit = defineEmits(['removed'])
const item = ref({ ...props.post })
const comment = ref('')
const commentField = ref(null)
const menu = ref('')
const target = ref(null)
const editing = ref(null)
const comments = ref([])
const nextCursor = ref(null)
const error = ref('')
const busy = ref(false)
const author = computed(() => item.value.author)
const mine = computed(() => item.value.is_mine ?? author.value?.handle === session.user?.handle)
const body = computed(() => item.value.content ?? item.value.excerpt)

async function attempt(action) {
  error.value = ''
  try {
    return await action()
  } catch (err) {
    error.value = err.message
  }
}
async function loadComments(more = false) {
  const page = await attempt(() => posts.comments(item.value.id, more ? nextCursor.value : undefined))
  if (!page) return
  comments.value = more ? [...comments.value, ...page.items] : page.items
  nextCursor.value = page.next_cursor
}
if (props.detail) loadComments()

async function like() {
  const on = !item.value.liked_by_me
  item.value.liked_by_me = on
  item.value.like_count += on ? 1 : -1
  const ok = await attempt(() => posts.like(item.value.id, on).then(() => true))
  if (!ok) {
    item.value.liked_by_me = !on
    item.value.like_count += on ? -1 : 1
  }
}
async function bookmark() {
  const on = !item.value.bookmarked_by_me
  item.value.bookmarked_by_me = on
  const ok = await attempt(() => posts.bookmark(item.value.id, on).then(() => true))
  if (!ok) item.value.bookmarked_by_me = !on
}
async function submit() {
  const text = comment.value.trim()
  if (!text || busy.value) return
  busy.value = true
  const saved = await attempt(() => editing.value
    ? posts.editComment(editing.value.id, text)
    : posts.comment(item.value.id, text))
  busy.value = false
  if (!saved) return
  if (editing.value) comments.value = comments.value.map(entry => entry.id === saved.id ? saved : entry)
  else {
    item.value.comment_count += 1
    if (props.detail) comments.value.push(saved)
  }
  editing.value = null
  comment.value = ''
}
async function removeComment(entry) {
  if (await attempt(() => posts.removeComment(entry.id).then(() => true))) {
    comments.value = comments.value.filter(other => other.id !== entry.id)
    item.value.comment_count -= 1
    editing.value = null
    comment.value = ''
  }
}
async function report(reason) {
  const body = target.value
    ? { target_type: 'comment', target_id: target.value.id, reason_code: reason }
    : { target_type: 'post', target_id: item.value.id, reason_code: reason }
  try {
    await safety.report(body)
    menu.value = '신고해 주셔서 감사합니다'
  } catch (err) {
    menu.value = err.status === 409 ? '이미 신고한 항목입니다.' : err.message
  }
}
async function block() {
  if (await attempt(() => people.block(author.value.handle, true).then(() => true))) {
    menu.value = ''
    emit('removed', item.value.id)
    if (props.detail) location.hash = '/home'
  }
}
async function removePost() {
  if (await attempt(() => posts.remove(item.value.id).then(() => true))) {
    menu.value = ''
    emit('removed', item.value.id)
    if (props.detail) location.hash = '/home'
  }
}
</script>

<template>
  <article :class="{ detail }">
    <div class="row author">
      <a v-if="author" class="row" :href="'#/profile/' + author.handle"><UserAvatar :handle="author.handle" :name="author.nickname" :src="author.avatar_url || ''" /><b>{{ author.handle }}</b></a>
      <b v-else class="muted">알 수 없는 작성자</b>
      <span class="muted">· {{ timeAgo(item.created_at) }}{{ item.is_edited ? ' · 수정됨' : '' }}</span>
      <span v-if="item.status === 'hidden'" class="danger">숨김 처리됨</span>
      <button class="more" aria-label="게시물 옵션" @click="target = null; menu = '게시물 옵션'">•••</button>
    </div>
    <PostMedia :post="item" class="photo" @dblclick="item.liked_by_me || like()" />
    <div class="copy">
      <a v-if="author" :href="'#/profile/' + author.handle"><b>{{ author.handle }}</b></a>
      <a :href="'#/post/' + item.id"><strong>{{ item.title }}</strong></a>
      <p><MentionText :text="body" /></p>
      <a v-for="tag in item.tags" :key="tag" class="tag" :href="'#/search/' + encodeURIComponent('#' + tag)">#{{ tag }} </a>
    </div>
    <div class="actions">
      <div class="row">
        <button aria-label="좋아요" :aria-pressed="item.liked_by_me" :disabled="item.status !== 'active'" @click="like"><UserIcon name="heart" /></button>
        <a :href="'#/post/' + item.id" aria-label="댓글 보기"><UserIcon name="comment" /></a>
        <button aria-label="저장" :aria-pressed="item.bookmarked_by_me" @click="bookmark"><UserIcon name="saved" /></button>
      </div>
      <b>좋아요 {{ item.like_count }}개</b>
    </div>
    <div class="comments">
      <a v-if="!detail" class="muted" :href="'#/post/' + item.id">댓글 {{ item.comment_count }}개 모두 보기</a>
      <template v-else>
        <div v-for="entry in comments" :key="entry.id" class="row reply">
          <template v-if="entry.author">
            <UserAvatar :handle="entry.author.handle" :name="entry.author.nickname" :src="entry.author.avatar_url || ''" />
            <p>
              <a :href="'#/profile/' + entry.author.handle"><b>{{ entry.author.handle }}</b></a> <MentionText :text="entry.content" />
              <br><small>{{ timeAgo(entry.created_at) }}</small>
              <template v-if="entry.is_mine">
                <button @click="editing = entry; comment = entry.content">수정</button>
                <button @click="removeComment(entry)">삭제</button>
              </template>
              <button v-else @click="target = entry; menu = '신고'">신고</button>
            </p>
          </template>
          <p v-else class="muted">{{ entry.status === 'deleted' ? '삭제된 댓글입니다.' : '숨김 처리된 댓글입니다.' }}</p>
        </div>
        <button v-if="nextCursor" class="muted" @click="loadComments(true)">댓글 더 보기</button>
      </template>
    </div>
    <form class="row" @submit.prevent="submit">
      <input ref="commentField" v-model="comment" maxlength="500" placeholder="댓글 달기" aria-label="댓글 달기" :disabled="item.status !== 'active'">
      <button class="blue" :disabled="!comment.trim() || busy">{{ editing ? '수정' : '게시' }}</button>
      <MentionMenu v-model="comment" :field="commentField" up />
    </form>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <div v-if="menu" class="shade" @click.self="menu = ''" @keydown.esc.prevent="menu = ''">
      <section class="dialog" :class="{ options: menu === '게시물 옵션' }" role="dialog" aria-modal="true" :aria-label="menu">
        <h2 v-if="menu !== '게시물 옵션'">{{ menu }}</h2>
        <template v-if="menu === '게시물 옵션'">
          <template v-if="mine">
            <a :href="'#/edit/' + item.id">수정</a>
            <button class="danger" @click="menu = '게시물을 삭제할까요?'">삭제</button>
          </template>
          <template v-else-if="author">
            <button class="danger" @click="menu = '신고'">신고</button>
            <button class="danger" @click="menu = '차단'">차단</button>
          </template>
          <a :href="'#/post/' + item.id" @click="menu = ''">게시물로 이동</a>
        </template>
        <template v-else-if="menu === '신고'">
          <p>신고하는 이유를 선택해 주세요.</p>
          <button v-for="[code, label] in REPORT_REASONS" :key="code" @click="report(code)">{{ label }}</button>
        </template>
        <template v-else-if="menu === '차단'">
          <p>{{ author.handle }}님과 서로 팔로우가 해제되고 글과 프로필이 보이지 않아요.</p>
          <button class="danger" @click="block">차단하기</button>
        </template>
        <button v-else-if="menu === '게시물을 삭제할까요?'" class="danger" @click="removePost">삭제</button>
        <button class="secondary" @click="menu = ''">{{ menu === '게시물 옵션' ? '취소' : '닫기' }}</button>
      </section>
    </div>
  </article>
</template>

<style scoped>
article { display: flex; flex-direction: column; border-bottom: 1px solid var(--line); padding-bottom: 12px; gap: 8px; }
.author { --size: 32px; min-height: 44px; gap: 8px; }
.more { margin-left: auto; }
.photo { border-radius: 4px; }
.actions { order: 1; }
.actions .row { gap: 4px; }
.actions button:last-child { margin-left: auto; }
.actions button:first-child[aria-pressed=true] { color: var(--like); }
.actions [aria-pressed=true] svg { fill: currentColor; }
.copy, .comments, form, .error { order: 2; }
.copy strong { margin-left: 8px; }
.copy p { white-space: pre-wrap; }
.tag { color: #00376b; }
.comments p { padding: 8px 0; }
.reply { align-items: start; --size: 32px; padding: 8px 0; }
.reply p { padding: 0; }
.comments button { margin-left: 8px; font-size: 12px; color: var(--muted); }
form { position: relative; }
form input { flex: 1; padding: 5px 0; border: 0; background: white; }
.dialog { text-align: center; }
.dialog button { min-height: 36px; }
.dialog.options { width: min(400px, 100%); padding: 0; gap: 0; }
.options > * { display: grid; place-items: center; min-height: 48px; border-radius: 0; background: white; }
.options > * + * { border-top: 1px solid var(--line); }
.options .danger { font-weight: 700; }
@media(max-width: 919px) {
  .detail > :not(.photo) { padding-inline: 12px; }
}
@media(min-width: 920px) {
  .detail { display: grid; grid-template-columns: minmax(0, 800px) minmax(320px, 30%); grid-template-rows: auto auto 1fr auto auto; border: 1px solid var(--line); padding: 0 16px 0 0; column-gap: 18px; }
  .detail .author { min-height: 62px; border-bottom: 1px solid var(--line); }
  .detail .copy { margin: 12px 0; max-height: 26dvh; overflow: auto; }
  .detail form { border-top: 1px solid var(--line); min-height: 54px; }
  .detail .photo { grid-area: 1 / 1 / 6 / 2; align-self: center; }
  .detail .actions { order: 3; padding: 10px 0; border-top: 1px solid var(--line); }
  .detail form { order: 4; }
  .detail .comments { max-height: 40dvh; overflow: auto; }
}
</style>
