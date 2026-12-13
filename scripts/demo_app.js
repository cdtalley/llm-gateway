/* llm-gateway interactive demo — browser-only simulation.
   Guided "Run the demo" plays a fixed story under ~20s.
   Freeform sends use mock prices + redaction regexes (labeled Simulated).
   Benchmark chips use committed docs/*.json numbers. */
(function () {
  "use strict";

  var root = document.getElementById("demo-root");
  if (!root || !window.__GATEWAY_DEMO__) return;
  var D = window.__GATEWAY_DEMO__;
  var SS = D.results.steady_state;
  var OUT = D.results.outage;

  var PROVIDERS = [
    { name: "mock-small", quality: 0.55, inPerM: 0.15, outPerM: 0.6, latency: 80 },
    { name: "mock-medium", quality: 0.75, inPerM: 0.8, outPerM: 3.2, latency: 250 },
    { name: "mock-large", quality: 0.95, inPerM: 5.0, outPerM: 15.0, latency: 600 },
  ];
  var LARGE = PROVIDERS[2];
  var HARD_CUES =
    /\b(analy[sz]e|step[- ]by[- ]step|prove|derive|compare|trade-?offs?|refactor|debug|architecture|design a|write (?:a|an) (?:function|program|script|class)|root cause|optimi[sz]e|critique|evaluate)\b|```/gi;
  var EMAIL_RE =
    /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b/g;
  var PHONE_RE =
    /(?:\+\d{1,3}[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}/g;
  var SSN_RE = /\b(?!000|666|9\d\d)\d{3}-(?!00)\d{2}-(?!0000)\d{4}\b/g;
  var API_KEY_RE =
    /\b(?:sk-[A-Za-z0-9_-]{16,}|sk_(?:live|test)_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16})\b/g;

  var PRESETS = {
    pii: {
      label: "PII in prompt",
      prompt: "Send the receipt for order 10012 to maria.4821@example.com",
      outage: false,
    },
    repeat: {
      label: "Repeat FAQ",
      prompt: "how do i reset my password",
      outage: false,
      prime: "How do I reset my password?",
    },
    failover: {
      label: "Provider outage",
      prompt: "How do I cancel my subscription?",
      outage: true,
    },
    complex: {
      label: "Complex ask",
      prompt:
        "Compare trade-offs between caching exact matches and semantic similarity for support FAQs, step by step.",
      outage: false,
    },
  };

  var els = {
    prompt: document.getElementById("sim-prompt"),
    send: document.getElementById("sim-send"),
    runDemo: document.getElementById("run-demo"),
    stopDemo: document.getElementById("stop-demo"),
    policy: document.getElementById("sim-policy"),
    outage: document.getElementById("sim-outage"),
    cacheOn: document.getElementById("sim-cache"),
    before: document.getElementById("sim-before"),
    after: document.getElementById("sim-after"),
    narrator: document.getElementById("demo-narrator"),
    narratorCard: document.getElementById("demo-narrator-card"),
    beat: document.getElementById("demo-beat"),
    payoff: document.getElementById("demo-payoff"),
    meterFill: document.getElementById("meter-fill"),
    meterLabel: document.getElementById("meter-label"),
    mRequests: document.getElementById("m-requests"),
    mHits: document.getElementById("m-hits"),
    mSpend: document.getElementById("m-spend"),
    mSaved: document.getElementById("m-saved"),
    mSuccess: document.getElementById("m-success"),
    chartCost: document.getElementById("chart-cost"),
    chartCache: document.getElementById("chart-cache"),
    chartSuccess: document.getElementById("chart-success"),
    compareBars: document.getElementById("compare-bars"),
    scenarioBtns: document.querySelectorAll("[data-preset]"),
    stepNodes: document.querySelectorAll("[data-step]"),
    storyProgress: document.getElementById("story-progress"),
  };

  var state = {
    cache: Object.create(null),
    busy: false,
    guided: false,
    abort: false,
    session: blankSession(),
  };

  function blankSession() {
    return {
      requests: 0,
      hits: 0,
      misses: 0,
      spend: 0,
      baseline: 0,
      ok: 0,
      fail: 0,
      history: [],
    };
  }

  function esc(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function money(v) {
    v = Number(v);
    if (!isFinite(v) || v === 0) return "$0";
    if (v < 0.0001) return "$" + v.toFixed(8).replace(/0+$/, "").replace(/\.$/, "");
    if (v < 0.01) return "$" + v.toFixed(6).replace(/0+$/, "").replace(/\.$/, "");
    return "$" + v.toFixed(4);
  }

  function estimateTokens(text) {
    return Math.max(1, Math.ceil(String(text).trim().split(/\s+/).filter(Boolean).length * 1.3));
  }

  function normalize(text) {
    return String(text)
      .trim()
      .toLowerCase()
      .replace(/[?!.,;:]+$/g, "")
      .replace(/\s+/g, " ");
  }

  function estimateComplexity(text) {
    var length = Math.min(estimateTokens(text) / 600, 1) * 0.4;
    var cues = Math.min((String(text).match(HARD_CUES) || []).length, 3) * 0.2;
    return Math.min(length + cues, 1);
  }

  function minQuality(complexity) {
    return 0.5 + complexity * 0.45;
  }

  function costOf(prov, promptTok, completionTok) {
    return (promptTok * prov.inPerM + completionTok * prov.outPerM) / 1e6;
  }

  function orderProviders(policy, mq) {
    var eligible = PROVIDERS.filter(function (p) {
      return p.quality + 1e-9 >= mq;
    });
    var rest = PROVIDERS.filter(function (p) {
      return p.quality + 1e-9 < mq;
    });
    function byCost(a, b) {
      return a.inPerM + a.outPerM - (b.inPerM + b.outPerM);
    }
    function byQuality(a, b) {
      return b.quality - a.quality;
    }
    if (policy === "quality") {
      eligible.sort(byQuality);
      rest.sort(byQuality);
    } else if (policy === "balanced") {
      eligible.sort(function (a, b) {
        var sa = a.quality - 0.35 * ((a.inPerM + a.outPerM) / 20);
        var sb = b.quality - 0.35 * ((b.inPerM + b.outPerM) / 20);
        return sb - sa;
      });
      rest.sort(byQuality);
    } else {
      eligible.sort(byCost);
      rest.sort(byQuality);
    }
    return eligible.concat(rest);
  }

  function redact(text) {
    var counts = {};
    var maps = {};
    var out = text;
    function apply(type, re) {
      out = out.replace(re, function (m) {
        if (!maps[type]) maps[type] = {};
        if (!maps[type][m]) {
          counts[type] = (counts[type] || 0) + 1;
          maps[type][m] = "[" + type + "_" + counts[type] + "]";
        }
        return maps[type][m];
      });
    }
    apply("EMAIL", EMAIL_RE);
    apply("PHONE", PHONE_RE);
    apply("SSN", SSN_RE);
    apply("API_KEY", API_KEY_RE);
    return { text: out, counts: counts };
  }

  function sleep(ms) {
    return new Promise(function (resolve) {
      setTimeout(resolve, ms);
    });
  }

  async function pause(ms) {
    var left = ms;
    while (left > 0) {
      if (state.abort) throw new Error("aborted");
      var slice = Math.min(40, left);
      await sleep(slice);
      left -= slice;
    }
  }

  function setNarrator(title, body) {
    if (els.narratorCard) els.narratorCard.hidden = false;
    if (els.beat) els.beat.textContent = title;
    if (els.narrator) els.narrator.textContent = body;
  }

  function setPayoff(html) {
    if (!els.payoff) return;
    if (!html) {
      els.payoff.innerHTML = "";
      els.payoff.hidden = true;
      return;
    }
    els.payoff.hidden = false;
    els.payoff.innerHTML = html;
  }

  function setProgress(pct) {
    var bar = els.storyProgress && els.storyProgress.parentElement;
    if (els.storyProgress) els.storyProgress.style.width = Math.max(0, Math.min(100, pct)) + "%";
    if (bar) bar.setAttribute("data-active", pct > 0 ? "true" : "false");
  }

  function setStep(id, status, detail) {
    var node = root.querySelector('[data-step="' + id + '"]');
    if (!node) return;
    node.setAttribute("data-status", status || "idle");
    var d = node.querySelector(".step-detail");
    if (d && detail != null) d.textContent = detail;
  }

  function resetSteps() {
    Array.prototype.forEach.call(els.stepNodes, function (n) {
      n.setAttribute("data-status", "idle");
      var d = n.querySelector(".step-detail");
      if (d) d.textContent = "waiting";
    });
  }

  function drawPolyline(svg, points, color, fill) {
    if (!svg) return;
    if (!points.length) {
      svg.innerHTML = "";
      return;
    }
    var w = 280;
    var h = 56;
    var maxY = Math.max.apply(
      null,
      points
        .map(function (p) {
          return p.y;
        })
        .concat([1e-9])
    );
    var path = [];
    for (var i = 0; i < points.length; i++) {
      var x = points.length === 1 ? 0 : (i / (points.length - 1)) * (w - 2);
      var y = h - 2 - (points[i].y / (maxY || 1)) * (h - 8);
      path.push((i ? "L" : "M") + x.toFixed(1) + " " + y.toFixed(1));
    }
    var d = path.join(" ");
    var area = d + " L" + (w - 2) + " " + h + " L0 " + h + " Z";
    svg.innerHTML =
      '<svg viewBox="0 0 ' +
      w +
      " " +
      h +
      '" width="100%" height="56" aria-hidden="true">' +
      '<path d="' +
      area +
      '" fill="' +
      fill +
      '" opacity="0.16"></path>' +
      '<path d="' +
      d +
      '" fill="none" stroke="' +
      color +
      '" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"></path></svg>';
  }

  function updateMetrics() {
    var s = state.session;
    if (els.mRequests) els.mRequests.textContent = String(s.requests);
    if (els.mHits)
      els.mHits.textContent =
        s.requests === 0 ? "—" : ((100 * s.hits) / s.requests).toFixed(0) + "%";
    if (els.mSpend) els.mSpend.textContent = money(s.spend);
    if (els.mSaved) els.mSaved.textContent = money(Math.max(0, s.baseline - s.spend));
    if (els.mSuccess)
      els.mSuccess.textContent =
        s.requests === 0 ? "—" : ((100 * s.ok) / s.requests).toFixed(0) + "%";

    var savedPct = s.baseline > 0 ? Math.min(100, (100 * (s.baseline - s.spend)) / s.baseline) : 0;
    if (els.meterFill) els.meterFill.style.width = savedPct.toFixed(1) + "%";
    if (els.meterLabel)
      els.meterLabel.textContent =
        s.requests === 0
          ? "spend Δ vs always-large: session cost relative to routing every miss to mock-large (mock $/MTok)."
          : "spend Δ vs always-large " +
            savedPct.toFixed(1) +
            "% · " +
            money(s.spend) +
            " vs " +
            money(s.baseline);

    drawPolyline(
      els.chartCost,
      s.history.map(function (h) {
        return { y: h.spend };
      }),
      "#6d9bff",
      "#6d9bff"
    );
    drawPolyline(
      els.chartCache,
      s.history.map(function (h) {
        return { y: h.hitRate };
      }),
      "#6cc59a",
      "#6cc59a"
    );
    drawPolyline(
      els.chartSuccess,
      s.history.map(function (h) {
        return { y: h.successRate };
      }),
      "#d9a24b",
      "#d9a24b"
    );

    if (els.compareBars) {
      var actual = s.spend;
      var base = Math.max(s.baseline, 1e-12);
      var aPct = Math.max(2, (100 * actual) / base);
      els.compareBars.innerHTML =
        '<div class="cmp-row"><span>Routed + cache (this session)</span><div class="cmp-track"><i style="width:' +
        aPct.toFixed(1) +
        '%"></i></div><b>' +
        money(actual) +
        '</b><em>settled</em></div>' +
        '<div class="cmp-row"><span>Same prompts → mock-large only</span><div class="cmp-track"><i class="base" style="width:100%"></i></div><b>' +
        money(s.baseline) +
        "</b><em>always-large baseline</em></div>";
    }
  }

  async function runPipeline(prompt, opts) {
    opts = opts || {};
    var fast = !!opts.fast;
    var policy = (els.policy && els.policy.value) || "cost";
    var outage = els.outage ? els.outage.checked : !!opts.outage;
    var cacheOn = els.cacheOn ? els.cacheOn.checked : true;
    if (opts.outage != null && els.outage) {
      els.outage.checked = !!opts.outage;
      outage = !!opts.outage;
    }

    resetSteps();
    els.before.textContent = prompt;
    els.after.textContent = "—";

    setStep("intake", "active", "accepted");
    await pause(fast ? 35 : 110);
    setStep("intake", "done", "1 request");

    setStep("pii", "active", "scanning");
    await pause(fast ? 45 : 150);
    var red = redact(prompt);
    var redKeys = Object.keys(red.counts);
    var piiDetail =
      redKeys.length === 0
        ? "no PII found"
        : redKeys
            .map(function (k) {
              return k + " × " + red.counts[k];
            })
            .join(", ");
    els.after.textContent = red.text;
    setStep("pii", redKeys.length ? "warn" : "done", piiDetail);
    await pause(fast ? 40 : 120);

    var key = normalize(red.text);
    var hit = cacheOn && !!state.cache[key];
    setStep("cache", "active", "lookup");
    await pause(fast ? 40 : 130);
    if (hit) {
      setStep("cache", "done", "hit · answered without a provider");
      setStep("router", "done", "skipped");
      setStep("budget", "done", "no reserve");
      setStep("provider", "done", "none");
      setStep("settle", "done", "$0 · " + money(state.cache[key].saved) + " avoided");
      state.session.requests += 1;
      state.session.hits += 1;
      state.session.ok += 1;
      state.session.baseline += state.cache[key].baseline;
      state.session.history.push({
        spend: state.session.spend,
        hitRate: state.session.hits / state.session.requests,
        successRate: state.session.ok / state.session.requests,
      });
      updateMetrics();
      return {
        kind: "hit",
        cost: 0,
        saved: state.cache[key].saved,
        redactions: red.counts,
        route: "cache",
      };
    }
    setStep("cache", "miss", "miss · first time seeing this");
    state.session.misses += 1;

    var complexity = estimateComplexity(prompt);
    var mq = minQuality(complexity);
    var chain = orderProviders(policy, mq);
    setStep("router", "active", policy + " policy");
    await pause(fast ? 40 : 130);
    setStep(
      "router",
      "done",
      chain[0].name + " first · complexity " + complexity.toFixed(2)
    );

    var promptTok = estimateTokens(red.text);
    var completionTok = 80 + Math.min(80, Math.floor(complexity * 120));
    setStep("budget", "active", "reserve worst-case");
    await pause(fast ? 30 : 100);
    setStep("budget", "done", "held " + money(costOf(chain[0], promptTok, 256)));

    setStep("provider", "active", "calling");
    var attempts = [];
    var served = null;
    for (var i = 0; i < chain.length; i++) {
      var p = chain[i];
      await pause(fast ? 55 : Math.min(180, 50 + p.latency / 5));
      if (outage && p.name === "mock-small") {
        attempts.push({ provider: p.name, outcome: "error" });
        setStep("provider", "warn", p.name + " 503 → try next");
        continue;
      }
      attempts.push({ provider: p.name, outcome: "ok" });
      served = p;
      break;
    }

    if (!served) {
      setStep("provider", "bad", "all providers failed");
      setStep("settle", "bad", "502");
      state.session.requests += 1;
      state.session.fail += 1;
      state.session.history.push({
        spend: state.session.spend,
        hitRate: state.session.hits / state.session.requests,
        successRate: state.session.ok / state.session.requests,
      });
      updateMetrics();
      return { kind: "fail", attempts: attempts };
    }

    setStep(
      "provider",
      "done",
      attempts
        .map(function (a) {
          return a.provider + " " + a.outcome;
        })
        .join(" → ")
    );

    var actual = costOf(served, promptTok, completionTok);
    var baseline = costOf(LARGE, promptTok, completionTok);
    setStep("settle", "active", "settle");
    await pause(fast ? 30 : 100);
    setStep(
      "settle",
      "done",
      money(actual) + " · " + money(Math.max(0, baseline - actual)) + " under large"
    );

    if (cacheOn) {
      state.cache[key] = { saved: actual, baseline: baseline, answer: "[mock] " + served.name };
    }

    state.session.requests += 1;
    state.session.ok += 1;
    state.session.spend += actual;
    state.session.baseline += baseline;
    state.session.history.push({
      spend: state.session.spend,
      hitRate: state.session.hits / state.session.requests,
      successRate: state.session.ok / state.session.requests,
    });
    updateMetrics();
    return {
      kind: "ok",
      cost: actual,
      baseline: baseline,
      served: served.name,
      attempts: attempts,
      redactions: red.counts,
      providerSaw: red.text,
    };
  }

  function markPreset(id) {
    Array.prototype.forEach.call(els.scenarioBtns, function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-preset") === id ? "true" : "false");
    });
  }

  function applyPreset(id) {
    var p = PRESETS[id];
    if (!p) return;
    els.prompt.value = p.prompt;
    if (els.outage) els.outage.checked = !!p.outage;
    if (p.prime) {
      var primed = redact(p.prime);
      state.cache[normalize(primed.text)] = {
        saved: 8.625e-5,
        baseline: costOf(LARGE, estimateTokens(p.prime), 142),
        answer: "[mock-small] cached",
      };
    }
    markPreset(id);
  }

  function setBusy(on) {
    state.busy = on;
    if (els.send) els.send.disabled = on;
    if (els.runDemo) els.runDemo.disabled = on && state.guided;
    Array.prototype.forEach.call(els.scenarioBtns, function (b) {
      b.disabled = on;
    });
    if (els.stopDemo) els.stopDemo.hidden = !(on && state.guided);
  }

  async function guidedStory() {
    if (state.busy) return;
    state.guided = true;
    state.abort = false;
    setBusy(true);
    state.cache = Object.create(null);
    state.session = blankSession();
    updateMetrics();
    setProgress(0);
    setPayoff("");

    try {
      // Act 1 — PII (~5s)
      setProgress(6);
      setNarrator(
        "1 / 3 · Problem: PII leaves in the provider prompt",
        "System: redact before cache/provider, then cost-route. Result should show a tag, not the raw email."
      );
      applyPreset("pii");
      await pause(450);
      setProgress(14);
      var r1 = await runPipeline(PRESETS.pii.prompt, { fast: true, outage: false });
      setPayoff(
        "<strong>Result:</strong> provider input <code>" +
          esc(r1.providerSaw) +
          "</code> · settled " +
          money(r1.cost) +
          " on mock-small."
      );
      setNarrator(
        "1 / 3 · Result",
        "Plain meaning: identifiers are replaced with tags before the cache key or any vendor sees the prompt."
      );
      setProgress(34);
      await pause(1100);

      // Act 2 — cache (~6s)
      setNarrator(
        "2 / 3 · Problem: paying again for the same FAQ",
        "System: semantic cache. Prime once, then re-ask normalized — second call should hit at $0."
      );
      markPreset("repeat");
      state.cache = Object.create(null);
      els.prompt.value = PRESETS.repeat.prime;
      if (els.outage) els.outage.checked = false;
      await pause(350);
      setProgress(42);
      var r2a = await runPipeline(PRESETS.repeat.prime, { fast: true, outage: false });
      setPayoff(
        "<strong>Miss:</strong> " +
          money(r2a.cost) +
          " on " +
          esc(r2a.served) +
          ". Replaying normalized prompt…"
      );
      await pause(700);
      els.prompt.value = PRESETS.repeat.prompt;
      setProgress(58);
      var r2b = await runPipeline(PRESETS.repeat.prompt, { fast: true, outage: false });
      if (r2b.kind !== "hit") {
        throw new Error("expected cache hit on repeat ask, got " + r2b.kind);
      }
      setPayoff(
        "<strong>Hit:</strong> cache hit · <code>$0</code> · avoided " +
          money(r2b.saved) +
          " · no provider call."
      );
      setNarrator(
        "2 / 3 · Result",
        "Plain meaning: a repeated question is served from cache instead of calling a model again."
      );
      setProgress(68);
      await pause(1100);

      // Act 3 — failover (~5s)
      setNarrator(
        "3 / 3 · Problem: preferred provider returns 503",
        "System: ordered fallback + breaker path. Force mock-small down; next healthy provider should answer."
      );
      applyPreset("failover");
      await pause(350);
      setProgress(80);
      var r3 = await runPipeline(PRESETS.failover.prompt, { fast: true, outage: true });
      var chain = (r3.attempts || [])
        .map(function (a) {
          return a.provider + " " + a.outcome;
        })
        .join(" → ");
      setPayoff(
        "<strong>Failover:</strong> " +
          esc(chain) +
          " · served by <code>" +
          esc(r3.served) +
          "</code> · " +
          money(r3.cost) +
          "."
      );
      setNarrator(
        "3 / 3 · Result",
        "Plain meaning: when the preferred provider errors, the next healthy provider on the chain serves the request."
      );
      setProgress(94);
      await pause(900);

      var savePct =
        state.session.baseline > 0
          ? ((100 * (state.session.baseline - state.session.spend)) / state.session.baseline).toFixed(0)
          : "0";
      setPayoff(
        "<strong>How you know (this session + committed synthetic run):</strong> n=" +
          state.session.requests +
          " · spend Δ vs always-large " +
          savePct +
          "% · cache hit rate " +
          ((100 * state.session.hits) / state.session.requests).toFixed(0) +
          "%. Repo synthetic: spend Δ " +
          SS.cost_usd.total_saving_pct_vs_always_large.toFixed(1) +
          "%; outage success rate " +
          (OUT.no_fallback.success_rate * 100).toFixed(1) +
          "% → " +
          (OUT.fallback_and_breaker.success_rate * 100).toFixed(1) +
          "%."
      );
      setNarrator(
        "Plot complete · problem → system → result",
        "That is the client story on one request path. Scroll for benchmark tables, then What I'd build for your team."
      );
      setProgress(100);
    } catch (e) {
      if (e && e.message === "aborted") {
        setNarrator("Stopped", "Aborted. Run the demo again, or send a manual request from the controls below.");
        setProgress(0);
      } else {
        throw e;
      }
    } finally {
      state.guided = false;
      setBusy(false);
    }
  }

  // Wire UI
  Array.prototype.forEach.call(els.scenarioBtns, function (btn) {
    btn.addEventListener("click", function () {
      if (state.busy) return;
      applyPreset(btn.getAttribute("data-preset"));
    });
  });

  if (els.send) {
    els.send.addEventListener("click", async function () {
      if (state.busy) return;
      var text = els.prompt.value.trim();
      if (!text) return;
      setBusy(true);
      setNarrator("Manual /v1/chat/completions", "Simulated request with the selected policy and outage inject.");
      try {
        var r = await runPipeline(text, { fast: false });
        if (r.kind === "hit") {
          setPayoff("<strong>cache hit</strong> · $0 · no provider call.");
        } else if (r.kind === "fail") {
          setPayoff("<strong>502</strong> · no healthy provider remaining on the chain.");
        } else {
          setPayoff(
            "<strong>" +
              esc(r.served) +
              "</strong> · " +
              money(r.cost) +
              (Object.keys(r.redactions || {}).length
                ? " · PII redacted pre-provider."
                : "") +
              "."
          );
        }
      } finally {
        setBusy(false);
      }
    });
  }

  if (els.prompt) {
    els.prompt.addEventListener("keydown", function (e) {
      if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
        e.preventDefault();
        els.send.click();
      }
    });
  }

  if (els.runDemo) {
    els.runDemo.addEventListener("click", function () {
      var demo = document.getElementById("demo");
      if (demo) demo.scrollIntoView({ behavior: "smooth", block: "start" });
      guidedStory();
    });
  }
  if (els.stopDemo) {
    els.stopDemo.addEventListener("click", function () {
      state.abort = true;
    });
  }

  // Idle: panels ready; CTA copy lives once next to the Run the demo button.
  applyPreset("pii");
  updateMetrics();
  setProgress(0);

  // Deep-link support
  if (location.hash === "#demo" || /run=1/.test(location.search)) {
    setTimeout(function () {
      guidedStory();
    }, 400);
  }
})();
