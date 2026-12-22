<template>
  <!-- PostCard와 같은 자리·크기로 두어 글이 나타날 때 화면이 밀리지 않게 한다. -->
  <div class="post" aria-hidden="true">
    <div class="row author"><span class="skeleton round avatar"></span><span class="skeleton name"></span></div>
    <span class="skeleton photo"></span>
    <div class="row actions"><span v-for="n in 2" :key="n" class="skeleton round"></span></div>
    <span class="skeleton line short"></span>
    <span class="skeleton line"></span>
  </div>
</template>
<style scoped>
.post { display: flex; flex-direction: column; gap: 8px; padding-bottom: 12px; border-bottom: 1px solid var(--line); }
.author { min-height: 44px; }
.avatar { width: 32px; height: 32px; }
.name { width: 120px; height: 12px; }
.photo { width: 100%; aspect-ratio: 1; }
.actions { min-height: 40px; }
.actions span { width: 24px; height: 24px; }
.line { width: 70%; height: 12px; margin: 4px 0; }
.short { width: 24%; }
</style>
