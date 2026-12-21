import React,{useState,useRef,useEffect} from 'react'
import {Copy,Terminal,Download} from 'lucide-react'
import * as T from 'three'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js'

export default function Studio({skills,launch,send,notify}){
  const [prompt,write]=useState(''),[skill,pick]=useState('plan-feature')
  const [width,size]=useState(8),[paint,color]=useState('#ccac85')
  const [error,setError]=useState('')
  const host=useRef(null),model=useRef(null)
  useEffect(()=>{
    const el=host.current
    let renderer
    try{renderer=new T.WebGLRenderer({antialias:true})}
    catch{setError('WebGL 2 is unavailable. Check hardware acceleration.');return}
    el.append(renderer.domElement)
    renderer.setPixelRatio(Math.min(1.6,devicePixelRatio))
    renderer.toneMapping=T.ACESFilmicToneMapping
    const scene=new T.Scene(),camera=new T.PerspectiveCamera(37,1,.05,120)
    scene.background=new T.Color('#17232d')
    camera.position.set(10,7,14)
    const orbit=new OrbitControls(camera,renderer.domElement)
    orbit.target.set(0,1,0);orbit.maxPolarAngle=Math.PI*.49;orbit.minDistance=7;orbit.maxDistance=36;orbit.update()
    const gen=new T.PMREMGenerator(renderer),room=new RoomEnvironment(),env=gen.fromScene(room,.04)
    scene.environment=env.texture;room.dispose();gen.dispose()
    const sun=new T.DirectionalLight(0xfff2de,3);sun.position.set(5,9,7);scene.add(sun)
    const house=new T.Group();scene.add(house);model.current=house
    function box(w,h,d,x,y,z,col,transparent=false){
      const mesh=new T.Mesh(new T.BoxGeometry(w,h,d),new T.MeshStandardMaterial({color:col,roughness:transparent?.15:.65,transparent,opacity:transparent?.48:1}))
      mesh.position.set(x,y,z);house.add(mesh)
    }
    const dark='#283138',white='#ede4d3'
    box(width+2,.18,7,0,-.09,0,'#586765')
    box(width,.23,5,0,.115,0,white)
    box(width+.8,.24,5.9,0,3.05,0,white)
    box(width,.12,5,0,2.89,0,dark)
    box(width,2.6,.18,0,1.53,-2.4,paint)
    for(const side of [-1,1])box(.16,2.6,5,(width/2-.09)*side,1.53,0,paint)
    box(width*.32,2.6,4.6,-width*.34,1.53,.2,paint)
    for(let i=0;i<13;i++)box(.04,2.6,.12,-width/2+i*width*.024,1.53,2.56,dark)
    box(width*.66,2.5,.06,width*.15,1.53,2.28,'#48788b',true)
    for(let i=0;i<=4;i++)box(.07,2.6,.09,-width*.18+width*.165*i,1.53,2.34,dark)
    box(width*.68,.2,.13,width*.15,2.75,2.34,dark)
    box(2,.45,1,1,.48,0,white);box(2,.55,.25,1,.91,-.38,white)
    box(2.4,.12,.72,1,.06,2.93,paint)
    const draw=()=>renderer.render(scene,camera)
    orbit.addEventListener('change',draw)
    const resize=new ResizeObserver(()=>{
      if(!el.clientWidth)return
      camera.aspect=el.clientWidth/el.clientHeight;camera.updateProjectionMatrix()
      renderer.setSize(el.clientWidth,el.clientHeight);draw()
    })
    resize.observe(el)
    return ()=>{resize.disconnect();orbit.dispose();env.dispose();house.children.forEach(m=>{m.geometry.dispose();m.material.dispose()});renderer.dispose();renderer.domElement.remove();model.current=null}
  },[width,paint])
  async function save(){
    try{
      const {GLTFExporter}=await import('three/addons/exporters/GLTFExporter.js')
      const data=await new GLTFExporter().parseAsync(model.current,{binary:true})
      const link=document.createElement('a')
      link.href=URL.createObjectURL(new Blob([data]));link.download='ultron-x-pavilion.glb';link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),5000)
    }catch(e){notify(e.message)}
  }
  const brief=`@${skill} ${prompt.trim()}`
  return <>
    <p>Draft a coding task locally or copy a brief for OpenCode. Its provider settings apply only when you use it separately.</p>
    <div className="editor">
      <label>OpenCode skills · {skills.length}<select value={skill} onChange={e=>pick(e.target.value)}>{skills.map(s=><option key={s}>{s}</option>)}</select></label>
      <textarea rows={3} value={prompt} onChange={e=>write(e.target.value)} maxLength={4500} placeholder="Describe what to build or debug…"/>
      <div className="row">
        <button className="primary" disabled={!prompt.trim()} onClick={()=>send('Draft a plan for this development brief. Suggest tests. Do not claim execution: '+brief)}>Plan locally</button>
        <button disabled={!prompt.trim()} onClick={()=>navigator.clipboard.writeText(brief).then(()=>notify('Brief copied. Paste it in OpenCode to start.')).catch(e=>notify(e.message))}><Copy/>Copy brief</button>
        <button onClick={launch}><Terminal/>OpenCode</button>
      </div>
    </div>
    <h2>3D pavilion</h2><p>Orbit by dragging and zoom with the wheel or pinch. Dimensions are in metres.</p>
    {error?<p>{error}</p>:<div className="model" ref={host}/>}
    <div className="row">
      <label>Width {width} m <input type="range" min="5" max="11" step=".5" value={width} onChange={e=>size(Number(e.target.value))}/></label>
      <label>Finish <input type="color" value={paint} onChange={e=>color(e.target.value)}/></label>
      <button disabled={!!error} onClick={save}><Download/>Export GLB</button>
    </div>
  </>
}
