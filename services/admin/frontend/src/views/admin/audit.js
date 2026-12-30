import { CAMPAIGN, MONEY, won } from './ads'
import { label, when } from './format'

// 감사 기록의 조치와 대상. 나머지는 format.js의 이름을 쓴다.
export const AUDIT = {
  'keyword.review': '검색어 심사', search_keyword: '검색어',
  'creator.review': label('creator.review'),
  'ad.create': '광고 등록', 'ad.update': '광고 수정', 'ad.submit': '광고 시작', 'ad.pause': '광고 멈춤',
  'ad.resume': '광고 다시 시작', 'ad.end': '광고 끝내기', 'ad.suspend': '강제 중단', 'ad.restore': '중단 해제',
  'ad.review': '광고 심사', 'ad.credit': '크레딧 지급', 'ad.reversal': '과금 취소',
  advertiser: '광고주', ad_campaign: '캠페인', ad_group: '광고 그룹', ad_creative: '소재',
}
export const named = value => AUDIT[value] ?? label(value)

const FIELDS = {
  name: '이름', contact_name: '담당자', contact_phone: '연락처', type: '종류', amount: '금액', balance: '잔액',
  status: '상태', review_status: '심사', delivery_status: '송출', review_note: '심사 의견', suspend_reason: '중단 이유',
  submitted_at: '심사 요청', reviewed_at: '심사한 때', suspended_at: '중단한 때', starts_at: '시작', ends_at: '끝',
  daily_budget: '하루 예산', total_budget: '총예산', bid_amount: '단가', served: '내보낸 횟수', spend: '쓴 광고비',
  headline: '제목', body: '설명', image_url: '사진', landing_type: '연결 종류', landing_url: '연결 주소', link_type: '광고 유형',
  landing_post_id: '연결 게시글', enabled: '사용', version: '버전', frequency_cap_daily: '하루 노출 한도', use_interest: '관심사 사용',
  campaign_id: '캠페인 번호', creative_id: '소재 번호', original_transaction_id: '취소한 거래 번호',
  review_id: '심사 번호', decision: '결정', week_start: '기준 주', publication_id: '게시 번호',
  metric_version: '지표 버전', metric_computed_at: '지표 계산 시각',
}
const MONEY_FIELDS = ['amount', 'balance', 'daily_budget', 'total_budget', 'bid_amount', 'spend']
// 화면의 다른 곳에 이미 나오거나 늘 같은 값이다.
const SKIP = ['id', 'advertiser_id', 'transaction_id', 'reason', 'currency', 'is_simulated', 'created_at', 'updated_at']

function show(field, value, isAccount) {
  if (value == null || value === '') return '—'
  if (MONEY_FIELDS.includes(field)) return won(value)
  if (field.endsWith('_at')) return when(value)
  if (field === 'type') return MONEY[value] ?? value
  if (field === 'decision') return label(value)
  // 광고주 계정은 정상·정지, 캠페인과 그룹은 진행 중·멈춤으로 읽는다.
  if (field === 'status' && isAccount) return label(value)
  if (field === 'status') return CAMPAIGN[value.toUpperCase()] ?? label(value)
  if (field.endsWith('status')) return CAMPAIGN[value] ?? label(value)
  if (typeof value === 'boolean') return value ? '예' : '아니요'
  if (typeof value === 'object') return JSON.stringify(value)
  return typeof value === 'number' && !field.endsWith('_id') ? value.toLocaleString('ko-KR') : String(value)
}
// 거래 기록은 처리 뒤 잔액을 balance_after로 남긴다.
const flat = state => {
  const { balance_after: balance, ...rest } = state ?? {}
  return balance === undefined ? rest : { ...rest, balance }
}
// 바뀐 항목만 [이름, 이전, 이후]로 돌려준다. 이전 값이 없던 항목은 이전이 null이다.
export function changes(before, after) {
  const [old, now] = [flat(before), flat(after)]
  const isAccount = 'handle' in now
  return Object.keys(now)
    .filter(key => !SKIP.includes(key) && JSON.stringify(old[key] ?? null) !== JSON.stringify(now[key] ?? null))
    .map(key => [FIELDS[key] ?? key, key in old ? show(key, old[key], isAccount) : null, show(key, now[key], isAccount)])
}
