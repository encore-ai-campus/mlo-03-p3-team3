<script setup>
import { ref } from 'vue'
import { api } from '../../api/admin/session'
import { useResource } from '../../api/admin/resource'
import { label, tone, when } from '../../views/admin/format'
import RequestStatus from './RequestStatus.vue'

const { data, error, busy, reload } = useResource(() => 'admin/advertisers?limit=50')
const handle = ref('')
const name = ref('')
const failed = ref('')
const notice = ref('')
const saving = ref(false)

async function register() {
  if (saving.value) return
  saving.value = true
  failed.value = notice.value = ''
  try {
    const id = handle.value.trim().replace(/^@/, '')
    await api('admin/advertisers', { method: 'POST', body: { handle: id, name: name.value } })
    notice.value = `@${id} 회원을 광고주로 등록했습니다.`
    handle.value = name.value = ''
    await reload()
  } catch (err) {
    failed.value = err.message
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <article class="panel stack">
    <div><h2>광고주</h2><p class="muted">등록한 회원에게만 SNS의 광고 메뉴와 광고주 사이트가 열립니다.</p></div>
    <form class="tools" @submit.prevent="register">
      <input v-model="handle" aria-label="회원 아이디" placeholder="회원 아이디" maxlength="21" required>
      <input v-model.trim="name" aria-label="광고주 이름" placeholder="광고주 이름" maxlength="100" required>
      <button class="primary" :disabled="saving">광고주 등록</button>
    </form>
    <p v-if="failed" role="alert">{{ failed }}</p>
    <p v-if="notice" role="status">{{ notice }}</p>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <p v-if="data && !data.items.length" class="muted">등록한 광고주가 없습니다.</p>
    <div v-else-if="data" class="scroll"><table>
      <thead><tr><th>이름</th><th>아이디</th><th>상태</th><th>등록일</th></tr></thead>
      <tbody><tr v-for="row in data.items" :key="row.id">
        <td>{{ row.name }}</td><td>@{{ row.handle }}</td>
        <td><span class="tag" :class="tone(row.status)">{{ label(row.status) }}</span></td><td>{{ when(row.created_at) }}</td>
      </tr></tbody>
    </table></div>
  </article>
</template>
<style scoped>
input { flex: 1; min-width: 150px; }
</style>
