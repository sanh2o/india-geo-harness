(async function () {
  const [catchmentData, corridorData, tenderData] = await Promise.all([
    fetch("data/civic_catchment_index.json").then((r) => r.json()).catch(() => null),
    fetch("data/corridor_videos.json").then((r) => r.json()).catch(() => null),
    fetch("data/tender_pilot.json").then((r) => r.json()).catch(() => null),
  ]);

  if (!catchmentData) {
    const titleEl = document.getElementById("ci-title");
    if (titleEl) titleEl.textContent = "Civic layers data unavailable";
    return;
  }

  const MAP_W = 680;
  const MAP_H = 720;
  const LON_MIN = 67.8;
  const LON_MAX = 97.6;
  const LAT_MIN = 6.2;
  const LAT_MAX = 37.4;

  // Web Mercator projection fitted cleanly to India
  const mercY = (lat) => Math.log(Math.tan(Math.PI / 4 + (lat * Math.PI) / 360));
  const MERC_Y_MAX = mercY(LAT_MAX);
  const MERC_Y_MIN = mercY(LAT_MIN);

  // Uniform aspect-preserving scale in Web Mercator
  const spanX = ((LON_MAX - LON_MIN) * Math.PI) / 180;
  const spanY = MERC_Y_MAX - MERC_Y_MIN;
  const scaleBase = Math.min((MAP_W - 28) / spanX, (MAP_H - 28) / spanY);
  const offsetX = (MAP_W - spanX * scaleBase) / 2;
  const offsetY = (MAP_H - spanY * scaleBase) / 2;

  function projX(lon) {
    return offsetX + (((lon - LON_MIN) * Math.PI) / 180) * scaleBase;
  }
  function projY(lat) {
    return offsetY + (MERC_Y_MAX - mercY(lat)) * scaleBase;
  }
  function invProj(x, y) {
    const lon = LON_MIN + (((x - offsetX) / scaleBase) * 180) / Math.PI;
    const my = MERC_Y_MAX - (y - offsetY) / scaleBase;
    const lat = ((2 * Math.atan(Math.exp(my)) - Math.PI / 2) * 180) / Math.PI;
    return [lat, lon];
  }

  function haversineKm(lat1, lon1, lat2, lon2) {
    const R = 6371.0088;
    const p1 = (lat1 * Math.PI) / 180;
    const p2 = (lat2 * Math.PI) / 180;
    const dp = ((lat2 - lat1) * Math.PI) / 180;
    const dl = ((lon2 - lon1) * Math.PI) / 180;
    const a = Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(a)));
  }

  function ringToPath(flat) {
    let d = "";
    for (let i = 0; i < flat.length; i += 2) {
      const x = projX(flat[i] / 1000).toFixed(1);
      const y = projY(flat[i + 1] / 1000).toFixed(1);
      d += (i === 0 ? "M" : "L") + x + "," + y;
    }
    return d + "Z";
  }

  function polyToPath(rings) {
    return rings.map(ringToPath).join(" ");
  }

  function pointInRing(lon1k, lat1k, flat) {
    let inside = false;
    const n = flat.length;
    for (let i = 0, j = n - 2; i < n; j = i, i += 2) {
      const xi = flat[i], yi = flat[i + 1];
      const xj = flat[j], yj = flat[j + 1];
      const intersect = yi > lat1k !== yj > lat1k && lon1k < ((xj - xi) * (lat1k - yi)) / (yj - yi + 1e-9) + xi;
      if (intersect) inside = !inside;
    }
    return inside;
  }

  function pointInFeature(lon1k, lat1k, feat) {
    const b = feat.b;
    if (lon1k < b[0] || lon1k > b[2] || lat1k < b[1] || lat1k > b[3]) return false;
    for (const r of feat.r) {
      if (pointInRing(lon1k, lat1k, r)) return true;
    }
    return false;
  }

  function minDistToFeatureKm(lat, lon, feat) {
    // Fast boundary vertex distance check (accurate to ~2 km at 0.02 deg simplification)
    let best = Infinity;
    for (const r of feat.r) {
      for (let i = 0; i < r.length; i += 2) {
        const d = haversineKm(lat, lon, r[i + 1] / 1000, r[i] / 1000);
        if (d < best) best = d;
      }
    }
    return +best.toFixed(1);
  }

  function resolveClientCatchment(lat, lon, landmarkMatch) {
    if (landmarkMatch) {
      return {
        sourceMode: "exact_precomputed_python",
        title: landmarkMatch.title,
        why: landmarkMatch.why_interesting,
        lat: landmarkMatch.lat,
        lon: landmarkMatch.lon,
        is_in: landmarkMatch.resolved.is_in,
        is_not_in: landmarkMatch.resolved.is_not_in,
        infra: landmarkMatch.resolved.infrastructure_context,
        caveats: landmarkMatch.resolved.caveats,
      };
    }

    const lon1k = lon * 1000;
    const lat1k = lat * 1000;

    // 1. District
    let hitDist = null;
    let hitDistIdx = -1;
    for (let i = 0; i < catchmentData.districts.length; i++) {
      if (pointInFeature(lon1k, lat1k, catchmentData.districts[i])) {
        hitDist = catchmentData.districts[i];
        hitDistIdx = i;
        break;
      }
    }

    // Nearby districts (sorted by bbox/centroid proximity then boundary vertex dist)
    const distCands = [];
    for (let i = 0; i < catchmentData.districts.length; i++) {
      if (i === hitDistIdx) continue;
      const f = catchmentData.districts[i];
      const b = f.b;
      if (lon1k < b[0] - 1500 || lon1k > b[2] + 1500 || lat1k < b[1] - 1500 || lat1k > b[3] + 1500) continue;
      distCands.push({ idx: i, f, dist_km: minDistToFeatureKm(lat, lon, f) });
    }
    distCands.sort((a, b) => a.dist_km - b.dist_km);

    let coastalNote = null;
    let distObj = null;
    let stateName = hitDist ? hitDist.s : null;
    if (hitDist) {
      distObj = {
        district: hitDist.d,
        state_2011: hitDist.s,
        census_code: hitDist.c,
        match_type: "exact_polygon",
        vintage: "Census 2011",
      };
    } else if (distCands.length && distCands[0].dist_km <= 12) {
      const nd = distCands.shift();
      stateName = nd.f.s;
      coastalNote = `Point lies ~${nd.dist_km} km outside the simplified 2011 Census shoreline polygon (nearest: ${nd.f.d}, ${nd.f.s}) — typical of reclaimed coastal corridors, sea bridges, or shoreline generalization.`;
      distObj = {
        district: null,
        nearest_district: nd.f.d,
        nearest_state_2011: nd.f.s,
        distance_to_shoreline_km: nd.dist_km,
        match_type: "outside_2011_shoreline_polygon",
        vintage: "Census 2011",
      };
    }

    const adjDistricts = distCands.slice(0, 4).map((x) => ({
      district: x.f.d,
      state_2011: x.f.s,
      distance_km: x.dist_km,
      idx: x.idx,
    }));

    // Nearby other states within 60 km
    const seenSt = new Set(stateName ? [stateName] : []);
    const adjStates = [];
    for (const x of distCands) {
      if (x.dist_km > 60) break;
      if (!seenSt.has(x.f.s)) {
        seenSt.add(x.f.s);
        adjStates.push({ state: x.f.s, distance_km: x.dist_km });
      }
      if (adjStates.length >= 3) break;
    }

    // 2. Parliamentary Constituency
    let hitPc = null;
    let hitPcIdx = -1;
    for (let i = 0; i < catchmentData.pcs.length; i++) {
      if (pointInFeature(lon1k, lat1k, catchmentData.pcs[i])) {
        hitPc = catchmentData.pcs[i];
        hitPcIdx = i;
        break;
      }
    }
    const pcCands = [];
    for (let i = 0; i < catchmentData.pcs.length; i++) {
      if (i === hitPcIdx) continue;
      const f = catchmentData.pcs[i];
      const b = f.b;
      if (lon1k < b[0] - 1500 || lon1k > b[2] + 1500 || lat1k < b[1] - 1500 || lat1k > b[3] + 1500) continue;
      pcCands.push({ f, dist_km: minDistToFeatureKm(lat, lon, f) });
    }
    pcCands.sort((a, b) => a.dist_km - b.dist_km);

    // 3. SOI 1:50K exact 15' grid lookup
    const soiKey = `${Math.floor(lat * 4)},${Math.floor(lon * 4)}`;
    const soiHit = catchmentData.soi_50k_grid[soiKey] || null;

    // 4. Assembly Constituency bbox/centroid candidate lookup
    const acHits = [];
    for (const row of catchmentData.acs_index) {
      if (lon1k >= row[7] && lon1k <= row[9] && lat1k >= row[8] && lat1k <= row[10]) {
        const d = haversineKm(lat, lon, row[6] / 1000, row[5] / 1000);
        acHits.push({ row, d });
      }
    }
    acHits.sort((a, b) => a.d - b.d);
    const acTop = acHits.length ? acHits[0].row : null;

    // 5. Administrative Division (via matched district -> 16-state DataMeet bundle)
    const divName = hitDist ? hitDist.v : null;
    const divObj = divName
      ? { division: divName, state: stateName, coverage_status: "resolved_from_datameet_divisions" }
      : {
          division: null,
          state: stateName,
          coverage_status: stateName
            ? "missing_in_open_data — DataMeet divisions covers 16 states only; NOT guessed"
            : "outside_covered_division_polygons",
        };

    // 6. OSM 0.5-deg context grid
    const gKey = `${Math.floor(lat * 2)},${Math.floor(lon * 2)}`;
    const cell = catchmentData.osm_grid_half_deg[gKey] || {};

    const caveats = [
      "Official polygon != real-world jurisdiction: administrative boundaries evolve faster than open shapefiles, and on-ground agency responsibility (NHAI vs PWD vs ULB) often differs from map labels.",
    ];
    if (stateName && catchmentData.vintage_notes[stateName]) {
      caveats.push(`District vintage (${stateName}): ${catchmentData.vintage_notes[stateName]}`);
    }
    if (coastalNote) caveats.push(coastalNote);

    return {
      sourceMode: "browser_client_index",
      title: `Custom Pin (${lat.toFixed(4)}°N, ${lon.toFixed(4)}°E)`,
      why: "Resolved live in-browser against 641 DataMeet districts, 543 Lok Sabha PCs, 5,112 SOI 50K sheets, and 0.5° OSM context grid.",
      lat,
      lon,
      hitDistIdx,
      adjDistIndices: adjDistricts.map((x) => x.idx),
      is_in: {
        state: stateName,
        district_census_2011: distObj,
        parliamentary_constituency_2019: hitPc
          ? { pc_name: hitPc.n, pc_no: hitPc.no, state: hitPc.s, category: hitPc.cat, wikidata_qid: hitPc.q, vintage: "ECI 2019" }
          : null,
        assembly_constituency: acTop
          ? {
              ac_name: `${acTop[0]} (bbox candidate)`,
              ac_no: acTop[1],
              pc_name_in_ac_layer: acTop[3],
              state: acTop[2],
              delimitation_status: acTop[4] || "Verify exact polygon via CLI",
            }
          : null,
        administrative_division: divObj,
        soi_50k_toposheet: soiHit
          ? { sheet_no: soiHit[0], utm_zone: soiHit[1], sheet_250k: soiHit[2], scale: "1:50,000 (WGS84 OSM)" }
          : null,
      },
      is_not_in: {
        adjacent_districts: adjDistricts,
        adjacent_parliamentary_constituencies: pcCands.slice(0, 3).map((x) => ({
          pc_name: x.f.n,
          state: x.f.s,
          distance_km: x.dist_km,
        })),
        nearby_other_states_within_60km: adjStates,
      },
      infra: {
        grid_mode: true,
        nh: cell.nh || [],
        rail_ops: cell.ro || [],
        hubs: cell.hb || [],
        rivers: cell.rv || [],
        forests: cell.pf || [],
        substations: cell.ss || 0,
      },
      caveats,
    };
  }

  // ===== Build Interactive Civic SVG Map + Optional OSM Slippy Tiles =====
  const svg = d3.select("#civic-map-svg");
  const rootG = svg.append("g").attr("id", "civic-zoom-root");
  const distG = rootG.append("g").attr("class", "layer-districts");
  const pcG = rootG.append("g").attr("class", "layer-pcs").style("display", "none");
  const highlightG = rootG.append("g").attr("class", "layer-highlights");
  const corridorG = rootG.append("g").attr("class", "layer-corridors");
  const tenderG = rootG.append("g").attr("class", "layer-tenders");
  const pinG = rootG.append("g").attr("class", "layer-pin");

  // Draw 641 Districts
  distG
    .selectAll("path")
    .data(catchmentData.districts)
    .join("path")
    .attr("d", (d) => polyToPath(d.r))
    .attr("fill", "#ECE8DE")
    .attr("fill-opacity", 0.72)
    .attr("stroke", "#7E888E")
    .attr("stroke-width", 0.45)
    .on("mouseenter", function (ev, d) {
      d3.select(this).attr("fill", "#DCE6E4");
      document.getElementById("civic-hover-readout").textContent =
        `${d.d}, ${d.s}${d.v ? ` · ${d.v}` : " · Division absent in open data"}`;
    })
    .on("mouseleave", function () {
      d3.select(this).attr("fill", "#ECE8DE");
    });

  // Draw 543 Parliamentary Constituencies (toggled off by default)
  pcG
    .selectAll("path")
    .data(catchmentData.pcs)
    .join("path")
    .attr("d", (d) => polyToPath(d.r))
    .attr("fill", "none")
    .attr("stroke", "#445B7E")
    .attr("stroke-width", 0.75)
    .attr("stroke-opacity", 0.7);

  // Draw Layer C Video Corridors
  if (corridorData && Array.isArray(corridorData.corridors)) {
    const lineGen = d3
      .line()
      .x((pt) => projX(pt[0]))
      .y((pt) => projY(pt[1]));
    corridorData.corridors.forEach((c) => {
      corridorG
        .append("path")
        .datum(c.geometry)
        .attr("d", lineGen)
        .attr("fill", "none")
        .attr("stroke", c.color)
        .attr("stroke-width", 2.4)
        .attr("stroke-linecap", "round")
        .attr("stroke-opacity", 0.9)
        .style("cursor", "pointer")
        .on("click", (ev) => {
          ev.stopPropagation();
          const mid = c.video_slots[0];
          if (mid) {
            inspectCoordinate(mid.lat, mid.lon, null, true);
            focusCorridorOnMap(c);
          }
        })
        .append("title")
        .text(`${c.name} (${c.length_km} km · ${c.agency})`);
    });
  }

  // Draw Layer B Tender Pilot Pins (Ochre diamonds — scaled cleanly on zoom)
  if (tenderData && Array.isArray(tenderData.records)) {
    tenderData.records.forEach((rec) => {
      const tx = projX(rec.lon);
      const ty = projY(rec.lat);
      tenderG
        .append("path")
        .attr("class", "tender-diamond")
        .attr("data-x", tx)
        .attr("data-y", ty)
        .attr("d", "M0,-5 L5,0 L0,5 L-5,0 Z")
        .attr("transform", `translate(${tx},${ty})`)
        .attr("fill", "#B58129")
        .attr("stroke", "#1F272D")
        .attr("stroke-width", 0.9)
        .style("cursor", "pointer")
        .on("click", (ev) => {
          ev.stopPropagation();
          inspectCoordinate(rec.lat, rec.lon, null, true);
        })
        .append("title")
        .text(`${rec.record_id}: ${rec.work_title}`);
    });
  }

  // Optional OSM Slippy Tile Canvas Renderer (graceful silent fallback when offline)
  const osmCanvas = document.getElementById("civic-osm-canvas");
  const osmCtx = osmCanvas.getContext("2d");
  const tileCache = new Map();
  let currentTransform = d3.zoomIdentity;

  function renderOsmTiles() {
    osmCtx.clearRect(0, 0, MAP_W, MAP_H);
    const enabled = document.getElementById("toggle-osm-tiles").checked;
    if (!enabled) return;

    const k = currentTransform.k;
    const z = Math.max(4, Math.min(12, Math.round(4.5 + Math.log2(k))));
    const n = 2 ** z;

    const [latTL, lonTL] = invProj(
      (0 - currentTransform.x) / k,
      (0 - currentTransform.y) / k
    );
    const [latBR, lonBR] = invProj(
      (MAP_W - currentTransform.x) / k,
      (MAP_H - currentTransform.y) / k
    );

    const lonToTileX = (lo) => Math.floor(((lo + 180) / 360) * n);
    const latToTileY = (la) => {
      const r = (la * Math.PI) / 180;
      return Math.floor(((1 - Math.log(Math.tan(r) + 1 / Math.cos(r)) / Math.PI) / 2) * n);
    };
    const tileXToLon = (tx) => (tx / n) * 360 - 180;
    const tileYToLat = (ty) => (Math.atan(Math.sinh(Math.PI * (1 - (2 * ty) / n))) * 180) / Math.PI;

    const txMin = Math.max(0, lonToTileX(Math.min(lonTL, lonBR)));
    const txMax = Math.min(n - 1, lonToTileX(Math.max(lonTL, lonBR)));
    const tyMin = Math.max(0, latToTileY(Math.max(latTL, latBR)));
    const tyMax = Math.min(n - 1, latToTileY(Math.min(latTL, latBR)));

    if ((txMax - txMin + 1) * (tyMax - tyMin + 1) > 42) return;

    for (let tx = txMin; tx <= txMax; tx++) {
      for (let ty = tyMin; ty <= tyMax; ty++) {
        const x0 = currentTransform.applyX(projX(tileXToLon(tx)));
        const x1 = currentTransform.applyX(projX(tileXToLon(tx + 1)));
        const y0 = currentTransform.applyY(projY(tileYToLat(ty)));
        const y1 = currentTransform.applyY(projY(tileYToLat(ty + 1)));
        const key = `${z}/${tx}/${ty}`;
        let entry = tileCache.get(key);
        if (!entry) {
          const img = new Image();
          img.crossOrigin = "anonymous";
          entry = { img, loaded: false, failed: false };
          img.onload = () => {
            entry.loaded = true;
            renderOsmTiles();
          };
          img.onerror = () => {
            entry.failed = true;
          };
          img.src = `https://tile.openstreetmap.org/${z}/${tx}/${ty}.png`;
          tileCache.set(key, entry);
        }
        if (entry.loaded) {
          osmCtx.drawImage(entry.img, x0, y0, x1 - x0 + 0.6, y1 - y0 + 0.6);
        }
      }
    }
  }

  // Zoom behavior
  const zoom = d3
    .zoom()
    .scaleExtent([1, 18])
    .on("zoom", (ev) => {
      currentTransform = ev.transform;
      rootG.attr("transform", ev.transform);
      const invK = 1 / Math.sqrt(ev.transform.k);
      const markerScale = 1 / ev.transform.k;
      distG.selectAll("path").attr("stroke-width", 0.45 * invK);
      corridorG.selectAll("path").attr("stroke-width", 2.4 * invK);
      tenderG.selectAll(".tender-diamond").each(function () {
        const el = d3.select(this);
        el.attr("transform", `translate(${el.attr("data-x")},${el.attr("data-y")}) scale(${markerScale * 1.15})`);
      });
      pinG.selectAll(".pin-group").each(function () {
        const el = d3.select(this);
        el.attr("transform", `translate(${el.attr("data-x")},${el.attr("data-y")}) scale(${markerScale})`);
      });
      renderOsmTiles();
    });
  svg.call(zoom);

  function zoomToLatLon(lat, lon, scale) {
    const px = projX(lon);
    const py = projY(lat);
    const t = d3.zoomIdentity.translate(MAP_W / 2 - px * scale, MAP_H / 2 - py * scale).scale(scale);
    svg.transition().duration(420).call(zoom.transform, t);
  }

  function focusCorridorOnMap(corridor) {
    const lons = corridor.geometry.map((p) => p[0]);
    const lats = corridor.geometry.map((p) => p[1]);
    const midLon = (Math.min(...lons) + Math.max(...lons)) / 2;
    const midLat = (Math.min(...lats) + Math.max(...lats)) / 2;
    const span = Math.max(Math.max(...lons) - Math.min(...lons), Math.max(...lats) - Math.min(...lats), 0.35);
    const targetScale = Math.max(2.2, Math.min(11, 14 / span));
    zoomToLatLon(midLat, midLon, targetScale);
  }

  document.getElementById("civic-zoom-in").addEventListener("click", () => svg.transition().duration(250).call(zoom.scaleBy, 1.6));
  document.getElementById("civic-zoom-out").addEventListener("click", () => svg.transition().duration(250).call(zoom.scaleBy, 1 / 1.6));
  document.getElementById("civic-zoom-reset").addEventListener("click", () => svg.transition().duration(350).call(zoom.transform, d3.zoomIdentity));

  // Layer visibility toggles
  document.getElementById("toggle-districts").addEventListener("change", (e) => distG.style("display", e.target.checked ? null : "none"));
  document.getElementById("toggle-pcs").addEventListener("change", (e) => pcG.style("display", e.target.checked ? null : "none"));
  document.getElementById("toggle-corridors").addEventListener("change", (e) => corridorG.style("display", e.target.checked ? null : "none"));
  document.getElementById("toggle-tenders").addEventListener("change", (e) => tenderG.style("display", e.target.checked ? null : "none"));
  document.getElementById("toggle-osm-tiles").addEventListener("change", () => {
    distG.selectAll("path").attr("fill-opacity", document.getElementById("toggle-osm-tiles").checked ? 0.25 : 0.72);
    renderOsmTiles();
  });

  // Click on map to resolve arbitrary lat/lon
  svg.on("click", (ev) => {
    const [sx, sy] = d3.pointer(ev, svg.node());
    const [ux, uy] = currentTransform.invert([sx, sy]);
    const [lat, lon] = invProj(ux, uy);
    if (lat < 5.5 || lat > 38.0 || lon < 67.0 || lon > 98.0) return;
    inspectCoordinate(lat, lon, null, false);
  });

  function renderInspector(res) {
    document.getElementById("civic-lat-input").value = res.lat.toFixed(4);
    document.getElementById("civic-lon-input").value = res.lon.toFixed(4);
    document.getElementById("civic-pin-readout").textContent = `Pin: ${res.lat.toFixed(4)}°N, ${res.lon.toFixed(4)}°E`;
    document.getElementById("ci-title").textContent = res.title;
    document.getElementById("ci-subtitle").textContent =
      res.sourceMode === "exact_precomputed_python"
        ? "Full Unsimplified Layer A Resolution (Python Shapefile + OSM Spine)"
        : "Live In-Browser Layer A Resolution (Simplified 641 Districts / 543 PCs / SOI 50K)";
    document.getElementById("ci-why").textContent = res.why;

    const dist = res.is_in.district_census_2011;
    const badgeEl = document.getElementById("ci-match-badge");
    if (dist && dist.match_type === "exact_polygon") {
      badgeEl.className = "badge";
      badgeEl.textContent = "Exact Polygon Match";
    } else if (dist && dist.match_type === "outside_2011_shoreline_polygon") {
      badgeEl.className = "badge warn";
      badgeEl.textContent = "Outside 2011 Shoreline";
    } else {
      badgeEl.className = "badge bad";
      badgeEl.textContent = "Outside India Polygons";
    }

    // 1. IS IN cards
    const pc = res.is_in.parliamentary_constituency_2019;
    const ac = res.is_in.assembly_constituency;
    const div = res.is_in.administrative_division;
    const soi = res.is_in.soi_50k_toposheet;

    const distVal = dist
      ? dist.district
        ? `${dist.district}`
        : `Outside 2011 coast (~${dist.distance_to_shoreline_km} km from ${dist.nearest_district})`
      : "Not inside India 2011 district polygon";
    const distMeta = dist
      ? dist.district
        ? `Census 2011 code: ${dist.census_code || "—"} · ${dist.state_2011}`
        : `Nearest 2011 state: ${dist.nearest_state_2011}`
      : "Verify coordinates";

    const pcVal = pc ? `${pc.pc_name} (#${pc.pc_no || "—"})` : "Not resolved";
    const pcMeta = pc
      ? `${pc.state} · ${pc.category || "GEN"}${pc.wikidata_qid ? ` · <a href="https://www.wikidata.org/wiki/${pc.wikidata_qid}" target="_blank" rel="noopener">${pc.wikidata_qid}</a>` : ""}`
      : "Outside 2019 PC polygons";

    const acVal = ac ? `${ac.ac_name}` : "Not resolved in browser index";
    const acMeta = ac ? `AC #${ac.ac_no || "—"} · ${ac.delimitation_status || "DataMeet ECI"}` : "Run local CLI for full AC polygon";

    const divVal = div && div.division ? div.division : "Missing in open public data";
    const divMeta =
      div && div.division
        ? `${div.state} (DataMeet 16-state open divisions)`
        : `<span class="badge warn">NOT guessed</span> 16/36 states covered in DataMeet`;

    const soiVal = soi ? `${soi.sheet_no} (UTM ${soi.utm_zone}N)` : "Outside SOI 50K sheet grid";
    const soiMeta = soi ? `250K parent: ${soi.sheet_250k} · 1:50,000 WGS84` : "Check offshore/border coords";

    const kvItems = [
      { k: "State / UT (DataMeet)", v: res.is_in.state || "Outside land polygon", m: "Admin2 WGS84 snapshot" },
      { k: "District (Census 2011)", v: distVal, m: distMeta },
      { k: "Lok Sabha PC (2019)", v: pcVal, m: pcMeta },
      { k: "Vidhan Sabha AC", v: acVal, m: acMeta },
      { k: "Administrative Division", v: divVal, m: divMeta },
      { k: "Survey of India 1:50K", v: soiVal, m: soiMeta },
    ];
    document.getElementById("ci-is-in").innerHTML = kvItems
      .map((x) => `<div class="ci-kv"><div class="k">${x.k}</div><div class="v">${x.v}</div><div class="m">${x.m}</div></div>`)
      .join("");

    // 2. IS NOT IN excluded neighbors
    const adjD = res.is_not_in.adjacent_districts || [];
    const adjP = res.is_not_in.adjacent_parliamentary_constituencies || [];
    const adjS = res.is_not_in.nearby_other_states_within_60km || [];
    let notHtml = "";
    if (adjD.length) {
      notHtml += `<div style="font-size:12px;color:var(--ink-2);margin-bottom:4px"><strong>NOT in adjacent Districts:</strong></div><div class="not-in-list">`;
      notHtml += adjD.map((d) => `<span class="not-in-pill">&times; ${d.district} (${d.state_2011}) &middot; ${d.distance_km} km</span>`).join("");
      notHtml += `</div>`;
    }
    if (adjP.length) {
      notHtml += `<div style="font-size:12px;color:var(--ink-2);margin:6px 0 4px"><strong>NOT in adjacent Lok Sabha PCs:</strong></div><div class="not-in-list">`;
      notHtml += adjP.map((p) => `<span class="not-in-pill">&times; ${p.pc_name} &middot; ${p.distance_km} km</span>`).join("");
      notHtml += `</div>`;
    }
    if (adjS.length) {
      notHtml += `<div style="font-size:12px;color:var(--ink-2);margin:6px 0 4px"><strong>NOT in nearby other States (&le;60 km):</strong></div><div class="not-in-list">`;
      notHtml += adjS.map((s) => `<span class="not-in-pill">&times; ${s.state} &middot; ${s.distance_km} km</span>`).join("");
      notHtml += `</div>`;
    }
    if (!notHtml) notHtml = `<div style="font-size:12.5px;color:var(--muted)">No adjacent polygons within search radius.</div>`;
    document.getElementById("ci-is-not-in").innerHTML = notHtml;

    // 3. Infrastructure context
    const infra = res.infra || {};
    let infraHtml = "";
    if (infra.grid_mode) {
      const chips = [];
      if (infra.nh.length) chips.push(`NH/Trunk: ${infra.nh.join(", ")}`);
      if (infra.rail_ops.length) chips.push(`Rail Zone: ${infra.rail_ops.join(", ")}`);
      if (infra.hubs.length) chips.push(`Hubs: ${infra.hubs.join("; ")}`);
      if (infra.rivers.length) chips.push(`Waterways: ${infra.rivers.join(", ")}`);
      if (infra.forests.length) chips.push(`Forests/Reserves: ${infra.forests.join(", ")}`);
      if (infra.substations) chips.push(`Substations in 0.5° cell: ${infra.substations}`);
      infraHtml = chips.length
        ? `<div class="chip-list">${chips.map((c) => `<span class="chip">${c}</span>`).join("")}</div>`
        : `<div style="font-size:12px;color:var(--muted)">No OSM spine features in this 0.5° cell.</div>`;
    } else {
      const chips = [];
      if ((infra.nearest_nh_corridors || []).length) {
        chips.push(`NH: ${infra.nearest_nh_corridors.map((x) => `${x.ref} (${x.distance_km} km)`).join(", ")}`);
      }
      if ((infra.nearest_rail_hubs || []).length) {
        chips.push(`Rail Hub: ${infra.nearest_rail_hubs.slice(0, 2).map((x) => `${x.name}${x.operator ? ` [${x.operator}]` : ""} (${x.distance_km} km)`).join(", ")}`);
      }
      if ((infra.nearest_waterways || []).length) {
        chips.push(`Waterway: ${infra.nearest_waterways.slice(0, 2).map((x) => `${x.name} (${x.distance_km} km)`).join(", ")}`);
      }
      if ((infra.nearest_protected_forests || []).length) {
        const pf = infra.nearest_protected_forests[0];
        chips.push(`Protected/Green: ${pf.name} (${pf.distance_km} km)`);
      }
      infraHtml = chips.length
        ? `<div class="chip-list">${chips.map((c) => `<span class="chip">${c}</span>`).join("")}</div>`
        : `<div style="font-size:12px;color:var(--muted)">No OSM spine features within 20 km.</div>`;
    }
    document.getElementById("ci-infra").innerHTML = infraHtml;

    // Caveats + CLI hint
    document.getElementById("ci-caveats").innerHTML =
      `<strong>Official &ne; Real World:</strong> ` + (res.caveats || []).map((c) => `<span>${c}</span>`).join(" ");
    document.getElementById("ci-cli-hint").textContent =
      `CLI: python3 -m geoharness catchment ${res.lat.toFixed(4)} ${res.lon.toFixed(4)}`;

    // Highlight map polygons (IS IN = Teal, IS NOT IN = Dashed Terracotta) + Pin
    highlightG.selectAll("*").remove();
    pinG.selectAll("*").remove();

    const matchedDistName = dist && dist.district ? dist.district : null;
    const matchedStateName = dist && dist.state_2011 ? dist.state_2011 : null;
    const adjNames = new Set(adjD.map((x) => `${x.district}|${x.state_2011}`));

    catchmentData.districts.forEach((f) => {
      if (matchedDistName && f.d === matchedDistName && f.s === matchedStateName) {
        highlightG
          .append("path")
          .attr("d", polyToPath(f.r))
          .attr("fill", "rgba(26, 107, 109, 0.30)")
          .attr("stroke", "#1A6B6D")
          .attr("stroke-width", 1.8 / Math.sqrt(currentTransform.k))
          .style("pointer-events", "none");
      } else if (adjNames.has(`${f.d}|${f.s}`)) {
        highlightG
          .append("path")
          .attr("d", polyToPath(f.r))
          .attr("fill", "rgba(192, 85, 58, 0.08)")
          .attr("stroke", "#C0553A")
          .attr("stroke-width", 1.3 / Math.sqrt(currentTransform.k))
          .attr("stroke-dasharray", "4,2")
          .style("pointer-events", "none");
      }
    });

    const px = projX(res.lon);
    const py = projY(res.lat);
    const pg = pinG
      .append("g")
      .attr("class", "pin-group")
      .attr("data-x", px)
      .attr("data-y", py)
      .attr("transform", `translate(${px},${py}) scale(${1 / currentTransform.k})`);
    pg.append("circle").attr("cx", 0).attr("cy", 0).attr("r", 9).attr("fill", "rgba(192, 85, 58, 0.25)");
    pg.append("circle").attr("cx", 0).attr("cy", 0).attr("r", 4.5).attr("fill", "#C0553A").attr("stroke", "#fff").attr("stroke-width", 1.5);
  }

  function inspectCoordinate(lat, lon, landmarkObj, doZoom) {
    const res = resolveClientCatchment(lat, lon, landmarkObj);
    renderInspector(res);
    if (doZoom) zoomToLatLon(lat, lon, 6.2);
  }

  // Populate Landmarks dropdown
  const lmSelect = document.getElementById("civic-landmark-select");
  lmSelect.innerHTML = catchmentData.landmarks
    .map((lm) => `<option value="${lm.id}">${lm.title}</option>`)
    .join("");
  lmSelect.addEventListener("change", () => {
    const lm = catchmentData.landmarks.find((x) => x.id === lmSelect.value);
    if (lm) inspectCoordinate(lm.lat, lm.lon, lm, true);
  });

  document.getElementById("civic-resolve-btn").addEventListener("click", () => {
    const la = parseFloat(document.getElementById("civic-lat-input").value);
    const lo = parseFloat(document.getElementById("civic-lon-input").value);
    if (!Number.isFinite(la) || !Number.isFinite(lo)) return;
    inspectCoordinate(la, lo, null, true);
  });

  // Render Absence Ledger (Missing in Open Public Data — NOT Guessed)
  document.getElementById("civic-absence-grid").innerHTML = (catchmentData.missing_in_open_data || [])
    .map(
      (m) => `<div class="absence-card">
        <div style="display:flex;justify-content:space-between;gap:8px;align-items:baseline">
          <h3>${m.layer}</h3>
          <span class="badge bad">NOT Guessed</span>
        </div>
        <p>${m.why_missing}</p>
        <p style="font-size:12px;color:var(--teal)"><strong>How to verify:</strong> ${m.how_to_verify}</p>
      </div>`
    )
    .join("");

  // ===== Render Layer C: Geostamped Infrastructure Video Corridors =====
  if (corridorData) {
    document.getElementById("corridor-policy-banner").innerHTML =
      `<strong>Creator Attribution &amp; Honesty Policy:</strong> ${corridorData.attribution_policy}`;

    let activeCreator = "all";
    const filterBar = document.getElementById("corridor-creator-filters");
    const creatorButtons = [{ id: "all", name: `All Corridors (${corridorData.corridors.length})` }].concat(
      corridorData.creators.map((c) => ({ id: c.id, name: c.name }))
    );

    function renderCorridorCards() {
      const filtered = corridorData.corridors
        .map((c) => {
          const slots =
            activeCreator === "all"
              ? c.video_slots
              : c.video_slots.filter((s) => s.creator_id === activeCreator);
          return { ...c, video_slots: slots };
        })
        .filter((c) => c.video_slots.length > 0);

      document.getElementById("corridor-cards").innerHTML = filtered
        .map(
          (c) => `<div class="corridor-card" style="border-top:4px solid ${c.color}">
            <div class="corridor-card-head">
              <h3>${c.name}</h3>
              <button class="pill btn-focus-corr" data-corr="${c.id}" type="button">Focus Map</button>
            </div>
            <div class="corridor-meta">${c.agency} &middot; ${c.states.join(", ")} &middot; ~${c.length_km} km &middot; ${c.mode.replace(/_/g, " ")}</div>
            <div class="slot-list">
              ${c.video_slots
                .map(
                  (s) => `<div class="slot-row">
                    <div class="slot-row-top">
                      <strong>${s.segment_title}</strong>
                      <span class="badge warn">${s.verified ? "Verified Pin" : "Seed Slot · Unverified"}</span>
                    </div>
                    <div style="font-size:11.5px;color:var(--ink-2);margin-top:3px">
                      Creator Ref: <strong>${s.creator_name}</strong> &middot;
                      Catchment: <span class="mono">${s.catchment_anchor.district_2011 || "Coast"}, ${s.catchment_anchor.state || "—"} (${s.catchment_anchor.pc_2019 || "—"} PC · SOI ${s.catchment_anchor.soi_50k || "—"})</span>
                    </div>
                    <div class="slot-links">
                      <a href="#" class="btn-slot-pin" data-lat="${s.lat}" data-lon="${s.lon}">Inspect Catchment</a>
                      <a href="${s.search_discovery_url}" target="_blank" rel="noopener">YouTube Discovery &nearr;</a>
                      <a href="${s.pin_issue_url}" target="_blank" rel="noopener">Pin Video ID &rarr;</a>
                    </div>
                  </div>`
                )
                .join("")}
            </div>
          </div>`
        )
        .join("");

      document.querySelectorAll(".btn-focus-corr").forEach((btn) => {
        btn.addEventListener("click", () => {
          const co = corridorData.corridors.find((x) => x.id === btn.dataset.corr);
          if (co) {
            focusCorridorOnMap(co);
            document.getElementById("civic-map-stage").scrollIntoView({ behavior: "smooth", block: "center" });
          }
        });
      });
      document.querySelectorAll(".btn-slot-pin").forEach((a) => {
        a.addEventListener("click", (ev) => {
          ev.preventDefault();
          inspectCoordinate(parseFloat(a.dataset.lat), parseFloat(a.dataset.lon), null, true);
          document.getElementById("civic-map-stage").scrollIntoView({ behavior: "smooth", block: "center" });
        });
      });
    }

    filterBar.innerHTML = creatorButtons
      .map((b) => `<button class="pill${b.id === activeCreator ? " active" : ""}" data-cid="${b.id}" type="button">${b.name}</button>`)
      .join("");
    filterBar.querySelectorAll(".pill").forEach((b) => {
      b.addEventListener("click", () => {
        activeCreator = b.dataset.cid;
        filterBar.querySelectorAll(".pill").forEach((x) => x.classList.toggle("active", x.dataset.cid === activeCreator));
        renderCorridorCards();
      });
    });
    renderCorridorCards();
  }

  // ===== Render Layer B: 1-Source Public Works & Road Tender Pilot =====
  if (tenderData) {
    document.getElementById("tender-pilot-title").textContent = tenderData.pilot_scope.title;
    document.getElementById("tender-pilot-lead").textContent = tenderData.pilot_scope.crawl_posture;
    document.getElementById("tender-framing-banner").innerHTML =
      `<strong>Strict Neutral Framing:</strong> ${tenderData.framing_policy.banner}`;

    const confLevels = tenderData.framing_policy.geocoding_confidence_levels || {};
    document.getElementById("tender-confidence-legend").innerHTML = Object.entries(confLevels)
      .map(([k, desc]) => `<div class="conf-item"><span class="badge info">${k}</span> ${desc}</div>`)
      .join("");

    document.querySelector("#tender-pilot-table tbody").innerHTML = tenderData.records
      .map((r) => {
        const amt =
          r.quoted_or_estimated_inr_crore !== null
            ? `₹${Number(r.quoted_or_estimated_inr_crore).toLocaleString()} Cr (${r.cost_basis})`
            : `<span class="badge warn">Awaiting verified NIT</span>`;
        const ca = r.catchment_summary || {};
        return `<tr>
          <td>
            <div class="mono" style="font-weight:700">${r.record_id}</div>
            <div class="mono" style="font-size:11px;color:var(--muted)">${r.tender_id}</div>
          </td>
          <td>
            <strong>${r.work_title}</strong>
            <div style="font-size:11.5px;color:var(--ink-2);margin-top:2px">
              ${r.chainage_label} &middot;
              <a href="#" class="btn-tender-pin" data-lat="${r.lat}" data-lon="${r.lon}">Zoom to pin (${r.lat.toFixed(2)}°N, ${r.lon.toFixed(2)}°E)</a>
            </div>
          </td>
          <td class="mono" style="font-size:11.5px">
            ${ca.district_2011 || "—"}, ${ca.state || "—"}<br>
            PC: ${ca.pc_2019 || "—"} · SOI: ${ca.soi_50k || "—"}
          </td>
          <td>${r.agency}</td>
          <td class="mono" style="font-size:12px">${amt}</td>
          <td><span class="badge info">${r.geocoding_confidence}</span></td>
          <td style="font-size:12px">
            <a href="${r.source_url}" target="_blank" rel="noopener">${r.source_portal} &nearr;</a><br>
            <a href="${tenderData.issue_submit_url}" target="_blank" rel="noopener">Attach Verified NIT &rarr;</a>
          </td>
        </tr>`;
      })
      .join("");

    document.querySelectorAll(".btn-tender-pin").forEach((a) => {
      a.addEventListener("click", (ev) => {
        ev.preventDefault();
        inspectCoordinate(parseFloat(a.dataset.lat), parseFloat(a.dataset.lon), null, true);
        document.getElementById("civic-map-stage").scrollIntoView({ behavior: "smooth", block: "center" });
      });
    });
  }

  // ===== Render Vetted GitHub Issue Forms & Provenance Citations =====
  const issueCards = [
    {
      title: "Boundary / Catchment Correction",
      tpl: "catchment_correction.yml",
      badge: "Layer A",
      desc: "Flag a post-2011 district split, coastal boundary change, or official gazette polygon update (requires official source URL + effective date).",
    },
    {
      title: "Geostamped Corridor Video Pin",
      tpl: "corridor_video_pin.yml",
      badge: "Layer C",
      desc: "Pin a verified YouTube video ID + ?t=seconds timestamp + WGS84 coordinate to a corridor slot with creator attribution.",
    },
    {
      title: "Public Works Tender Record",
      tpl: "tender_record.yml",
      badge: "Layer B",
      desc: "Attach a verified public NIT ID, official portal URL, quoted/awarded ₹ figure, and geocoding confidence tag (strictly neutral, zero PII).",
    },
    {
      title: "Methodology & Open Feedback",
      tpl: "feedback.yml",
      badge: "General",
      desc: "Propose new corridors, critique DEM/catchment assumptions, or report broken data citations.",
    },
  ];
  document.getElementById("civic-issue-forms").innerHTML = issueCards
    .map(
      (c) => `<div class="proj-card">
        <div style="display:flex;justify-content:space-between;align-items:baseline;gap:8px">
          <h3>${c.title}</h3>
          <span class="badge info">${c.badge}</span>
        </div>
        <p>${c.desc}</p>
        <div style="margin-top:8px;font-size:12.5px">
          <a href="https://github.com/sanh2o/india-geo-harness/issues/new?template=${c.tpl}" target="_blank" rel="noopener">Open GitHub Issue Form &rarr;</a>
        </div>
      </div>`
    )
    .join("");

  document.querySelector("#civic-sources-table tbody").innerHTML = Object.entries(catchmentData.sources || {})
    .map(
      ([k, s]) => `<tr>
        <td class="mono" style="font-weight:600">${k}</td>
        <td><a href="${s.url}" target="_blank" rel="noopener">${s.source}</a></td>
        <td>${s.vintage}</td>
        <td class="mono" style="font-size:12px">${s.license}</td>
      </tr>`
    )
    .join("");

  // Initial default resolution: Landmark #0 (Ulwe / Atal Setu Landing)
  const defaultLm = catchmentData.landmarks[0];
  if (defaultLm) {
    inspectCoordinate(defaultLm.lat, defaultLm.lon, defaultLm, false);
  }
})();
