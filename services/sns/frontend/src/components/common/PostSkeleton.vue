<script setup>
import CommentSkeleton from './CommentSkeleton.vue'

defineProps({ detail: Boolean })
</script>
<template>
  <!-- PostCard와 같은 자리·크기로 두어 글이 나타날 때 화면이 밀리지 않게 한다. -->
  <div class="post" :class="{ detail }" aria-hidden="true">
    <div class="row author"><span class="skeleton round avatar"></span><span class="skeleton name"></span></div>
    <span class="skeleton photo"></span>
    <div v-if="detail" class="copy"><span class="skeleton line"></span><span class="skeleton line half"></span></div>
    <CommentSkeleton v-if="detail" class="comments" />
    <div class="row actions"><span v-for="n in 2" :key="n" class="skeleton round"></span></div>
    <template v-if="!detail"><span class="skeleton line short"></span><span class="skeleton line"></span></template>
  </div>
</template>
<style scoped>
.post { display: flex; flex-direction: column; gap: 8px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
.author { min-height: 44px; }
.avatar { width: 32px; height: 32px; }
.name { width: 120px; height: 12px; }
.photo { width: 100%; aspect-ratio: 1; }
.actions { min-height: 40px; }
.actions span { width: 24px; height: 24px; }
.line { width: 70%; height: 12px; margin: 4px 0; }
.half { width: 45%; }
.short { width: 24%; }
@media(max-width: 919px) {
  .detail > :not(.photo) { padding-inline: 12px; }
}
@media(min-width: 920px) {
  .detail { display: grid; grid-template-columns: minmax(0, 800px) minmax(320px, 30%); grid-template-rows: auto auto 1fr auto; padding: 0 16px 0 0; column-gap: 18px; border: 0; }
  .detail .author { min-height: 62px; border-bottom: 1px solid var(--line); }
  .detail .copy { margin: 12px 0; }
  .detail .photo { grid-area: 1 / 1 / 5 / 2; }
  .detail .actions { min-height: 60px; border-top: 1px solid var(--line); }
}
</style>
