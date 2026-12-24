// 사진 없는 글 카드의 배경색. 서버에는 배경색(#rrggbb)만 저장하고 글자색은 여기서 정한다.
// 기본색은 null로 저장해, 나중에 기본 디자인이 바뀌면 함께 바뀐다.
export const POST_COLORS = [
  { label: '기본', value: null, background: '#f6efdf', color: '#563d24' },
  { label: '파랑', value: '#e8eeff', background: '#e8eeff', color: '#0b3ba8' },
  { label: '민트', value: '#e3f4ee', background: '#e3f4ee', color: '#0f4535' },
  { label: '분홍', value: '#fce9ef', background: '#fce9ef', color: '#74233d' },
]

export function postColorStyle(value) {
  const preset = POST_COLORS.find(item => item.value === (value || null))
  if (preset) return { background: preset.background, color: preset.color }
  if (!/^#[0-9a-f]{6}$/i.test(value)) return postColorStyle(null)
  const [red, green, blue] = [1, 3, 5].map(index => {
    const component = Number.parseInt(value.slice(index, index + 2), 16) / 255
    return component <= 0.04045 ? component / 12.92 : ((component + 0.055) / 1.055) ** 2.4
  })
  // 배경의 상대 휘도로 대비가 더 큰 글자색을 고른다.
  const luminance = 0.2126 * red + 0.7152 * green + 0.0722 * blue
  return { background: value, color: luminance > 0.179 ? '#000' : '#fff' }
}
