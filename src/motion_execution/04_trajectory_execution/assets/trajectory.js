(() => {
  const $ = id=>document.getElementById(id);
  const {sample,scenarios}=window.trajectoryModel;
  const {render,palettes}=window.trajectoryScene;
  const chapters={
    curve:{heading:"两端给哪些字段？",slow:100,fields:[
      ["连续参考","沿曲线任意取值。绿色实心点标出白线处的理论参考，未必恰逢控制器更新。"],
      ["20 ms 采样","空心圆标出假设的 50 Hz 采样，较大的圆是最近一次更新。位置接口只写目标角。"],
      ["速度上限","红虚线为示例上限 0.90 rad/s。五次曲线会越线，但每个空心圆都在限制内。"]
    ]},
    stretch:{heading:"时间拉长几倍？",slow:20,fields:[
      ["首段曲线","取第六轴加速度的绝对值。面板保留方向，负号表示有符号角速度在减小。"],
      ["加速度上限","原始轨迹和三轮检查共用 0.5°/s² 的上限。峰值越线就无法通过。"],
      ["峰值位置","金色圆环标出段内最大绝对加速度。时间拉长后，它在横轴上的比例保持不变。"]
    ]},
    result:{heading:"换一组反馈",slow:100,fields:[
      ["期望与误差","上图实心点是当轮期望角，下图是当轮期望与反馈之差的绝对值。连线仅帮助读趋势。"],
      ["反馈","金色圆环是用于计算的假设反馈。白线在两轮之间时，面板保留上一轮的判断。"],
      ["有效容差","100 ms 之前检查路径容差 0.003 rad，到达末点时间后检查终点容差 0.001 rad。"]
    ]}
  };
  let chapter,state,toTime,last,frame,playing=false;
  const reduced=matchMedia("(prefers-reduced-motion: reduce)");
  function pause() {
    playing=false;
    cancelAnimationFrame(frame);
    $("play").textContent="播放";
  }
  function draw(t) {
    state=sample(chapter,t,$("scenario").value);
    const s=state;
    $("seek").value=s.t/s.end*$("seek").max;
    $("time").textContent=s.t.toFixed(chapter==="stretch"?3:1)+" ms";
    $("seek").setAttribute("aria-valuetext",$("time").textContent);
    if ($("phase").textContent!==s.phase) $("phase").textContent=s.phase;
    $("title").textContent=s.note[0];
    $("explain").textContent=s.note[1];
    $("metrics").innerHTML=s.metrics.map(([k,v])=>`<div><span>${k}</span><b>${v}</b></div>`).join("");
    $("next").disabled=s.t===s.end;
    toTime=render($("chart"),s);
    if (s.t===s.end) pause();
  }
  function tick(now) {
    if (!playing) return;
    const elapsed=Math.max(0,now-last);
    // 减少动画模式降低刷新频率，保留演示时间与轨迹时间的换算。
    if (!reduced.matches || elapsed>=200) {
      last=now;
      draw(state.t+elapsed*Number($("speed").value)/chapters[chapter].slow);
    }
    if (playing) frame=requestAnimationFrame(tick);
  }
  function toggle() {
    if (playing) return pause();
    if (state.t===state.end) draw(0);
    playing=true;
    last=performance.now();
    $("play").textContent="暂停";
    frame=requestAnimationFrame(tick);
  }
  function seek(t) { pause(); draw(t); }
  function step(direction) {
    const {steps,t,end}=state;
    seek(direction>0 ? steps.find(v=>v>t) ?? end : steps.findLast(v=>v<t) ?? 0);
  }
  function openChapter() {
    const key=location.hash.slice(1);
    chapter=Object.hasOwn(chapters,key)?key:"curve";
    for (const id of Object.keys(chapters)) $(id).setAttribute("aria-pressed",id===chapter);
    const {heading,slow,fields}=chapters[chapter];
    $("phase").setAttribute("aria-live",chapter==="stretch"?"off":"polite");
    $("heading").textContent=heading;
    $("scenario").replaceChildren(...Object.entries(scenarios[chapter]).map(([k,v])=>new Option(v,k)));
    $("scale").textContent=`1× 慢放 ${slow} 倍，演示 1 秒对应 ${1000/slow} ms`;
    $("legend").replaceChildren(...fields.map(([name,info],i)=>{
      const button=document.createElement("button");
      button.style.color=palettes[chapter][i];
      button.textContent=name;
      button.onclick=()=>{
        for (const item of $("legend").children) item.setAttribute("aria-pressed",item===button);
        $("detail").textContent=info;
      };
      return button;
    }));
    $("legend").firstChild.click();
    seek(0);
  }
  for (const key of Object.keys(chapters)) {
    $(key).onclick=()=>{
      history.replaceState(null,"","#"+key);
      openChapter();
    };
  }
  window.addEventListener("hashchange",openChapter);
  $("scenario").onchange=()=>{
    if (chapter!=="stretch") return seek(state.t);
    const index=state.steps.indexOf(state.t);
    const {steps,end}=sample(chapter,0,$("scenario").value);
    seek(index<0 ? state.t/state.end*end : steps[index]);
  };
  $("play").onclick=toggle;
  $("replay").onclick=()=>{seek(0);toggle();};
  $("next").onclick=()=>step(1);
  $("seek").oninput=()=>seek(Number($("seek").value)/$("seek").max*state.end);
  $("chart").onclick=e=>seek(toTime(e.clientX-$("chart").getBoundingClientRect().left));
  window.addEventListener("resize",()=>draw(state.t));
  document.addEventListener("visibilitychange",()=>{if(document.hidden) pause();});
  document.addEventListener("keydown",e=>{
    if (e.altKey || e.ctrlKey || e.metaKey || e.target.closest("select,input,summary,a")) return;
    if (e.code==="Space" && !e.target.closest("button")) {e.preventDefault();toggle();}
    if (["ArrowLeft","ArrowRight"].includes(e.key)) {e.preventDefault();step(e.key==="ArrowRight"?1:-1);}
  });
  openChapter();
})();
