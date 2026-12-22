export function display(value) {
  return value==null?'—':value.toLocaleString('ko-KR')
}
export function delta(current,previous) {
  if(current==null || !previous) return '비교 불가'
  const pct = Math.round((current-previous)*1000/previous)/10
  return (pct>0?'+':'')+pct+'%'
}
