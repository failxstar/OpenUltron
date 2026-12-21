import React,{useEffect,useRef,useState,Suspense,lazy} from 'react'
import {createRoot} from 'react-dom/client'
import {Aperture,AudioLines,NotebookTabs,Workflow,Box,ShieldCheck,Cpu,Mic,Square,ArrowUp,ScanText,
  Volume2,VolumeX,Trash2,Radio,Menu,X,Play,Plus,Clock,ArrowLeft,Lock,Check,Copy,ChevronRight} from 'lucide-react'
import {api,record,readScreen,readCommand} from './local'
import Core from './Core'
import './style.css'
const Studio=lazy(()=>import('./Studio'))
const pages=[['Assistant',AudioLines],['Memory',NotebookTabs],['Routines',Workflow],['Studio',Box],['Privacy',ShieldCheck]]
const colors=['#54deff','#ff655f','#b6a1ff']
const labels={idle:'Ready',normal:'Thinking',listen:'Listening',speak:'Speaking',tool:'Processing',success:'Done',error:'Stopped'}
const defaults={language:'Auto',style:'Concise',model:'Auto',accent:0,eco:false,metallic:true,wake:'Ultron'}
const timeString=t=>new Date(t*1000).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'})
const isApp=s=>['Calculator','Notepad','Paint','OpenCode'].includes(s)
const readOnly=s=>['Time','System report','Daily briefing'].includes(s)
function Toggle({name,value,change,description}){
  return <label className="choice"><span>{name}{description&&<small>{description}</small>}</span>
    <input type="checkbox" checked={value} onChange={e=>change(e.target.checked)}/></label>
}
function App(){
  const [page,go]=useState('Assistant'),[menu,setMenu]=useState(false)
  const [prefs,setPrefs]=useState(()=>({...defaults,...JSON.parse(localStorage.getItem('ux-settings')||'{}')}))
  const [status,setStatus]=useState({models:[],skills:[],steps:[]}),[library,setLibrary]=useState({items:[],events:[]})
  const [phase,setPhase]=useState('idle'),[messages,setMessages]=useState([]),[text,setText]=useState('')
  const [sound,setSound]=useState(false),[recall,setRecall]=useState(false),[allowed,setAllowed]=useState([])
  const [alert,setAlert]=useState(''),[preview,setPreview]=useState(null),[reading,setReading]=useState(null)
  const [clock,setClock]=useState(Date.now()),[samples,setSamples]=useState(0),[hands,setHands]=useState(false)
  const [busy,setBusy]=useState(false)
  const controller=useRef(null),level=useRef(0),player=useRef(null),finish=useRef(null),end=useRef(null)
  const latest=useRef({}),alertTimer=useRef(null)
  const routines=library.items.filter(i=>i.kind==='routine')
  const due=routines.find(r=>r.due&&r.due<=clock/1000)
  const update=(key,value)=>setPrefs(p=>({...p,[key]:value}))
  function notify(msg){
    setAlert(msg);clearTimeout(alertTimer.current)
    alertTimer.current=setTimeout(()=>setAlert(''),7000)
  }
  function fail(e){if(e.name!=='AbortError')notify(e.message||String(e))}
  const refresh=()=>api('library').then(setLibrary).catch(fail)
  const health=()=>api('status').then(r=>{setStatus(r);setAllowed(r.allowed)}).catch(fail)
  useEffect(()=>{localStorage.setItem('ux-settings',JSON.stringify(prefs))},[prefs])
  useEffect(()=>{
    refresh();health()
    const tick=setInterval(()=>setClock(Date.now()),1000)
    const stats=setInterval(()=>{if(!document.hidden)health()},15000)
    const escape=e=>{if(e.key==='Escape')latest.current.stop()}
    window.addEventListener('keydown',escape)
    const hide=()=>{if(document.hidden&&latest.current.listening)latest.current.stop()}
    document.addEventListener('visibilitychange',hide)
    return ()=>{clearInterval(tick);clearInterval(stats);window.removeEventListener('keydown',escape);document.removeEventListener('visibilitychange',hide)}
  },[])
  useEffect(()=>{end.current?.scrollIntoView({block:'nearest'})},[messages,page])
  function halt(){
    controller.current?.abort();controller.current=null
    player.current?.pause();finish.current=null
    level.current=0;setPhase('idle');setHands(false)
  }
  function stop(){
    halt();setPreview(null);setReading(null);setMenu(false)
    api('stop',{}).catch(fail)
  }
  function visit(target){
    stop();go(target)
    if(target!=='Assistant')refresh()
  }
  async function task(fn){
    halt()
    const c=new AbortController();controller.current=c
    try{await fn(c.signal)}
    catch(e){if(!c.signal.aborted)fail(e)}
    finally{if(controller.current===c)halt()}
  }
  function add(role,content,extra={}){
    setMessages(prev=>[...prev,{role,content,...extra}])
  }
  async function say(value,signal){
    setPhase('tool')
    const blob=await api('say',{text:value.slice(0,1800),metallic:prefs.metallic},'POST',signal)
    signal.throwIfAborted()
    const url=URL.createObjectURL(blob),a=new Audio(url);player.current=a
    setPhase('speak')
    try{
      await new Promise((resolve,reject)=>{
        a.onended=resolve;a.onerror=()=>reject(new Error('Audio playback failed.'))
        signal.addEventListener('abort',()=>{a.pause();reject(signal.reason)},{once:true})
        a.play().catch(reject)
      })
    }finally{URL.revokeObjectURL(url);player.current=null}
  }
  async function plan(steps,signal){
    if(!steps?.length)return
    const p=await api('preview',{steps},'POST',signal)
    signal?.throwIfAborted()
    setPreview(p)
  }
  async function execute(){
    if(busy||!preview)return
    setBusy(true)
    const current=preview
    try{
      const result=await api('confirm',{ticket:current.ticket,allow:allowed})
      setPreview(v=>v===current&&result.ticket?{...current,ticket:result.ticket,steps:current.steps.slice(1)}:null)
      go('Assistant');add('assistant',result.text,{model:'Local action'});refresh()
    }catch(e){setPreview(null);fail(e)}
    finally{setBusy(false)}
  }
  async function answer(value,signal){
    const clean=value.trim()
    if(!clean)return
    add('user',clean);setPhase('normal')
    const steps=readCommand(clean,routines)
    if(steps){
      if(steps.length===1&&readOnly(steps[0])){
        const p=await api('preview',{steps},'POST',signal)
        const r=await api('confirm',{ticket:p.ticket},'POST',signal)
        add('assistant',r.text,{model:'On device'});refresh()
        if(sound)await say(r.text,signal)
      }else{await plan(steps,signal);return 'pause'}
      return
    }
    const reminder=clean.match(/^remind me in (\d{1,4}) (minute|hour)s? (?:to )?(.+)$/i)
    if(reminder&&Number(reminder[1])){
      const due=Math.floor(Date.now()/1000)+Number(reminder[1])*(reminder[2].toLowerCase()==='hour'?3600:60)
      await api('item',{kind:'routine',title:reminder[3],due},'POST',signal)
      refresh();add('assistant','Reminder saved for '+timeString(due)+'. Keep this window open to see it.');return
    }
    const history=messages.filter(m=>m.content&&!m.error).slice(-8).map(({role,content})=>({role,content}))
    const stream=await api('chat',{text:clean,language:prefs.language,model:prefs.model,style:prefs.style,history,recall},'POST',signal)
    let response='',buffer='',done=false
    const id=crypto.randomUUID()
    add('assistant','',{id})
    function patch(values){setMessages(prev=>prev.map(m=>m.id===id?{...m,...values}:m))}
    try{
      for await(const chunk of stream){
        const parts=(buffer+chunk).split('\n');buffer=parts.pop()
        for(const part of parts){
          if(!part)continue
          const event=JSON.parse(part)
          if(event.error)throw new Error(event.error)
          if(event.model)patch({model:event.model,sources:event.sources})
          if(event.token){response+=event.token;patch({content:response})}
          if(event.done)done=true
        }
      }
      if(!done||!response.trim())throw new Error('No complete reply received.')
    }catch(e){patch({content:response+(signal.aborted?' [Stopped]':' [Incomplete]'),error:true});throw e}
    if(sound)await say(response,signal)
  }
  function send(value){
    if(!value.trim())return
    setText('');go('Assistant');task(signal=>answer(value,signal))
  }
  function listen(waiting=false,enroll=false){
    task(async signal=>{
      setHands(waiting)
      do {
        setPhase('listen')
        const raw=await record(signal,level,waiting,resolve=>finish.current=resolve)
        finish.current=null;signal.throwIfAborted();setPhase('tool')
        let r
        try{r=await api(`audio?language=${prefs.language}&mode=${enroll?'enroll':'chat'}`,raw,'POST',signal)}
        catch(e){if(waiting&&/No speech|Voice not verified/.test(e.message))continue;throw e}
        signal.throwIfAborted()
        if(enroll){
          setSamples(r.samples%3);health();notify(r.samples===3?'Voice filter enabled.':`Sample ${r.samples} of 3 saved for enrollment.`);return
        }
        let phrase=r.text
        if(waiting){
          const wake=prefs.wake.trim().toLowerCase()||'ultron'
          phrase=phrase.replace(/^(hey|hello)[,!.\s]+/i,'')
          if(!phrase.toLowerCase().startsWith(wake)||!/^[,.:!?\s]/.test(phrase.slice(wake.length)))continue
          phrase=phrase.slice(wake.length).replace(/^[,.:!?\s]+/,'')
          if(!phrase)continue
        }
        if(await latest.current.answer(phrase,signal)==='pause')return
      }while(waiting&&!signal.aborted)
    })
  }
  latest.current={answer,stop,listening:phase==='listen'||phase==='speak'||hands}
  function scan(){
    task(async signal=>{
      setPhase('tool')
      const blob=await readScreen(signal)
      const result=await api('ocr',blob,'POST',signal)
      if(!result.text.trim())throw new Error('No readable text found.')
      setText('Explain this screen text:\n'+result.text.slice(0,5800))
      notify('Review captured text before sending.')
    })
  }
  async function allow(name,on){
    try{
      const r=await api('permissions',on?[...allowed,name]:allowed.filter(a=>a!==name))
      setAllowed(r.allowed)
    }catch(e){fail(e)}
  }
  const speakToggle=()=>{if(sound)halt();setSound(!sound)}
  const openDoc=id=>api('item/'+id).then(setReading).catch(fail)
  const activity=status.metrics||{}
  const active=phase!=='idle'
  const micAction=()=>hands?stop():phase==='listen'?finish.current?.():listen()
  return <div className="shell" style={{'--accent':colors[prefs.accent]}}>
    <aside className={menu?'open':''}>
      <div className="brand"><Aperture size={29}/><strong>ULTRON <b>X</b></strong><button className="mobile icon" aria-label="Close menu" onClick={()=>setMenu(false)}><X/></button></div>
      <nav>{pages.map(([name,Icon])=><button key={name} className={page===name?'current':''} onClick={()=>visit(name)}><Icon/>{name}{name==='Routines'&&due&&<i/>}</button>)}</nav>
      <div className="machine">
        <div><Cpu size={16}/> System</div>
        {['cpu','ram','gpu'].filter(k=>k!=='gpu'||activity.gpu!==undefined).map(key=><section key={key}><span>{key==='cpu'?'Processor':key==='ram'?'Memory':`GPU · ${activity.temperature}°C`}</span><strong>{activity[key]??'–'}%</strong><progress max="100" value={activity[key]||0}/></section>)}
        <small>{activity.free??'–'} GB free on D:</small>
      </div>
      <button className="local" onClick={()=>visit('Privacy')}><Lock size={16}/>Local session<ChevronRight size={15}/></button>
    </aside>
    {menu&&<button aria-label="Dismiss menu" className="shade" onClick={()=>setMenu(false)}/>}
    <main>
      <header>
        <button className="mobile icon" aria-label="Menu" onClick={()=>setMenu(true)}><Menu/></button>
        <div className="connection"><i className={status.models.length?'':'offline'}/>{status.models.length?'Ollama online':status.metrics?'Ollama offline':'Checking Ollama'} </div>
        <select aria-label="Local model" value={prefs.model} onChange={e=>update('model',e.target.value)}>{['Auto',...status.models].map(m=><option key={m} value={m}>{m==='Auto'?'Auto model':m}</option>)}</select>
        <time>{new Date(clock).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})}</time>
        <button className="icon" title={sound?'Mute voice':'Read replies aloud'} aria-label="Read replies aloud" aria-pressed={sound} onClick={speakToggle}>{sound?<Volume2/>:<VolumeX/>}</button>
        <button className={'stop '+(active?'active':'')} onClick={stop} title="Cancel activity (Esc)"><Square size={12}/> Stop</button>
      </header>
      {due&&<div className="banner"><Clock size={15}/><span>{due.title}</span>{!!due.steps.length&&<button onClick={()=>task(s=>plan(due.steps,s))}>Review</button>}<button onClick={()=>api('dismiss/'+due.id,{}).then(refresh).catch(fail)}>Dismiss</button></div>}
      {page==='Assistant'&&<div className={'assistant '+(messages.length?'chatting':'')}>
        <div className="visual">
          <Core phase={phase} color={colors[prefs.accent]} level={level} eco={prefs.eco} avatar={prefs.avatar}/>
          <div className="greeting"><h1>{active?(hands&&phase==='listen'?'Waiting for “'+(prefs.wake||'Ultron')+'”':labels[phase]+'…'):messages.length?'Ready':'How can I help?'}</h1>
          {!messages.length&&<p>{hands?'Say the wake word and your request in one sentence.':'Type a message or tap the microphone to speak.'}</p>}</div>
        </div>
        {!!messages.length&&<div className="transcript">
          <div className="conversation"><strong>Conversation</strong><button onClick={()=>{stop();setMessages([])}}><Plus size={16}/> New chat</button></div>
          <div className="scroll" role="log">{messages.map((m,i)=><article key={m.id||i} className={m.role}>
            <small>{m.role==='user'?'You':'ULTRON X'}{m.model&&'  /  '+m.model}</small>
            <div>{m.content||'…'}</div>
            {m.sources?.map((s,n)=><button key={s.id} onClick={()=>setReading({title:s.title,body:s.text})}>[{n+1}] {s.title}</button>)}
            {m.role==='assistant'&&m.content&&<div className="msg-actions"><button title="Speak" onClick={()=>task(s=>say(m.content,s))}><Volume2/></button><button title="Copy" onClick={()=>navigator.clipboard.writeText(m.content).then(()=>notify('Copied')).catch(fail)}><Copy/></button></div>}
          </article>)}<div ref={end}/></div>
        </div>}
        <div className="dock">
          {!messages.length&&<div className="shortcuts">
            <button onClick={()=>send('Daily briefing')}><Clock/>Daily briefing</button>
            <button onClick={scan}><ScanText/>Read screen</button>
            <button onClick={()=>visit('Routines')}><Workflow/>Create routine</button>
          </div>}
          <form className="composer" onSubmit={e=>{e.preventDefault();send(text)}}>
            <button className={'mic '+(phase==='listen'?'recording':'')} aria-label={phase==='listen'?'Finish recording':'Microphone'} type="button" onClick={micAction}>{phase==='listen'?<Square/>:<Mic/>}</button>
            <textarea aria-label="Message" maxLength={6000} placeholder="Ask Ultron anything…" value={text} rows={text.length>80?3:1} onChange={e=>setText(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();send(text)}}}/>
            <button type="submit" className="send" disabled={!text.trim()} aria-label="Send"><ArrowUp/></button>
          </form>
          <div className="tools">
            <button aria-pressed={hands} onClick={()=>hands?stop():listen(true)} title="Listen for the wake word in this window"><Radio/>{hands?'Disarm':'Wake word'}</button>
            <button aria-pressed={recall} onClick={()=>setRecall(!recall)} title="Use matching notes and files with your message"><NotebookTabs/>Memory {recall?'on':'off'}</button>
            {messages.length>0&&<button aria-label="Read screen" onClick={scan}><ScanText/></button>}
            <select aria-label="Language" value={prefs.language} onChange={e=>update('language',e.target.value)}>{['Auto','English','Tamil','Tanglish'].map(l=><option value={l} key={l}>{l==='Auto'?'Auto language':l}</option>)}</select>
          </div>
        </div>
      </div>}
      {page!=='Assistant'&&<div className="content"><div className="inner">
        <button className="back" onClick={()=>visit('Assistant')}><ArrowLeft size={16}/>Assistant</button>
        <h1>{page}</h1>
        {['Memory','Routines'].includes(page)&&<Library key={page} routine={page==='Routines'} {...{library,refresh,notify,fail,openDoc,status,plan,task}}/>}
        {page==='Studio'&&<Suspense fallback={<p>Preparing studio…</p>}><Studio skills={status.skills} launch={()=>task(s=>plan(['OpenCode'],s))} {...{send,notify}}/></Suspense>}
        {page==='Privacy'&&<>
          <p>Data stays on this PC in local mode. App access resets when the server exits. Each launch needs confirmation.</p>
          <h2>Application access</h2>
          {status.steps.filter(isApp).map(s=><Toggle key={s} name={s} value={allowed.includes(s)} change={on=>allow(s,on)} description={s==='OpenCode'?'Opens a separate workspace. Its own provider and permissions apply.':null}/>)}
          <h2>Voice and appearance</h2>
          <label className="choice">Wake word<input value={prefs.wake} maxLength={25} onChange={e=>update('wake',e.target.value)}/></label>
          <p>Enable Wake word in Assistant to listen while this tab is visible. Say the wake word and your request together. Esc stops listening.</p>
          <label className="choice">Answer style<select value={prefs.style} onChange={e=>update('style',e.target.value)}>{['Concise','Friendly','Technical'].map(s=><option key={s}>{s}</option>)}</select></label>
          <Toggle name="Metallic voice" value={prefs.metallic} change={v=>update('metallic',v)}/>
          <Toggle name="Sentinel avatar" description="Show a procedural hologram instead of the orb. Requires WebGL and standard power mode." value={!!prefs.avatar} change={v=>update('avatar',v)}/>
          <Toggle name="Low power graphics" description="Use a smaller canvas at a lower frame rate." value={prefs.eco} change={v=>update('eco',v)}/>
          <div className="choice">Core color<div className="row">{colors.map((c,i)=><button className="swatch" aria-label={['Ice','Ember','Violet'][i]} key={c} style={{background:c}} onClick={()=>update('accent',i)}>{prefs.accent===i&&<Check size={16}/>}</button>)}</div></div>
          <h2>Voice filter</h2>
          <p>Optional. Three recordings create a local biometric template. Audio is processed in memory. This filter can make mistakes and cannot authorize actions.</p>
          {status.enrolled?<button className="btn" onClick={()=>{if(confirm('Delete the local voiceprint?'))api('voice',undefined,'DELETE').then(health).catch(fail)}}>Delete voiceprint</button>:
            <><p>Read aloud: “{['Ultron, please tell me the time and date today.','I would like to check my morning appointments.','Show me how much memory my computer is using.'][samples]}”</p>
            <button className="btn" onClick={()=>phase==='listen'?finish.current?.():listen(false,true)}>{phase==='listen'?'Finish recording':`Record sample ${samples+1} of 3`}</button></>}
          <h2>Recent actions</h2>
          {!library.events.length&&<p>No actions recorded.</p>}
          {library.events.map(e=><div key={e.id} className="choice">{e.action}<small>{timeString(e.at)}</small></div>)}
        </>}
      </div></div>}
    </main>
    {alert&&<button className="toast" role="alert" onClick={()=>setAlert('')}>{alert}<X size={16}/></button>}
    {preview&&<Modal close={stop}><h2>Review actions</h2>
      <p>Approve one step at a time. Esc cancels remaining steps. Approval expires after 60 seconds.</p>
      {preview.steps.map((s,i)=><div className="choice" key={i}>{i+1}. {s}{!i&&<b>Next</b>}</div>)}
      {preview.steps.includes('OpenCode')&&<p>OpenCode runs separately and may use a cloud model. No prompt is sent automatically.</p>}
      <div className="row"><button className="btn" onClick={stop}>Cancel</button>
      {isApp(preview.steps[0])&&!allowed.includes(preview.steps[0])?<button className="primary" onClick={()=>visit('Privacy')}>Manage access</button>:<button className="primary" disabled={busy} onClick={execute}>Approve {preview.steps[0]}</button>}</div>
    </Modal>}
    {reading&&<Modal close={()=>setReading(null)}><h2>{reading.title}</h2><div className="body">{reading.body}</div></Modal>}
  </div>
}

function Modal({close,children}){
  const dialog=useRef(null)
  useEffect(()=>{dialog.current.showModal()},[])
  return <dialog ref={dialog} onCancel={close}><button aria-label="Close" className="icon close" onClick={close}><X/></button>{children}</dialog>
}

function Library({routine,library,refresh,fail,notify,openDoc,status,plan,task}){
  const [title,name]=useState(''),[body,edit]=useState(''),[due,schedule]=useState(''),[steps,change]=useState([])
  const [q,search]=useState(''),[hits,results]=useState([]),[busy,setBusy]=useState(false)
  const [daily,repeat]=useState(false)
  const items=library.items.filter(r=>routine?r.kind==='routine':r.kind!=='routine')
  useEffect(()=>{
    if(!q.trim())return
    const c=new AbortController(),timer=setTimeout(()=>api('search?q='+encodeURIComponent(q),undefined,'GET',c.signal).then(results).catch(fail),200)
    return ()=>{clearTimeout(timer);c.abort()}
  },[q,library])
  async function save(e){
    e.preventDefault();setBusy(true)
    try{
      await api('item',{kind:routine?'routine':'note',title,body,steps,daily:!!due&&daily,due:due?Math.floor(Date.parse(due)/1000):0})
      name('');edit('');schedule('');repeat(false);change([]);refresh();notify('Saved on this device.')
    }catch(e){fail(e)}finally{setBusy(false)}
  }
  async function upload(e){
    const files=Array.from(e.target.files);e.target.value=''
    if(files.length>25)return notify('Select at most 25 text files.')
    setBusy(true)
    let count=0
    try{
      for(const f of files){
        if(!/\.(txt|md|csv)$/i.test(f.name)||f.size>500000)throw new Error(`${f.name}: expected a text file up to 500 KB.`)
        await api('item',{kind:'document',title:f.name,body:await f.text()});count++
      }
      notify(`${count} file(s) imported.`)
    }catch(e){notify(`${count} imported. ${e.message}`)}finally{setBusy(false);refresh()}
  }
  return <>
      <p>{routine?'Combine steps or set a reminder. Scheduled actions wait for approval while the app is open.':'Notes and imported text are stored unencrypted on this PC. Turn on Memory to include matching passages in chat. Chat history stays in this tab.'}</p>
    <form onSubmit={save} className="editor">
      <input required maxLength={180} placeholder={routine?'Routine or reminder name':'Note title'} value={title} onChange={e=>name(e.target.value)}/>
      {routine?<>
        <div className="row">{status.steps.map(s=><button type="button" key={s} disabled={steps.length===8} onClick={()=>change([...steps,s])}><Plus size={14}/>{s}</button>)}</div>
        {steps.map((s,i)=><div key={i} className="choice">{i+1}. {s}<button type="button" onClick={()=>change(steps.filter((_,j)=>j!==i))}><X size={16}/>Remove</button></div>)}
        <label className="choice">Remind me at<input type="datetime-local" value={due} onChange={e=>schedule(e.target.value)}/></label>
        {due&&<Toggle name="Repeat daily" value={daily} change={repeat}/>}
      </>:<textarea required rows={4} maxLength={10000} placeholder="Write a note…" value={body} onChange={e=>edit(e.target.value)}/>}
      <div className="row"><button disabled={busy} className="primary">Save {routine?'routine':'note'}</button>
      {!routine&&<label className="btn upload">Import TXT, MD or CSV<input aria-label="Import text" disabled={busy} type="file" multiple accept=".md,.txt,.csv" onChange={upload}/></label>}</div>
    </form>
    <h2>Saved · {items.length}</h2>
    {!routine&&<input type="search" placeholder="Search notes and files" value={q} onChange={e=>search(e.target.value)}/>}
    {q.trim()&&!hits.length&&<p>No matching passages.</p>}
    {(q.trim()?hits:items).map(i=><div key={i.id} className="choice">
      <span><strong>{i.title}</strong><small>{routine?[i.steps.join(' → '),i.due?timeString(i.due):'',i.daily?'Daily':''].filter(Boolean).join(' / ')||'Dismissed':i.text||i.body}</small></span>
      {routine&&!!i.steps.length&&<button onClick={()=>task(s=>plan(i.steps,s))}><Play size={16}/>Review</button>}
      {!routine&&<button onClick={()=>openDoc(i.id)}>Read</button>}
      <button aria-label={'Delete '+i.title} onClick={()=>{if(confirm(`Delete ${i.title}?`))api('item/'+i.id,undefined,'DELETE').then(refresh).catch(fail)}}><Trash2 size={16}/></button>
    </div>)}
  </>
}
createRoot(document.getElementById('root')).render(<App/>)
