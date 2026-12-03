"use strict";
window.Ledger = (() => {
  const state = { files:[], overrides:{}, report:null, agentReport:null, working:false, analyzing:false,
    error:"", demo:false, filter:"all", category:"", page:0, saving:false, archiveId:null,
    tab:"overview", source:"local", agentError:"", submittedAt:0, classificationMessage:"" };
  const esc = value => window.Y.escape(String(value ?? ""));
  const money = cents => (Number(cents)/100).toLocaleString("zh-CN",{minimumFractionDigits:0,maximumFractionDigits:2});
  const act = (id,label,style="secondary",disabled=false) =>
    '<button type="button" data-ledger="'+id+'" class="btn '+style+'" '+(disabled?"disabled":"")+'>'+label+'</button>';
  const redraw = () => {if(window.Y.nav()==="bills")window.Y.redraw()};
  const stateLabel = {expense:"消费",refund:"已匹配退款",pending:"待查用途",refundPending:"待核退款",excluded:"不纳入"};
  const detailLimit = 20;
  function header(){
    const r=state.report;
    const locked=state.working||state.analyzing||state.saving;
    return '<header class="ld-head"><div><h1>消费账本</h1><p>'+(r?esc(r.period.join(" 至 "))+" · "+r.rows.length+" 笔交易"+(state.demo?" · 模拟教学数据":""):"合并微信、支付宝的个人对账单，核对消费和退款。")+'</p></div><div class="ld-tools">'+(r?act("reclassify","重新自动分类","secondary",locked)+act("archive",state.saving?"保存中…":"归档本次账单","secondary",locked)+act("clear","清空","secondary",locked):"")+act("pick",r?(state.demo?"替换为我的账单":"追加账单"):"选择账单文件","primary",locked)+'</div></header>';
  }
  function chartRows(items,type,maxValue){
    return items.map(v=>{
      const pct=Math.min(100,Math.abs(v.cents)/maxValue*100);
      const name=esc(v.name);
      return '<button type="button" class="ld-bar" data-ledger="'+type+'" data-value="'+name+'" aria-label="'+name+' 净支出 '+money(v.cents)+' 元，查看明细"><span>'+name+'</span><span class="ld-track"><i style="width:'+pct+'%"></i></span><b>'+money(v.cents)+'</b></button>';
    }).join("")||'<p class="ld-note">还没有已确认的消费。</p>';
  }
  function overview(r){
    const m=r.metrics;
    const metric=(title,val,caption)=>'<article><span>'+title+'</span><strong><small>¥</small>'+money(val)+'</strong><p>'+caption+'</p></article>';
    return '<div class="ld-metrics">'+metric("已确认净支出",m.net,"已付消费 ¥"+money(m.gross))+metric("已扣回退款",m.refund,(r.counts.refund||0)+" 笔已匹配原交易")+metric("待确认金额",m.pending,((r.counts.pending||0)+(r.counts.refundPending||0))+" 笔待核款项")+'</div>'+
      '<div class="ld-charts"><article class="ld-panel"><h2>钱花在哪些地方</h2><p class="ld-note">分类净支出 · 点分类回看明细</p><div class="ld-bars">'+chartRows(r.categories,"category",Math.max(1,...r.categories.map(x=>Math.abs(x.cents))))+'</div></article><article class="ld-panel"><h2>哪个月花得多</h2><p class="ld-note">按交易和退款的实际月份 · 单位为元</p><div class="ld-bars">'+chartRows(r.months,"month",Math.max(1,...r.months.map(x=>Math.abs(x.cents))))+'</div></article></div>';
  }
  function rowLabel(r){
    return [r.item,r.party].filter(value=>value&&value!=="/").join(" · ")||r.kind;
  }
  function needsCategory(row){
    if(typeof row.needsCategoryReview==="boolean")return row.needsCategoryReview;
    return row.state==="expense"&&["其他消费","待分类消费"].includes(row.category)
      &&!state.overrides[row.key]&&!row.reason?.startsWith("本人核对");
  }
  function unclassifiedCount(report){
    return report.counts.unclassified??report.rows.filter(needsCategory).length;
  }
  function details(r){
    const matched=r.rows.filter(row=>{
      switch(state.filter){
        case "pending": return ["pending","refundPending"].includes(row.state)||row.refundNeedsReview;
        case "unclassified": return needsCategory(row);
        case "category": return row.category===state.category;
        case "month": return row.date.startsWith(state.category);
        default: return true;
      }
    }).reverse();
    const pages=Math.max(1,Math.ceil(matched.length/detailLimit));
    const page=Math.min(state.page,pages-1);
    const unmatched=unclassifiedCount(r);
    const net=r.metrics.unclassifiedNet;
    const unknownLabel="待分类消费 "+unmatched+" 笔"+(unmatched&&Number.isFinite(net)?" · ¥"+money(net):"");
    const detailCaption=state.filter==="unclassified"?"已计入消费，点击分类补充用途":r.duplicates?'重复记录 '+r.duplicates+' 笔已合并':'点击分类可核对用途';
    return '<section class="ld-panel ld-section"><div class="ld-subhead"><div><h2>核对明细</h2><p class="ld-note">'+matched.length+' 笔 · '+detailCaption+'</p></div><div class="ld-tools">'+act("all","全部",state.filter==="all"?"ld-selected":"secondary")+act("pending","待确认",state.filter==="pending"?"ld-selected":"secondary")+act("unclassified",unknownLabel,state.filter==="unclassified"?"ld-selected":"secondary")+(["month","category"].includes(state.filter)?'<span class="ld-chip">'+esc(state.category)+'</span>':'')+'</div></div>'+
      '<div class="ld-rows">'+(matched.length?matched.slice(page*detailLimit,(page+1)*detailLimit).map(row=>{
        const editable=["expense","pending","refundPending","refund"].includes(row.state)||row.reason.startsWith("本人核对");
        return '<article class="ld-row"><div><b>'+esc(rowLabel(row))+'</b><div class="ld-note">'+esc(row.date.slice(0,10))+' · '+esc(row.platform)+' · '+esc(row.refundNeedsReview?"退款流水待补":stateLabel[row.state])+'</div></div><span class="ld-cell" title="'+esc(row.reason)+'">'+(editable?'<button type="button" data-ledger="edit" data-value="'+esc(row.key)+'" class="ld-link">'+esc(row.category)+' ▾</button>':esc(row.category))+'</span><strong>'+((row.state==="refund"||row.state==="refundPending")?'−':'')+'¥'+money(row.amount)+'</strong></article>';
      }).join(""):'<p class="ld-note ld-empty">当前筛选没有交易。</p>')+'</div>'+
      (pages>1?'<div class="ld-pager">'+act("prev","上一页","secondary",page===0)+'<span>'+String(page+1)+' / '+pages+'</span>'+act("next","下一页","secondary",page+1===pages)+'</div>':'')+'</section>';
  }
  function switcher(items,selected,label){
    return '<div class="ld-switch" role="group" aria-label="'+label+'">'+items.map(([id,text])=>
      '<button type="button" data-ledger="'+id+'" aria-pressed="'+(id===selected)+'">'+text+'</button>').join("")+'</div>';
  }
  const topics=["主要花销","值得保留","可以调整","待核实"];
  function elapsed(){
    return Math.max(0,Math.floor((Date.now()-state.submittedAt)/1000));
  }
  function reportPreview(){
    const result=state.report.localReport;
    return '<section class="ld-panel ld-report-preview"><div><h2>消费分析报告</h2><p>'+esc(result?.summary||"查看分类、月度支出和待核款。")+'</p></div><div class="ld-tools">'+
      act("report","查看本机报告","primary")+
      act("analyze",state.analyzing?"分析进行中…":"用 AI 分析","secondary",state.working||state.analyzing||state.saving)+'</div></section>';
  }
  function reportView(){
    const r=state.report;
    const a=state.agentReport;
    const usingAgent=state.source==="agent"&&!!a;
    const result=usingAgent?a.result:r.localReport;
    const origin=usingAgent?[a.agent,a.model,a.location].filter(Boolean).join(" · "):"本机根据核对后的交易统计生成";
    const scope=topics.join("、");
    const command=state.analyzing?(state.submittedAt?"等待 AI 回复…":"准备分析…"):state.agentError?"重试 AI 分析":a?"重新生成 AI 建议":"用 AI 分析";
    const feedback=state.agentError?'<div class="ld-error" role="alert"><strong>本次 AI 分析没有完成</strong><p>'+esc(state.agentError)+'</p>'+act("settings","更换或检查 Agent","secondary")+'</div>':
      state.analyzing?'<p class="ld-report-status" role="status">'+(state.submittedAt?'已提交账单汇总，正在等待模型回复。<span id="ld-elapsed">已等待 '+elapsed()+' 秒</span>':'正在检查 Agent，确认发送内容后开始分析。')+'</p>':"";
    const sections=(result?.findings||[]).map((x,i)=>{
      const heading=topics[i]||"分析建议";
      return '<article class="ld-finding"><h3>'+esc(heading)+'</h3>'+(x.title&&x.title!==heading?'<strong>'+esc(x.title)+'</strong>':'')+'<p>'+esc(x.body)+'</p><p class="ld-evidence">账单依据 · '+esc(x.evidence)+'</p></article>';
    }).join("");
    return '<section class="ld-panel ld-report" aria-label="消费分析报告"><div class="ld-subhead"><div><h2>消费分析报告</h2><p class="ld-note">'+esc(r.period.join(" 至 "))+' · '+esc(scope)+'</p></div>'+act("analyze",command,"secondary",state.working||state.analyzing||state.saving)+'</div>'+
      feedback+(a?switcher([["local","本机统计报告"],["agent","AI 建议"]],usingAgent?"agent":"local","报告来源"):"")+
      '<div class="ld-report-body" data-source="'+(usingAgent?"agent":"local")+'"><div class="ld-report-origin">'+(usingAgent?"AI 建议":"本机统计报告")+' · '+esc(origin)+'</div>'+
      (result?'<p class="ld-summary">'+esc(result.summary)+'</p><div class="ld-findings">'+sections+'</div><div class="ld-next"><h3>下一步</h3><p>'+esc(result.action)+'</p></div>':
        '<p class="ld-note">当前记录只有交易汇总。可以重新导入账单生成本机报告，或点「用 AI 分析」。</p>')+'</div></section>';
  }
  function render(){
    const r=state.report;
    return '<section class="ledger-live">'+header()+'<input type="file" accept=".csv,.xlsx" id="ld-files" multiple hidden>'+
      (state.error?'<div class="ld-error" role="alert">'+esc(state.error)+'</div>':'')+(state.working?'<p role="status" class="ld-note">正在本机核对账单…</p>':'')+(state.classificationMessage?'<p class="ld-class-update" role="status">'+esc(state.classificationMessage)+'</p>':"")+
      (!r?'<div class="ld-panel ld-start"><div class="ld-file-icon" aria-hidden="true">¥</div><h2>把账单放到这里</h2><p>导入微信、支付宝的 CSV 或 XLSX 对账文件，即可在本机查看分类、月度趋势和消费建议，免登录。</p>'+act("pick","选择本地文件","primary",state.working)+act("demo","用两份模拟账单练习","secondary",state.working)+'</div>':
      switcher([["overview","账单与明细"],["report","消费分析报告"]],state.tab,"消费账本视图")+
      (state.tab==="report"?reportView():reportPreview()+overview(r)+(r.notes||[]).map(n=>'<p class="ld-warn">'+esc(n)+'</p>').join("")+details(r)))+
      '<p class="ld-foot">本次导入与手动核对在当前页面保留，刷新或关闭后可重新导入原账单。</p></section>';
  }
  function toBase64(bytes){
    const parts=[];
    for(let i=0;i<bytes.length;i+=16384)parts.push(String.fromCharCode(...bytes.subarray(i,i+16384)));
    return btoa(parts.join(""));
  }
  async function load(nextFiles,nextOverrides,demo){
    const response=await window.Y.api("/api/ledger",{files:nextFiles,overrides:nextOverrides});
    // AI sees the summary, so changed rules or new files can reuse that answer only
    // when the submitted figures and their coverage are exactly the same.
    const sameInput=state.demo===demo&&state.report&&JSON.stringify(state.report.analysisInput)===JSON.stringify(response.analysisInput);
    if(!sameInput){state.agentReport=null;state.agentError="";state.source="local";}
    Object.assign(state,{files:nextFiles,overrides:nextOverrides,report:response,demo,page:0,classificationMessage:""});
  }
  async function reclassify(){
    if(state.working||state.analyzing||state.saving||!state.report)return;
    const before=new Map(state.report.rows.map(row=>[row.key,row]));
    const hadAgent=!!state.agentReport;
    state.working=true;state.error="";state.classificationMessage="";redraw();
    try{
      await load(state.files,state.overrides,state.demo);
      const changed=state.report.rows.filter(row=>{
        const old=before.get(row.key);
        return old&&(old.state!==row.state||old.category!==row.category);
      }).length;
      const remaining=unclassifiedCount(state.report);
      const manual=Object.keys(state.overrides).length;
      state.classificationMessage='已重新核对 '+state.report.rows.length+' 笔，'+changed+' 笔分类已更新，待分类消费 '+remaining+' 笔。'+(manual?'已保留 '+manual+' 处人工核对。':'')+(hadAgent&&!state.agentReport?'汇总已变化，可重新生成 AI 建议。':'');
    }catch(e){state.error=e.message||String(e)}
    finally{state.working=false;redraw()}
  }
  async function importFiles(files,demo=false){
    if(state.working||state.analyzing||state.saving||!files.length)return;
    state.working=true;state.error="";redraw();
    try{
      if(files.some(f=>!(/\.(csv|xlsx)$/i.test(f.name))||f.size>12*1024*1024))throw Error("请选择 12 MB 以内、已经解压的 CSV 或 XLSX 账单。");
      const replacingDemo=state.demo&&!demo;
      const next=replacingDemo?[]:state.files.slice();
      const initialLength=next.length;
      for(const f of files){
        const encoded=toBase64(new Uint8Array(await f.arrayBuffer()));
        if(!next.some(n=>n.data===encoded))next.push({name:f.name,data:encoded});
      }
      if(next.length>24||next.reduce((total,x)=>total+x.data.length,0)>32*1024*1024)throw Error("一次最多 24 份账单，原文件合计上限 24 MB。");
      if(next.length===initialLength)throw Error("这份文件已经导入，本次没有新增记录。");
      await load(next,replacingDemo?{}:state.overrides,demo);
      if(replacingDemo){state.filter="all";state.category="";state.archiveId=null}
    }catch(e){state.error=e.message||String(e)}
    finally{state.working=false;redraw()}
  }
  async function demoFiles(){
    if(state.working||state.analyzing)return;
    state.working=true;state.error="";redraw();
    try{
      const files=await Promise.all(["wechat.csv","alipay.csv"].map(async name=>{
        const res=await fetch("/samples/"+name);
        if(!res.ok)throw Error("演示账单读取失败。");
        return new File([await res.blob()],name);
      }));
      state.working=false;
      await importFiles(files,true);
    }catch(e){state.error=e.message;state.working=false;redraw()}
  }
  function edit(row){
    if(!row||state.working||state.analyzing||state.saving)return;
    const r=state.report;
    const refund=["refund","refundPending"].includes(row.state)||String(state.overrides[row.key]||"").startsWith("refund:")||row.kind.includes("退款");
    const dlg=document.createElement("dialog");dlg.className="ld-dialog";
    const choices=refund?[[ "", "自动核对原交易"],["不纳入","不纳入"]]:[["","使用文件识别结果"],...r.choices.concat(["待确认","不纳入"]).map(c=>[c,c])];
    const option=(value,label,sel)=>'<option value="'+esc(value)+'" '+(sel?'selected':'')+'>'+esc(label)+'</option>';
    dlg.innerHTML='<form method="dialog"><h2>'+esc(refund?"核对退款原单":"修改用途分类")+'</h2><p>'+esc(row.date.slice(0,10))+' · '+esc(rowLabel(row))+' · ¥'+money(row.amount)+'</p><p class="ld-reason"><strong>当前分类 · '+esc(row.category)+'</strong>'+esc(row.reason)+'</p>'+(refund?'<label>找原交易<input id="ld-search" type="search" placeholder="输入日期、商户或商品"></label>':'')+'<label>核对结果<select id="ld-select"></select></label><div class="ld-tools"><button class="btn primary" value="save">保存核对结果</button><button class="btn secondary" value="cancel" formnovalidate>取消</button></div></form>';
    const sel=dlg.querySelector("select"),search=dlg.querySelector("input");
    function options(){
      const saved=state.overrides[row.key]||"";
      let values=choices.slice();
      if(refund){
        const query=(search?.value||"").trim().toLowerCase();
        const eligible=r.rows.filter(x=>x.state==="expense"&&x.platform===row.platform&&x.amount>=row.amount);
        const current=eligible.find(x=>"refund:"+x.key===saved);
        const matching=eligible.filter(x=>(x.date+" "+rowLabel(x)).toLowerCase().includes(query));
        const listed=current?[current,...matching.filter(x=>x!==current).slice(0,99)]:matching.slice(0,100);
        values=values.concat(listed.map(x=>["refund:"+x.key,x.date.slice(0,10)+" · "+rowLabel(x)+" · ¥"+money(x.amount)]));
      }
      sel.innerHTML=values.map(([v,l])=>option(v,l,v===saved)).join("");
    }
    options();if(search)search.oninput=options;
    dlg.addEventListener("close",async()=>{
      const save=dlg.returnValue==="save",value=sel.value;
      dlg.remove();if(!save)return;
      const overrides={...state.overrides};
      if(value)overrides[row.key]=value;else delete overrides[row.key];
      state.working=true;state.error="";redraw();
      try{await load(state.files,overrides,state.demo)}catch(e){state.error=e.message}finally{state.working=false;redraw()}
    },{once:true});
    document.body.append(dlg);dlg.showModal();
  }
  document.addEventListener("click",async event=>{
    const button=event.target.closest("[data-ledger]");if(!button||button.disabled)return;
    const a=button.dataset.ledger;
    if(a==="pick"){document.getElementById("ld-files")?.click();return}
    if(a==="demo"){await demoFiles();return}
    if(!state.report)return;
    if(a==="reclassify"){await reclassify();return}
    if(a==="clear"){
      if(state.working||state.analyzing||state.saving||!window.confirm("清空本次导入和手工核对？电脑上的原文件会保留。"))return;
      Object.assign(state,{files:[],overrides:{},report:null,agentReport:null,error:"",agentError:"",tab:"overview",source:"local",filter:"all",category:"",demo:false,page:0,archiveId:null,classificationMessage:""});redraw();return;
    }
    if(a==="archive"){
      if(state.saving||state.working||state.analyzing)return;
      state.saving=true;state.error="";redraw();
      try{
        const r=state.report;
        state.archiveId||=crypto.randomUUID();
        const report=state.agentReport?{...state.agentReport,localReport:r.localReport}:r.localReport?
          {provider:"local-stats",agent:"映年本机统计",location:"本机计算",result:r.localReport}:null;
        await window.Y.archive({id:state.archiveId,year:r.period[1].slice(0,4),
          title:"消费复盘 · "+r.period.join(" 至 "),plan:report?.result?.action||"回看本次账单汇总",
          report,summary:r.analysisInput});
        window.Y.notify("已保存到年度档案");
      }catch(e){state.error=e.message}finally{state.saving=false;redraw()}return;
    }
    if(a==="edit"){edit(state.report.rows.find(x=>x.key===button.dataset.value));return}
    if(a==="overview"||a==="report"){
      if(a==="report"&&button.closest(".ld-report-preview"))state.source="local";
      state.tab=a;redraw();return;
    }
    if(a==="local"||a==="agent"){state.source=a;redraw();return}
    if(a==="settings"){window.Y.openAgentSettings();return}
    if(a==="analyze"){
      if(state.working||state.analyzing||state.saving)return;
      const previousTab=state.tab, previousError=state.agentError;
      state.tab="report";state.analyzing=true;state.agentError="";state.submittedAt=0;redraw();
      let timer;
      const onSubmit=()=>{
        state.submittedAt=Date.now();state.tab="report";redraw();
        timer=window.setInterval(()=>{
          const element=document.getElementById("ld-elapsed");
          if(element)element.textContent="已等待 "+elapsed()+" 秒";
        },1000);
      };
      try{
        const answer=await window.Y.analyze("bills",state.report.analysisInput,{onSubmit});
        if(!answer?.result?.summary||!answer.result.findings?.length)throw Error("Agent 返回的报告不完整，请重试。");
        state.agentReport=answer;state.source="agent";state.tab="report";
      }catch(e){
        if(e.name==="AbortError"){state.tab=previousTab;state.agentError=previousError}
        else {state.agentError=e.message||"未能读取 Agent 的报告。";state.tab="report"}
      }finally{window.clearInterval(timer);state.submittedAt=0;state.analyzing=false;redraw()}return;
    }
    if(a==="prev"||a==="next")state.page=Math.max(0,state.page+(a==="prev"?-1:1));
    else{state.filter=a;state.category=button.dataset.value||"";state.page=0}
    redraw();
    if(a==="category"||a==="month")document.querySelector(".ld-rows")?.scrollIntoView({block:"center"});
  });
  document.addEventListener("change",e=>{if(e.target.id==="ld-files")importFiles(Array.from(e.target.files))});
  document.addEventListener("dragover",e=>{if(e.target.closest(".ld-start"))e.preventDefault()});
  document.addEventListener("drop",e=>{if(e.target.closest(".ld-start")){e.preventDefault();importFiles(Array.from(e.dataTransfer.files))}});
  function summary(year){
    const input=state.report?.analysisInput;
    if(!input)return null;
    const dates=input["覆盖交易日期"];
    if(year!=null&&(!Array.isArray(dates)||dates.length!==2||!dates.every(v=>String(v).slice(0,4)===String(year))))return null;
    return input;
  }
  return {render,summary};
})();
