(() => {
  const colors = ["#ffcb79","#91caff","#72e2c3"];
  const muted = "#b8cece";
  const label = (x,y,str,c=muted,anchor="start") =>
    `<text x="${x}" y="${y}" fill="${c}" text-anchor="${anchor}">${str}</text>`;
  const line = (x,y,u,v,c) => `<path d="M${x} ${y} L${u} ${v}" stroke="${c}"/>`;

  function render(chart,s,example) {
    const w = chart.clientWidth, left = 18, right = w-18;
    const x = t => left + (right-left)*t/s.end;
    const gap = example ? 90 : 135;
    const ticks = example ? [0,20,40,60,80,100] : s.end > 2000 ? [0,500,1000,1500,2000,2500] : [0,500,1000,1500];
    let svg = "";
    for (const tick of ticks) {
      svg += line(x(tick),23,x(tick),262,"#345155") + label(x(tick),284,tick,muted,"middle");
    }
    svg += line(x(s.t),23,x(s.t),262,"#ffffff");
    if (example && s.steps.includes(50)) {
      svg += `<path d="M${x(50)} 23 V262" stroke="#ff978c" stroke-dasharray="3 5"/>`;
    }
    s.lanes.forEach(({name,points},i) => {
      const c = colors[example ? i : i*2];
      const base = (i+1)*gap-10;
      const min = example ? 0 : points[0][1];
      const max = example ? 100 : points.at(-1)[1];
      const y = val => base-(gap-40)*(val-min)/(max-min);
      const latest = points.findLast(p => p[0] <= s.t);
      svg += label(left,i*gap+15,name,c) + label(right,i*gap+15,latest[1]+(example?" ms":""),c,"end");
      svg += line(left,base,right,base,"#426065");
      const path = rows => rows.map(([t,v],j) => !j ? "M"+x(t)+" "+y(v)
        : example ? "H"+x(t)+" V"+y(v) : "L"+x(t)+" "+y(v)).join(" ");
      const done = path(points.filter(p => p[0] <= s.t)) + (example ? " H"+x(s.t) : "");
      svg += `<path d="${path(points)}" fill="none" stroke="#587578" stroke-width="1.5"/>
        <path d="${done}" fill="none" stroke="${c}" stroke-width="2.5"/>`;
      for (const p of points) {
        svg += `<circle cx="${x(p[0])}" cy="${y(p[1])}" r="${p===latest?5:3}" fill="${p[0]<=s.t ? c : "#688385"}"/>`;
      }
    });
    svg += label(left,308,"单调经过 / ms") + label(right,308,example ?
      (s.steps.includes(50) ? "虚线 · 回拨" : "无回拨") : "灰点 · 后续抽样",muted,"end");
    chart.innerHTML = `<svg viewBox="0 0 ${w} 316" role="img" aria-label="${s.lanes.map(l =>
      l.name+" "+l.points.findLast(p=>p[0]<=s.t)[1]+(example?" 毫秒":"")).join("，")}">${svg}</svg>`;
    return offset => (offset-left)*s.end/(right-left);
  }
  window.clockScene = {render, colors};
})();
