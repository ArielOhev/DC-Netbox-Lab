# Stage 7 Implementation Plan — תיעוד סופי, תרשימים, צילומי מסך וסרטון דמו

## מטרת השלב (Goal Description)
סגירת **Stage 7** — השלב האחרון בפרויקט [DC-Netbox-Lab](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/README.md) — כך שכל מי שנכנס למאגר ב-GitHub יבין תוך פחות מדקה את כל הארכיטקטורה של `DC1` (מתשתית ה-Location/Racks, דרך שרשרת החשמל המלאה 2N A/B, האינוונטר הדינמי ודוחות ה-Ansible, ועד הגילוי החי של `Switch_Test` עם NetBox Diode), יראה צילומי מסך אמיתיים מ-NetBox שלך, ויקבל קישור לסרטון הדמו המוקלט (3–4 דקות).

כפי שביקשת, חילקתי את Stage 7 ל-**5 תת-שלבים קטנים ומסודרים** שנבצע **אחד-אחר-השני** בקצב שלך:

```mermaid
flowchart LR
    S7_1["שלב 7.1\nאימות סופי של Stage 6 על השרת"] --> S7_2["שלב 7.2\nתרשים שרשרת החשמל והמעבדה (SVG)"]
    S7_2 --> S7_3["שלב 7.3\nאיסוף והטמעת 5 צילומי מסך מ-NetBox"]
    S7_3 --> S7_4["שלב 7.4\nליטוש סופי של README.md (קריאה ב-60 שניות)"]
    S7_4 --> S7_5["שלב 7.5\nתסריט צילום, הקלטת הדמו (3-4 דק') וסגירת הפרויקט"]
```

---

## User Review Required

> [!IMPORTANT]
> **עבודה שלב-אחר-שלב:** לא אבצע שום שינוי בקוד עד שתאשר את התוכנית הזו. גם אחרי האישור, נעבוד תת-שלב אחרי תת-שלב — נעצור לאישור שלך בסוף כל תת-שלב לפני שנעבור לבא.

> [!NOTE]
> **היכן תרצה לארח את סרטון הדמו (שלב 7.5)?**
> לרוב מומלץ להעלות ל-**YouTube (Unlisted או Public)** או **Loom / Google Drive** ולשים תמונת Preview לחיצה בראש ה-`README.md` (כי GitHub מגביל קבצים גדולים ב-Git הרגיל). בשלב 7.5 נבחר יחד את הפלטפורמה שהכי נוחה לך.

---

## פירוט 5 תת-השלבים ומה נעשה בכל אחד מהם (`Proposed Changes`)

### תת-שלב 7.1 — וידוא קו בסיס נקי על `dc-lab-srv` (לפני צילומים)
לפני שמצלמים מסכים או מקליטים וידאו, מוודאים על `dc-lab-srv` שכל 6 השלבים הקודמים מסונכרנים מול `main`:
1. הרצת `git checkout main && git pull` על `dc-lab-srv`.
2. הרצת [check_discovery_gaps.py](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/discovery/check_discovery_gaps.py) עם `--reconcile-oob` (כדי ש-`Switch_Test` יקבל גם `oob_ip` ויראה `0 gaps`).
3. הרצת [gather_switch_facts.yml](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/playbooks/gather_switch_facts.yml) ווידוא ש-Ansible מושך מ-`Switch_Test` את ה-Hostname וה-Serial ב-SSH.

---

### תת-שלב 7.2 — יצירת תרשים שרשרת החשמל וארכיטקטורת המעבדה ב-`docs/images/`
לפי הדרישה ב-[docs/design.md](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/docs/design.md#L260-L263) (*"the power diagram in `docs/`"*):

#### [NEW] [dc1-power-chain.svg](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/docs/images/dc1-power-chain.svg)
ייצור תרשים SVG וקטורי חד, נקי ומקצועי (שנטען מיידית ב-GitHub בכל רזולוציה, גם במצב כהה וגם בבהיר) שמציג:
- את שני הצדדים העצמאיים **Side A (כחול / Left)** ו-**Side B (כתום-ירוק / Right)** במודל **2N Active-Active**:
  `Power-A/B (Building Panel @ DC01)` ➔ `Power-To-UPS-A/B (63A 400V 3-Phase Feed)` ➔ `UPS-A/B (Galaxy VS 20kVA @ Server-Room-01)` ➔ `BUSWAY-A/B (Starline Track Busway)` ➔ `<rack>-L / <rack>-R (32 Tap-Off PowerOutlets)` ➔ `<rack>-left/right-PDU (32x APC AP8886 22kW)` ➔ `PSU1 / PSU2 (Dual-Corded Switches & Servers)`.
- סימון ברור שכל חוליה בשרשרת היא **Real NetBox `Cable`** עם חישוב הספק (`allocated_draw` ~34.5kVA לצד).

#### [NEW] [lab-architecture.svg](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/docs/images/lab-architecture.svg)
תרשים ויזואלי נקי שמחליף/משלים את קופסת ה-ASCII שב-`README.md`: מציג את `dc-lab-srv (.80)` (NetBox + Diode + Orb Agent + Python/Ansible), את רשת הברידג' השמורה `.80–.99`, ואת `EVE-NG (.81)` כולל `Switch_Test (.99)`.

---

### תת-שלב 7.3 — איסוף והטמעת 5 צילומי המסך מה-NetBox שלך
אתה מצלם 5 תמונות מסך מתוך ה-NetBox החי שלך (`http://192.168.1.80:8000`) ומצרף אותן כאן בצ'אט — ואני חותך/מסדר אם צריך ושומר אותן בשמות אחידים תחת `docs/images/`:

| קובץ ב-`docs/images/` | מה לצלם ב-NetBox UI (`http://192.168.1.80:8000`) |
| :--- | :--- |
| #### [NEW] `01-location-hierarchy.png` | **Organization → Locations**: עץ המיקומים `DC01 → Server-Room-01 → POD-1 / POD-2 → ROW-A / ROW-B` עם ספירת ה-Racks וה-Devices. |
| #### [NEW] `02-rack-elevation.png` | **Racks → Racks → `A01` (או `Racks → Elevations`)**: תצוגת Front + Rear של הארון עם תמונות הציוד האמיתיות וה-PDUs בצדדים. |
| #### [NEW] `03-power-trace.png` | **כפתור Trace** על `PSU1` של מתג/שרת בארון `A01`: שמראה את כל המסלול הרציף מ-`PSU1` דרך `A01-left-PDU` ➔ `BUSWAY-A (A01-L)` ➔ `UPS-A` ➔ `Power-To-UPS-A` ➔ `Power-A`. |
| #### [NEW] `04-topology-view.png` | **Topology Views → Topology**: המפה הוויזואלית שמראה את שרשרת החשמל הרציפה כגרף חי (UPS ↔ Busway ↔ PDUs ↔ Devices). |
| #### [NEW] `05-diode-switch-test.png` | **Devices → Devices → `Switch_Test`**: דף המכשיר שהתגלה אוטומטית מ-EVE-NG עם התגית `diode-discovered`, ה-Serial האמיתי, הדגם וכתובת `192.168.1.99`. |

#### [DELETE] [.gitkeep](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/docs/images/.gitkeep)
יימחק ברגע שהתמונות האמיתיות נכנסות ל-`docs/images/`.

---

### תת-שלב 7.4 — ליטוש סופי של `README.md` (מבחן ה-60 שניות)
לפי ה-Gate של Stage 7 (*"Someone new to the project understands it from the README within a minute"*):

#### [MODIFY] [README.md](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/README.md)
1. **פתיח "At a Glance" חד ומהיר + מקום בולט לסרטון הדמו בראש הדף.**
2. **הטמעת התרשימים וגלריית צילומי המסך** מ-`docs/images/` במקומות המתאימים (היררכיה, שרשרת חשמל, Topology View, ו-Diode Discovery).
3. **הוספת סעיף "Reproducing DC1 end-to-end"** מסודר שמציג את סדר ההרצה המלא של הסקריפטים ב-`scripts/` (שכרגע מפוזרים רק בתיקיית `scripts/` ולא כולם מופיעים לפי הסדר ב-`README.md`):
   - Stage 2: `create_hierarchy.py`
   - Stage 3: `import_device_types.py` ➔ `upload_device_type_images.py` ➔ `create_device_roles.py` ➔ `assign_rack_types.py` ➔ `assign_tia942_tags.py`
   - Stage 4: `create_devices.py` ➔ `sync_device_components.py` ➔ `create_power_infrastructure.py` ➔ `create_power_cables.py` ➔ `create_server_power_cables.py`
   - Stage 5: `assign_management_ips.py` ➔ `ansible-inventory --graph` ➔ 3 דוחות ה-Ansible + `rack_utilization_alert.py`
   - Stage 6: `./discovery/run_orb.sh` ➔ `check_discovery_gaps.py` ➔ `gather_switch_facts.yml`
4. עדכון ה-Status בראש הקובץ ל-**All Stages (0–7) Complete** (לאחר הוספת הסרטון בתת-שלב 7.5).

---

### תת-שלב 7.5 — תסריט הקלטת הדמו (3–4 דקות), צילום הוידאו וסגירת PR אחרון
כדי שההקלטה תצא לך חלקה בטייק אחד (בלי לגמגם או לחפש פקודות בזמן הצילום):

#### [NEW] [demo-script.md](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/docs/demo-script.md)
דף בימוי קצר ומדויק לדמו (שמחולק לפי זמנים — סה"כ ~3:30 דקות) שמכסה את כל 6 הנקודות ב-[docs/design.md](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/docs/design.md#L267-L275):
- **0:00–0:35 — מבנה `DC1` ב-NetBox:** הצגת עץ ה-Locations (`DC01 → Server-Room-01 → POD-1/2 → ROW-A/B`) ו-16 הארונות.
- **0:35–1:10 — אידמפוטנטיות ב-Python (`pynetbox`):** הרצת סקריפט ההקמה והראיית פלט `0 created, 0 updated` בריצה שנייה.
- **1:10–1:50 — Rack Elevation + Power Trace:** פתיחת ארון `A01` ולחיצה על `Trace` מ-`PSU1` עד לוח הבניין `Power-A` (והראיית ה-Utilization החי של ~34.5kVA על ה-Feed/UPS).
- **1:50–2:25 — Ansible Dynamic Inventory & Audit Reports:** הרצת `ansible-inventory --graph` ואחד מדוחות הביקורת / `rack_utilization_alert.py` שמייצר CSV.
- **2:25–3:10 — גילוי חי עם NetBox Diode + EVE-NG (`Switch_Test`):** הרצת `./discovery/run_orb.sh` + `check_discovery_gaps.py` + `ansible-playbook playbooks/gather_switch_facts.yml` שמתחבר ב-SSH למתג החי ומראה את `Switch_Test` ב-NetBox עם ה-Serial האמיתי.
- **3:10–3:40 — Topology Views:** הצגת המפה הגרפית הרציפה של שרשרת החשמל ב-DC1.

לאחר שתצלם ותשלח לי את הקישור לסרטון:
#### [MODIFY] [README.md](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/README.md) & [design.md](file:///home/antigravity/ArielOhev/DC-Netbox-Lab/docs/design.md)
נוסיף את הקישור לסרטון, נסמן `[x]` על כל הצ'קבוקסים של Stage 7, ונפתח + נמזג את ה-PR הסופי של הפרויקט!

---

## Verification Plan

### Automated Checks
- וידוא שכל הקישורים היחסיים לתמונות ב-`README.md` וב-`docs/design.md` תקינים ושכל קובץ תמונה קיים ותקין (SVG תקני ב-XML parser + קבצי PNG לא ריקים).
- סריקת אבטחה אוטומטית על ה-Git diff לוודא שאין כתובות פרטיות מחוץ ל-`192.168.1.80–99` או טוקנים/סודות בצילומי המסך ובטקסט.

### Manual Verification
- תצוגה מקדימה ב-GitHub PR של ה-`README.md` המלא עם התרשימים וצילומי המסך כדי לוודא שמי שנכנס מבין את הפרויקט תוך פחות מדקה ושהקישור לוידאו עובד.
