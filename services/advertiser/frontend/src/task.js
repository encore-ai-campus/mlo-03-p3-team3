import { ref } from 'vue'

// 요청의 진행 상태와 오류를 한 곳에서 다룬다. 로그인이 끝났으면 expired를 알린다.
// describe는 화면에 보일 오류 문구를 정한다. 늦게 끝난 이전 요청은 상태를 바꾸지 않으며,
// work는 current()로 자기가 마지막 요청인지 확인한다.
export function useTask(emit, describe = err => err.message) {
  const busy = ref(false)
  const error = ref('')
  let latest = 0
  async function run(work) {
    const request = ++latest
    const current = () => request === latest
    busy.value = true
    error.value = ''
    try {
      await work(current)
    } catch (err) {
      if (err.status === 401) emit('expired')
      else if (current()) error.value = describe(err)
    } finally {
      if (current()) busy.value = false
    }
  }
  return { busy, error, run }
}
