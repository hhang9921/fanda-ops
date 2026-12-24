const {chromium}=require('playwright-core'),{pathToFileURL}=require('url'),pages=require('./pages.json');
(async()=>{let b=await chromium.launch({channel:'chrome'}),p=await b.newPage({viewport:{width:1440,height:900}})
await p.goto(pathToFileURL(process.cwd()+'/screens.html').href)
for(let [i,[t]] of pages.entries()){
 await p.evaluate(i=>{location.hash=i;onhashchange()},i+1)
 let a=await p.evaluate(()=>[document.body.scrollWidth,document.body.scrollHeight,...[...document.querySelectorAll('.shell>.grow,.shell>aside,.tools')].filter(x=>x.scrollHeight>x.clientHeight+1||x.scrollWidth>x.clientWidth+1).map(x=>[x.className,x.scrollWidth-x.clientWidth,x.scrollHeight-x.clientHeight])])
 if(a.length>2||a[0]>1440||a[1]>900)console.log(i+1,t,a)
 await p.screenshot({path:'../页面图/'+String(i+1).padStart(2,'0')+'-'+t+'.png'})
}await b.close()})()
