import { ref } from 'vue'

// 폼 전송의 진행 상태와 오류. 보내는 중에는 다시 보내지 않고, 성공하면 true를 준다.
export function useSubmit() {
  const busy = ref(false)
  const error = ref('')
  async function submit(work) {
    if (busy.value) return false
    busy.value = true
    error.value = ''
    try {
      await work()
      return true
    } catch (err) {
      error.value = err.message
      return false
    } finally {
      busy.value = false
    }
  }
  return { busy, error, submit }
}
