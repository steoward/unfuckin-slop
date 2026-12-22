const coffees=[
 ['إثيوبيا · قوجي','ياسمين، خوخ، عسل',64,100],
 ['البرازيل · سيرادو','شوكولاتة، بندق، كراميل',48,50],
 ['كولومبيا · هويلا','كرز، توت أحمر، سكر بني',56,0]
]
const roasts=['فاتح','متوسط','داكن']
const taste=[['ياسمين، خوخ، عسل','كراميل، بندق، قشر البرتقال','كاكاو، دبس، توابل'],['لوز، تفاح، عسل','شوكولاتة، بندق، كراميل','كاكاو، جوز، سكر محروق'],['توت، كركديه، عنب','كرز، توت أحمر، سكر بني','شوكولاتة داكنة، تين، قرفة']]
const origins=['Guji, Ethiopia','Cerrado, Brazil','Huila, Colombia']
let current=0,level=1
const grinds=['حبوب كاملة','إسبريسو','تقطير','فرنش برس']
const $=s=>document.querySelector(s), modal=$('dialog'), panel=$('#panel')
let cart={}
try{cart=JSON.parse(localStorage.getItem('sahwa-v6'))||{}}catch{}
function save(){
 $('#count').textContent=Object.values(cart).reduce((a,b)=>a+b,0)
 try{localStorage.setItem('sahwa-v6',JSON.stringify(cart))}catch{}
}
save()
const photo=i=>'<span class="photo" style="--pos:'+coffees[i][3]+'%"></span>'
$('#list').innerHTML=coffees.map(([name,notes,price],i)=>`<button class="product" data-product="${i}">${photo(i)}<span class="row"><strong>${name}</strong>${price} ر.س</span>${notes}</button>`).join('')
function show(title,content){
 $('#title').textContent=title
 panel.innerHTML=content
 if(!modal.open)modal.showModal()
 modal.scrollTop=0
}
function product(i,levelOverride=level){
 let [name,notes,price]=coffees[i]
 show(name,`${photo(i)}<p><span id="flavour">${taste[i][levelOverride]}</span> · ٢٥٠ غرام</p><label>درجة التحميص<select id="roastChoice">${roasts.map((r,j)=>`<option ${j===levelOverride?"selected":""}>${r}</option>`).join("")}</select></label><label>الطحنة<select id="grind">${grinds.map(g=>'<option>'+g+'</option>').join('')}</select></label><button class="cta" data-add="${i}">أضف إلى السلة <span>${price} ر.س</span></button>`)
 $('#roastChoice').onchange=e=>$('#flavour').textContent=taste[i][e.target.selectedIndex]
}
function basket(){
 let total=0,html=''
 for(const [key,n] of Object.entries(cart)){
  const [i,g,r]=key.split('-'),[name,,price]=coffees[i]
  total+=price*n
  html+=`<div class="row"><strong>${name}</strong>${price*n} ر.س</div><div class="row">${grinds[g]} · ${roasts[r]}<div class="qty"><button aria-label="زيادة" data-inc="${key}">+</button>${n}<button aria-label="إنقاص" data-dec="${key}">−</button></div></div><hr>`
 }
 show('سلّتك',total?html+`<p>الإجمالي ${total} ر.س</p><button class="cta" data-action="finish">تأكيد الطلب التجريبي</button><p>هذه تجربة فقط، دون دفع أو شحن.</p>`:'<p>سلّتك فارغة</p><a class="cta" href="#shop">تسوّق المحاصيل</a>')
}
const actions={
 cart:basket,close:()=>modal.close(),
 finish(){cart={};save();show('شكرًا لك','<p>اكتملت التجربة. لم يُرسل طلب فعلي.</p><a class="cta" href="#shop">العودة للمحاصيل</a>')},
 story(){show('حكايتنا','<p>بدأت صَحوة في الرياض بسؤال نطرحه كل صباح. كيف نحافظ على نكهة الثمرة بعد التحميص؟</p><p>نجرّب دفعات صغيرة ونتذوّق كل واحدة، حتى نجد الدرجة التي تُظهر حلاوة البنّ من دون أن تطغى على نكهته.</p><a class="cta" href="#shop">اكتشف محاصيلنا</a>')},
 brew(){show('دليل التحضير','<h3>التقطير اليدوي</h3><p>استخدم ١٥ غرامًا من البن متوسط الطحن و٢٥٠ مل من الماء عند ٩٣ درجة. ابدأ بصبّ ٤٥ مل وانتظر ٣٠ ثانية، ثم أضف الباقي على دفعتين خلال دقيقتين.</p><h3>الإسبريسو</h3><p>ابدأ بـ ١٨ غرامًا من البن المطحون ناعمًا، واستخلص ٣٦ غرامًا في ٢٥ إلى ٣٠ ثانية. إذا سالت القهوة سريعًا، جرّب طحنة أنعم.</p><a class="cta" href="#shop">اختر البنّ</a>')},
 menu(){show('القائمة',$('nav').innerHTML);panel.querySelectorAll('*').forEach(el=>el.className='entry')},
 find(){
 show('ابحث عن قهوتك','<input type="search" aria-label="البحث" placeholder="اسم البلد أو النكهة"><div id="results"></div>')
 let input=$('#panel input')
 const norm=value=>value.replace(/[أإآ]/g,'ا').replace(/[ً-ْ]/g,'').trim()
 input.oninput=()=>{
  const q=norm(input.value)
  $('#results').innerHTML=coffees.map(([name],i)=>{
   const matched=norm(name).includes(q)?level:taste[i].findIndex(text=>norm(text).includes(q))
   if(matched===-1)return ''
   return `<button class="entry" data-product="${i}" data-level="${matched}">${name} · ${roasts[matched]}<br>${taste[i][matched]}</button>`
  }).join('')||'لم نجد محصولًا مطابقًا.'
 }
 input.oninput();input.focus()
 }
}
document.onclick=e=>{
 const el=e.target.closest('button,a')
 if(!el){if(e.target===modal&&e.clientX>modal.offsetWidth)modal.close();return}
 if(el.tagName==='A')modal.close()
 const {action,product:id,add,inc,dec}=el.dataset
 if(action)actions[action]()
 if(id!==undefined)product(id,el.dataset.level===undefined?level:Number(el.dataset.level))
 if(add!==undefined||inc||dec){
 const key=inc||dec||add+'-'+$('#grind').selectedIndex+'-'+$('#roastChoice').selectedIndex
 cart[key]=(cart[key]||0)+(dec?-1:1)
 if(!cart[key])delete cart[key]
 save();basket()
 }
}


const slider=$('#roast')
function refresh(){
 const x=Number(slider.value)
 const fallback=document.querySelector(".fallback .photo")
 if(fallback)fallback.style.setProperty('--pos',coffees[current][3]+'%')
 level=x<33?0:x<67?1:2
 const [country,name]=coffees[current][0].split(' · ')
 $('#name').textContent=name
 $('#place').textContent=country
 $('#caption').textContent=origins[current]
 $('#number').textContent='0'+(current+1)+' / 03'
 $('.print img').style.transform='translateX('+(current*100/3)+'%)'
 $('#buy').dataset.product=$('.print').dataset.product=current
 $('#price').textContent=coffees[current][2]+' ر.س'
 $('#notes').textContent=taste[current][level]
 $('#degree').textContent=roasts[level]
 $('#temp').textContent=Math.round(180+x*.58)+'°C'
 slider.setAttribute('aria-valuetext',roasts[level])
 slider.style.setProperty('--amount',x+'%')
}
slider.oninput=refresh
document.querySelectorAll('[data-step]').forEach(el=>el.onclick=()=>{
 current=(current+Number(el.dataset.step)+3)%3
 refresh()
})
document.querySelectorAll('[data-roast]').forEach(el=>el.onclick=()=>{
 slider.value=el.dataset.roast
 slider.dispatchEvent(new Event('input'))
})
for(let i=0;i<32;i++){
 const dot=document.createElement('i')
 dot.style.cssText='left:'+(25+Math.random()*50)+'%;top:'+(28+Math.random()*46)+'%;animation-delay:-'+Math.random()*9+'s;animation-duration:'+(5+Math.random()*6)+'s'
 $('#dust').append(dot)
}
refresh()





