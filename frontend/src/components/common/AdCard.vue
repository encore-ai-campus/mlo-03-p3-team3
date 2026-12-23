<script setup>
import { computed, ref } from 'vue'
import { ads } from '../../api/user'
import { useAdExposure, useCover } from '../../composables/exposure'
import PostMedia from './PostMedia.vue'
import UserAvatar from './UserAvatar.vue'

// 피드 사이에 들어가는 광고. 게시물과 헷갈리지 않게 광고 표시를 항상 보여 준다.
const props = defineProps({
  ad: { type: Object, required: true },
  surface: { type: String, required: true },
  position: { type: Number, required: true },
})
const emit = defineEmits(['hidden'])
const creative = computed(() => props.ad.creative)
const landing = computed(() => creative.value.landing)
const link = computed(() => landing.value.type === 'post' ? '#/post/' + landing.value.post_id : '#/profile/' + landing.value.handle)
const media = computed(() => ({ title: creative.value.headline, thumbnail_url: creative.value.image_url, thumbnail_kind: 'image' }))

const card = ref(null)
const menu = ref(null)
const open = ref(false)
const reason = ref(null)
const error = ref('')
const busy = ref(false)
const exposure = useAdExposure(card, () => ({
  ad: { token: props.ad.impression_token, creative_id: creative.value.id }, surface: props.surface, position: props.position,
}))
useCover(open)

function openMenu() {
  reason.value = null
  error.value = ''
  open.value = true
  menu.value.showModal()
}
async function attempt(action) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await action()
  } catch (err) {
    error.value = err.message
  } finally {
    busy.value = false
  }
}
const why = () => attempt(async () => { reason.value = await ads.why(props.ad.impression_token) })
const hide = () => attempt(async () => {
  await ads.hide(creative.value.id)
  exposure.end('removed')
  // 카드가 바로 사라져 창의 close 이벤트를 받지 못할 수 있다.
  open.value = false
  menu.value.close()
  emit('hidden', creative.value.id)
})
</script>

<template>
  <p v-if="ad.hidden" class="gone" role="status">광고를 숨겼어요. 이 광고는 다시 보이지 않아요.</p>
  <article v-else ref="card" :aria-label="'광고: ' + creative.headline">
    <div class="row author">
      <a class="row" :href="'#/profile/' + landing.handle" @click="exposure.click"><UserAvatar :handle="landing.handle" /><b>{{ landing.handle }}</b></a>
      <span class="label">{{ ad.label }}</span>
      <button class="more" aria-label="광고 옵션" @click="openMenu">•••</button>
    </div>
    <a class="photo" :href="link" @click="exposure.click"><PostMedia :post="media" thumbnail /></a>
    <a class="visit" :href="link" @click="exposure.click">{{ landing.type === 'post' ? '게시물 보기' : '프로필 보기' }}<span aria-hidden="true">›</span></a>
    <div class="copy">
      <strong>{{ creative.headline }}</strong>
      <p>{{ creative.body }}</p>
    </div>
    <dialog ref="menu" aria-label="광고 옵션" @click.self="menu.close()" @close="open = false">
      <div v-if="reason" class="why">
        <h2>이 광고가 보이는 이유</h2>
        <p>{{ reason.message }}</p>
        <p v-if="reason.tag"><b>#{{ reason.tag }}</b></p>
      </div>
      <template v-else>
        <button class="danger" type="button" :disabled="busy" @click="hide">이 광고 숨기기</button>
        <button type="button" :disabled="busy" @click="why">이 광고가 보이는 이유</button>
      </template>
      <p v-if="error" class="why" role="alert">{{ error }}</p>
      <button type="button" @click="menu.close()">{{ reason ? '닫기' : '취소' }}</button>
    </dialog>
  </article>
</template>

<style scoped>
article { display: flex; flex-direction: column; border-bottom: 1px solid var(--line); padding-bottom: 12px; gap: 8px; }
.author { --size: 32px; min-height: 44px; gap: 8px; }
.label { border: 1px solid var(--line); border-radius: 4px; padding: 1px 6px; font-size: 12px; font-weight: 600; color: var(--muted); }
.more { margin-left: auto; }
.photo { display: block; border-radius: 4px; overflow: hidden; }
.visit { display: flex; justify-content: space-between; align-items: center; min-height: 44px; font-weight: 700; color: var(--blue); }
.copy p { white-space: pre-wrap; overflow-wrap: anywhere; }
.gone { padding: 20px 16px; border-radius: 8px; background: #f8f9fa; color: var(--muted); text-align: center; }
dialog { width: min(400px, calc(100% - 28px)); padding: 0; border: 0; border-radius: 14px; text-align: center; color: inherit; }
dialog::backdrop { background: #0009; }
dialog button { display: block; width: 100%; min-height: 48px; }
dialog > * + * { border-top: 1px solid var(--line); }
dialog button:focus-visible { outline-offset: -4px; }
dialog .danger { font-weight: 700; }
.why { padding: 20px 24px; display: grid; gap: 12px; }
</style>
