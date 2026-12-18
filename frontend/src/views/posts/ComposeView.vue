<script setup>
import { computed, ref } from 'vue'
import { state } from '../../stores/demo'
import PostMedia from '../../components/common/PostMedia.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'

const props = defineProps({ edit: Boolean, param: { type: String, default: '' } })
const original = state.posts.find(item => props.edit && String(item.id) === props.param && item.author === state.current)
const writing = ref(props.edit)
const title = ref(original?.title || '')
const content = ref(original?.content || '')
const labels = ref(original?.tags.join(' ') || (props.edit ? '' : props.param))
const images = ref([...(original?.images || [])])
const tags = computed(() => [...new Set([
  ...labels.value.split(/[\s,#]+/),
  ...(content.value.match(/#[\p{L}\p{N}_]+/gu) || []).map(tag => tag.slice(1)),
].filter(Boolean).map(tag => tag.toLowerCase()))])
const error = ref('')
const warning = ref(false)
const picking = ref(false)
async function pick(files) {
  if (!files.length || picking.value) return
  if (images.value.length + files.length > 4 || [...files].some(file =>
    !['image/jpeg', 'image/png', 'image/webp'].includes(file.type) || file.size > 5 * 1024 * 1024)) {
    error.value = '5MB 이하의 JPEG, PNG, WebP 사진을 최대 4장까지 선택해 주세요.'
    return
  }
  picking.value = true
  error.value = ''
  try {
    const previews = await Promise.all([...files].map(async file => {
      const image = await createImageBitmap(file)
      const canvas = document.createElement('canvas')
      const scale = Math.min(1, 960 / Math.max(image.width, image.height))
      canvas.width = Math.max(1, Math.round(image.width * scale))
      canvas.height = Math.max(1, Math.round(image.height * scale))
      canvas.getContext('2d').drawImage(image, 0, 0, canvas.width, canvas.height)
      image.close()
      return canvas.toDataURL('image/webp', 0.8)
    }))
    images.value.push(...previews)
    writing.value = true
  } catch {
    error.value = '사진을 읽을 수 없습니다. 다른 파일을 골라 주세요.'
  } finally {
    picking.value = false
  }
}
function publish(confirmed = false) {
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
  const data = { title: title.value.trim(), content: content.value.trim(), images: images.value, tags: tags.value }
  if (original) Object.assign(original, data, { time: '방금 · 수정됨' })
  else state.posts.unshift({ ...data, id: crypto.randomUUID(), author: state.current, time: '방금', likes: [], count: 0, comments: [] })
  location.hash = original ? '/post/' + original.id : '/home'
}
</script>
<template>
  <div class="shade">
    <p v-if="edit && !original" class="dialog">수정할 수 없는 게시물입니다.<a href="#/home">홈으로</a></p>
    <section v-else class="compose" :class="{ writing }" role="dialog" aria-label="게시물 작성">
      <a href="#/home" class="close" aria-label="닫기">×</a>
      <header class="row">
        <button v-if="writing && !edit" aria-label="사진 선택으로" @click="writing = false"><UserIcon name="back" /></button>
        <h2 class="grow">{{ edit ? '게시물 수정' : '새 게시물 만들기' }}</h2>
        <button v-if="writing" class="blue" :disabled="picking" @click="publish()">공유하기</button>
      </header>
      <div v-if="!writing" class="pick stack" @dragover.prevent @drop.prevent="pick($event.dataTransfer.files)">
        <svg width="84" height="70" viewBox="0 0 84 70" fill="none" stroke="currentColor" stroke-width="3" aria-hidden="true">
          <rect x="9" y="9" width="66" height="52" rx="9" /><circle cx="29" cy="25" r="6" /><path d="m10 51 20-13 13 9 14-19 18 22" />
        </svg>
        <h1>사진을 여기에 끌어다 놓으세요</h1>
        <small>JPEG, PNG, WebP 사진을 최대 4장까지, 장당 5MB 이하로 올릴 수 있어요.</small>
        <button class="primary" :disabled="picking" @click="$refs.files.click()">컴퓨터에서 선택</button>
        <button @click="writing = true; error = ''">사진 없이 글만 쓰기</button>
      </div>
      <div v-else class="editor">
        <PostMedia :key="images.length" :post="{ title, images, scene: original?.scene }" />
        <div class="stack fields" @input="warning = false">
          <div class="row"><UserAvatar :handle="state.current" /><b>{{ state.current }}</b></div>
          <label><input v-model="title" aria-label="제목" placeholder="제목" maxlength="100"><small>{{ title.length }}/100</small></label>
          <label><textarea v-model="content" aria-label="본문" placeholder="문구를 입력하세요…" maxlength="2000" rows="8"></textarea><small>{{ content.length }}/2,000</small></label>
          <div class="row">
            <button v-if="images.length < 4" class="blue" @click="$refs.files.click()">사진 추가</button>
            <button v-for="(_, i) in images" :key="i" @click="images.splice(i, 1)">{{ i + 1 }} 삭제</button>
          </div>
          <div v-if="warning" class="stack warning" role="alert">
            <b>다른 사람에게 상처가 될 수 있는 표현이 있어요.</b>‘멍청이’를 다시 확인해 주세요.
            <button class="primary" @click="warning = false">표현 고치기</button>
            <button @click="publish(true)">그대로 올리기</button>
          </div>
          <label>태그 {{ tags.length }}/5<input v-model="labels" placeholder="#야간버스 #심야교통"></label>
          <div><b>공개 범위</b><p>전체 공개. 모든 글이 공개돼요.</p></div>
        </div>
      </div>
      <input ref="files" type="file" hidden multiple accept="image/jpeg,image/png,image/webp" @change="pick($event.target.files); $event.target.value = ''">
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
