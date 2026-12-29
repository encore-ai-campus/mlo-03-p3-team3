<script setup>
import { computed, onUnmounted, ref } from 'vue'
import { media, posts } from '../../api/user'
import { session } from '../../stores/session'
import { useEscape } from '../../composables/escape'
import MentionMenu from '../../components/common/MentionMenu.vue'
import PostMedia from '../../components/common/PostMedia.vue'
import { splitMentions } from '../../components/common/mention'
import { POST_COLORS } from '../../components/common/postColor'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import { MAX_IMAGES, pickImages } from './images'

const props = defineProps({ edit: Boolean, param: { type: String, default: '' } })
const original = ref(null)
const blocked = ref(false)
const title = ref('')
const content = ref('')
const contentField = ref(null)
const contentParts = computed(() => splitMentions(content.value))
const labels = ref(props.edit ? '' : props.param)
const tags = computed(() => [...new Set([
  ...labels.value.split(/[\s,#]+/),
  ...(content.value.match(/#[\p{L}\p{N}_]+/gu) || []).map(tag => tag.slice(1)),
].filter(Boolean).map(tag => tag.toLowerCase()))])
const error = ref('')
const warning = ref(false)
const busy = ref(false)
// 새 글은 사진 고르기 → 글쓰기 두 단계. 수정은 사진을 바꾸지 않으므로 바로 글쓰기.
const writing = ref(props.edit)
const photos = ref([])
const dragging = ref(false)
const picker = ref(null)
const started = computed(() => Boolean(title.value || content.value || photos.value.length))
const previews = computed(() => photos.value.map(photo => photo.url))
// 고른 배경색. 직접 고르면 custom이 true이고 customBackground를 쓴다.
const presetColor = ref(null)
const custom = ref(false)
const customBackground = ref('#ded5fa')
const backgroundColor = computed(() => custom.value ? customBackground.value : presetColor.value)
// 사진이 있으면 배경색이 보이지 않으므로 고르지 않는다.
const showColors = computed(() => !photos.value.length && (!props.edit || Boolean(original.value && !original.value.media?.length)))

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
    if (POST_COLORS.some(item => item.value === post.background_color)) {
      presetColor.value = post.background_color
    } else if (post.background_color) {
      custom.value = true
      customBackground.value = post.background_color
    }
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
  if (showColors.value) body.background_color = backgroundColor.value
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
        <button class="blue" @click="writing = true">{{ started ? '글쓰기로 돌아가기' : '사진 없이 글만 쓰기' }}</button>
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
          <PostMedia
            class="preview-media"
            :post="showColors ? { title: title.trim() || '제목 미리보기', background_color: backgroundColor } : edit && original ? original : { title, images: previews }"
          />
          <fieldset v-if="showColors" class="swatches">
            <legend class="sr">배경색</legend>
            <label v-for="item in POST_COLORS" :key="item.label" :title="item.label">
              <input
                type="radio"
                name="compose-color"
                :checked="!custom && presetColor === item.value"
                :aria-label="item.label"
                :style="{ background: item.background }"
                @change="presetColor = item.value; custom = false"
              >
            </label>
            <label title="직접 선택">
              <input
                v-model="customBackground"
                type="color"
                aria-label="배경색 직접 선택"
                :class="{ picked: custom }"
                :style="custom ? { background: customBackground } : undefined"
                @click="custom = true"
              >
            </label>
          </fieldset>
          <div v-if="photos.length" class="thumbs">
            <span v-for="(photo, i) in photos" :key="photo.url">
              <img :src="photo.url" :alt="'선택한 사진 ' + (i + 1)">
              <button :aria-label="'사진 ' + (i + 1) + ' 빼기'" @click="removePhoto(i)">×</button>
            </span>
            <button v-if="photos.length < MAX_IMAGES" class="add" aria-label="사진 더 고르기" @click="picker.click()">+</button>
          </div>
        </div>
        <div class="stack fields" @input="warning = false">
          <div class="row"><UserAvatar :handle="session.user.handle" :name="session.user.nickname" :src="session.user.avatar_url || ''" /><b>{{ session.user.handle }}</b></div>
          <label><input v-model="title" aria-label="제목" placeholder="제목" maxlength="100"><small>{{ title.length }}/100</small></label>
          <label>
            <!-- 글자는 뒤에 깐 사본이 보여 주고 @태그만 파랗게 칠한다. 한글을 조합하는 중에도 보이도록 v-model 대신 input을 바로 받는다. -->
            <span class="written">
              <span class="copy" aria-hidden="true"><template v-for="(part, i) in contentParts" :key="i"><span v-if="part.handle" class="mention">{{ part.text }}</span><template v-else>{{ part.text }}</template></template>&#8203;</span>
              <textarea ref="contentField" :value="content" aria-label="본문" placeholder="문구를 입력하세요…" maxlength="2000" @input="content = $event.target.value"></textarea>
            </span><small>{{ content.length }}/2,000</small></label>
          <MentionMenu v-model="content" :field="contentField" />
          <small v-if="edit" class="muted">사진은 수정할 수 없어요. {{ showColors ? '글, 태그, 배경색을 바꿀 수 있어요.' : '글과 태그만 바꿀 수 있어요.' }}</small>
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
/* 창이 낮아도 미리보기와 색 선택이 스크롤 없이 함께 보이도록 높이에도 맞춘다. */
.preview-media { width: min(100% - 24px, 90dvh - 120px); margin: 12px auto; border-radius: 16px; transition: background-color .15s ease, color .15s ease; }
/* 아래 사진 목록까지 스크롤 없이 보이도록 그만큼 미리보기를 줄인다. */
.preview:has(.thumbs) .preview-media { width: min(100% - 24px, 90dvh - 170px); }
.thumbs { display: flex; justify-content: center; gap: 8px; padding: 8px 8px 16px; flex-wrap: wrap; }
.thumbs span { position: relative; width: 64px; height: 64px; }
.thumbs img { width: 100%; height: 100%; object-fit: cover; border-radius: 8px; }
.thumbs span button { position: absolute; top: -6px; right: -6px; min-width: 22px; min-height: 22px; width: 22px; height: 22px; border-radius: 50%; background: #000c; color: white; font-size: 14px; }
.add { width: 64px; height: 64px; border: 1px dashed var(--line); border-radius: 12px; font-size: 24px; color: var(--muted); }
.photo-link { justify-self: start; }
.fields { padding: 16px; max-height: min(720px, 82dvh); overflow: auto; }
.fields input, .fields textarea { padding: 6px 0; background: white; border: none; font-size: 15px; }
.fields input[aria-label] { font-size: 17px; font-weight: bold; }
.written { display: grid; min-height: 192px; }
.written > * { grid-area: 1 / 1; min-width: 0; }
.written .copy, .written textarea { padding: 6px 0; font-size: 15px; line-height: 1.5; letter-spacing: normal; white-space: pre-wrap; overflow-wrap: anywhere; word-break: normal; }
.written textarea { width: 100%; height: 100%; overflow: hidden; resize: none; background: transparent; color: transparent; caret-color: black; }
.written textarea::placeholder { color: var(--muted); }
.mention { color: var(--blue); }
.fields small { float: right; }
.fields label { border-bottom: 1px solid var(--line); padding-bottom: 10px; }
/* 미리보기 아래 색 동그라미 한 줄. 동그라미는 28px이고 누르는 영역은 40px이다. */
.swatches { display: flex; align-items: center; justify-content: center; min-width: 0; margin: 0 12px 12px; padding: 0; border: 0; }
.swatches label { display: grid; place-items: center; width: 40px; height: 40px; cursor: pointer; }
.swatches input { appearance: none; width: 28px; height: 28px; margin: 0; padding: 0; border: 1px solid #0002; border-radius: 50%; cursor: pointer; transition: transform .15s var(--ease-out), box-shadow .15s ease; }
.swatches label:active input { transform: scale(.92); }
.swatches :is(input:checked, .picked) { box-shadow: 0 0 0 2px white, 0 0 0 4px #262626; }
.swatches input[type=color] { background: conic-gradient(#ff5f6d, #ffc371, #7ed957, #38b6ff, #a066ff, #ff5f6d); }
.swatches input[type=color]::-webkit-color-swatch-wrapper { opacity: 0; }
.swatches input[type=color]::-moz-color-swatch { opacity: 0; }
.sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%); white-space: nowrap; }
.warning { color: #754514; background: #fff6e8; border-color: #f0cc88; }
.hidden { display: none; }
@media(max-width: 760px) {
  .compose { max-height: 85dvh; }
  .editor { display: block; }
  .fields { max-height: none; }
  .preview-media { max-width: 240px; }
}
@media(prefers-reduced-motion: reduce) { .swatches label:active input { transform: none; } }
</style>
