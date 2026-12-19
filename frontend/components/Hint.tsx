// Section titles that explain themselves: hover, tap or tab to a title to see what the section is for.
// Pure CSS (no client JavaScript). Titles are matched by their text before " · " (dates and counts vary).

const HINTS: Record<string, string> = {
  // dashboard
  "Market summary": "The latest closing day in one look: how the main index did and what moved. Facts only, no forecast.",
  "Summary": "The latest closing day in one look: how the main index did and what moved. Facts only, no forecast.",
  "Stocks up vs down": "How many stocks rose or fell, and how much money traded in each. Tells you if a move was broad or just a few big names.",
  "Biggest moves": "The stocks that rose or fell the most on the last close. Big moves usually follow news; click one to see why.",
  "Getting attention": "Stocks that traded far more shares than usual. Unusual trading often means news or a big decision by investors.",
  "Watch next session": "Stocks that set off chart signals on the last close: near a 52-week high or low, RSI overbought or oversold, average crossovers. Worth a look; on their own these predict little.",
  "Other markets": "How the UK and India markets did on their last close, for comparison.",
  "Market map": "Every stock grouped by industry and coloured by its average move: green rose, red fell, deeper means bigger.",
  "This week's outlook": "11 different prediction agents scored every S&P 500 stock; a judge combines them. Leanings for the week with their track record, not certainties.",
  "Leans up": "The judge's 10 stocks most likely to beat the S&P 500 this week. The x/11 shows how many agents agree.",
  "Leans down": "The judge's 10 stocks most likely to trail the S&P 500 this week.",
  "Watch": "Companies reporting earnings this week. Report days can move a stock a lot either way, so no prediction is made.",
  "Latest headlines": "The newest stories about the market and tracked stocks, with pictures and the stock each one is about.",
  "Coming up": "Earnings reports and ex-dividend dates in the next two weeks for stocks tracked here.",
  // stock page
  "Today in plain words": "This stock's last day explained simply: what happened, possible reasons, history, what the models say and what it means in money.",
  "Company health": "Seven simple checks from the company's own yearly report: profit, growth, cash, debt, price, dividends, steadiness.",
  "Key statistics": "The basic numbers for the last trading day. Open \"What do these numbers mean?\" below for each one.",
  "What the numbers say": "Plain readings of the statistics: what already happened, not what comes next.",
  "Prediction agents": "How each of the 11 weekly agents rates this stock, and how good each agent has been.",
  "Next-session outlook": "The daily model's chance of a higher close next session and the range the price will likely stay in, with its record.",
  "Headlines": "Recent news stories about this company.",
  "Earnings & dividends": "This company's past and upcoming earnings reports and dividend dates.",
  "Company filings (SEC)": "Official documents the company filed with the US regulator: results, insider trades, leadership changes.",
  "Indicators": "Technical measures traders use (moving averages, RSI). They describe the recent trend; on their own they predict little.",
  "Recent sessions": "The last few trading days, day by day.",
  "Data quality": "Checks that the stored prices are complete and current, so you know how far to trust them.",
  // forecasts page
  "How good are our forecasts?": "Each evening the app says how likely every stock is to close higher the next day. This page checks those guesses against what really happened.",
  "Our forecast was right": "Out of every 100 past forecasts, how many called the direction correctly (a chance above 50% counts as saying \"up\"). Tested on years of prices the model had not seen.",
  "A simple guess was right": "The bar to beat: always guessing the direction that happened more often. A forecast is only useful if it does clearly better than this.",
  "The price range held": "Besides up or down, each forecast gives a range the price should end up in 90 times out of 100. This shows how often it really did.",
  "How it works": "Forecasts are saved before the day they are about, then checked after it closes. Nothing is changed afterwards.",
  "Real forecasts so far": "Real forecasts made before each day, checked afterwards. Pick 7, 30, 90 or 365 days. Short periods swing a lot with the market's mood.",
  "Recent forecasts, checked": "The latest forecasts next to what happened: what we said, how the price really moved, and whether we were right.",
  "Live forecasts": "Every model's real, day-by-day record, with expert scores. Brier: lower is better; 0.25 is the same as always saying 50%.",
  "Walk-forward backtest (out-of-sample)": "A test on years of past prices: the model only ever saw data from before each day it forecast, as in real life.",
  // other pages
  "Alerts": "Things that need your attention for stocks you watch: earnings, dividends, big moves, closes outside the expected range.",
  "Your positions": "Stocks you hold with pretend money, what they're worth now, and how much a normal day moves them.",
  "Buy": "Buy with pretend money at the latest closing price. Nothing real is bought.",
  "Your trades, and what the models said then": "Every practice trade, with the models' view at that moment, so you can compare plans with what happened.",
  "Steady dividend payers": "Companies that pay regular dividends and whose price doesn't swing much.",
  "Profitable and growing": "Companies that made good profits and grew sales last year, with cash backing the profit.",
  "Insiders buying": "Company directors or officers buying shares with their own money, which is rarer than selling.",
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
