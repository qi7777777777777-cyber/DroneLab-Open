import { chromium } from 'playwright-core';
import { mkdirSync, readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
mkdirSync('.test-output',{recursive:true});
const browser=await chromium.launch({channel:'chrome',headless:true,args:['--enable-unsafe-swiftshader','--disable-background-timer-throttling']});
try{
 const page=await browser.newPage({viewport:{width:1280,height:720},offline:true});
 const errors=[];
 page.on('pageerror',e=>{errors.push(e.message); console.error(e.message)});
 page.on('console',m=>{if(m.type()==='error'){errors.push(m.text());console.error(m.text().slice(0,220))}});
 page.on('request',r=>{if(/^https?:/.test(r.url()))errors.push(r.url())});
 await page.addInitScript(()=>{
    const q=[];window.requestAnimationFrame=cb=>q.push(cb);
    let time=1;
    window.advance=(n=1,delta=100)=>{while(n--){time+=delta;q.splice(0).forEach(fn=>fn(time))}}
 });
 await page.goto(new URL('index.html',import.meta.url).href);
 const step=(n=1)=>page.evaluate(n=>window.advance(n),n);
 const key=c=>page.keyboard.press(c);
 const read=id=>page.locator('#'+id).textContent();
 const click=id=>page.locator('#'+id).evaluate(b=>b.click());
 const snap=name=>page.screenshot({path:'.test-output/'+name+'.jpg',quality:87});
 await step();await snap('home');
 assert.deepEqual(errors,[]);
 await page.keyboard.down('e');await step(10);await page.keyboard.up('e');await step(10);
 console.log('height',await read('alt'));assert.ok(+await read('alt')>.75);
 await key('2');await step();await snap('fpv');
 await page.keyboard.down('w');await step(16);await page.keyboard.up('w');await step(6);
 await key('3');await step();await snap('top');
 await key('Space');await step();const t=await read('time');await step(2);assert.equal(await read('time'),t);
 await page.locator('#seek').evaluate(el=>{el.value=0;el.dispatchEvent(new Event('input'))});await step();
 assert.equal(+await read('alt'),0);await click('play');await step(8);assert.ok(+await read('alt')>0);
 await click('live');await step();assert.equal(await read('source'),'模拟实时');
 const download=page.waitForEvent('download',{timeout:5000});await click('csv');const file=await download;
 const rows=readFileSync(await file.path(),'utf8').trim().split(/\r?\n/);
 assert.ok(rows.length>70&&rows[1].startsWith('SIM_LOCAL,0.00000,0.00000,0.00000,'));
 await page.locator('#file').setInputFiles({name:'saved.csv',mimeType:'text/csv',buffer:Buffer.from(rows.join('\n'))});
 await page.waitForTimeout(100);await step(4);assert.equal(await read('source'),'文件回放');
 await click('live');await step();assert.equal(await read('time'),t);
 await page.evaluate(()=>window.dispatchEvent(new Event('blur')));await step();assert.match(await read('pause'),/继续/);
 await key('r');await key('1');await step();assert.equal(+await read('alt'),0);
 await click('help');assert.equal(await page.locator('dialog').isVisible(),true);
 await click('close');await step();
 for(const [width,height] of [[1366,768],[1024,650],[900,600],[390,844]]){
    await page.setViewportSize({width,height});await step();
    const bad=await page.evaluate(()=>[...document.querySelectorAll('.panel,aside,.timeline,header,footer,body')].filter(b=>b.scrollWidth>b.clientWidth+1||b.tagName!=='BODY'&&b.scrollHeight>b.clientHeight+2).map(b=>b.className||b.tagName));
    console.log(width,bad);assert.deepEqual(bad,[]);
 }
 assert.deepEqual(errors,[]);console.log('PASS: offline Chrome interaction, 3 cameras, replay, CSV, blur, reset, help, layout');
}finally{await browser.close()}
