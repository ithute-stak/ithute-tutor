'use strict';
const $=id=>document.getElementById(id), api='/api/market-research/';
let reference=null;
const choices={
mode:[['online','Online'],['physical','In person'],['hybrid','Both']],
budget:[['under200','Below M200'],['200-399','M200–399'],['400-599','M400–599'],['600-999','M600–999'],['1000+','M1000 or more'],['unsure','Not sure']],
schedule:[['weekday','Weekdays'],['evening','Evenings'],['weekend','Weekends'],['flexible','Flexible']],
device:[['computer','Computer'],['phone','Phone'],['none','None']],
internet:[['reliable','Reliable'],['limited','Limited'],['none','None']],
readiness:[['ready','Ready now'],['later','Later'],['exploring','Exploring']]
};
function fill(id,items){const el=$(id);el.replaceChildren(new Option('Choose an option',''));for(const item of items){const [v,l]=Array.isArray(item)?item:[item,item];el.add(new Option(l,v));}}
async function request(path,body){const response=await fetch(api+path,{method:body?'POST':'GET',headers:body?{'Content-Type':'application/json'}:{},body:body?JSON.stringify(body):undefined,cache:'no-store'});if(!response.ok){if(response.status===429)throw Error('Too many requests. Please try again later.');if(response.status===422)throw Error('Please check your answers and try again.');if(response.status===409)throw Error('Contact details have already been registered.');throw Error('The service could not complete your request.');}return response.json();}
function modeChanged(){const online=$('mode').value==='online';$('campus-wrap').hidden=online;$('campus').required=!online;if(online)$('campus').value='';}
async function load(){ $('retry').hidden=true;try{const data=await request('options');fill('district',data.districts);fill('campus',data.campuses.filter(x=>x!=='Not applicable'));for(const [key,values] of Object.entries(choices))fill(key,values);for(const old of $('courses').querySelectorAll('label'))old.remove();for(const course of data.courses){const label=document.createElement('label'),input=document.createElement('input');input.type='checkbox';input.name='courses';input.value=course;label.append(input,document.createTextNode(course));$('courses').append(label);}$('loading').hidden=true;$('survey').hidden=false;modeChanged();}catch(e){$('loading').firstChild.textContent='Unable to load survey options. Check your connection. ';$('retry').hidden=false;}}
$('retry').addEventListener('click',load);$('mode').addEventListener('change',modeChanged);
$('survey').addEventListener('submit',async e=>{e.preventDefault();const f=new FormData(e.currentTarget),courses=f.getAll('courses');if(!courses.length){$('status').textContent='Select at least one course.';return;}const payload=Object.fromEntries(f);payload.courses=courses;payload.consent=true;if(payload.mode==='online')payload.campus='Not applicable';$('submit').disabled=true;$('status').textContent='Submitting…';try{const result=await request('responses',payload);reference=result.reference;if(!reference)throw Error('No survey reference received.');$('reference').textContent='Reference: '+reference;$('survey').hidden=true;$('done').hidden=false;window.scrollTo(0,0);}catch(err){$('status').textContent=err.message+' If the connection was interrupted, the response may already have been saved.';}finally{$('submit').disabled=false;}});
$('contact').addEventListener('submit',async e=>{e.preventDefault();if(!reference)return;const f=new FormData(e.currentTarget);$('contact-submit').disabled=true;$('contact-status').textContent='Registering…';try{await request('contacts',{response_id:reference,full_name:f.get('full_name'),phone:f.get('phone'),adult:true,consent:true});$('contact').hidden=true;$('registered').hidden=false;}catch(err){$('contact-status').textContent=err.message;}finally{$('contact-submit').disabled=false;}});
load();
