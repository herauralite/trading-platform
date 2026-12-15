// The browser owns the scroll and the sticky stage. Only the drawing trails it.
(() => {
  'use strict';

  const journey = document.querySelector('.journey');
  const stage = journey.querySelector('.story-stage');
  const canvas = document.getElementById('story-canvas');
  const ctx = canvas.getContext('2d');
  if (!ctx || !window.TaliStory || !CSS.supports('overflow', 'clip')) return;

  const { clamp, ease, draw, drawMotion } = window.TaliStory;
  // A cheap transparent layer keeps each illustration alive during scroll
  // without repainting its expensive text, charts and artwork on every hold.
  const accent = typeof CanvasRenderingContext2D === 'function' && drawMotion
    ? document.createElement('canvas') : null;
  const accentCtx = accent && accent.getContext('2d');
  if (accentCtx) {
    accent.setAttribute('aria-hidden', 'true');
    Object.assign(accent.style, { position: 'absolute', inset: '0', width: '100%', height: '100%', pointerEvents: 'none' });
    canvas.parentElement.appendChild(accent);
  }
  const chapters = [...journey.querySelectorAll('.chapter')];
  const copyLayer = stage.querySelector('.film-copy');
  // Leave the accessible text in the document, in reading order.
  const copies = chapters.map(chapter => {
    const copy = chapter.querySelector('.chapter-body').cloneNode(true);
    copy.classList.add(...[...chapter.classList].filter(name => name !== 'chapter'));
    copy.querySelectorAll('[id]').forEach(el => el.removeAttribute('id'));
    copyLayer.appendChild(copy);
    return copy;
  });

  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const narrow = matchMedia('(max-width:359px)');
  const root = document.documentElement;
  let enabled = false, visible = false, frame = 0, lastTime = null;
  let width, height, density, compact, stageHeight, stops, scrollStart, scrollEnd;
  let position, speed, scene, exposure, entrySide;
  let paintedScene = -1, paintedProgress = -1, accentDirty = false;
  let activityUntil = 0, lastSampledTarget;

  // Keep a readable completed hold, with a longer reversible playback window.
  // Motion follows the entire journey, even while an illustration is complete.
  function measure() {
    const rect = canvas.getBoundingClientRect();
    width = rect.width;
    height = rect.height;
    density = Math.min(2, devicePixelRatio || 1, 1400 / Math.max(1, width));
    compact = innerWidth <= 620 || (innerWidth <= 900 && width / height < 1.1);
    stageHeight = stage.getBoundingClientRect().height;
    stops = chapters.map((chapter, i) => {
      const { top, height } = chapter.getBoundingClientRect();
      const start = top + scrollY - stageHeight * .26;
      const delay = i === 0 ? stageHeight * .26 : 0;
      // Each earlier scene plays through almost its whole chapter. No long
      // frozen plateau when a reverse swipe passes its completed state.
      const hold = i === chapters.length - 1 ? .96 : .09 + delay / stageHeight;
      return { start, from: start + delay, duration: Math.max(1, height - stageHeight * hold), bottom: top + scrollY + height };
    });

    scrollStart = stops[0].start;
    scrollEnd = stops[stops.length - 1].bottom;
    paintedScene = paintedProgress = -1;

    // Assigning even an unchanged canvas dimension clears the current frame.
    const w = Math.round(width * density), h = Math.round(height * density);
    if (canvas.width !== w) canvas.width = w;
    if (canvas.height !== h) canvas.height = h;
    if (accentCtx) {
      if (accent.width !== w) accent.width = w;
      if (accent.height !== h) accent.height = h;
      accentDirty = true;
    }
  }

  function target() {
    return clamp(scrollY, scrollStart, scrollEnd);
  }

  function sceneAt(y) {
    let i = 0;
    while (i + 1 < stops.length && y >= stops[i + 1].start) i++;
    return i;
  }

  function paint() {
    const { from, duration } = stops[scene];
    const progress = clamp((position - from) / duration);
    // A quiet light-through-dark handoff and signed, damped parallax. The
    // entire journey contributes velocity, including the completed holds.
    // Only translation is used; the approved artwork never scales or zooms.
    const opacity = .24 + .76 * ease(exposure);
    const drift = Math.tanh(speed * 230 / stageHeight);
    const handoff = entrySide * (1 - ease(exposure));
    const offset = clamp(handoff * 6 - drift * 8, -10, 10);
    const artOffset = clamp(handoff * 17 - drift * 25,
      -Math.min(26, stageHeight * .028), Math.min(26, stageHeight * .028));
    copies.forEach((copy, i) => {
      copy.style.visibility = i === scene ? 'visible' : 'hidden';
      copy.style.opacity = i === scene ? opacity : 0;
      copy.style.transform = i === scene && offset ? 'translateY(' + offset + 'px)' : 'none';
    });
    canvas.style.opacity = opacity;
    canvas.style.transform = artOffset ? 'translateY(' + artOffset + 'px)' : 'none';
    if (accentCtx) {
      accent.style.opacity = opacity;
      accent.style.transform = canvas.style.transform;
      const strength = Math.tanh(Math.abs(speed) * 1250 / stageHeight);
      if (strength > .001 || accentDirty) {
        accentCtx.setTransform(1, 0, 0, 1, 0, 0);
        accentCtx.clearRect(0, 0, accent.width, accent.height);
        if (strength > .001) {
          accentCtx.setTransform(density, 0, 0, density, 0, 0);
          drawMotion(accentCtx, width, height, scene, (position-scrollStart)/stageHeight,
            strength, compact, speed < 0 ? -1 : 1);
        }
        accentDirty = strength > .001;
      }
    }
    // In a completed hold, composite only opacity/translation. Avoid repainting
    // identical canvas pixels on every scroll frame, especially on mobile Safari.
    if (paintedScene === scene && paintedProgress === progress) return;
    paintedScene = scene; paintedProgress = progress;
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.setTransform(density, 0, 0, density, 0, 0);
    draw(ctx, width, height, scene, progress, 1, compact);
  }

  function settle() {
    position = target();
    lastSampledTarget = position;
    speed = entrySide = 0;
    scene = sceneAt(position);
    exposure = 1;
    paint();
  }

  function animate(now) {
    frame = 0;
    if (!enabled || !visible || document.hidden) return;
    const dt = Math.max(0, now - lastTime);
    lastTime = now;
    const y = target();
    // A moving native offset itself extends tracking, even without an event.
    if (y !== lastSampledTarget) { lastSampledTarget = y; activityUntil = now + 300; }

    // Exact solution of a critically damped spring for elapsed milliseconds.
    // Retain velocity through reversals, but catch up faster after a long swipe.
    const gap = position - y;
    const rate = (1 + Math.min(2, Math.abs(gap) / stageHeight)) / 46;
    const decay = Math.exp(-rate * dt);
    const slope = speed + rate * gap;
    position = y + (gap + slope * dt) * decay;
    speed = (speed - slope * rate * dt) * decay;
    if (Math.abs(y - position) < .18 && Math.abs(speed) < .005) {
      position = y;
      speed = 0;
    }

    // Follow the inertial playhead rather than snapping to the raw scroll
    // destination. A fast swipe still skips intermediate scenes at the trough.
    const next = sceneAt(position);

    // A single exposure envelope, reversible even during the fade. At the
    // trough choose the latest destination, never queue skipped scenes.
    let remaining = dt;
    if (next !== scene) {
      const exitSide = Math.sign(scene - next);
      if (exposure === 1) entrySide = exitSide;
      remaining -= exposure * 90;
      exposure = clamp(-remaining / 90);
      if (remaining >= 0) {
        scene = next;
        entrySide = -exitSide;
      }
    }
    if (scene === next) exposure = clamp(exposure + remaining / 155);
    paint();
    if (position !== y || speed || exposure < 1 || scene !== next || now < activityUntil) wake();
    else lastTime = null;
  }

  function wake() {
    if (!enabled || !visible || document.hidden || frame) return;
    if (lastTime === null) {
      if (position === target() && !speed && exposure === 1 && performance.now() >= activityUntil) return;
      lastTime = performance.now();
    }
    frame = requestAnimationFrame(animate);
  }

  function stop() {
    cancelAnimationFrame(frame);
    frame = 0;
    lastTime = null;
  }

  function configure(preserve = false) {
    const keep = preserve === true && enabled && visible && Number.isFinite(position) &&
      (!!frame || !!speed || exposure < 1 || performance.now() < activityUntil);
    const lag = keep ? position - target() : 0;
    stop();
    enabled = !reduced.matches && !narrow.matches;
    root.classList.toggle('film', enabled);
    if (!enabled) { activityUntil = 0; return; }
    measure();
    // Use measured stable svh, not the changing Safari toolbar viewport.
    // Keep the accessible static fallback for genuinely shallow windows.
    if (!width || !height || stageHeight < 600 || copies.some(el => el.scrollHeight > copyLayer.clientHeight - 5)) {
      enabled = false;
      activityUntil = 0;
      root.classList.remove('film');
      return;
    }
    if (keep) {
      position = clamp(target() + lag, scrollStart, scrollEnd);
      paint();
      wake();
    } else settle();
  }

  // On iPad, native momentum can advance scrollY between delivered events.
  // Continue sampling for a short, bounded window after input, without
  // intercepting gestures or leaving any animation loop running at rest.
  function input() {
    if (!enabled || document.hidden) return;
    activityUntil = performance.now() + 300;
    if (!visible) {
      const r = journey.getBoundingClientRect();
      if (r.top < innerHeight && r.bottom > 0) {
        visible = true;
        settle();
      }
    }
    wake();
  }
  for (const name of ['scroll', 'touchstart', 'touchmove', 'touchend', 'touchcancel', 'wheel']) {
    window.addEventListener(name, input, { passive: true });
  }
  // Safari resizes the viewport as its toolbars move. A stable svh layout
  // needs no reset for those events. Observe actual layout changes instead.
  const layout = new ResizeObserver(() => {
    if (!enabled) return;
    const rect = canvas.getBoundingClientRect();
    if (Math.abs(rect.width - width) > .5 || Math.abs(rect.height - height) > .5 ||
        Math.abs(stage.getBoundingClientRect().height - stageHeight) > .5 ||
        Math.abs(journey.getBoundingClientRect().top + scrollY - stops[0].from) > .5) {
      configure(true);
    }
  });
  layout.observe(stage);
  layout.observe(canvas);
  layout.observe(document.querySelector('.hero-shell'));
  window.addEventListener('resize', () => {
    if (!enabled && !reduced.matches && !narrow.matches) configure();
  }, { passive: true });
  window.addEventListener('pageshow', () => configure());
  window.addEventListener('pagehide', stop);
  document.addEventListener('visibilitychange', () => document.hidden ? stop() : configure());
  reduced.addEventListener('change', () => configure());
  narrow.addEventListener('change', () => configure());
  new IntersectionObserver(entries => {
    const nextVisible = entries[entries.length - 1].isIntersecting;
    if (nextVisible === visible) return;
    visible = nextVisible;
    stop();
    if (enabled && !document.hidden) {
      settle();
      if (visible) wake();
    }
  }).observe(journey);

  // Rearm the query on each display or zoom change, without polling at rest.
  function watchDensity() {
    matchMedia('(resolution: ' + devicePixelRatio + 'dppx)').addEventListener('change', () => {
      watchDensity();
      configure(true);
      window.dispatchEvent(new Event('talitrade:densitychange'));
    }, { once: true });
  }
  watchDensity();
  configure();
  document.fonts.ready.then(() => configure(true));
})();
