"""Rebuild the publication chart from derived daily strategy results."""
import csv
from datetime import date
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.ticker import FuncFormatter
from collections import defaultdict
from statistics import mean
import numpy as np

ROOT = Path(__file__).parent
p = ROOT / "results"
styles = {"fixed clock": ("#9aabc3", "Fixed clock", "-"),
          "day-ahead signal": ("#48e4d3", "Day-ahead signal", "-"),
          "risk-adjusted signal": ("#f5b95e", "Risk-adjusted signal", "-"),
          "hindsight": ("#f4f6ff", "Perfect hindsight", "--")}
data = defaultdict(list)
with (p/"daily.csv").open() as file:
    for r in csv.DictReader(file):
        if r["zone"] == "N.Y.C.":
            data[r["strategy"]].append((date.fromisoformat(r["date"]), float(r["net"])))
bg, muted = "#101a2a", "#aebcd1"
plt.rcParams.update({"text.color":"#f2f5ff", "font.family":"DejaVu Sans",
                     "xtick.color":muted, "ytick.color":muted,
                     "axes.edgecolor":bg, "legend.labelcolor":"#f2f5ff",
                     "svg.fonttype":"none", "svg.hashsalt":"gridcarry-v1"})
fig, axes = plt.subplots(1, 2, figsize=(12, 4.65), gridspec_kw={"width_ratios":[2.15,1.05]})
fig.patch.set_facecolor(bg)
fig.subplots_adjust(left=.085,right=.96,bottom=.23,top=.75,wspace=.30)
fig.text(.085,.91,"GridCarry  /  The cost of knowing tomorrow",fontsize=20,weight="bold")
fig.text(.085,.842,"New York City  •  1 MW / 4 MWh simulated battery  •  energy-only margin",fontsize=10,color=muted)
ax, bx = axes
for a in axes:
    a.set_facecolor(bg)
    a.tick_params(length=0)
    a.grid(axis="y",color="#26344b",linewidth=.8)
    a.set_axisbelow(True)
for name,(color,label,style) in styles.items():
    x,y = zip(*data[name])
    ax.plot(x,np.cumsum(y),color=color,label=label,lw=2,ls=style)
ax.set_title("Cumulative simulated margin",loc="left",fontsize=11,pad=10)
ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1,4,7,10)))
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b ’%y"))
ax.yaxis.set_major_formatter(FuncFormatter(lambda x,_: f"${x/1000:,.0f}k"))
ax.set_ylim(0)
ax.legend(ncol=2,loc="upper left",frameon=False,fontsize=8)
series = list(styles)
labels = ["Fixed", "Day-ahead", "Risk-adj.", "Hindsight"]
heights = []
for name in series:
    pnl = sorted(v for d,v in data[name] if d.year==2025)
    heights.append(max(0, -mean(pnl[:int(np.ceil(len(pnl)*.05))])))
bx.bar(labels,heights,color=[styles[s][0] for s in series],width=.63)
bx.set_title("Average loss on worst 5% of 2025 days",loc="left",fontsize=10,pad=10)
bx.yaxis.set_major_formatter(FuncFormatter(lambda x,_: f"${x:,.0f}"))
bx.set_ylim(min(0,min(heights)-3),max(heights)+23)
bx.tick_params(axis="x",labelsize=8)
for i,h in enumerate(heights):
    bx.text(i,h+4,f"${h:.0f}" if h>0 else "No loss",ha="center",va="bottom",fontsize=8)
fig.text(.085,.082,"Day-ahead strategies do not use same-day realized prices. The dashed benchmark does.",
         color=muted,fontsize=9)
fig.text(.085,.039,"Source: NYISO hourly zonal prices. After modeled battery wear; excludes capital and fixed costs.",
         color=muted,fontsize=8)
fig.savefig(p/"gridcarry.svg",facecolor=bg,metadata={"Date":None})
fig.savefig(p/"gridcarry.png",facecolor=bg,dpi=150)
