<script setup>
import { ref } from 'vue'
import { ads, timeAgo } from '../../api/user'
import { session } from '../../stores/session'
import PostMedia from '../../components/common/PostMedia.vue'
import PromoteView from './PromoteView.vue'
import { adsSite, STATES } from './promotion'

// param이 없으면 낸 광고 목록, 'new'면 게시물 고르기, 글 번호면 광고 문구 쓰기
defineProps({ param: { type: String, default: '' } })
const items = ref(null)
const error = ref('')

async function load() {
  error.value = ''
  try {
    items.value = (await ads.mine()).items
  } catch (err) {
    error.value = err.status === 403 ? '광고주 등록이 끝났거나 멈춘 계정이에요. 운영팀에 문의해 주세요.' : err.message
  }
}
if (session.user.is_advertiser) load()
</script>
<template>
  <div v-if="!session.user.is_advertiser" class="center empty">
    <h1>광고는 광고주로 등록된 계정만 쓸 수 있어요</h1>
    <p class="muted">관리자가 등록하면 이 메뉴가 열려요. 운영팀에 등록을 요청해 주세요.</p>
  </div>
  <div v-else-if="error" class="center"><p role="alert">{{ error }} <button class="blue" @click="load">다시 시도</button></p></div>
  <p v-else-if="!items" class="center muted" role="status">불러오는 중…</p>
  <PromoteView v-else-if="param" :key="param" :param="param" :items="items" @sent="load" />
  <section v-else class="ads">
    <header>
      <h1>광고</h1>
      <a class="secondary" :href="adsSite()" target="_blank" rel="noopener noreferrer">광고 관리</a>
      <a v-if="items.length" class="primary" href="#/ads/new">게시물 홍보하기</a>
    </header>
    <ul v-if="items.length">
      <li v-for="item in items" :key="item.id">
        <div class="thumb"><PostMedia :post="{ title: item.headline, thumbnail_url: item.image_url, thumbnail_kind: 'image' }" thumbnail /></div>
        <div class="grow">
          <strong>{{ item.headline }}</strong>
          <p class="state" :class="STATES[item.state].tone">{{ STATES[item.state].label }}</p>
          <p v-if="item.state === 'rejected'">{{ item.review_note }}</p>
          <p v-else-if="STATES[item.state].text" class="muted">{{ STATES[item.state].text }}</p>
        </div>
        <a v-if="item.state === 'rejected' && item.post_id" class="secondary" :href="'#/ads/' + item.post_id">고쳐서 다시 내기</a>
        <small v-else>{{ timeAgo(item.created_at) }}</small>
      </li>
    </ul>
    <div v-else class="empty">
      <h2>내 게시물을 광고로 내 보세요</h2>
      <p>올린 글을 고르고 문구를 정하면, 승인된 뒤 다른 사람의 피드에 나가요.</p>
      <a class="primary" href="#/ads/new">게시물 고르기</a>
    </div>
  </section>
</template>
<style scoped>
.ads { width: min(100%, 720px); margin: 20px auto; }
header { display: flex; align-items: center; gap: 8px; margin-bottom: 20px; }
header h1 { margin-right: auto; }
ul { margin: 0; padding: 0; list-style: none; border-top: 1px solid var(--line); }
li { display: flex; align-items: center; gap: 16px; padding: 16px 0; border-bottom: 1px solid #efefef; }
li strong { font-size: 15px; }
li .muted { font-size: 13px; }
.thumb { flex: none; width: 72px; border-radius: 8px; overflow: hidden; }
.thumb :deep(strong) { font-size: 11px; line-height: 1.3; padding: 6px; }
.state { display: flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 700; }
.state::before { content: ''; width: 8px; height: 8px; border-radius: 50%; background: currentColor; }
.on { color: #1a7f37; }
.wait { color: #8a5a00; }
.no { color: #c1272d; }
.end { color: #6b6b6b; }
.empty { display: grid; justify-items: center; gap: 8px; }
.empty .primary { margin-top: 12px; }
@media(max-width: 720px) {
  header { flex-wrap: wrap; }
  header h1 { width: 100%; }
  li { flex-wrap: wrap; gap: 12px; }
  li .secondary { width: 100%; }
}
</style>
