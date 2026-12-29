<template>
  <!-- ProfileView의 머리글과 같은 자리·크기 -->
  <div class="head" aria-hidden="true">
    <span class="skeleton round portrait"></span>
    <div class="stack">
      <span class="skeleton line name"></span>
      <div class="row counts"><span v-for="n in 3" :key="n" class="skeleton line"></span></div>
      <span class="skeleton line bio"></span>
    </div>
  </div>
</template>
<style scoped>
.head { display: grid; grid-template-columns: 150px 1fr; align-items: center; gap: 80px; padding: 8px 40px 44px; }
.portrait { width: 150px; height: 150px; justify-self: center; }
.stack { gap: 26px; }
.line { width: 64px; height: 14px; }
.name { width: 180px; height: 20px; }
.counts { gap: 40px; }
.bio { width: min(260px, 90%); }
@media(max-width:720px) {
  .head { grid-template-columns: 76px 1fr; align-items: start; gap: 12px; padding: 0 0 20px; }
  .portrait { width: 72px; height: 72px; }
  .stack { gap: 16px; }
  .counts { gap: 10px; }
  .name { width: 120px; }
}
</style>
