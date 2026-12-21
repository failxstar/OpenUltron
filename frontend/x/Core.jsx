import React,{useRef,useEffect} from 'react'
import {NeuralOrb} from '../src/lib/neuralOrb'
import {OrbParams} from '../src/lib/orbStates'
import {makeMesh,drawSphere} from '../src/lib/neuralSphere'

export default function Core({phase,level,color,eco,avatar}){
  const host=useRef(null),live=useRef({})
  live.current={phase,color,eco}
  useEffect(()=>{
    const container=host.current
    let canvas=document.createElement('canvas')
    container.append(canvas)
    canvas.width=canvas.height=eco?400:780
    let alive=true,face
    const orb=eco||avatar?null:NeuralOrb.create(canvas,62000)
    if(!orb){canvas.remove();canvas=document.createElement('canvas');canvas.width=canvas.height=580;container.append(canvas)}
    const g=!orb&&canvas.getContext('2d'),mesh=g&&makeMesh(480,140)
    const row=new OrbParams(),reduce=matchMedia('(prefers-reduced-motion: reduce)')
    let frame,last=0,started=0,previous='',previousColor=''
    if(avatar&&!eco)import('./sentinel.generated.js').then(({makeSentinel})=>{
      if(!alive)return
      const target=document.createElement('canvas')
      target.width=target.height=560
      face=makeSentinel(target)
      canvas.replaceWith(target);canvas=target;previous=''
    }).catch(()=>console.warn('Avatar unavailable. Using local sphere.'))
    function draw(now){
      frame=requestAnimationFrame(draw)
      if(document.hidden)return
      const {phase:p,color:c}=live.current
      const changed=previous!==p||previousColor!==c
      if(!changed&&(reduce.matches||now-last<(eco?80:p==='idle'?42:32)))return
      if(changed){started=now;previous=p;previousColor=c}
      const dt=Math.min(.1,(now-last)/1000),age=(now-started)/1000
      last=now
      if(face)face.draw(({listen:'listening',speak:'speaking',normal:'thinking',tool:'thinking'})[p]||'idle',dt)
      else if(orb)orb.render({t:now/1000,dt,params:row.step(p,dt),stateAge:age,
        amp:p==='speak'?.5+.3*Math.sin(now/80):0,listen:level.current,
        sinceWake:p==='listen'?age:Infinity,sinceDone:p==='success'?age:Infinity,accent:c})
      else{
        g.clearRect(0,0,580,580)
        drawSphere(g,mesh,290,139,now,p==='idle'?0:Math.max(level.current,.4),c)
      }
    }
    draw(performance.now())
    return ()=>{alive=false;cancelAnimationFrame(frame);orb?.dispose();face?.dispose();canvas.remove()}
  },[eco,level,avatar])
  return <div className={'core '+(avatar&&!eco?'avatar':'')} aria-hidden="true">
    <div ref={host} className="glow"/>
    <svg viewBox="0 0 400 400" fill="none" stroke="currentColor">
      <circle cx="200" cy="200" r="185" opacity=".2" strokeDasharray="126 30 40 16 27 59"/>
      <circle cx="200" cy="200" r="169" strokeWidth="3" opacity=".26" strokeDasharray=".9 5"/>
      <circle cx="200" cy="200" r="159" opacity=".35" strokeDasharray="45 205" transform="rotate(-8 200 200)"/>
      {[0,90,180,270].map(n=><g key={n} transform={`rotate(${n} 200 200)`}><path d="M200 4v7M200 24v6"/><circle cx="200" cy="15" r="1.6" fill="currentColor"/></g>)}
    </svg>
  </div>
}
