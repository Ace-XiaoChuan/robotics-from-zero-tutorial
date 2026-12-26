(() => {
  const $ = id => document.getElementById(id);
  const {sample, scenarios} = window.clockModel;
  const fields = {
    example:[
      ["墙钟等待",0,"截止时刻和轨迹查询都看墙钟。横线越长，表示距离上次更新越久。"],
      ["只改等待",1,"单调时钟决定唤醒，墙钟决定查哪一刻。竖线向下表示查询时间倒退。"],
      ["两处都改",2,"单调时钟决定唤醒。执行钟从共同原点按单调时间推进，供轨迹查询。"]
    ],
    history:[
      ["反馈序号",0,"sequence 是驱动接收反馈的序号。记录经过抽样，相邻圆点之间可能还有许多帧。"],
      ["控制计数",2,"cycles 是反馈里观察到的控制轮数。计数增加不保证这一轮的伺服指令被接受。"],
      ["周期字段",1,"period_ms 保存最近测得的控制间隔。帧时间差与墙钟差均相对首帧，和周期字段的起止事件不同。"]
    ]
  };
  let chapter, state, toTime, playing = false, frame, last;
  const example = () => chapter === "example";
  function pause() {
    playing = false;
    cancelAnimationFrame(frame);
    $("play").textContent = "播放";
  }
  function draw(t) {
    const s = state = sample($("scenario").value,t);
    $("time").textContent = s.t.toFixed(example()?1:3)+" ms";
    $("seek").value = Math.round(s.t/s.end*$("seek").max);
    $("seek").setAttribute("aria-valuetext",$("time").textContent);
    const phase = (example()?"事件 ":"抽样 ")+(s.i+1)+" / "+s.steps.length;
    if ($("phase").textContent !== phase) $("phase").textContent = phase;
    $("title").textContent = s.description[0];
    $("explain").textContent = s.description[1];
    $("metrics").innerHTML = s.metrics.map(([k,v])=>`<div><span>${k}</span><b>${v}</b></div>`).join("");
    $("next").disabled = s.t === s.end;
    toTime = window.clockScene.render($("chart"),s,example());
    if (s.t === s.end) pause();
  }
  function tick(now) {
    if (!playing) return;
    const dt = Math.max(0,now-last);
    last = now;
    draw(state.t + dt*Number($("speed").value)/(example()?100:4));
    if (playing) frame = requestAnimationFrame(tick);
  }
  function toggle() {
    if (playing) return pause();
    if (state.t === state.end) draw(0);
    playing = true;
    last = performance.now();
    $("play").textContent = "暂停";
    frame = requestAnimationFrame(tick);
  }
  function seek(t) { pause(); draw(t); }
  function jump(dir) {
    const {steps,t} = state;
    seek(dir>0 ? steps.find(v=>v>t) ?? state.end : steps.findLast(v=>v<t) ?? 0);
  }
  function openChapter() {
    chapter = location.hash==="#history" ? "history" : "example";
    for (const key of Object.keys(fields)) $(key).setAttribute("aria-pressed",key===chapter);
    $("scenario").replaceChildren(...Object.entries(scenarios[chapter]).map(([k,v])=>new Option(v,k)));
    $("heading").textContent = example()?"轨迹查询时刻":"右臂反馈快照";
    $("scale").textContent = example()?"1× 慢放 100 倍，演示 1 秒对应 10 ms":"1× 慢放 4 倍，演示 1 秒对应 250 ms";
    $("legend").replaceChildren();
    for (const [name,color,info] of fields[chapter]) {
      const b = document.createElement("button");
      b.textContent = name;
      b.style.color = window.clockScene.colors[color];
      b.onclick = () => {
        for (const item of $("legend").children) item.setAttribute("aria-pressed",item===b);
        $("detail").textContent = info;
      };
      $("legend").append(b);
    }
    $("legend").firstChild.click();
    seek(0);
  }
  for (const key of Object.keys(fields)) $(key).onclick = () => { location.hash = key; };
  window.addEventListener("hashchange",openChapter);
  $("scenario").onchange = () => seek(example()?state.t:0);
  $("play").onclick = toggle;
  $("next").onclick = () => jump(1);
  $("replay").onclick = () => { seek(0); toggle(); };
  $("seek").oninput = () => seek(Number($("seek").value)/$("seek").max*state.end);
  $("chart").onclick = e => seek(toTime(e.clientX-$("chart").getBoundingClientRect().left));
  window.addEventListener("resize",()=>draw(state.t));
  document.addEventListener("visibilitychange",()=>{if (document.hidden) pause();});
  document.addEventListener("keydown",e=>{
    if (e.altKey || e.ctrlKey || e.metaKey || e.target.closest("select,input,summary,a")) return;
    if (e.code==="Space" && !e.target.closest("button")) { e.preventDefault(); toggle(); }
    if (["ArrowLeft","ArrowRight"].includes(e.key)) { e.preventDefault(); jump(e.key==="ArrowRight"?1:-1); }
  });
  // 默认静止，减少动态效果时也可以全程逐事件浏览。
  openChapter();
})();
