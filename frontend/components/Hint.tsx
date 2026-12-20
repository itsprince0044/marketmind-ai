// Section titles that explain themselves: hover, tap or tab to a title to see what the section is for.
// Pure CSS (no client JavaScript). Titles are matched by their text before " · " (dates and counts vary).

const HINTS: Record<string, string> = {
  // predictions
  "Most likely to rise": "The stocks the model gives the highest chance of ending higher. A higher chance is a lean, not a promise.",
  "Most likely to fall": "The stocks the model gives the lowest chance of ending higher, so it leans towards a fall.",
  "How a prediction is made": "The four steps behind every number on this page, every night after the US close.",
  // stock page
  "Why: every factor the model weighed": "Every number the model looked at for this stock today, grouped by the factor it stands for, and which way it pushed the chance.",
  "What each model says": "Three models make a prediction for every stock. The main one is whichever did best in testing.",
  "Price over the last year": "Daily prices for context: candles, moving averages and trading volume.",
  "Dates to be careful around": "Earnings reports and dividend dates coming up. Prices can jump much more than usual on these days.",
  // factors page
  "How we test a factor": "Run the model on past years with and without a factor. If leaving it out makes predictions worse by more than luck, it helped.",
  "In the model": "Factors the model uses every night, with exactly what it measures for each.",
  "Collected, not testable yet": "Data we gather, but with too few past years to test fairly. They will be tested once enough history builds up.",
  "Can be added": "Free data exists for these. Each one will only stay if it passes the same test.",
  "Can't measure honestly": "No free source we could test. We'd rather leave these out than guess.",
  // track record
  "How good are our forecasts?": "Each evening the app says how likely every stock is to end higher. This page checks those predictions against what really happened.",
  "Our forecast was right": "Out of every 100 past forecasts, how many called the direction correctly (a chance above 50% counts as saying \"up\"). Tested on years of prices the model had not seen.",
  "A simple guess was right": "The bar to beat: always guessing the direction that happened more often. A forecast is only useful if it does clearly better than this.",
  "The price range held": "Besides up or down, each forecast gives a range the price should end up in 90 times out of 100. This shows how often it really did.",
  "How it works": "Forecasts are saved before the day they are about, then checked after it closes. Nothing is changed afterwards.",
  "Real forecasts so far": "Real forecasts made before each day, checked afterwards. Pick 7, 30, 90 or 365 days. Short periods swing a lot with the market's mood.",
  "Recent forecasts, checked": "The latest forecasts next to what happened: what we said, how the price really moved, and whether we were right.",
  "Live forecasts": "Every model's real, day-by-day record, with expert scores. Brier: lower is better; 0.25 is the same as always saying 50%.",
  "Walk-forward backtest (out-of-sample)": "A test on years of past prices: the model only ever saw data from before each day it forecast, as in real life.",
};

export function hintFor(title: string): string | undefined {
  return HINTS[title] ?? HINTS[title.split(" · ")[0]] ?? HINTS[title.split(":")[0]];
}

/** A title with its explanation. `as` keeps each place's heading level and style. */
export function Titled({ title, className, as: Tag = "h2" }: { title: string; className: string; as?: "h2" | "h3" }) {
  const hint = hintFor(title);
  if (!hint) return <Tag className={className}>{title}</Tag>;
  const id = `hint-${title.replace(/[^a-z0-9]+/gi, "-").toLowerCase()}`;
  return (
    <Tag className={`${className} group/hint relative`}>
      <span tabIndex={0} aria-describedby={id}
        className="cursor-help underline decoration-dotted decoration-1 underline-offset-4 outline-none focus-visible:ring-1 focus-visible:ring-accent">
        {title}
        <span aria-hidden className="ml-1 inline-grid h-3.5 w-3.5 place-items-center rounded-full border border-current text-[9px] normal-case no-underline opacity-60">i</span>
      </span>
      <span id={id} role="tooltip"
        className="mm-tip pointer-events-none invisible absolute left-0 top-full z-30 mt-2 w-72 max-w-[calc(100vw-2rem)] rounded-md border border-accent/40 bg-panel px-3 py-2 text-left text-sm font-normal normal-case leading-snug tracking-normal text-ink opacity-0 shadow-lg group-hover/hint:visible group-hover/hint:opacity-100 group-focus-within/hint:visible group-focus-within/hint:opacity-100">
        {hint}
      </span>
    </Tag>
  );
}
