<template>
  <!-- ProfileView의 머리글과 같은 자리·크기 -->
  <div class="head" aria-hidden="true">
    <span class="skeleton round portrait"></span>
    <div class="about">
      <span class="skeleton line name"></span>
      <div class="row counts"><span v-for="n in 3" :key="n" class="skeleton line"></span></div>
      <span class="skeleton line bio"></span>
    </div>
    <span class="skeleton button"></span>
  </div>
</template>
<style scoped>
.head { display: grid; grid-template-columns: 150px 1fr; align-items: center; gap: 24px 32px; width: min(100%, 600px); margin: 0 auto; padding: 16px 0 40px; }
.portrait { width: 150px; height: 150px; }
.about { display: grid; gap: 18px; }
.line { width: 64px; height: 14px; }
.name { width: 180px; height: 20px; }
.counts { gap: 18px; }
.bio { width: min(260px, 90%); }
.button { grid-column: 1 / -1; height: 44px; border-radius: 12px; }
@media(max-width:720px) {
  .head { grid-template-columns: 88px 1fr; gap: 16px; padding: 4px 0 20px; }
  .portrait { width: 88px; height: 88px; }
  .about { gap: 14px; }
  .counts { gap: 12px; }
  .name { width: 120px; }
}
</style>
