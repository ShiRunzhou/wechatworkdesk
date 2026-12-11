// Read-only use of the installed WeFlow database worker. Input credentials stay
// in process memory; stdout is captured by the caller, never logged verbatim.
const fs=require('fs'),path=require('path'),{Worker}=require('worker_threads');
(async()=>{
  let input=''; for await(const chunk of process.stdin)input+=chunk;
  const cfg=JSON.parse(input); input='';
  const worker=new Worker(path.join(__dirname,'dist-electron/wcdbWorker.js'));
  let id=0;const pending=new Map();
  worker.on('message',r=>{const p=pending.get(r.id);if(p){pending.delete(r.id);r.error?p.reject(Error('worker failed')):p.resolve(r.result)}});
  worker.on('error',()=>process.exit(1));
  const call=(type,payload={})=>new Promise((resolve,reject)=>{const n=++id;pending.set(n,{resolve,reject});worker.postMessage({id:n,type,payload})});
  try{
    await call('setPaths',{resourcesPath:cfg.resourcesPath,userDataPath:__dirname});
    if(!await call('open',{accountDir:cfg.accountDir,hexKey:cfg.key}))throw Error('database unavailable');
    cfg.key=''; const output={};let total=0;
    for(const m of cfg.messages){
      const r=await call('getVoiceData',{sessionId:cfg.talker,createTime:m.createTime,
        candidates:[m.senderUsername,cfg.talker,cfg.selfId].filter(Boolean),localId:m.localId,svrId:m.serverId});
      if(!r.success||typeof r.hex!=='string'||! /^[a-fA-F0-9]+$/.test(r.hex)||r.hex.length%2)continue;
      const audio=Buffer.from(r.hex,'hex');total+=audio.length;
      if(audio.length>25*1024**2||total>40*1024**2)throw Error('audio too large');
      output[String(m.localId)]=audio.toString('base64');
    }
    await call('close');console.log('WCWD_VOICE_RESULT:'+JSON.stringify(output));
  }catch(e){process.exitCode=1;console.error('WeFlow原始语音读取失败');}
  finally{await worker.terminate();}
})();
