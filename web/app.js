(async function () {
  const [catalog, transects, demGrid, indiaGeo, rrStudy] = await Promise.all([
    fetch("data/harness_catalog.json").then((r) => r.json()),
    fetch("data/transects_30m.json").then((r) => r.json()),
    fetch("data/india_dem_4km.json").then((r) => r.json()),
    fetch("vendor/india_states.json").then((r) => r.json()),
    fetch("data/kutch_rajasthan_reverse_river.json").then((r) => r.json()).catch(() => null),
  ]);

  // Decode base64 int16_le Pan-India DEM grid
  const rawBin = atob(demGrid.data_b64);
  const bytes = new Uint8Array(rawBin.length);
  for (let i = 0; i < rawBin.length; i++) bytes[i] = rawBin.charCodeAt(i);
  const elevArr = new Int16Array(bytes.buffer);

  function gridElev(lat, lon) {
    if (lat < demGrid.lat_min || lat >= demGrid.lat_max || lon < demGrid.lon_min || lon >= demGrid.lon_max) return null;
    const r = Math.floor((demGrid.lat_max - lat) / demGrid.step_deg);
    const c = Math.floor((lon - demGrid.lon_min) / demGrid.step_deg);
    if (r < 0 || r >= demGrid.rows || c < 0 || c >= demGrid.cols) return null;
    const v = elevArr[r * demGrid.cols + c];
    return v === demGrid.nodata ? null : v;
  }

  // Tabs + hash deep-linking (#tab-layers, #tab-architecture)
  function activateTab(tabId) {
    document.querySelectorAll(".tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
    document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === "tab-" + tabId));
  }
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => activateTab(btn.dataset.tab));
  });
  function syncHash() {
    const h = window.location.hash.replace(/^#/, "");
    if (h === "tab-layers" || h === "layers") activateTab("layers");
    else if (h === "tab-architecture" || h === "arch" || h === "architecture") activateTab("architecture");
    else if (h === "tab-reverse-river" || h === "reverse-river") activateTab("reverse-river");
    else if (h === "tab-transects" || h === "transects") activateTab("transects");
    else if (h === "tab-civic" || h === "civic" || h === "catchment" || h === "civic-corridors" || h === "civic-tenders" || h === "civic-contribute") {
      activateTab("civic");
    }
  }
  window.addEventListener("hashchange", syncHash);
  syncHash();

  // KPI strip
  const osmLayers = catalog.osm_spine.layers;
  const kpis = [
    { label: "Pan-India GLO-90", val: `${catalog.dem_index_summary.glo90_tiles} tiles`, sub: "100% India 90 m COG mosaic" },
    { label: "Western Ghats GLO-30", val: `${catalog.dem_index_summary.glo30_local_tiles} local`, sub: `${catalog.dem_index_summary.glo30_available_india_tiles} India 30 m tiles on S3` },
    { label: "OSM Spine Ways/Nodes", val: `${(osmLayers.rail_corridors.count + osmLayers.nh_trunk_corridors.count + osmLayers.waterways_major.count).toLocaleString()}`, sub: `${osmLayers.quarries.count.toLocaleString()} quarries · ${osmLayers.power_substations.count.toLocaleString()} substations` },
    { label: "Linked India Twins", val: `${catalog.projects.length}`, sub: "Zero published/scheduled repos moved" },
  ];
  document.getElementById("kpi-strip").innerHTML = kpis
    .map((k) => `<div class="kpi"><div class="label">${k.label}</div><div class="val">${k.val}</div><div class="sub">${k.sub}</div></div>`)
    .join("");

  // Render Pan-India hypsometric DEM canvas (lon 68..97.6 -> x 0..740, lat 37.6..6.0 -> y 0..790)
  const canvas = document.getElementById("dem-canvas");
  const ctx = canvas.getContext("2d");
  const W = demGrid.cols;
  const H = demGrid.rows;
  canvas.width = W;
  canvas.height = H;
  const img = ctx.createImageData(W, H);

  function hypsoRGB(e) {
    if (e === demGrid.nodata) return [225, 228, 226];
    if (e <= 10) return [184, 212, 200];
    if (e <= 150) return [196, 218, 178];
    if (e <= 400) return [226, 221, 174];
    if (e <= 800) return [217, 192, 140];
    if (e <= 1500) return [194, 150, 108];
    if (e <= 3000) return [166, 114, 88];
    if (e <= 4800) return [186, 168, 160];
    return [242, 240, 236];
  }

  for (let i = 0; i < elevArr.length; i++) {
    const [r, g, b] = hypsoRGB(elevArr[i]);
    const p = i * 4;
    img.data[p] = r;
    img.data[p + 1] = g;
    img.data[p + 2] = b;
    img.data[p + 3] = 255;
  }
  ctx.putImageData(img, 0, 0);

  // Overlay India states SVG paths + GLO-30 corridor box
  const overlay = d3.select("#map-overlay");
  overlay.attr("viewBox", `0 0 ${W} ${H}`);
  const xOfLon = (lon) => ((lon - demGrid.lon_min) / (demGrid.lon_max - demGrid.lon_min)) * W;
  const yOfLat = (lat) => ((demGrid.lat_max - lat) / (demGrid.lat_max - demGrid.lat_min)) * H;

  function ringToPath(flat) {
    let d = "";
    for (let i = 0; i < flat.length; i += 2) {
      const x = xOfLon(flat[i] / 1000).toFixed(1);
      const y = yOfLat(flat[i + 1] / 1000).toFixed(1);
      d += (i === 0 ? "M" : "L") + x + "," + y;
    }
    return d + "Z";
  }

  if (indiaGeo && Array.isArray(indiaGeo.states)) {
    const sg = overlay.append("g");
    indiaGeo.states.forEach((st) => {
      (st.r || []).forEach((ring) => {
        sg.append("path")
          .attr("d", ringToPath(ring))
          .attr("fill", "none")
          .attr("stroke", "#2A343B")
          .attr("stroke-opacity", 0.35)
          .attr("stroke-width", 0.8);
      });
    });
    (indiaGeo.outline || []).forEach((ring) => {
      sg.append("path")
        .attr("d", ringToPath(ring))
        .attr("fill", "none")
        .attr("stroke", "#1F272D")
        .attr("stroke-opacity", 0.65)
        .attr("stroke-width", 1.2);
    });
  }

  // Highlight local GLO-30 30m box (16N..21N, 72E..76E)
  overlay
    .append("rect")
    .attr("x", xOfLon(72))
    .attr("y", yOfLat(21))
    .attr("width", xOfLon(76) - xOfLon(72))
    .attr("height", yOfLat(16) - yOfLat(21))
    .attr("fill", "rgba(26, 107, 109, 0.08)")
    .attr("stroke", "#1A6B6D")
    .attr("stroke-width", 1.5)
    .attr("stroke-dasharray", "4,3");

  const trLayer = overlay.append("g").attr("id", "tr-map-line");

  function haversineKm(lat1, lon1, lat2, lon2) {
    const R = 6371;
    const p1 = (lat1 * Math.PI) / 180;
    const p2 = (lat2 * Math.PI) / 180;
    const dp = ((lat2 - lat1) * Math.PI) / 180;
    const dl = ((lon2 - lon1) * Math.PI) / 180;
    const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
  }

  function buildBrowserTransect(lat1, lon1, lat2, lon2) {
    const total_km = haversineKm(lat1, lon1, lat2, lon2);
    const n_pts = 120;
    const points = [];
    for (let i = 0; i < n_pts; i++) {
      const f = i / (n_pts - 1);
      const la = lat1 + f * (lat2 - lat1);
      const lo = lon1 + f * (lon2 - lon1);
      const el = gridElev(la, lo) ?? 0;
      points.push({ dist_km: +(f * total_km).toFixed(2), lat: la, lon: lo, elev_m: el });
    }
    const e0 = points[0].elev_m;
    const e1 = points[n_pts - 1].elev_m;
    let eMax = -Infinity, maxOb = -Infinity;
    points.forEach((p, i) => {
      const bore = e0 + (i / (n_pts - 1)) * (e1 - e0);
      p.bore_m = +bore.toFixed(1);
      p.overburden_m = +(p.elev_m - bore).toFixed(1);
      if (p.elev_m > eMax) eMax = p.elev_m;
      if (p.overburden_m > maxOb) maxOb = p.overburden_m;
    });
    const lift = Math.max(0, eMax - e0);
    const area = Math.PI * 1.0 * 1.0;
    const vel = 5.0 / area;
    const hl = 0.015 * ((total_km * 1000) / 2.0) * (vel ** 2) / (2 * 9.81);
    const kwhSurf = (9810 * (lift + hl)) / (3.6e6 * 0.78);
    const kwhTun = (9810 * (Math.max(0, e1 - e0) + hl)) / (3.6e6 * 0.78);
    return {
      name: `Custom Transect (${lat1.toFixed(2)}°N, ${lon1.toFixed(2)}°E → ${lat2.toFixed(2)}°N, ${lon2.toFixed(2)}°E)`,
      subtitle: "Sampled live in-browser from Pan-India 4.4 km Copernicus GLO-90 grid",
      note: "For 30 m / 90 m native COG sampling, run geoharness.dem.sample_transect() locally.",
      lat1, lon1, lat2, lon2,
      total_km: +total_km.toFixed(1),
      sources: ["Copernicus_GLO90_4km"],
      start_elev_m: e0,
      end_elev_m: e1,
      max_elev_m: eMax,
      max_overburden_m: +maxOb.toFixed(1),
      surface_static_lift_m: +lift.toFixed(1),
      friction_head_m: +hl.toFixed(1),
      kwh_per_m3_surface_pipe: +kwhSurf.toFixed(3),
      kwh_per_m3_tunnel: +kwhTun.toFixed(3),
      points,
    };
  }

  function renderTransect(tr) {
    document.getElementById("tr-title").textContent = tr.name;
    document.getElementById("tr-sub").textContent = `${tr.subtitle} · Sources: ${tr.sources.join(", ")}`;
    document.getElementById("tr-note").innerHTML = `<strong>Interpretation:</strong> ${tr.note}`;

    const stats = [
      { k: "Distance", v: `${tr.total_km} km` },
      { k: "Portal A -> B", v: `${tr.start_elev_m} -> ${tr.end_elev_m} m` },
      { k: "Max Crest / Overburden", v: `${tr.max_elev_m} m / ${tr.max_overburden_m} m` },
      { k: "Surface Pipe Energy", v: `${tr.kwh_per_m3_surface_pipe} kWh/m³` },
      { k: "Direct Tunnel Energy", v: `${tr.kwh_per_m3_tunnel} kWh/m³` },
      { k: "Friction Loss (5 m³/s)", v: `${tr.friction_head_m} m head` },
    ];
    document.getElementById("tr-stats").innerHTML = stats
      .map((s) => `<div class="stat-mini"><div class="k">${s.k}</div><div class="v">${s.v}</div></div>`)
      .join("");

    // Map line
    trLayer.selectAll("*").remove();
    trLayer
      .append("line")
      .attr("x1", xOfLon(tr.lon1))
      .attr("y1", yOfLat(tr.lat1))
      .attr("x2", xOfLon(tr.lon2))
      .attr("y2", yOfLat(tr.lat2))
      .attr("stroke", "#C0553A")
      .attr("stroke-width", 3);
    [["A", tr.lat1, tr.lon1, "#1A6B6D"], ["B", tr.lat2, tr.lon2, "#C0553A"]].forEach(([lbl, la, lo, col]) => {
      trLayer.append("circle").attr("cx", xOfLon(lo)).attr("cy", yOfLat(la)).attr("r", 6).attr("fill", col).attr("stroke", "#fff").attr("stroke-width", 1.5);
      trLayer.append("text").attr("x", xOfLon(lo) + 8).attr("y", yOfLat(la) + 4).text(lbl).attr("fill", "#1F272D").attr("font-size", 12).attr("font-weight", 700);
    });

    // Profile SVG
    const svg = d3.select("#profile-svg");
    svg.selectAll("*").remove();
    const m = { t: 18, r: 18, b: 32, l: 48 };
    const pw = 560 - m.l - m.r;
    const ph = 280 - m.t - m.b;
    const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
    const x = d3.scaleLinear().domain([0, tr.total_km]).range([0, pw]);
    const yMin = Math.min(0, d3.min(tr.points, (d) => Math.min(d.elev_m, d.bore_m)));
    const yMax = Math.max(100, d3.max(tr.points, (d) => Math.max(d.elev_m, d.bore_m)) * 1.08);
    const y = d3.scaleLinear().domain([yMin, yMax]).range([ph, 0]);

    const area = d3.area().x((d) => x(d.dist_km)).y0(ph).y1((d) => y(d.elev_m));
    const lineTerrain = d3.line().x((d) => x(d.dist_km)).y((d) => y(d.elev_m));
    const lineBore = d3.line().x((d) => x(d.dist_km)).y((d) => y(d.bore_m));

    g.append("path").datum(tr.points).attr("fill", "#D6E7E6").attr("d", area);
    g.append("path").datum(tr.points).attr("fill", "none").attr("stroke", "#1A6B6D").attr("stroke-width", 2.2).attr("d", lineTerrain);
    g.append("path").datum(tr.points).attr("fill", "none").attr("stroke", "#C0553A").attr("stroke-width", 2).attr("stroke-dasharray", "5,4").attr("d", lineBore);

    g.append("g").attr("transform", `translate(0,${ph})`).call(d3.axisBottom(x).ticks(6).tickFormat((d) => `${d} km`));
    g.append("g").call(d3.axisLeft(y).ticks(5).tickFormat((d) => `${d} m`));
  }

  // Preset pills
  const presetKeys = Object.keys(transects);
  const pillsEl = document.getElementById("preset-pills");
  pillsEl.innerHTML = presetKeys
    .map((k, idx) => `<button class="pill${idx === 0 ? " active" : ""}" data-key="${k}" type="button">${transects[k].name}</button>`)
    .join("");
  pillsEl.querySelectorAll(".pill").forEach((btn) => {
    btn.addEventListener("click", () => {
      pillsEl.querySelectorAll(".pill").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderTransect(transects[btn.dataset.key]);
    });
  });
  renderTransect(transects[presetKeys[0]]);

  // Canvas hover & A->B clicks
  let ptA = null;
  canvas.addEventListener("mousemove", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const lon = demGrid.lon_min + ((ev.clientX - rect.left) / rect.width) * (demGrid.lon_max - demGrid.lon_min);
    const lat = demGrid.lat_max - ((ev.clientY - rect.top) / rect.height) * (demGrid.lat_max - demGrid.lat_min);
    const e = gridElev(lat, lon);
    document.getElementById("hover-readout").textContent =
      e === null ? `${lat.toFixed(2)}°N, ${lon.toFixed(2)}°E · outside India mask` : `${lat.toFixed(2)}°N, ${lon.toFixed(2)}°E · Elev: ${e} m (GLO-90)`;
  });
  canvas.addEventListener("click", (ev) => {
    const rect = canvas.getBoundingClientRect();
    const lon = demGrid.lon_min + ((ev.clientX - rect.left) / rect.width) * (demGrid.lon_max - demGrid.lon_min);
    const lat = demGrid.lat_max - ((ev.clientY - rect.top) / rect.height) * (demGrid.lat_max - demGrid.lat_min);
    if (!ptA) {
      ptA = { lat, lon };
      document.getElementById("ab-readout").textContent = `A = (${lat.toFixed(2)}°N, ${lon.toFixed(2)}°E) — click B`;
    } else {
      const tr = buildBrowserTransect(ptA.lat, ptA.lon, lat, lon);
      document.getElementById("ab-readout").textContent = `Transect: ${tr.total_km} km (${tr.kwh_per_m3_surface_pipe} kWh/m³ surface)`;
      pillsEl.querySelectorAll(".pill").forEach((b) => b.classList.remove("active"));
      renderTransect(tr);
      ptA = null;
    }
  });
  document.getElementById("btn-reset-ab").addEventListener("click", () => {
    ptA = null;
    document.getElementById("ab-readout").textContent = "Click A -> B on map for custom transect";
  });

  // Tab 2: Base layers table & OSM stats
  document.querySelector("#layers-table tbody").innerHTML = catalog.base_layers
    .map(
      (l) => `<tr>
        <td><strong>${l.name}</strong></td>
        <td class="mono">${l.resolution}</td>
        <td>${l.coverage}</td>
        <td class="mono" style="font-size:12px">${l.local_path}<br>-> ${l.symlink}</td>
        <td class="mono">${l.size_mb.toLocaleString()}</td>
        <td><span class="badge">${l.status}</span></td>
      </tr>`
    )
    .join("");

  const osmCards = [
    ["Rail Corridors", `${osmLayers.rail_corridors.count.toLocaleString()} ways (${osmLayers.rail_corridors.total_length_km?.toLocaleString() || 0} km)`],
    ["NH / Trunk Roads", `${osmLayers.nh_trunk_corridors.count.toLocaleString()} ways (${osmLayers.nh_trunk_corridors.total_length_km?.toLocaleString() || 0} km)`],
    ["Power Substations", `${osmLayers.power_substations.count.toLocaleString()} features`],
    ["Rivers / Canals / Dams", `${osmLayers.waterways_major.count.toLocaleString()} features`],
    ["Quarries (Total / Deccan)", `${osmLayers.quarries.count.toLocaleString()} / ${(catalog.osm_spine.deccan_basalt_quarries || 0).toLocaleString()}`],
    ["Protected Forests", `${osmLayers.protected_forests.count.toLocaleString()} features`],
  ];
  document.getElementById("osm-stats").innerHTML = osmCards
    .map(([k, v]) => `<div class="stat-mini"><div class="k">${k}</div><div class="v" style="font-size:14px">${v}</div></div>`)
    .join("");

  // Tab 3: Layered Project Architecture Map
  const grouped = d3.group(catalog.projects, (p) => p.layer);
  const archHtml = Array.from(grouped.entries())
    .map(([layer, items]) => {
      const cards = items
        .map((p) => {
          const link = p.url ? `<a href="${p.url}" target="_blank" rel="noopener">Open Live &rarr;</a>` : `<span class="badge warn">${p.status}</span>`;
          return `<div class="proj-card">
            <div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline">
              <h3>${p.title}</h3>
              <span class="badge info">${p.status}</span>
            </div>
            <div class="path">${p.path}</div>
            <p>${p.notes}</p>
            <div class="chip-list">${p.uses_layers.map((u) => `<span class="chip">${u}</span>`).join("")}</div>
            <div style="margin-top:8px;font-size:12.5px">${link}</div>
          </div>`;
        })
        .join("");
      return `<div class="layer-group"><h3 class="layer-title">${layer}</h3><div class="proj-grid">${cards}</div></div>`;
    })
    .join("");
  document.getElementById("arch-container").innerHTML = archHtml;

  // Tab 4: Kutch-Rajasthan Reverse River Interactive Observatory
  if (rrStudy && rrStudy.desalination) {
    const desal = rrStudy.desalination;
    const scenIds = Object.keys(desal.scenarios);
    const corrIds = Object.keys(rrStudy.corridors);
    const nodeIds = Object.keys(rrStudy.demand.delivery_price_nodes);
    let activeScen = "breakthrough_2040";
    let activeCorr = "kutch_barmer_spine";
    let activeNode = "barmer_460km";

    const thermo = desal.thermodynamics;
    document.getElementById("rr-thermo-min").textContent =
      `${thermo.thermo_min_kwh_m3} kWh/m³ (practical floor ${thermo.practical_engineered_floor_kwh_m3} kWh/m³; +${thermo.kutch_salinity_penalty_pct}% vs open ocean)`;

    // Breakthrough roadmap table
    document.querySelector("#rr-breakthrough-table tbody").innerHTML = desal.breakthrough_roadmap
      .map(
        (b) => `<tr>
          <td><strong>${b.title}</strong><br><span style="font-size:12px;color:var(--ink-2)">${b.bottleneck}</span></td>
          <td><span class="badge info">${b.trl}</span><br><span style="font-size:12px;color:var(--ink-2)">${b.physics_ceiling}</span></td>
          <td class="mono" style="font-size:12px;color:var(--sage);font-weight:600">${b.cost_lever_inr_m3}</td>
        </tr>`
      )
      .join("");

    function renderDesalPanel() {
      const sc = desal.scenarios[activeScen];
      const stats = [
        { k: "Coastal Net LCOW", v: `₹${sc.total_coastal_inr_m3}/m³` },
        { k: "USD Equivalent", v: `$${sc.total_coastal_usd_m3}/m³` },
        { k: "Cost Cut vs 2026", v: `-${sc.pct_reduction_vs_baseline}%` },
        { k: "Desal Energy (SEC)", v: `${sc.sec_kwh_m3} kWh/m³` },
        { k: "Solar/Grid Tariff", v: `₹${sc.energy_tariff_inr_kwh}/kWh` },
        { k: "Water Buffer / CF", v: `${sc.water_storage_hours}h · ${Math.round(sc.capacity_factor * 100)}%` },
      ];
      document.getElementById("rr-scen-stats").innerHTML = stats
        .map((s) => `<div class="stat-mini"><div class="k">${s.k}</div><div class="v">${s.v}</div></div>`)
        .join("");

      // Stacked LCOW waterfall SVG
      const svg = d3.select("#rr-lcow-svg");
      svg.selectAll("*").remove();
      const m = { t: 20, r: 16, b: 36, l: 46 };
      const pw = 560 - m.l - m.r;
      const ph = 260 - m.t - m.b;
      const g = svg.append("g").attr("transform", `translate(${m.l},${m.t})`);
      const rows = scenIds.map((id) => desal.scenarios[id]);
      const x = d3.scaleBand().domain(rows.map((r) => String(r.year))).range([0, pw]).padding(0.32);
      const y = d3.scaleLinear().domain([-8, 72]).range([ph, 0]);

      g.append("line").attr("x1", 0).attr("x2", pw).attr("y1", y(0)).attr("y2", y(0)).attr("stroke", "#4C5760").attr("stroke-width", 1);

      const segs = [
        { key: "capex_inr_m3", label: "CAPEX", col: "#445B7E" },
        { key: "energy_inr_m3", label: "Energy", col: "#B58129" },
        { key: "om_chem_inr_m3", label: "O&M", col: "#1A6B6D" },
      ];
      rows.forEach((r) => {
        let acc = 0;
        segs.forEach((sg) => {
          const v = r[sg.key];
          g.append("rect")
            .attr("x", x(String(r.year)))
            .attr("width", x.bandwidth())
            .attr("y", y(acc + v))
            .attr("height", Math.max(0, y(acc) - y(acc + v)))
            .attr("fill", sg.col)
            .attr("opacity", r.id === activeScen ? 1 : 0.65);
          acc += v;
        });
        // Brine (positive above stack or negative credit below 0)
        if (r.brine_net_inr_m3 >= 0) {
          g.append("rect")
            .attr("x", x(String(r.year)))
            .attr("width", x.bandwidth())
            .attr("y", y(acc + r.brine_net_inr_m3))
            .attr("height", y(acc) - y(acc + r.brine_net_inr_m3))
            .attr("fill", "#C0553A");
        } else {
          g.append("rect")
            .attr("x", x(String(r.year)))
            .attr("width", x.bandwidth())
            .attr("y", y(0))
            .attr("height", y(r.brine_net_inr_m3) - y(0))
            .attr("fill", "#4B7957");
        }
        g.append("text")
          .attr("x", x(String(r.year)) + x.bandwidth() / 2)
          .attr("y", y(r.gross_coastal_inr_m3 + Math.max(0, r.brine_net_inr_m3)) - 5)
          .attr("text-anchor", "middle")
          .attr("font-size", 11)
          .attr("font-weight", 700)
          .attr("fill", "#1F272D")
          .text(`₹${r.total_coastal_inr_m3}`);
      });

      g.append("g").attr("transform", `translate(0,${ph})`).call(d3.axisBottom(x));
      g.append("g").call(d3.axisLeft(y).ticks(5).tickFormat((d) => `₹${d}`));

      const leg = [
        ["CAPEX", "#445B7E"],
        ["Energy", "#B58129"],
        ["O&M", "#1A6B6D"],
        ["Brine Credit", "#4B7957"],
      ];
      leg.forEach(([lbl, col], i) => {
        const lx = pw - 300 + i * 74;
        g.append("rect").attr("x", lx).attr("y", -14).attr("width", 9).attr("height", 9).attr("fill", col);
        g.append("text").attr("x", lx + 12).attr("y", -6).attr("font-size", 10).attr("fill", "#4C5760").text(lbl);
      });
    }

    function renderCorridorPanel() {
      const co = rrStudy.corridors[activeCorr];
      const deliv = co.delivered_by_scenario[activeScen];
      const osm = co.osm_proximity_15km;
      const stats = [
        { k: "Length / Max Elev", v: `${co.total_km} km · ${co.max_elev_m} m` },
        { k: "Delivered Cost", v: `₹${deliv.delivered_inr_m3}/m³` },
        { k: "Pump Energy", v: `${deliv.pump_kwh_m3} kWh/m³` },
        { k: "Total System SEC", v: `${deliv.total_system_kwh_m3} kWh/m³` },
        { k: "OSM Rail + NH (15km)", v: `${osm.rail_corridors + osm.nh_trunk_corridors} ways` },
        { k: "Substations / Quarries", v: `${osm.power_substations} / ${osm.quarries}` },
      ];
      document.getElementById("rr-corr-stats").innerHTML = stats
        .map((s) => `<div class="stat-mini"><div class="k">${s.k}</div><div class="v">${s.v}</div></div>`)
        .join("");

      const d2026 = co.delivered_by_scenario.baseline_2026.delivered_inr_m3;
      const d2045 = co.delivered_by_scenario.limit_80pct_2045.delivered_inr_m3;
      document.getElementById("rr-corr-callout").innerHTML =
        `<strong>${co.subtitle}:</strong> ${co.role} Under <strong>${desal.scenarios[activeScen].label}</strong>, coastal desal is ₹${deliv.coastal_desal_inr_m3}/m³, buried RoW pipe CAPEX+O&M is ₹${deliv.pipe_capex_om_inr_m3}/m³, and pumping electricity is just ₹${deliv.pump_opex_inr_m3}/m³ (total ₹${deliv.delivered_inr_m3}/m³ vs ₹${d2026}/m³ in 2026 and ₹${d2045}/m³ in 2045). Open canal alternative would lose <strong>${co.open_canal_evap_mcm_yr} MCM/yr</strong> (${co.open_canal_evap_pct_of_flow}% of flow) to ~1.8 m/yr Thar PET.`;

      // Elevation SVG
      const esvg = d3.select("#rr-elev-svg");
      esvg.selectAll("*").remove();
      const m = { t: 18, r: 16, b: 30, l: 44 };
      const pw = 560 - m.l - m.r;
      const ph = 250 - m.t - m.b;
      const eg = esvg.append("g").attr("transform", `translate(${m.l},${m.t})`);
      const xE = d3.scaleLinear().domain([0, co.total_km]).range([0, pw]);
      const yE = d3.scaleLinear().domain([0, Math.max(100, co.max_elev_m * 1.18)]).range([ph, 0]);
      eg.append("path")
        .datum(co.points)
        .attr("fill", "#D6E7E6")
        .attr("d", d3.area().x((d) => xE(d.dist_km)).y0(ph).y1((d) => yE(d.elev_m)));
      eg.append("path")
        .datum(co.points)
        .attr("fill", "none")
        .attr("stroke", "#1A6B6D")
        .attr("stroke-width", 2.2)
        .attr("d", d3.line().x((d) => xE(d.dist_km)).y((d) => yE(d.elev_m)));
      co.milestones.forEach((ms) => {
        const cx = xE(ms.dist_km);
        const cy = yE(ms.elev_m);
        eg.append("circle").attr("cx", cx).attr("cy", cy).attr("r", 4).attr("fill", "#C0553A");
        eg.append("text")
          .attr("x", Math.min(pw - 55, Math.max(4, cx)))
          .attr("y", Math.max(12, cy - 8))
          .attr("font-size", 9.5)
          .attr("font-weight", 600)
          .attr("fill", "#1F272D")
          .text(ms.name.split(" ")[0]);
      });
      eg.append("g").attr("transform", `translate(0,${ph})`).call(d3.axisBottom(xE).ticks(6).tickFormat((d) => `${d} km`));
      eg.append("g").call(d3.axisLeft(yE).ticks(5).tickFormat((d) => `${d} m`));

      // Delivered cost vs distance SVG
      const dsvg = d3.select("#rr-dist-svg");
      dsvg.selectAll("*").remove();
      const dg = dsvg.append("g").attr("transform", `translate(${m.l},${m.t})`);
      const cps = co.distance_checkpoints;
      const xD = d3.scaleLinear().domain([0, co.total_km]).range([0, pw]);
      const maxCost = d3.max(cps, (c) => c.baseline_2026) || 120;
      const yD = d3.scaleLinear().domain([0, maxCost * 1.1]).range([ph, 0]);
      const lineColors = {
        baseline_2026: "#C0553A",
        solar_flex_2032: "#B58129",
        breakthrough_2040: "#1A6B6D",
        limit_80pct_2045: "#4B7957",
      };
      scenIds.forEach((sid) => {
        const ptsCost = [{ dist_km: 0, val: desal.scenarios[sid].total_coastal_inr_m3 }].concat(
          cps.map((c) => ({ dist_km: c.dist_km, val: c[sid] }))
        );
        dg.append("path")
          .datum(ptsCost)
          .attr("fill", "none")
          .attr("stroke", lineColors[sid])
          .attr("stroke-width", sid === activeScen ? 3.0 : 1.5)
          .attr("stroke-dasharray", sid === activeScen ? null : "4,3")
          .attr("d", d3.line().x((d) => xD(d.dist_km)).y((d) => yD(d.val)));
        const last = ptsCost[ptsCost.length - 1];
        dg.append("text")
          .attr("x", pw - 4)
          .attr("y", yD(last.val) - 4)
          .attr("text-anchor", "end")
          .attr("font-size", 9.5)
          .attr("font-weight", sid === activeScen ? 700 : 500)
          .attr("fill", lineColors[sid])
          .text(`${desal.scenarios[sid].year}: ₹${last.val}`);
      });
      dg.append("g").attr("transform", `translate(0,${ph})`).call(d3.axisBottom(xD).ticks(6).tickFormat((d) => `${d} km`));
      dg.append("g").call(d3.axisLeft(yD).ticks(5).tickFormat((d) => `₹${d}`));
    }

    function renderIndustryPanel() {
      document.querySelector("#rr-industry-table tbody").innerHTML = rrStudy.demand.industries
        .map((ind) => {
          const pct = ind.water_cost_pct_of_value[activeNode][activeScen];
          const badgeCls = pct <= 1.0 ? "badge" : pct <= 3.0 ? "badge warn" : "badge bad";
          const verdict = pct <= 1.0 ? "Trivial" : pct <= 3.0 ? "Viable" : "Unviable";
          return `<tr>
            <td><strong>${ind.name}</strong><br><span style="font-size:12px;color:var(--ink-2)">${ind.unit} (${Math.round(ind.recycle_rate * 100)}% recycled)</span></td>
            <td class="mono">${ind.net_m3_per_unit} m³</td>
            <td class="mono">₹${Number(ind.value_density_inr_per_net_m3).toLocaleString()}/m³</td>
            <td class="mono"><strong>${pct}%</strong> <span class="${badgeCls}">${verdict}</span></td>
            <td class="mono">₹${ind.max_affordable_inr_m3_at_2pct}/m³</td>
            <td style="font-size:12.5px;color:var(--ink-2)"><strong>${ind.target_nodes}</strong><br>${ind.synergy}</td>
          </tr>`;
        })
        .join("");
    }

    function renderUrbanPanel() {
      const agg = rrStudy.demand.aggregate_2045_kutch_rajasthan;
      const aggCards = [
        { k: "2045 Urban + Quasi-Urban", v: `${agg.urban_pop_supported_m} M people` },
        { k: "Urban + Industrial Net", v: `${agg.total_net_mld.toLocaleString()} MLD` },
        { k: "Trunk Flow / Annual", v: `${agg.total_flow_m3_s} m³/s · ${agg.total_bcm_yr} BCM` },
        { k: "5m Trunks Required", v: `${agg.equivalent_5m_trunks_at_25m3s} trunks` },
        { k: "Dedicated Solar Needed", v: `${agg.dedicated_solar_gw_needed} GW (${agg.annual_energy_twh} TWh)` },
        { k: "Share of Khavda 30 GW", v: `${agg.share_of_khavda_30gw_park_pct}%` },
      ];
      document.getElementById("rr-agg-stats").innerHTML = aggCards
        .map((s) => `<div class="stat-mini"><div class="k">${s.k}</div><div class="v">${s.v}</div></div>`)
        .join("");

      document.getElementById("rr-urban-cards").innerHTML = rrStudy.demand.urban_archetypes
        .map((u) => {
          const bill = u.hh_monthly_makeup_bill_inr[activeScen];
          return `<div class="proj-card">
            <div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline">
              <h3>${u.name}</h3>
              <span class="badge">${u.reuse_pct}% reuse</span>
            </div>
            <p>${u.location_note}</p>
            <div class="chip-list">
              <span class="chip">Net: ${u.net_desal_makeup_lpcd} LPCD</span>
              <span class="chip">HH Bill: ₹${bill}/mo</span>
              <span class="chip">Agri Return: ${u.peri_urban_agri_return_mld_per_1m} MLD/1M</span>
            </div>
          </div>`;
        })
        .join("");
    }

    function renderAllRR() {
      renderDesalPanel();
      renderCorridorPanel();
      renderIndustryPanel();
      renderUrbanPanel();
    }

    // Bind pills
    const scenBar = document.getElementById("rr-scen-pills");
    scenBar.innerHTML = scenIds
      .map((id) => `<button class="pill${id === activeScen ? " active" : ""}" data-id="${id}" type="button">${desal.scenarios[id].label}</button>`)
      .join("");
    scenBar.querySelectorAll(".pill").forEach((b) =>
      b.addEventListener("click", () => {
        activeScen = b.dataset.id;
        scenBar.querySelectorAll(".pill").forEach((x) => x.classList.toggle("active", x.dataset.id === activeScen));
        renderAllRR();
      })
    );

    const corrBar = document.getElementById("rr-corr-pills");
    corrBar.innerHTML = corrIds
      .map((id) => `<button class="pill${id === activeCorr ? " active" : ""}" data-id="${id}" type="button">${rrStudy.corridors[id].name}</button>`)
      .join("");
    corrBar.querySelectorAll(".pill").forEach((b) =>
      b.addEventListener("click", () => {
        activeCorr = b.dataset.id;
        corrBar.querySelectorAll(".pill").forEach((x) => x.classList.toggle("active", x.dataset.id === activeCorr));
        renderCorridorPanel();
      })
    );

    const nodeBar = document.getElementById("rr-node-pills");
    nodeBar.innerHTML = nodeIds
      .map((id) => `<button class="pill${id === activeNode ? " active" : ""}" data-id="${id}" type="button">${rrStudy.demand.delivery_price_nodes[id].label}</button>`)
      .join("");
    nodeBar.querySelectorAll(".pill").forEach((b) =>
      b.addEventListener("click", () => {
        activeNode = b.dataset.id;
        nodeBar.querySelectorAll(".pill").forEach((x) => x.classList.toggle("active", x.dataset.id === activeNode));
        renderIndustryPanel();
      })
    );

    renderAllRR();
  }
})();
