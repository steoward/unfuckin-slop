import * as T from './three.module.js'
const el=document.querySelector('#bean'), range=document.querySelector('#roast')
const reduced=matchMedia('(prefers-reduced-motion: reduce)')
el.style.touchAction='pan-y'
const renderer=new T.WebGLRenderer({canvas:el,antialias:true,alpha:true})
renderer.setPixelRatio(Math.min(devicePixelRatio,1.6))
const scene=new T.Scene(),camera=new T.PerspectiveCamera(34,1,.1,30)
camera.position.z=5.5
const geometry=new T.SphereGeometry(1,200,160)
const p=geometry.attributes.position, colors=[]
const clamp=x=>Math.max(0,Math.min(1,x))
for(let i=0;i<p.count;i++){
 let x=p.getX(i),y=p.getY(i),z=p.getZ(i)
 const front=clamp(z*5), d=x-.073*Math.sin(y*4.65)-.014*Math.sin(y*23)-.009*Math.sin(y*51)
 const groove=Math.exp(-Math.abs(d)*24), fold=Math.exp(-Math.abs(d)*6)
 const rough=.008*Math.sin(19*y+6*x)*Math.cos(26*x-8*z)+.003*Math.sin(105*y+31*x)*Math.sin(74*x)
 let depth=z*(z>0?.62:.82)+rough-.29*groove*front-.11*fold*front
 const shade=(1-front*(.89*groove+.18*fold))*(.89+rough*6)
 colors.push(shade,shade,shade)
 p.setXYZ(i,x*.93*(1+.07*y+.03*Math.sin(4*y))+.025*y+rough*.6,y*1.29+rough,depth)
}
geometry.setAttribute('color',new T.Float32BufferAttribute(colors,3))
geometry.computeVertexNormals()
const tex=document.createElement('canvas')
tex.width=1024;tex.height=512
const g=tex.getContext('2d')
let seed=46
const rng=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/4294967296)
g.fillStyle='#888';g.fillRect(0,0,1024,512)
for(let w=16;w<=1024;w*=2){
 const n=document.createElement('canvas');n.width=w;n.height=w/2
 const ctx=n.getContext('2d'),pix=ctx.createImageData(w,w/2)
 for(let i=0;i<pix.data.length;i+=4){
  let a=rng()*255;pix.data[i]=a;pix.data[i+1]=a;pix.data[i+2]=a;pix.data[i+3]=255
 }
 ctx.putImageData(pix,0,0);g.globalAlpha=.22;g.drawImage(n,0,0,1024,512)
}
for(let i=0;i<3700;i++){
 const u=rng()*1024,v=rng()*512
 g.strokeStyle=rng()<.5?'#391909':'#eeded1'
 g.globalAlpha=.15+rng()*.26;g.lineWidth=rng()*1.4;g.beginPath();g.moveTo(u,v)
 g.quadraticCurveTo(u+3,v+2,u+rng()*5,v+1+rng()*6);g.stroke()
}
const texture=new T.CanvasTexture(tex)
const material=new T.MeshStandardMaterial({map:texture,bumpMap:texture,bumpScale:.024,vertexColors:true,roughness:.63})
const bean=new T.Mesh(geometry,material);scene.add(bean)
function light(x,y,z,color,power){
 const l=new T.DirectionalLight(color,power);l.position.set(x,y,z);scene.add(l)
}
light(-3,4,2,0xffdebf,3.4);light(3,1,-2,0xff9356,5.2);light(-1,-2,-2,0xf5845a,2.7)
scene.add(new T.HemisphereLight(0xffe6da,0x813d30,1.2))
let spin=0,drag=0,roast=+range.value/100,frame=0,visible=true
const lightRoast=new T.Color('#df9353'),mid=new T.Color('#9c4e2f'),dark=new T.Color('#48201a')
function draw(time=0){
 frame=0
 const target=+range.value/100
 roast+=(target-roast)*(reduced.matches?1:.12)
 const phase=reduced.matches?0:time*.00085
 material.color.copy(roast<.5?lightRoast:mid).lerp(roast<.5?mid:dark,roast<.5?roast*2:roast*2-1)
 material.roughness=.76-.43*roast
 bean.rotation.set(-.17+.07*Math.cos(phase),spin+.12+.18*Math.sin(phase)+(roast-.5)*1.45,-.5+.09*Math.sin(phase*.6))
 bean.position.y=.058*Math.sin(phase*1.6)
 renderer.render(scene,camera)
 if(visible&&!reduced.matches)request()
}
function request(){if(!frame)frame=requestAnimationFrame(draw)}
function resize(){let w=el.clientWidth,h=el.clientHeight;renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();request()}
new ResizeObserver(resize).observe(el)
new IntersectionObserver(([item])=>{visible=item.isIntersecting;if(visible)request()}).observe(el)
el.onpointerdown=e=>{el.setPointerCapture(e.pointerId);drag=e.clientX}
el.onpointermove=e=>{if(el.hasPointerCapture(e.pointerId)){spin+=(e.clientX-drag)*.016;drag=e.clientX;request()}}
el.onkeydown=e=>{if(['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();spin+=e.key==='ArrowRight'?.28:-.28;request()}}
el.ondblclick=()=>{spin=0;request()}
range.addEventListener('input',request);reduced.addEventListener('change',request);resize()

