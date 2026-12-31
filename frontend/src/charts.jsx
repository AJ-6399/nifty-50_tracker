import { CandlestickSeries, createChart, createSeriesMarkers, HistogramSeries, LineSeries, LineStyle } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { chartTime, colour, num, useDark } from "./lib.js";

const twoDigits = (n) => String(n).padStart(2, "0");
const label = (t) => {  // the time under the pointer
  const d = new Date(t * 1000);
  return `${d.getUTCDate()} ${d.toLocaleString("en-GB", { month: "short", timeZone: "UTC" })} ${d.getUTCFullYear()}, ${twoDigits(d.getUTCHours())}:${twoDigits(d.getUTCMinutes())}`;
};

function look() {
  return {
    autoSize: true,
    layout: { background: { color: "transparent" }, textColor: colour("muted"), fontFamily: getComputedStyle(document.body).fontFamily, panes: { separatorColor: colour("line") } },
    grid: { vertLines: { visible: false }, horzLines: { color: colour("line") } },
    rightPriceScale: { borderVisible: false },
    timeScale: { borderColor: colour("line"), timeVisible: true, secondsVisible: false },
    localization: { timeFormatter: label },
    crosshair: { mode: 0 },
  };
}

/** Hourly candles with the average, volume below, and marks for signals.
 *  last: how many candles to show at first. average, volume: whether to draw them.
 *  focus: a signal to bring into view, with its level drawn. */
export function PriceChart({ data, signals = [], levels = [], focus, last = 120, height = 460, average = true, volume: withVolume = true }) {
  const box = useRef(null), dark = useDark(), [under, setUnder] = useState(null), parts = useRef(null);

  useEffect(() => {
    const chart = createChart(box.current, look());
    const times = data.time.map(chartTime);
    const up = colour("up"), down = colour("down");
    // Rising candles are hollow and falling ones are filled, so they differ without colour too.
    const candles = chart.addSeries(CandlestickSeries, { upColor: colour("card"), downColor: down, borderUpColor: up, borderDownColor: down, wickUpColor: up, wickDownColor: down, priceLineVisible: false });
    candles.setData(times.map((time, i) => ({ time, open: data.open[i], high: data.high[i], low: data.low[i], close: data.close[i] })));
    const quiet = { lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false };
    const line = (column, name, more) => chart.addSeries(LineSeries, { ...quiet, color: colour(name), ...more })
      .setData(times.map((time, i) => (data[column][i] == null ? { time } : { time, value: data[column][i] })));
    if (average) line("ma", "c1");
    if (levels.includes("previous_day")) for (const [column, name] of [["previous_high", "c3"], ["previous_low", "c2"]]) line(column, name, { lineWidth: 1, lineType: 1 });
    for (const price of levels.filter((x) => typeof x === "number")) candles.createPriceLine({ price, color: colour("neutral"), lineWidth: 1, lineStyle: LineStyle.Solid, axisLabelVisible: true, title: "" });
    if (withVolume) {
      const volume = chart.addSeries(HistogramSeries, { color: colour("neutral"), priceFormat: { type: "volume" }, priceLineVisible: false, lastValueVisible: false }, 1);
      volume.setData(times.map((time, i) => (data.volume[i] == null ? { time } : { time, value: data.volume[i] })));
      chart.panes()[1].setHeight(90);
    }
    chart.timeScale().setVisibleLogicalRange({ from: times.length - last, to: times.length + 2 });
    const index = new Map(times.map((t, i) => [t, i]));
    chart.subscribeCrosshairMove((e) => setUnder(index.get(e.time) ?? null));
    parts.current = { chart, candles, index, marks: createSeriesMarkers(candles, []) };
    return () => { parts.current = null; chart.remove(); };
  }, [data, dark, last, average, withVolume, JSON.stringify(levels)]);

  useEffect(() => {  // drawing marks doesn't move the view
    parts.current?.marks.setMarkers(signals.map((s) => ({
      time: chartTime(s.ts), position: s.direction > 0 ? "belowBar" : "aboveBar", shape: s.direction > 0 ? "arrowUp" : "arrowDown",
      color: s.result === "success" ? colour("up") : s.result === "failed" ? colour("down") : colour("muted"),
    })).sort((a, b) => a.time - b.time));
  }, [signals, data, dark, last, average, withVolume, JSON.stringify(levels)]);

  useEffect(() => {
    if (!focus || !parts.current) return;
    const { chart, candles, index } = parts.current, at = index.get(chartTime(focus.ts));
    if (at == null) return;
    chart.timeScale().setVisibleLogicalRange({ from: at - 45, to: at + 30 });
    const level = candles.createPriceLine({ price: focus.level, color: colour("c4"), lineWidth: 2, lineStyle: LineStyle.Solid, title: "level" });
    return () => { if (parts.current?.candles === candles) candles.removePriceLine(level); };
  }, [focus, data, dark]);

  const i = under ?? data.time.length - 1;
  return (
    <div>
      <p className="mb-2 min-h-10 text-sm tabular-nums text-muted">
        {label(chartTime(data.time[i]))} · Open {num(data.open[i])} · High {num(data.high[i])} · Low {num(data.low[i])} · Close <b className="text-text">{num(data.close[i])}</b>
        {average && <> · <span className="text-c1">■</span> 100 MA {num(data.ma[i])}</>}
        {levels.includes("previous_day") && <> · <span className="text-c3">■</span> Previous high {num(data.previous_high[i])} · <span className="text-c2">■</span> Previous low {num(data.previous_low[i])}</>}
        {withVolume && <> · {data.volume_of} volume {num(data.volume[i], 0)}</>}
      </p>
      <div ref={box} style={{ height }} />
    </div>
  );
}

/** Several lines over one day. series: {name, colour, dashed, points: [{time, value}]} */
export function LinesChart({ series, digits = 2, height = 240 }) {
  const box = useRef(null), dark = useDark(), [under, setUnder] = useState(null);
  useEffect(() => {
    const chart = createChart(box.current, look());
    for (const s of series) {
      chart.addSeries(LineSeries, {
        color: colour(s.colour), lineWidth: 2, lineStyle: s.dashed ? LineStyle.Dashed : LineStyle.Solid, priceLineVisible: false, lastValueVisible: false,
        priceFormat: { type: "price", precision: digits, minMove: 10 ** -digits },
      }).setData(s.points.map((p) => (p.value == null ? { time: chartTime(p.time) } : { time: chartTime(p.time), value: p.value })));
    }
    chart.timeScale().fitContent();
    chart.subscribeCrosshairMove((e) => setUnder(e.time ?? null));
    return () => chart.remove();
  }, [series, digits, dark]);

  const at = (s) => (under == null ? s.points.findLast((p) => p.value != null) : s.points.find((p) => chartTime(p.time) === under));
  return (
    <div>
      <p className="text-sm text-muted">{under == null ? "Last values" : label(under)}</p>
      <ul className="mb-2 flex flex-wrap gap-x-4 text-sm tabular-nums">
        {series.map((s) => (
          <li key={s.name} className="flex items-center gap-1.5">
            <span className="w-4 border-t-2" style={{ borderColor: `var(--${s.colour})`, borderStyle: s.dashed ? "dashed" : "solid" }} />
            <span className="text-muted">{s.name}</span> {num(at(s)?.value, digits)}
          </li>
        ))}
      </ul>
      <div ref={box} style={{ height }} />
    </div>
  );
}
