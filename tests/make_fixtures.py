"""Builds fixtures/buildertrend-style.xlsx (run once; the file is committed)."""
import os
from helpers import FIX, write_xlsx

# Excel serials: 2026-12-17 = 46373, 2026-12-18 = 46374
log = [["Daily Logs export"], [], ["Log Date", "Crew", "Head Count", "Man Hours", "Daily Notes", "Weather Conditions",
                                   "Delay?"],
       [46373.0, "Granite Plumbing", 3, 24, "Underground at Bldg 2", "Overcast 35/48", "No"],
       [46374.0, "Granite Plumbing", 3, 18, "Underground at Bldg 2; rain stopped work at 2pm", "Rain 38/44, 0.4 in", "Yes"],
       [46374.0, "Atlas Drywall", 7, 56, "Hang L1", "Rain 38/44, 0.4 in", "No"],
       [46374.0, "Granite Plumbing", "", "", "", "", ""]]
rfis = [["RFI No.", "Title", "Status", "Assigned To", "Created", "Due", "Answered"],
        ["RFI-1", "Cleanout locations", "Answered", "GC", 46360.0, 46367.0, 46366.0],
        ["RFI-2", "Shower pan slope", "Open", "Architect", 46368.0, 46372.0, ""],
        ["RFI-3", "Tub model", "Void", "Owner", 46369.0, 46376.0, ""]]
write_xlsx(os.path.join(FIX, "buildertrend-style.xlsx"), [("Daily Logs", log), ("RFIs", rfis)])
print("ok")
