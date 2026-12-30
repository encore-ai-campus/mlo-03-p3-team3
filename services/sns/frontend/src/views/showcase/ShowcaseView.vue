<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  handle: { type: String, required: true },
  title: { type: String, default: '' },
  body: { type: String, default: '' },
})
const offers = [
  ['ongyeol_knit', '온결니트', '목이 편한 하프넥 니트', '겨울 니트', '42,000원'],
  ['harukan_note', '하루칸문구', '날짜를 비워 둔 새해 노트', '다이어리와 기록', '14,000원'],
  ['morang_roastery', '모랑로스터리', '저녁에 마셔도 되는 커피', '디카페인 원두', '18,000원'],
  ['slowstep_run', '느린걸음러닝', '1분 뛰고 2분 걷는 모임', '초보 러닝 모임', '24분'],
  ['durebak_soft', '두레박소프트', '과제 없는 신입 개발자 채용', '개발자 채용', '신입'],
  ['golmok_film', '골목현상소', '서랍 속 필름, 이제 맡겨 보세요', '필름 현상과 스캔', '9,000원'],
  ['banjeol_trip', '반절여행', '점심 먹고 떠나는 반나절 여행', '반나절 소규모 여행', '4시간'],
  ['beonjim_hwabang', '번짐화방', '처음 잡는 붓, 두 시간이면 한 장', '수채화 재료와 수업', '2시간'],
  ['sesutgal_pet', '세숟갈', '재료가 세 가지뿐인 간식', '강아지와 고양이 간식', '소포장'],
  ['hanppyeom_banchan', '한뼘반찬', '밥만 하면 되는 저녁', '1인분 반찬', '1인분'],
  ['byeotjari_plant', '볕자리식물', '햇빛이 적은 집에도 식물을', '햇빛이 적은 집의 식물', '실내 식물'],
  ['neoguri_night', '밤샘너구리', '퇴근하고 20분, 너구리 우체국', '작은 인디게임 팀', '20분'],
  ['seorap_hankan', '서랍한칸', '오늘은 서랍 한 칸만', '작은 정리 소품', '4개 구성'],
  ['osolgil_data', '오솔길데이터', '데이터 엔지니어 인턴을 찾습니다', '데이터 엔지니어 채용', '인턴'],
  ['slow_sangyeong', '느린상영회', '영화 보고 바로 헤어지지 않는 모임', '동네 작은 상영 모임', '월 1회'],
]
const offer = computed(() => offers.find(row => row[0] === props.handle))
const custom = computed(() => !offer.value && props.handle !== 'all')
const customTitle = computed(() => props.title || '가상 상품·서비스 소개')
const customBody = computed(() => props.body || '광고에 담긴 주제를 소개하는 시연 화면입니다.')
const selected = ref('')
const done = ref(false)
</script>

<template>
  <main class="page">
    <header><a href="/?demo-ad=all"><b>tmi.</b> 가상 광고 모음</a><span>시연 페이지</span></header>
    <p class="notice">시연용 가상 광고입니다. 실제 업체와 제휴하지 않으며 결제나 신청이 이루어지지 않습니다.</p>
    <template v-if="offer || custom">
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
.page{max-width:920px;margin:auto;padding:20px;color:#20332d;font:16px/1.6 system-ui,sans-serif}header{display:flex;justify-content:space-between;align-items:center;margin-bottom:22px}header a{color:inherit;text-decoration:none}b{font-size:30px;color:#08735f;margin-right:10px}.notice{background:#eaf4ef;padding:12px 16px;border-radius:12px}.product{display:grid;grid-template-columns:1fr 1fr;gap:36px;align-items:center;margin:38px 0}.art{min-height:300px;border-radius:24px;background:#e8d8c4;display:grid;place-items:center;text-align:center;padding:24px;font-size:28px;color:#614331}.product h1{font-size:34px}.product strong{font-size:23px}small{font-size:14px;color:#547067}fieldset{border:0;padding:0;margin:22px 0}button{padding:11px 16px;border:1px solid #71827c;border-radius:10px;background:white;margin-right:8px;cursor:pointer}button[aria-pressed=true],.action{background:#16483c;color:white}.action{width:100%;padding:14px}nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:12px}nav a{padding:18px;background:#edf4f1;border-radius:12px;color:#19483d;text-decoration:none}@media(max-width:650px){.product{grid-template-columns:1fr;gap:18px;margin:22px 0}.art{min-height:190px}.product h1{font-size:28px}}
</style>
