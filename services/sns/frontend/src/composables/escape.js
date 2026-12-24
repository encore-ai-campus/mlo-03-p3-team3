import { onMounted, onUnmounted } from 'vue'

// 모달·패널은 포커스 위치와 상관없이 Esc로 닫는다(handoff Modal·SidePanel 규칙).
export function useEscape(close) {
  const handler = event => {
    if (event.key === 'Escape' && !event.defaultPrevented) close(event)
  }
  onMounted(() => window.addEventListener('keydown', handler))
  onUnmounted(() => window.removeEventListener('keydown', handler))
}
