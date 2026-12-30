import React from 'react';
import {AbsoluteFill, Sequence, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';

const mint = '#9bf4d6', ink = '#161935', lilac = '#c3baff';
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'};
const row = {display:'flex', alignItems:'center', gap:22};
const mono = {fontFamily:'Menlo, Consolas, monospace', fontSize:26, letterSpacing:2};
const label = {fontSize:39, fontWeight:600, letterSpacing:-1};
const sheet = {background:'#f9f9ff', color:ink, borderRadius:38, padding:42,
  boxShadow:'0 24px 55px #090d3345', marginTop:56};
const pill = {background:mint, color:ink, padding:'16px 26px', borderRadius:18, ...label};
const progress = (f, a, b) => interpolate(f,[a,b],[0,1],clamp);

const Plane = ({size=74}) => <svg width={size} height={size} viewBox="0 0 140 140">
  <path fill="#fff" d="M4 50L132 7 88 125 61 77Z"/>
  <path fill={mint} d="M132 7L61 77 51 111 42 66Z"/>
  <path fill="#6b66f2" d="M51 111L61 77 70 93Z"/>
</svg>;

function Rise({delay=0, children, style={}}) {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const p = spring({frame:frame-delay, fps, config:{damping:19, stiffness:150}});
  return <div style={{...style, opacity:progress(frame,delay,delay+9),
    transform:'translateY(' + (1-p)*70 + 'px)'}}>{children}</div>;
}

function Headline({first,second}) {
  return <div style={{fontSize:92,letterSpacing:-5,lineHeight:1.01,fontWeight:750}}>
    <Rise>{first}</Rise><Rise delay={4} style={{color:mint}}>{second}</Rise>
  </div>;
}

function Openings() {
  const frame = useCurrentFrame();
  const jobs = [['N','Northstar','Software intern'],['C','Cobalt','Data analyst'],['A','Arcade','ML engineer']];
  return <>
    <Headline first="Find new roles" second="every 6 hours."/>
    <div style={{marginTop:50}}>
      {jobs.map(([icon,company,title],i) => {
        const highlight = i === 0 && frame >= 56;
        return <Rise key={company} delay={13+i*7} style={{...row, borderRadius:26,
          background:highlight?mint:'#ffffff12',border:'2px solid #ffffff30',
          padding:24,marginBottom:16,color:highlight?ink:'white'}}>
          <div style={{...label,display:'grid',placeItems:'center',width:74,height:74,borderRadius:19,
            background:[lilac,'#fac677',mint][i],color:ink}}>{icon}</div>
          <div style={{...label,fontSize:42}}>{title}</div>
          <div style={{marginLeft:'auto',fontSize:35}}>{company}</div>
        </Rise>;
      })}
    </div>
    <Rise delay={42} style={{...mono,marginTop:34,color:lilac}}>SCHEDULED SEARCH &nbsp; / &nbsp; SAMPLE JOBS</Rise>
  </>;
}

function Contacts() {
  const frame = useCurrentFrame();
  const checked = progress(frame,48,66);
  return <>
    <Headline first="Find a contact." second="Check the email."/>
    <Rise delay={8} style={sheet}>
      <div style={{...mono,color:'#5745ba'}}>NORTHSTAR &nbsp; / &nbsp; SOFTWARE INTERN</div>
      <div style={{...row,margin:'38px 0'}}>
        <div style={{...label,background:lilac,borderRadius:'50%',width:106,height:106,display:'grid',placeItems:'center'}}>JL</div>
        <div><div style={{fontSize:51,fontWeight:700,letterSpacing:-2}}>Jules Lee</div>
          <div style={{fontSize:37,color:'#555877'}}>Recruiter</div></div>
      </div>
      <div style={{fontSize:44,letterSpacing:-1}}>jules@northstar.example</div>
      <div style={{margin:'28px 0',height:8,background:'#e8e6f9',borderRadius:5}}>
        <div style={{width:progress(frame,16,54)*100+'%',background:'#6356dd',height:8,borderRadius:5}}/>
      </div>
      <div style={{...row,justifyContent:'space-between',fontSize:36}}>
        <span>Apollo → Hunter</span>
        <div style={{...pill,...row,fontSize:34,background:checked?mint:'#ecebff'}}>
          {checked>0 && <svg width="38" height="38"><path d="M3 18L14 30L35 6" stroke={ink} fill="none" strokeWidth="5" pathLength="1" strokeDasharray="1" strokeDashoffset={1-checked}/></svg>}
          {checked?'Valid':'Checking…'}
        </div>
      </div>
    </Rise>
  </>;
}

function Review() {
  const frame = useCurrentFrame();
  const text = 'Hi Jules, I built a search tool for my campus library. Could I share a demo?';
  return <>
    <Headline first="Start with your CV." second="Edit the draft."/>
    <Rise delay={8} style={sheet}>
      <div style={{...mono,color:'#5745ba'}}>REVIEW QUEUE &nbsp; / &nbsp; 01</div>
      <div style={{...label,fontSize:44,margin:'27px 0',borderBottom:'2px solid #ddddee',paddingBottom:24}}>Software internship at Northstar</div>
      <div style={{height:180,fontSize:41,lineHeight:1.3}}>
        {text.slice(0,Math.floor(text.length * progress(frame,17,70)))}
        <span style={{opacity:frame<76?1:0,color:'#5643de'}}>|</span>
      </div>
      <div style={{...row,justifyContent:'space-between'}}>
        <span style={{fontSize:34,color:'#595e77'}}>CV attached</span>
        <div style={{...pill,background:frame>93?mint:lilac,transform:'scale('+
          interpolate(frame,[87,91,95,102],[1,.92,1.05,1],clamp)+')'}}>{frame>93?'Approved':'Approve'}</div>
      </div>
    </Rise>
  </>;
}

function Confirm() {
  return <>
    <Headline first="You confirm" second="every batch."/>
    <Rise delay={8} style={sheet}>
      <div style={{...label,fontSize:48}}>Send 4 approved emails?</div>
      <div style={{marginTop:14,fontSize:36,color:'#595e77'}}>Two Gmail accounts will take turns.</div>
      {['Personal','University'].map((name,i)=><Rise key={name} delay={20+i*7}
        style={{...row,marginTop:34,...label}}>{name}
        <div style={{...row,marginLeft:'auto',gap:12}}>{[i+1,i+3].map(n =>
          <Rise key={n} delay={29+n*9} style={{...pill,fontSize:32,background:i?lilac:mint}}>0{n}</Rise>)}</div>
      </Rise>)}
      <div style={{...row,marginTop:45,justifyContent:'flex-end',gap:36}}>
        <span style={{fontSize:36}}>Cancel</span><div style={{...pill,background:ink,color:'white'}}>Confirm send</div>
      </div>
    </Rise>
  </>;
}

function End() {
  const frame = useCurrentFrame();
  const t = progress(frame,0,54);
  const x = 510+390*Math.cos(Math.PI*(1-t)), y = 675-400*t-98*Math.sin(t*2*Math.PI);
  return <>
    <svg width="1080" height="1080" style={{position:'absolute',inset:0}}>
      <path d={Array.from({length:101},(_,i)=>{
        const u=t*i/100;
        return (i?'L':'M')+(510+390*Math.cos(Math.PI*(1-u)))+' '+(675-400*u-98*Math.sin(u*2*Math.PI));
      }).join(' ')} fill="none" stroke={mint} strokeWidth="5" strokeDasharray="12 15" opacity={1-progress(frame,36,64)}/>
    </svg>
    <div style={{position:'absolute',left:x-100,top:y-100,transform:'rotate('+(-20+22*Math.sin(2*Math.PI*t))+'deg)'}}><Plane size={200}/></div>
    <Rise delay={26} style={{marginTop:240,fontSize:102,letterSpacing:-6,fontWeight:750}}>CareerCompanion</Rise>
    <Rise delay={35} style={{marginTop:20,color:mint,fontSize:52,letterSpacing:-2}}>Open source for macOS and Windows</Rise>
    <Rise delay={46} style={{marginTop:72,...mono}}>PYTHON &nbsp; / &nbsp; FASTAPI &nbsp; / &nbsp; MIT LICENSE</Rise>
  </>;
}

function Scene({length, children, last=false}) {
  const frame=useCurrentFrame();
  const fade=last?0:progress(frame,length-10,length);
  return <AbsoluteFill style={{padding:'220px 90px 0',opacity:1-fade,
    transform:'translateY('+(-60*fade*fade)+'px)'}}>{children}</AbsoluteFill>;
}

export function Launch() {
  const frame = useCurrentFrame();
  return <AbsoluteFill style={{fontFamily:'Arial, sans-serif',color:'white',overflow:'hidden',
    background:'radial-gradient(ellipse at '+(80+20*Math.sin(frame/80))+'% 105%,#6e5be7 0%,transparent 64%),linear-gradient(125deg,#131638,#312779)'}}>
    <AbsoluteFill style={{opacity:.22,backgroundImage:'radial-gradient(#b5b8ff 1.6px,transparent 1.7px)',
      backgroundSize:'30px 30px',backgroundPosition:frame/6+'px 0'}}/>
    <div style={{...row,position:'absolute',left:90,top:92,fontSize:38,fontWeight:700,letterSpacing:-1.5,opacity:1-progress(frame,424,452)}}>
      <Plane size={64}/>CareerCompanion
    </div>
    <Sequence from={0} durationInFrames={100}><Scene length={100}><Openings/></Scene></Sequence>
    <Sequence from={100} durationInFrames={110}><Scene length={110}><Contacts/></Scene></Sequence>
    <Sequence from={210} durationInFrames={125}><Scene length={125}><Review/></Scene></Sequence>
    <Sequence from={335} durationInFrames={115}><Scene length={115}><Confirm/></Scene></Sequence>
    <Sequence from={450} durationInFrames={90}><Scene length={90} last><End/></Scene></Sequence>
    <div style={{position:'absolute',left:90,bottom:75,height:5,width:900,background:'#ffffff29'}}>
      <div style={{height:'100%',background:mint,width:100*frame/539+'%'}}/>
    </div>
  </AbsoluteFill>;
}
