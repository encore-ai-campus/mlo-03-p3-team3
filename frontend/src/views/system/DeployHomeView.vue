<script setup>
import { onMounted, ref } from 'vue'
import { getHealth } from '../../api/health'
import PostCreateView from '../posts/PostCreateView.vue'

const status = ref('checking')
const server = ref('')

async function checkConnection() {
  status.value = 'checking'
  try {
    const health = await getHealth()
    server.value = health.server
    status.value = 'ready'
  } catch {
    status.value = 'failed'
  }
}

onMounted(checkConnection)
</script>

<template>
  <h1>배포 연결 확인</h1>

  <dl class="checks">
    <div>
      <dt>웹 페이지</dt>
      <dd>정상</dd>
    </div>
    <div>
      <dt>FastAPI</dt>
      <dd role="status" :data-state="status">
        <template v-if="status === 'checking'">연결 확인 중…</template>
        <template v-else-if="status === 'ready'">연결 성공 <code>{{ server }}</code></template>
        <template v-else>연결 실패</template>
      </dd>
    </div>
  </dl>

  <button type="button" :disabled="status === 'checking'" @click="checkConnection">
    연결 다시 확인
  </button>

  <details>
    <summary>글쓰기 화면</summary>
    <PostCreateView />
  </details>
</template>

<style scoped>
.checks {
  margin: 1.5rem 0 1rem;
  border-block: 1px solid #d9e2eb;
}

.checks > div {
  display: grid;
  grid-template-columns: minmax(5.5rem, 1fr) minmax(0, 2fr);
  gap: 0.75rem;
  padding: 0.75rem 0;
}

.checks > div + div {
  border-top: 1px solid #d9e2eb;
}

dt {
  font-weight: 600;
}

dd {
  margin: 0;
  overflow-wrap: anywhere;
}

[data-state="ready"] {
  color: #1d614c;
}

[data-state="failed"] {
  color: #a12626;
}

details {
  margin-top: 2rem;
}

summary {
  cursor: pointer;
  color: #244eb5;
}

button:focus-visible,
summary:focus-visible {
  outline: 2px solid #244eb5;
  outline-offset: 3px;
}
</style>
