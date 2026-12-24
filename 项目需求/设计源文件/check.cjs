const {chromium}=require('playwright-core'),{pathToFileURL}=require('url'),pages=require('./pages.json');
(async()=>{let b=await chromium.launch({channel:'chrome'}),p=await b.newPage({viewport:{width:1440,height:900}})
p.on('pageerror',console.log)
await p.goto(pathToFileURL(process.cwd()+'/../页面预览.html').href)
await p.locator('aside a.on').waitFor({timeout:3000})
for(let i=1;i<=40;i++){
 await p.locator('aside a').nth(i-1).click()
 await p.waitForFunction(i=>location.hash==='#'+i,i,{timeout:2000})
 const a=await p.frames()[1].evaluate(()=>[...document.querySelectorAll('td,th,li,.btn,.badge,.field,footer')].filter(e=>{let r=e.getBoundingClientRect();return r.right>1441||r.bottom>901||e.scrollWidth>e.clientWidth+1}).map(e=>e.textContent))
 if(a.length)console.log(i,a.slice(0,4))
}
console.log('40 pages checked');await b.close()})()
