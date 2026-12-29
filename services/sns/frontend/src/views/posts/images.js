// 작성 화면에서 먼저 거르는 사진 규칙(기획서 U08, API 명세 POST /api/media). 최종 검사는 서버가 파일 내용으로 한다.
export const IMAGE_TYPES = ['image/jpeg', 'image/png', 'image/webp']
export const MAX_IMAGES = 4
export const MAX_BYTES = 5 * 1024 * 1024

// 이미 고른 사진(current)에 새 파일을 더할 때 통과한 파일과 사용자에게 보일 안내를 돌려준다.
export function pickImages(current, files) {
  const accepted = []
  const problems = new Set()
  for (const file of files) {
    if (!IMAGE_TYPES.includes(file.type)) problems.add('JPEG, PNG, WebP 사진만 올릴 수 있어요.')
    else if (file.size > MAX_BYTES) problems.add('사진 한 장은 5MB 이하만 올릴 수 있어요.')
    else if (current + accepted.length >= MAX_IMAGES) problems.add('사진은 최대 4장까지 올릴 수 있어요.')
    else accepted.push(file)
  }
  return { accepted, message: [...problems].join(' ') }
}
