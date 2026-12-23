# Facebook Pages Live Upload & Schedule Inventory

> **Snapshot Time:** `2026-12-23T04:20:52Z` (`2026-12-23 09:50 IST`)  
> **Source:** GitHub Actions read-only audit run [#51246016179](https://github.com/RamX571/facebook-automation/actions/runs/51246016179) (`--check-tokens`)  
> **All 5 Pages:** `[PASS]` — `never_expires=True`, all required scopes active.

---

## Summary Across All 5 Pages

| Slot | Page Name | Page ID | Automation | Total on FB | Published | Scheduled | Unpublished / Drafts | Drive Export Status |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `page1` | **BlinkShift** | `1559876567189510` | Enabled | **39** | 10 | 22 | 7 | `video_17`–`video_39` scheduled (`video_1`–`16` skipped) |
| `page2` | **FlipSide Frames** | `1401617123045294` | Enabled | **24** | 0 | 24 | 0 | `video_1`–`video_24` all scheduled |
| `page3` | **PauseLock USA** | `1434761316397045` | Enabled | **26** | 1 | 25 | 0 | `video_1`–`video_26` all scheduled |
| `page4` | **Elena** | `1498068426721790` | Paused | **3** | 3 | 0 | 0 | No Drive folder yet |
| `page5` | **Que Doc** *(raw: `"Que Doc "`)* | `1496423673554416` | Enabled (dry-run review) | **6** | 6 | 0 | 0 | `Video 04` + `Video 08`–`19` (13 backup MP4s) pending |

**Totals:** `98` items live/queued across all 5 Pages (`20` published, `71` scheduled, `7` unpublished drafts on `page1`).

---

## `page1` — BlinkShift (`1559876567189510`)

- **Schedule:** `05:00` & `18:30` IST (`start_from_video: 17`)
- **Scheduled (22 Reels):** `2026-12-23 05:00 IST` → `2027-01-02 18:30 IST` (`video_18` through `video_39`)
- **Published (10 Reels):**
  1. `2388955611906107` — `2026-12-22T18:31Z` — `DIAMOND VAULT: 96% Miss the Inner-Ring Fakeout!`
  2. `2168604294044049` — `2026-12-22T13:30Z` — `PYRAMID TRAP: Follow the Solar Orb!`
  3. `2395939457828382` — `2026-12-22T03:18Z` — `ONLY 1% TRACK THE GOLD CORE! (9-Cube Emerald Matrix)` *(automation `video_17`)*
  4. `1503887875047385` — `2026-12-21T19:30Z` — `ROW RIOT: Whole Rows Trade Places!`
  5. `1638998527509130` — `2026-12-21T12:30Z` — `DOUBLE VISION: Track BOTH Gold & Pink Orbs`
  6. `932766219924885` — `2026-12-20T18:30Z` — `CROSS SWAP: Diagonal X-Swaps Break 96% Of Viewers`
  7. `29378501018509575` — `2026-12-20T12:30Z` — `NIGHTMARE MODE: 16 Identical Glowing Orbs`
  8. `1537525438256494` — `2026-12-19T19:30Z` — `LANE SHIFT: Whole Rows Move At Once`
  9. `1650879062755062` — `2026-12-19T12:30Z` — `TRACK BOTH: 95% Lose One Ball Before The 5-Second Countdown`
  10. `1192464519894955` — `2026-12-19T06:12Z` — `INSANE MODE: Only 3% Track The Gold Ball On Their First Try`
- **Unpublished Video Drafts (7 from `2026-12-19`):**
  - `1874571463765078` — `ONLY 1% TRACK THE CRYO CORE! (11-Pod Lava Core)`
  - `1072153515898228` — `SAPPHIRE CROSS — Only 1% Can Track the Sun Core!`
  - `1799219524710299` — `CITRUS SPIN — Only 3% Can Track the Ruby Core!`
  - `2217867822137829` — `NEON DICE FLIP — Only 2% Can Track the Gold Core!`
  - `1076394818808688` — *(empty text)*
  - `1547360033903640` — *(empty text)*
  - `2135698277072654` — `CYBER CUBE RUSH: Twin Columns Mirror Flip!`

---

## `page2` — FlipSide Frames (`1401617123045294`)

- **Schedule:** `06:00` & `22:00` IST
- **Published:** `0`
- **Scheduled (24 Reels):** `video_1` (`2026-12-22 22:00 IST`) through `video_24` (`2027-01-03 06:00 IST`) — all 24 match [scheduled_log.json](scheduled_log.json).

---

## `page3` — PauseLock USA (`1434761316397045`)

- **Schedule:** `05:30` & `18:00` IST
- **Published (1 Reel):**
  1. `1518622950221716` — `2026-12-22T03:19Z` — `99% Fail to Pause This Lifted 4x4 Truck! Can You Lock It?` *(automation `video_1`)*
- **Scheduled (25 Reels):** `video_2` (`2026-12-23 05:30 IST`) through `video_26` (`2027-01-04 05:30 IST`) — all 26 match [scheduled_log.json](scheduled_log.json).

---

## `page4` — Elena (`1498068426721790`)

- **Status:** Paused (no Google Drive folder configured)
- **Scheduled:** `0`
- **Published (3 Reels):**
  1. `1154999597302483` — `2026-12-11T20:58Z` — `I found this rusty old metal drum and decided to give it a completely new life!`
  2. `1206840285356508` — `2026-12-11T01:06Z` — `Never underestimate what a little DIY creativity can do.`
  3. `1517083287011803` — `2026-12-10T07:52Z` — `I found two rusty bicycle wheels and had a crazy garden idea…`

---

## `page5` — Que Doc (`1496423673554416`)

- **Schedule:** `18:30` IST (`start_from_video: 4` so `Video 02` is not re-uploaded)
- **Scheduled:** `0`
- **Published (6 Reels):**
  1. `1483425520639907` — `2026-12-06T13:00Z` — `Baasi Chawal Garam Kiya - 10 Ghante Mein Maut!` (`Video 07`)
  2. `1669210225253476` — `2026-12-04T05:06Z` — `Nariyal Pani Ka 1 Ghoont -> 26 Ghante Mein Brain Dead!` (`Video 05`)
  3. `1800614434565142` — `2026-12-02T06:06Z` — `Subah Lauki Ka Juice Peete Hi 5 Minute Mein Maut? ICMR Ka Shocking Sach!` (`Legacy-03`)
  4. `1014450228402482` — `2026-11-30T10:46Z` — `Phone Ki Radiation Se Brain Cancer? Asli Khatra Kuch Aur Hai!` (`Video 02`)
  5. `1470531878537669` — `2026-11-29T08:29Z` — `सुबह उठते ही खाली पेट कड़क चाय? Science ने बताया असली सच` (`Video 01`)
  6. `4493325490879981` — `2026-11-28T09:09Z` — `रात को बेड पर फोन चार्ज पर लगा कर रील्स या गेम खेलना...` (`Legacy-02`)
- **Drive Export Pending (13 MP4s — mostly compressed `drive_backup` / `under10mb` copies):**
  - `Video 04` (`cotton_bud_brain_infection_short_v3_drive.mp4`, 6.2 MB)
  - `Video 08`–`Video 19` (12 videos, 4.2–6.3 MB each)
  - Missing video file in Drive: `Video 01`, `Video 03`, `Video 05`, `Video 07` (`Video 06` absent)
