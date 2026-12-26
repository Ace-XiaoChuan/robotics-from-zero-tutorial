// SVG 横轴直接映射日志相对时间。数据点之间只画连线，不插值读数。
(() => {
  const {frames, success, failure} = window.i10Trace;
  const mint = "#72e2c3", gold = "#ffcb79", red = "#ff978c", muted = "#b8cece";
  const line = (x,y,u,v,color,width=1) =>
    `<line x1="${x}" y1="${y}" x2="${u}" y2="${v}" stroke="${color}" stroke-width="${width}"/>`;
  const dot = (x,y,color,r=4) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${color}"/>`;
  const label = (x,y,str,color=muted,anchor="start") =>
    `<text x="${x}" y="${y}" text-anchor="${anchor}" fill="${color}" font-size="12">${str}</text>`;

  function render(el, s) {
    const w = Math.max(270, el.clientWidth), h = w < 460 ? 224 : 285;
    const run = s.id === "run";
    const left = run ? 45 : 14, right = w - 20, bottom = h - 36;
    const x = t => left + (right-left)*t/s.end;
    let svg = "";
    for (const tick of [0,5,10,15,20]) {
      const px = x(run ? tick*1000 : tick);
      svg += line(px,30,px,bottom,"#355155") + label(px,bottom+20,tick,muted,"middle");
    }
    if (!run) svg += line(x(s.time),28,x(s.time),bottom,"white",1.2);
    if (run) {
      const y = q => bottom - (q-1.845)/0.09*(bottom-34);
      for (const val of [1.85,1.87,1.89,1.91,1.93]) {
        svg += line(left,y(val),right,y(val),"#355155") + label(3,y(val)+4,val);
      }
      const curve = (rows,key,color,dash="") =>
        `<polyline points="${rows.map(r=>x(r[0])+","+y(r[key])).join(" ")}" stroke="${color}" stroke-width="2.6" fill="none" stroke-dasharray="${dash}"/>`;
      const past = frames.filter(r=>r[0]<=s.time);
      svg += curve(frames,2,"#486569") + curve(past,2,mint) + curve(past,1,gold,"5 6");
      if (s.frame) svg += dot(x(s.frame[0]),y(s.frame[2]),mint,6) + dot(x(s.frame[0]),y(s.frame[1]),gold,3);
      svg += label(left,18,"J6  /  rad") + label(right,18,"灰线为全程实测",muted,"end");
    } else {
      [success,failure].forEach((rows,i)=>{
        const py = bottom*(i ? .84 : .39);
        const latest = s.lanes[i], active = latest===failure.at(-1) ? red : mint;
        svg += label(left,py-24,i ? "B　保护停止" : "A　净空完成",muted);
        svg += label(right,py-24,latest[0].toFixed(4)+" ms",active,"end");
        svg += line(left,py,x(rows.at(-1)[0]),py,"#547478",2);
        svg += line(left,py,x(Math.min(s.time,rows.at(-1)[0])),py,active,3);
        for (const row of rows) {
          svg += dot(x(row[0]),py,row[0]<=s.time ? (row===failure.at(-1) ? red : mint) : "#678386",row===latest?6:4);
        }
      });
    }
    if (run) svg += line(x(s.time),28,x(s.time),bottom,"white",1.2);
    el.innerHTML = `<svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${run?'第六轴角度随时间变化，横轴为秒':'两次启动事件对照，横轴为毫秒'}">${svg}</svg>`;
    return px => (px-left)/(right-left)*s.end;
  }
  window.executionScene = {render};
})();
