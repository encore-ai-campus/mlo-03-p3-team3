<script setup>
import { computed, ref } from 'vue'
import { offers, poster, posterImage } from './offers'

const props = defineProps({
  handle: { type: String, required: true },
  title: { type: String, default: '' },
  body: { type: String, default: '' },
})
const offer = computed(() => offers.find(row => row[0] === props.handle))
const custom = computed(() => !offer.value && props.handle !== 'all')
const customTitle = computed(() => props.title || '가상 상품·서비스 소개')
const customBody = computed(() => props.body || '광고에 담긴 주제를 소개하는 시연 화면입니다.')
const selected = ref('')
const done = ref(false)
const isPoster = props.handle === poster.handle
const image = ref(isPoster ? posterImage(new URLSearchParams(location.hash.slice(1)).get('image')) : '')
if (isPoster) document.title = poster.title + ' · TMI 시연'
</script>

<template>
  <main class="page">
    <header><a href="/?demo-ad=all"><b>tmi.</b> 가상 광고 모음</a><span>시연 페이지</span></header>
    <p class="notice">시연용 가상 광고입니다. 실제 업체와 제휴하지 않으며 결제나 신청이 이루어지지 않습니다.</p>
    <section v-if="isPoster" class="product poster">
      <img v-if="image" :src="image" :alt="poster.title" @error="image = ''">
      <div v-else class="art">광고 이미지를 불러올 수 없습니다.</div>
      <div>
        <small>@{{ poster.handle }} · 시연용 가상 광고</small>
        <h1>{{ poster.title }}</h1>
        <p>짱구는 못말리지요~</p>
        <a href="/TMI-ad-preview.html?demo-ad=all">다른 가상 광고 보기 →</a>
      </div>
    </section>
    <template v-else-if="offer || custom">
      <section class="product">
        <div class="art" aria-hidden="true">{{ offer ? offer[2] : customTitle }}</div>
        <div><small>{{ offer ? `${offer[1]} · ${offer[3]}` : '시연용 가상 소개' }}</small><h1>{{ offer ? offer[2] : customTitle }}</h1>
          <strong>{{ offer ? offer[4] : '실제 가격·신청 정보 없음' }} <small>시연 예시</small></strong>
          <p>{{ offer ? '가상 상품과 서비스의 정보를 살펴보고 선택해 보세요.' : customBody }}</p>
          <fieldset><legend>선택 옵션</legend>
            <button v-for="choice in ['기본 구성', '선물 구성']" :key="choice" :aria-pressed="selected === choice" @click="selected = choice; done = false">{{ choice }}</button>
          </fieldset>
          <button class="action" @click="done = !done">{{ done ? '체험 완료' : '가상으로 선택하기' }}</button>
          <p v-if="done" role="status">시연이 완료됐습니다. 결제나 신청 정보는 전송되지 않습니다.</p>
        </div>
      </section>
    </template>
    <section v-else><h1>가상 광고 모음</h1><nav><a v-for="row in offers" :key="row[0]" :href="'/?demo-ad=' + row[0]">{{ row[1] }}<br>{{ row[2] }} →</a></nav></section>
  </main>
</template>

<style scoped>
.poster img { width: 100%; height: auto; border-radius: 24px; }
.poster a { display: inline-block; margin-top: 12px; padding: 12px 18px; background: #16483c; color: white; border-radius: 12px; text-decoration: none; }
.page{max-width:920px;margin:auto;padding:20px;color:#20332d;font:16px/1.6 system-ui,sans-serif}header{display:flex;justify-content:space-between;align-items:center;margin-bottom:22px}header a{color:inherit;text-decoration:none}b{font-size:30px;color:#08735f;margin-right:10px}.notice{background:#eaf4ef;padding:12px 16px;border-radius:12px}.product{display:grid;grid-template-columns:1fr 1fr;gap:36px;align-items:center;margin:38px 0}.art{min-height:300px;border-radius:24px;background:#e8d8c4;display:grid;place-items:center;text-align:center;padding:24px;font-size:28px;color:#614331}.product h1{font-size:34px}.product strong{font-size:23px}small{font-size:14px;color:#547067}fieldset{border:0;padding:0;margin:22px 0}button{padding:11px 16px;border:1px solid #71827c;border-radius:10px;background:white;margin-right:8px;cursor:pointer}button[aria-pressed=true],.action{background:#16483c;color:white}.action{width:100%;padding:14px}nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}nav a{padding:18px;background:#edf4f1;border-radius:12px;color:#19483d;text-decoration:none}@media(max-width:650px){.product{grid-template-columns:1fr;gap:18px;margin:22px 0}.art{min-height:190px}.product h1{font-size:28px}}
</style>
