<script setup>
import { computed, ref } from 'vue'
import { posts } from '../../api/user'
import { session } from '../../stores/session'
import PostMedia from '../../components/common/PostMedia.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'

const props = defineProps({ edit: Boolean, param: { type: String, default: '' } })
const original = ref(null)
const blocked = ref(false)
const title = ref('')
const content = ref('')
const labels = ref(props.edit ? '' : props.param)
const tags = computed(() => [...new Set([
  ...labels.value.split(/[\s,#]+/),
  ...(content.value.match(/#[\p{L}\p{N}_]+/gu) || []).map(tag => tag.slice(1)),
].filter(Boolean).map(tag => tag.toLowerCase()))])
const error = ref('')
const warning = ref(false)
const busy = ref(false)

if (props.edit) {
  posts.get(props.param).then(post => {
    if (!post.is_mine || post.status !== 'active') {
      blocked.value = true
      return
    }
    original.value = post
    title.value = post.title
    content.value = post.content
    labels.value = post.tags.join(' ')
  }).catch(() => { blocked.value = true })
}

async function publish(confirmed = false) {
  error.value = ''
  if (!title.value.trim() || !content.value.trim()) {
    error.value = '제목과 본문을 입력해 주세요. 공백만으로는 올릴 수 없어요.'
    return
  }
  if (tags.value.length > 5) {
    error.value = '태그는 최대 5개까지 입력할 수 있어요.'
    return
  }
  if (!confirmed && (title.value + content.value).includes('멍청이')) {
    warning.value = true
    return
  }
  const body = { title: title.value.trim(), content: content.value.trim(), tags: tags.value }
  busy.value = true
  try {
    const saved = original.value ? await posts.update(original.value.id, body) : await posts.create(body)
    location.hash = '/post/' + saved.id
  } catch (err) {
    if (err.status === 422) {
      error.value = '제목, 본문, 태그의 입력 내용을 확인해 주세요.'
    } else if (err.status === 429) {
      error.value = '글을 너무 자주 올리고 있어요. 잠시 후 다시 시도해 주세요.'
    } else if (!err.status || err.status >= 500) {
      error.value = '게시물을 저장하지 못했어요. 잠시 후 다시 시도해 주세요.'
    } else {
      error.value = err.message
    }
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="shade">
    <p v-if="blocked" class="dialog">수정할 수 없는 게시물입니다.<a href="#/home">홈으로</a></p>
    <section v-else class="compose writing" role="dialog" aria-label="게시물 작성">
      <a href="#/home" class="close" aria-label="닫기">×</a>
      <header class="row">
        <h2 class="grow">{{ edit ? '게시물 수정' : '새 게시물 만들기' }}</h2>
        <button class="blue" :disabled="busy || (edit && !original)" @click="publish()">{{ busy ? '올리는 중…' : '공유하기' }}</button>
      </header>
      <div class="editor">
        <PostMedia :post="{ title }" />
        <div class="stack fields" @input="warning = false">
          <div class="row"><UserAvatar :handle="session.user.handle" :name="session.user.nickname" /><b>{{ session.user.handle }}</b></div>
          <label><input v-model="title" aria-label="제목" placeholder="제목" maxlength="100"><small>{{ title.length }}/100</small></label>
          <label><textarea v-model="content" aria-label="본문" placeholder="문구를 입력하세요…" maxlength="2000" rows="8"></textarea><small>{{ content.length }}/2,000</small></label>
          <small class="muted">사진 첨부는 이미지 저장소가 준비되면 열려요. 지금은 글만 올릴 수 있어요.</small>
          <div v-if="warning" class="stack warning" role="alert">
            <b>다른 사람에게 상처가 될 수 있는 표현이 있어요.</b>‘멍청이’를 다시 확인해 주세요.
            <button class="primary" @click="warning = false">표현 고치기</button>
            <button @click="publish(true)">그대로 올리기</button>
          </div>
          <label>태그 {{ tags.length }}/5<input v-model="labels" placeholder="#야간버스 #심야교통"></label>
          <div><b>공개 범위</b><p>전체 공개. 모든 글이 공개돼요.</p></div>
        </div>
      </div>
      <p v-if="error" role="alert">{{ error }}</p>
    </section>
  </div>
</template>
<style scoped>
.compose { width: min(720px, 100%); max-height: 90dvh; overflow: auto; border-radius: 12px; background: white; }
.writing { width: min(1060px, 100%); }
.close { position: fixed; right: 10px; top: 4px; font-size: 32px; color: white; }
header { height: 44px; padding: 0 16px; border-bottom: 1px solid var(--line); }
header h2 { position: absolute; left: 50%; transform: translateX(-50%); font-size: 16px; }
header .blue { margin-left: auto; }
.pick { height: min(720px, 76dvh); place-content: center; justify-items: center; padding: 24px; text-align: center; }
.pick h1 { font-size: clamp(17px, 4vw, 22px); }
.editor { display: grid; grid-template-columns: minmax(0,720px) minmax(320px,1fr); align-items: start; }
.fields { padding: 16px; max-height: min(720px, 82dvh); overflow: auto; }
.fields input, .fields textarea { padding: 6px 0; background: white; border: none; font-size: 15px; }
.fields input[aria-label] { font-size: 17px; font-weight: bold; }
.fields small { float: right; }
.fields label { border-bottom: 1px solid var(--line); padding-bottom: 10px; }
.warning { color: #754514; background: #fff6e8; border-color: #f0cc88; }
@media(max-width: 760px) {
  .compose { max-height: 85dvh; }
  .editor { display: block; }
  .fields { max-height: none; }
  .editor > :first-child { max-width: 240px; margin: auto; }
}
</style>
