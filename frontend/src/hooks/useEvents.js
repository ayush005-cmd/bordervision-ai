import { useEffect, useRef, useState } from "react";
import { api } from "../services/api";

// Severity is a rule-based label, NOT a threat assessment: the system only knows that an object
// entered an area the operator marked as restricted, or crossed a line the operator drew.
export const SEVERITY_RULES = {
  zone_enter: "warning", // object confirmed inside an operator-defined restricted zone: flag for review
  zone_exit: "normal",
  line_cross: "normal",
};
export const KIND_LABEL = { zone_enter: "Zone entry", zone_exit: "Zone exit", line_cross: "Line crossing" };
export const DIRECTION_LABEL = { a_to_b: "A→B", b_to_a: "B→A" };

export function normalizeEvents(analysis, videoName, zoneEvents, lineEvents) {
  const base = { analysisId: analysis.id, videoId: analysis.video_id, videoName, analysisCreatedAt: analysis.created_at };
  const out = [];
  zoneEvents.forEach((e, i) => {
    const kind = e.type === "enter" ? "zone_enter" : "zone_exit";
    out.push({ ...base, key: `z-${analysis.id}-${i}`, kind, severity: SEVERITY_RULES[kind], sourceId: e.zone_id, sourceName: e.zone_name,
      trackId: e.track_id, className: e.class_name, direction: null, frame: e.frame_index, timestamp: e.timestamp_s, reason: e.reason || null, point: e.point || null, crossingPoint: null });
  });
  lineEvents.forEach((e, i) => {
    out.push({ ...base, key: `l-${analysis.id}-${i}`, kind: "line_cross", severity: SEVERITY_RULES.line_cross, sourceId: e.line_id, sourceName: e.line_name,
      trackId: e.track_id, className: e.class_name, direction: e.direction, frame: e.frame_index, timestamp: e.timestamp_s, reason: null, point: e.point || null, crossingPoint: e.crossing_point || null });
  });
  return out;
}

/** Loads the stored zone/line events of the given analyses (newest analysis first) and merges them.
 *  Responses are cached per analysis + event counts, so polling does not refetch unchanged analyses. */
export function useEvents(analyses, videos, { limit = 25 } = {}) {
  const cache = useRef(new Map());
  const [state, setState] = useState({ events: [], loading: false, error: null, truncated: false });
  const withEvents = analyses.filter((a) => (a.zone_event_count || 0) + (a.line_event_count || 0) > 0);
  const chosen = withEvents.slice(0, limit);
  const signature = chosen.map((a) => `${a.id}:${a.zone_event_count}:${a.line_event_count}`).join("|");
  const nameOf = (id) => videos.find((v) => v.id === id)?.original_name || `Video ${id}`;
  const namesKey = videos.map((v) => `${v.id}=${v.original_name}`).join("|");

  useEffect(() => {
    let cancelled = false;
    async function load() {
      if (!chosen.length) {
        setState({ events: [], loading: false, error: null, truncated: false });
        return;
      }
      setState((s) => ({ ...s, loading: true }));
      try {
        const lists = await Promise.all(chosen.map(async (a) => {
          const key = `${a.id}:${a.zone_event_count}:${a.line_event_count}`;
          if (!cache.current.has(key)) {
            const [z, l] = await Promise.all([
              a.zone_event_count ? api.getZoneEvents(a.id) : { events: [] },
              a.line_event_count ? api.getLineEvents(a.id) : { events: [] },
            ]);
            cache.current.set(key, { zone: z.events || [], line: l.events || [], stored: (z.stored ?? 0) + (l.stored ?? 0), total: (z.total ?? 0) + (l.total ?? 0) });
          }
          const c = cache.current.get(key);
          return { events: normalizeEvents(a, nameOf(a.video_id), c.zone, c.line), truncated: c.total > c.stored && c.total > 0 };
        }));
        if (cancelled) return;
        const events = lists.flatMap((x) => x.events);
        setState({ events, loading: false, error: null, truncated: lists.some((x) => x.truncated) || withEvents.length > limit });
      } catch (e) {
        if (!cancelled) setState((s) => ({ ...s, loading: false, error: e.message }));
      }
    }
    load();
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [signature, namesKey]);

  return state;
}
