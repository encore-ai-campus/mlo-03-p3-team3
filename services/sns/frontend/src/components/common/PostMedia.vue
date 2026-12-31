<script setup>
import { computed, ref, watch } from 'vue'
import { postColorStyle } from './postColor'

// 작성 중 사진 미리보기, 상세 첨부 파일, 목록 썸네일 순으로 사용한다.
const props = defineProps({ post: { type: Object, required: true }, thumbnail: Boolean })
const index = ref(0)
const broken = ref(false)
const scenes = import.meta.glob('../../assets/*.svg', { eager: true, import: 'default' })
const sources = computed(() => {
  if (props.post.images?.length) return props.post.images.map(url => ({ url, kind: 'image' }))
  const media = (props.post.media || []).filter(item => item.url)
  if (media.length && props.thumbnail) {
    const [first] = media
    return [{ ...first, url: first.thumb_url || first.url }]
  }
  if (media.length) return media
  const { thumbnail_url: url, thumbnail_kind: kind } = props.post
  return url ? [{ url, kind }] : []
})
const current = computed(() => sources.value[index.value])
// 사진도 그림도 없는 글은 제목을, 제목이 없으면 본문을 카드에 적는다.
const textOnly = computed(() => !current.value && !(props.post.scene && props.post.scene !== 'text'))
const body = computed(() => props.post.title ? '' : props.post.content ?? props.post.excerpt ?? '')
// 사진이 없는 글만 저장한 배경색을 쓴다.
const cardStyle = computed(() => current.value ? undefined : postColorStyle(props.post.background_color))
const isVideo = computed(() => current.value?.kind === 'video'
  || (!current.value?.kind && /\.(mp4|webm)(?:[?#]|$)/i.test(current.value?.url || '')))
watch(sources, () => { index.value = 0; broken.value = false })
function step(delta) {
  index.value = (index.value + delta + sources.value.length) % sources.value.length
  broken.value = false
}
</script>
<template>
  <div class="media" :class="{ text: textOnly, thumb: thumbnail }" :style="cardStyle">
    <template v-if="current">
      <p v-if="broken" class="broken">미디어를 불러오지 못했어요</p>
      <video
        v-else-if="isVideo"
        :key="current.url"
        :src="current.url"
        :aria-label="post.title"
        :controls="!thumbnail"
        :class="{ 'video-preview': thumbnail }"
        preload="metadata"
        playsinline
        @dblclick.stop
        @error="broken = true"
      ></video>
      <img v-else :key="current.url" :src="current.url" :alt="post.title" loading="lazy" decoding="async" @error="broken = true">
      <template v-if="!thumbnail && sources.length > 1">
        <button class="prev" aria-label="이전 첨부 파일" @click.stop.prevent="step(-1)">‹</button>
        <button class="next" aria-label="다음 첨부 파일" @click.stop.prevent="step(1)">›</button>
        <span class="count">{{ index + 1 }}/{{ sources.length }}</span>
      </template>
      <span v-else-if="thumbnail && (post.media?.length || 0) > 1" class="stack-mark" aria-label="첨부 파일 여러 개">❐</span>
    </template>
    <img v-else-if="post.scene && post.scene !== 'text'" :src="scenes['../../assets/' + post.scene + '.svg']" :alt="post.title">
    <p v-else-if="body" class="body">{{ body }}</p>
    <strong v-else>{{ post.title }}</strong>
  </div>
</template>
<style scoped>
.media { position: relative; width: 100%; aspect-ratio: 1; background: #f3f5f7; color: #1c1e21; display: grid; place-items: center; overflow: hidden; container-type: inline-size; }
img, video { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
.video-preview { pointer-events: none; }
strong { padding: 12%; font-size: 5.5cqw; letter-spacing: -.035em; word-break: keep-all; text-align: center; }
.body { display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: 6; overflow: hidden; margin: 8%; font-size: max(13px, 5cqw); font-weight: 700; line-height: 1.5; letter-spacing: -.035em; white-space: pre-line; word-break: keep-all; overflow-wrap: anywhere; text-align: center; }
.thumb strong { padding: 10%; font-size: max(15px, 6.5cqw); }
.thumb .body { -webkit-line-clamp: 4; font-size: max(14px, 6cqw); }
.broken { position: absolute; inset: 0; display: grid; place-items: center; background: #efefef; color: var(--muted); font-size: 13px; }
.prev, .next { position: absolute; top: 50%; translate: 0 -50%; width: 32px; height: 32px; min-width: 32px; min-height: 32px; border-radius: 50%; background: #fffd; color: #000; font-size: 22px; line-height: 1; }
.prev { left: 8px; }
.next { right: 8px; }
.count { position: absolute; right: 8px; top: 8px; border-radius: 20px; background: #000a; color: white; padding: 2px 8px; font-size: 12px; }
.stack-mark { position: absolute; right: 8px; top: 6px; color: white; font-size: 18px; text-shadow: 0 0 4px #0008; }
</style>
