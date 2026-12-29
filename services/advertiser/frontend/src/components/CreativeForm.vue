<script setup>
import { computed, ref } from 'vue'
import { linkPreview, uploadImage } from '../api'
import { AD_TYPES, buttonOf } from '../campaign'

const form = defineModel({ type: Object, required: true })
// postTitle: 게시물로 연결된 광고면 그 게시물 제목
defineProps({ postTitle: { type: String, default: '' } })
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
const link = ref(null)
const filling = ref(false)
const filled = ref(false)
const linkError = ref('')
const empty = computed(() => !form.value.headline && !form.value.body && !form.value.image_url)
// 주소를 처음 적으면 알아서, 그다음부터는 버튼을 누를 때만 바꿔 쓴다. 찾지 못한 칸은 그대로 둔다.
async function fill() {
  if (filling.value || busy.value || !link.value.reportValidity()) return
  filling.value = true
  filled.value = false
  linkError.value = ''
  emit('uploading', true)
  try {
    const found = await linkPreview(form.value.landing_url)
    if (found.headline) form.value.headline = found.headline
    if (found.body) form.value.body = found.body
    if (found.media_id) Object.assign(form.value, { media_id: found.media_id, image_url: found.image_url })
    filled.value = true
  } catch (err) {
    if (err.status === 401) emit('expired')
    else linkError.value = err.message
  } finally {
    filling.value = false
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
    <fieldset v-if="!postTitle" class="field">
      <legend>무엇을 알릴까요?</legend>
      <div class="chips">
        <label v-for="type in AD_TYPES" :key="type.id"><input v-model="form.type" type="radio" name="ad-type" :value="type.id">{{ type.label }}</label>
      </div>
      <small>광고 버튼에 '{{ buttonOf(form.type) }}'라고 보여요.</small>
    </fieldset>
    <p v-if="postTitle || form.type === 'profile'" class="sub">누르면 {{ postTitle ? `게시물 '${postTitle}'` : '내 프로필' }}(으)로 이동해요.</p>
    <div v-else class="field">
      <label class="field"><span>누르면 열리는 주소</span><input ref="link" v-model.trim="form.landing_url" type="url" required maxlength="500" pattern="https://.+" title="https://로 시작하는 주소" placeholder="https://" @change="empty && fill()"></label>
      <button type="button" class="btn line" :disabled="filling || busy || !form.landing_url" @click="fill">{{ filling ? '가져오는 중…' : '링크에서 제목·설명·사진 가져오기' }}</button>
      <p v-if="linkError" class="alert" role="alert">{{ linkError }}</p>
      <small v-else-if="filled" role="status">가져왔어요. 광고에 맞게 고쳐 주세요.</small>
    </div>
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
