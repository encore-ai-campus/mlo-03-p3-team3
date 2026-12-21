<script setup>
import { computed, onUnmounted, ref } from 'vue'
import { media, posts } from '../../api/user'
import { session } from '../../stores/session'
import { useEscape } from '../../composables/escape'
import PostMedia from '../../components/common/PostMedia.vue'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import { MAX_IMAGES, pickImages } from './images'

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
const writing = ref(true)
const photos = ref([])
const dragging = ref(false)
const picker = ref(null)
const previews = computed(() => photos.value.map(photo => photo.url))
const previewColors = [
  { label: '기본', background: '#f6efdf', color: '#563d24' },
  { label: '파랑', background: '#e8eeff', color: '#0b3ba8' },
  { label: '민트', background: '#e3f4ee', color: '#0f4535' },
  { label: '분홍', background: '#fce9ef', color: '#74233d' },
]
const previewColor = ref(previewColors[0])
const customBackground = ref('#ded5fa')
const previewStyle = computed(() => {
  if (previewColor.value) {
    const { background, color } = previewColor.value
    return { background, color }
  }

  const channels = [1, 3, 5].map(index => {
    const component = Number.parseInt(customBackground.value.slice(index, index + 2), 16) / 255
    return component <= 0.04045 ? component / 12.92 : ((component + 0.055) / 1.055) ** 2.4
  })
  const [red, green, blue] = channels
  const luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
  return { background: customBackground.value, color: luminance > 0.179 ? '#000' : '#fff' }
})
const showPreviewColors = computed(() => !props.edit && !photos.value.length)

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

function close() {
  location.hash = original.value ? '/post/' + original.value.id : '/home'
}
useEscape(close)

function addFiles(list) {
  dragging.value = false
  const { accepted, message } = pickImages(photos.value.length, [...list])
  photos.value = [...photos.value, ...accepted.map(file => ({ file, url: URL.createObjectURL(file) }))]
  error.value = message
  if (photos.value.length) writing.value = true
}
function removePhoto(index) {
  URL.revokeObjectURL(photos.value[index].url)
  photos.value = photos.value.filter((_, i) => i !== index)
}
onUnmounted(() => photos.value.forEach(photo => URL.revokeObjectURL(photo.url)))

async function uploadAll() {
  const ids = []
  for (const photo of photos.value) {
    photo.id ??= (await media.upload(photo.file)).id
    ids.push(photo.id)
  }
  return ids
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
    if (photos.value.length) {
      try {
        body.media_ids = await uploadAll()
      } catch (err) {
        // 사진 저장소가 없거나 실패해도 입력한 글과 사진은 그대로 둔다.
        error.value = err.status === 404 || err.status === 405 || err.status === 501
          ? '사진 저장소가 아직 준비되지 않았어요. 사진을 빼면 글만 올릴 수 있어요.'
          : err.message
        return
      }
    }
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
  <div class="shade" @click.self="close">
    <p v-if="blocked" class="dialog">수정할 수 없는 게시물입니다.<a href="#/home">홈으로</a></p>
    <section v-else-if="!writing" class="compose" role="dialog" aria-modal="true" aria-label="새 게시물 만들기">
      <button class="close" aria-label="닫기" @click="close">×</button>
      <header class="row"><h2>새 게시물 만들기</h2></header>
      <div class="pick stack" :class="{ dragging }" @dragover.prevent="dragging = true" @dragleave="dragging = false" @drop.prevent="addFiles($event.dataTransfer.files)">
        <UserIcon name="photo" class="art" />
        <h1>사진을 여기에 끌어다 놓으세요</h1>
        <p class="muted">JPEG, PNG, WebP 사진을 최대 4장까지, 장당 5MB 이하로 올릴 수 있어요.</p>
        <button class="primary" @click="picker.click()">컴퓨터에서 선택</button>
        <button class="blue" @click="writing = true">글쓰기로 돌아가기</button>
        <p v-if="error" role="alert">{{ error }}</p>
      </div>
    </section>
    <section v-else class="compose writing" role="dialog" aria-modal="true" :aria-label="edit ? '게시물 수정' : '게시물 작성'">
      <button class="close" aria-label="닫기" @click="close">×</button>
      <header class="row">
        <button v-if="!edit" aria-label="사진 고르기" title="사진 고르기" @click="writing = false"><UserIcon name="photo" /></button>
        <h2 class="grow">{{ edit ? '게시물 수정' : '새 게시물 만들기' }}</h2>
        <button class="blue" :disabled="busy || (edit && !original)" @click="publish()">{{ busy ? '올리는 중…' : '공유하기' }}</button>
      </header>
      <div class="editor">
        <div class="preview">
          <fieldset v-if="showPreviewColors" class="preview-colors">
            <legend>미리보기 배경색</legend>
            <div class="swatches">
              <label v-for="color in previewColors" :key="color.label">
                <input
                  v-model="previewColor"
                  type="radio"
                  name="compose-preview-color"
                  :value="color"
                  :style="{ '--swatch': color.background, '--swatch-ink': color.color }"
                >
                <span>{{ color.label }}</span>
              </label>
              <label :class="{ 'custom-selected': !previewColor }">
                <input
                  v-model="customBackground"
                  type="color"
                  aria-label="미리보기 배경색 직접 선택"
                  @input="previewColor = null"
                >
                <span>직접 선택</span>
              </label>
            </div>
          </fieldset>
          <PostMedia
            class="preview-media"
            :post="edit && original ? original : { title: showPreviewColors && !title.trim() ? '제목 미리보기' : title, images: previews }"
            :style="showPreviewColors ? previewStyle : undefined"
          />
          <div v-if="photos.length" class="thumbs">
            <span v-for="(photo, i) in photos" :key="photo.url">
              <img :src="photo.url" :alt="'선택한 사진 ' + (i + 1)">
              <button :aria-label="'사진 ' + (i + 1) + ' 빼기'" @click="removePhoto(i)">×</button>
            </span>
            <button v-if="photos.length < MAX_IMAGES" class="add" aria-label="사진 더 고르기" @click="picker.click()">+</button>
          </div>
        </div>
        <div class="stack fields" @input="warning = false">
          <div class="row"><UserAvatar :handle="session.user.handle" :name="session.user.nickname" /><b>{{ session.user.handle }}</b></div>
          <label><input v-model="title" aria-label="제목" placeholder="제목" maxlength="100"><small>{{ title.length }}/100</small></label>
          <label><textarea v-model="content" aria-label="본문" placeholder="문구를 입력하세요…" maxlength="2000" rows="8"></textarea><small>{{ content.length }}/2,000</small></label>
          <small v-if="edit" class="muted">사진은 수정할 수 없어요. 글과 태그만 바꿀 수 있어요.</small>
          <button v-else-if="!photos.length" class="blue photo-link" @click="picker.click()">사진 추가하기</button>
          <div v-if="warning" class="stack warning" role="alert">
            <b>다른 사람에게 상처가 될 수 있는 표현이 있어요.</b>‘멍청이’를 다시 확인해 주세요.
            <button class="primary" @click="warning = false">표현 고치기</button>
            <button @click="publish(true)">그대로 올리기</button>
          </div>
          <label>태그 {{ tags.length }}/5<input v-model="labels" placeholder="#야간버스 #심야교통"></label>
          <p v-if="error" role="alert">{{ error }}</p>
          <div><b>공개 범위</b><p>전체 공개. 모든 글이 공개돼요.</p></div>
        </div>
      </div>
    </section>
    <input ref="picker" class="hidden" type="file" accept="image/jpeg,image/png,image/webp" multiple @change="addFiles($event.target.files); $event.target.value = ''">
  </div>
</template>
<style scoped>
.compose { width: min(720px, 100%); max-height: 90dvh; overflow: auto; border-radius: 20px; background: white; position: relative; }
.writing { width: min(1060px, 100%); }
.close { position: fixed; right: 10px; top: 4px; font-size: 32px; color: white; }
header { height: 44px; padding: 0 8px 0 4px; border-bottom: 1px solid var(--line); justify-content: center; }
header h2 { font-size: 16px; text-align: center; }
.pick { height: min(720px, 76dvh); place-content: center; justify-items: center; padding: 24px; text-align: center; gap: 12px; }
.pick.dragging { background: #f3f8ff; }
.pick h1 { font-size: clamp(17px, 4vw, 22px); font-weight: 400; }
.art { width: 96px; height: 96px; stroke-width: 1; }
.editor { display: grid; grid-template-columns: minmax(0,720px) minmax(320px,1fr); align-items: start; }
.preview-media { width: calc(100% - 24px); margin: 12px auto; border-radius: 16px; }
.thumbs { display: flex; gap: 8px; padding: 8px; flex-wrap: wrap; }
.thumbs span { position: relative; width: 64px; height: 64px; }
.thumbs img { width: 100%; height: 100%; object-fit: cover; border-radius: 8px; }
.thumbs span button { position: absolute; top: -6px; right: -6px; min-width: 22px; min-height: 22px; width: 22px; height: 22px; border-radius: 50%; background: #000c; color: white; font-size: 14px; }
.add { width: 64px; height: 64px; border: 1px dashed var(--line); border-radius: 12px; font-size: 24px; color: var(--muted); }
.photo-link { justify-self: start; }
.fields { padding: 16px; max-height: min(720px, 82dvh); overflow: auto; }
.fields input, .fields textarea { padding: 6px 0; background: white; border: none; font-size: 15px; }
.fields input[aria-label] { font-size: 17px; font-weight: bold; }
.fields small { float: right; }
.fields label { border-bottom: 1px solid var(--line); padding-bottom: 10px; }
.preview-colors { min-width: 0; margin: 12px; padding: 8px 12px; border: 0; border-radius: 16px; background: #f7f8fa; }
.preview-colors legend { float: left; width: 100%; margin-bottom: 4px; padding: 0; font-weight: 700; }
.swatches { display: flex; flex-wrap: wrap; gap: 4px; }
.swatches label { display: grid; justify-items: center; gap: 4px; min-width: 44px; border: 0; padding: 4px; cursor: pointer; }
.swatches input[type="radio"] {
  appearance: none;
  display: grid;
  place-items: center;
  width: 32px;
  height: 32px;
  margin: 0;
  padding: 0;
  border: 1px solid var(--line);
  border-radius: 50%;
  background: var(--swatch);
  color: var(--swatch-ink);
  cursor: pointer;
}
.swatches input:checked { border-color: currentColor; box-shadow: 0 0 0 1px currentColor; }
.swatches input:checked::after { content: ''; width: 10px; height: 6px; border: solid currentColor; border-width: 0 0 2px 2px; rotate: -45deg; }
.swatches input[type="color"] { width: 32px; height: 32px; padding: 3px; border-radius: 50%; background: white; cursor: pointer; }
.swatches input[type="color"]::-webkit-color-swatch-wrapper { padding: 0; }
.swatches input[type="color"]::-webkit-color-swatch { border: 0; border-radius: 50%; }
.swatches input[type="color"]::-moz-color-swatch { border: 0; border-radius: 50%; }
.swatches .custom-selected input { border-color: var(--blue); box-shadow: 0 0 0 1px var(--blue); }
.swatches span { color: var(--muted); font-size: 12px; }
.swatches input:checked + span, .swatches .custom-selected span { color: inherit; font-weight: 700; }
.warning { color: #754514; background: #fff6e8; border-color: #f0cc88; }
.hidden { display: none; }
@media(max-width: 760px) {
  .compose { max-height: 85dvh; }
  .editor { display: block; }
  .fields { max-height: none; }
  .preview-media { max-width: 240px; }
}
</style>
