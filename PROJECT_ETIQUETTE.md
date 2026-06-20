# 3D-Me Project — File System Etiquette
**The rules that keep this project organized for life.**
Last updated: June 2026

---

## The Golden Rule
> If you touched it, document it. If you saved it, name it right.

Future you will spend 10 minutes following these rules now,
or 10 hours hunting for files later. Always follow the rules.

---

## Folder Purposes — What Goes Where

| Folder | What lives here |
|--------|----------------|
| `Firmware/src/FootScanner/` | The ONE active working sketch. Always current. |
| `Firmware/releases/` | Compiled .bin files only. One subfolder per version. |
| `Firmware/archive/` | Dead-end experiments, old approaches you abandoned. |
| `Hardware/CAD/Fusion360/` | Live Fusion 360 files. Always work here. |
| `Hardware/CAD/STEP/` | Exports only. One file per version. Never edit here. |
| `Hardware/CAD/STL/` | Print-ready exports only. Never edit here. |
| `Hardware/ECAD/KiCad/` | Live KiCad project. Always work here. |
| `Hardware/ECAD/Gerbers/` | Fab-ready exports. One subfolder per board version. |
| `Hardware/ECAD/BOM/` | Bill of materials spreadsheets. |
| `Revisions/` | Frozen snapshots of complete working versions. |
| `Testing/scan_results/` | Real scan outputs. One subfolder per scan session. |
| `Patent/invention_disclosure/` | Dated evidence of what you invented and when. |
| `AI_Notes/` | Exported AI chat logs organized by topic. |
| `Business/` | Business planning, pitch decks, legal docs. |
| `Docs/media/` | Photos and videos of the robot for marketing/patent. |

---

## File Naming Rules

**Always include a version number.**
```
FootScanner_v2.0.0.bin        ✓
firmware_final.bin             ✗
firmware_final_REAL.bin        ✗✗
```

**Always use underscores, never spaces.**
```
camera_arm_v3.step            ✓
camera arm v3.step             ✗
```

**Date-sensitive files get a date prefix: YYYY-MM-DD**
```
2026-06-18_uart_fix_notes.md  ✓
notes.md                       ✗ (which notes? from when?)
```

**Never use "final", "new", "real", "fixed", "v2_FIXED2".**
Use an actual version number instead.

---

## Version Numbering

Format: `vMAJOR.MINOR.PATCH`

| Number | When to change it | Example |
|--------|------------------|---------|
| MAJOR | Complete rewrite or hardware redesign | v1 → v2 |
| MINOR | New feature added | v2.0 → v2.1 |
| PATCH | Bug fix, no new features | v2.0.0 → v2.0.1 |

**Track versions in `Revisions/` folder:**
- `Revisions/v1.0/` — first prototype that actually worked
- `Revisions/v2.0/` — current version

Each revision folder should contain:
```
Revisions/v2.0/
  notes.md              ← what changed, what works, what doesnt
  Firmware/             ← copy of firmware at this revision
  CAD_snapshot/         ← STEP export of mechanical design
  ECAD_snapshot/        ← Schematic PDF + Gerbers
```

---

## The Update Checklist

Run through this every time you make a significant change:

### Code change
- [ ] Working files updated in `Firmware/src/FootScanner/`
- [ ] Version number bumped in `pins.h` (`#define FW_VERSION`)
- [ ] If it compiled and runs: copy .bin to `Firmware/releases/vX.X.X/`
- [ ] If it was a major milestone: snapshot to `Revisions/vX.X/Firmware/`

### PCB change
- [ ] KiCad project updated in `Hardware/ECAD/KiCad/3D-Me_PCB/`
- [ ] Schematic PDF exported to `Hardware/ECAD/Schematic_PDFs/`
- [ ] BOM updated in `Hardware/ECAD/BOM/`
- [ ] If ordering boards: Gerbers exported to `Hardware/ECAD/Gerbers/vX.X/`
- [ ] Order confirmation saved to `Hardware/ECAD/fab_orders/`

### Mechanical change
- [ ] Fusion 360 updated
- [ ] STEP exported to `Hardware/CAD/STEP/3dme_vX.X.step`
- [ ] If printing: STL exported to `Hardware/CAD/STL/printed_parts/partname_vX.stl`

### After a scan test
- [ ] Photos saved to `Testing/scan_results/test_XX/photos/`
- [ ] 3D model saved to `Testing/scan_results/test_XX/models/`
- [ ] Notes file created: what settings, what worked, what didnt

---

## Patent Etiquette — Critical

The `Patent/invention_disclosure/` folder is legal evidence.
Treat everything that goes in there like a signed document.

- **Date everything.** File names, document headers, everything.
- **Never edit a file after you save it there.** Add new files instead.
- **Save AI chat exports here.** They are dated proof of development.
- **Take photos of prototypes with your phone** — the photo metadata has a timestamp.
- **Write down ideas as they happen**, even rough notes, and save them with a date.

The more dated evidence you have, the stronger your patent position.

---

## AI Notes Etiquette

After any productive AI conversation:
1. Export or copy the chat
2. Save it to the right `AI_Notes/` subfolder
3. Name it: `YYYY-MM-DD_topic.md`

Example:
```
AI_Notes/firmware/2026-06-18_uart_fix_and_nonblocking_rewrite.md
AI_Notes/patent/2026-06-18_patent_strategy_discussion.md
```

These serve as development documentation AND dated invention records.

---

## What NOT to do

- **Do not work directly in a Revisions/ folder.** Those are read-only snapshots.
- **Do not put working files in releases/.** Releases are compiled outputs only.
- **Do not name anything "test", "temp", or "delete_me"** and then leave it for months.
- **Do not skip writing notes.md** when you create a revision snapshot.
- **Do not commit secrets** (WiFi passwords, API keys) to any shared or cloud folder.

---

## Quick Reference — Where does this file go?

| File type | Where it goes |
|-----------|--------------|
| Arduino .ino / .h | `Firmware/src/FootScanner/` |
| Compiled .bin | `Firmware/releases/vX.X.X/` |
| Fusion 360 .f3d | `Hardware/CAD/Fusion360/` |
| STEP export | `Hardware/CAD/STEP/` |
| STL for printing | `Hardware/CAD/STL/printed_parts/` |
| KiCad project | `Hardware/ECAD/KiCad/3D-Me_PCB/` |
| Gerber files | `Hardware/ECAD/Gerbers/vX.X/` |
| Schematic PDF | `Hardware/ECAD/Schematic_PDFs/` |
| Component datasheet | `Hardware/ECAD/Datasheets/ComponentName/` |
| Scan photos | `Testing/scan_results/test_XX/photos/` |
| 3D model output | `Testing/scan_results/test_XX/models/` |
| AI chat export | `AI_Notes/topic/YYYY-MM-DD_description.md` |
| Patent drawing | `Patent/drawings/` |
| Pitch deck | `Business/pitch/` |
| Meeting notes | `Docs/meetings/YYYY-MM-DD_topic.md` |
| Press photo | `Docs/media/photos/` |

---

*Keep this file at the root of your 3D-Me project folder.*
*Read it whenever you are not sure where something goes.*
