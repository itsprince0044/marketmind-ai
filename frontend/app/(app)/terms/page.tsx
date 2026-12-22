import { MindSays } from "@/components/Mind";
import { Panel } from "@/components/ui";

export const metadata = { title: "Stock market words, explained" };

const SECTIONS: [string, [string, string][]][] = [
  ["The basics", [
    ["Stock / share", "A small piece of ownership in a company. If the company does well, people pay more for that piece."],
    ["Ticker", "The short code for a stock, like AAPL for Apple."],
    ["S&P 500", "The 500 largest US companies. Its overall move is how people say \"the market went up today\". SPY is a fund that follows it."],
    ["Stock exchange", "Where shares are bought and sold: in the US, mainly NYSE and Nasdaq."],
    ["Trading day / session", "One day the exchange is open. US stocks trade 9:30 AM to 4:00 PM New York time, Monday to Friday, except holidays. In Nepal that is 8:15 PM to 2:45 AM (7:15 PM to 1:45 AM from mid-March to early November, when the US moves its clocks)."],
    ["Open / close", "The first trade price of the day, and the last."],
    ["Bullish", "Expecting the price to go up. Think of a bull thrusting its horns upward. \"Slightly bullish\" means leaning up, not sure."],
    ["Bearish", "Expecting the price to go down. Think of a bear swiping its paw downward."],
    ["Neutral", "No real lean either way: about as likely to go up as down."],
    ["Bull / bear market", "A long stretch of rising prices (bull) or falling prices (bear), usually 20% or more."],
    ["Market cap (company size)", "What the whole company is worth on the stock market: all its shares × the share price. Giant: over $200 billion; large: $10 to 200 billion; medium: $2 to 10 billion."],
    ["Industry / sector", "What kind of business it is, like clothing stores or chips. Stocks in the same industry often move together."],
  ]],
  ["Our predictions", [
    ["Open → close", "Buy when the market opens, sell before it closes, the same day. The prediction is whether the closing price will be above the opening price."],
    ["Close → next close", "From today's closing price to the next trading day's closing price, holding overnight."],
    ["Swing (5 days)", "From today's closing price to the closing price 5 trading days later, about a week. It has its own track record, kept apart from the one-day ones."],
    ["Team vote (ensemble)", "Several models' chances mixed into one. Each gets more say if it beat the simple guess over the last quarter; if none did, they count equally."],
    ["Random forest", "Hundreds of simple decision trees that vote. Used as a check: if the fancier AI can't beat it, the AI is probably memorising noise."],
    ["Models disagree", "When one model leans up and another leans down. We show it openly: it means the signal is weak."],
    ["Market mood (regime)", "Whether the whole market is rising (bull), falling (bear) or going sideways, and whether it is bumpy or calm. The same signal can mean different things in each."],
    ["Careful mode", "On when the S&P 500 is below its 200-day average or the VIX is above 30. We show how often the model was right on such days in the past."],
    ["Paper portfolio", "Pretend money that follows the model's own picks every day, with costs, to show its record in dollars."],
    ["Chance it rises", "How often, in the model's experience, days like this ended higher. 55% means \"slightly more often up than down\", not \"it will go up\"."],
    ["A normal day (±%)", "How much the price usually moves in one day, up or down, based on the last 20 days. ±2% means $1,000 usually ends between about $980 and $1,020."],
    ["Steady / Normal / Bumpy", "Our risk label from that daily move: under 1.3% a day is steady, 1.3 to 2.5% normal, more than 2.5% bumpy."],
    ["Calm day / wild day", "Our forecast for one day: will the move from open to close be smaller or bigger than what is typical for that stock over the past year? It never says which way. We only make the call when the chance is 70% or more."],
    ["Results day", "The day a company's quarterly results first move its price: the same day if they come out before the open, the next day if after the close. Times come from the company's SEC filings and Nasdaq's calendar. Prices usually move much more, so our price range is drawn wider."],
    ["Opening jump", "How far a price opens above or below the last close. Overnight news shows up here first. A few minutes after the US open we use it to update the calm or wild forecast."],
    ["Trend tag (Bullish, Bearish, Sideways)", "Bullish: the price and its 50-day average are both above the 200-day average. Bearish: both below. Sideways: they disagree. It describes the past, not tomorrow."],
    ["Pretend $1,000 range", "Where $1,000 would likely end up on 9 days in 10, based on how much the stock usually moves. On the 10th day it can be far outside."],
    ["\"On past days when I said 53%…\"", "We grouped every past test day by the chance the model gave, then counted how often the price really rose. If those match, the chances can be trusted."],
    ["Simple guess", "Always predicting the more common direction (usually \"up\"). Any real model must beat it, or it is not useful."],
    ["Backtest", "Running the model over past years, each day using only what was known then, to see how often it would have been right."],
    ["Track record", "Real predictions, made before the day started, checked against what happened."],
    ["Factor", "A reason prices move, like company profits or market mood. The model turns each into numbers it can weigh."],
  ]],
  ["Price signals", [
    ["Moving average (20, 50, 200-day)", "The average closing price over the last 20, 50 or 200 trading days. Price above it is often read as an uptrend."],
    ["Momentum / RSI", "A 0-100 score of how fast the price rose or fell lately. Above 70 is called overbought, below 30 oversold."],
    ["MACD", "Compares a short and a long average to show whether the short-term trend is turning up or down."],
    ["Volume", "How many shares changed hands. Much more than normal usually means news."],
    ["Support / resistance", "Prices where a stock stopped falling (support) or stopped rising (resistance) before. We draw the lowest and highest price of the last 3 months. They often break."],
    ["Volatility", "How much the price usually swings. 20% a year is calm for a stock; 50% is bumpy."],
    ["52-week high / low", "The highest and lowest closing price in the past year."],
    ["Gap", "When a stock opens well above or below the previous close, usually after overnight news."],
    ["VIX (fear index)", "How big a move traders expect in the S&P 500 over the next month, from option prices. Under 20 is calm; above 30 is fear."],
  ]],
  ["Company numbers (from SEC filings)", [
    ["SEC filings", "Reports US companies must send the regulator: 10-Q every quarter, 10-K every year, 8-K for big events."],
    ["Revenue / sales", "All the money a company took in from customers."],
    ["Profit (net income)", "What is left after all costs and taxes."],
    ["Profit margin", "Profit as a share of sales. 20% means 20 cents of profit for every dollar of sales."],
    ["Earnings surprise", "How much the latest quarterly profit beat or missed the same quarter a year before, compared with how much it usually varies."],
    ["P/E ratio", "Share price divided by profit per share: how many years of today's profit you pay for."],
    ["P/B and price / sales", "Share price compared with what the company owns minus what it owes (book value), or with its yearly sales."],
    ["Cash flow yield", "Yearly cash from the business as a share of the company's market value. Harder to dress up than profit."],
    ["Debt / equity", "Money the company owes vs the part owned outright. More owned outright usually means safer."],
    ["Dividend", "Cash a company pays its shareholders, usually every quarter."],
    ["Share buyback", "The company buying its own shares back. Fewer shares means each remaining one owns more."],
    ["Earnings day", "The day a company reports its results. Prices often jump a lot more than usual."],
  ]],
  ["Risk words", [
    ["Not investment advice", "We show what a model thinks and how often it was right. We don't know your money situation, so we never tell you what to buy."],
    ["Day trading", "Buying and selling within the same day. Most people who day trade lose money, especially after fees."],
    ["Fees and spread", "Brokers charge fees, and you buy a little above and sell a little below the quoted price. Small daily moves can be eaten up by these costs."],
    ["Diversification", "Spreading money across many stocks so one bad day hurts less."],
    ["Stop-loss", "An order that sells automatically if the price falls to a set level, to cap a loss. Set inside the normal daily range, ordinary noise triggers it."],
    ["Take-profit", "An order that sells automatically when the price rises to a set level."],
    ["Kelly criterion", "A formula for how much of your money to risk on a bet, from how often it wins. With a 51% win rate on even bets it says about 2%; after costs, close to nothing."],
    ["Drawdown", "How far a portfolio has fallen from its highest value. The worst one ever is the max drawdown."],
  ]],
];

export default function TermsPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-10 pb-10 pt-4">
      <div>
        <h1 className="text-3xl font-semibold leading-tight tracking-tight sm:text-4xl">Stock market words, explained</h1>
      </div>
      <MindSays>
        <p>New to the stock market? Start here. These are all the words I use, each explained in a sentence or two, with no jargon.</p>
      </MindSays>
      <div className="grid gap-4 lg:grid-cols-2 [&>*]:min-w-0">
        {SECTIONS.map(([title, items]) => (
          <Panel key={title} title={title}>
            <dl className="divide-y divide-line/60">
              {items.map(([term, text]) => (
                <div key={term} className="px-3 py-2.5">
                  <dt className="font-medium">{term}</dt>
                  <dd className="text-sm text-muted">{text}</dd>
                </div>
              ))}
            </dl>
          </Panel>
        ))}
      </div>
    </div>
  );
}
