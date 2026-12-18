<script setup>
import { ref } from 'vue'

defineProps({ post: { type: Object, required: true }, thumbnail: Boolean })
const index = ref(0)
const scenes = import.meta.glob('../../assets/*.svg', { eager: true, import: 'default' })
</script>
<template>
  <div class="media" :class="{ blueText: post.id === 8, mintText: post.id === 14 }">
    <img v-if="post.images?.length" :src="post.images[index]" :alt="post.title">
    <img v-else-if="post.scene && post.scene !== 'text'" :src="scenes['../../assets/' + post.scene + '.svg']" :alt="post.title">
    <strong v-else>{{ post.title }}</strong>
    <button v-if="!thumbnail && post.images?.length > 1" @click.stop.prevent="index = (index + 1) % post.images.length">다음 사진 {{ index + 1 }}/{{ post.images.length }}</button>
  </div>
</template>
<style scoped>
.media { position: relative; width: 100%; aspect-ratio: 1; background: #f6efdf; color: #563d24; display: grid; place-items: center; overflow: hidden; container-type: inline-size; }
img { position: absolute; inset: 0; width: 100%; height: 100%; object-fit: cover; }
.blueText { background: #e8eeff; color: #0b3ba8; }
.mintText { background: #e3f4ee; color: #0f4535; }
strong { padding: 12%; font-size: 5.5cqw; letter-spacing: -.035em; word-break: keep-all; text-align: center; }
button { position: absolute; right: 8px; top: 8px; border-radius: 20px; background: #000a; color: white; padding: 6px 10px; }
</style>
