(() => {
  const $ = id => document.getElementById(id);
  const fields = {
    run:[
      ["控制柜目标","#ffcb79","controller_target_q_rad[5] 来自控制柜。它和上层规划的终点可以相差很远。"],
      ["关节实测","#72e2c3","q_rad[5] 来自同一帧的关节反馈。光标移动到下一帧前，读数保持不变。"]
    ],
    startup:[
      ["A　净空完成","#72e2c3","A 的回放片段止于首条指令返回。完整执行结果见全段反馈。"],
      ["B　保护停止","#ff978c","B 只显示到首个异常反馈。此后保留最后记录，不再推进该段。"]
    ]
  };
  const names = {set_servo_begin:"请求切换",set_servo_end:"请求返回 0",
    servo_mode_enabled:"已就绪",servo_joint_begin:"调用首条",servo_joint_end:"首条返回 0",first_unsafe_feedback:"保护停止"};
  let id, state, playing = false, lastWall, animation, toTime;
  const fmt = t => id==="run" ? (t/1000).toFixed(4)+" s" : t.toFixed(4)+" ms";
  const row = (label,val) => `<div><span>${label}</span><b>${val}</b></div>`;
  function draw(t) {
    state = window.executionModel.sample(id,t);
    const s = state;
    $("time").textContent = fmt(s.time);
    $("seek").value = s.time/s.end * $("seek").max;
    $("seek").setAttribute("aria-valuetext",fmt(s.time));
    $("phase").textContent = "事件 "+(s.index+1)+" / "+s.steps.length;
    $("title").textContent = s.title;
    $("explain").textContent = s.text;
    $("next").disabled = s.time===s.end;
    const f = s.frame;
    $("metrics").innerHTML = id==="run"
      ? row("记录时刻",f?fmt(f[0]):"等待首帧") + row("控制柜目标",f?f[1].toFixed(6)+" rad":"—") + row("关节实测",f?f[2].toFixed(6)+" rad":"—")
      : row("A　净空",names[s.lanes[0][1]]) + row("B　异常",names[s.lanes[1][1]])+row("最新事件",fmt(s.steps[s.index][0]));
    toTime = window.executionScene.render($("chart"),s);
    if(s.time===s.end) pause();
  }
  function pause() {
    playing = false;
    cancelAnimationFrame(animation);
    $("play").textContent = "播放";
  }
  function tick(now) {
    if(!playing) return;
    const delta = Math.max(0,now-lastWall);
    lastWall = now;
    draw(state.time+delta*Number($("speed").value)/(id==="run"?1:500));
    if(playing) animation = requestAnimationFrame(tick);
  }
  function toggle() {
    if(playing) return pause();
    if(state.time===state.end) draw(0);
    playing = true;
    lastWall = performance.now();
    $("play").textContent = "暂停";
    animation = requestAnimationFrame(tick);
  }
  function select(i) {
    Array.from($("legend").children).forEach((b,j)=>b.setAttribute("aria-pressed",i===j));
    $("detail").textContent = fields[id][i][2];
  }
  function openChapter(key) {
    pause();
    id = key;
    for(const k of Object.keys(fields)) $(k).setAttribute("aria-pressed",k===key);
    $("heading").textContent = id==="run"?"第六轴反馈　/　秒":"伺服启动　/　毫秒";
    $("scale").textContent = id==="run"?"1× 对应记录原速":"1× 慢放 500 倍，演示 1 秒对应记录 2 ms";
    $("legend").replaceChildren();
    fields[id].forEach(([name,color],i)=>{
      const button = document.createElement("button");
      button.textContent = name;
      button.style.color = color;
      button.onclick = ()=>select(i);
      $("legend").append(button);
    });
    select(0);
    draw(0);
  }
  function jump(dir) {
    pause();
    const times = state.steps.map(r=>r[0]);
    draw(dir>0 ? times.find(t=>t>state.time) ?? state.end : times.reverse().find(t=>t<state.time) ?? 0);
  }
  for(const key of Object.keys(fields)) $(key).onclick = ()=>{
    openChapter(key);
    history.replaceState(null,"","#"+key);
  };
  window.addEventListener("hashchange",()=>openChapter(location.hash==="#startup"?"startup":"run"));
  $("play").onclick = toggle;
  $("next").onclick = ()=>jump(1);
  $("replay").onclick = ()=>{ openChapter(id); toggle(); };
  $("seek").oninput = ()=>{ pause(); draw(Number($("seek").value)/$("seek").max*state.end); };
  $("chart").onclick = e=>{ pause(); draw(toTime(e.clientX-$("chart").getBoundingClientRect().left)); };
  window.addEventListener("resize",()=>draw(state.time));
  document.addEventListener("visibilitychange",()=>{if(document.hidden) pause();});
  document.addEventListener("keydown",e=>{
    if(e.altKey||e.ctrlKey||e.metaKey||e.target.closest("input, select, summary, a")) return;
    if(e.code==="Space" && !e.target.closest("button")) { e.preventDefault(); toggle(); }
    if(["ArrowLeft","ArrowRight"].includes(e.key)) {e.preventDefault();jump(e.key==="ArrowRight"?1:-1);}
  });
  openChapter(location.hash==="#startup"?"startup":"run");
  // 减少动画时及默认状态均停在起点，用户可逐事件浏览。
})();
