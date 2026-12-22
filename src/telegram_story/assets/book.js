// Telegram Story: small conveniences. Works offline and sends nothing anywhere.
(() => {
  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => [...document.querySelectorAll(selector)];
  const { chapter } = document.body.dataset;  // the chapter's number, on a chapter page
  const load = (key) => { try { return localStorage.getItem(key); } catch (e) { return null; } };
  const save = (key, value) => { try { localStorage.setItem(key, value); } catch (e) { /* off */ } };

  // The first message at least partly below the bar at the top.
  const messages = $$(".flow > .msg");
  const line = () => ($(".bar") ? $(".bar").offsetHeight : 0) + 8;
  const reading = () => messages.findIndex((m) => m.getBoundingClientRect().bottom > line());

  // ── Hide or show the side chats, without losing the reader's place ──
  const HIDE = "telegram-story:hide-side";
  const button = $("[data-toggle-side]");
  const show = (hide) => {
    document.body.classList.toggle("no-side", hide);
    if (button) button.textContent = hide ? "Show side chats" : "Hide side chats";
  };
  let hidden = load(HIDE) === "1";
  show(hidden);
  if (button) {
    button.addEventListener("click", () => {
      const at = window.scrollY > 0 ? messages[reading()] : null;
      const before = at && at.getBoundingClientRect().top;
      hidden = !hidden;
      show(hidden);
      if (at) window.scrollBy(0, at.getBoundingClientRect().top - before);
      save(HIDE, hidden ? "1" : "0");
    });
  }

  // ── Remember the place: only a chapter and a message number, in this browser ──
  const book = new URL(chapter ? ".." : ".", window.location.href).pathname;
  const PLACE = `telegram-story:place:${book}`;
  let place = null;
  try { place = JSON.parse(load(PLACE)); } catch (e) { /* not ours */ }

  if (chapter) {
    const progress = $("[data-progress]");
    const pager = $("[data-pager]");
    if (window.location.hash === "#continue" && place && place.chapter === +chapter) {
      const at = messages[place.message];
      if (at && place.message > 0) {
        at.classList.add("resumed");
        window.scrollTo(0, at.getBoundingClientRect().top + window.scrollY - line());
      }
    }
    const remember = () => save(PLACE, JSON.stringify({
      chapter: +chapter,
      message: Math.max(0, reading()),
      done: pager.getBoundingClientRect().top < window.innerHeight,
    }));
    let waiting = false;
    let timer = 0;
    const draw = () => {
      waiting = false;
      const way = pager.offsetTop - window.innerHeight;
      progress.style.transform = `scaleX(${way > 0 ? Math.min(1, Math.max(0, window.scrollY / way)) : 1})`;
    };
    window.addEventListener("scroll", () => {
      if (!waiting) { waiting = true; requestAnimationFrame(draw); }
      clearTimeout(timer);
      timer = setTimeout(remember, 250);
    }, { passive: true });
    window.addEventListener("resize", draw);
    window.addEventListener("pagehide", remember);
    draw();
    remember();
  }

  // ── The cover: continue reading, the picture, the months ──
  if ("index" in document.body.dataset) {
    const rows = $$(".toc li[data-start]").map((li) => ({
      li,
      number: +li.id.slice(2),
      from: +li.dataset.start,
      to: +li.dataset.end,
      title: li.dataset.title,
      count: li.querySelector(".count").textContent,
      href: li.querySelector("a").getAttribute("href"),
    }));
    const strips = $$(".hours").map((el) => ({ el, day: +el.dataset.day, days: +el.dataset.days }));

    // Puts a mark (the reader's place, or the chapter pointed at) on the day a chapter starts.
    const mark = (kind, row) => {
      const day = Math.floor(row.from / 1440);
      strips.forEach(({ el, day: first, days }) => {
        const i = el.querySelector(`.mark.${kind}`);
        i.hidden = day < first || day >= first + days;
        i.style.left = `${(100 * (day - first + 0.5)) / days}%`;
      });
    };

    const here = place && rows.findIndex((row) => row.number === place.chapter);
    if (place && here >= 0) {
      const next = place.done ? rows[here + 1] : null;
      const row = next || rows[here];
      const link = $("[data-continue]");
      link.href = next ? next.href : `${row.href}#continue`;
      link.textContent = `Continue with chapter ${row.number}`;
      link.title = row.title;
      link.hidden = false;
      const start = $("[data-start]");
      start.classList.remove("go");
      start.textContent = "Start from the beginning";
      row.li.classList.add("here");
      mark("place", row);
    }

    const readout = $("[data-readout]");
    const pick = (strip, event) => {
      const box = strip.el.getBoundingClientRect();
      const part = (value, size) => Math.min(0.9999, Math.max(0, value / size));
      const day = strip.day + Math.floor(part(event.clientX - box.left, box.width) * strip.days);
      const at = (day + part(event.clientY - box.top, box.height)) * 1440;
      const off = (row) => Math.max(row.from - at, at - row.to, 0);
      const row = rows.reduce((best, r) => (off(r) < off(best) ? r : best));
      const link = document.createElement("a");
      link.href = row.href;
      link.textContent = `Chapter ${row.number}`;
      readout.replaceChildren(link, ` · ${row.title} · ${row.count} ${row.count === "1" ? "message" : "messages"}`);
      mark("pick", row);
      return row;
    };
    strips.forEach((strip) => {
      strip.el.addEventListener("pointermove", (event) => pick(strip, event));
      // A mouse has already shown which chapter this is. A finger hasn't: the first tap
      // shows it, with a link to open it.
      let touch = false;
      strip.el.addEventListener("pointerdown", (event) => { touch = event.pointerType !== "mouse"; });
      strip.el.addEventListener("click", (event) => {
        const row = pick(strip, event);
        if (!touch) window.location.href = row.href;
      });
    });

    // The month being looked at, in the list of months.
    const links = $$(".months a");
    const heads = links.map((a) => document.getElementById(a.getAttribute("href").slice(1)));
    const bar = $(".months");
    let now = null;
    const follow = () => {
      let i = heads.findIndex((h) => h.getBoundingClientRect().top > window.innerHeight * 0.3);
      i = i < 0 ? heads.length - 1 : Math.max(0, i - 1);
      if (links[i] === now) return;
      if (now) now.classList.remove("now");
      now = links[i];
      now.classList.add("now");
      bar.scrollLeft = now.offsetLeft - bar.clientWidth / 2;
      if (bar.scrollHeight > bar.clientHeight) bar.scrollTop = now.offsetTop - bar.clientHeight / 2;
    };
    let queued = false;
    window.addEventListener("scroll", () => {
      if (queued) return;
      queued = true;
      requestAnimationFrame(() => { queued = false; follow(); });
    }, { passive: true });
    follow();
  }

  // ← and → move between chapters.
  document.addEventListener("keydown", (event) => {
    if (event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    if (event.target.closest("input, textarea, select, audio, video, [contenteditable]")) return;
    const rel = event.key === "ArrowLeft" ? "prev" : event.key === "ArrowRight" ? "next" : null;
    const link = rel && $(`link[rel="${rel}"]`);
    if (link) window.location.href = link.href;
  });

  const print = $("[data-print]");
  if (print) print.addEventListener("click", () => window.print());

  // Printing or saving as PDF: open every folded "meanwhile", and take the links out until
  // it's done. A link in a PDF would carry this computer's file paths. Links within the page
  // (the whole book's contents) stay.
  const unlinked = [];
  window.addEventListener("beforeprint", () => {
    document.querySelectorAll("details").forEach((d) => { d.open = true; });
    document.querySelectorAll("a[href]").forEach((a) => {
      const href = a.getAttribute("href");
      if (href.startsWith("#")) return;
      unlinked.push([a, href]);
      a.removeAttribute("href");
    });
  });
  window.addEventListener("afterprint", () => {
    unlinked.splice(0).forEach(([a, href]) => a.setAttribute("href", href));
  });
})();
