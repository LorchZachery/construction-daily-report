# Writing the owner update

Owners, architects and lenders skim. A good daily update is short, factual and puts decisions first.

1. **One line on top:** crews and headcount, hours, weather, delays, RFIs open and overdue. The script's "Today in
   one line" is that line.
2. **What needs them:** overdue RFIs where the ball is with the owner or the design team, decisions needed, failed
   inspections, delays that move a milestone. Name the RFI number, what's needed and since when.
3. **Work on site:** the manpower table, then two or three sentences of what got done, in plain words (no cost
   codes).
4. **Weather and delays:** what happened and the impact if the log says it. Don't guess at schedule impact.
5. **Look-ahead:** tomorrow or this week, from the user.

Tone: neutral and specific. "RFI 004 (casework blocking height) has been with the architect 10 days past due" beats
"the architect is late again". Keep subcontractor disputes, back-charges and costs out unless asked.

For an email: subject "Daily update: <project>, <date>", the one-line summary, then the sections. For a weekly
report, run `owner_update.py` once per day with `--save-snapshot` and `rfi_status.py --previous` on last week's
snapshot.
