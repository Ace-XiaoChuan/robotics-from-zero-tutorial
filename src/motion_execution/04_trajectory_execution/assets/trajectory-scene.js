(() => {
  const {point,acceleration} = window.trajectoryModel;
  const mint="#74e7c6", gold="#ffd086", red="#ff998e", muted="#b6cecd";
  const palettes = {curve:[mint,gold,red],stretch:[mint,red,gold],result:[mint,gold,red]};
  const text = (x,y,value,color=muted,anchor="start") =>
    `<text x="${x}" y="${y}" fill="${color}" text-anchor="${anchor}">${value}</text>`;
  const path = (d,c,width=1,dash="") =>
    `<path d="${d}" stroke="${c}" stroke-width="${width}" fill="none" stroke-dasharray="${dash}"/>`;
  const dot = (x,y,c,r=4,open=false) =>
    `<circle cx="${x}" cy="${y}" r="${r}" stroke="${c}" stroke-width="1.8" fill="${open?"#132c2f":c}"/>`;
  function render(chart,s) {
    const w=chart.clientWidth, left=46, right=w-20;
    const x = t=>left+(right-left)*t/s.end;
    const real = s.chapter==="stretch";
    const ticks = real ? [0,s.end/4,s.end/2,3*s.end/4,s.end] :
      s.chapter==="curve" ? s.samples : s.steps.filter((_,i)=>w>440 || s.steps.length<=6 || i%2===0);
    let svg = "";
    for (const t of ticks) {
      svg+=path(`M${x(t)} 31V268`,"#315053")+text(x(t),291,real?t.toFixed(1):t,muted,"middle");
    }
    svg+=text(left,317,"轨迹时间 / ms")+text(right,317,real?"首段":"单关节示例",muted,"end");
    svg+=path(`M${x(s.t)} 31V268`,"#fff",1.3);
    function axis(top,bottom,max,label,value) {
      const y=v=>bottom-(bottom-top)*v/max;
      svg+=text(left,top-14,label)+text(right,top-14,value,mint,"end");
      for (const v of [0,max]) {
        svg+=text(left-8,y(v)+4,v,muted,"end")+path(`M${left} ${y(v)}H${right}`,"#476466");
      }
      return y;
    }
    function series(rows,y,color,width=2.5,dash="") {
      svg+=path(rows.map(([t,v],i)=>(i?"L":"M")+x(t)+" "+y(v)).join(" "),color,width,dash);
    }
    function threshold(y,v) {
      svg+=path(`M${left} ${y(v)}H${right}`,red,1.7,"5 4");
    }
    if (s.chapter==="curve") {
      const position=axis(32,115,0.05,"位置 / rad",s.q.toFixed(6));
      const velocity=axis(172,268,1.2,"速度 / (rad/s)",s.v.toFixed(4));
      const times=Array.from({length:201},(_,i)=>i/2);
      threshold(velocity,0.9);
      svg+=text(left-8,velocity(0.9)+4,"0.9",red,"end");
      for (const [field,y] of [["q",position],["v",velocity]]) {
        const values=times.map(t=>[t,point(s.mode,t)[field]]);
        if (s.mode==="linear" && field==="v") values.splice(-1,0,[100,0.5]);
        series(values,y,mint);
        for (const t of s.samples) svg+=dot(x(t),y(point(s.mode,t)[field]),gold,t===s.tick?6:4,true);
        svg+=dot(x(s.t),y(s[field]),mint,3);
      }
    } else if (real) {
      const y=axis(32,268,4,"加速度绝对值 / (°/s²)",Math.abs(s.a).toFixed(3));
      for (const v of [1,2,3]) svg+=text(left-8,y(v)+4,v,muted,"end")+path(`M${left} ${y(v)}H${right}`,"#315053");
      threshold(y,0.5);
      svg+=text(left-8,y(0.5)+4,"0.5",red,"end");
      series(Array.from({length:301},(_,i)=>[s.end*i/300,Math.abs(acceleration(i/300,s.k))]),y,mint);
      svg+=dot(x(s.steps[1]),y(s.peak),gold,6,true)+dot(x(s.t),y(Math.abs(s.a)),mint,3);
    } else {
      const last=s.rows.at(-1);
      const position=axis(32,115,0.05,"期望与反馈 / rad",last.desired.toFixed(4));
      const error=axis(172,268,0.004,"绝对误差 / rad",last.error.toFixed(4));
      const limits=[[0,0.003],[Math.min(s.end,100),0.003]];
      if (s.end>=100) limits.push([100,0.001],[s.end,0.001]);
      series(limits,error,red,1.7,"5 4");
      svg+=text(left-8,error(0.003)+4,"0.003",red,"end");
      if (s.end>=100) svg+=text(left-8,error(0.001)+4,"0.001",red,"end");
      for (const [key,y,c] of [["actual",position,gold],["desired",position,mint],["error",error,mint]]) {
        const rows=s.rows.map(r=>[r.tick,r[key]]);
        series(rows,y,c,1.6);
        for (const [t,v] of rows) svg+=dot(x(t),y(v),c,key==="actual"?5:2.6,key==="actual");
      }
    }
    chart.innerHTML=`<svg role="img" aria-label="${s.note[0]}，${s.metrics.map(row=>row.join(" ")).join("，")}" viewBox="0 0 ${w} 326">${svg}</svg>`;
    return px=>(px-left)*s.end/(right-left);
  }
  window.trajectoryScene={render,palettes};
})();
