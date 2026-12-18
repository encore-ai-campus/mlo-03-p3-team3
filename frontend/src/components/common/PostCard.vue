<script setup>
import { computed, ref } from 'vue'
import { state, me, account, toggle, visible, block, follow, notify, addComment, deleteComment } from '../../stores/demo'
import UserAvatar from './UserAvatar.vue'
import UserIcon from './UserIcon.vue'
import PostMedia from './PostMedia.vue'

const props = defineProps({ post: { type: Object, required: true }, detail: Boolean })
const comment = ref('')
const menu = ref('')
const target = ref(null)
const editing = ref(null)
const mine = computed(() => props.post.author === state.current)
const comments = computed(() => props.post.comments.filter(item => visible(item.author)))

function like() {
  toggle(props.post.likes, state.current)
  if (props.post.likes.includes(state.current)) notify(props.post.author, '게시글을 좋아합니다.', props.post.id)
}
function submit() {
  if (!comment.value.trim()) return
  if (editing.value) {
    editing.value.content = comment.value.trim()
    editing.value = null
  } else {
    addComment(props.post, comment.value.trim())
  }
  comment.value = ''
}
function report(reason) {
  const key = target.value ? 'comment:' + target.value.id : 'post:' + props.post.id
  if (state.reports.some(item => item.key === key && item.by === state.current)) {
    menu.value = '이미 신고한 항목입니다.'
    return
  }
  state.reports.unshift({ key, by: state.current, reason, title: target.value?.content || props.post.title })
  menu.value = '신고해 주셔서 감사합니다'
}
function removePost() {
  state.posts.splice(state.posts.indexOf(props.post), 1)
  if (props.detail) location.hash = '/home'
}
</script>

<template>
  <article :class="{ detail }">
    <div class="row author">
      <a class="row" :href="'#/profile/' + post.author"><UserAvatar :handle="post.author" /><b>{{ post.author }}</b></a>
      <span class="muted">· {{ post.time }}</span>
      <button v-if="!mine && !me.following.includes(post.author)" class="blue" @click="follow(account(post.author))">팔로우</button>
      <button class="more" aria-label="게시물 옵션" @click="target = null; menu = '게시물 옵션'">•••</button>
    </div>
    <PostMedia :post="post" class="photo" @dblclick="like" />
    <div class="copy">
      <a :href="'#/profile/' + post.author"><b>{{ post.author }}</b></a>
      <a :href="'#/post/' + post.id"><strong>{{ post.title }}</strong></a>
      <p>{{ post.content }}</p>
      <a v-for="tag in post.tags" :key="tag" class="tag" :href="'#/search/' + encodeURIComponent('#' + tag)">#{{ tag }} </a>
    </div>
    <div class="actions">
      <div class="row">
        <button aria-label="좋아요" :aria-pressed="post.likes.includes(state.current)" @click="like"><UserIcon name="heart" /></button>
        <a :href="'#/post/' + post.id" aria-label="댓글 보기"><UserIcon name="comment" /></a>
        <button aria-label="저장" :aria-pressed="me.saved.includes(post.id)" @click="toggle(me.saved, post.id)"><UserIcon name="saved" /></button>
      </div>
      <b>좋아요 {{ post.count + post.likes.length }}개</b>
    </div>
    <div class="comments">
      <a v-if="!detail" class="muted" :href="'#/post/' + post.id">댓글 {{ comments.length }}개 모두 보기</a>
      <template v-else>
        <div v-for="item in comments" :key="item.id" class="row reply">
          <UserAvatar :handle="item.author" />
          <p>
          <a :href="'#/profile/' + item.author"><b>{{ item.author }}</b></a> {{ item.content }}
          <br><small>{{ item.time || '방금' }}</small>
          <template v-if="item.author === state.current">
            <button @click="editing = item; comment = item.content">수정</button>
            <button @click="deleteComment(post, item); editing = null; comment = ''">삭제</button>
          </template>
          <button v-else @click="target = item; menu = '신고'">신고</button>
          </p>
        </div>
      </template>
    </div>
    <form class="row" @submit.prevent="submit">
      <input v-model="comment" maxlength="500" placeholder="댓글 달기" aria-label="댓글 달기">
      <button class="blue" :disabled="!comment.trim()">{{ editing ? '수정' : '게시' }}</button>
    </form>
    <div v-if="menu" class="shade" @click.self="menu = ''" @keydown.esc="menu = ''">
      <section class="dialog" :class="{ options: menu === '게시물 옵션' }" role="dialog" aria-modal="true" :aria-label="menu">
        <h2 v-if="menu !== '게시물 옵션'">{{ menu }}</h2>
        <template v-if="menu === '게시물 옵션'">
          <template v-if="mine">
            <a :href="'#/edit/' + post.id">수정</a>
            <button class="danger" @click="menu = '게시물을 삭제할까요?'">삭제</button>
          </template>
          <template v-else>
            <button class="danger" @click="menu = '신고'">신고</button>
            <button class="danger" @click="menu = '차단'">차단</button>
            <button v-if="me.following.includes(post.author)" @click="follow(account(post.author)); menu = ''">팔로우 취소</button>
          </template>
          <a :href="'#/post/' + post.id" @click="menu = ''">게시물로 이동</a>
        </template>
        <template v-else-if="menu === '신고'">
          <p>신고하는 이유를 선택해 주세요.</p>
          <button v-for="reason in ['스팸', '괴롭힘 또는 비방', '사칭', '기타']" :key="reason" @click="report(reason)">{{ reason }}</button>
        </template>
        <template v-else-if="menu === '차단'">
          <p>{{ post.author }}님과 서로 팔로우가 해제되고 글과 프로필이 보이지 않아요.</p>
          <button class="danger" @click="block(account(post.author))">차단하기</button>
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
.copy, .comments, form { order: 2; }
.copy strong { margin-left: 8px; }
.copy p { white-space: pre-wrap; }
.tag { color: #00376b; }
.comments p { padding: 8px 0; }
.reply { align-items: start; --size: 32px; padding: 8px 0; }
.reply p { padding: 0; }
.comments button { margin-left: 8px; font-size: 12px; color: var(--muted); }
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
