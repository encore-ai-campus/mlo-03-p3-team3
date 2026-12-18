<script setup>
defineOptions({name:'AdminStatistics'})
import TrendChart from '../../../components/admin/TrendChart.vue'
</script>
<template>
  <section class="stack">
    <TrendChart title="신규 가입 추이" metric="joins" />
    <TrendChart title="게시글 작성 추이" metric="posts" />
  </section>
</template>
