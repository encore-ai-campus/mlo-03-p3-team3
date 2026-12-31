<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'
import { people, posts, otherName } from '../../api/user'
import { session } from '../../stores/session'
import PostMedia from './PostMedia.vue'
import UserAvatar from './UserAvatar.vue'

// 마우스를 올리면 프로필을 미리 보여 준다. 누르면 원래대로 프로필로 간다.
const props = defineProps({ handle: { type: String, required: true } })
const open = ref(false)
const user = ref(null)
const tiles = ref([])
const mine = computed(() => props.handle === session.user?.handle)
let timer

async function show() {
  open.value = true
  if (user.value) return
  try {
    const [profile, page] = await Promise.all([
      people.profile(props.handle),
      posts.byUser(props.handle).catch(() => ({ items: [] })),
    ])
    user.value = profile
    tiles.value = page.items.slice(0, 3)
  } catch {
    open.value = false
  }
}
// 지나가는 마우스에는 열지 않고, 카드로 옮겨 가는 동안에는 닫지 않는다.
function enter() {
  if (!matchMedia('(hover: hover)').matches) return
  clearTimeout(timer)
  timer = setTimeout(show, 400)
}
function leave() {
  clearTimeout(timer)
  timer = setTimeout(() => { open.value = false }, 200)
}
async function follow() {
  const on = !user.value.followed_by_me
  try {
    await people.follow(props.handle, on)
    user.value.followed_by_me = on
    user.value.follower_count += on ? 1 : -1
  } catch {
    // 실패하면 버튼이 그대로 남는다.
  }
}
onBeforeUnmount(() => clearTimeout(timer))
</script>
<template>
  <span class="hover" @mouseenter="enter" @mouseleave="leave">
    <slot />
    <Transition name="pop">
    <div v-if="open && user" class="card">
      <a class="who" :href="'#/profile/' + handle">
        <UserAvatar :handle="handle" :name="user.nickname" :src="user.avatar_url || ''" />
        <span><b>{{ handle }}</b><small v-if="otherName(user)">{{ otherName(user) }}</small></span>
      </a>
      <dl>
        <div><dd>{{ user.post_count }}</dd><dt>게시물</dt></div>
        <div><dd>{{ user.follower_count }}</dd><dt>팔로워</dt></div>
        <div><dd>{{ user.following_count }}</dd><dt>팔로잉</dt></div>
      </dl>
      <div v-if="tiles.length" class="tiles">
        <a v-for="item in tiles" :key="item.id" :href="'#/post/' + item.id" :aria-label="item.title"><PostMedia :post="item" thumbnail /></a>
      </div>
      <button v-if="!mine && !user.blocked_by_me" :class="user.followed_by_me ? 'secondary' : 'primary'" @click="follow">{{ user.followed_by_me ? '팔로잉' : '팔로우' }}</button>
    </div>
    </Transition>
  </span>
</template>
<style scoped>
.hover { position: relative; display: flex; min-width: 0; }
.card { position: absolute; z-index: 3; top: 100%; left: 0; width: 360px; padding: 16px 0; border-radius: 12px; background: white; box-shadow: 0 4px 24px #0003; display: grid; gap: 16px; font-weight: 400; cursor: default; }
/* 이름 쪽에서 커지며 나타나고, 사라질 때는 더 빨리 빠진다. */
.card { transform-origin: 24px 0; }
.pop-enter-active { transition: opacity .18s var(--ease-out), transform .18s var(--ease-out); }
.pop-leave-active { transition: opacity .12s ease-in, transform .12s ease-in; }
.pop-enter-from, .pop-leave-to { opacity: 0; transform: translateY(-4px) scale(.96); }
@media (prefers-reduced-motion: reduce) { .pop-enter-active, .pop-leave-active { transition: opacity .12s; } .pop-enter-from, .pop-leave-to { transform: none; } }
.who { --size: 56px; display: flex; align-items: center; gap: 12px; padding: 0 16px; }
.who span { display: grid; min-width: 0; }
.who b { font-size: 16px; }
.who small { color: var(--muted); font-size: 14px; }
dl { display: grid; grid-template-columns: repeat(3, 1fr); margin: 0; text-align: center; }
dd { margin: 0; font-weight: 700; font-variant-numeric: tabular-nums; }
.tiles { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 2px; }
.tiles a { display: block; min-width: 0; aspect-ratio: 1; overflow: hidden; }
.card > button { margin: 0 16px; border-radius: 8px; }
</style>
