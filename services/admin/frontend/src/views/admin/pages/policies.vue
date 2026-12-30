<script setup>
import {computed,inject,ref,watch} from 'vue'
import {useResource} from '../../../api/admin/resource'
import {api} from '../../../api/admin/session'
import RequestStatus from '../../../components/admin/RequestStatus.vue'
import {label,when} from '../format'
defineOptions({name:'ConsolePolicies'})
const rules={N01:'댓글 작성 빈도',N02:'게시글 작성 빈도',N04:'반복 검색',M02:'지정 표현 포함',M03:'링크 수'}
const code=ref('N01')
const {data,error,busy,reload}=useResource(()=>'admin/policies')
const versions=computed(()=>(data.value?.items||[]).filter(p=>p.rule_code===code.value))
const form=ref({})
const sending=ref(false)
const message=ref('')
const notify=inject('notify',()=>{})
const failure=ref('')
const account=computed(()=>code.value.startsWith('N'))
function fill(p){
  form.value={
    rule_code:code.value, base_version:versions.value[0]?.version||0,
    threshold:p?.threshold??(account.value?30:1), target:account.value?'user':(p?.target||'post'),
    active:p?.id===versions.value[0]?.id && !!p?.active, window_seconds:p?.window_seconds||60,
    severity:p?.severity||'medium', terms:(p?.terms||[]).join('\n'),reason:'',
  }
}
watch([code,data],()=>fill(versions.value[0]),{immediate:true})
async function run(scan){
  sending.value=true
  failure.value=message.value=''
  try {
    if(scan){
      const result=await api('admin/detection/scans',{method:'POST'})
      message.value='활성 정책 '+result.policies+'개 검사 완료 · 새 사건 '+result.created+'건'
    }else{
      const body={...form.value,terms:form.value.terms.split('\n').map(t=>t.trim()).filter(Boolean)}
      const row=await api('admin/policies',{method:'POST',body})
      notify(row.rule_code+' v'+row.version+' 저장을 완료했습니다.')
      await reload()
    }
  } catch(e){failure.value=e.message}
  finally{sending.value=false}
}
</script>
<template>
  <section class="stack">
    <article class="panel stack">
      <div class="line"><h2>탐지 규칙</h2>
        <button :disabled="busy || sending || !data?.items.some(p=>p.active && p.rule_code!=='N04')" @click="run(true)">활성 규칙 검사</button>
      </div>
      <small>검사 결과는 콘텐츠 관제와 이상 행동 탐지에서 검토합니다. 계정이나 게시물의 상태는 자동으로 바뀌지 않습니다.</small>
      <div class="tools"><button v-for="(name,key) in rules" :key="key" :class="{primary:key===code}"
        :aria-pressed="key===code" :disabled="sending" @click="code=key">{{ key }} · {{ name }}</button></div>
      <p v-if="message" role="status">{{ message }}</p>
      <p v-if="failure" role="alert">{{ failure }} <button @click="reload">정책 다시 조회</button></p>
    </article>
    <RequestStatus :busy="busy" :error="error" @retry="reload" />
    <div v-if="data" class="split">
      <article class="panel stack">
        <h2>{{ rules[code] }} · 버전 이력</h2>
        <p v-if="!versions.length" class="muted">등록된 버전이 없습니다. 변경 사유를 입력해 첫 버전을 저장하세요.</p>
        <div v-else class="scroll"><table>
          <thead><tr><th>버전</th><th>대상</th><th>기준</th><th>심각도</th><th class="act">설정</th></tr></thead>
          <tbody><tr v-for="p in versions" :key="p.id">
            <td>v{{ p.version }} <span v-if="p.active" class="tag ok">사용 중</span><br><small>{{ when(p.created_at) }}</small></td>
            <td>{{ label(p.target) }}</td><td>{{ p.window_seconds }}초 · {{ p.threshold }}회</td>
            <td>{{ label(p.severity) }}</td>
            <td class="act"><button :disabled="sending" @click="fill(p)">불러오기</button></td>
          </tr></tbody>
        </table></div>
        <small>복원하려면 이전 설정을 불러온 뒤 활성 여부와 사유를 지정해 새 버전으로 저장하세요.</small>
        <h3>경보 기준</h3>
        <p>높음·긴급 사건은 검토 대기 목록에서 우선 확인하세요. 서버와 데이터 수집 경보는 Grafana에서 관리합니다.</p>
      </article>
      <form class="panel stack" @submit.prevent="run(false)">
        <h2>{{ code }} · 새 버전 v{{ form.base_version+1 }}</h2>
        <label>대상<select v-model="form.target" :disabled="account">
          <option v-if="account" value="user">회원</option>
          <template v-else><option value="post">게시글</option><option value="comment">댓글</option></template>
        </select></label>
        <small v-if="code==='N04'">회원별 검색 완료 횟수를 10초 단위로 확인합니다. 탭 변경과 재전송은 제외합니다.
          활성화하면 Spark에서 자동으로 검사하며 수동 검사에는 포함되지 않습니다. 서비스 오류는 Grafana에서 확인하세요.</small>
        <label>조회 범위(초)<input v-model.number="form.window_seconds" type="number"
          :min="code==='N04'?10:1" :step="code==='N04'?10:1" max="86400" required></label>
        <label>최소 횟수<input v-model.number="form.threshold" type="number" :min="code==='N04'?2:1" max="100000" required></label>
        <label v-if="code==='M02'">탐지 표현 · 한 줄에 하나<textarea v-model="form.terms" required /></label>
        <label>심각도<select v-model="form.severity">
          <option v-for="k in ['low','medium','high','critical']" :key="k" :value="k">{{ label(k) }}</option>
        </select></label>
        <label class="tools"><input v-model="form.active" type="checkbox"> 이 버전 활성화</label>
        <label>변경 사유<textarea v-model.trim="form.reason" maxlength="500" required /></label>
        <button class="primary" :disabled="sending || !form.reason">새 버전 저장</button>
      </form>
    </div>
  </section>
</template>
<style scoped>
label:not(.tools) {display:grid;gap:6px}
</style>
