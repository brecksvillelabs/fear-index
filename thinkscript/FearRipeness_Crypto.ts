# FearRipeness_Crypto  -  lower study, use on a DAILY chart of /BTC, /MBT or IBIT
# Thinkorswim can't see crypto sentiment, funding or on-chain data, so this is a
# PRICE-ONLY proxy: drawdown, distance below the 200-day, realized-vol spike, and
# VIX as the macro-fear spillover. Stress = equity credit (HYG/IEF).
# The full version (Fear & Greed, funding, CME basis, MVRV, stablecoins) is the Python job.

declare lower;

input length = 504;
input stressLength = 756;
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

def vixR = close("VIX");
def vix = if IsNaN(vixR) then vix[1] else vixR;
def hygR = close("HYG");
def hyg = if IsNaN(hygR) then hyg[1] else hygR;
def iefR = close("IEF");
def ief = if IsNaN(iefR) then ief[1] else iefR;

def drawdown = (Highest(close, 252) - close) / Highest(close, 252) * 100;
def below200 = -(close / Average(close, 200) - 1) * 100;
def rv = StDev(Log(close / close[1]), 20) * Sqrt(252) * 100;
def credit = hyg / ief;
def creditDD = (Highest(credit, 252) - credit) / Highest(credit, 252) * 100;

def priceB = (PctRank(drawdown, length) + PctRank(below200, length)) / 2;
def volB = PctRank(rv, length);
def macroB = PctRank(vix, length);
def fearRaw = priceB * 0.5 + volB * 0.25 + macroB * 0.25;
plot Fear = ExpAverage(fearRaw, 3);
plot Stress = ExpAverage(PctRank(creditDD, stressLength), 10);

def rollingOver = Highest(Fear, 20) >= ripeLevel and Fear <= Highest(Fear, 20) - 10;
def divergence = close <= Lowest(close, 60) * 1.02 and Fear <= Highest(Fear, 60) - 15;
def volFading = Highest(rv, 20) > rv * 1.3;
def exhaustion = rollingOver + divergence + volFading;

def ripe = Fear >= ripeLevel;
def recentRipe = Highest(ripe, 30) > 0;
def overdone = ripe and Stress < justifiedLevel;
def justified = ripe and Stress >= justifiedLevel;
def turning = recentRipe and !ripe and exhaustion >= 2;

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
    else if overdone then "RIPE - OVERDONE"
    else if justified then "RIPE - JUSTIFIED: macro credit stressed"
    else if Fear >= watchLevel then "WATCHING"
    else "Calm",
    if turning then CreateColor(0, 138, 23)
    else if overdone then CreateColor(37, 125, 224)
    else if justified then Color.DARK_GRAY
    else if Fear >= watchLevel then CreateColor(242, 166, 0)
    else Color.GRAY);
AddLabel(yes, "Price-only proxy | Fear " + Round(Fear, 0) + " | Stress " + Round(Stress, 0), Color.GRAY);
