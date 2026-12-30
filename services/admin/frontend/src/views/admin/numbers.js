export function display(value) {
  return value==null?'—':value.toLocaleString('ko-KR')
}
export function delta(current,previous) {
  if(current==null || !previous) return '비교 불가'
  const pct = Math.round((current-previous)*1000/previous)/10
  return (pct>0?'+':'')+pct+'%'
}
export const pageCount = (total, size) => Math.max(1, Math.ceil(total / size))
// 지금 쪽을 가운데에 두고 번호를 다섯 개까지 보여 준다.
export function pageWindow(page, pages, width = 5) {
  const start = Math.max(1, Math.min(page - Math.floor(width / 2), pages - width + 1))
  return Array.from({ length: Math.min(width, pages) }, (_, i) => start + i)
}
// 나눌 값이 없으면 0%가 아니라 아직 알 수 없는 값이다.
export const percent = (part, whole) => whole ? Math.round(part * 1000 / whole) / 10 : null
export function ago(seconds) {
  const passed = Math.max(0, Math.floor(seconds))
  if (passed < 60) return passed + '초 전'
  return passed < 3600 ? Math.floor(passed / 60) + '분 전' : Math.floor(passed / 3600) + '시간 전'
}
// 가운데 눈금도 정수가 되도록 세로축의 끝을 고른다.
export function axisMax(value) {
  for (let unit = 1; ; unit *= 10) {
    const found = [2, 4, 6, 8, 10].find(n => n * unit >= value)
    if (found) return found * unit
  }
}
// '2026-12-30', '2026-12-30 14', '2026-12-30 14:05'를 가로축에 맞게 줄인다.
export function axisLabel(label, before = '') {
  const [day, time] = label.split(' ')
  const date = `${day.slice(5, 7)}. ${day.slice(8, 10)}.`
  if (!time) return date
  const clock = time.includes(':') ? time : time + '시'
  return before.startsWith(day) ? clock : `${date} ${clock}`
}
