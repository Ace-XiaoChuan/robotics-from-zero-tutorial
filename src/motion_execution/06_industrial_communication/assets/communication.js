(() => {
  const $ = id => document.getElementById(id);
  const {sample, chapters} = window.communicationModel;
  const {render, legends} = window.communicationScene;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let chapter, state, hitTest, frame, last, playing = false;

  function pause() {
    playing = false;
    cancelAnimationFrame(frame);
    $("play").textContent = "播放";
  }
  function draw(time) {
    state = sample(chapter, time, $("scenario").value);
    const {t, end, phase, note, metrics} = state;
    $("time").textContent = state.clock;
    $("seek").max = end;
    $("seek").value = t;
    $("seek").setAttribute("aria-valuetext", state.clock);
    if ($("phase").textContent !== phase) $("phase").textContent = phase;
    if ($("title").textContent !== note[0]) $("title").textContent = note[0];
    $("explain").textContent = note[1];
    $("metrics").innerHTML = metrics.map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join("");
    hitTest = render($("chart"), state);
    $("next").disabled = t === end;
    if (t === end) pause();
  }
  function tick(now) {
    if (!playing) return;
    const elapsed = Math.max(0, now - last);
    if (!reduced.matches || elapsed >= 200) {
      last = now;
      draw(state.t + elapsed * chapters[chapter].rate * Number($("speed").value));
    }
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
  function seek(time) {
    pause();
    draw(time);
  }
  function step(forward) {
    const {steps, t, end} = state;
    seek(forward ? steps.find(at => at > t) ?? end : steps.findLast(at => at < t) ?? 0);
  }
  function openChapter() {
    const key = location.hash.slice(1);
    chapter = Object.hasOwn(chapters, key) ? key : "servo";
    for (const id of Object.keys(chapters)) $(id).setAttribute("aria-pressed", id === chapter);
    const {heading, source, scale, tip} = chapters[chapter];
    $("heading").textContent = heading;
    $("source").hidden = !source;
    $("source").textContent = source;
    $("scenario").hidden = chapter !== "servo";
    $("scenario").value = "ok";
    $("scale").textContent = scale;
    $("tip").textContent = tip;
    $("title").setAttribute("aria-live", chapter === "buffer" ? "off" : "polite");
    $("legend").replaceChildren(...legends[chapter].map(([name, color, text]) => {
      const button = document.createElement("button");
      button.textContent = name;
      button.style.color = color;
      button.onclick = () => {
        for (const item of $("legend").children) item.setAttribute("aria-pressed", item === button);
        $("detail").textContent = text;
      };
      return button;
    }));
    $("legend").firstChild.click();
    seek(0);
  }
  for (const id of Object.keys(chapters)) {
    $(id).onclick = () => {
      history.replaceState(null, "", "#" + id);
      openChapter();
    };
  }
  $("scenario").onchange = () => seek(state.t);
  $("play").onclick = toggle;
  $("replay").onclick = () => { seek(0); toggle(); };
  $("next").onclick = () => step(true);
  $("seek").oninput = () => seek(Number($("seek").value));
  $("chart").onclick = e => {
    const rect = $("chart").getBoundingClientRect();
    const time = hitTest(e.clientX - rect.left, e.clientY - rect.top);
    if (time !== undefined) seek(time);
  };
  window.addEventListener("resize", () => draw(state.t));
  window.addEventListener("hashchange", openChapter);
  document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
  document.addEventListener("keydown", e => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.target.closest("select,input,summary,a")) return;
    if (e.code === "Space" && !e.target.closest("button")) {
      e.preventDefault();
      toggle();
    }
    if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
      e.preventDefault();
      step(e.key === "ArrowRight");
    }
  });
  openChapter();
})();
