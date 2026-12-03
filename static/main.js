"use strict";
(() => {
  const $ = s => document.querySelector(s);
  const escape = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  const labels = {story:"经历复盘",bills:"消费账本",archive:"年度档案"};
  const session = $('meta[name="session"]').content;
  const currentYear = new Date().getFullYear();
  let section=location.hash==="#bills"?"bills":"story", year=String(currentYear), records=[], archiveError="", archiveLoading=false, sending=0;
  let config={provider:"local",endpoint:"",model:""}, agent=null, toastTimeout, approvalPending=false;
  const localConfig={provider:"local",model:"",endpoint:""};
  const active = () => section;
  function notify(message){
    clearTimeout(toastTimeout); const live=$("#live");
    live.className="toast";live.textContent=message;
    toastTimeout=setTimeout(()=>{live.className="";live.textContent=""},5500);
  }
  async function api(path, body){
    const options={method:body===undefined?"GET":"POST",headers:{"X-Yingnian-Session":session},cache:"no-store"};
    if(body!==undefined){options.headers["Content-Type"]="application/json";options.body=JSON.stringify(body)}
    let response;
    try{response=await fetch(path,options)}catch{
      const err=Error("暂时连不上映年的本机服务。");err.name="LocalConnectionError";throw err;
    }
    let value;
    try{value=await response.json()}catch{throw Error("本机服务响应异常，请重新打开映年。")}
    if(!response.ok)throw Error(value.error||"操作失败，请重试。");
    return value;
  }
  function badge(){
    const ready=!!agent?.connected;
    const selected=ready||agent?.savedOnly;
    const name=agent?.agent||"Agent", model=agent?.model||"";
    $("#badgeText").textContent=selected?name+(agent.savedOnly?" · 待检测":model?" · "+model:""):"AI 未连接 · 本机分析可用";
    $("#sideAgent").textContent=selected?name:"分析方式";
    $("#sideModel").textContent=selected?model:"本机分析可用";
    $("#sideLocation").textContent=selected?(agent.location||""):"";
    $("#agentBadge").title=selected?[name,model,agent.location,agent.verified===false?agent.detail:""].filter(Boolean).join(" · "):agent?.detail||"点击检测或更换 Agent";
    document.body.classList.toggle("ready",ready);
  }
  function identity(a){
    return '<strong>'+escape([a.agent,a.model].filter(Boolean).join("  ·  "))+'</strong>'+escape(a.location||"处理位置由服务配置决定")+(a.endpoint?'<br>'+escape(a.endpoint):'')+(a.verified===false&&a.detail?'<br>'+escape(a.detail):'');
  }
  function snapshot(a){return {provider:a.provider,model:a.model||"",endpoint:a.endpoint||""}}
  function settingsFields(){
    const p=$("#provider").value, cloud=p==="deepseek"||p==="doubao";
    $("#endpointField").hidden=!["ollama","compatible"].includes(p);
    $("#modelField").hidden=["auto","local"].includes(p);
    $("#apiKeyField").hidden=!cloud;
    document.querySelectorAll("[data-guide]").forEach(link=>{link.hidden=link.dataset.guide!==p});
    $("#apiKeyLabel").textContent=p==="doubao"?"方舟 API Key":"DeepSeek API Key";
    $("#keyHint").textContent=cloud?"密钥仅供本次映年运行使用。已设置 "+(p==="doubao"?"ARK_API_KEY":"DEEPSEEK_API_KEY")+" 环境变量时可留空。":"";
    $("#endpoint").placeholder=p==="ollama"?"http://127.0.0.1:11434":"http://127.0.0.1:1234/v1";
    $("#model").placeholder=p==="doubao"?"北京区 Model ID、ep- 接入点或 bot- 应用 ID":"留空使用服务默认模型";
    $("#testAgent").hidden=p==="local";
    $("#saveAgent").textContent=p==="local"?"使用本机分析":"测试并保存";
  }
  function providerHelp(){
    const hints={
      local:"无需账号。在这台电脑上按账单统计和经历原句生成复盘。",
      deepseek:"连接 DeepSeek 开放平台。测试可用模型后，在模型栏中选择。模型分析可能产生 API 费用。",
      doubao:"连接火山方舟北京区。填写已开通的模型或已发布的方舟应用 ID。模型分析可能产生 API 费用。",
      workbuddy:"检查这台电脑上的腾讯 WorkBuddy 命令行工具是否就绪。实际分析时验证账号权限。",
      codex:"使用已登录的本机 Codex CLI，由 OpenAI 云端模型分析。",
      ollama:"连接本机 Ollama 服务，并从它提供的模型中选择。",
      compatible:"连接本机已启动的兼容模型服务，例如 LM Studio。",
      auto:"从本机支持的服务中查找可用连接。"
    };
    return hints[$("#provider").value]||"";
  }
  function settings(selectAI=false){
    const provider=selectAI&&config.provider==="local"?"deepseek":config.provider;
    $("#provider").value=provider;$("#endpoint").value=provider===config.provider?config.endpoint||"":"";
    $("#model").value=provider===config.provider?config.model||"":"";
    $("#providerKey").value="";
    $("#modelOptions").replaceChildren(...(agent?.provider===provider?agent.models||[]:[]).map(x=>new Option(x)));
    settingsFields();$("#settingsStatus").innerHTML=agent?.connected&&agent.provider===provider?identity(agent):escape(providerHelp());
    if(!$("#settings").open){$("#settings").returnValue="";$("#settings").showModal()}
  }
  async function testAgent(save){
    const controls=["testAgent","saveAgent","provider","endpoint","model","providerKey"].map(id=>$("#"+id));
    controls.forEach(b=>b.disabled=true);
    const draft={provider:$("#provider").value,endpoint:$("#endpointField").hidden?"":$("#endpoint").value.trim(),model:$("#modelField").hidden?"":$("#model").value.trim()};
    if(!$("#apiKeyField").hidden&&$("#providerKey").value.trim())draft.apiKey=$("#providerKey").value.trim();
    $("#settingsStatus").textContent="正在检测服务和模型…";
    try{
      const answer=await api("/api/agent",{config:draft,save});
      $("#settingsStatus").innerHTML=answer.connected?identity(answer)+(answer.verified!==false&&answer.detail?"<br>"+escape(answer.detail):""):escape(answer.detail||"尚未连接。");
      $("#modelOptions").replaceChildren(...(answer.models||[]).map(x=>new Option(x)));
      if(save&&answer.connected){config=snapshot(answer);agent=answer;badge();$("#settings").close("saved");notify("已选用 "+answer.agent+(answer.model?" · "+answer.model:""))}
    }catch(e){$("#settingsStatus").textContent=e.message}finally{controls.forEach(b=>b.disabled=false)}
  }
  const wait = ms => new Promise(resolve=>setTimeout(resolve,ms));
  async function billAnalysis(selection){
    const requestId=crypto.randomUUID();
    const submit=()=>api("/api/bill-jobs",{...selection,requestId});
    let job;
    try{job=await submit()}catch(e){
      if(e.name!=="LocalConnectionError")throw e;
      await wait(1000);job=await submit();
    }
    let missed=0;
    while(job.state==="running"){
      await wait(1400);
      try{job=await api("/api/bill-jobs/"+requestId);missed=0}catch(e){
        if(e.name!=="LocalConnectionError" || ++missed>=12)throw e;
      }
    }
    if(job.state!=="done"||!job.answer)throw Error(job.error||"Agent 没有返回完整报告，请重新生成。");
    return job.answer;
  }
  async function confirmAI(kind,payload){
      if(config.provider==="local"){
        const dialog=$("#settings");
        const picked=new Promise(resolve=>dialog.addEventListener("close",()=>resolve(dialog.returnValue==="saved"),{once:true}));
        settings(true);
        if(!await picked||config.provider==="local")throw new DOMException("已返回","AbortError");
      }
      const live=await api("/api/agent",{config});
      agent=live;badge();
      if(!live.connected){settings();throw Error(live.detail||"请先在连接设置中选择可用 Agent。")}
      const bill=kind==="story"?window.Ledger.summary(payload.year):null;
      const combine=Boolean(bill);
      $("#combineRow").hidden=!combine;$("#combine").checked=false;
      $("#approveTitle").textContent=kind==="story"?"分析这份年度经历":"生成 AI 消费分析报告";
      $("#destination").innerHTML=identity(live);
      $("#payloadLabel").textContent=kind==="story"?"确认后，会把下方经历文字发送给上方服务。":"确认后，会把下方分类、月度支出和待核金额等统计发送给上方服务。账单文件和逐笔交易明细留在本机。";
      if(live.provider==="doubao"&&live.model.startsWith("bot-"))$("#payloadLabel").textContent+="方舟应用可能调用发布者配置的云端工具处理这些内容。";
      const outgoing=()=>combine&&$("#combine").checked?{...payload,bills:bill}:payload;
      const update=()=>{$("#payloadPreview").textContent=JSON.stringify(outgoing(),null,2)};
      $("#combine").onchange=update;update();
      const approved=await new Promise(resolve=>{
        const d=$("#approval");
        d.addEventListener("close",()=>resolve(d.returnValue==="yes"),{once:true});
        $("#approve").onclick=()=>d.close("yes");$("#decline").onclick=()=>d.close("no");d.returnValue="";d.showModal();
      });
      if(!approved)throw new DOMException("已返回","AbortError");
      return {kind,config:snapshot(live),payload:outgoing(),confirmed:true};
  }
  async function analyze(kind,payload,options={}){
    if(approvalPending)throw Error("请先处理已打开的分析确认窗口。");
    approvalPending=true;
    let selection;
    try{
      selection=options.local?{kind,config:localConfig,payload,confirmed:true}:await confirmAI(kind,payload);
    }finally{approvalPending=false}
    sending++;
    try{
      options.onSubmit?.(selection.config);
      const response=kind==="bills"?await billAnalysis(selection):await api("/api/analyze",selection);
      if(kind==="story"&&selection.payload.bills)response.billSummary=selection.payload.bills;
      return response;
    }finally{sending--}
  }
  function archivePage(){
    const formatRecord=r=>{
      const rep=r.report||{}, data=rep.result||{};
      const insights=Array.isArray(data.insights)?data.insights:Array.isArray(data.findings)?data.findings:[];
      const cards=items=>items.map(x=>'<h3>'+escape(x.title)+'</h3><p>'+escape(x.body)+'</p>'+(x.evidence?'<small>'+escape(x.evidence)+'</small>':'')).join("");
      let content=(data.summary?'<p>'+escape(data.summary)+'</p>':'')+cards(insights);
      if(rep.localReport?.findings){
        content+='<details><summary>对照本机统计报告</summary><p>'+escape(rep.localReport.summary)+'</p>'+cards(rep.localReport.findings)+'</details>';
      }
      const summary=r.summary||rep.billSummary;
      return '<article class="box"><div class="eyebrow">'+escape(r.year)+' 年度复盘</div><div class="saved"><h2>《'+escape(r.title)+'》</h2><time>'+escape(String(r.saved).slice(0,10))+'</time></div><p class="archive-body">'+escape(r.plan)+'</p><details class="entry source"><summary>查看归档内容</summary><p>'+escape([rep.agent,rep.model,rep.location].filter(Boolean).join(" · "))+'</p>'+content+(summary?'<details><summary>已核对的消费汇总</summary><pre class="payload">'+escape(JSON.stringify(summary,null,2))+'</pre></details>':'')+(r.source?'<details><summary>经历原文</summary><p class="archive-body">'+escape(r.source)+'</p></details>':'')+'</details><div class="button-row archive-actions"><button class="link" data-export="md" data-record="'+escape(r.id)+'">导出复盘文稿</button>'+(summary?'<button class="link" data-export="csv" data-record="'+escape(r.id)+'">导出账单汇总 CSV</button>':'')+'</div></article>';
    };
    return '<section class="archive"><header><div class="eyebrow">保存在此电脑</div><h1>年度档案</h1><p class="muted">回看当时的分析，以及你决定做的那件事。</p></header>'+(archiveError?'<div class="box">'+escape(archiveError)+'</div>':records.length?records.map(formatRecord).join(""):'<div class="box">'+(archiveLoading?'正在读取档案…':'完成复盘并保存行动后，可以在这里查看。')+'</div>')+'</section>';
  }
  function redraw(){
    $("#crumb").textContent=labels[section];$("#year").hidden=section!=="story";$("#year").disabled=Boolean(window.Story?.busy?.());
    document.querySelectorAll("[data-nav]").forEach(b=>{b.classList.toggle("active",b.dataset.nav===section);b.setAttribute("aria-current",b.dataset.nav===section?"page":"false")});
    $("#view").innerHTML=section==="story"?window.Story.render():section==="bills"?window.Ledger.render():archivePage();
  }
  async function refreshArchive(){
    archiveLoading=true;archiveError="";
    try{records=(await api("/api/archive")).records}catch(e){archiveError=e.message}finally{archiveLoading=false;if(section==="archive")redraw()}
  }
  async function archive(entry){
    const saved=await api("/api/archive",entry);await refreshArchive();return saved;
  }
  function exportRecord(id,type){
    const r=records.find(item=>item.id===id);
    if(!r)return;
    const rep=r.report||{}, data=rep.result||{}, summary=r.summary||rep.billSummary;
    const amountRows=summary?["分类净支出（元）","月度净支出（元）"].flatMap(k=>Object.entries(summary[k]||{}).map(([name,v])=>[k,name,v])):[];
    let text="";
    if(type==="csv"){
      const quote=v=>'"'+String(v).replace(/"/g,'""')+'"';
      text="\uFEFF"+[["口径","分类或月份","净支出（元）"],...amountRows].map(row=>row.map(quote).join(",")).join("\r\n");
    }else{
      const formatNotes=items=>items.map(x=>"### "+x.title+"\n\n"+x.body+"\n\n> "+x.evidence);
      const notes=formatNotes(data.insights||data.findings||[]);
      if(rep.localReport?.findings)notes.push("## 本机统计报告",rep.localReport.summary,...formatNotes(rep.localReport.findings));
      text=["# "+r.year+" · "+r.title,[rep.agent,rep.model,rep.location].filter(Boolean).join(" · "),data.tagline||data.summary,data.reason,...notes,"## 我的行动",r.plan,summary?"## 消费汇总\n\n"+JSON.stringify(summary,null,2):"",r.source?"## 记录原文\n\n"+r.source:""].filter(Boolean).join("\n\n");
    }
    const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([text],{type:type==="csv"?"text/csv;charset=utf-8":"text/markdown;charset=utf-8"}));a.download=String(r.year+"-"+r.title).replace(/[\\/:*?"<>|]/g,"-").slice(0,80)+"."+type;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
  }
  window.Y={escape,api,analyze,archive,notify,redraw,openAgentSettings:settings,nav:active,year:()=>year};
  for(let n=currentYear+1;n>=currentYear-10;n--)$("#year").add(new Option(n+" 年",String(n),false,n===currentYear));
  $("#year").onchange=()=>{year=$("#year").value;window.Story.yearChanged();redraw()};
  document.addEventListener("click",e=>{
    const b=e.target.closest("button");if(!b)return;
    if(b.dataset.nav){section=b.dataset.nav;redraw();if(section==="archive")refreshArchive();window.scrollTo(0,0)}
    if(b.dataset.export)exportRecord(b.dataset.record,b.dataset.export);
    if(b.dataset.shell==="agent")settings();
    if(b.dataset.shell==="quit"){if(sending||approvalPending)notify("请等待本次分析结束再退出。");else $("#quitDialog").showModal()}
    if(b.dataset.close)$("#"+b.dataset.close).close();
  });
  $("#provider").onchange=()=>{$("#model").value="";$("#endpoint").value="";$("#providerKey").value="";$("#modelOptions").replaceChildren();settingsFields();$("#settingsStatus").textContent=providerHelp()};
  $("#settings").addEventListener("close",()=>{$("#providerKey").value=""});
  $("#testAgent").onclick=()=>testAgent(false);$("#saveAgent").onclick=()=>testAgent(true);
  $("#doQuit").onclick=async()=>{try{await api("/api/quit",{});$("#quitDialog").close();document.body.innerHTML='<main class="content"><h1>映年已退出</h1><p>可以关闭窗口，下次双击映年继续。</p></main>'}catch(e){notify(e.message)}};
  redraw();
  (async()=>{
    try{
      config=await api("/api/config");
      if(["deepseek","doubao"].includes(config.provider)){
        const name=$("#provider").querySelector('option[value="'+config.provider+'"]').textContent;
        agent={agent:name,model:config.model,provider:config.provider,savedOnly:true,location:"已选择云服务，使用 AI 时检测"};
      }else{
        agent=await api("/api/agent",{config});
      }
    }catch(e){agent={detail:e.message}}
    badge();
  })();
})();
