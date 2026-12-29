<script setup>
defineProps({ busy:Boolean, error:String })
defineEmits(['retry'])
</script>
<template>
  <p v-if="busy" class="panel muted" role="status">불러오는 중…</p>
  <div v-else-if="error" class="panel line" role="alert">
    {{ error }} <button @click="$emit('retry')">다시 시도</button>
  </div>
</template>
