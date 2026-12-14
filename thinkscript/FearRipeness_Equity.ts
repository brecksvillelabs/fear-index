# FearRipeness_Equity  -  lower study, use on a DAILY chart of SPX, SPY or /ES
# Thinkorswim-only slice of the Fear Ripeness Index:
#   Fear   = volatility (VIX, VIX/VIX3M, VVIX) + price/breadth (drawdown, S&P A/D) + put/call ($PCALL)
#   Stress = credit (HYG/IEF drawdown)  -> high stress means the fear is justified
# Every input is a percentile rank vs its own last `length` days (0-100).
# Sentiment, NFCI, jobless claims and the backtest live in the Python job.

declare lower;

input length = 504;          # ~2 trading years for the fear percentile
input stressLength = 756;    # ~3 years for the credit percentile
input watchLevel = 70;
input ripeLevel = 85;
input justifiedLevel = 70;

script PctRank {
    input x = close;
    input len = 504;
    def below = fold i = 1 to len + 1 with s = 0 do
        s + (if !IsNaN(GetValue(x, i)) and GetValue(x, i) < x then 1 else 0);
    def total = fold j = 1 to len + 1 with t = 0 do
        t + (if !IsNaN(GetValue(x, j)) then 1 else 0);
    plot r = if !IsNaN(x) and total > 60 then below / total * 100 else Double.NaN;
}

# ---------- raw inputs (carry forward when a symbol has no bar that day)
def vixR = close("VIX");
def vix = if IsNaN(vixR) then vix[1] else vixR;
def v3R = close("VIX3M");
def vix3m = if IsNaN(v3R) then vix3m[1] else v3R;
def vvR = close("VVIX");
def vvix = if IsNaN(vvR) then vvix[1] else vvR;
def pcR = close("$PCALL");
def pc = if IsNaN(pcR) then pc[1] else pcR;
def adR = close("$ADSPD");
def ad = if IsNaN(adR) then ad[1] else adR;
def hygR = close("HYG");
def hyg = if IsNaN(hygR) then hyg[1] else hygR;
def iefR = close("IEF");
def ief = if IsNaN(iefR) then ief[1] else iefR;

def term = vix / vix3m;
def drawdown = (Highest(close, 252) - close) / Highest(close, 252) * 100;
def adFear = -Sum(ad, 10);
def pc10 = Average(pc, 10);
def credit = hyg / ief;
def creditDD = (Highest(credit, 252) - credit) / Highest(credit, 252) * 100;

# ---------- buckets
def volB = (PctRank(vix, length) + PctRank(term, length) + PctRank(vvix, length)) / 3;
def breadthB = (PctRank(drawdown, length) + PctRank(adFear, length)) / 2;
def sentB = PctRank(pc10, length);
def fearRaw = (volB + breadthB + sentB) / 3;
plot Fear = ExpAverage(fearRaw, 3);
plot Stress = ExpAverage(PctRank(creditDD, stressLength), 10);

# ---------- exhaustion (layer 3)
def rollingOver = Highest(Fear, 20) >= ripeLevel and Fear <= Highest(Fear, 20) - 10;
def curveNormal = Highest(term, 20) > 1.0 and term < 0.95;
def divergence = close <= Lowest(close, 60) * 1.02 and Fear <= Highest(Fear, 60) - 15;
def exhaustion = rollingOver + curveNormal + divergence;

def ripe = Fear >= ripeLevel;
def recentRipe = Highest(ripe, 30) > 0;
def overdone = ripe and Stress < justifiedLevel;
def justified = ripe and Stress >= justifiedLevel;
def turning = recentRipe and !ripe and exhaustion >= 2;

# ---------- display
Fear.SetDefaultColor(CreateColor(37, 125, 224));
Fear.SetLineWeight(2);
Stress.SetDefaultColor(CreateColor(244, 114, 48));
Stress.SetLineWeight(2);
plot RipeLine = ripeLevel;
RipeLine.SetDefaultColor(Color.GRAY);
RipeLine.SetStyle(Curve.SHORT_DASH);

AddCloud(if overdone then 100 else Double.NaN, 0, CreateColor(204, 227, 253), CreateColor(204, 227, 253));
AddCloud(if justified then 100 else Double.NaN, 0, Color.LIGHT_GRAY, Color.LIGHT_GRAY);
AddCloud(if turning then 100 else Double.NaN, 0, CreateColor(201, 240, 228), CreateColor(201, 240, 228));

AddLabel(yes,
    if turning then "TURNING: panic exhausting"
    else if overdone then "RIPE - OVERDONE: fear extreme, credit OK"
    else if justified then "RIPE - JUSTIFIED: credit stressed, wait"
    else if Fear >= watchLevel then "WATCHING"
    else "Calm",
    if turning then CreateColor(0, 138, 23)
    else if overdone then CreateColor(37, 125, 224)
    else if justified then Color.DARK_GRAY
    else if Fear >= watchLevel then CreateColor(242, 166, 0)
    else Color.GRAY);
AddLabel(yes, "Fear " + Round(Fear, 0) + " | Stress " + Round(Stress, 0) + " | Exhaustion " + exhaustion + "/3", Color.GRAY);
