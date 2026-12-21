const launch = location.hash.slice(1)
if (launch) {
  sessionStorage.setItem('session', launch)
  history.replaceState(null, '', '/')
}
export async function api(path, body, method, signal) {
  const raw = body instanceof Blob || body instanceof ArrayBuffer
  const response = await fetch('/api/'+path, {
    signal, method: method || (body === undefined ? 'GET' : 'POST'),
    headers:{Authorization:`Bearer ${sessionStorage.getItem('session')}`,
      'Content-Type':raw?'application/octet-stream':'application/json'},
    body:raw?body:JSON.stringify(body)
  })
  if (!response.ok) {
    const detail=(await response.json().catch(()=>({}))).detail
    throw new Error(typeof detail==='string'?detail:`Request failed (${response.status}). Check input and try again.`)
  }
  if (path==='chat') return response.body.pipeThrough(new TextDecoderStream())
  if (path==='say') return response.blob()
  return response.json()
}

export async function record(signal, level, waiting, ready) {
  const stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true}})
  let context
  try {
    signal.throwIfAborted()
    context=new AudioContext({sampleRate:16000})
    const source=context.createMediaStreamSource(stream)
    const node=context.createScriptProcessor(2048,1,1)
    source.connect(node);node.connect(context.destination)
    await context.resume()
    signal.throwIfAborted()
    const chunks=[]
    let loud=0,quiet=0,active=false
    await new Promise((resolve,reject)=>{
      ready(resolve)
      signal.addEventListener('abort',()=>reject(signal.reason),{once:true})
      node.onaudioprocess=e=>{
        const data=e.inputBuffer.getChannelData(0)
        let energy=0
        const pcm=new Int16Array(data.length)
        for(let i=0;i<data.length;i++){
          pcm[i]=Math.round(Math.min(1,Math.max(-1,data[i]))*32767)
          energy+=data[i]*data[i]
        }
        const rms=Math.sqrt(energy/data.length)
        level.current=Math.min(rms*10,1)
        chunks.push(pcm)
        if(rms>.011){quiet=0;loud++}else{quiet++;loud=0}
        if(loud>=2)active=true
        if(waiting&&!active&&chunks.length>6)chunks.shift()
        if((active&&quiet>=9)||chunks.length>=230||(!active&&!waiting&&quiet>60))resolve()
      }
    })
    return new Blob(chunks)
  } finally {
    level.current=0
    stream.getTracks().forEach(t=>t.stop())
    if(context)await context.close()
  }
}

export async function readScreen(signal){
  const stream=await navigator.mediaDevices.getDisplayMedia({video:true,audio:false})
  const video=document.createElement('video')
  const stop=()=>stream.getTracks().forEach(t=>t.stop())
  signal.addEventListener('abort',stop,{once:true})
  let timer
  try{
    signal.throwIfAborted()
    video.srcObject=stream
    video.muted=true
    await video.play()
    await new Promise((resolve,reject)=>{
      timer=setTimeout(()=>reject(new Error('No frame received. Select a different window.')),5000)
      video.requestVideoFrameCallback(resolve)
    })
    signal.throwIfAborted()
    const canvas=document.createElement('canvas')
    for(let size=2200;size>=800;size-=350){
      const scale=Math.min(1,size/Math.max(video.videoWidth,video.videoHeight))
      canvas.width=video.videoWidth*scale;canvas.height=video.videoHeight*scale
      canvas.getContext('2d').drawImage(video,0,0,canvas.width,canvas.height)
      const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/png'))
      if(blob&&blob.size<=2900000)return blob
    }
    throw new Error('Try a smaller window.')
  }finally{
    clearTimeout(timer)
    stop()
    signal.removeEventListener('abort',stop)
    video.srcObject=null
  }
}

export function readCommand(text, routines) {
  const cmd=text.trim().replace(/[.!?]+$/,'').toLowerCase().replace(/^please /,'')
  const simple={'time':'Time','what time is it':'Time','what is the time':'Time','மணி என்ன':'Time',
    'daily briefing':'Daily briefing','morning briefing':'Daily briefing','system report':'System report',
    'system status':'System report','system health':'System report','volume up':'Volume up','volume down':'Volume down',
    'mute':'Toggle mute','toggle mute':'Toggle mute','play or pause':'Play or pause','next track':'Next track'}
  if(simple[cmd] && typeof simple[cmd]==='string')return [simple[cmd]]
  const routine=routines.find(r=>'run '+r.title.toLowerCase()===cmd)
  if(routine?.steps.length)return routine.steps
  const commands=cmd.split(/(?: and then | and | then |, )/)
  const actions=commands.map(c=>['Calculator','Notepad','Paint','OpenCode'].find(name=>
    ['open ','launch ','start '].some(verb=>verb+name.toLowerCase()===c)))
  return actions.every(Boolean)?actions:null
}
