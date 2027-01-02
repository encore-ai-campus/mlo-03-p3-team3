<script setup>
import { computed, nextTick, ref, toRef, watch } from 'vue'
import { posts, people, safety, REPORT_REASONS, timeAgo } from '../../api/user'
import { session } from '../../stores/session'
import UserAvatar from './UserAvatar.vue'
import UserIcon from './UserIcon.vue'
import RepostIcon from './RepostIcon.vue'
import PostMedia from './PostMedia.vue'
import ProfileHover from './ProfileHover.vue'
import CommentRow from './CommentRow.vue'
import CommentSkeleton from './CommentSkeleton.vue'
import MentionMenu from './MentionMenu.vue'
import MentionText from './MentionText.vue'
import { inlineTags } from './mention'
import { dropReplyTag, swapReplyTag } from './reply'
import { contentType, useCover, useExposure } from '../../composables/exposure'

const props = defineProps({
  post: { type: Object, required: true },
  detail: Boolean,
  // 어느 목록의 몇 번째 글인지. 보인 시간을 잴 때 쓴다.
  surface: { type: String, required: true },
  position: { type: Number, default: null },
  // 추천 글에 달린 내 관심 태그
  interest: { type: String, default: '' },
})
const emit = defineEmits(['removed', 'unwanted'])
// 목록의 글을 그대로 쓴다. 복사하면 여기서 누른 것이 목록에 남지 않아 돌아왔을 때 사라진다.
const item = toRef(props, 'post')
const comment = ref('')
const menu = ref('')
// 댓글 옵션을 연 댓글이 답글이면 그 위의 댓글. 삭제할 때 답글 수를 고치는 데 쓴다.
const targetRoot = ref(null)
const target = ref(null)
const editing = ref(null)
const comments = ref([])
const commentsLoading = ref(false)
// 원댓글 id별로 펼친 답글: { open, items, cursor, loaded, loading }
const threads = ref({})
// 답글을 남기는 중인 대상: { id, handle, rootId }
const replying = ref(null)
const input = ref(null)
const list = ref(null)
const nextCursor = ref(null)
const error = ref('')
const busy = ref(false)
const deletePending = ref(false)
const deleteError = ref('')
const deleteConfirm = ref(null)
const author = computed(() => item.value.author)
const mine = computed(() => item.value.is_mine ?? author.value?.handle === session.user?.handle)
// 광고의 반응을 모으는 글이다. 내용은 광고주 사이트에서만 고친다.
const isAd = computed(() => item.value.status === 'ad')
// 서버가 리포스트를 알려 줄 때만 버튼과 숫자를 보여 준다. 이 값이 없는 서버에는 기능이 없다.
const repostable = computed(() => !isAd.value && item.value.reposted_by_me != null)
const open = computed(() => isAd.value || item.value.status === 'active')
const body = computed(() => item.value.content ?? item.value.excerpt)
// 제목은 계정 이름 옆에 적는다. 본문 첫머리를 그대로 옮긴 제목은 따로 적지 않는다.
const showTitle = computed(() => {
  const title = (item.value.title || '').replace(/\s*(…|\.\.\.)$/, '')
  return !!title && !(body.value || '').startsWith(title)
})
// 피드에서는 긴 본문을 접어 두고, 더 보기를 누르면 그 자리에서 펼친다.
const unfolded = ref(false)
async function unfold() {
  // 목록은 본문 앞부분만 준다. 전체를 받아 오지 못하면 게시물 화면으로 보낸다.
  if (item.value.content == null) {
    try { item.value.content = (await posts.get(item.value.id)).content }
    catch { location.hash = '/post/' + item.value.id; return }
  }
  unfolded.value = true
}
// 본문에 #으로 적은 태그는 본문에서 누를 수 있으므로, 아래 태그 줄에는 따로 붙인 것만 보여 준다.
const extraTags = computed(() => {
  const written = inlineTags(body.value)
  return (item.value.tags || []).filter(tag => !written.includes(tag))
})
// 접힌 글은 첫 줄의 앞부분만 보여 주고, 그 뒤에 바로 "… 더 보기"를 잇는다.
const FOLD = 60
const shown = computed(() => {
  if (!long.value) return body.value
  const first = (body.value || '').split('\n')[0].replace(/\s*(…|\.\.\.)$/, '')
  if (first.length <= FOLD) return first.trimEnd()
  // 언급이나 태그 가운데에서 자르면 다른 이름으로 이어지므로, 잘린 낱말은 통째로 뺀다.
  const cut = first.slice(0, FOLD)
  return (/\s/.test(first[FOLD]) ? cut : cut.replace(/[@#]\S*$/, '')).trimEnd()
})
const long = computed(() => !props.detail && !(unfolded.value && item.value.content != null) && ((body.value || '').length > 90 || (body.value || '').split('\n').length > 2
  || (item.value.content == null && /(…|\.\.\.)$/.test(body.value || ''))))
const card = ref(null)
const exposure = useExposure(card, () => ({
  post_id: item.value.id, content_type: contentType(item.value), surface: props.surface, position: props.position,
  feed_request_id: props.post.feed_request_id,
}))
useCover(() => menu.value)
// 새 탭으로 열면 다른 이용이라 잇지 않는다.
function opening(event) {
  if (props.detail || event.metaKey || event.ctrlKey || event.shiftKey) return
  if (event.target.closest?.('a')?.hash === '#/post/' + item.value.id) exposure.open()
}

async function attempt(action) {
  error.value = ''
  try {
    return await action()
  } catch (err) {
    error.value = err.message
  }
}
async function loadComments(more = false) {
  commentsLoading.value = true
  const page = await attempt(() => posts.comments(item.value.id, more ? nextCursor.value : undefined))
  commentsLoading.value = false
  if (!page) return
  comments.value = more ? merge(comments.value, page.items) : page.items
  nextCursor.value = page.next_cursor
}
if (props.detail) loadComments()

// 방금 단 댓글은 먼저 보여 주므로, 이어 불러온 쪽에 같은 댓글이 있으면 한 번만 남긴다.
function merge(list, items) {
  const byId = new Map([...list, ...items].map(entry => [entry.id, entry]))
  return [...byId.values()].sort((a, b) => a.created_at.localeCompare(b.created_at) || a.id - b.id)
}
async function loadReplies(root, more = false) {
  threads.value[root.id] ??= { open: true, items: [], cursor: null, loaded: false, loading: false }
  const thread = threads.value[root.id]
  thread.open = true
  if (thread.loading || (thread.loaded && !more)) return
  thread.loading = true
  const page = await attempt(() => posts.replies(root.id, more ? thread.cursor : undefined))
  thread.loading = false
  if (!page) return
  thread.items = merge(thread.items, page.items)
  thread.cursor = page.next_cursor
  thread.loaded = true
}
function startReply(entry, root) {
  // 수정하던 글은 답글 내용이 아니므로 비운다.
  const draft = editing.value ? '' : comment.value
  editing.value = null
  comment.value = swapReplyTag(draft, replying.value?.handle, entry.author.handle).slice(0, 500)
  replying.value = { id: entry.id, handle: entry.author.handle, rootId: root.id }
  nextTick(() => {
    input.value?.focus()
    input.value?.setSelectionRange(comment.value.length, comment.value.length)
  })
}
function cancelReply() {
  comment.value = dropReplyTag(comment.value, replying.value?.handle)
  replying.value = null
  input.value?.focus()
}
function startEdit(entry) {
  replying.value = null
  editing.value = entry
  comment.value = entry.content
  nextTick(() => input.value?.focus())
}
function resetForm() {
  editing.value = null
  replying.value = null
  comment.value = ''
}

// 방금 누른 좋아요만 하트가 튄다. 이미 좋아요한 글을 불러올 때는 튀지 않는다.
const burst = ref(false)
async function like() {
  const on = !item.value.liked_by_me
  burst.value = on
  item.value.liked_by_me = on
  item.value.like_count += on ? 1 : -1
  const ok = await attempt(() => posts.like(item.value.id, on, exposure.current()).then(() => true))
  if (!ok) {
    item.value.liked_by_me = !on
    item.value.like_count += on ? -1 : 1
  }
}
async function bookmark() {
  const on = !item.value.bookmarked_by_me
  item.value.bookmarked_by_me = on
  const ok = await attempt(() => posts.bookmark(item.value.id, on, exposure.current()).then(() => true))
  if (!ok) item.value.bookmarked_by_me = !on
}
const turns = ref(0)
let reposting = false
// 화면은 바로 바꾸고 요청은 하나씩 보낸다. 빠르게 여러 번 눌러도 마지막에 누른 상태로 끝난다.
async function repost() {
  let saved = !!item.value.reposted_by_me
  const others = Math.max(0, (item.value.repost_count || 0) - saved)
  const show = on => {
    item.value.reposted_by_me = on
    item.value.repost_count = others + on
  }
  show(!saved)
  if (!saved) turns.value++
  if (reposting) return
  reposting = true
  while (item.value.reposted_by_me !== saved) {
    const on = item.value.reposted_by_me
    const ok = await attempt(() => posts.repost(item.value.id, on, exposure.current()).then(() => true))
    if (ok) saved = on
    else show(saved)
  }
  reposting = false
}
async function submit() {
  const text = comment.value.trim()
  if (!text || busy.value) return
  busy.value = true
  const target = replying.value
  const saved = await attempt(() => editing.value
    ? posts.editComment(editing.value.id, text)
    : posts.comment(item.value.id, text, target?.id, exposure.current()))
  busy.value = false
  if (!saved) return
  if (editing.value) {
    const entries = saved.parent_id ? threads.value[saved.parent_id]?.items : comments.value
    const index = entries?.findIndex(entry => entry.id === saved.id) ?? -1
    if (index >= 0) entries[index] = saved
  } else {
    item.value.comment_count += 1
    if (saved.parent_id) await showReply(saved)
    else if (props.detail) comments.value.push(saved)
    // 목록이 길어도 방금 쓴 댓글이 보이게 한다.
    nextTick(() => list.value?.querySelector(`[data-comment="${saved.id}"]`)?.scrollIntoView({ block: 'nearest' }))
  }
  resetForm()
}
async function showReply(saved) {
  const root = comments.value.find(entry => entry.id === saved.parent_id)
  if (!root) return
  root.reply_count += 1
  await loadReplies(root)
  const thread = threads.value[root.id]
  thread.items = merge(thread.items, [saved])
}
async function removeComment(entry, root = null) {
  if (!await attempt(() => posts.removeComment(entry.id).then(() => true))) return
  item.value.comment_count -= 1
  if (root) {
    const thread = threads.value[root.id]
    thread.items = thread.items.filter(other => other.id !== entry.id)
    root.reply_count -= 1
  } else if (entry.reply_count) {
    // 다른 사람의 답글이 남아 있으므로 자리를 남긴다.
    Object.assign(entry, { status: 'deleted', content: null, author: null })
  } else {
    comments.value = comments.value.filter(other => other.id !== entry.id)
  }
  if ([editing.value?.id, replying.value?.id, replying.value?.rootId].includes(entry.id)) resetForm()
}
async function report(reason) {
  const body = target.value
    ? { target_type: 'comment', target_id: target.value.id, reason_code: reason }
    : isAd.value
      ? { target_type: 'user', target_handle: author.value.handle, reason_code: reason }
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
    exposure.end('removed')
    emit('removed', item.value.id, true)
  }
}
async function notInterested() {
  const seen = exposure.current()
  menu.value = ''
  if (!await attempt(() => posts.hide(item.value.id, true, seen).then(() => true))) return
  exposure.end('removed')
  emit('unwanted')
}
async function removePost() {
  if (deletePending.value) return
  deletePending.value = true
  deleteError.value = ''
  menuBox.value?.focus({ preventScroll: true })
  try {
    await posts.remove(item.value.id)
    menu.value = ''
    exposure.end('removed')
    emit('removed', item.value.id)
  } catch (err) {
    deleteError.value = err.message || '잠시 후 다시 시도해 주세요.'
    nextTick(() => deleteConfirm.value?.focus())
  } finally {
    deletePending.value = false
  }
}

function closeMenu() {
  if (deletePending.value) return
  menu.value = ''
  deleteError.value = ''
}

// 메뉴가 바뀔 때마다 포커스를 메뉴 안에 두어, Esc가 뒤의 게시물이 아니라 메뉴를 닫게 한다.
const menuBox = ref(null)
let opener = null
watch(menu, (now, before) => {
  if (!before) opener = document.activeElement
  if (now) menuBox.value?.focus()
  else opener?.focus({ preventScroll: true })
}, { flush: 'post' })
</script>

<template>
  <article ref="card" :class="{ detail, answering: replying }" @click.capture="opening">
    <p v-if="item.reposted_by" class="reposted muted"><UserIcon name="repost" /><span><a :href="'#/profile/' + item.reposted_by.handle">{{ item.reposted_by.handle }}</a> 님이 리포스트했어요</span></p>
    <div class="row author">
      <ProfileHover v-if="author" :handle="author.handle"><a class="row" :href="'#/profile/' + author.handle"><UserAvatar :handle="author.handle" :name="author.nickname" :src="author.avatar_url || ''" /><b>{{ author.handle }}</b></a></ProfileHover>
      <b v-else class="muted">알 수 없는 작성자</b>
      <span class="muted">· {{ timeAgo(item.created_at) }}{{ item.is_edited ? ' · 수정됨' : '' }}</span>
      <span v-if="isAd" class="muted">광고</span>
      <span v-if="item.status === 'hidden'" class="danger">숨김 처리됨</span>
      <button class="more" aria-label="게시물 옵션" @click="target = null; menu = '게시물 옵션'">•••</button>
    </div>
    <a v-if="interest" class="interest muted" :href="'#/search/' + encodeURIComponent('#' + interest)">내 관심 태그 #{{ interest }}</a>
    <PostMedia :post="item" class="photo" @dblclick="item.liked_by_me || like()" />
    <div class="copy">
      <template v-if="showTitle">
        <a v-if="author" :href="'#/profile/' + author.handle"><b>{{ author.handle }}</b></a>
        <strong>{{ item.title }}</strong>
      </template>
      <div class="text">
        <p><a v-if="!showTitle && author" class="by" :href="'#/profile/' + author.handle">{{ author.handle }}</a><MentionText :text="shown" :tags="item.tags" /><template v-if="long">…
          <button class="fold" type="button" @click="unfold">더 보기</button></template></p>
      </div>
      <a v-for="tag in long ? [] : extraTags" :key="tag" class="tag" :href="'#/search/' + encodeURIComponent('#' + tag)">#{{ tag }} </a>
    </div>
    <div class="actions">
      <div class="row">
        <button aria-label="좋아요" :class="{ burst }" :aria-pressed="item.liked_by_me" :disabled="!open" @click="like"><UserIcon name="heart" /></button>
        <span v-if="item.like_count" class="num" :aria-label="'좋아요 ' + item.like_count + '개'">{{ item.like_count }}</span>
        <a class="talk" :href="'#/post/' + item.id" :aria-label="item.comment_count ? '댓글 ' + item.comment_count + '개 보기' : '댓글 보기'"><UserIcon name="comment" /><span v-if="item.comment_count" class="num">{{ item.comment_count }}</span></a>
        <button v-if="repostable" class="repost" aria-label="리포스트" :aria-pressed="item.reposted_by_me" :disabled="mine || !open" @click="repost"><RepostIcon :on="item.reposted_by_me" :turns="turns" /></button>
        <span v-if="repostable && item.repost_count" class="num" :aria-label="'리포스트 ' + item.repost_count + '개'">{{ item.repost_count }}</span>
        <button aria-label="저장" :aria-pressed="item.bookmarked_by_me" @click="bookmark"><UserIcon name="saved" /></button>
      </div>
    </div>
    <div ref="list" class="comments">
      <template v-if="detail">
        <div v-if="commentsLoading && !comments.length && item.comment_count" class="loading" role="status" aria-label="댓글을 불러오는 중"><CommentSkeleton /></div>
        <div v-for="root in comments" :key="root.id">
          <CommentRow
            :entry="root"
            :can-reply="open"
            @reply="startReply(root, root)"
            @more="target = root; targetRoot = null; menu = '댓글 옵션'"
          />
          <div v-if="root.reply_count" class="replies">
            <template v-if="threads[root.id]?.open">
              <CommentRow
                v-for="entry in threads[root.id].items"
                :key="entry.id"
                :entry="entry"
                :can-reply="open && root.status === 'active'"
                @reply="startReply(entry, root)"
                @more="target = entry; targetRoot = root; menu = '댓글 옵션'"
              />
              <button v-if="threads[root.id].cursor" class="unfold" :disabled="threads[root.id].loading" @click="loadReplies(root, true)">답글 더 보기</button>
              <button class="unfold" aria-expanded="true" @click="threads[root.id].open = false">{{ threads[root.id].loading ? '불러오는 중…' : '답글 숨기기' }}</button>
            </template>
            <button v-else class="unfold" aria-expanded="false" @click="loadReplies(root)">답글 {{ root.reply_count }}개 모두 보기</button>
          </div>
        </div>
        <button v-if="nextCursor" class="unfold more-comments" :disabled="commentsLoading" @click="loadComments(true)">댓글 더 보기</button>
      </template>
    </div>
    <div v-if="detail" class="write">
      <p v-if="replying" class="replying" role="status">
        <span>{{ replying.handle }}님에게 답글 남기는 중</span>
        <button type="button" aria-label="답글 취소" @click="cancelReply">×</button>
      </p>
      <form class="row" @submit.prevent="submit">
        <UserAvatar v-if="detail && session.user" :handle="session.user.handle" :name="session.user.nickname" :src="session.user.avatar_url || ''" />
        <div class="field">
          <input ref="input" v-model="comment" maxlength="500" placeholder="댓글 달기" aria-label="댓글 달기" :disabled="!open">
          <button class="blue" :disabled="!comment.trim() || busy">{{ editing ? '수정' : '게시' }}</button>
        </div>
        <MentionMenu v-model="comment" :field="input" up />
      </form>
    </div>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <div v-if="menu" class="shade" @click.self="closeMenu" @keydown.esc.stop.prevent="closeMenu">
      <section ref="menuBox" tabindex="-1" class="dialog" :class="{ options: menu === '게시물 옵션' || menu === '댓글 옵션' }" role="dialog" aria-modal="true" :aria-label="menu">
        <h2 v-if="menu !== '게시물 옵션' && menu !== '댓글 옵션'">{{ menu }}</h2>
        <template v-if="menu === '게시물 옵션'">
          <template v-if="mine && !isAd">
            <a :href="'#/edit/' + item.id">수정</a>
            <button class="danger" @click="menu = '게시물을 삭제할까요?'">삭제</button>
          </template>
          <button v-if="surface === 'home_recommended' && !mine && !isAd" @click="notInterested">관심 없음</button>
          <template v-if="author && !mine">
            <button class="danger" @click="menu = '신고'">신고</button>
            <button class="danger" @click="menu = '차단'">차단</button>
          </template>
          <a :href="'#/post/' + item.id" @click="menu = ''">게시물로 이동</a>
        </template>
        <template v-else-if="menu === '댓글 옵션'">
          <template v-if="target.is_mine">
            <button v-if="target.status === 'active'" @click="menu = ''; startEdit(target)">수정</button>
            <button class="danger" @click="menu = ''; removeComment(target, targetRoot)">삭제</button>
          </template>
          <button v-else class="danger" @click="menu = '신고'">신고</button>
        </template>
        <template v-else-if="menu === '신고'">
          <p>신고하는 이유를 선택해 주세요.</p>
          <button v-for="[code, label] in REPORT_REASONS" :key="code" @click="report(code)">{{ label }}</button>
        </template>
        <template v-else-if="menu === '차단'">
          <p>{{ author.handle }}님과 서로 팔로우가 해제되고 글과 프로필이 보이지 않아요.</p>
          <button class="delete-confirm" @click="block">차단하기</button>
        </template>
        <template v-else-if="menu === '게시물을 삭제할까요?'">
          <p v-if="deleteError" class="delete-error" role="alert">게시물을 삭제하지 못했어요. {{ deleteError }}</p>
          <p v-if="deletePending" class="muted" role="status">게시물을 삭제하고 있어요.</p>
          <div class="delete-actions">
            <button type="button" class="secondary" :disabled="deletePending" @click="closeMenu">취소</button>
            <button ref="deleteConfirm" type="button" class="delete-confirm" :disabled="deletePending" @click="removePost">
              {{ deletePending ? '삭제 중…' : '삭제하기' }}
            </button>
          </div>
        </template>
        <button v-if="menu !== '게시물을 삭제할까요?'" class="secondary" @click="closeMenu">{{ menu === '게시물 옵션' || menu === '댓글 옵션' ? '취소' : '닫기' }}</button>
      </section>
    </div>
  </article>
</template>

<style scoped>
article { display: flex; flex-direction: column; border-bottom: 1px solid var(--line); padding-block: 8px 16px; gap: 8px; }
.author { --size: 32px; min-height: 44px; gap: 8px; }
.more { margin-left: auto; }
.interest { font-size: 12px; }
/* 리포스트한 사람은 글쓴이보다 작고 흐리게 적는다. 아이콘은 글쓴이 사진(32px)의 가운데에, 글자는 계정 이름의 시작에 맞춘다. */
.reposted { display: flex; align-items: center; gap: 12px; margin-bottom: -4px; }
.reposted svg { flex: none; width: 16px; height: 16px; margin-inline: 8px; }
.reposted a { padding-block: 8px; font-weight: 700; }
.photo { border-radius: 16px; }
.detail .photo { border-radius: 0; }
/* 피드의 글은 모두 작성자 → 사진(없으면 글 카드) → 글 → 아이콘 순서다. 글은 계정 이름으로 시작한다. */
.copy { font-size: 15px; line-height: 1.6; }
.by { margin-right: 6px; font-weight: 700; }
/* 접힌 글은 앞부분 뒤에 "… 더 보기"가 글과 같은 줄, 같은 크기로 이어진다. */
.fold { color: var(--muted); font-size: inherit; line-height: inherit; }
.fold:hover { opacity: 1; color: #000; }
/* 글만 있는 카드는 피드에서 낮게 그려, 빈 정사각형이 화면을 채우지 않게 한다. */
article:not(.detail) .photo.text { aspect-ratio: 16 / 9; }
.actions { order: 1; }
/* 아이콘은 누르는 자리(40px)보다 작다. 그림이 글 왼쪽 끝·오른쪽 끝과 맞도록 줄을 양쪽으로 8px씩 내민다. */
.actions .row { gap: 4px; margin-inline: -8px; }
.actions button:last-child { margin-left: auto; }
.num { min-width: 0; min-height: 0; margin: 0 10px 0 -8px; font-size: 14px; font-weight: 700; }
/* 말풍선과 댓글 수는 한 번에 눌린다. */
.talk { display: inline-flex; align-items: center; }
.talk svg { margin-inline: 8px; }
.talk .num { margin: 0 10px 0 0; }
.actions button:first-child[aria-pressed=true] { color: var(--like); }
.actions [aria-pressed=true] svg { fill: currentColor; }
/* 리포스트 그림은 선이라 채우지 않고, 누르면 한 바퀴 돌고 체크가 나타난다. 누르는 자리는 44px로 넓힌다. */
.actions .repost { position: relative; }
.actions .repost::after { content: ''; position: absolute; inset: -2px; }
.actions .repost svg { fill: none; }
.actions .burst svg { animation: like-pop .3s var(--ease-out); }
@keyframes like-pop { 40% { transform: scale(1.25); } }
@media (prefers-reduced-motion: reduce) { .actions .burst svg { animation: none; } }
.copy, .comments, .write, .error { order: 2; }
.copy strong { margin-left: 6px; font-weight: 400; }
.copy p { white-space: pre-wrap; }
.tag { margin-right: 6px; color: #00376b; }
.comments { --size: 32px; }
/* 답글은 원댓글의 글자 위치에 맞춰 한 단계만 들여 쓴다. */
.replies { margin-left: 44px; --size: 24px; }
.unfold { display: flex; align-items: center; gap: 16px; min-height: 32px; padding: 0; font-size: 12px; font-weight: 600; color: var(--muted); }
/* 펼친 답글은 위에서 이어져 내려오듯 나타난다. */
.replies :deep(.comment) { animation: reply-in .22s var(--ease-out); }
@keyframes reply-in { from { opacity: 0; transform: translateY(-6px); } }
@media (prefers-reduced-motion: reduce) { .replies :deep(.comment) { animation: none; } }
.unfold::before { content: ''; width: 24px; border-top: 1px solid currentColor; opacity: .5; }
.replying { display: flex; align-items: center; justify-content: space-between; padding: 6px 6px 6px 16px; background: #f3f4f6; }
.replying span { overflow-wrap: anywhere; }
.replying button { font-size: 20px; line-height: 1; }
.field { flex: 1; display: flex; align-items: center; min-width: 0; }
.field input { flex: 1; min-width: 0; padding: 5px 0; border: 0; background: transparent; }
.field button { min-height: 36px; padding: 0 10px; }
.detail .field { padding: 0 2px 0 16px; border: 1px solid var(--line); border-radius: 22px; background: #f8f9fa; }
.detail .field:focus-within { border-color: #a8a8a8; }
.detail .field input { min-height: 40px; }
form { position: relative; --size: 32px; }
.answering form { margin-top: 8px; }
.dialog { text-align: center; }
.dialog:focus { outline: none; }
.dialog button { min-height: 36px; }
.delete-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.dialog .delete-actions button { min-height: 44px; border-radius: 22px; }
.delete-confirm { padding: 6px 12px; border-radius: 22px; background: #b42332; color: white; font-weight: 700; }
.dialog > .delete-confirm { min-height: 44px; }
.delete-confirm:disabled { opacity: 1; background: #f2d6da; color: #71232c; cursor: progress; }
.delete-error { color: #a22331; }
.dialog.options { width: min(400px, 100%); padding: 0; gap: 0; }
.dialog.options > * { display: grid; place-items: center; min-height: 48px; border-radius: 0; background: white; }
.options > * + * { border-top: 1px solid var(--line); }
.options .danger { font-weight: 700; }
@media(max-width: 919px) {
  .detail > :not(.photo) { padding-inline: 12px; }
}
@media(min-width: 920px) {
  .detail { display: grid; grid-template-columns: minmax(0, 800px) minmax(320px, 30%); grid-template-rows: auto auto minmax(0, 1fr) auto auto; min-height: min(600px, 94dvh); max-height: 94dvh; border: 1px solid var(--line); padding: 0 16px 0 0; column-gap: 18px; }
  .detail .author { min-height: 62px; border-bottom: 1px solid var(--line); }
  .detail .copy { margin: 12px 0; max-height: 26dvh; overflow: auto; }
  .detail .write { border-top: 1px solid var(--line); }
  .detail form { min-height: 60px; margin-top: 0; }
  .detail .photo { grid-area: 1 / 1 / 6 / 2; align-self: center; max-height: calc(94dvh - 2px); }
  .detail .actions { order: 3; padding: 10px 0; border-top: 1px solid var(--line); }
  .detail .write { order: 4; }
  /* 댓글은 글과 아이콘 줄 사이의 남는 높이를 모두 쓴다. 스크롤 막대는 얇게, 마우스를 올렸을 때만 보인다. */
  /* contain: 댓글이 많아도 창 높이는 사진에 맞추고, 댓글은 그 안에서 스크롤한다. */
  .detail .comments { contain: size; min-height: 0; overflow: auto; }
  .detail .comments, .detail .copy { scrollbar-width: thin; scrollbar-color: transparent transparent; }
  .detail .comments:hover, .detail .copy:hover { scrollbar-color: #c7c7c7 transparent; }
}
</style>
