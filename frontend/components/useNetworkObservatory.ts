import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ApiError,
  fetchFeedMeta,
  fetchNetworkFrequency,
  getCachedNetworkFrequency,
  isDateInCoverage,
  OUT_OF_COVERAGE_MESSAGE,
  refreshFeedMeta
} from "./api";
import type {
  DayType,
  FeedMeta,
  MapLens,
  NetworkFrequencyResponse,
  TimeWindowKey
} from "./api";
import { lines } from "./railMap";
import type { LineId } from "./railMap";

function resolveDayDate(meta: FeedMeta, dayType: DayType, customDate: string): string {
  if (dayType === "custom" && customDate) return customDate;
  if (dayType === "saturday" && meta.representative_dates.saturday) {
    return meta.representative_dates.saturday.service_date;
  }
  if (dayType === "sunday" && meta.representative_dates.sunday) {
    return meta.representative_dates.sunday.service_date;
  }
  return (
    meta.representative_dates.weekday?.service_date ??
    meta.representative_dates.saturday?.service_date ??
    meta.representative_dates.sunday?.service_date ??
    meta.coverage.start_date
  );
}

export function useNetworkObservatory(selectedLines: LineId[]) {
  const [lens, setLens] = useState<MapLens>("lines");
  const [meta, setMeta] = useState<FeedMeta | null>(null);
  const [metaError, setMetaError] = useState("");
  const [dayType, setDayType] = useState<DayType>("weekday");
  const [customDate, setCustomDate] = useState("");
  // Default to AM Peak when entering Frequency or Gaps (per product direction).
  const [windowKey, setWindowKey] = useState<TimeWindowKey>("am_peak");
  const [compareToWeekday, setCompareToWeekday] = useState(false);
  const [networkData, setNetworkData] = useState<NetworkFrequencyResponse | null>(null);
  const [weekdayBaseline, setWeekdayBaseline] = useState<NetworkFrequencyResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [retryToken, setRetryToken] = useState(0);
  const activeAbortRef = useRef<AbortController | null>(null);
  const baselineAbortRef = useRef<AbortController | null>(null);

  // Hydrate GTFS-derived station metadata in the background so Lines view
  // displays accurate line memberships (e.g., Orange to Parker Rd, Convention
  // Center pass-through). Gracefully stays on GeoJSON if backend is offline.
  useEffect(() => {
    const abort = new AbortController();
    const load = retryToken > 0 ? refreshFeedMeta() : fetchFeedMeta(abort.signal);
    load
      .then((loaded) => {
        if (abort.signal.aborted) return;
        setMeta(loaded);
        setMetaError("");
        setCustomDate((prev) => prev || loaded.representative_dates.weekday?.service_date || loaded.coverage.start_date);
      })
      .catch(() => {
        if (!abort.signal.aborted) {
          setMetaError("Could not connect to the analytics API.");
        }
      });
    return () => abort.abort();
  }, [retryToken]);

  const apiLineFilter = useMemo(() => {
    if (selectedLines.length === 1) return selectedLines[0];
    return null;
  }, [selectedLines]);

  const isPartialLineSelection = selectedLines.length >= 2 && selectedLines.length < lines.length;
  const isNoLineSelection = selectedLines.length === 0;

  const activeDate = useMemo(() => {
    if (!meta) return "";
    return resolveDayDate(meta, dayType, customDate);
  }, [meta, dayType, customDate]);

  const isDateOutOfCoverage = Boolean(
    meta && activeDate && !isDateInCoverage(activeDate, meta.coverage)
  );

  // When an unsupported date is displayed, automatically refresh /meta when the user
  // returns to the tab so newly downloaded feeds immediately unlock those dates.
  useEffect(() => {
    if (!isDateOutOfCoverage) return;
    const onFocus = () => setRetryToken((token) => token + 1);
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [isDateOutOfCoverage]);

  useEffect(() => {
    if (lens === "lines" || isNoLineSelection) {
      activeAbortRef.current?.abort();
      setLoading(false);
      setError("");
      return;
    }

    if (!meta) {
      setLoading(!metaError);
      setError(metaError);
      return;
    }

    if (!activeDate) return;

    if (isDateOutOfCoverage) {
      activeAbortRef.current?.abort();
      setNetworkData(null);
      setWeekdayBaseline(null);
      setLoading(false);
      setError(OUT_OF_COVERAGE_MESSAGE);
      return;
    }

    const cached = getCachedNetworkFrequency(activeDate, windowKey, apiLineFilter);
    if (cached) {
      activeAbortRef.current?.abort();
      setNetworkData(cached);
      setLoading(false);
      setError("");
      return;
    }

    activeAbortRef.current?.abort();
    const controller = new AbortController();
    activeAbortRef.current = controller;
    setLoading(true);
    setError("");

    fetchNetworkFrequency(activeDate, windowKey, apiLineFilter, controller.signal)
      .then((response) => {
        if (!controller.signal.aborted) {
          setNetworkData(response);
          setLoading(false);
        }
      })
      .catch((err) => {
        if (controller.signal.aborted) return;
        setLoading(false);
        if (err instanceof ApiError) {
          if (err.code === "gtfs_out_of_coverage") {
            setNetworkData(null);
            setWeekdayBaseline(null);
            setError(OUT_OF_COVERAGE_MESSAGE);
            void refreshFeedMeta().then(setMeta).catch(() => {});
          } else {
            setError(err.message);
          }
        } else {
          setError("Could not load scheduled network analytics.");
        }
      });

    return () => {
      controller.abort();
    };
  }, [activeDate, apiLineFilter, isDateOutOfCoverage, isNoLineSelection, lens, meta, metaError, retryToken, windowKey]);

  const canCompareWeekday = lens === "frequency" && (dayType === "saturday" || dayType === "sunday");
  const isComparing = canCompareWeekday && compareToWeekday;

  const weekdayDate = meta?.representative_dates.weekday?.service_date ?? "";

  // Fetch cached Weekday baseline only when comparison is actively turned ON.
  useEffect(() => {
    if (!isComparing || !weekdayDate || isNoLineSelection) {
      baselineAbortRef.current?.abort();
      setWeekdayBaseline(null);
      return;
    }

    const cached = getCachedNetworkFrequency(weekdayDate, windowKey, apiLineFilter);
    if (cached) {
      baselineAbortRef.current?.abort();
      setWeekdayBaseline(cached);
      return;
    }

    baselineAbortRef.current?.abort();
    const controller = new AbortController();
    baselineAbortRef.current = controller;
    fetchNetworkFrequency(weekdayDate, windowKey, apiLineFilter, controller.signal)
      .then((res) => {
        if (!controller.signal.aborted) setWeekdayBaseline(res);
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setWeekdayBaseline(null);
          setError("Could not load Weekday baseline for comparison.");
        }
      });

    return () => controller.abort();
  }, [apiLineFilter, isComparing, isNoLineSelection, retryToken, weekdayDate, windowKey]);

  const setLensSafe = useCallback((nextLens: MapLens) => {
    setLens(nextLens);
    // Always default comparison to OFF when entering or leaving Frequency.
    setCompareToWeekday(false);
  }, []);

  const selectDayType = useCallback((next: DayType) => {
    setDayType(next);
    if (next !== "custom" && meta) {
      setCustomDate(resolveDayDate(meta, next, ""));
    }
    if (next === "weekday" || next === "custom") {
      setCompareToWeekday(false);
    }
  }, [meta]);

  const selectCustomDate = useCallback((nextDate: string) => {
    setCustomDate(nextDate);
    setDayType("custom");
    setCompareToWeekday(false);
  }, []);

  const retry = useCallback(() => {
    setRetryToken((token) => token + 1);
  }, []);

  return {
    lens,
    setLens: setLensSafe,
    meta,
    dayType,
    selectDayType,
    activeDate,
    selectCustomDate,
    windowKey,
    setWindowKey,
    canCompareWeekday,
    compareToWeekday,
    setCompareToWeekday,
    isComparing,
    networkData,
    weekdayBaseline,
    loading,
    error,
    retry,
    apiLineFilter,
    isDateOutOfCoverage,
    isPartialLineSelection,
    isNoLineSelection
  };
}
