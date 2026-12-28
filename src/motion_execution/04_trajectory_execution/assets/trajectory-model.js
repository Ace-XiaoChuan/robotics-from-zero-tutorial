(() => {
  const scenarios = {
    curve: {quintic:"五次 · 零速度和零加速度", cubic:"三次 · 零速度", linear:"线性 · 仅位置"},
    stretch: {raw:"原始 · 1 倍", first:"第一次 · 1.5 倍", second:"第二次 · 2.25 倍", final:"第三次 · 3.375 倍"},
    result: {success:"进入终点容差", path:"途中偏差过大", goal:"末点持续超差"}
  };
  const clamp = (t,end) => Math.max(0,Math.min(t,end));
  const samples = [0,20,40,60,80,100];

  // 时间用 ms，位置用 rad，速度用 rad/s。末点直接取消息中的值，缺失速度补零。
  function point(mode,t) {
    const u = t/100;
    if (t >= 100) return {q:0.05,v:0};
    if (mode === "linear") return {q:0.05*u,v:0.5};
    if (mode === "cubic") return {q:0.05*u*u*(3-2*u),v:3*u*(1-u)};
    return {q:0.05*u**3*(10-15*u+6*u*u),v:15*u*u*(1-u)**2};
  }
  function curve(mode,time) {
    const t = clamp(time,100);
    const {q,v} = point(mode,t);
    const tick = 20*Math.floor(t/20);
    const last = point(mode,tick);
    let note = {
      linear:["斜率决定速度","两端只给位置。0.050 rad 除以 0.100 s，段内速度保持 0.5 rad/s。"],
      cubic:["从零速度起步","两端都要求速度为零。为了准时到达，曲线在中间加快，50 ms 时达到 0.75 rad/s。"],
      quintic:["从平缓起步到加速","两端速度和加速度都为零。观察 40 与 60 ms 之间，速度能否越过红色虚线。"]
    }[mode];
    if (t === 100) note = ["末点到了","三种输入都到达 0.050 rad。此刻直接取末点，线性例子缺少的末点速度也补为零。"];
    else if (v>0.9) note = ["两轮之间超限","40 和 60 ms 两轮都只查到 0.864 rad/s。曲线在 50 ms 达到 0.9375 rad/s，超过示例上限。"];
    else if (t===50) note = ["恰好过半","三条曲线此刻都经过 0.025 rad。切换字段比较速度，再看最近一次更新还停在哪个时刻。"];
    else if (t>=60) note = ["同一段的后半程","切换右上角的字段，比较同一时刻的位置。线性段保持匀速，三次和五次曲线在减速。"];
    return {t,end:100,steps:[0,20,40,50,60,80,100],samples,tick,q,v,note,
      phase:t===tick?"控制器更新":"两轮之间",
      metrics:[["曲线位置",q.toFixed(6)+" rad"],["曲线速度",v.toFixed(4)+" rad/s"],
        [tick+" ms 目标角",last.q.toFixed(6)+" rad"],[tick+" ms 参考速度",last.v.toFixed(4)+" rad/s"]]};
  }

  // 案例 D 的 wrist3_joint 首段。u 为本段进度，返回有符号角加速度（°/s²）。
  const rawDuration = 221.11176822094802;
  const peakTime = 57.441388479469;
  const factors = {raw:1, first:1.5, second:2.25, final:3.375};
  function acceleration(u,k) {
    return ((-47.471300325729*u+76.650574843898)*u-30.214027329835)*u/(k*k);
  }
  function stretch(mode,time) {
    const k = factors[mode];
    const end = rawDuration*k;
    const t = clamp(time,end);
    const a = acceleration(t/end,k);
    const peak = Math.abs(acceleration(peakTime/rawDuration,k));
    const note = peak <= 0.5
      ? ["第三次才通过","时间变成原来的 3.375 倍，加速度只剩原来的约 8.8%。整段都在红线下方。"]
      : [Math.abs(a)>0.5?"此刻加速度超限":"仍有区间超限",
         "这次复核的峰值在 "+(peakTime*k).toFixed(3)+" ms。要让所有区间都通过，旧程序将整条轨迹再放慢 1.5 倍。"];
    return {t,end,k,a,peak,note,steps:[0,peakTime*k,end/2,end*0.75,end],
      phase:"首段进度 "+(100*t/end).toFixed(1)+"%",
      metrics:[["当前加速度",a.toFixed(3)+" °/s²"],["绝对峰值",peak.toFixed(3)+" °/s²"],
        ["全程计划时长",(155.144592464994*k).toFixed(3)+" s"],["全程速度峰值",(1.343722365789/k).toFixed(3)+" °/s"]]};
  }

  // 单关节假设反馈，单位 0.0001 rad。按每轮整数读数比较，避免浮点舍入改变容差边界。
  function evaluate(mode) {
    const rows = [];
    const feedback = [0,90,mode==="path"?160:180,290,390,480,mode==="success"?495:480,480,480];
    for (let i=0;i<feedback.length;i++) {
      const tick = i*20, goal = tick>=100;
      const desired = Math.min(tick,100)*5;
      const error = Math.abs(desired-feedback[i]);
      const limit = goal?10:30;
      let code = null;
      if (!goal && error>limit) code = -4;
      if (goal && error<=limit) code = 0;
      if (goal && error>limit && tick-100>40) code = -5;
      rows.push({tick,desired:desired/10000,actual:feedback[i]/10000,error:error/10000,limit:limit/10000,code});
      if (code!==null) break;
    }
    return rows;
  }
  const runs = Object.fromEntries(Object.keys(scenarios.result).map(key=>[key,evaluate(key)]));
  function result(mode,time) {
    const all = runs[mode], steps = all.map(r=>r.tick), end = steps.at(-1);
    const t = clamp(time,end), rows = all.filter(r=>r.tick<=t);
    const {tick,desired,actual,error,limit,code} = rows.at(-1);
    let note = ["检查路径容差","每轮用当轮目标角减去反馈角。绝对误差在 0.003 rad 以内，继续执行。"];
    if (tick>=100) note = ["保持末点，继续检查","从 100 ms 起检查终点容差。现在偏差还有 0.002 rad，超过允许的 0.001 rad。"];
    if (tick===140) note = ["恰好用完 40 ms","这版 JTC 用严格大于判断超时。下一轮如果仍超差，才会中止。"];
    if (code===0) note = ["成功 · SUCCEEDED","终点误差进入容差。Action 状态为 4，结果码为 0。实物是否停稳还要另查速度和新鲜反馈。"];
    if (code===-4) note = ["中止 · ABORTED","途中误差超过 0.003 rad，状态为 6，结果码为 −4。终点宽限不适用于途中。"];
    if (code===-5) note = ["中止 · ABORTED","末点之后已过 60 ms，超过 40 ms 宽限，仍在容差外。状态为 6，结果码为 −5。"];
    return {t,end,steps,rows,tick,code,note,phase:tick+" ms 检查",
      metrics:[["期望角",desired.toFixed(4)+" rad"],["反馈角",actual.toFixed(4)+" rad"],
        ["绝对误差",error.toFixed(4)+" rad"],[tick<100?"路径容差":"终点容差",limit.toFixed(4)+" rad"]]};
  }

  const models = {curve,stretch,result};
  function sample(chapter,t,mode) {
    return {chapter,mode,...models[chapter](mode,t)};
  }
  window.trajectoryModel = {sample,point,acceleration,scenarios};
})();
