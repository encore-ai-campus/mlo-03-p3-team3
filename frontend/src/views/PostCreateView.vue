<script setup>
import { ref } from 'vue'
import { createPost } from '../api/posts'

const title = ref('')
const content = ref('')
const submitting = ref(false)
const errorMessage = ref('')
const successMessage = ref('')

async function submitPost() {
  if (submitting.value) return

  errorMessage.value = ''
  successMessage.value = ''
  const post = { title: title.value.trim(), content: content.value.trim() }

  if (!post.title || !post.content) {
    errorMessage.value = '제목과 본문을 입력해 주세요.'
    return
  }

  submitting.value = true
  try {
    const created = await createPost(post)
    title.value = ''
    content.value = ''
    successMessage.value = `게시글을 등록했습니다. 글 번호 ${created.id}`
  } catch {
    errorMessage.value = '게시글을 등록하지 못했습니다. 잠시 후 다시 시도해 주세요.'
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <section aria-labelledby="page-title">
    <h1 id="page-title">게시글 작성</h1>
    <form @submit.prevent="submitPost">
      <label for="post-title">제목 <span>(최대 100자)</span></label>
      <input id="post-title" v-model="title" maxlength="100" required :disabled="submitting">

      <label for="post-content">본문 <span>(최대 2,000자)</span></label>
      <textarea id="post-content" v-model="content" maxlength="2000" rows="8" required :disabled="submitting"></textarea>

      <button type="submit" :disabled="submitting">
        {{ submitting ? '등록 중…' : '게시글 등록' }}
      </button>
    </form>
    <p v-if="errorMessage" role="alert">{{ errorMessage }}</p>
    <p v-if="successMessage" role="status">{{ successMessage }}</p>
  </section>
</template>

<style>
body {
  max-width: 38rem;
  margin: 3rem auto;
  padding: 0 1rem;
  color: #1c2430;
  font-family: system-ui, sans-serif;
}

form {
  display: grid;
  gap: 0.75rem;
}

label span, footer {
  color: #4e5968;
  font-size: 0.875rem;
}

input, textarea, button {
  border: 1px solid #687485;
  border-radius: 0.375rem;
  font: inherit;
  padding: 0.625rem 0.75rem;
}

textarea {
  resize: vertical;
}

button {
  justify-self: start;
  background: #244eb5;
  color: white;
}

button:disabled {
  opacity: 0.65;
}

[role="alert"] {
  color: #a12626;
}

footer {
  margin-top: 2rem;
}
</style>
