<script setup>
import { computed } from 'vue'
import { timeAgo } from '../../api/user'
import { splitMentions } from './mention'
import UserAvatar from './UserAvatar.vue'

// 댓글과 답글 한 줄. 삭제·숨김이면 author가 없고 자리만 남는다.
const props = defineProps({ entry: { type: Object, required: true }, canReply: Boolean })
defineEmits(['reply', 'edit', 'remove', 'report'])
const parts = computed(() => splitMentions(props.entry.content))
</script>
<template>
  <div v-if="entry.author" class="comment" :data-comment="entry.id">
    <a :href="'#/profile/' + entry.author.handle" tabindex="-1" aria-hidden="true"><UserAvatar :handle="entry.author.handle" :name="entry.author.nickname" :src="entry.author.avatar_url || ''" /></a>
    <div class="body">
      <a :href="'#/profile/' + entry.author.handle"><b>{{ entry.author.handle }}</b></a>
      <time class="muted" :datetime="entry.created_at">{{ timeAgo(entry.created_at) }}</time>
      <p><template v-for="(part, i) in parts" :key="i"><a v-if="part.handle" class="mention" :href="'#/profile/' + part.handle">{{ part.text }}</a><template v-else>{{ part.text }}</template></template></p>
      <div class="tools">
        <button v-if="canReply && entry.status === 'active'" @click="$emit('reply')">답글 달기</button>
        <template v-if="entry.is_mine">
          <button v-if="entry.status === 'active'" @click="$emit('edit')">수정</button>
          <button @click="$emit('remove')">삭제</button>
        </template>
        <button v-else @click="$emit('report')">신고</button>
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
.mention { color: #00376b; }
.tools { display: flex; gap: 12px; margin-top: 4px; }
.tools button { min-width: 0; min-height: 24px; padding: 0; font-size: 12px; font-weight: 600; color: var(--muted); }
.gone { padding: 8px 0; }
</style>
