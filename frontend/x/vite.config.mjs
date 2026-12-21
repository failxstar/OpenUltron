import {defineConfig} from 'vite'
import react from '@vitejs/plugin-react'
import {readFileSync} from 'node:fs'
import {createHash} from 'node:crypto'

// Adapt the pinned upstream procedural shader and geometry only. The original
// HTML also includes an external import map, head scan and messaging bridge.
function localSentinel(){
  return {
    name:'ultron-x-offline-avatar',
    load(id){
      if(!id.endsWith('/x/sentinel.generated.js'))return null
      const html=readFileSync(new URL('../public/sentinel/index.html',import.meta.url),'utf8').replaceAll('\r\n','\n')
      if(createHash('sha256').update(html).digest('hex')!=='89b22ff5e2e89601b2e6d59498a2a801db53102c8e34d14bb78bfcfdb6187b11')
        throw Error('Review upstream Sentinel changes before rebuilding.')
      const block=(start,end)=>html.slice(html.indexOf(start),html.indexOf(end,html.indexOf(start)))
      const imports=block("import * as THREE","// -------").replace(/^import .*GLTFLoader.*$/m,'')
      const render=block('function mulberry32','const LPS =').replace("const canvas = document.getElementById('c');",'')
      const scene=block('rnd = mulberry32(5);\ndustLayer(1700','const OK_PARENT')
      const code=imports+'\nexport function makeSentinel(canvas){\n'+render+scene+`
        setBust([buildHead(), buildNeck(), buildTorso()]);
        st.bust = 'procedural';
        renderer.setSize(canvas.width,canvas.height,false);
        composer.setSize(canvas.width,canvas.height);
        camera.aspect = canvas.width / canvas.height;
        camera.updateProjectionMatrix();
        U.uPx.value = canvas.height / 1080 * 2.41;
        let mode='';
        return {
          draw(next,dt){
            if(next!==mode){setState(next,'api');mode=next}
            clock.t+=dt; U.uTime.value=clock.t;update(dt);composer.render();
          },
          dispose(){
            scene.traverse(o=>{o.geometry?.dispose();o.material?.dispose()})
            scene.background?.dispose();bloom.dispose();composer.dispose();renderer.dispose()
          }
        }
      }`
      if(/https?:|loadAsync\(|fetch\(|postMessage\(/.test(code)||!scene)throw Error('Unexpected Sentinel dependency')
      return code
    }
  }
}
export default defineConfig({
  root: import.meta.dirname,
  publicDir: false,
  plugins: [react(),localSentinel()],
  build: {outDir: 'dist', sourcemap: false, assetsInlineLimit: 0}
})
