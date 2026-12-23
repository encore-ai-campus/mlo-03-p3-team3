<template>
  <div aria-hidden="true">
    <div v-for="n in 3" :key="n" class="row">
      <span class="skeleton round avatar"></span>
      <div class="grow"><span class="skeleton line short"></span><span class="skeleton line"></span></div>
    </div>
  </div>
</template>
<style scoped>
.row { padding: 8px 0; }
.avatar { width: 32px; height: 32px; flex: none; }
.line { width: 80%; height: 10px; margin: 6px 0; }
.short { width: 34%; }
</style>
