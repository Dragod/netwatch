# The design of the two pages

**The idea.** netwatch watches one thing: a line between this home and the internet. So the
pages draw a line, and where the connection dropped, the line breaks. The same figure is on
both pages: the last 24 hours on the live page, one line for each day on the report.

**What each page is for**

| Page | The question | Answered by |
| --- | --- | --- |
| Live | Is it up? When did it drop? Am I getting my speed? | The band at the top, without scrolling |
| Report | How bad has it been, and when? What do I send TIM? | The band's sentence, its days, its Copy button |

**How it is built**

- **The band.** The header and the first screen are one full-width zone in Carbon's g100
  theme. Its colour is the state: blue while the internet is up, red while it is down, gray
  while nothing is measured. Blue and red stay apart for every kind of colour blindness, which
  green and red do not, and the words always say the same.
- **The trace.** Its height is the share of pings that got an answer, so it sags when packets
  are lost. A drop is a mark the full height of the figure, with its time and length over it.
- **Sections, not cards.** Below the band each section has its heading and the answer in words
  in the left quarter (Carbon's 16 columns, 4 and 12), the evidence in the rest, and a thin
  rule between sections. The one box is the letter for TIM, because it is a document.
- **Speed is two charts.** Download is drawn against 1,000 and upload against 300, each up to its own plan. In
  one chart the upload plan's line ran just over the downloads and read as their limit.
- **Every ping** has a line for each target, with its name and its time now beside it. The home
  network's lines stand over the internet's, so a glance says which side of the router failed.
- **Every silence has its reason**, in words: the monitor restarting (its own doing, up to five
  minutes), the monitor off, the computer asleep, or not measured.
- **"Mostly between 20:00 and 21:00"** is said only of hours that together hold half of the time
  without internet, three at most. When the drops are spread over the day, no hour is named.

**Colours.** The line is Carbon's blue and a drop is Carbon's red, nowhere used for anything
else. The three speed series keep their own colours (`NW.SPEEDS`), checked against each other
for colour blindness in both themes.

**Words.** The Italian is written for an Italian reader, not translated from the English: the
two say the same things, each in its own way.
