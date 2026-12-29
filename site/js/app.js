/* RateCheck app — loads the benchmark snapshot and renders the landing + result views.
   No API keys live here: the browser only reads the public data/snapshot JSON. */
(function () {
  "use strict";

  var CFG = window.RATECHECK_CONFIG || {};
  var FREE_DAILY_LIMIT = typeof CFG.freeDailyLimit === "number" ? CFG.freeDailyLimit : 5;
  var FREE_SOURCE_PREVIEW = 3;
  var FREE_POINT_PREVIEW = 3;
  var PRO_STORE = "rc_pro_v1";
  var USAGE_STORE = "rc_usage_v1";
  var LICENSE_URL = (CFG.polar && CFG.polar.licenseValidateUrl) || "https://api.polar.sh/v1/customer-portal/license-keys/validate";

  var DATA = null, ROLES = [], REGIONS = [], BM = {}, ROLE_BY = {}, REGION_BY = {};
  var view = { seniority: "all", compare: [], limited: false };

  // ---------- tiny helpers ----------
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }
  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function safeUrl(u) { return /^https?:\/\//i.test(String(u || "")) ? String(u) : "#"; }
  function fmtUsd(n) {
    if (n == null || isNaN(n)) return "—";
    var r = Math.round(Number(n));
    return "$" + r.toLocaleString("en-US");
  }
  function fmtNum(n) { return (n == null || isNaN(n)) ? "—" : Number(n).toLocaleString("en-US"); }
  function fmtDateLong(iso) {
    if (!iso) return "—";
    var d = new Date(iso);
    if (isNaN(d.getTime())) return String(iso);
    return d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric", timeZone: "UTC" });
  }
  function todayKey() {
    var d = new Date();
    var m = String(d.getMonth() + 1).padStart(2, "0");
    var day = String(d.getDate()).padStart(2, "0");
    return d.getFullYear() + "-" + m + "-" + day;
  }
  function norm(s) {
    return String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  }
  function toast(msg) {
    var el = $("#toast");
    el.textContent = msg; el.hidden = false;
    clearTimeout(el._t);
    el._t = setTimeout(function () { el.hidden = true; }, 2600);
  }

  // ---------- storage ----------
  function loadPro() {
    try {
      var raw = localStorage.getItem(PRO_STORE);
      if (!raw) return null;
      var obj = JSON.parse(raw);
      return obj && obj.kind ? obj : null;
    } catch (e) { return null; }
  }
  function savePro(obj) {
    try { if (obj) localStorage.setItem(PRO_STORE, JSON.stringify(obj)); else localStorage.removeItem(PRO_STORE); } catch (e) {}
    view.pro = obj;
  }
  function isPro() { return !!view.pro; }

  function loadUsage() {
    try {
      var raw = JSON.parse(localStorage.getItem(USAGE_STORE) || "null");
      if (raw && raw.date === todayKey() && Array.isArray(raw.keys)) return raw;
    } catch (e) {}
    return { date: todayKey(), keys: [] };
  }
  function saveUsage() { try { localStorage.setItem(USAGE_STORE, JSON.stringify(view.usage)); } catch (e) {} }
  function freeRemaining() { return Math.max(0, FREE_DAILY_LIMIT - view.usage.keys.length); }
  function hasLookedUp(key) { return view.usage.keys.indexOf(key) >= 0; }
  function recordLookup(key) {
    if (isPro()) return true;
    if (view.usage.date !== todayKey()) view.usage = { date: todayKey(), keys: [] };
    if (!hasLookedUp(key)) {
      if (view.usage.keys.length >= FREE_DAILY_LIMIT) return false;
      view.usage.keys.push(key); saveUsage();
    }
    return true;
  }

  // ---------- stats (same method as pipeline/aggregate.py) ----------
  function quantile(sorted, q) {
    var n = sorted.length;
    if (!n) return null;
    if (n === 1) return sorted[0];
    var k = (n - 1) * q, f = Math.floor(k), c = Math.ceil(k);
    if (f === c) return sorted[Math.round(k)];
    return sorted[f] + (sorted[c] - sorted[f]) * (k - f);
  }
  function computeStats(points) {
    if (!points || !points.length) return { n: 0, basisVerified: false, nVerified: 0 };
    var verified = points.filter(function (p) { return p.verified; });
    var use = verified.length >= 3 ? verified : points;
    var vals = use.map(function (p) { return Number(p.value); }).filter(function (v) { return !isNaN(v); }).sort(function (a, b) { return a - b; });
    if (!vals.length) return { n: 0, basisVerified: false, nVerified: 0 };
    return {
      n: vals.length, nVerified: verified.length, basisVerified: verified.length >= 3,
      min: vals[0], p25: quantile(vals, 0.25), median: quantile(vals, 0.5),
      p75: quantile(vals, 0.75), max: vals[vals.length - 1]
    };
  }

  // ---------- role matching ----------
  function matchRole(input) {
    var q = norm(input);
    if (!q) return null;
    var i, r;
    for (i = 0; i < ROLES.length; i++) {
      r = ROLES[i];
      if (norm(r.name) === q || r.slug === q) return r;
      if ((r.aliases || []).some(function (a) { return norm(a) === q; })) return r;
    }
    var qTokens = q.split(" ").filter(function (t) { return t.length > 1; });
    var best = null, bestScore = 0;
    for (i = 0; i < ROLES.length; i++) {
      r = ROLES[i];
      var hay = [r.name, r.slug].concat(r.aliases || []).concat([r.category || "", r.blurb || ""]).map(norm);
      var score = 0;
      hay.forEach(function (h, idx) {
        var w = idx < 2 ? 3 : (idx < 2 + (r.aliases || []).length ? 2.4 : 1);
        var hTokens = h.split(" ");
        var hits = qTokens.filter(function (t) { return hTokens.some(function (ht) { return ht === t || ht.indexOf(t) === 0 || t.indexOf(ht) === 0; }) || h.indexOf(t) >= 0; });
        if (hits.length) score += w * (hits.length / Math.max(1, qTokens.length));
      });
      if (score > bestScore) { bestScore = score; best = r; }
    }
    return bestScore >= 1.2 ? best : null;
  }

  // ---------- data access ----------
  function bench(roleSlug, regionCode) { return BM[roleSlug + "|" + regionCode] || null; }
  function basePoints(b, level) {
    var pts = (b && b.points) || [];
    if (!level || level === "all") return pts;
    return pts.filter(function (p) { return p.seniority === level && p.verified; });
  }

  // ---------- landing ----------
  function renderLanding() {
    var meta = DATA.meta;
    var dateStr = fmtDateLong(meta.generated_at);
    $all("#hero-date, #footer-date").forEach(function (el) { el.textContent = dateStr; });
    var navUpd = $("#nav-updated");
    if (navUpd) navUpd.textContent = "Updated " + dateStr;
    $("#stat-points").textContent = fmtNum(meta.point_count);
    $("#stat-verified").textContent = fmtNum(meta.verified_point_count);
    $("#stat-sources").textContent = fmtNum(meta.source_count);
    $("#stat-benchmarks").textContent = fmtNum(meta.benchmark_count);
    var it = $("#integrity-text");
    if (it) {
      it.textContent = fmtNum(meta.verified_point_count) + " of " + fmtNum(meta.point_count) +
        " collected rate points passed quote verification on their original source page. Points that could not be re-verified are marked and kept out of the headline numbers unless a benchmark is thin.";
    }

    // datalist
    var dl = $("#role-list");
    dl.innerHTML = ROLES.map(function (r) {
      return '<option value="' + esc(r.name) + '" label="' + esc(r.category) + '"></option>';
    }).join("");

    // region select
    var rs = $("#region-select");
    rs.innerHTML = REGIONS.map(function (r) {
      return '<option value="' + esc(r.code) + '">' + esc(r.name) + "</option>";
    }).join("");
    rs.value = "global";

    // popular cards
    var popular = ["react-developer", "video-editor", "ui-ux-designer", "ai-ml-engineer"];
    var pg = $("#popular-grid");
    pg.innerHTML = popular.map(function (slug) {
      var r = ROLE_BY[slug]; if (!r) return "";
      var b = bench(slug, "global");
      var s = b ? computeStats(basePoints(b, "all")) : null;
      if (!s || !s.n) return "";
      return '<a class="pop-card" href="#/r/' + esc(slug) + '/global">' +
        '<svg class="pop-arrow" viewBox="0 0 20 20" width="18" height="18" fill="none" aria-hidden="true"><path d="M4 10h12m0 0-5-5m5 5-5 5" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>' +
        '<span class="pop-cat">' + esc(r.category) + "</span>" +
        '<span class="pop-name">' + esc(r.name) + "</span>" +
        '<span class="pop-median">' + fmtUsd(s.median) + "<small>/hr median · global</small></span>" +
        '<span class="pop-range">Typical range ' + fmtUsd(s.p25) + "–" + fmtUsd(s.p75) + " · " + s.n + " rate points</span>" +
        "</a>";
    }).join("");

    // coverage matrix
    var mx = $("#coverage-matrix");
    var head = "<thead><tr><th>Role</th>" + REGIONS.map(function (r) { return "<th>" + esc(r.short || r.name) + "</th>"; }).join("") + "</tr></thead>";
    var rows = ROLES.map(function (r) {
      var cells = REGIONS.map(function (rg) {
        var b = bench(r.slug, rg.code);
        var s = b ? computeStats(basePoints(b, "all")) : null;
        if (!s || !s.n) {
          return '<td class="cell"><button type="button" class="cell-btn muted" data-role="' + esc(r.slug) + '" data-region="' + esc(rg.code) + '" aria-label="' + esc(r.name + " in " + rg.name + ": not enough data") + '">—</button></td>';
        }
        var low = s.n < 3;
        return '<td class="cell"><button type="button" class="cell-btn' + (low ? " low" : "") + '" data-role="' + esc(r.slug) + '" data-region="' + esc(rg.code) + '" aria-label="' + esc(r.name + " in " + rg.name + ": " + fmtUsd(s.median) + " per hour, " + s.n + " rate points") + '">' + fmtUsd(s.median) + (low ? "*" : "") + "</button></td>";
      }).join("");
      return "<tr><th scope=\"row\"><span class=\"role-cell\"><b>" + esc(r.name) + "</b><span>" + esc(r.category) + "</span></span></th>" + cells + "</tr>";
    }).join("");
    mx.innerHTML = head + "<tbody>" + rows + "</tbody>";
    $all(".cell-btn", mx).forEach(function (btn) {
      btn.addEventListener("click", function () { go(btn.getAttribute("data-role"), btn.getAttribute("data-region")); });
    });

    // pro cta notes
    var hasCheckout = !!(CFG.polar && CFG.polar.checkoutUrl);
    var note = $("#pro-cta-note");
    if (note) note.textContent = hasCheckout ? "Secure checkout by Polar · instant license key" : "Checkout opens soon · preview code available";
  }

  // ---------- search ----------
  function bindSearch() {
    var form = $("#search-form");
    form.addEventListener("submit", function (ev) {
      ev.preventDefault();
      var input = $("#role-input").value;
      var region = $("#region-select").value || "global";
      var level = $("#seniority-select").value || "all";
      var role = matchRole(input);
      if (!role) {
        var hint = $("#role-hint");
        hint.innerHTML = "We couldn’t match “" + esc(input) + "” to a benchmark yet. Try one of the 16 covered roles: " +
          ROLES.slice(0, 6).map(function (r) { return '<button type="button" class="chip-link" data-try="' + esc(r.slug) + '">' + esc(r.name) + "</button>"; }).join(", ") + ".";
        bindTryButtons();
        return;
      }
      var key = role.slug + "|" + region;
      if (!isPro() && !hasLookedUp(key) && freeRemaining() <= 0) {
        openModal();
        return;
      }
      view.seniority = level;
      location.hash = "#/r/" + role.slug + "/" + region + (level !== "all" ? "/" + level : "");
    });
    $all("[data-try]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var slug = btn.getAttribute("data-try");
        var r = ROLE_BY[slug];
        if (r) $("#role-input").value = r.name;
      });
    });
    bindTryButtons();
    $("#free-cta") && $("#free-cta").addEventListener("click", function () {
      window.scrollTo({ top: 0, behavior: "smooth" });
      setTimeout(function () { $("#role-input").focus(); }, 350);
    });
  }
  function bindTryButtons() {
    $all("[data-try]").forEach(function (btn) {
      if (btn._bound) return; btn._bound = true;
      btn.addEventListener("click", function () {
        var slug = btn.getAttribute("data-try");
        var r = ROLE_BY[slug];
        if (r) { $("#role-input").value = r.name; }
      });
    });
  }

  // ---------- navigation ----------
  function go(roleSlug, regionCode, level) {
    var key = roleSlug + "|" + regionCode;
    if (!isPro() && !hasLookedUp(key) && freeRemaining() <= 0) { openModal(); return; }
    var h = "#/r/" + roleSlug + "/" + regionCode + (level && level !== "all" ? "/" + level : "");
    if (location.hash === h) route(); else location.hash = h;
  }

  function parseHash() {
    var h = location.hash || "";
    var m = h.match(/^#\/r\/([a-z0-9-]+)\/([a-z0-9-]+)(?:\/([a-z]+))?/i);
    if (m) return { view: "result", role: m[1], region: m[2], level: (m[3] || "all").toLowerCase() };
    return { view: "home", anchor: h.replace(/^#/, "") };
  }

  function route() {
    var p = parseHash();
    if (p.view === "result") {
      if (!ROLE_BY[p.role] || !REGION_BY[p.region]) { location.hash = "#/"; return; }
      view.seniority = ["all", "junior", "mid", "senior"].indexOf(p.level) >= 0 ? p.level : "all";
      view.limited = !recordLookup(p.role + "|" + p.region);
      showView("result");
      renderResult(p.role, p.region);
      window.scrollTo(0, 0);
    } else {
      showView("home");
      if (p.anchor) {
        var el = document.getElementById(p.anchor);
        if (el) setTimeout(function () { el.scrollIntoView({ behavior: "smooth", block: "start" }); }, 30);
      }
    }
  }
  function showView(name) {
    $("#view-home").hidden = name !== "home";
    $("#view-result").hidden = name !== "result";
    document.body.setAttribute("data-view", name);
  }

  // ---------- result view ----------
  function renderResult(roleSlug, regionCode) {
    var role = ROLE_BY[roleSlug], region = REGION_BY[regionCode];
    var b = bench(roleSlug, regionCode);
    $("#crumb-role").textContent = role.name;
    $("#crumb-region").textContent = region.name;
    document.title = role.name + " rates in " + region.name + " — RateCheck";

    var body = $("#result-body");
    if (!b) {
      body.innerHTML = '<div class="empty-state"><h2>Benchmark not found</h2><p>Return to the home page and choose a role.</p><a class="btn btn-primary" href="#/">Back to RateCheck</a></div>';
      return;
    }

    var allPoints = basePoints(b, view.seniority);
    var stats = computeStats(allPoints);
    var pro = isPro();
    var limited = view.limited && !pro;

    // seniority options available (verified count per level)
    var levels = ["all", "junior", "mid", "senior"];
    var levelLabels = { all: "All levels", junior: "Junior", mid: "Mid-level", senior: "Senior" };
    var levelCounts = {};
    levels.forEach(function (lv) { levelCounts[lv] = lv === "all" ? (b.points || []).length : (b.points || []).filter(function (p) { return p.seniority === lv && p.verified; }).length; });
    if (view.seniority !== "all" && levelCounts[view.seniority] === 0) view.seniority = "all";

    var h = [];

    if (limited) {
      h.push('<div class="limit-banner"><span>You have used all ' + FREE_DAILY_LIMIT + ' free lookups today. This view is read-only until tomorrow — or go Pro for unlimited lookups.</span><button class="btn btn-primary btn-sm" type="button" data-open-modal>Unlock Pro — $9</button></div>');
    }

    // header
    h.push('<div class="result-head"><div class="result-title"><h1>' + esc(role.name) + ' rates in ' + esc(region.name) + '</h1>' +
      '<div class="meta-line"><span class="badge badge-ok">Updated ' + esc(fmtDateLong(b.updated_at)) + '</span><span>' + esc(role.blurb || "") + '</span></div></div>' +
      '<div class="result-controls"><label class="sr-only" for="result-role">Change role</label>' +
      '<select id="result-role" aria-label="Change role">' + ROLES.map(function (r) { return '<option value="' + esc(r.slug) + '"' + (r.slug === roleSlug ? " selected" : "") + ">" + esc(r.name) + "</option>"; }).join("") + "</select>" +
      '<label class="sr-only" for="result-region">Change region</label>' +
      '<select id="result-region" aria-label="Change region">' + REGIONS.map(function (r) { return '<option value="' + esc(r.code) + '"' + (r.code === regionCode ? " selected" : "") + ">" + esc(r.name) + "</option>"; }).join("") + "</select></div></div>");

    // seniority tabs
    h.push('<div class="seg-tabs" role="group" aria-label="Seniority filter">' + levels.map(function (lv) {
      var dis = levelCounts[lv] === 0 && lv !== "all";
      return '<button type="button" data-level="' + lv + '" aria-pressed="' + (view.seniority === lv) + '"' + (dis ? " disabled" : "") + ">" + levelLabels[lv] + (lv !== "all" && levelCounts[lv] ? " · " + levelCounts[lv] : "") + "</button>";
    }).join("") + "</div>");

    if (!stats.n) {
      h.push('<div class="empty-state" style="margin-top:16px"><h2>Not enough data for this slice</h2><p>No verified rate points tagged “' + esc(levelLabels[view.seniority]) + '” were found for ' + esc(role.name) + ' in ' + esc(region.name) + '. Try “All levels” or another region.</p></div>');
      body.innerHTML = h.join("");
      bindResultControls(roleSlug, regionCode);
      return;
    }

    var thin = stats.n < 3;

    // main benchmark + distribution
    h.push('<div class="bench-grid">');
    h.push('<div class="bench-card"><p class="bench-label">Median hourly rate · ' + esc(levelLabels[view.seniority]) + '</p>' +
      '<div class="bench-median"><span class="num">' + fmtUsd(stats.median) + '</span><span class="unit">USD / hour</span></div>' +
      '<p class="bench-range">' + fmtUsd(stats.p25) + " – " + fmtUsd(stats.p75) + ' <span>typical range (P25–P75)</span></p>' +
      '<p class="bench-note">Low <strong>' + fmtUsd(stats.min) + '</strong> · High <strong>' + fmtUsd(stats.max) + "</strong> · Based on <strong>" + stats.n + " rate point" + (stats.n === 1 ? "" : "s") + "</strong>" +
      (stats.basisVerified ? " — all quote-verified" : " — " + stats.nVerified + " of " + stats.n + " quote-verified") +
      (b.n_sources ? " · " + b.n_sources + " source" + (b.n_sources === 1 ? "" : "s") : "") + ".</p>" +
      renderDist(allPoints, stats) +
      '<p class="dist-legend"><span><i class="lg-band"></i>Typical range (P25–P75)</span><span><i class="lg-median"></i>Median</span><span><i class="lg-dot"></i>Verified rate point</span><span><i class="lg-unv"></i>Quote not re-verified</span></p>' +
      "</div>");
    // KPIs
    h.push('<div class="kpi-grid">' +
      '<dl class="kpi"><dt>Typical range</dt><dd>' + fmtUsd(stats.p25) + "–" + fmtUsd(stats.p75) + "<small>middle half of published points</small></dd></dl>" +
      '<dl class="kpi"><dt>Rate points</dt><dd>' + fmtNum(stats.n) + "<small>" + fmtNum(b.n_verified) + " quote-verified of " + fmtNum(b.n_points) + " collected</small></dd></dl>" +
      '<dl class="kpi"><dt>Low – High</dt><dd>' + fmtUsd(stats.min) + "–" + fmtUsd(stats.max) + "<small>range of collected hourly rates</small></dd></dl>" +
      '<dl class="kpi"><dt>Sources</dt><dd>' + fmtNum(b.n_sources) + "<small>public pages behind this benchmark</small></dd></dl>" +
      "</div></div>");

    if (thin) {
      h.push('<div class="notice" style="margin-top:16px">Limited data: only ' + stats.n + ' rate point' + (stats.n === 1 ? "" : "s") + ' for this slice (' + stats.nVerified + " quote-verified). Treat the figure as directional — pick “All levels” or a larger region for a wider sample.</div>");
    } else if (!stats.basisVerified) {
      h.push('<div class="notice" style="margin-top:16px">Caution: only ' + stats.nVerified + ' of ' + stats.n + ' rate points in this slice passed quote re-verification. The numbers include unverified points and are directional only.</div>');
    }

    // summary
    if (b.summary) {
      h.push('<section class="panel"><div class="panel-head"><h2>Market summary</h2><span class="sub">AI-read summary of the collected sources</span></div><p class="summary-text">' + esc(b.summary) + '</p><p class="summary-disclaimer">Summary generated from the collected source snippets with Context.dev; verify details against the linked sources below.</p></section>');
    }

    // seniority breakdown
    var senKeys = ["junior", "mid", "senior"].filter(function (k) { return b.seniority && b.seniority[k]; });
    if (senKeys.length) {
      var maxMedian = Math.max.apply(null, senKeys.map(function (k) { return b.seniority[k].median || 0; }));
      h.push('<section class="panel"><div class="panel-head"><h2>Median by experience level</h2><span class="sub">Within this region · unweighted · based on verified points</span></div><div class="table-scroll"><table class="sen-table"><thead><tr><th>Level</th><th>Median</th><th>Typical range</th><th>Points</th><th class="sen-bar-cell">Relative</th></tr></thead><tbody>');
      senKeys.forEach(function (k) {
        var s = b.seniority[k];
        var w = Math.max(6, Math.round((s.median / maxMedian) * 100));
        h.push("<tr><td><strong>" + levelLabels[k] + "</strong></td><td class=\"num\">" + fmtUsd(s.median) + "/hr</td><td class=\"num\">" + (s.n > 1 ? fmtUsd(s.p25) + "–" + fmtUsd(s.p75) : "—") + "</td><td class=\"num\">" + s.n + "</td><td class=\"sen-bar-cell\"><div class=\"sen-bar\" style=\"width:" + w + "%\"></div></td></tr>");
      });
      h.push("</tbody></table></div></section>");
    }

    // region comparison
    h.push('<section class="panel"><div class="panel-head"><h2>Same role in other regions</h2><span class="sub">Median hourly rate · click a region to switch</span></div><div class="region-bars">');
    var regionStats = REGIONS.map(function (rg) {
      var rb = bench(roleSlug, rg.code);
      var rs = rb ? computeStats(basePoints(rb, "all")) : { n: 0, median: null };
      return { rg: rg, s: rs };
    });
    var maxMed = Math.max.apply(null, regionStats.map(function (x) { return x.s.median || 0; }).concat([1]));
    regionStats.forEach(function (x) {
      if (!x.s.n) {
        h.push('<div class="region-bar-row"><span class="rb-label">' + esc(x.rg.name) + '</span><div class="rb-track"></div><span class="rb-val">—</span></div>');
        return;
      }
      var w = Math.max(4, Math.round((x.s.median / maxMed) * 100));
      h.push('<div class="region-bar-row' + (x.rg.code === regionCode ? " active" : "") + '"><button type="button" class="rb-label" data-region-switch="' + esc(x.rg.code) + '" style="background:none;border:none;padding:0;text-align:left;font:inherit;cursor:pointer">' + esc(x.rg.name) + '</button><div class="rb-track"><div class="rb-fill" style="width:' + w + '%"></div></div><span class="rb-val">' + fmtUsd(x.s.median) + ' <small>· n=' + x.s.n + "</small></span></div>");
    });
    h.push("</div></section>");

    // sources
    var sources = (b.sources || []).slice();
    var quotesBySource = {};
    (b.points || []).forEach(function (p) {
      (quotesBySource[p.source_id] = quotesBySource[p.source_id] || []).push(p);
    });
    var visibleSources = pro ? sources : sources.slice(0, FREE_SOURCE_PREVIEW);
    h.push('<section class="panel" id="sources"><div class="panel-head"><h2>Sources</h2><span class="sub">' + b.n_sources + ' public page' + (b.n_sources === 1 ? "" : "s") + " · quotes re-verified on the live page</span></div>");
    if (!sources.length) {
      h.push('<p class="summary-text">No public source is linked to this benchmark yet.</p>');
    } else {
      h.push('<div class="sources-list">');
      visibleSources.forEach(function (s) { h.push(renderSource(s, quotesBySource[s.id] || [], pro)); });
      h.push("</div>");
      if (!pro && sources.length > FREE_SOURCE_PREVIEW) {
        h.push(lockedBlock((sources.length - FREE_SOURCE_PREVIEW) + " more source" + ((sources.length - FREE_SOURCE_PREVIEW) === 1 ? "" : "s") + " with quotes, dates and verification scores"));
      }
    }
    h.push("</section>");

    // rate points table
    var ptsSorted = (b.points || []).slice().sort(function (a, c) { return a.value - c.value; });
    var visiblePts = pro ? ptsSorted : ptsSorted.slice(0, FREE_POINT_PREVIEW);
    h.push('<section class="panel" id="points"><div class="panel-head"><h2>Rate points</h2><span class="sub">' + ptsSorted.length + " extracted hourly rates in USD</span></div>");
    if (!ptsSorted.length) {
      h.push('<p class="summary-text">No rate points collected for this benchmark.</p>');
    } else {
      h.push('<div class="table-scroll"><table class="points-table"><thead><tr><th>Rate</th><th>Stated range</th><th>Level</th><th>Market</th><th>Source</th><th>Quote check</th></tr></thead><tbody>');
      var srcById = {}; sources.forEach(function (s) { srcById[s.id] = s; });
      visiblePts.forEach(function (p) {
        var src = srcById[p.source_id];
        h.push("<tr><td class=\"num\">" + fmtUsd(p.value) + "/hr</td><td class=\"num\">" + (p.low && p.high ? fmtUsd(p.low) + "–" + fmtUsd(p.high) : "—") + "</td><td>" + esc(levelLabels[p.seniority] || "All levels") + "</td><td>" + esc(p.region_label || "—") + "</td><td>" + (src ? '<a href="' + esc(safeUrl(src.url)) + '" target="_blank" rel="noopener">' + esc(src.title || src.url) + "</a>" : "—") + '</td><td>' + (p.verified ? '<span class="badge badge-ok">Verified</span>' : '<span class="badge badge-warn">Not re-verified</span>') + "</td></tr>");
      });
      h.push("</tbody></table></div>");
      if (!pro && ptsSorted.length > FREE_POINT_PREVIEW) {
        h.push(lockedBlock((ptsSorted.length - FREE_POINT_PREVIEW) + " more rate points with quotes, dates and CSV export"));
      }
    }
    h.push("</section>");

    // actions
    h.push('<div class="action-bar">' +
      '<button type="button" class="btn btn-primary" id="btn-report">' + (pro ? "Download PDF report" : "PDF report · Pro") + "</button>" +
      '<button type="button" class="btn btn-ghost" id="btn-copy">Copy summary</button>' +
      '<button type="button" class="btn btn-ghost" id="btn-csv"' + (pro ? "" : ' data-open-modal') + ">" + (pro ? "Export CSV" : "CSV · Pro") + "</button>" +
      '<span class="usage-note">' + (pro ? "Pro · unlimited lookups" : "Free lookups left today: <b>" + freeRemaining() + "</b> of " + FREE_DAILY_LIMIT) + "</span></div>");

    // compare panel
    h.push('<section class="panel compare-panel"><div class="panel-head"><h2>Compare roles <span class="badge badge-pro">Pro</span></h2><span class="sub">Up to 4 roles in ' + esc(region.name) + "</span></div>");
    if (pro) {
      h.push('<div class="compare-add"><label class="sr-only" for="compare-select">Add a role to compare</label><select id="compare-select"><option value="">Add a role…</option>' +
        ROLES.filter(function (r) { return r.slug !== roleSlug && view.compare.indexOf(r.slug) < 0; }).map(function (r) { return '<option value="' + esc(r.slug) + '">' + esc(r.name) + "</option>"; }).join("") + "</select></div>");
      var cmpSlugs = [roleSlug].concat(view.compare.filter(function (s) { return s !== roleSlug; }));
      h.push('<div class="compare-grid">' + cmpSlugs.map(function (s) {
        var r = ROLE_BY[s], cb = bench(s, regionCode), cs = cb ? computeStats(basePoints(cb, "all")) : null;
        if (!r || !cs || !cs.n) return "";
        return '<div class="compare-col"><h4>' + esc(r.name) + '</h4><div class="c-med">' + fmtUsd(cs.median) + '/hr</div><div class="c-meta">Range ' + fmtUsd(cs.p25) + "–" + fmtUsd(cs.p75) + " · n=" + cs.n + "</div></div>";
      }).join("") + "</div>");
    } else {
      h.push('<div class="locked" style="min-height:96px"><div class="locked-blur compare-grid"><div class="compare-col"><h4>Video Editor</h4><div class="c-med">$0/hr</div></div><div class="compare-col"><h4>UI/UX Designer</h4><div class="c-med">$0/hr</div></div><div class="compare-col"><h4>Copywriter</h4><div class="c-med">$0/hr</div></div></div><div class="lock-overlay"><div class="lock-box"><p><strong>Compare up to 4 roles side by side</strong> — median, range and sample size in one table.</p><button class="btn btn-primary btn-sm" type="button" data-open-modal>Unlock Pro — $9</button></div></div></div>');
    }
    h.push("</section>");

    body.innerHTML = h.join("");
    bindResultControls(roleSlug, regionCode);
  }

  function renderDist(points, stats) {
    var min = stats.min, max = stats.max;
    var span = Math.max(1, max - min);
    var dmin = Math.max(0, min - span * 0.08), dmax = max + span * 0.08;
    var dspan = Math.max(1, dmax - dmin);
    function pos(v) { return Math.max(0, Math.min(100, ((v - dmin) / dspan) * 100)); }
    var out = '<div class="dist"><div class="dist-track" role="img" aria-label="Distribution of ' + points.length + ' rate points from ' + fmtUsd(min) + ' to ' + fmtUsd(max) + ' per hour, median ' + fmtUsd(stats.median) + '">';
    out += '<div class="dist-axis"></div>';
    out += '<div class="dist-band" style="left:' + pos(stats.p25).toFixed(2) + '%;width:' + Math.max(1.5, pos(stats.p75) - pos(stats.p25)).toFixed(2) + '%"></div>';
    out += '<div class="dist-tick" style="left:' + pos(stats.min).toFixed(2) + '%"></div><div class="dist-tick" style="left:' + pos(stats.max).toFixed(2) + '%"></div>';
    out += '<div class="dist-median" style="left:' + pos(stats.median).toFixed(2) + '%" title="Median ' + fmtUsd(stats.median) + '"></div>';
    points.slice().sort(function (a, b) { return a.value - b.value; }).forEach(function (p, i) {
      var top = 17 + (i % 3) * 9;
      out += '<div class="dist-dot' + (p.verified ? "" : " unverified") + '" style="left:' + pos(p.value).toFixed(2) + '%;top:' + top + 'px" title="' + esc(fmtUsd(p.value) + "/hr · " + (p.region_label || "") + (p.verified ? "" : " · quote not re-verified")) + '"></div>';
    });
    out += "</div>";
    out += '<div class="dist-scale"><span>' + fmtUsd(dmin) + "</span><span>USD / hour</span><span>" + fmtUsd(dmax) + "</span></div></div>";
    return out;
  }

  function renderSource(s, pts, pro) {
    var nPoints = pts.length;
    var verified = pts.some(function (p) { return p.verified; });
    var h = '<div class="source-item"><div class="source-top"><span class="source-title"><a href="' + esc(safeUrl(s.url)) + '" target="_blank" rel="noopener">' + esc(s.title || s.url) + "</a></span>" +
      '<span class="source-meta">' + (verified ? '<span class="badge badge-ok">Quote verified</span>' : '<span class="badge badge-warn">Not re-verified</span>') + "<span>" + nPoints + " rate point" + (nPoints === 1 ? "" : "s") + "</span></span></div>";
    if (pro) {
      var qs = pts.filter(function (p) { return p.quote; }).slice(0, 3);
      qs.forEach(function (p) {
        h += '<blockquote class="source-quote">“' + esc(p.quote) + '” <span style="font-style:normal;color:var(--faint)">· ' + fmtUsd(p.value) + "/hr · match " + Math.round((p.quote_score || 0) * 100) + "%</span></blockquote>";
      });
      h += '<span class="source-url">' + esc(s.url) + "</span>";
    } else {
      h += '<span class="source-url">' + esc(s.url) + "</span>";
    }
    return h + "</div>";
  }

  function lockedBlock(text) {
    return '<div class="locked" style="margin-top:12px;min-height:120px"><div class="locked-blur sources-list">' +
      '<div class="source-item"><div class="source-title">Hidden source</div><blockquote class="source-quote">“The median freelance rate is $000/hour, with a typical range of $000–$000.”</blockquote></div>' +
      '<div class="source-item"><div class="source-title">Hidden source</div><blockquote class="source-quote">“Senior freelancers charge $000 to $000 per hour in this market.”</blockquote></div></div>' +
      '<div class="lock-overlay"><div class="lock-box"><svg viewBox="0 0 24 24" width="24" height="24" fill="none" aria-hidden="true"><rect x="5" y="10" width="14" height="10" rx="2.5" stroke="currentColor" stroke-width="1.8"/><path d="M8 10V7.5a4 4 0 0 1 8 0V10" stroke="currentColor" stroke-width="1.8"/></svg>' +
      '<p><strong>' + esc(text) + "</strong></p><button class=\"btn btn-primary btn-sm\" type=\"button\" data-open-modal>Unlock Pro — $9</button></div></div></div>";
  }

  function bindResultControls(roleSlug, regionCode) {
    var rr = $("#result-role"), rg = $("#result-region");
    if (rr) rr.addEventListener("change", function () { go(rr.value, regionCode, view.seniority); });
    if (rg) rg.addEventListener("change", function () { go(roleSlug, rg.value, view.seniority); });
    $all("[data-level]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var lv = btn.getAttribute("data-level");
        if (lv === view.seniority) return;
        view.seniority = lv;
        var h = "#/r/" + roleSlug + "/" + regionCode + (lv !== "all" ? "/" + lv : "");
        history.replaceState(null, "", h);
        renderResult(roleSlug, regionCode);
      });
    });
    $all("[data-region-switch]").forEach(function (btn) {
      btn.addEventListener("click", function () { go(roleSlug, btn.getAttribute("data-region-switch"), view.seniority); });
    });
    $all("[data-open-modal]").forEach(function (btn) { btn.addEventListener("click", openModal); });

    var btnReport = $("#btn-report");
    if (btnReport) btnReport.addEventListener("click", function () {
      if (!isPro()) { openModal(); return; }
      window.open("report.html?role=" + encodeURIComponent(roleSlug) + "&region=" + encodeURIComponent(regionCode) + "&level=" + encodeURIComponent(view.seniority), "_blank", "noopener");
    });
    var btnCopy = $("#btn-copy");
    if (btnCopy) btnCopy.addEventListener("click", function () { copySummary(roleSlug, regionCode); });
    var btnCsv = $("#btn-csv");
    if (btnCsv) btnCsv.addEventListener("click", function () {
      if (!isPro()) { openModal(); return; }
      exportCsv(roleSlug, regionCode);
    });
    var cmp = $("#compare-select");
    if (cmp) cmp.addEventListener("change", function () {
      if (!cmp.value) return;
      if (view.compare.indexOf(cmp.value) < 0) view.compare.push(cmp.value);
      if (view.compare.length > 3) view.compare.shift();
      renderResult(roleSlug, regionCode);
    });
  }

  function copySummary(roleSlug, regionCode) {
    var role = ROLE_BY[roleSlug], region = REGION_BY[regionCode], b = bench(roleSlug, regionCode);
    var st = computeStats(basePoints(b, view.seniority));
    var text = role.name + " rates in " + region.name + "\n" +
      "Median: " + fmtUsd(st.median) + "/hr · Typical range: " + fmtUsd(st.p25) + "–" + fmtUsd(st.p75) + "/hr · Low–High: " + fmtUsd(st.min) + "–" + fmtUsd(st.max) + "\n" +
      "Based on " + st.n + " verified published rate points from " + b.n_sources + " sources (updated " + fmtDateLong(b.updated_at) + ").\n" +
      "via RateCheck — " + (CFG.siteUrl || location.origin + location.pathname) + "#/r/" + roleSlug + "/" + regionCode;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { toast("Rate summary copied"); }, function () { toast("Copy failed — select and copy manually"); });
    } else {
      toast("Clipboard not available");
    }
  }

  function exportCsv(roleSlug, regionCode) {
    var b = bench(roleSlug, regionCode);
    var role = ROLE_BY[roleSlug], region = REGION_BY[regionCode];
    var rows = [["role", "region", "level", "market", "hourly_usd", "low_usd", "high_usd", "basis", "quote_verified", "quote_score", "source_title", "source_url", "quote"]];
    (b.points || []).forEach(function (p) {
      var src = (b.sources || []).filter(function (s) { return s.id === p.source_id; })[0] || {};
      rows.push([role.name, region.name, p.seniority, p.region_label, p.value, p.low == null ? "" : p.low, p.high == null ? "" : p.high, p.basis, p.verified ? "yes" : "no", p.quote_score, src.title || "", src.url || "", p.quote]);
    });
    var csv = rows.map(function (r) { return r.map(function (c) { return '"' + String(c == null ? "" : c).replace(/"/g, '""') + '"'; }).join(","); }).join("\r\n");
    var blob = new Blob(["\ufeff" + csv], { type: "text/csv;charset=utf-8;" });
    var a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "ratecheck-" + roleSlug + "-" + regionCode + ".csv";
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 1500);
    toast("CSV exported");
  }

  // ---------- modal / pro ----------
  function openModal() {
    var modal = $("#upgrade-modal");
    renderModalState();
    modal.hidden = false;
    document.body.style.overflow = "hidden";
    var first = modal.querySelector("input:not([hidden])");
    if (first) setTimeout(function () { first.focus(); }, 60);
  }
  function closeModal() {
    $("#upgrade-modal").hidden = true;
    document.body.style.overflow = "";
  }
  function renderModalState() {
    var pro = isPro();
    var checkout = (CFG.polar && CFG.polar.checkoutUrl) || "";
    var link = $("#checkout-link"), note = $("#checkout-note");
    var title = $("#upgrade-title"), sub = $(".modal-sub");
    if (pro) {
      title.textContent = "RateCheck Pro is active";
      sub.textContent = "This browser is unlocked" + (view.pro.kind === "preview" ? " with a preview code." : " with a license key.") + " — unlimited lookups, all sources, PDF reports and CSV export.";
      link.textContent = "Back to benchmarks"; link.removeAttribute("target"); link.href = "#/"; link.onclick = function (ev) { ev.preventDefault(); closeModal(); };
      note.textContent = "";
      $("#license-form").hidden = true;
      $("#preview-box").hidden = true;
      if (!$("#remove-pro")) {
        var btn = document.createElement("button");
        btn.id = "remove-pro"; btn.type = "button"; btn.className = "btn btn-ghost btn-block"; btn.style.marginTop = "10px";
        btn.textContent = "Remove license from this browser";
        btn.addEventListener("click", function () { savePro(null); closeModal(); route(); toast("Pro removed from this browser"); });
        link.parentNode.appendChild(btn);
      } else { $("#remove-pro").hidden = false; }
      return;
    }
    var rm = $("#remove-pro"); if (rm) rm.hidden = true;
    title.textContent = "Unlock every source, report & lookup";
    sub.textContent = "One-time $9. No subscription. Unlocks this browser instantly with a license key.";
    $("#license-form").hidden = false;
    if (checkout) {
      link.textContent = "Unlock Pro — $9";
      link.href = checkout; link.target = "_blank"; link.onclick = null;
      link.classList.remove("is-disabled");
      note.textContent = "Secure checkout by Polar · you'll get a license key after payment";
    } else {
      link.textContent = "Checkout opens soon";
      link.href = "#"; link.removeAttribute("target");
      link.onclick = function (ev) { ev.preventDefault(); toast("Polar checkout link is not connected yet"); };
      note.textContent = "Polar checkout will be connected here once account verification completes.";
    }
    var previewCode = (CFG.previewCode || "").trim();
    var pbox = $("#preview-box");
    if (previewCode) {
      pbox.hidden = false;
      $("#preview-code-label").textContent = previewCode;
    } else { pbox.hidden = true; }
  }

  function bindModal() {
    $all("[data-close-modal]").forEach(function (el) { el.addEventListener("click", closeModal); });
    document.addEventListener("keydown", function (ev) { if (ev.key === "Escape" && !$("#upgrade-modal").hidden) closeModal(); });
    $("#license-form").addEventListener("submit", function (ev) {
      ev.preventDefault();
      var key = $("#license-input").value.trim();
      var msg = $("#license-msg");
      if (!key) { msg.textContent = "Paste your license key first."; msg.className = "form-msg err"; return; }
      var previewCode = (CFG.previewCode || "").trim();
      if (previewCode && key.toUpperCase() === previewCode.toUpperCase()) {
        savePro({ kind: "preview", key: key, since: new Date().toISOString() });
        msg.textContent = "Preview access unlocked on this browser."; msg.className = "form-msg ok";
        renderModalState(); route(); toast("Pro preview unlocked");
        return;
      }
      var orgId = (CFG.polar && CFG.polar.organizationId) || "";
      if (!orgId) {
        msg.textContent = "License activation is not connected yet. Checkout is still opening."; msg.className = "form-msg err";
        return;
      }
      msg.textContent = "Checking license key with Polar…"; msg.className = "form-msg";
      var payload = { key: key, organization_id: orgId };
      if (CFG.polar.benefitId) payload.benefit_id = CFG.polar.benefitId;
      fetch(LICENSE_URL, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) })
        .then(function (r) { if (!r.ok) throw new Error("invalid"); return r.json(); })
        .then(function (data) {
          if (data && data.status && data.status !== "granted") throw new Error("invalid");
          savePro({ kind: "license", key: key, since: new Date().toISOString() });
          msg.textContent = "License activated — welcome to RateCheck Pro."; msg.className = "form-msg ok";
          renderModalState(); route(); toast("Pro unlocked");
        })
        .catch(function () {
          msg.textContent = "That key could not be validated. Check the key or contact " + (CFG.contactEmail || "support") + "."; msg.className = "form-msg err";
        });
    });
  }

  // ---------- boot ----------
  function init() {
    view.pro = loadPro();
    view.usage = loadUsage();
    if ($("#nav-pro")) $("#nav-pro").addEventListener("click", openModal);
    if ($("#pro-cta")) $("#pro-cta").addEventListener("click", openModal);
    bindModal();

    fetch("data/benchmarks.json")
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (data) {
        DATA = data; ROLES = data.roles || []; REGIONS = data.regions || []; BM = data.benchmarks || {};
        ROLES.forEach(function (r) { ROLE_BY[r.slug] = r; });
        REGIONS.forEach(function (r) { REGION_BY[r.code] = r; });
        renderLanding();
        bindSearch();
        window.addEventListener("hashchange", route);
        route();
      })
      .catch(function (err) {
        $("#view-home").innerHTML = '<div class="container" style="padding:80px 0"><div class="empty-state"><h2>Could not load benchmark data</h2><p>' + esc(err.message) + "</p></div></div>";
      });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
