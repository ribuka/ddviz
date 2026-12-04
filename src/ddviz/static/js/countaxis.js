// The counts' axis of a figure of X alone (`meta.hist_only`): its range
// (`countRange`) and its name (`countAxisName`) for the settings drawn
// (`options.histogram`: the height `stat` and how the bars are put together,
// `multiple`, hist.js) and whether its panels draw their ECDF (ecdf.js).
import { largestCumulative } from "./ecdf.js";
import { largestBar } from "./hist.js";

// The counts' axis runs from 0 to its largest value times this
// (`ddviz.server.figure.HIST_HEADROOM`).
export const HIST_HEADROOM = 1.05;
// The names of the heights, as their axis is named.
const STAT_NAMES = { ratio: "Ratio (%)", ratio_panel: "Ratio of panel (%)", count: "Count" };

// Returns the range of the counts' axis of a figure of X alone for the
// settings `histogram` ({stat, multiple}): 0 to 100 for bars filled to 100 %;
// else from 0 to `HIST_HEADROOM` times the largest value of every panel, or
// to 1 without one, as the server's (`ddviz.server.figure.count_range`).
// The largest layered bar is the meta's (`meta.hist_max`); those of stacked
// bars (their stacked height) and lines of an ECDF are found from the counts.
export function countRange(meta, histogram) {
  const { stat, multiple } = histogram;
  const ecdf = meta.hist_kind === "ecdf";
  if (!ecdf && multiple === "fill") return [0, 100];
  const top =
    !ecdf && multiple === "layer"
      ? meta.hist_max[stat]
      : Math.max(largestBar(meta, histogram), largestCumulative(meta, stat));
  return [0, top > 0 ? top * HIST_HEADROOM : 1];
}

// Returns the name of the counts' axis for the settings `histogram`
// ({stat, multiple}), of an ECDF with `ecdf`: "Share (%)" for bars filled to
// 100 %, else the height's name, after "Cumulative " for an ECDF (capital
// first letter only).
export function countAxisName(histogram, ecdf) {
  const name = STAT_NAMES[histogram.stat];
  if (ecdf) return `Cumulative ${name[0].toLowerCase()}${name.slice(1)}`;
  return histogram.multiple === "fill" ? "Share (%)" : name;
}
