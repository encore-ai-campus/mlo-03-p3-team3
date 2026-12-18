<script setup>
import { computed, ref } from 'vue'
import { account, me, state, people, posts, visible, follow, block } from '../../stores/demo'
import UserAvatar from '../../components/common/UserAvatar.vue'
import UserIcon from '../../components/common/UserIcon.vue'
import PostMedia from '../../components/common/PostMedia.vue'

const props = defineProps({ handle: { type: String, required: true } })
const user = computed(() => visible(props.handle) && account(props.handle))
const mine = computed(() => props.handle === state.current)
const followers = computed(() => people.value.filter(item => item.following.includes(props.handle)))
const following = computed(() => people.value.filter(item => user.value.following.includes(item.handle)))
const authored = computed(() => posts.value.filter(item => item.author === props.handle))
const list = computed(() => saved.value ? posts.value.filter(item => me.value.saved.includes(item.id)) : authored.value)
const saved = ref(false)
const panel = ref('')
</script>

<template>
  <section v-if="user" class="profile">
    <header>
      <div class="portrait"><UserAvatar :handle="handle" /></div>
      <div class="stack">
        <div class="row">
          <h1>{{ handle }}</h1>
          <template v-if="mine">
            <a class="secondary" href="#/settings">프로필 편집</a>
            <a class="mobile" href="#/safety">안전 센터</a>
            <a class="mobile" href="#/settings" aria-label="설정"><UserIcon name="settings" /></a>
          </template>
          <template v-else>
            <button :class="me.following.includes(handle) ? 'secondary' : 'primary'" @click="follow(user)">{{ me.following.includes(handle) ? '팔로잉' : '팔로우' }}</button>
            <a class="secondary" :href="'#/messages/' + handle">메시지</a>
            <button aria-label="프로필 옵션" @click="panel = '계정 차단'">•••</button>
          </template>
        </div>
        <div class="row counts">
          <span>게시물 <b>{{ authored.length }}</b></span>
          <button @click="panel = '팔로워'">팔로워 <b>{{ followers.length }}</b></button>
          <button @click="panel = '팔로우'">팔로우 <b>{{ following.length }}</b></button>
        </div>
        <p><b>{{ user.nickname }}</b><br>{{ user.bio }}</p>
      </div>
    </header>
    <div class="filters">
      <button :aria-pressed="!saved" @click="saved = false"><UserIcon name="grid" />게시물</button>
      <button v-if="mine" :aria-pressed="saved" @click="saved = true"><UserIcon name="saved" />저장됨</button>
    </div>
    <div class="tiles">
      <a v-for="item in list" :key="item.id" :href="'#/post/' + item.id" :aria-label="item.title">
        <PostMedia :post="item" thumbnail />
        <span><UserIcon name="heart" />{{ item.count + item.likes.length }} <UserIcon name="comment" />{{ item.comments.length }}</span>
      </a>
    </div>
    <p v-if="!list.length" class="empty">아직 게시물이 없어요.</p>
    <div v-if="panel" class="shade" @click.self="panel = ''" @keydown.esc="panel = ''">
      <section class="dialog" role="dialog" :aria-label="panel">
        <h2>{{ panel }}</h2>
        <template v-if="panel === '계정 차단'">
          <p>{{ handle }}님과 서로 팔로우가 해제되고 글과 프로필이 보이지 않아요.</p>
          <button class="danger" @click="block(user)">차단하기</button>
        </template>
        <template v-else>
          <a v-for="item in panel === '팔로워' ? followers : following" :key="item.handle" class="row" :href="'#/profile/' + item.handle">
            <UserAvatar :handle="item.handle" />{{ item.handle }} · {{ item.nickname }}
          </a>
          <p v-if="!(panel === '팔로워' ? followers : following).length">표시할 계정이 없어요.</p>
        </template>
        <button class="secondary" @click="panel = ''">닫기</button>
      </section>
    </div>
  </section>
  <p v-else class="empty">프로필을 찾을 수 없어요.</p>
</template>
<style scoped>
.profile { max-width: 935px; margin: 12px auto 0; }
header { display: grid; grid-template-columns: 150px 1fr; align-items: center; gap: 80px; padding: 8px 40px 44px; }
.portrait { --size: 150px; font-size: 56px; justify-self: center; }
.stack { gap: 18px; }
.row { flex-wrap: wrap; }
h1 { font-size: 20px; font-weight: 400; margin-right: 12px; }
.counts { gap: 40px; font-size: 16px; }
header p { white-space: pre-line; }
header .mobile { display: none; }
header .secondary, header .primary { min-height: 32px; padding-block: 4px; }
.filters { display: flex; justify-content: center; gap: 40px; border-top: 1px solid var(--line); }
.filters button { display: flex; align-items: center; gap: 6px; height: 52px; margin-top: -1px; color: var(--muted); font-size: 13px; font-weight: 700; }
.filters svg { width: 14px; }
.filters [aria-pressed=true] { border-top: 1px solid; color: black; }
.tiles { display: grid; grid-template-columns: repeat(3,minmax(0,1fr)); gap: 4px; }
.tiles a[aria-label] { display: block; position: relative; opacity: 1; aspect-ratio: 1; }
.tiles span { display: none; position: absolute; inset: 0; align-items: center; justify-content: center; gap: 6px; background: #0006; color: white; font-weight: 700; }
.tiles a:is(:hover,:focus-visible) span { display: flex; }
@media(max-width:720px) {
  header { grid-template-columns: 76px 1fr; align-items: start; gap: 12px; padding: 0 0 20px; }
  .portrait { --size: 72px; font-size: 26px; }
  header .mobile { display: inline-flex; align-items: center; }
  .counts { gap: 10px; font-size: 13px; }
  .stack { gap: 12px; }
}
</style>
