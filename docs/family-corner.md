# Countdowns, dinner, timers, the drawing board and memory verses

Five small modules for the kitchen frame. Each is on by default and can be turned off in **Settings > Modules**.
They all run on the 10-inch frame's old browser (Chrome 106): plain JavaScript, drawn icons, no emoji.

| Module | On the frame | In Settings | Code |
|---|---|---|---|
| Countdowns | Today › **Coming up** panel | Countdowns | `app/countdowns.py` |
| Tonight's dinner | the line at the bottom of Today's schedule | Dinner | `app/dinner.py` |
| Timers | the timer button beside the screen tabs | none | `web/js/family.js` |
| Drawing board | Today › **Notes** panel | Drawing board | `app/notes.py` |
| Memory verses | Today › **Verse** panel | Memory verses | `app/verses.py` |

The frame side of all five is `web/js/family.js` (styles in `web/css/family.css`); `app.js` hands it its helpers,
the same way the Kids view works. The Settings pages are `web/js/family-admin.js`.

## Countdowns

The nearest few days that matter, counted down: "12 days", "Tomorrow", "Today". They come from:

- what **Special days** already knows: family birthdays (Settings › Family), the holidays you picked, starred events and
  the church year's big days (the weekly Sunday picture and church seasons don't count, and solemn days get no countdown);
- your own countdowns in Settings › Countdowns: a name and a date (a trip, a visit, the first day of school).

Settings › Countdowns also sets how far ahead to look (60 days unless you change it). The list is worked out at most
every 10 minutes, so a newly starred event can take that long to show.

## Tonight's dinner

One line at the bottom of Today: **Dinner · Tacos**. Where it comes from, first that has one:

1. typed on the frame (tap the line; a keyboard comes up, with the meals you've had lately one tap away) or planned
   in Settings › Dinner (two weeks ahead);
2. a calendar event that day called `Dinner: Tacos` (also `Dinner - Tacos`, `Supper: Tacos`). A meal plan kept on the
   family calendar shows up by itself.

Anyone at the frame can set tonight's or tomorrow's dinner, like adding to the grocery list. Clearing it goes back to
the calendar.

## Timers

Tap the timer button (beside the screen tabs), pick the minutes and, if you like, what it's for (Oven, Pasta,
Tidy-up…), and **Start**. A running timer shows its time in the nav bar on every screen. When it's done, the frame
leaves the photos or night clock, shows a big **"Pasta is done!"**, and chimes every few seconds for about a minute
and a half, until someone taps OK or **+1 minute**. A frame without a speaker just shows the alert.

Timers live in the frame's own browser storage, so they survive the frame reloading itself, but each frame has its own.

## Drawing board

Today › **Notes** › **Draw a note**: eight colors, three sizes, an eraser, undo and start over, and "From" (who it's
from, optional). **Pin to Today** saves it and pins it to the Notes panel. **Earlier** shows the last few; tap one to
pin it instead. No PIN is needed.

Drawings are PNGs in `/data/notes/` (`notes.json` lists them). The frame keeps the newest 60; the oldest go by
themselves. Settings › Drawing board lists them all, to pin, download or remove.

## Memory verses

One list for the whole family, learned in order, each person on their own schedule (a simple Leitner system):

- Each person gets **one new item at a time**. The next one is introduced once the last one has moved past "still learning".
- Each one they say right comes back a little later: 1, 2, 4, 8, 16, 32, then every 60 days. **Not yet** brings it
  back tomorrow. Said right four times in a row counts as **known**.
- On the frame: Today › **Verse** shows the family's current verse and everyone's badge (how many are up today, or a
  check when they're done). Tap a name to practice: **Read it**, then **Some words** (every other word hidden),
  **First letters**, and **Say it**; then **I said it!** or **Not yet**.

The starter list is 16 verses from the Berean Standard Bible (public domain), in `app/bible_data/memory.json`. In
Settings › Memory verses you can reorder, remove and add verses, add catechism questions with their answers, choose
who practices, see how everyone is doing, and start someone over. **Fill in the BSB** fills a verse's words for the
verses Doorpost has built in; for any other, paste the words from your Bible.

Progress is kept in the database (`verse_progress`), by each item's id, so editing a verse's words keeps everyone's place.
