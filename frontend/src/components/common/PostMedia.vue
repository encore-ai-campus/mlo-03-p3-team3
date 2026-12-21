<script setup>
import { computed, ref, watch } from 'vue'

// 사진 출처 순서: 작성 중 미리보기(images) → 상세 API(media[].url) → 목록 API(thumbnail_url).
// 사진이 없으면 제목을 크게 쓴 1:1 글 카드, 불러오지 못하면 회색 칸에 안내를 둔다(handoff 데이터 없음 규칙).
const props = defineProps({ post: { type: Object, required: true }, thumbnail: Boolean })
const index = ref(0)
const broken = ref(false)
const scenes = import.meta.glob('../../assets/*.svg', { eager: true, import: 'default' })
const sources = computed(() => {
  if (props.post.images?.length) return props.post.images
  const urls = (props.post.media || []).map(item => item.url).filter(Boolean)
  if (urls.length) return props.thumbnail ? urls.slice(0, 1) : urls
  return props.post.thumbnail_url ? [props.post.thumbnail_url] : []
})
watch(sources, () => { index.value = 0; broken.value = false })
function step(delta) {
  index.value = (index.value + delta + sources.value.length) % sources.value.length
  broken.value = false
}
</script>
<template>
  <div class="media" :class="{ blueText: post.id === 8, mintText: post.id === 14 }">
    <template v-if="sources.length">
      <p v-if="broken" class="broken">사진을 불러오지 못했어요</p>
      <img v-else :src="sources[index]" :alt="post.title" loading="lazy" decoding="async" @error="broken = true">
      <template v-if="!thumbnail && sources.length > 1">
        <button class="prev" aria-label="이전 사진" @click.stop.prevent="step(-1)">‹</button>
        <button class="next" aria-label="다음 사진" @click.stop.prevent="step(1)">›</button>
        <span class="count">{{ index + 1 }}/{{ sources.length }}</span>
      </template>
      <span v-else-if="thumbnail && (post.media?.length || 0) > 1" class="stack-mark" aria-label="사진 여러 장">❐</span>
    </template>
    <img v-else-if="post.scene && post.scene !== 'text'" :src="scenes['../../assets/' + post.scene + '.svg']" :alt="post.title">
    <strong v-else>{{ post.title }}</strong>
  </div>
</template>
<style scoped>
.media { position: relative; width: 100%; aspect-ratio: 1; background: #f6efdf; color: #563d24; display: grid; place-items: center; overflow: hidden; container-type: inline-size; }
img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
.blueText { background: #e8eeff; color: #0b3ba8; }
.mintText { background: #e3f4ee; color: #0f4535; }
strong { padding: 12%; font-size: 5.5cqw; letter-spacing: -.035em; word-break: keep-all; text-align: center; }
.broken { position: absolute; inset: 0; display: grid; place-items: center; background: #efefef; color: var(--muted); font-size: 13px; }
.prev, .next { position: absolute; top: 50%; translate: 0 -50%; width: 32px; height: 32px; min-width: 32px; min-height: 32px; border-radius: 50%; background: #fffd; color: #000; font-size: 22px; line-height: 1; }
.prev { left: 8px; }
.next { right: 8px; }
.count { position: absolute; right: 8px; top: 8px; border-radius: 20px; background: #000a; color: white; padding: 2px 8px; font-size: 12px; }
.stack-mark { position: absolute; right: 8px; top: 6px; color: white; font-size: 18px; text-shadow: 0 0 4px #0008; }
</style>
