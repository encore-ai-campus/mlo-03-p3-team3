<script setup>
import { ref } from 'vue'
import { uploadImage } from '../api'

const form = defineModel({ type: Object, required: true })
// postTitle: 게시물로 연결된 광고면 그 게시물 제목
defineProps({ postTitle: { type: String, default: '' }, profile: { type: Boolean, default: false } })
const emit = defineEmits(['expired', 'uploading'])
const busy = ref(false)
const error = ref('')

async function pick(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  busy.value = true
  emit('uploading', true)
  error.value = ''
  try {
    const image = await uploadImage(file)
    form.value.media_id = image.media_id
    form.value.image_url = image.url
  } catch (err) {
    if (err.status === 401) emit('expired')
    else error.value = err.status === 413 ? '사진이 너무 커요. 10MB 이하로 골라 주세요.' : err.message
  } finally {
    busy.value = false
    emit('uploading', false)
  }
}
function clear() {
  form.value.media_id = null
  form.value.image_url = ''
}
</script>
<template>
  <div class="form">
    <div class="field">
      <span>사진</span>
      <div class="image">
        <img v-if="form.image_url" :src="form.image_url" alt="고른 광고 사진">
        <label class="btn line" :class="{ off: busy }">{{ busy ? '올리는 중…' : form.image_url ? '사진 바꾸기' : '사진 고르기' }}<input type="file" accept="image/jpeg,image/png,image/webp" :disabled="busy" @change="pick"></label>
        <button v-if="form.image_url" type="button" class="btn bad" :disabled="busy" @click="clear">사진 빼기</button>
      </div>
      <p v-if="error" class="alert" role="alert">{{ error }}</p>
      <small v-else>JPG, PNG, WebP. 사진이 없으면 제목만 보여요.</small>
    </div>
    <label class="field"><span>제목</span><input v-model.trim="form.headline" required maxlength="40"><small class="num">{{ form.headline.length }}/40</small></label>
    <label class="field"><span>설명</span><textarea v-model.trim="form.body" required maxlength="200" rows="3"></textarea><small class="num">{{ form.body.length }}/200</small></label>
    <p v-if="postTitle || profile" class="sub">누르면 {{ postTitle ? `게시물 '${postTitle}'` : '내 프로필' }}(으)로 이동해요.</p>
    <label v-else class="field"><span>누르면 열리는 주소</span><input v-model.trim="form.landing_url" type="url" required maxlength="500" pattern="https://.+" title="https://로 시작하는 주소" placeholder="https://"></label>
  </div>
</template>
<style scoped>
.image { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
img { width: 96px; height: 96px; object-fit: cover; border-radius: 8px; }
label.btn { position: relative; cursor: pointer; }
label.btn:has(:focus-visible) { outline: 2px solid #262626; outline-offset: 2px; }
.off { opacity: .5; }
[type=file] { position: absolute; opacity: 0; width: 1px; height: 1px; }
</style>
