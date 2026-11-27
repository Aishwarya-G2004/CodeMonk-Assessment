# Sample bundle: inspection findings and ground truth

Everything here was read from the actual files in `assignment/VoltKart_Sample_Bundle/` (Phase 1).
Table answers were computed independently with Python `csv` + `sqlite3`, not by the app,
so they can be used to check the app's answers in Phase 9.

## 1. Files inspected

| File | What it is | Notes |
|---|---|---|
| `ML Intern Take-Home Assignment Multi-Source Chat Assistant.pdf` | Assignment brief, 8 pages | Source of all requirements below |
| `DATA_DICTIONARY.md` | Keys, FKs, business definitions | Revenue/line-amount rules |
| `tables/*.csv` (6) | Relational data | UTF-8, comma-separated, header row, RFC-4180 quoting (`"Kestrel Vision 43"" 4K TV"`) |
| `documents/*` (8) | 3 PDF, 3 DOCX, 2 TXT | One page each (PDF); DOCX use real `Title`/`Heading1`/`ListParagraph` styles; footnotes/endnotes/custom props empty |
| `.DS_Store`, `__MACOSX/` | macOS Finder metadata | No content; excluded from `assignment/` copy |

The workspace contained the ZIP already extracted as `ml_intern_assignment/`; the `.zip` file itself was not present.
That folder is left untouched (git-ignored); `assignment/` is a clean copy without macOS metadata.

## 2. Tables

| Table | Rows | PK | FKs (verified) | Column types |
|---|---|---|---|---|
| stores | 8 | store_id | — | store_id, store_name, city, region (North/South/East/West), opened_date (date), store_manager |
| customers | 140 | customer_id | — | customer_id, full_name (all unique), home_city (7), signup_date (date), loyalty_tier (Silver/Gold/Platinum) |
| products | 22 | product_id | — | product_id, product_name, category (6), brand (7), list_price_inr (int), launch_date (date) |
| orders | 900 | order_id | customer_id→customers, store_id→stores | order_date (date, 2025-01-02 … 2026-06-30), channel (In-store/Online), payment_method (Cash/Credit Card/Debit Card/EMI/UPI), order_status (Delivered/Cancelled) |
| order_items | 1,329 | order_item_id | order_id→orders, product_id→products | quantity (int 1–3), unit_price_inr (int), discount_pct (0/5/10/15) |
| returns | 64 | return_id | order_item_id→order_items | return_date (date), return_reason (5 values), refund_amount_inr (decimal) |

Integrity checks (all passed): every PK unique; **0 orphan FKs** on all five relationships; no blank or
untrimmed values; every order has ≥1 item; at most one return per item; no returns on cancelled orders;
no return dated before its order; every refund equals the item's line amount exactly.

Things the data does **not** contain (must not be invented): no delivery date (only `order_date`),
no customer region (region exists only on stores), no "opened/unopened" flag on returns.

Business rules (from DATA_DICTIONARY.md):
- line amount = `quantity × unit_price_inr × (1 − discount_pct/100)`
- revenue = Σ line amount over orders with `order_status = 'Delivered'`
- `unit_price_inr` (charged) can differ from `list_price_inr`

Order status mix: 832 Delivered (459 in-store, 373 online), 68 Cancelled.

## 3. Documents and version conflicts

| Family | Version (date, format) | Date label in body | Contents |
|---|---|---|---|
| Return & Refund Policy | v1.0 — 2024-04-01, PDF | Document Date | §1 window Silver 10 / Gold 15 / Platinum 20 days; §2 unopened only unless defective; §3 restocking 15% on opened laptops & TVs (non-defect); §4 **damaged on delivery: report within 48 hours**; §5 refund **10 business days**, cash → store credit; §6 non-returnable: software, gift cards, **opened earphones** |
| | v2.0 — 2025-01-15, DOCX (supersedes 1.0) | Document Date | §1 Silver 15 / Gold 20 / Platinum 30; §2 restocking 10% on opened laptops, TVs **and smartphones**; §3 refund **7 business days**, cash → UPI; §4 one free exchange; §5 non-returnable: gift cards, software, **opened earphones or earbuds** |
| | v3.0 — 2025-09-01, TXT (supersedes 2.0) | Document Date | §1 Silver 15 / **Gold 30** / Platinum 45; **smartphones 7 days for all tiers**; §2 restocking 10% (laptops, TVs, smartphones), **waived for Platinum**; §3 refund **5 business days**; §4 one free exchange. *No damaged-on-delivery section, no non-returnable list, no cash-refund rule.* |
| JD: Machine Learning Engineer | 2025-03-10, DOCX | Document Date | Bengaluru, on-site 5 days; 1–3 yrs; INR 12–18 LPA; 2 openings; **Reports to: Ananya Rao, Head of Data Science** |
| | 2025-10-20, PDF ("revised") | Document Date | **Bengaluru or Hyderabad, hybrid 3 days/week; INR 16–24 LPA**; 2–4 yrs; 4 openings; deadline 15 Dec 2025. *No "reports to" line.* |
| VoltCare Extended Warranty | 2024.1 — 2024-07-01, TXT | **Effective Date** | +1 yr; smartphones/laptops/TVs; price **8%**; buy within 30 days; **max 2 claims per product per year** |
| | 2026.1 — 2026-02-01, DOCX (supersedes 2024.1) | **Effective Date** | +1 or 2 yrs; adds wearables & audio, accessories excluded; **1-yr 10%, 2-yr 18%**; buy within 15 days; claims via app or store. *No claim limit stated.* |
| Store Operations Notice | 2025-11-05, PDF | Document Date | Hours; **Andheri (S03) closed 1–31 Dec 2025 for renovation, use online channel**; Hitech City (S06) extended weekend hours from 15 Nov; Baner (S07) VoltCare desk from 1 Dec; all stores closed 25 Dec 2025 |

Version-handling implications (drive Phase 5 design):
- Family must be detected from the **document title in the body**, not only the filename (filenames differ: `JD_ML_Engineer_*` vs title "Job Description: Machine Learning Engineer").
- Date must be parsed from body text in several formats ("1 April 2024", "2025-09-01") and both labels ("Document Date", "Effective Date"); the filename date is a fallback/cross-check.
- Newer versions **omit** some sections. Omission ≠ reversal: facts only found in older versions must be answered from that version *and labelled as such* (Q8, Q9, Q11, Q12).
- A fact may be in the newest version only partially (v3.0 restates restocking fee but drops the non-returnable list).

## 4. Expected answers for the evaluation questions

### A. Tables (Chat 1)

| # | Expected answer | How verified |
|---|---|---|
| 1 | **VoltKart Connaught Place (S04), Delhi — ₹58,39,148.75** (5,839,148.75) in 2025; manager **Vikram Sethi**. Runner-up Hitech City ₹49,01,100.90 | Delivered orders, order_date in 2025, Σ line amount by store |
| 2 | At S04 in 2025: **Aarav Kulkarni (C0118) ₹8,15,723.40; Ishaan Sharma (C0112) ₹6,09,659.80; Varun Mishra (C0052) ₹4,37,761.95** | Same filter + store_id = S04, by customer |
| 3 | **Nexora X12 Pro (P002), 9 returns**; most common reason **"Not as described" (4 of 9)**. Next: Auralis Pods Max ANC (8) | Count of returns rows joined to order_items→products |
| 4 | **1 customer: Kabir Kapoor (C0037)** — order O00725, 2026-03-07, Lumio Book Air 14 (Delivered). Same result with or without the Delivered filter | tier=Platinum, home_city=Bengaluru, category=Laptops, order_date 2026-01-01…2026-03-31 |
| 5 | By **store region**: **South ₹9,16,002.70 (24 returns); West ₹5,69,024.40 (20); East ₹3,29,242.20 (13); North ₹1,41,624.95 (7)**. Total ₹19,55,894.25 | returns→order_items→orders→stores. Customers have no region attribute, so store region is the only region in the data; the answer should state this |

### B. Documents (Chat 2)

| # | Expected answer | Source to cite |
|---|---|---|
| 6 | Gold: **30 days** from delivery (earlier versions said 15 and 20). Note smartphones are 7 days for all tiers | Return Policy v3.0, 2025-09-01, §1 |
| 7 | **5 business days** (superseded: 7 in v2.0, 10 in v1.0) | Return Policy v3.0, §3 |
| 8 | **Within 48 hours of delivery**, with photos — only stated in the **2024-04-01 (v1.0)** version; later versions don't address it | Return Policy v1.0, page 1, §4 — must flag older version |
| 9 | **No** — opened earbuds are non-returnable per **v2.0 (2025-01-15) §5**; v3.0 has no non-returnable list and doesn't reverse it (v1.0 said "opened earphones") | Return Policy v2.0 §5 — must flag older version |
| 10 | **Bengaluru or Hyderabad; hybrid, 3 days/week in office; INR 16–24 LPA** (old: Bengaluru on-site, 12–18 LPA) | JD 2025-10-20, page 1, Key Details |
| 11 | **Ananya Rao, Head of Data Science** — only in the **2025-03-10** version; the 2025-10-20 revision doesn't state it | JD 2025-03-10, Key Details — must flag older version |
| 12 | **1-year 10%, 2-year 18%** of invoice value. Claim limit: the 2026 terms state none; the **2024-07-01** terms set **max 2 claims per product per year** — must be presented as from the older version, not as current certainty | Warranty 2026-02-01 Price; Warranty 2024-07-01 Claims |

### C. Tables + documents (Chat 2)

| # | Expected answer | Evidence |
|---|---|---|
| 13 | O00174: Kavya Kapoor (C0030), **Platinum**, ordered 2026-06-12, phone = **Nexora X12 Pro** (Smartphones). Current policy (v3.0): smartphones **7 days for all tiers** → **12 days is not allowed**. Restocking fee: 10% on opened smartphones for non-defect reasons, **but waived for Platinum** → **no fee** even within the window | orders+customers+order_items+products; Return Policy v3.0 §1, §2 |
| 14 | **Partly no.** S03 (Andheri) has **9 orders in Dec 2025**: 6 Online (consistent with "use the online channel") but **3 In-store** — O00351 (12-07), O00663 (12-17), O00485 (12-24), all Delivered — which contradicts the closure. (25 Dec: one order chain-wide, S07 Online — consistent) | orders filtered store_id=S03, Dec 2025, by channel; Store Ops Notice |

### D. Charts (Chat 1)

| # | Expected data |
|---|---|
| 15 | 2025 revenue by category: Laptops 11,152,212.55; Smartphones 10,477,358.05; Televisions 3,211,720.10; Audio 2,941,398.10; Wearables 1,771,286.65; Accessories 504,780.40 |
| 16 | 2025 smartphone units/month (Delivered): Jan 16, Feb 23, Mar 19, Apr 16, May 23, Jun 16, Jul 19, Aug 20, Sep 23, Oct 18, Nov 21, Dec 20. (Including cancelled: 16, 24, 20, 18, 24, 18, 20, 22, 24, 19, 22, 22 — app should state its filter) |
| 19 | Top 5 stores, 2025 revenue: Connaught Place 5,839,148.75; Hitech City 4,901,100.90; Salt Lake 4,800,883.05; Andheri 4,343,333.95; Anna Nagar 3,724,744.55 |

### E/F. Web, persistence

| # | Expected behaviour |
|---|---|
| 17 | Web off: say Amazon India's policy is not in the uploaded sources; do not answer from model knowledge |
| 18 | Web on: answer with web citation (title + URL); compare with VoltKart smartphones **7 days** (v3.0) |
| 20 | After backend restart, Chat 2 summary covers Q6–Q14 from persisted history |
