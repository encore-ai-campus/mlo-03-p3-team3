<script setup>
import { timeAgo } from '../../api/user'
import MentionText from './MentionText.vue'
import UserAvatar from './UserAvatar.vue'

// 댓글과 답글 한 줄. 삭제·숨김이면 author가 없고 자리만 남는다.
defineProps({ entry: { type: Object, required: true }, canReply: Boolean })
defineEmits(['reply', 'more'])
</script>
<template>
  <div v-if="entry.author" class="comment" :data-comment="entry.id">
    <a :href="'#/profile/' + entry.author.handle" tabindex="-1" aria-hidden="true"><UserAvatar :handle="entry.author.handle" :name="entry.author.nickname" :src="entry.author.avatar_url || ''" /></a>
    <div class="body">
      <a :href="'#/profile/' + entry.author.handle"><b>{{ entry.author.handle }}</b></a>
      <time class="muted" :datetime="entry.created_at">{{ timeAgo(entry.created_at) }}</time>
      <p><MentionText :text="entry.content" /></p>
      <div class="tools">
        <button v-if="canReply && entry.status === 'active'" @click="$emit('reply')">답글 달기</button>
        <button class="dots" aria-label="댓글 옵션" aria-haspopup="dialog" @click="$emit('more')">•••</button>
      </div>
    </div>
  </div>
  <p v-else class="gone muted">{{ entry.status === 'deleted' ? '삭제된 댓글입니다.' : '숨김 처리된 댓글입니다.' }}</p>
</template>
<style scoped>
.comment { display: flex; align-items: flex-start; gap: 12px; padding: 8px 0; }
.body { flex: 1; min-width: 0; }
time { margin-left: 6px; }
p { padding: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.tools { display: flex; align-items: center; gap: 4px; margin: 2px 0 0 -4px; }
.tools button { min-width: 0; min-height: 28px; padding: 0 4px; font-size: 12px; font-weight: 600; color: var(--muted); }
/* 옵션은 마우스를 올리거나 키보드로 들어왔을 때만 보인다. 마우스가 없는 기기에서는 늘 보인다. */
.dots { letter-spacing: 1px; opacity: 0; }
.comment:hover .dots, .comment:focus-within .dots { opacity: 1; }
@media (hover: none) { .dots { opacity: 1; } }
.gone { padding: 8px 0; }
</style>
