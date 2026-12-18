"use strict";
const $=id=>document.getElementById(id);
let config={},defaultGoal='',catalog=[],device={connected:false},selected=new Set(),mapping={},analysisSelected=new Set(),jobs=[],polling=false,devicePolling=false,deviceRetryAt=0,lastUpdate=null,observedUpdate=null;
const labels={queued:'等待开始',running:'正在处理',completed:'已完成',waiting_agent:'等待 Agent',failed:'处理失败',cancelled:'已停止',paused:'可继续',partial:'可重试',interrupted:'可重试'};
function el(tag,text,cls){const n=document.createElement(tag);if(text!==undefined)n.textContent=text;if(cls)n.className=cls;return n}
function notice(text,error=false){$('notice').hidden=!text;$('notice').textContent=text;$('notice').className=error?'error':''}
const directWebsite=location.protocol==='https:';
async function api(url,p){const local=directWebsite&&url.startsWith('/api/device/'),options=p===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)};if(local){options.credentials='omit';if(p===undefined)options.signal=AbortSignal.timeout(5000)}const r=await fetch((local?'http://127.0.0.1:8771':'')+url,options);let d;try{d=await r.json()}catch{throw Error('服务暂不可用，请稍后刷新')}if(!r.ok)throw Error(d.error||'操作失败');return d}
function button(text,fn){const b=el('button',text);b.onclick=async()=>{b.disabled=true;try{await fn()}catch(e){notice(e.message,true)}finally{b.disabled=false}};return b}
const expandedJobs=new Set();
function rememberDisclosure(card,key){card.open=expandedJobs.has(key);card.addEventListener('toggle',()=>{if(card.isConnected){if(card.open)expandedJobs.add(key);else expandedJobs.delete(key)}});return card}
function jobCard(j,kind){const card=rememberDisclosure(el('details',undefined,'job'),kind+':'+j.id),summary=el('summary');summary.append(el('span',j.phase+' · '+(labels[j.status]||j.status)),el('time','执行时间：'+dateTime(j.execution_started_at||j.created_at),'job-time'));card.append(summary);return card}
function dateTime(value){return new Intl.DateTimeFormat('zh-CN',{timeZone:'Asia/Shanghai',dateStyle:'short',timeStyle:'short',hour12:false}).format(new Date(value))}
function restoreSelection(ids){const known=new Set((device.sessions||[]).map(s=>s.external_id));selected=new Set(ids.filter(id=>known.has(id)))}
function filtered(){const q=$('search').value.toLowerCase(),kind=$('kind').value;return(device.sessions||[]).filter(s=>(!kind||(kind==='selected'?selected.has(s.external_id):s.kind===kind))&&(s.name+' '+s.external_id).toLowerCase().includes(q)).sort((a,b)=>Number(selected.has(b.external_id))-Number(selected.has(a.external_id)))}
function renderSessions(){const root=$('session-list');root.replaceChildren();for(const s of filtered().slice(0,200)){const row=el('div',undefined,'session');const checkbox=el('input');checkbox.type='checkbox';checkbox.checked=selected.has(s.external_id);checkbox.onchange=()=>{checkbox.checked?selected.add(s.external_id):selected.delete(s.external_id);$('selected-count').textContent='已选 '+selected.size+' 个'};const text=el('span',s.name);text.append(el('small',(s.kind==='group'?'群':'联系人')+' · '+s.external_id));const select=el('select');const blank=el('option','新建网站对象');blank.value='';select.append(blank);for(const o of catalog){const opt=el('option',o.name);opt.value=o.external_id;select.append(opt)}select.value=mapping[s.external_id]||'';select.setAttribute('aria-label','网站对应对象');select.onchange=()=>mapping[s.external_id]=select.value;row.append(checkbox,text,select);root.append(row)}$('selected-count').textContent='已选 '+selected.size+' 个';$('session-hint').textContent=device.connected?'列表最多显示前200个，已选优先；单次最多50个。网站对应对象按标识匹配，不按相似姓名合并。':'本机未连接。请在电脑双击本地启动文件；现有资料仍可分析。'}
function renderAnalysis(){const root=$('analysis-sessions');root.replaceChildren();for(const s of catalog){const label=el('label',undefined,'check');const c=el('input');c.type='checkbox';c.checked=analysisSelected.has(s.external_id);c.onchange=()=>{c.checked?analysisSelected.add(s.external_id):analysisSelected.delete(s.external_id);$('follow-update').checked=false;analysisSummary()};label.append(c,el('span',s.name+(s.uploaded_at?' · 最近上传 '+dateTime(s.uploaded_at):' · 尚无资料')));root.append(label)}analysisSummary()}
function analysisScope(){if($('follow-update').checked&&lastUpdate){return{sessions:lastUpdate.conversations.filter(r=>r.uploaded).map(r=>r.object_id),range:'custom',start:new Date(lastUpdate.start*1000).toISOString(),end:new Date(lastUpdate.end*1000).toISOString()}}return{sessions:[...analysisSelected],range:$('analysis-range').value,start:$('analysis-start').value,end:$('analysis-end').value}}
function analysisSummary(){const p=analysisScope();$('analysis-summary').textContent=$('follow-update').checked&&lastUpdate?'沿用更新范围：'+p.sessions.length+' 个对象 · '+dateTime(p.start)+' 至 '+dateTime(p.end):'独立分析：'+p.sessions.length+' 个已上传对象 · '+$('analysis-range').selectedOptions[0].textContent+'。可不更新直接分析。'}
function renderProfiles(){for(const id of ['active-profile','settings-profile']){const select=$(id);select.replaceChildren();for(const p of config.profiles||[]){const opt=el('option',p.name+(p.model?' · '+p.model:''));opt.value=p.id;select.append(opt)}select.value=config.active_profile}}
function modelHint(){renderProfiles();const mode=document.querySelector('[name=mode]:checked').value;$('start-job').textContent=mode==='api'?'开始分析':'准备 Agent 分析';$('model-hint').textContent=mode==='api'?(config.api_ready?'使用网站保存的接口：'+config.model+' · '+config.base_url+'。请求从服务器发出。':'请在分析设置中配置网站可访问的模型接口。'):'生成本轮资料和分析请求，由 Agent 阅读并提交；人工状态与事项编号保留。'}
async function loadCatalog(){const d=await api('/api/pipeline/sessions');catalog=d.sessions;renderAnalysis();renderSessions()}
function renderDevice(){const ready=!!device.connected;const sync=$('scope-sync');sync.hidden=!ready;sync.textContent=device.preferences_error||(device.preferences_available?'常用范围随网站账号保存。':'常用范围保存在本机。');$('device-status').textContent=ready?'本机已连接 · 更新由本机执行，事项和记忆统一保存在网站':'本机未连接 · 分析和事项处理可用；更新微信请启动电脑连接程序，点击连接本机，并允许浏览器访问本地网络';$('update-only').disabled=!ready||(device.jobs||[]).some(j=>j.status==='running');$('refresh-sessions').disabled=!ready;$('save-preset').disabled=!ready;$('device-settings').hidden=!ready;$('refresh-device').hidden=!ready;$('update-hint').textContent=ready?'更新上传完成后即可在下方开始分析。':'此设备暂不能读取电脑上的WeFlow。';const box=$('device-jobs');box.replaceChildren();for(const j of device.jobs||[]){const card=jobCard(j,'update');card.append(el('p',dateTime(j.created_at)+' · '+j.selection.length+' 个会话','muted'));for(const r of j.conversations||[])card.append(el('p',r.name+'：新增 '+(r.added||0)+'，跳过 '+(r.skipped||0)+'，语音缺口 '+(r.transcription_gaps||0)+'，附件缺口 '+(r.attachment_gaps||0)+' · '+(r.uploaded?'已上传':r.error||'已导出')));if(['partial','interrupted'].includes(j.status))card.append(button('重试未完成部分',async()=>{await api('/api/device/start',{retry:j.id});await loadDevice()}));if(!['running','queued'].includes(j.status))card.append(button('删除记录',async()=>{if(!confirm('删除这条更新记录？已导出和上传的资料保留。'))return;await api('/api/device/delete',{id:j.id});await loadDevice()}));box.append(card)}if(!box.children.length)box.append(el('p',ready?'尚无本机更新任务。':'从本地启动后可查看更新进度。','muted'));summarizeJobs(box,device.jobs||[],true);const presets=$('update-preset'),value=presets.value;presets.replaceChildren(el('option','选择常用范围'));for(const name of Object.keys(device.config?.presets||{})){const opt=el('option',name);opt.value=name;presets.append(opt)}presets.value=value}
async function loadDevice(initial=false){if(devicePolling||(!initial&&Date.now()<deviceRetryAt))return;devicePolling=true;try{device=await api('/api/device/state');deviceRetryAt=0;if(directWebsite&&device.connected&&(!device.password_set||(device.pair_expires_at&&device.pair_expires_at<Date.now()/1000+60)||(initial&&!(device.jobs||[]).some(j=>j.status==='running')))){const token=await api('/api/desktop-token',{});device={connected:true,...await api('/api/device/pair',token)}}if(initial&&device.connected){restoreSelection(device.config.selection);mapping={...device.config.mapping}}lastUpdate=(device.jobs||[]).find(j=>j.status==='completed'&&j.mode!=='export'&&j.conversations.length&&j.conversations.every(r=>r.uploaded))||null;if(initial){$('follow-update').checked=!!lastUpdate;$('follow-update').disabled=!lastUpdate;observedUpdate=lastUpdate?.id||null}if(lastUpdate&&observedUpdate!==lastUpdate.id){observedUpdate=lastUpdate.id;$('follow-update').checked=true;$('follow-update').disabled=false;await loadCatalog()}renderDevice();renderSessions();analysisSummary()}catch(e){deviceRetryAt=Date.now()+30000;device={connected:false};renderDevice();if(initial)$('follow-update').checked=false}finally{devicePolling=false}}
function populateSettings(){const f=$('settings-form');for(const[k,v]of Object.entries(config)){if(!f.elements[k])continue;if(f.elements[k].type==='checkbox')f.elements[k].checked=Boolean(v);else if(k==='material_roots')f.elements[k].value=(v||[]).join('\n');else if(k==='extra_parameters')f.elements[k].value=JSON.stringify(v,null,2);else f.elements[k].value=v}if(device.connected){for(const k of ['weflow_executable','weflow_config','export_directory','voice_mode','voice_model_directory','stt_url','stt_model'])f.elements[k].value=device.config[k]||'';const v=device.voice_status||{};$('voice-state').textContent='模型目录：'+v.directory+' · '+(v.model_found?'模型已找到':'模型未找到')+' · '+(v.runtime_ready?'转写组件已就绪':'组件未安装')}f.elements.stt_key.value='';f.elements.api_key.value='';f.elements.clear_key.checked=false;$('key-state').textContent=config.key_saved?'密钥已加密保存，留空保持。':'未保存密钥';f.elements.material_roots.closest('details').hidden=!!config.website_mode;$('device-settings').hidden=!device.connected;$('settings-error').textContent=''}
function settingsPayload(){const f=$('settings-form'),p={};for(const k of ['profile_name','base_url','model','default_goal','output_parameter'])p[k]=f.elements[k].value;for(const k of ['context_chars','chunk_chars','max_tokens','timeout','lookup_rounds','max_model_calls','max_total_tokens'])p[k]=Number(f.elements[k].value);p.efficient_mode=f.elements.efficient_mode.checked;p.incremental_analysis=f.elements.incremental_analysis.checked;p.temperature=Number(f.elements.temperature.value);p.vision=f.elements.vision.checked;p.json_mode=f.elements.json_mode.checked;p.api_key=f.elements.api_key.value;p.clear_key=f.elements.clear_key.checked;p.material_roots=config.website_mode?[]:f.elements.material_roots.value.split('\n').map(x=>x.trim()).filter(Boolean);try{p.extra_parameters=JSON.parse(f.elements.extra_parameters.value||'{}')}catch{throw Error('额外参数须为有效JSON')}return p}
async function saveSettings(){const f=$('settings-form');if(device.connected){const p={mapping};for(const k of ['weflow_executable','weflow_config','export_directory','voice_mode','voice_model_directory','stt_url','stt_model','stt_key'])p[k]=f.elements[k].value;device=await api('/api/device/settings',p)}config=await api('/api/pipeline/config',settingsPayload());populateSettings();modelHint()}
async function startUpdate(){if(!selected.size)throw Error('请勾选更新对象');const range=$('range').value,p={selection:[...selected],mode:'upload',range:range==='custom'?'custom':'recent',days:range==='30d'?30:7,start:$('start').value.replaceAll('-','/'),end:$('end').value.replaceAll('-','/')};await api('/api/device/settings',{mapping});await api('/api/device/start',p);notice('正在更新并上传，进度显示在下方。');await loadDevice()}
async function startAnalysis(){const p=analysisScope();if(!p.sessions.length)throw Error('请在分析范围中选择至少一个已有资料的对象');p.mode=document.querySelector('[name=mode]:checked').value;p.supplement=$('supplement').value;p.force_analysis=$('force-analysis').checked;await api('/api/pipeline/jobs',p);notice('分析任务已创建，结果显示在下方。');await loadJobs()}
async function agentRequest(id){const d=await api('/api/pipeline/jobs/'+id+'/agent-request');$('agent-text').value=d.text;$('agent-dialog').showModal()}
function renderJobs(){const root=$('jobs');root.replaceChildren();for(const j of jobs){const card=jobCard(j,'analysis');card.append(el('p',dateTime(j.start)+' 至 '+dateTime(j.end)+' · '+j.selection.length+' 个对象','muted'));if(j.error)card.append(el('p',j.error,'error'));if(j.request_started_at&&!j.request_finished_at&&j.status==='running')card.append(el('p','本次尝试调用已等待 '+Math.max(0,Math.floor((Date.now()-Date.parse(j.request_started_at))/1000))+' 秒 · 等待接口返回；不代表模型已开始生成','muted'));if(j.analysis_total){const p=el('progress');p.max=Math.max(j.analysis_total,j.analysis_done);if(j.status!=='running')p.value=j.analysis_done;card.append(p,el('p','已完成 '+j.analysis_done+' 次处理（含补查与核对）','muted'))}if(j.usage?.total_tokens||j.request_count)card.append(el('p','模型调用 '+(j.request_count??j.analysis_done)+' 次 · 用量 '+(j.usage?.total_tokens||0).toLocaleString()+' tokens · 已记录思考 '+(j.usage?.reasoning_tokens==null?'未记录':j.usage.reasoning_tokens.toLocaleString()+' tokens'),'muted'));if(j.budget_start?.calls||j.budget_start?.tokens)card.append(el('p','本次接续已追加 '+((j.request_count??j.analysis_done)-j.budget_start.calls)+' 次请求 · '+((j.usage?.total_tokens||0)-j.budget_start.tokens).toLocaleString()+' tokens；上方显示历史累计用量','muted'));if(j.asset_summary)card.append(el('p','附件 '+j.asset_summary.selected+' 份 · 去重后 '+j.asset_summary.unique+' 份 · 复用重复 '+j.asset_summary.duplicate+' 份','muted'));if(j.budget_limits)card.append(el('p','本任务额度：'+j.budget_limits.max_model_calls+' 次请求 / '+j.budget_limits.max_total_tokens.toLocaleString()+' tokens','muted'));if(j.results)card.append(el('p','事项新增 '+(j.results.new||0)+' · 变化 '+(j.results.changed||0)+' · 沿用 '+(j.results.unchanged||0)));for(const w of new Set(j.warnings||[]))card.append(el('p',w,'warning'));if(j.scope_exclusions?.length){const details=rememberDisclosure(el('details'),'analysis:'+j.id+':exclusions');details.append(el('summary','模型未列出说明 '+j.scope_exclusions.length+' 条（供核查）'));details.append(el('p','这些说明未自动成为长期规则，也未更改已有事项的人工状态。','muted'));for(const item of j.scope_exclusions)details.append(el('p',item.title+'：'+item.reason));card.append(details)}const actions=el('div',undefined,'actions');if(j.status==='running')actions.append(button('停止并保留进度',()=>api('/api/pipeline/jobs/'+j.id+'/stop',{})));if(j.status==='paused'&&j.error?.includes('上限'))actions.append(button('调整本任务额度并继续',async()=>{const calls=prompt('本任务最多请求次数（不会重置已用额度）',String(j.budget_limits.max_model_calls));if(calls===null)return;const tokens=prompt('本任务用量上限（tokens）',String(j.budget_limits.max_total_tokens));if(tokens===null)return;await api('/api/pipeline/jobs/'+j.id+'/retry',{limits:{max_model_calls:Number(calls),max_total_tokens:Number(tokens)}});await loadJobs()}));if(['failed','paused','cancelled'].includes(j.status)&&!j.materials_cleaned_at)actions.append(button('继续任务',()=>api('/api/pipeline/jobs/'+j.id+'/retry',{})));if(['waiting_agent','paused','failed'].includes(j.status))actions.append(button('取消本轮',()=>api('/api/pipeline/jobs/'+j.id+'/stop',{})));if(j.run_id&&!j.materials_cleaned_at)actions.append(button('查看 Agent 请求',()=>agentRequest(j.id)));if(j.status==='completed'&&j.run_id){const a=el('a','进入事件处理模块 →');a.href='/';actions.append(a)}if(!['running','queued'].includes(j.status))actions.append(button('删除记录',async()=>{if(!confirm('删除这条分析任务记录？已生成事项和上传资料保留。'))return;await api('/api/pipeline/jobs/'+j.id+'/delete',{});await loadJobs()}));card.append(actions);root.append(card)}summarizeJobs(root,jobs,false);if(!jobs.length)root.append(el('p','尚无分析任务。','muted'))}
async function loadJobs(){if(polling)return;polling=true;try{jobs=(await api('/api/pipeline/jobs')).jobs;renderJobs()}finally{polling=false}}
for(const id of ['search','kind'])$(id).oninput=renderSessions;
$('select-visible').onclick=()=>{for(const s of filtered()){if(selected.size>=50)break;selected.add(s.external_id)}renderSessions()};$('clear-selection').onclick=()=>{selected.clear();renderSessions()};
$('refresh-sessions').onclick=async()=>{const b=$('refresh-sessions');b.disabled=true;try{device=await api('/api/device/contacts',{});device=await api('/api/device/connect',{});mapping={...device.config.mapping};restoreSelection(selected.size?[...selected]:device.config.selection);await loadCatalog();renderSessions();notice('联系人和群已刷新')}catch(e){notice(e.message,true)}finally{b.disabled=false}};
$('update-preset').onchange=()=>{const ids=device.config?.presets?.[$('update-preset').value];if(ids){restoreSelection(ids);renderSessions()}};
$('save-preset').onclick=async()=>{try{device=await api('/api/device/preset',{name:$('preset-name').value,selection:[...selected]});renderDevice()}catch(e){notice(e.message,true)}};
$('range').onchange=()=>{$('custom-range').hidden=$('range').value!=='custom'};
$('follow-update').onchange=analysisSummary;
$('analysis-options').ontoggle=()=>{if($('analysis-options').open){$('follow-update').checked=false;analysisSummary()}};
$('analysis-range').onchange=()=>{$('analysis-custom').hidden=$('analysis-range').value!=='custom';$('follow-update').checked=false;analysisSummary()};
for(const field of ['start','end','analysis-start','analysis-end']){const input=$(field);input.max=new Date(Date.now()+8*3600000).toISOString().slice(0,10);input.addEventListener('click',()=>{if(input.showPicker)try{input.showPicker()}catch{}});input.onchange=()=>{$(field+'-display').textContent=input.value?input.value.replaceAll('-','/'):'yyyy/mm/dd';if(field.startsWith('analysis-')){$('follow-update').checked=false;analysisSummary()}}}
for(const [id,fn]of [['update-only',startUpdate],['start-job',startAnalysis]])$(id).onclick=async()=>{const b=$(id),feedback=$(id==='start-job'?'analysis-feedback':'update-feedback');b.disabled=true;feedback.hidden=false;feedback.className='muted';feedback.textContent=id==='start-job'?'正在准备分析任务，请稍候…':'正在准备更新上传，请稍候…';try{await fn();feedback.textContent=id==='start-job'?'分析任务已创建，可展开下方「分析进度与结果」查看。':'更新任务已创建，可展开「更新进度」查看。'}catch(e){feedback.className='error';feedback.textContent=e.message;notice(e.message,true)}finally{if(id==='update-only')renderDevice();else b.disabled=false}};
$('connect-device').hidden=!directWebsite;$('connect-device').onclick=()=>loadDevice(true);
$('refresh-device').onclick=()=>loadDevice();$('refresh-jobs').onclick=()=>loadJobs().catch(e=>notice(e.message,true));
document.querySelectorAll('[name=mode]').forEach(n=>n.onchange=modelHint);
$('settings-open').onclick=()=>{populateSettings();for(const d of $('settings').querySelectorAll('details'))d.open=false;$('settings').showModal()};$('settings-close').onclick=()=>$('settings').close();$('agent-close').onclick=()=>$('agent-dialog').close();
$('settings-form').addEventListener('invalid',e=>{for(let n=e.target.parentElement;n&&n!==e.currentTarget;n=n.parentElement)if(n.tagName==='DETAILS')n.open=true},true);
$('settings-form').onsubmit=async e=>{e.preventDefault();try{await saveSettings();$('settings').close();notice('设置已保存')}catch(err){$('settings-error').textContent=err.message}};
$('reset-goal').onclick=()=>{$('settings-form').elements.default_goal.value=defaultGoal};
$('test-model').onclick=async()=>{try{await saveSettings();const d=await api('/api/pipeline/model-test',{});$('test-result').textContent='连接成功 · '+d.models.slice(0,6).join('、')}catch(e){$('test-result').textContent=e.message}};
$('copy-agent').onclick=async()=>{try{await navigator.clipboard.writeText($('agent-text').value);notice('请求已复制')}catch{$('agent-text').select();notice('请选择并复制请求文字')}};
async function profileAction(p){config=await api('/api/pipeline/config',p);populateSettings();modelHint()}
for(const id of ['active-profile','settings-profile'])$(id).onchange=async e=>{try{await profileAction({profile_action:'select',profile_id:e.target.value})}catch(err){notice(err.message,true)}};
$('profile-create').onclick=()=>profileAction({profile_action:'create',profile_name:'新接口'}).catch(e=>{$('settings-error').textContent=e.message});
$('profile-delete').onclick=()=>{if(confirm('删除当前接口及保存的密钥？'))profileAction({profile_action:'delete',profile_id:config.active_profile}).catch(e=>{$('settings-error').textContent=e.message})};
(async()=>{try{config=await api('/api/pipeline/config');defaultGoal=config.default_goal_template;modelHint();const scope=config.analysis_scope||{};analysisSelected=new Set(scope.sessions||config.last_selection||[]);$('analysis-range').value=scope.range||'7d';for(const k of ['start','end'])if(scope[k]){$('analysis-'+k).value=scope[k].slice(0,10).replaceAll('/','-');$('analysis-'+k+'-display').textContent=$('analysis-'+k).value.replaceAll('-','/')}$('analysis-custom').hidden=$('analysis-range').value!=='custom';await loadCatalog();await loadDevice(true);await loadJobs()}catch(e){notice(e.message,true)}})();
setInterval(()=>{loadDevice().catch(()=>{});if(jobs.some(j=>['queued','running','waiting_agent'].includes(j.status)))loadJobs().catch(e=>notice(e.message,true))},3000);

function summarizeJobs(root,all,update){
  if(!all.length)return;
  const cards=[...root.children],section=el('div',undefined,'job progress-summary');
  const latest=all.find(j=>j.status==='completed');
  const current=all.find(j=>['running','queued','waiting_agent'].includes(j.status))||all[0];
  const rows=j=>j.conversations||[];
  const done=rows(current).filter(r=>!r.error&&(r.uploaded||current.status==='completed')).length;
  section.append(el('strong',current.phase+' · '+(labels[current.status]||current.status)),
    el('p',update?done+' / '+current.selection.length+' 个会话':
    dateTime(current.start)+' 至 '+dateTime(current.end)+' · '+current.selection.length+' 个对象','muted'));
  if(latest){
    const r=latest.results;
    if(latest===current&&r)section.append(el('p','新增 '+(r.new||0)+' · 变化 '+(r.changed||0),'muted'));
    if(latest!==current)section.append(el('p','最近成功 · '+(latest.finished_at?dateTime(latest.finished_at):'开始于 '+dateTime(latest.created_at))+
      (r?' · 新增 '+(r.new||0)+' · 变化 '+(r.changed||0):'')));
    if(!update&&r?.professional_notice){
      const noticePanel=rememberDisclosure(el('details'),'professional:'+latest.id);
      noticePanel.append(el('summary','本轮专业群通知'));
      const body=el('textarea');
      body.rows=6;
      body.value=r.professional_notice;
      body.setAttribute('aria-label','本轮专业群通知');
      const copy=button('复制通知',async()=>{
        try{await navigator.clipboard.writeText(body.value);copy.textContent='已复制';}
        catch{body.select();copy.textContent='已选中，请手动复制';}
      });
      noticePanel.append(body,copy);
      section.append(noticePanel);
    }
    if(!update){const link=el('a','进入事项');link.href='/';section.append(link);}
  }
  const currentIndex=all.indexOf(current);
  const currentCard=cards[currentIndex];
  currentCard.firstChild.replaceChildren(el('span','诊断详情'));
  const failedRows=rows(current).filter(row=>row.error);
  if(current.error&&current.status!=='completed')section.append(el('p',current.error,'error'));
  if(update&&failedRows.length) section.append(el('p',failedRows.length+' 个会话未完成，可展开诊断详情查看原因。','warning'));
  if(current.status!=='completed'){
    const actions=el('div',undefined,'actions');
    for(const control of [...currentCard.querySelectorAll('button')]){
      if(['停止并保留进度','调整本任务额度并继续','继续任务','重试未完成部分','查看 Agent 请求','取消本轮'].includes(control.textContent))actions.append(control);
    }
    if(actions.children.length)section.append(actions);
  }
  section.append(currentCard);

  // The current task counts towards the three visible records.
  const recentIndices=all.map((_,i)=>i).filter(i=>i!==currentIndex).slice(0,2);
  if(recentIndices.length){
    const recent=rememberDisclosure(el('details'),(update?'update':'analysis')+':recent');
    recent.append(el('summary','其他近期记录（'+recentIndices.length+'）'));
    for(const i of recentIndices)recent.append(cards[i]);
    section.append(recent);
  }

  // Keep access to older resumable work without listing it on the main page.
  const older=all.map((j,i)=>({j,i})).filter(({j,i})=>i!==currentIndex&&!recentIndices.includes(i)&&
    ['running','queued','waiting_agent','failed','paused','partial','interrupted','cancelled'].includes(j.status)&&
    !j.materials_cleaned_at);
  if(older.length){
    const recovery=rememberDisclosure(el('details'),(update?'update':'analysis')+':recovery');
    recovery.append(el('summary','恢复较早的任务'));
    for(const {i} of older)recovery.append(cards[i]);
    section.append(recovery);
  }
  for(const details of section.querySelectorAll(':scope > details')){
    const content=el('div',undefined,'progress-detail-body');
    content.append(...[...details.children].slice(1));
    details.append(content);
  }
  root.replaceChildren(section);
}
