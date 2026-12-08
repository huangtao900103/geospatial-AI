<script setup lang="ts">
import {computed,onBeforeUnmount,onMounted,ref,watch} from 'vue'
import {platformProject,requestId} from '../services/platform'
import {registerNavigationGuard} from '../services/experience'
const state=ref<Record<string,any>|null>(null),loading=ref(false),busy=ref(false),consent=ref(false),error=ref(''),message=ref(''),receipt=ref<Record<string,any>|null>(null)
let version=0,controller:AbortController|undefined
const provider=computed(()=>state.value?.provider==='openai_compatible'?'兼容模型 API':'本机 Codex')
const label=computed(()=>!state.value?'正在读取':!state.value.enabled?'尚未启用':state.value.inference_verified?'已验证可调用':state.value.available?'已配置 · 待验证':'配置待完善')
const removeGuard=registerNavigationGuard(()=>!busy.value)
async function load(){const seq=++version;loading.value=true;error.value='';try{const r=await fetch('/api/assistant/model');if(!r.ok)throw Error('模型状态暂未读取，请重试');const data=await r.json();if(seq===version)state.value=data}catch(e){if(seq===version)error.value=(e as Error).message}finally{if(seq===version)loading.value=false}}
async function check(){
 if(busy.value||!consent.value)return
 const seq=++version,project=platformProject.value;busy.value=true;message.value='';error.value='';receipt.value=null;controller=new AbortController()
 const timer=setTimeout(()=>controller?.abort(),310000)
 try{const r=await fetch('/api/assistant/model/check',{method:'POST',headers:{'Content-Type':'application/json','X-Project-ID':project},body:JSON.stringify({request_id:requestId(),confirm_model_call:true}),signal:controller.signal});const data=await r.json();if(seq!==version||project!==platformProject.value)return;if(!r.ok)throw Error(data?.error?.message||'模型测试未完成');state.value=data.state;if(!data.ok)throw Error(data.message||'模型测试未通过');receipt.value=data.metadata;message.value=data.message}
 catch(e){if(seq===version&&project===platformProject.value)error.value=(e as Error).name==='AbortError'?'等待测试结果已结束；已发出的请求请在Token用量中核对。':(e as Error).message}
 finally{clearTimeout(timer);if(seq===version){busy.value=false;controller=undefined;consent.value=false}}
}
watch(platformProject,()=>{++version;controller?.abort();busy.value=false;receipt.value=null;message.value='';consent.value=false;void load()})
onMounted(load)
onBeforeUnmount(()=>{++version;controller?.abort();removeGuard()})
</script>
<template>
 <section class="model-connection" aria-labelledby="model-connection-title">
  <div class="model-connection-head"><div><span class="model-eyebrow">MODEL CONNECTION</span><h2 id="model-connection-title">通用模型连接</h2><p>用于通用问答、需求理解与流程规划，计算仍交由平台登记能力执行。</p></div><span class="model-state" :class="{ready:state?.inference_verified}"><i/>{{label}}</span></div>
  <div class="model-connection-grid"><div><span>接入方式</span><strong>{{provider}}</strong></div><div><span>当前模型</span><strong>{{state?.model||'待配置'}}</strong></div><div><span>凭据状态</span><strong>{{state?.provider==='openai_compatible'?(state.credential_configured?'服务端已配置':'待管理员配置'):(state?.authenticated?'本机登录可用':'本机登录待核对')}}</strong></div></div>
  <p class="model-note">{{state?.status_note||'登录可用不等于推理已通过。测试成功后，页面会显示“已验证可调用”。'}}</p>
  <div class="model-test"><label><input v-model="consent" type="checkbox" :disabled="busy||!state?.enabled||!state?.available">发送一条固定测试消息，计入当前项目Token用量</label><div><button class="btn primary" :disabled="busy||!consent||!state?.enabled||!state?.available" @click="check">{{busy?'正在测试模型…':'测试模型连接'}}</button><button class="btn" :disabled="loading||busy" @click="load">刷新状态</button></div></div>
  <p v-if="busy" class="model-note" role="status">正在等待模型服务返回，请保持当前页面。</p><p v-if="message" class="model-success" role="status">{{message}}<span v-if="receipt"> 输入 {{receipt.usage?.input_tokens??'待核'}} · 输出 {{receipt.usage?.output_tokens??'待核'}} Token</span></p><p v-if="error" class="vue-error" role="alert">{{error}}</p>
  <details class="model-setup"><summary>管理员接入说明</summary><p>由管理员配置服务端模型文件后重启本服务。本机 Codex 沿用本机登录；兼容 API 通过环境变量提供凭据。浏览器不保存或显示密钥。</p><p>兼容接口使用 Chat Completions；默认要求 JSON Schema 结构化输出。仅支持 JSON 模式的服务，可由管理员显式设置 response_format 为 json_object，平台仍会校验结构，不自动重复调用。普通问答发送问题及必要对话上下文；流程规划发送已选数据的字段与配置。</p><code>数据库目录 / integrations / model.json</code><pre>{"provider":"openai_compatible","enabled":true,
 "base_url":"https://模型服务地址/v1","model":"模型名称",
 "api_key_env":"GEOAI_MODEL_KEY","timeout":180,
 "response_format":"json_schema"}</pre><p>模型服务地址仅由服务端管理员设置；远程连接使用 HTTPS。缺少回执的调用保留为待核，不按零消耗处理。</p></details>
 </section>
</template>
<style scoped>
.model-connection{background:linear-gradient(125deg,#fbfdfc,#eef7f3);border:1px solid #d3e3db;border-radius:16px;padding:27px;margin-bottom:24px;color:#254a3d;box-shadow:0 8px 28px #163d2a05}.model-connection-head{display:flex;justify-content:space-between;align-items:flex-start;gap:18px}.model-eyebrow{font-size:10px;letter-spacing:2px;color:#5d9981}.model-connection h2{margin:8px 0;font-size:22px}.model-connection p{font-size:13px;line-height:1.7;color:#62776c}.model-state{display:inline-flex;align-items:center;gap:7px;white-space:nowrap;border:1px solid #d4dfd8;border-radius:20px;padding:7px 12px;font-size:12px;background:#fff}.model-state i{width:6px;height:6px;background:#aeb9b2;border-radius:50%}.model-state.ready i{background:#20b28a;box-shadow:0 0 0 3px #20b28a1a}.model-connection-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px;margin-top:20px}.model-connection-grid>div{padding:15px;background:#ffffffb8;border:1px solid #deebe4;border-radius:10px;min-width:0}.model-connection-grid span{display:block;font-size:12px;color:#7b8d83;margin-bottom:7px}.model-connection-grid strong{font-size:14px;overflow-wrap:anywhere}.model-test{display:flex;gap:16px;align-items:center;justify-content:space-between;margin:20px 0}.model-test label{font-size:13px;display:flex;align-items:center;gap:7px}.model-test>div{display:flex;gap:8px;flex:none}.model-note{margin:12px 0}.model-setup{border-top:1px solid #dbe8e1;padding-top:15px}.model-setup summary{font-size:13px;cursor:pointer}.model-setup code{font-size:12px;color:#56806c}.model-setup pre{font-size:12px;white-space:pre-wrap;overflow-wrap:anywhere;background:#e6efe9;padding:14px;border-radius:8px;line-height:1.65}.model-success{padding:12px;border-radius:8px;background:#def1e7;color:#23684b!important}.model-connection .btn:disabled{opacity:.45;cursor:not-allowed}@media(max-width:850px){.model-test{align-items:flex-start;flex-direction:column}.model-connection-head{flex-direction:column}}@media(max-width:560px){.model-connection{padding:18px}.model-connection-grid{grid-template-columns:1fr}}
</style>
