<script setup>
defineProps({ what: { type: String, default: '' }, detail: { type: String, default: '잠시 후 다시 시도해 주세요.' } })
defineEmits(['retry'])
</script>
<template>
  <!-- 내용이 나올 자리에 한 번만 보여 준다. 화면 위에 따로 띄우지 않는다. -->
  <div class="load-failed" role="alert">
    <b>{{ what ? what + ' 불러오지 못했어요' : '연결하지 못했어요' }}</b>
    <p>{{ detail }}</p>
    <button type="button" class="secondary" @click="$emit('retry')">다시 시도</button>
  </div>
</template>
<style scoped>
.load-failed { display: grid; justify-items: center; gap: 6px; padding: 56px 16px; border: 0; color: inherit; text-align: center; }
b { font-size: 16px; }
p { color: var(--muted); font-size: 14px; }
button { margin-top: 10px; }
</style>
