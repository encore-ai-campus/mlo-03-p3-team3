<script setup>
import { computed, ref } from 'vue'
import { me, state, toggle } from '../../stores/demo'
import UserIcon from '../../components/common/UserIcon.vue'

const tab = ref('내 조치')
const appeal = ref(false)
const reason = ref('')
const reports = computed(() => state.reports.filter(item => item.by === state.current))
</script>
<template>
  <section class="center stack">
    <header class="row">
      <UserIcon name="safety" />
      <div><h1>안전 센터</h1>
        <p>내 계정에 내려진 조치, 내가 한 신고, 차단한 계정을 한곳에서 확인해요.</p>
      </div>
    </header>
    <div class="tabs">
      <button v-for="label in ['내 조치','신고 내역','차단한 계정']" :key="label" :aria-pressed="tab === label" @click="tab = label">{{ label }}</button>
    </div>
    <template v-if="tab === '내 조치'">
      <div v-if="state.current === 'jimin_tmi'" class="stack action">
        <small><b>댓글 숨김</b> 12월 17일 21:14 · 정책 v1.2 · 비방 표현</small>
        <h2>회원님의 댓글 1개가 숨김 처리됐어요.</h2>
        <blockquote>“그 팀 응원하는 사람들은 다 생각이 없나 봐요”</blockquote>
        <p>특정 집단을 깎아내리는 표현으로 판단했어요. 판단이 잘못됐다고 생각하면 30일 안에 이의를 제기할 수 있어요.</p>
        <p v-if="me.appeal" role="status">이의제기를 접수했어요. · 미리보기</p>
        <form v-else-if="appeal" class="stack" @submit.prevent="me.appeal = reason.trim()">
          <label>이의제기 사유<textarea v-model="reason" maxlength="500" required></textarea></label>
          <button class="primary" :disabled="!reason.trim()">제출</button>
          <button type="button" @click="appeal = false">취소</button>
        </form>
        <button v-else class="primary" @click="appeal = true">이의제기</button>
      </div>
      <p v-else>내 계정에 내려진 조치가 없어요.</p>
    </template>
    <template v-else-if="tab === '신고 내역'">
      <p v-for="item in reports" :key="item.key">{{ item.title }} · {{ item.reason }} · 접수됨 (미리보기)</p>
      <p v-if="!reports.length">아직 신고한 내역이 없어요.</p>
    </template>
    <template v-else>
      <div v-for="handle in me.blocked" :key="handle" class="row">
        <b class="grow">{{ handle }}</b><button class="secondary" @click="toggle(me.blocked, handle)">차단 해제</button>
      </div>
      <p v-if="!me.blocked.length">차단한 계정이 없어요.</p>
    </template>
  </section>
</template>
<style scoped>
.action { padding: 24px; border: 1px solid var(--line); border-radius: 12px; }
header svg { width: 52px; height: 52px; padding: 13px; border-radius: 14px; color: var(--blue); background: #e8eeff; flex: none; }
header p { color: var(--muted); }
.action small b { padding: 4px 10px; background: #fff2d8; color: #834f0e; border-radius: 16px; }
.action > button { justify-self: end; }
blockquote { background: #fafafa; padding: 16px; margin: 0; }
</style>
